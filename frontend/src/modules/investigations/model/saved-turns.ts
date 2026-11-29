import type { SavedTurn, TurnPage } from '../../../shared/contracts/investigation-contracts';
import type { ModelSelection } from '../../../shared/contracts/model-contracts';
import type { ContextReading, Turn } from './turns';

type Snapshot = TurnPage['items'][number];
const carriedBudget = Symbol('carriedBudget');
type MergedSavedTurn = SavedTurn & { [carriedBudget]?: true };

/** Keep committed data authoritative while accepting a richer view of the same revision. */
export function mergeSavedTurn(previous: MergedSavedTurn | undefined, incoming: SavedTurn): SavedTurn {
  if (!previous) return incoming;
  if (incoming.revision < previous.revision) return previous;
  if (incoming.revision === previous.revision) return enrichSavedTurn(previous, incoming);

  const budget = incoming.context_budget ?? previous.context_budget;
  if (!budget) return incoming;
  const knownChange = previous.context_budget?.last_context_change;
  const lastChange =
    knownChange && knownChange.sequence > (budget.last_context_change?.sequence ?? 0)
      ? knownChange
      : budget.last_context_change;
  const merged: SavedTurn = {
    ...incoming,
    context_budget: {
      ...budget,
      state: incoming.state === 'running' ? budget.state : 'ready',
      last_context_change: lastChange,
    },
  };
  if (!incoming.context_budget) Object.defineProperty(merged, carriedBudget, { value: true });
  return merged;
}

/** Replace a missing or carried measurement while preserving the rest of this revision. */
function enrichSavedTurn(previous: MergedSavedTurn, incoming: SavedTurn): SavedTurn {
  if (!incoming.context_budget || (previous.context_budget && !previous[carriedBudget])) return previous;
  return { ...previous, context_budget: incoming.context_budget };
}

/** Merge a refreshed or paginated archive without letting weaker rows replace committed snapshots. */
export function mergeTurnPage(previous: Snapshot[], incoming: Snapshot[], older = false): Snapshot[] {
  const byId = new Map((older ? incoming : previous).map((row) => [row.id, row]));
  const previousById = new Map(previous.map((row) => [row.id, row]));
  if (older) for (const row of previous) byId.set(row.id, row);
  for (const row of incoming) {
    const before = previousById.get(row.id);
    byId.set(
      row.id,
      'state' in row ? mergeSavedTurn(before && 'state' in before ? before : undefined, row) : (before ?? row),
    );
  }
  const combined = [...byId.values()];
  return combined.length === previous.length && combined.every((row, index) => row === previous[index])
    ? previous
    : combined;
}

/** Use the accepted attempt while running and the newest loaded matching measurement once idle. */
export function savedContextReading(
  snapshots: Snapshot[],
  activeTurnId: string | null,
  selected?: ModelSelection,
): ContextReading {
  if (activeTurnId) {
    const current = snapshots.find((row): row is SavedTurn => row.id === activeTurnId && 'state' in row);
    return { model: current?.model ?? undefined, budget: current?.context_budget ?? undefined };
  }
  if (!selected) return {};
  const candidates = snapshots.filter(
    (row): row is SavedTurn =>
      'state' in row &&
      row.state !== 'running' &&
      Boolean(row.context_budget) &&
      row.model?.provider === selected.provider &&
      row.model.model === selected.model,
  );
  const latest = candidates.reduce<SavedTurn | undefined>(
    (newest, row) => (newest && Date.parse(newest.created_at) > Date.parse(row.created_at) ? newest : row),
    undefined,
  );
  return { model: selected, budget: latest?.context_budget ?? undefined };
}

/** Group clarification attempts under one original question without discarding attempt metadata. */
export function projectSavedTurns(snapshots: TurnPage['items']): Turn[] {
  const groups = new Map<string, Turn>();
  for (const row of snapshots) {
    if (!('state' in row)) {
      groups.set(row.id, {
        id: row.id,
        query: 'Unsupported saved answer',
        exampleQuery: true,
        state: 'failed',
        progress: [],
        error: 'This saved answer uses an unsupported schema.',
        errorSource: 'client',
        code: 'history_unsupported',
      });
      continue;
    }
    const root = row.clarification_of
      ? ([...groups.entries()].find(([, turn]) =>
          turn.attempts?.some((attempt) => attempt.id === row.clarification_of),
        )?.[0] ?? row.clarification_of)
      : row.id;
    const previous = groups.get(root);
    groups.set(root, projectSavedTurn(row, previous));
  }
  return [...groups.values()];
}

/** Preserve the original question while projecting the latest retained attempt. */
function projectSavedTurn(row: SavedTurn, previous: Turn | undefined): Turn {
  return {
    id: row.id,
    query: previous?.query ?? row.query,
    target: row.target ?? undefined,
    state: row.state,
    progress: row.progress.map((item) => ({ ...item, state: item.state === 'succeeded' ? 'done' : item.state })),
    answer: row.answer ?? undefined,
    selection: row.selection ?? undefined,
    error: row.error?.message,
    errorSource: 'server',
    code: row.error?.code,
    requestId: row.request_id,
    serverTurnId: row.id,
    trace: savedTrace(row),
    createdAt: previous?.createdAt ?? row.created_at,
    updatedAt: row.updated_at,
    attempts: [...(previous?.attempts ?? []), row],
  };
}

/** Keep trace metadata attached to the saved attempt that produced it. */
function savedTrace(row: SavedTurn): NonNullable<Turn['trace']> {
  return {
    provider: row.model?.provider ?? null,
    model: row.model?.model ?? null,
    started_at: row.created_at,
    steps: row.trace,
  };
}
