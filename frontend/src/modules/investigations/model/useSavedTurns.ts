import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../../shared/contracts/errors';
import { targetKey, type Answer, type DiagnosticTarget } from '../../../shared/contracts/contracts';
import type { Transport } from '../../../shared/contracts/transport';
import type { ModelSelection } from '../../../shared/contracts/model-contracts';
import type {
  InvestigationDetail,
  SavedTurn,
  StartTurn,
  TurnPage,
} from '../../../shared/contracts/investigation-contracts';
import { mergeSavedTurn, mergeTurnPage, projectSavedTurns, savedContextReading } from './saved-turns';
import type { ContextAnnouncement } from './turns';
import { available, delay } from './observation';

export interface SavedContext {
  debugVisible?: boolean;
  debugAnchor?: SavedTurn;
  draft?: string;
  restoreDraft?: (value: string) => Promise<void>;
  enabled?: boolean;
  detail?: InvestigationDetail;
  flush: () => Promise<boolean>;
  revision: () => number;
  refresh: () => Promise<void>;
  changed: () => void;
  conflict?: (current: unknown) => void;
}

/** Render persisted attempts as questions and recover observation without resubmitting work. */
export function useSavedTurns(client: Transport, host: string, selection?: ModelSelection, saved?: SavedContext) {
  const history = client.history;
  const detail = saved?.detail;
  const [snapshots, setSnapshots] = useState<TurnPage['items']>(detail?.turns.items ?? []);
  const committed = useRef(snapshots);
  const [activeTurnId, setActiveTurnId] = useState(detail?.active_turn_id ?? null);
  const [contextAnnouncements, setContextAnnouncements] = useState<ContextAnnouncement[]>([]);
  const [nextCursor, setNextCursor] = useState(detail?.turns.next_cursor ?? null);
  const [error, setError] = useState('');
  const [errorSource, setErrorSource] = useState<'server' | 'client'>('client');
  const [observing, setObserving] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [olderLoading, setOlderLoading] = useState(false);
  const active = useRef<AbortController | null>(null);
  const hydratedObserver = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const latest = useRef(saved);
  useEffect(() => {
    latest.current = saved;
  }, [saved]);
  const runningId = useRef(activeTurnId);
  const observedId = useRef<string | null>(null);
  const submittingRef = useRef(false);
  const id = detail?.id;
  const refreshedActiveId = detail?.active_turn_id;
  const {
    available: debugAvailable,
    preview: debugPreview,
    reset: discardDebug,
    hold: holdDebug,
    claim: claimDebug,
  } = useDebugTrace(history, id, host, saved);

  /** Reject observation replies after their controller or owning generation was detached. */
  function detached(controller: AbortController, epoch: number): boolean {
    return controller.signal.aborted || generation.current !== epoch;
  }

  /** Keep revision checks synchronous across callbacks that can arrive before the next render. */
  const commit = useCallback((next: TurnPage['items']) => {
    committed.current = next;
    setSnapshots(next);
  }, []);

  /** Keep Stop and the composer bound to the same accepted turn. */
  const setOwner = useCallback((turnId: string | null) => {
    runningId.current = turnId;
    setActiveTurnId(turnId);
  }, []);

  /** Announce changes beyond the restored baseline or from an already hydrated observation. */
  const announceChange = useCallback((previous: SavedTurn | undefined, current: SavedTurn) => {
    const baseline = previous?.context_budget;
    if (!active.current || runningId.current !== current.id) return;
    if (hydratedObserver.current !== active.current && !baseline) return;
    const change = current.context_budget?.last_context_change;
    if (!change || change.sequence <= (baseline?.last_context_change?.sequence ?? 0)) return;
    setContextAnnouncements((reported) => [
      ...(reported[0]?.turnId === current.id ? reported : []),
      { turnId: current.id, change },
    ]);
  }, []);

  useEffect(() => {
    const incoming = detail?.turns.items;
    if (!incoming) return;
    let attached = true;
    queueMicrotask(() => {
      if (!attached) return;
      const previous = committed.current;
      const next = mergeTurnPage(previous, incoming);
      const owner = savedTurnById(next, runningId.current);
      if (owner) announceChange(savedTurnById(previous, owner.id), owner);
      for (const row of incoming)
        if ('state' in row && row.investigation_id === id && row.host === host) claimDebug(row);
      commit(next);
    });
    return () => {
      attached = false;
    };
  }, [detail?.turns.items, host, id, announceChange, claimDebug, commit]);

  /** Reject another host/chat and stale revisions before exposing a committed snapshot. */
  const receive = useCallback(
    (snapshot: SavedTurn, expectedId: string) => {
      if (snapshot.id !== expectedId || snapshot.investigation_id !== id || snapshot.host !== host)
        throw new Error('Turn response is outside the selected scope.');
      const previous = committed.current;
      const existing = previous.find((row) => row.id === snapshot.id);
      const saved = existing && 'state' in existing ? existing : undefined;
      const current = mergeSavedTurn(saved, snapshot);
      if (current !== existing) {
        commit(existing ? previous.map((row) => (row === existing ? current : row)) : [...previous, current]);
        announceChange(saved, current);
      }
      if (runningId.current === current.id && current.state !== 'running') setOwner(null);
      claimDebug(current);
      return current;
    },
    [host, id, announceChange, claimDebug, commit, setOwner],
  );

  /** Read and observe the same turn with bounded backoff while visible and online. */
  const observe = useCallback(
    async (turnId: string, controller: AbortController, epoch: number) => {
      if (!history) return;
      let failures = 0;
      while (!detached(controller, epoch)) {
        try {
          await available(controller.signal);
          const current = await history.turn(turnId, controller.signal);
          if (detached(controller, epoch)) return;
          const accepted = receive(current, turnId);
          setError('');
          if (accepted.state !== 'running') {
            latest.current?.changed();
            return;
          }
          hydratedObserver.current = controller;
          setObserving(true);
          await history.observeTurn(
            turnId,
            (snapshot) => {
              if (!detached(controller, epoch)) receive(snapshot, turnId);
            },
            controller.signal,
          );
          if (!runningId.current) {
            latest.current?.changed();
            return;
          }
        } catch (failure) {
          if (detached(controller, epoch)) return;
          setObserving(false);
          setErrorSource('client');
          if (failure instanceof ApiError && [401, 403, 404].includes(failure.httpStatus ?? 0)) {
            setError(
              failure.httpStatus === 404
                ? 'This saved turn is unavailable.'
                : 'Sign in again to observe this saved turn.',
            );
            return;
          }
          setError('Observation disconnected. Reconnecting to the saved turn.');
        }
        try {
          await delay([1000, 2000, 4000, 8000, 10_000][Math.min(failures++, 4)]!, controller.signal);
        } catch {
          return;
        }
      }
    },
    [history, receive],
  );

  useEffect(() => {
    if (!history || !id || saved?.enabled === false) return;
    const controller = new AbortController();
    active.current = controller;
    const epoch = ++generation.current;
    const running = latest.current?.detail?.active_turn_id ?? null;
    queueMicrotask(() => {
      if (!detached(controller, epoch)) setOwner(running);
    });
    observedId.current = running;
    if (running) void observe(running, controller, epoch);
    return () => {
      generation.current = epoch + 1;
      controller.abort();
      active.current?.abort();
    };
  }, [history, id, host, saved?.enabled, observe, setOwner]);

  useEffect(() => {
    if (!history || !id || saved?.enabled === false || submitting) return;
    const terminal = snapshots.find((row) => row.id === runningId.current && 'state' in row && row.state !== 'running');
    if (terminal) {
      if (observedId.current === terminal.id) active.current?.abort();
      observedId.current = null;
      queueMicrotask(() => {
        if (runningId.current === terminal.id) setOwner(null);
      });
    }
    if (!refreshedActiveId) return;
    if (observedId.current === refreshedActiveId) return;
    const known = snapshots.find((row) => row.id === refreshedActiveId);
    if (known && 'state' in known && known.state !== 'running') return;
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    observedId.current = refreshedActiveId;
    const epoch = generation.current;
    queueMicrotask(() => {
      if (!detached(controller, epoch)) setOwner(refreshedActiveId);
    });
    void observe(refreshedActiveId, controller, epoch);
  }, [history, id, saved?.enabled, submitting, refreshedActiveId, snapshots, observe, setOwner]);

  /** Preserve conflict ownership and expose only the existing submission error. */
  function failSubmission(failure: unknown, saved: SavedContext) {
    if (failure instanceof ApiError && failure.code === 'turn_busy') {
      setErrorSource('client');
      setError('A diagnosis is already running on this host.');
      saved.changed();
      return;
    }
    setErrorSource(failure instanceof ApiError ? 'server' : 'client');
    if (failure instanceof ApiError && failure.code === 'workspace_conflict') saved.conflict?.(failure.current);
    setError(
      failure instanceof ApiError
        ? failure.message
        : 'Could not submit the question. Check saved history before trying again.',
    );
  }

  /** Admit a question or exact saved clarification once, recovering a lost response through reads. */
  // eslint-disable-next-line complexity -- Keep admission and recovery in one async sequence to preserve ownership timing.
  async function submit(input: Omit<StartTurn, 'expected_revision'>, preservedDraft?: string, debugOptIn = false) {
    if (!history || !id || !saved || submittingRef.current || runningId.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setError('');
    setErrorSource('client');
    const epoch = generation.current;
    const debugEpoch = discardDebug();
    const capture = debugOptIn && debugAvailable && saved.debugVisible !== false && saved.enabled !== false;
    try {
      if (!(await saved.flush()) || generation.current !== epoch) return;
      active.current?.abort();
      const controller = new AbortController();
      active.current = controller;
      const target = input.target;
      if (target?.kind === 'container') await client.container(host, target.id, controller.signal);
      let snapshot: SavedTurn;
      try {
        const receipt = await history.startTurn(
          id,
          { ...input, expected_revision: saved.revision() } as StartTurn,
          controller.signal,
          ...(capture ? [true as const] : []),
        );
        snapshot = receipt.snapshot;
        if (capture && receipt.created && receipt.debugKey && !detached(controller, epoch))
          holdDebug(debugEpoch, snapshot.id, receipt.debugKey);
        if (receipt.created && !detached(controller, epoch)) hydratedObserver.current = controller;
      } catch (failure) {
        if (detached(controller, epoch)) return;
        if (failure instanceof ApiError) throw failure;
        const recovered = await history.investigation(id, controller.signal);
        const receipt = recovered.turns.items.find(
          (row): row is SavedTurn => 'submission_id' in row && row.submission_id === input.submission_id,
        );
        if (!receipt) throw failure;
        snapshot = receipt;
      }
      if (detached(controller, epoch)) return;
      const accepted = receive(snapshot, snapshot.id);
      if (accepted.state === 'running') setOwner(accepted.id);
      saved.changed();
      await saved.refresh();
      if (generation.current !== epoch) return;
      if (preservedDraft) await saved.restoreDraft?.(preservedDraft);
      if (accepted.state === 'running' && observedId.current !== accepted.id) {
        observedId.current = accepted.id;
        void observe(accepted.id, controller, epoch);
      }
    } catch (failure) {
      if (generation.current !== epoch) return;
      failSubmission(failure, saved);
    } finally {
      if (generation.current === epoch) {
        submittingRef.current = false;
        setSubmitting(false);
      }
    }
  }

  /** Start a new explicit question with fresh Docker evidence. */
  async function run(query: string, fresh = false, target?: DiagnosticTarget, debugOptIn = false) {
    if (!query.trim() || query.trim().length > 4000) return;
    await submit(
      {
        kind: 'question',
        query: query.trim(),
        target: target ?? null,
        model: selection ?? null,
        submission_id: crypto.randomUUID(),
      } as StartTurn,
      fresh ? saved?.draft : undefined,
      debugOptIn,
    );
  }

  /** Continue the saved original question with the parent revision and exact observed candidate. */
  async function chooseTarget(turnId: string, target: DiagnosticTarget) {
    const row = snapshots.find((snapshot): snapshot is SavedTurn => 'state' in snapshot && snapshot.id === turnId);
    const candidate = row?.selection?.candidates.find((value) => targetKey(value) === targetKey(target));
    if (!row || row.state !== 'awaiting_selection' || row.resolved_by_turn_id || !candidate) return;
    await submit({
      kind: 'clarification',
      clarification_of: row.id,
      expected_parent_revision: row.revision,
      target: candidate,
      model: selection ?? null,
      submission_id: crypto.randomUUID(),
    } as StartTurn);
  }

  /** Stop explicitly, retaining the authoritative terminal state returned by the server. */
  async function stop() {
    if (!history || !runningId.current) return;
    const target = runningId.current;
    const controller = active.current;
    const epoch = generation.current;
    try {
      const result = await history.cancelTurn(target);
      if (generation.current === epoch) {
        const accepted = receive(result, target);
        if (accepted.state !== 'running' && observedId.current === target && active.current === controller)
          controller?.abort();
        saved?.changed();
      }
    } catch {
      if (generation.current === epoch && active.current === controller && runningId.current === target)
        setError('Could not stop the diagnosis. Check the saved turn.');
    }
  }

  /** Load older answer snapshots independently of the model's limited context. */
  async function older() {
    if (!history || !id || !nextCursor || olderLoading) return;
    const epoch = generation.current;
    setOlderLoading(true);
    try {
      const page = await history.olderTurns(id, nextCursor, new AbortController().signal);
      if (generation.current !== epoch) return;
      commit(mergeTurnPage(committed.current, page.items, true));
      setNextCursor(page.next_cursor);
    } catch {
      if (generation.current === epoch) setError('Could not load older answers.');
    } finally {
      if (generation.current === epoch) setOlderLoading(false);
    }
  }

  return {
    turns: projectSavedTurns(snapshots),
    lastTarget: snapshots.reduce<DiagnosticTarget | undefined>(
      (target, row) => ('target' in row ? (row.target ?? target) : target),
      undefined,
    ),
    running: submitting || activeTurnId !== null,
    contextReading: (model?: ModelSelection) =>
      submitting && !activeTurnId ? { model } : savedContextReading(snapshots, activeTurnId, model),
    contextAnnouncements,
    debugAvailable,
    debugPreview,
    discardDebug,
    run,
    chooseTarget,
    stop,
    clear: () => {
      discardDebug();
      active.current?.abort();
      generation.current++;
      setOwner(null);
      setContextAnnouncements([]);
      commit([]);
    },
    example: (_answer: Answer, _query: string) => {
      void _answer;
      void _query;
    },
    error,
    errorSource,
    observing,
    older,
    nextCursor,
    olderLoading,
  };
}

/** Identify a supported snapshot by its exact accepted turn ID. */
function savedTurnById(snapshots: TurnPage['items'], id: string | null): SavedTurn | undefined {
  return snapshots.find((row): row is SavedTurn => row.id === id && 'state' in row);
}
import { useDebugTrace } from './useDebugTrace';
