import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ApiClient } from '../../../infrastructure/api/api';
import { ApiError } from '../../../shared/contracts/errors';
import { useSavedTurns, type SavedContext } from './useSavedTurns';
import { useWorkspace } from './useWorkspace';
import { useQuestionView } from './useQuestionView';
import type { DebugPreview, SavedTurn } from '../../../shared/contracts/investigation-contracts';

/** Supply a complete safe snapshot while varying only behavior relevant to the case. */
function snapshot(changes: Partial<SavedTurn> = {}): SavedTurn {
  return {
    schema_version: 1,
    id: crypto.randomUUID(),
    investigation_id: '11111111-1111-4111-8111-111111111111',
    actor: 'operator',
    host: 'local',
    submission_id: crypto.randomUUID(),
    request_id: 'originating-request',
    query: 'Original question',
    target: null,
    model: null,
    clarification_of: null,
    resolved_by_turn_id: null,
    state: 'completed',
    revision: 2,
    created_at: '2026-11-04T12:00:00Z',
    updated_at: '2026-11-04T12:00:00Z',
    finished_at: '2026-11-04T12:00:00Z',
    progress: [],
    progress_truncated: false,
    trace: [],
    answer: null,
    selection: null,
    error: null,
    ...changes,
  };
}

/** Bind a safe archive and revision controls without starting any background work. */
function context(items: SavedTurn[]): SavedContext {
  const row = items[0] ?? snapshot();
  return {
    detail: {
      id: row.investigation_id,
      host: row.host,
      title: row.query,
      created_at: row.created_at,
      updated_at: row.updated_at,
      active_turn_id: items.find((turn) => turn.state === 'running')?.id ?? null,
      turn_count: items.length,
      workspace: { revision: 4, draft: 'My draft', target: null, selected_container: null, view: 'diagnostics' },
      turns: { items, next_cursor: null },
    },
    flush: async () => true,
    revision: () => 4,
    refresh: async () => {},
    changed: () => {},
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it('claims a terminal admission once without attaching an observer', async () => {
  const api = new ApiClient();
  vi.spyOn(api, 'modelDebugAvailable').mockResolvedValue(true);
  const terminal = snapshot();
  const key = 'k'.repeat(43);
  const start = vi.spyOn(api, 'startTurn').mockResolvedValue({ snapshot: terminal, created: true, debugKey: key });
  const observe = vi.spyOn(api, 'observeTurn');
  const preview = { turn_id: terminal.id, steps: {}, truncated: false };
  const claim = vi.spyOn(api, 'consumeDebugTrace').mockResolvedValue(preview);
  const { result, rerender } = renderHook(({ saved }) => useSavedTurns(api, 'local', undefined, saved), {
    initialProps: { saved: context([]) },
  });
  await waitFor(() => expect(result.current.debugAvailable).toBe(true));
  await act(async () => result.current.run('Original question', false, undefined, true));
  await act(async () => rerender({ saved: context([terminal]) }));
  expect(result.current.debugPreview).toEqual(preview);
  expect(start.mock.calls[0]?.[3]).toBe(true);
  expect(claim).toHaveBeenCalledExactlyOnceWith(terminal.id, key, expect.any(AbortSignal));
  expect(observe).not.toHaveBeenCalled();
});

it.each(['observation', 'recovery read', 'Stop'] as const)(
  'claims an existing key on terminal %s',
  async (delivery) => {
    const api = new ApiClient();
    vi.spyOn(api, 'modelDebugAvailable').mockResolvedValue(true);
    const running = snapshot({ state: 'running', revision: 0, finished_at: null });
    const terminal = snapshot({ id: running.id, state: delivery === 'Stop' ? 'stopped' : 'completed' });
    const key = 'k'.repeat(43);
    const preview: DebugPreview = { turn_id: terminal.id, steps: {}, truncated: false };
    vi.spyOn(api, 'startTurn').mockResolvedValue({ snapshot: running, created: true, debugKey: key });
    vi.spyOn(api, 'turn').mockResolvedValue(delivery === 'recovery read' ? terminal : running);
    vi.spyOn(api, 'cancelTurn').mockResolvedValue(terminal);
    const observe = vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, receive, signal) => {
      if (delivery === 'observation') {
        receive(terminal);
        receive(terminal);
        return;
      }
      await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
    });
    const claim = vi.spyOn(api, 'consumeDebugTrace').mockResolvedValue(preview);
    const saved = context([]);
    const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));
    await waitFor(() => expect(result.current.debugAvailable).toBe(true));
    await act(async () => result.current.run('Original question', false, undefined, true));
    if (delivery === 'Stop') {
      await waitFor(() => expect(observe).toHaveBeenCalledOnce());
      await act(async () => result.current.stop());
    }
    await waitFor(() => expect(result.current.debugPreview).toEqual(preview));
    expect(claim).toHaveBeenCalledExactlyOnceWith(terminal.id, key, expect.any(AbortSignal));
    expect(claim.mock.calls[0]?.[2].aborted).toBe(false);
  },
);

it('discards a late acceptance key when the operator hides and reopens the investigation', async () => {
  const api = new ApiClient();
  vi.spyOn(api, 'modelDebugAvailable').mockResolvedValue(true);
  const terminal = snapshot();
  const key = 'k'.repeat(43);
  let accept!: () => void;
  const start = vi.spyOn(api, 'startTurn').mockImplementation(
    () =>
      new Promise((resolve) => {
        accept = () => resolve({ snapshot: terminal, created: true, debugKey: key });
      }),
  );
  const claim = vi.spyOn(api, 'consumeDebugTrace');
  const saved = context([]);
  const { result, rerender } = renderHook(
    ({ visible }) => useSavedTurns(api, 'local', undefined, { ...saved, debugVisible: visible }),
    {
      initialProps: { visible: true },
    },
  );
  await waitFor(() => expect(result.current.debugAvailable).toBe(true));
  let submitting!: Promise<void>;
  act(() => {
    submitting = result.current.run('Original question', false, undefined, true);
  });
  await waitFor(() => expect(start).toHaveBeenCalledOnce());
  await act(async () => rerender({ visible: false }));
  await act(async () => rerender({ visible: true }));
  await act(async () => {
    accept();
    await submitting;
  });
  expect(claim).not.toHaveBeenCalled();
  expect(result.current.turns[0]?.state).toBe('completed');
});

it('drops a preview receipt once the container overview hides its investigation', async () => {
  const api = new ApiClient();
  vi.spyOn(api, 'modelDebugAvailable').mockResolvedValue(true);
  const terminal = snapshot();
  const key = 'k'.repeat(43);
  vi.spyOn(api, 'startTurn').mockResolvedValue({ snapshot: terminal, created: true, debugKey: key });
  const claim = vi.spyOn(api, 'consumeDebugTrace');
  let resolve!: (preview: DebugPreview) => void;
  claim.mockImplementation(() => new Promise((resolvePreview) => (resolve = resolvePreview)));
  const saved = context([]);
  const { result, rerender } = renderHook(
    ({ visible }) => useSavedTurns(api, 'local', undefined, { ...saved, debugVisible: visible }),
    {
      initialProps: { visible: true },
    },
  );
  await waitFor(() => expect(result.current.debugAvailable).toBe(true));
  await act(async () => result.current.run('Original question', false, undefined, true));
  const signal = claim.mock.calls[0]?.[2];
  await act(async () => rerender({ visible: false }));
  expect(signal?.aborted).toBe(true);
  await act(async () => resolve({ turn_id: terminal.id, steps: {}, truncated: false }));
  await act(async () => rerender({ visible: true }));
  expect(result.current.debugPreview).toBeUndefined();
  expect(result.current.turns[0]?.state).toBe('completed');
});

it('adopts a refreshed running turn once and stops that exact turn without submitting', async () => {
  const api = new ApiClient();
  const previous = snapshot();
  const running = snapshot({ state: 'running', revision: 0, finished_at: null });
  const reads: string[] = [];
  const observers: string[] = [];
  const cancellations: string[] = [];
  vi.spyOn(api, 'turn').mockImplementation(async (id) => {
    reads.push(id);
    return running;
  });
  vi.spyOn(api, 'observeTurn').mockImplementation(async (id, _receive, signal) => {
    observers.push(id);
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  vi.spyOn(api, 'cancelTurn').mockImplementation(async (id) => {
    cancellations.push(id);
    return { ...running, state: 'stopped', revision: 1 };
  });
  const post = vi.spyOn(api, 'startTurn');
  const { result, rerender } = renderHook(({ saved }) => useSavedTurns(api, 'local', undefined, saved), {
    initialProps: { saved: context([previous]) },
  });
  await act(async () => {
    rerender({ saved: context([previous, running]) });
  });
  await waitFor(() => expect(result.current.running).toBe(true));
  await act(async () => {
    rerender({ saved: context([previous, running]) });
    await result.current.stop();
  });
  expect({ reads, observers, cancellations }).toEqual({
    reads: [running.id],
    observers: [running.id],
    cancellations: [running.id],
  });
  expect(result.current.running).toBe(false);
  expect(post).not.toHaveBeenCalled();
});

it('opens an older question in the current chat without detaching its running turn', async () => {
  const api = new ApiClient();
  const older = snapshot({ query: 'Can the worker connect to the database?', state: 'awaiting_selection' });
  const running = snapshot({ query: 'Current diagnosis', state: 'running', revision: 0, finished_at: null });
  const archive = context([running]).detail!;
  vi.spyOn(api, 'actorWorkspace').mockResolvedValue({
    revision: 0,
    last_investigation_id: archive.id,
    host: 'local',
    model: null,
  });
  const reads = vi.spyOn(api, 'investigation').mockResolvedValue(archive);
  vi.spyOn(api, 'saveActorWorkspace').mockResolvedValue({
    revision: 1,
    last_investigation_id: archive.id,
    host: 'local',
    model: null,
  });
  let publish!: (row: SavedTurn) => void;
  const match = new Promise<SavedTurn>((resolve) => {
    publish = resolve;
  });
  const turns = vi.spyOn(api, 'turn').mockImplementation((id) => (id === older.id ? match : Promise.resolve(running)));
  const observe = vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, _receive, signal) => {
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  const { result } = renderHook(() => {
    const workspace = useWorkspace(api);
    const saved = useSavedTurns(api, 'local', undefined, {
      ...workspace,
      enabled: !workspace.loading,
      conflict: workspace.conflictWith,
      changed: () => {},
    });
    return { workspace, saved, display: useQuestionView(saved.turns, workspace.searchTurn) };
  });
  await waitFor(() => expect(observe).toHaveBeenCalledOnce());

  let opening!: Promise<boolean>;
  act(() => {
    opening = result.current.workspace.openResult(archive.id, older.id);
  });
  await waitFor(() => expect(turns.mock.calls.some(([id]) => id === older.id)).toBe(true));
  expect(result.current.workspace.loading).toBe(false);
  expect(observe.mock.calls[0]?.[2].aborted).toBe(false);
  await act(async () => {
    publish(older);
    await opening;
  });
  expect(reads).toHaveBeenCalledOnce();
  expect(result.current.workspace.draft).toBe('My draft');
  expect(result.current.display.turn?.query).toBe(older.query);
  expect(result.current.display.readOnlyAnchor).toBe(true);
  expect(result.current.saved.running).toBe(true);
  act(() => result.current.display.chooseView());
  expect(result.current.display.turn?.query).toBe(running.query);
});

it('keeps one observer when local acceptance refreshes the active turn identity', async () => {
  const api = new ApiClient();
  const running = snapshot({ state: 'running', revision: 0, finished_at: null });
  const saved = context([]);
  const post = vi.spyOn(api, 'startTurn').mockResolvedValue({ snapshot: running, created: true });
  const reads = vi.spyOn(api, 'turn').mockResolvedValue(running);
  const observers = vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, _receive, signal) => {
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  const { result, rerender } = renderHook(({ current }) => useSavedTurns(api, 'local', undefined, current), {
    initialProps: { current: saved },
  });
  saved.refresh = async () => {
    rerender({ current: { ...saved, detail: context([running]).detail } });
  };
  await act(async () => {
    await result.current.run('Original question');
  });
  expect(post).toHaveBeenCalledTimes(1);
  expect(reads).toHaveBeenCalledTimes(1);
  expect(observers).toHaveBeenCalledTimes(1);
  expect(result.current.running).toBe(true);
});

it('keeps observing the same turn when its explicit Stop request fails', async () => {
  const api = new ApiClient();
  const running = snapshot({ state: 'running', revision: 0, finished_at: null });
  vi.spyOn(api, 'turn').mockResolvedValue(running);
  let observerSignal: AbortSignal | undefined;
  const observer = vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, _receive, signal) => {
    observerSignal = signal;
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  const cancel = vi.spyOn(api, 'cancelTurn').mockRejectedValue(new TypeError('Stop response unavailable'));
  const submissions = vi.spyOn(api, 'startTurn');
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, context([running])));

  await waitFor(() => expect(observer).toHaveBeenCalledOnce());
  await act(async () => {
    await result.current.stop();
  });
  expect(cancel).toHaveBeenCalledOnce();
  expect(cancel.mock.calls[0]?.[0]).toBe(running.id);
  expect(observerSignal?.aborted).toBe(false);
  expect(result.current.running).toBe(true);
  expect(result.current.error).toBe('Could not stop the diagnosis. Check the saved turn.');
  expect(submissions).not.toHaveBeenCalled();
});

it('keeps cancellation ownership on a newer refreshed turn when an older Stop response arrives late', async () => {
  const api = new ApiClient();
  const first = snapshot({ state: 'running', revision: 0, finished_at: null });
  const second = snapshot({ state: 'running', revision: 0, finished_at: null });
  const reads: string[] = [];
  vi.spyOn(api, 'turn').mockImplementation(async (id) => {
    reads.push(id);
    return id === first.id ? first : second;
  });
  let secondSignal: AbortSignal | undefined;
  vi.spyOn(api, 'observeTurn').mockImplementation(async (id, _receive, signal) => {
    if (id === second.id) secondSignal = signal;
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  let finish: (row: SavedTurn) => void = () => {};
  const cancellations: string[] = [];
  vi.spyOn(api, 'cancelTurn').mockImplementation(async (id) => {
    cancellations.push(id);
    if (id === first.id)
      return new Promise((resolve) => {
        finish = resolve;
      });
    return { ...second, state: 'stopped', revision: 1 };
  });
  const { result, rerender } = renderHook(({ saved }) => useSavedTurns(api, 'local', undefined, saved), {
    initialProps: { saved: context([first]) },
  });
  await waitFor(() => expect(reads).toEqual([first.id]));
  let stopping: Promise<void>;
  act(() => {
    stopping = result.current.stop();
  });
  await act(async () => {
    rerender({ saved: context([{ ...first, state: 'stopped', revision: 1 }, second]) });
  });
  await waitFor(() => expect(reads).toEqual([first.id, second.id]));
  await waitFor(() => expect(secondSignal).toBeDefined());
  await act(async () => {
    finish({ ...first, state: 'stopped', revision: 1 });
    await stopping!;
  });
  expect(secondSignal?.aborted).toBe(false);
  expect(result.current.running).toBe(true);
  await act(async () => {
    await result.current.stop();
  });
  expect(cancellations).toEqual([first.id, second.id]);
});

it.each([false, true])('keeps a pending local submission when an older Stop settles (failure=%s)', async (fails) => {
  const api = new ApiClient();
  const first = snapshot({ state: 'running', revision: 0, finished_at: null });
  const terminal = { ...first, state: 'completed' as const, revision: 1 };
  const second = snapshot({ state: 'running', revision: 0, finished_at: null, query: 'Next question' });
  vi.spyOn(api, 'turn').mockImplementation(async (id) => (id === first.id ? first : second));
  let publish!: (row: SavedTurn) => void;
  const observe = vi.spyOn(api, 'observeTurn').mockImplementation(async (id, receive, signal) => {
    if (id === first.id) publish = receive;
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  let settleStop!: () => void;
  vi.spyOn(api, 'cancelTurn').mockImplementation(
    () =>
      new Promise((resolve, reject) => {
        settleStop = () => {
          if (fails) reject(new Error('Old Stop failed'));
          else resolve(terminal);
        };
      }),
  );
  let accept!: () => void;
  const submit = vi.spyOn(api, 'startTurn').mockImplementation(
    () =>
      new Promise((resolve) => {
        accept = () => resolve({ snapshot: second, created: true });
      }),
  );
  const saved = context([first]);
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));
  await waitFor(() => expect(observe).toHaveBeenCalledOnce());
  let stopping!: Promise<void>;
  act(() => {
    stopping = result.current.stop();
  });
  await act(async () => publish(terminal));
  expect(result.current.running).toBe(false);
  let starting!: Promise<void>;
  act(() => {
    starting = result.current.run(second.query);
  });
  await waitFor(() => expect(submit).toHaveBeenCalledOnce());
  await act(async () => {
    settleStop();
    await stopping;
  });
  expect(submit.mock.calls[0]?.[2].aborted).toBe(false);
  expect(result.current.error).toBe('');
  await act(async () => {
    accept();
    await starting;
  });
  await waitFor(() => expect(observe.mock.calls[1]?.[0]).toBe(second.id));
  expect(result.current.running).toBe(true);
});

it('preserves server-authored admission errors even when their text matches local copy', async () => {
  const api = new ApiClient();
  vi.spyOn(api, 'startTurn').mockRejectedValue(
    new ApiError('Observation disconnected. Reconnecting to the saved turn.', 'admission_failed'),
  );
  const saved = context([]);
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));
  await act(async () => {
    await result.current.run('Original question');
  });
  expect(result.current.errorSource).toBe('server');
});

it('groups nested clarification attempts under one original question', () => {
  const parent = snapshot({ state: 'awaiting_selection' });
  const child = snapshot({ clarification_of: parent.id, state: 'awaiting_selection' });
  const final = snapshot({ clarification_of: child.id });
  const { result } = renderHook(() =>
    useSavedTurns(new ApiClient(), 'local', undefined, context([parent, child, final])),
  );
  expect(result.current.turns).toHaveLength(1);
  expect(result.current.turns[0]?.attempts).toHaveLength(3);
});

it('uses a late clarification as the latest target even when its question is shown above others', () => {
  const group = { kind: 'compose', name: 'commerce' } as const;
  const parent = snapshot({ state: 'awaiting_selection' });
  const container = snapshot({ target: { kind: 'container', id: 'a'.repeat(64), name: 'payments-api' } });
  const clarification = snapshot({ clarification_of: parent.id, target: group });
  const { result } = renderHook(() =>
    useSavedTurns(new ApiClient(), 'local', undefined, context([parent, container, clarification])),
  );
  expect(result.current.turns.at(-1)?.id).toBe(container.id);
  expect(result.current.lastTarget).toEqual(group);
});

it('keeps an unsupported saved answer visible without discarding supported history', () => {
  const api = new ApiClient();
  const supported = snapshot();
  const saved = context([supported]);
  saved.detail = {
    ...saved.detail!,
    turns: { items: [{ id: 'unsupported-answer', code: 'history_unsupported' }, supported], next_cursor: null },
  };
  const submissions = vi.spyOn(api, 'startTurn');
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));

  expect(result.current.turns).toHaveLength(2);
  expect(result.current.turns[0]).toMatchObject({
    id: 'unsupported-answer',
    state: 'failed',
    code: 'history_unsupported',
    error: 'This saved answer uses an unsupported schema.',
  });
  expect(result.current.turns[1]).toMatchObject({ id: supported.id, query: supported.query });
  expect(submissions).not.toHaveBeenCalled();
});

it('retains saved answers and retries the same cursor when loading older history fails', async () => {
  const api = new ApiClient();
  const existing = snapshot();
  const earlier = snapshot({ query: 'An older question', created_at: '2026-11-03T12:00:00Z' });
  const saved = context([existing]);
  saved.detail = { ...saved.detail!, turns: { items: [existing], next_cursor: 'older-page' } };
  const older = vi
    .spyOn(api, 'olderTurns')
    .mockRejectedValueOnce(new TypeError('Read unavailable'))
    .mockResolvedValueOnce({ items: [earlier, existing], next_cursor: null });
  const submissions = vi.spyOn(api, 'startTurn');
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));

  await act(async () => {
    await result.current.older();
  });

  expect(older).toHaveBeenCalledOnce();
  expect(result.current.turns[0]).toMatchObject({ id: existing.id, query: existing.query });
  expect(result.current.nextCursor).toBe('older-page');
  expect(result.current.olderLoading).toBe(false);
  expect(result.current.error).toBe('Could not load older answers.');

  await act(() => result.current.older());
  expect(older.mock.calls.map(([id, cursor]) => [id, cursor])).toEqual([
    [existing.investigation_id, 'older-page'],
    [existing.investigation_id, 'older-page'],
  ]);
  expect(result.current.turns.map((turn) => turn.query)).toEqual([earlier.query, existing.query]);
  expect(result.current.nextCursor).toBeNull();
  expect(submissions).not.toHaveBeenCalled();
});

it('reconnects a dropped snapshot stream by reading the same turn without submitting again', async () => {
  vi.useFakeTimers();
  const running = snapshot({ state: 'running', revision: 1, finished_at: null });
  const progress = { ...running, revision: 2 };
  const completed = {
    ...running,
    state: 'completed',
    revision: 3,
    finished_at: running.created_at,
    context_budget: contextBudget,
  };
  const route = `/api/v1/turns/${running.id}`;
  const query = '?include_context_budget=true';
  const fetcher = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json(running))
    .mockResolvedValueOnce(
      new Response(`: heartbeat\r\n\r\nevent: turn.snapshot\r\nid: 2\r\ndata: ${JSON.stringify(progress)}\r\n\r\n`, {
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    )
    .mockResolvedValueOnce(Response.json(completed));
  const api = new ApiClient('/api/v1', 'token', fetcher);
  const saved = { ...context([running]), changed: vi.fn() };
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));

  await act(async () => vi.advanceTimersByTimeAsync(0));
  expect(result.current.error).toMatch(/reconnecting to the saved turn/i);
  expect(result.current.running).toBe(true);

  await act(async () => vi.advanceTimersByTimeAsync(1_000));
  expect(fetcher.mock.calls.map(([url, init]) => [url, init?.method ?? 'GET'])).toEqual([
    [route + query, 'GET'],
    [`${route}/events${query}`, 'GET'],
    [route + query, 'GET'],
  ]);
  expect(result.current.running).toBe(false);
  expect(result.current.turns[0]?.attempts).toEqual([completed]);
  expect(result.current.error).toBe('');
  expect(saved.changed).toHaveBeenCalledOnce();
});

const contextBudget = {
  used_tokens: 11_800,
  window_tokens: 16_384,
  scope: 'total',
  measurement: 'provider',
  state: 'ready',
  last_context_change: null,
} as const;

it('enriches a missing same-revision budget without replacing another field or losing the active owner', async () => {
  const api = new ApiClient();
  const running = snapshot({ state: 'running', revision: 1, finished_at: null });
  const refreshed = {
    ...running,
    query: 'Ignore this duplicate field',
    context_budget: contextBudget,
  };
  vi.spyOn(api, 'turn').mockResolvedValue(refreshed);
  let publish!: (row: SavedTurn) => void;
  const observe = vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, receive, signal) => {
    publish = receive;
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  const cancel = vi.spyOn(api, 'cancelTurn').mockResolvedValue({ ...running, state: 'stopped', revision: 3 });
  const { result, rerender } = renderHook(({ saved }) => useSavedTurns(api, 'local', undefined, saved), {
    initialProps: { saved: context([running]) },
  });
  await waitFor(() => expect(observe).toHaveBeenCalledOnce());
  expect(result.current.turns[0]?.attempts).toEqual([{ ...running, context_budget: contextBudget }]);

  const updatedBudget = { ...contextBudget, used_tokens: 12_000 };
  const updated = { ...running, revision: 2, context_budget: updatedBudget };
  await act(async () => {
    publish(updated);
    publish({ ...running, state: 'completed', finished_at: running.created_at });
    publish({ ...running, revision: 2 });
    publish({ ...running, revision: 2, context_budget: { ...contextBudget, used_tokens: 1 } });
    rerender({ saved: context([refreshed, { ...running, revision: 2 }]) });
  });
  expect(result.current.turns[0]?.attempts).toEqual([updated]);
  expect(result.current.running).toBe(true);
  await act(() => result.current.stop());
  expect(cancel).toHaveBeenCalledExactlyOnceWith(running.id);
  expect(result.current.running).toBe(false);
  expect(result.current.turns[0]?.attempts).toEqual([{ ...updated, state: 'stopped', revision: 3 }]);

  const enrichedTerminal = {
    ...running,
    state: 'stopped' as const,
    revision: 3,
    query: 'Ignore this duplicate terminal field',
    context_budget: { ...contextBudget, used_tokens: 13_000 },
  };
  await act(async () => {
    rerender({ saved: context([enrichedTerminal]) });
  });
  expect(result.current.turns[0]?.attempts).toEqual([{ ...enrichedTerminal, query: running.query }]);
});

it('announces a new active context change from a refreshed detail without replaying the restored change', async () => {
  const api = new ApiClient();
  const started = snapshot({ state: 'running', revision: 1, finished_at: null });
  const change = { sequence: 1, kind: 'summarized', before_tokens: 11_800, after_tokens: 6_000 } as const;
  const restored = { ...started, context_budget: { ...contextBudget, last_context_change: change } };
  const nextChange = { ...change, sequence: 2 };
  const changed = { ...restored, revision: 2, context_budget: { ...contextBudget, last_context_change: nextChange } };
  vi.spyOn(api, 'turn').mockResolvedValue(restored);
  let publish!: (row: SavedTurn) => void;
  vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, receive, signal) => {
    publish = receive;
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  const { result, rerender } = renderHook(({ saved }) => useSavedTurns(api, 'local', undefined, saved), {
    initialProps: { saved: context([restored]) },
  });
  await waitFor(() => expect(result.current.observing).toBe(true));
  expect(result.current.contextAnnouncements).toEqual([]);
  await act(async () => {
    rerender({ saved: context([changed]) });
  });
  const announcements = result.current.contextAnnouncements;
  expect(announcements).toEqual([{ turnId: changed.id, change: nextChange }]);
  await act(async () => publish({ ...changed, revision: 3 }));
  expect(result.current.contextAnnouncements).toBe(announcements);
});

it.each([undefined, 0, 1])('uses baseline %s to decide whether the first active read announces', async (baseline) => {
  const api = new ApiClient();
  const change = { sequence: 1, kind: 'summarized', before_tokens: 11_800, after_tokens: 6_000 } as const;
  const priorBudget =
    baseline === undefined ? undefined : { ...contextBudget, last_context_change: baseline ? change : null };
  const restored = {
    ...snapshot({ state: 'running', revision: 1, finished_at: null }),
    context_budget: priorBudget,
  };
  const nextChange = { ...change, sequence: (baseline ?? 0) + 1 };
  vi.spyOn(api, 'turn').mockResolvedValue({
    ...restored,
    revision: 2,
    context_budget: { ...contextBudget, last_context_change: nextChange },
  });
  vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, _receive, signal) => {
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  const saved = context([restored]);
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));
  await waitFor(() => expect(result.current.observing).toBe(true));
  const expected = baseline === undefined ? [] : [{ turnId: restored.id, change: nextChange }];
  expect(result.current.contextAnnouncements).toEqual(expected);
});

it('keeps distinct context changes received within one batch', async () => {
  const api = new ApiClient();
  const running = snapshot({ state: 'running', revision: 1, finished_at: null });
  vi.spyOn(api, 'turn').mockResolvedValue(running);
  let publish!: (row: SavedTurn) => void;
  vi.spyOn(api, 'observeTurn').mockImplementation(async (_id, receive, signal) => {
    publish = receive;
    await new Promise<void>((resolve) => signal.addEventListener('abort', () => resolve(), { once: true }));
  });
  const saved = context([running]);
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));
  await waitFor(() => expect(result.current.observing).toBe(true));
  const first = { sequence: 1, kind: 'summarized', before_tokens: 12_000, after_tokens: 6_000 } as const;
  const second = { ...first, sequence: 2, kind: 'trimmed', after_tokens: 4_000 } as const;
  await act(async () => {
    publish({ ...running, revision: 2, context_budget: { ...contextBudget, last_context_change: first } });
    publish({ ...running, revision: 3, context_budget: { ...contextBudget, last_context_change: second } });
  });
  expect(result.current.contextAnnouncements).toEqual([
    { turnId: running.id, change: first },
    { turnId: running.id, change: second },
  ]);
});

it.each([
  ['foreign turn', '2', false, 'Turn response is outside the selected scope.'],
  ['wrong revision', '1', true, 'Unsupported observation revision.'],
] as const)('rejects an observation frame with a %s', async (_case, revision, owned, message) => {
  const active = snapshot({ state: 'running', revision: 1 });
  const update = snapshot({ ...(owned ? { id: active.id } : {}), revision: 2 });
  const client = new ApiClient(
    '/api/v1',
    'token',
    async () =>
      new Response(`event: turn.snapshot\nid: ${revision}\ndata: ${JSON.stringify(update)}\n\n`, {
        headers: { 'Content-Type': 'text/event-stream' },
      }),
  );
  const receive = vi.fn();
  await expect(client.observeTurn(active.id, receive, new AbortController().signal)).rejects.toThrow(message);
  expect(receive).not.toHaveBeenCalled();
});

it('rejects a saved chat or older page containing another scope’s answer', async () => {
  const owned = snapshot();
  const archive = context([owned]).detail!;
  const otherChat = { ...owned, investigation_id: crypto.randomUUID() };
  const otherHost = { ...owned, host: 'other-host' };
  const fetcher = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json({ ...archive, turns: { items: [otherHost], next_cursor: null } }))
    .mockResolvedValueOnce(Response.json({ items: [otherChat], next_cursor: null }));
  const client = new ApiClient('/api/v1', 'token', fetcher);
  const signal = new AbortController().signal;
  await expect(client.investigation(archive.id, signal)).rejects.toThrow(
    'History response is outside the selected scope.',
  );
  await expect(client.olderTurns(archive.id, 'opaque+/cursor', signal)).rejects.toThrow(
    'History response is outside the selected scope.',
  );
  expect(fetcher.mock.calls[1]?.[0]).toBe(
    `/api/v1/investigations/${archive.id}/turns?limit=20&before=opaque%2B%2Fcursor&include_context_budget=true`,
  );
});

it('accepts a terminal snapshot from the existing stream without polling or submitting again', async () => {
  const running = snapshot({ state: 'running', revision: 1, finished_at: null });
  const terminal = { ...running, state: 'completed', revision: 2, finished_at: running.created_at };
  const fetcher = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json(running))
    .mockResolvedValueOnce(
      new Response(`event: turn.snapshot\nid: 2\ndata: ${JSON.stringify(terminal)}\n\n`, {
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    );
  const api = new ApiClient('/api/v1', 'token', fetcher);
  const saved = { ...context([running]), changed: vi.fn() };
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));
  await waitFor(() => expect(result.current.running).toBe(false));
  expect(result.current.turns[0]?.state).toBe('completed');
  expect(result.current.error).toBe('');
  expect(saved.changed).toHaveBeenCalledOnce();
  expect(fetcher.mock.calls.map(([url, init]) => [url, init?.method ?? 'GET'])).toEqual([
    [`/api/v1/turns/${running.id}?include_context_budget=true`, 'GET'],
    [`/api/v1/turns/${running.id}/events?include_context_budget=true`, 'GET'],
  ]);
});

it.each(['turn_busy', 'workspace_conflict'])(
  'keeps the draft after the server rejects admission with %s',
  async (code) => {
    const api = new ApiClient();
    const current = { revision: 5, draft: 'Another tab’s draft' };
    const admission = vi
      .spyOn(api, 'startTurn')
      .mockRejectedValue(new ApiError('Admission refused', code, 'request-id', 'server', 409, current));
    const reload = vi.spyOn(api, 'investigation');
    const saved = { ...context([]), conflict: vi.fn(), changed: vi.fn(), restoreDraft: vi.fn() };
    const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));

    await act(() => result.current.run('My draft'));
    expect(admission).toHaveBeenCalledOnce();
    expect(result.current.turns).toEqual([]);
    expect(result.current.running).toBe(false);
    expect(reload).not.toHaveBeenCalled();
    expect(saved.restoreDraft).not.toHaveBeenCalled();
    if (code === 'workspace_conflict') {
      expect(saved.conflict).toHaveBeenCalledWith(current);
      expect(result.current.error).toBe('Admission refused');
    } else {
      expect(saved.changed).toHaveBeenCalledOnce();
      expect(saved.conflict).not.toHaveBeenCalled();
      expect(result.current.error).toBe('A diagnosis is already running on this host.');
    }
  },
);

it('posts clarification without replacement text and retains parent compare-and-swap', async () => {
  const api = new ApiClient();
  const target = { kind: 'compose' as const, name: 'shop' };
  const parent = snapshot({ state: 'awaiting_selection', selection: { candidates: [target] } });
  const child = snapshot({ clarification_of: parent.id, target });
  let input: unknown;
  vi.spyOn(api, 'startTurn').mockImplementation(async (_id, body) => {
    input = body;
    return { snapshot: child, created: true };
  });
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, context([parent])));
  await act(async () => {
    await result.current.chooseTarget(parent.id, target);
  });
  expect(input).toEqual({
    kind: 'clarification',
    clarification_of: parent.id,
    expected_parent_revision: parent.revision,
    expected_revision: 4,
    target,
    model: null,
    submission_id: expect.any(String) as unknown,
  });
  expect(result.current.turns).toHaveLength(1);
});

it('recovers a lost acceptance response through an owned read without posting again', async () => {
  const api = new ApiClient();
  let accepted = snapshot();
  let submissions = 0;
  vi.spyOn(api, 'startTurn').mockImplementation(async (_id, body) => {
    submissions++;
    accepted = { ...accepted, submission_id: body.submission_id };
    throw new TypeError('Lost response');
  });
  vi.spyOn(api, 'investigation').mockImplementation(async () => context([accepted]).detail!);
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, context([])));
  await act(async () => {
    await result.current.run('Original question');
  });
  expect(submissions).toBe(1);
  expect(result.current.turns[0]?.serverTurnId).toBe(accepted.id);
});

it('reports an unresolved lost acceptance without submitting again or observing another turn', async () => {
  vi.useFakeTimers();
  const api = new ApiClient();
  const saved = context([]);
  const submissions = vi.spyOn(api, 'startTurn').mockRejectedValue(new TypeError('Lost response'));
  const reads = vi.spyOn(api, 'investigation').mockResolvedValue(saved.detail!);
  const observations = vi.spyOn(api, 'observeTurn');
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, saved));

  await act(async () => {
    await result.current.run('Original question');
    await vi.advanceTimersByTimeAsync(30_000);
  });

  expect(submissions).toHaveBeenCalledOnce();
  expect(reads).toHaveBeenCalledOnce();
  expect(observations).not.toHaveBeenCalled();
  expect(result.current.turns).toEqual([]);
  expect(result.current.errorSource).toBe('client');
  expect(result.current.error).toBe('Could not submit the question. Check saved history before trying again.');
  expect(saved.detail?.workspace.draft).toBe('My draft');
});

it('preserves the live workspace draft when recovery finds an unrelated submission', async () => {
  const api = new ApiClient();
  const initial = context([]).detail!;
  const unrelated = snapshot();
  const recovered = { ...initial, turns: { items: [unrelated], next_cursor: null }, turn_count: 1 };
  vi.spyOn(api, 'actorWorkspace').mockResolvedValue({
    revision: 0,
    last_investigation_id: initial.id,
    host: 'local',
    model: null,
  });
  const reads = vi.spyOn(api, 'investigation').mockResolvedValueOnce(initial).mockResolvedValue(recovered);
  const writes = vi.spyOn(api, 'saveWorkspace').mockImplementation(async (_id, revision, changes) => ({
    ...initial.workspace,
    ...changes,
    revision: revision + 1,
  }));
  const submissions = vi.spyOn(api, 'startTurn').mockRejectedValue(new TypeError('Lost response'));
  const observations = vi.spyOn(api, 'observeTurn');
  const { result } = renderHook(() => {
    const workspace = useWorkspace(api);
    const turns = useSavedTurns(api, 'local', undefined, {
      ...workspace,
      enabled: !workspace.loading,
      conflict: workspace.conflictWith,
      changed: () => {},
    });
    return { workspace, turns };
  });
  await waitFor(() => expect(result.current.workspace.ready).toBe(true));
  vi.useFakeTimers();
  act(() => result.current.workspace.setDraft('Live unsent draft'));
  await act(async () => {
    await result.current.turns.run('Original question');
    await vi.advanceTimersByTimeAsync(30_000);
  });
  expect(submissions).toHaveBeenCalledOnce();
  expect(submissions.mock.calls[0]?.[1].submission_id).not.toBe(unrelated.submission_id);
  expect(reads).toHaveBeenCalledTimes(2); // bootstrap and one recovery read
  expect(observations).not.toHaveBeenCalled();
  expect(writes).toHaveBeenCalledWith(initial.id, 4, { draft: 'Live unsent draft' });
  expect(result.current.workspace.draft).toBe('Live unsent draft');
  expect(result.current.turns.turns).toEqual([]);
  expect(result.current.turns.errorSource).toBe('client');
  expect(result.current.turns.error).toBe('Could not submit the question. Check saved history before trying again.');
});

it('waits for both visibility and connectivity before reading the existing running turn', async () => {
  const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  const api = new ApiClient();
  const running = snapshot({ state: 'running', revision: 0, finished_at: null });
  const reads = vi.spyOn(api, 'turn').mockResolvedValue({ ...running, state: 'completed', revision: 1 });
  const submissions = vi.spyOn(api, 'startTurn');
  renderHook(() => useSavedTurns(api, 'local', undefined, context([running])));

  await act(async () => {});
  expect(reads).not.toHaveBeenCalled();
  online.mockReturnValue(true);
  await act(async () => {
    window.dispatchEvent(new Event('online'));
  });
  expect(reads).not.toHaveBeenCalled();
  visibility.mockReturnValue('visible');
  await act(async () => {
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await waitFor(() => expect(reads).toHaveBeenCalledOnce());
  expect(reads.mock.calls[0]?.[0]).toBe(running.id);
  expect(submissions).not.toHaveBeenCalled();
});

it('detaches a hidden offline observer before it can read after reconnect', async () => {
  const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  const api = new ApiClient();
  const running = snapshot({ state: 'running', revision: 0, finished_at: null });
  const reads = vi.spyOn(api, 'turn');
  const submissions = vi.spyOn(api, 'startTurn');
  const { unmount } = renderHook(() => useSavedTurns(api, 'local', undefined, context([running])));

  await act(async () => {});
  unmount();
  online.mockReturnValue(true);
  visibility.mockReturnValue('visible');
  await act(async () => {
    window.dispatchEvent(new Event('online'));
    document.dispatchEvent(new Event('visibilitychange'));
  });
  expect(reads).not.toHaveBeenCalled();
  expect(submissions).not.toHaveBeenCalled();
});

it('stops observer retries on authentication rejection and never resubmits', async () => {
  const api = new ApiClient();
  const row = snapshot({ state: 'running' });
  let reads = 0;
  vi.spyOn(api, 'turn').mockImplementation(async () => {
    reads++;
    throw new ApiError('Sign in', 'unauthorized', undefined, 'server', 401);
  });
  const post = vi.spyOn(api, 'startTurn');
  const { result } = renderHook(() => useSavedTurns(api, 'local', undefined, context([row])));
  await waitFor(() => expect(result.current.error).toContain('Sign in again'));
  vi.useFakeTimers();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(30_000);
  });
  expect(reads).toBe(1);
  expect(post).not.toHaveBeenCalled();
});
