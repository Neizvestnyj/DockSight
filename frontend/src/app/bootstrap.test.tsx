import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from './App';
import { ApiClient } from '../infrastructure/api/api';
import { ApiError } from '../shared/contracts/errors';
import { Connection } from '../modules/session/ui/Connection';
import { connectApi } from './bootstrap/connectApi';
import { LocaleProvider } from './providers/LocaleProvider';
import { DemoClient, demoSystemStatus } from '../infrastructure/demo/demo';
import type { InvestigationDetail, InvestigationView, SavedTurn } from '../shared/contracts/investigation-contracts';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('restores after a failed workspace read and switches to the next owned chat after confirmed deletion', async () => {
  const removedId = crypto.randomUUID();
  const nextId = crypto.randomUUID();
  const csrf = 'c'.repeat(43);
  const first: InvestigationDetail = {
    id: removedId,
    host: 'local',
    title: 'Failed worker',
    created_at: '2026-11-04T12:00:00Z',
    updated_at: '2026-11-04T12:00:00Z',
    active_turn_id: null,
    turn_count: 0,
    workspace: { revision: 1, draft: 'First draft', target: null, selected_container: null, view: 'diagnostics' },
    turns: { items: [], next_cursor: null },
  };
  const next: InvestigationDetail = {
    ...first,
    id: nextId,
    title: 'Database logs',
    workspace: { ...first.workspace, draft: 'Next chat draft' },
  };
  /** Return the index entry for an owned archive without its full draft or answers. */
  function summary({ id, title, host, created_at, updated_at, active_turn_id, turn_count }: InvestigationDetail) {
    return { id, title, host, created_at, updated_at, active_turn_id, turn_count };
  }
  const deletions: string[] = [];
  let failedRestore = false;
  const fetcher: typeof fetch = async (input, init) => {
    if (typeof input !== 'string') throw new Error('Expected a relative API path');
    const route = input.replace('/api/v1', '');
    switch (route) {
      case '/auth/session':
        return Response.json({ actor: 'operator', expires_at: '2026-12-01T12:00:00Z', csrf_token: csrf });
      case '/me/workspace':
        if (!failedRestore) {
          failedRestore = true;
          return new Response('Service unavailable', { status: 503 });
        }
        return Response.json({
          revision: 1,
          last_investigation_id: init?.method === 'PATCH' ? nextId : removedId,
          host: 'local',
          model: null,
        });
      case '/hosts':
        return Response.json([{ id: 'local', name: 'Local Docker' }]);
      case '/investigations?limit=10':
        return Response.json({ items: (deletions.length ? [next] : [first, next]).map(summary), next_cursor: null });
      case `/investigations/${removedId}`:
        expect(init?.method).toBe('DELETE');
        expect(new Headers(init?.headers).get('X-CSRF-Token')).toBe(csrf);
        deletions.push(removedId);
        return new Response(null, { status: 204 });
      case `/investigations/${removedId}?include_context_budget=true`:
        return Response.json(first);
      case `/investigations/${nextId}?include_context_budget=true`:
        return Response.json(next);
      default:
        throw new Error(`Unexpected route ${route}`);
    }
  };
  vi.stubGlobal('fetch', fetcher);
  vi.spyOn(ApiClient.prototype, 'containers').mockResolvedValue([]);
  vi.spyOn(ApiClient.prototype, 'systemStatus').mockResolvedValue(demoSystemStatus('local'));
  vi.spyOn(ApiClient.prototype, 'modelProviders').mockRejectedValue(new TypeError('Catalog unavailable'));
  render(<App />);

  expect(await screen.findByRole('alert')).toHaveTextContent('Could not restore saved workspace');
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByRole('textbox')).toHaveValue('First draft');
  fireEvent.click(await screen.findByRole('button', { name: 'Delete saved chat: Failed worker' }));
  const dialog = screen.getByRole('dialog', { name: 'Delete saved chat' });
  expect(deletions).toEqual([]);
  fireEvent.click(within(dialog).getByRole('button', { name: 'Delete chat' }));

  await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('Next chat draft'));
  expect(deletions).toEqual([removedId]);
  expect(screen.queryByRole('button', { name: 'Delete saved chat: Failed worker' })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'New investigation' }));
  await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue(''));
  fireEvent.click(screen.getByRole('button', { name: /^Database logs/ }));
  await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('Next chat draft'));
});
it('restores a cookie-owned archive and keeps a removed host readable without substituting the sole host', async () => {
  const id = crypto.randomUUID();
  vi.spyOn(ApiClient.prototype, 'session').mockResolvedValue({
    actor: 'operator',
    expires_at: '2026-12-01T12:00:00Z',
    csrf_token: 'c'.repeat(43),
  });
  vi.spyOn(ApiClient.prototype, 'actorWorkspace').mockResolvedValue({
    revision: 1,
    last_investigation_id: id,
    host: 'removed',
    model: null,
  });
  vi.spyOn(ApiClient.prototype, 'investigation').mockResolvedValue({
    id,
    host: 'removed',
    title: 'Archived question',
    created_at: '2026-11-04T12:00:00Z',
    updated_at: '2026-11-04T12:00:00Z',
    active_turn_id: null,
    turn_count: 0,
    workspace: {
      revision: 0,
      draft: 'Acknowledged archive draft',
      target: null,
      selected_container: null,
      view: 'diagnostics',
    },
    turns: { items: [], next_cursor: null },
  });
  vi.spyOn(ApiClient.prototype, 'hosts').mockResolvedValue([{ id: 'other', name: 'Other configured host' }]);
  vi.spyOn(ApiClient.prototype, 'investigations').mockResolvedValue({ items: [], next_cursor: null });
  vi.spyOn(ApiClient.prototype, 'containers').mockResolvedValue([]);
  vi.spyOn(ApiClient.prototype, 'systemStatus').mockResolvedValue(demoSystemStatus('removed'));
  const created = vi.spyOn(ApiClient.prototype, 'createInvestigation');
  const demo = vi.spyOn(DemoClient.prototype, 'hosts');
  render(<App />);
  expect(await screen.findByRole('textbox')).toHaveValue('Acknowledged archive draft');
  expect(
    screen.getByText('Choose a configured host to continue. Saved evidence remains readable.'),
  ).toBeInTheDocument();
  expect(document.querySelector('.composer-foot')).toHaveTextContent('removed');
  expect(screen.getByRole('button', { name: 'Investigate' })).toBeDisabled();
  expect(created).not.toHaveBeenCalled();
  expect(demo).not.toHaveBeenCalled();
});

it('keeps the debug opt-in through first-draft creation and resets it after keyboard submission', async () => {
  const timestamp = '2026-11-04T12:00:00Z';
  const workspace = { revision: 0, draft: '', target: null, selected_container: null, view: 'diagnostics' as const };
  const prior: InvestigationDetail = {
    id: crypto.randomUUID(),
    host: 'local',
    title: 'Previous investigation',
    created_at: timestamp,
    updated_at: timestamp,
    active_turn_id: null,
    turn_count: 1,
    workspace: { ...workspace, draft: 'Previous draft' },
    turns: { items: [], next_cursor: null },
  };
  const preferences = { revision: 0, last_investigation_id: prior.id, host: 'local', model: null };
  let release!: () => void;
  let opened!: InvestigationView;
  const create = vi.spyOn(ApiClient.prototype, 'createInvestigation').mockImplementation((id, host) => {
    opened = {
      id,
      host,
      title: '',
      created_at: timestamp,
      updated_at: timestamp,
      active_turn_id: null,
      turn_count: 0,
      workspace,
    };
    return new Promise((resolve) => {
      release = () => resolve(opened);
    });
  });
  vi.spyOn(ApiClient.prototype, 'session').mockResolvedValue({
    actor: 'operator',
    expires_at: timestamp,
    csrf_token: 'c'.repeat(43),
  });
  vi.spyOn(ApiClient.prototype, 'modelDebugAvailable').mockResolvedValue(true);
  vi.spyOn(ApiClient.prototype, 'actorWorkspace').mockResolvedValue(preferences);
  vi.spyOn(ApiClient.prototype, 'saveActorWorkspace').mockImplementation(async (_revision, changes) => ({
    ...preferences,
    ...changes,
  }));
  vi.spyOn(ApiClient.prototype, 'saveWorkspace').mockImplementation(async (_id, revision, changes) => ({
    ...workspace,
    ...changes,
    revision: revision + 1,
  }));
  vi.spyOn(ApiClient.prototype, 'investigation').mockImplementation(async (id) =>
    id === prior.id ? prior : { ...opened, turns: { items: [], next_cursor: null } },
  );
  vi.spyOn(ApiClient.prototype, 'hosts').mockResolvedValue([{ id: 'local', name: 'Local Docker' }]);
  vi.spyOn(ApiClient.prototype, 'investigations').mockResolvedValue({ items: [], next_cursor: null });
  vi.spyOn(ApiClient.prototype, 'containers').mockResolvedValue([]);
  vi.spyOn(ApiClient.prototype, 'systemStatus').mockResolvedValue(demoSystemStatus('local'));
  const start = vi.spyOn(ApiClient.prototype, 'startTurn').mockImplementation(async (id, value) => ({
    created: true,
    snapshot: {
      schema_version: 1,
      id: crypto.randomUUID(),
      investigation_id: id,
      actor: 'operator',
      host: 'local',
      submission_id: value.submission_id,
      request_id: 'accepted',
      query: 'First question',
      target: null,
      model: null,
      clarification_of: null,
      resolved_by_turn_id: null,
      state: 'completed',
      revision: 1,
      created_at: timestamp,
      updated_at: timestamp,
      finished_at: timestamp,
      progress: [],
      progress_truncated: false,
      trace: [],
      answer: null,
      selection: null,
      error: null,
    } satisfies SavedTurn,
  }));
  render(<App />);

  await screen.findByDisplayValue('Previous draft');
  const sidebar = screen.getByRole('complementary', { name: 'Host and container inventory' });
  fireEvent.click(within(sidebar).getByRole('button', { name: 'New investigation' }));
  await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue(''));
  const debug = await screen.findByRole('checkbox', { name: 'Debug next request' });
  fireEvent.click(debug);
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'First question' } });
  await waitFor(() => expect(create).toHaveBeenCalledOnce());
  expect(screen.getByRole('checkbox', { name: 'Debug next request' })).toBeChecked();
  release();
  await waitFor(() => expect(screen.getByRole('button', { name: 'Investigate' })).toBeEnabled());
  expect(screen.getByRole('checkbox', { name: 'Debug next request' })).toBeChecked();
  fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter', ctrlKey: true });
  await waitFor(() => expect(start).toHaveBeenCalledOnce());
  expect(start.mock.calls[0]?.[0]).toBe(opened.id);
  expect(start.mock.calls[0]?.[3]).toBe(true);
  expect(await screen.findByRole('checkbox', { name: 'Debug next request' })).not.toBeChecked();
});

it('clears the raw login input after exchanging it for cookie authority', async () => {
  const login = vi
    .spyOn(ApiClient.prototype, 'login')
    .mockResolvedValue({ actor: 'operator', expires_at: '2026-12-01T12:00:00Z', csrf_token: 'c'.repeat(43) });
  let authentication = '';
  render(
    <LocaleProvider>
      <Connection
        connectApi={connectApi}
        close={() => {}}
        connect={(client) => {
          authentication = (client as ApiClient).authentication;
        }}
      />
    </LocaleProvider>,
  );
  fireEvent.change(screen.getByLabelText('Bearer token'), { target: { value: 'one-time-private-token' } });
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
  await waitFor(() => expect(screen.getByLabelText('Bearer token')).toHaveValue(''));
  expect(login).toHaveBeenCalledWith('one-time-private-token');
  expect(authentication).toBe('cookie');
  expect(Object.keys(sessionStorage)).toEqual([]);
  expect(Object.keys(localStorage).every((key) => key === 'docksight.locale')).toBe(true);
});

it.each([
  ['available', 'ok'],
  ['unavailable', 'model_not_found'],
] as const)('uses exact model status %s for a saved draft when the catalog read fails', async (state, code) => {
  const id = crypto.randomUUID();
  const model = { provider: 'ollama', model: 'qwen3.5:9b' } as const;
  vi.spyOn(ApiClient.prototype, 'session').mockResolvedValue({
    actor: 'operator',
    expires_at: '2026-12-01T12:00:00Z',
    csrf_token: 'c'.repeat(43),
  });
  vi.spyOn(ApiClient.prototype, 'actorWorkspace').mockResolvedValue({
    revision: 1,
    last_investigation_id: id,
    host: 'local',
    model,
  });
  vi.spyOn(ApiClient.prototype, 'investigation').mockResolvedValue({
    id,
    host: 'local',
    title: '',
    created_at: '2026-11-04T12:00:00Z',
    updated_at: '2026-11-04T12:00:00Z',
    active_turn_id: null,
    turn_count: 0,
    workspace: { revision: 0, draft: 'Как жизнь?', target: null, selected_container: null, view: 'diagnostics' },
    turns: { items: [], next_cursor: null },
  });
  vi.spyOn(ApiClient.prototype, 'hosts').mockResolvedValue([{ id: 'local', name: 'Local Docker' }]);
  vi.spyOn(ApiClient.prototype, 'investigations').mockResolvedValue({ items: [], next_cursor: null });
  vi.spyOn(ApiClient.prototype, 'containers').mockResolvedValue([]);
  const catalog = vi.spyOn(ApiClient.prototype, 'modelProviders').mockRejectedValue(new TypeError('offline'));
  const healthy = demoSystemStatus('local');
  const status = vi.spyOn(ApiClient.prototype, 'systemStatus').mockResolvedValue({
    ...healthy,
    ...model,
    model_check: { ...healthy.model_check, state, code },
  });
  render(<App />);
  expect(await screen.findByRole('textbox')).toHaveValue('Как жизнь?');
  await waitFor(() => expect(catalog).toHaveBeenCalled());
  await waitFor(() => expect(status).toHaveBeenCalledWith('local', expect.any(AbortSignal), model));
  const investigate = screen.getByRole('button', { name: 'Investigate' });
  if (state === 'available') await waitFor(() => expect(investigate).toBeEnabled());
  else {
    await screen.findByText('The configured model is unavailable. You can still inspect Docker directly.');
    expect(investigate).toBeDisabled();
    fireEvent.focus(screen.getByRole('button', { name: 'Why diagnosis is unavailable' }));
    expect(screen.getByRole('tooltip', { hidden: true })).toHaveTextContent('The configured model is unavailable.');
  }
});

it('offers signed-out controls after 401 and enters Demo only explicitly', async () => {
  vi.spyOn(ApiClient.prototype, 'session').mockRejectedValue(
    new ApiError('Sign in', 'unauthorized', undefined, 'server', 401),
  );
  render(<App />);
  expect(await screen.findByText('Sign in to DockSight')).toBeInTheDocument();
  expect(
    screen.queryByText('Example data from a fictional host. Connect an API to diagnose your Docker.'),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Explore Demo' }));
  expect(
    await screen.findByText('Example data from a fictional host. Connect an API to diagnose your Docker.'),
  ).toBeInTheDocument();
});
it('explains how to recover the API connection or enter Demo after a bootstrap network failure', async () => {
  vi.spyOn(ApiClient.prototype, 'session').mockRejectedValue(new TypeError('offline'));
  render(<App />);
  expect(await screen.findByRole('heading', { name: 'Could not connect to the DockSight API.' })).toBeInTheDocument();
  expect(screen.getByRole('status')).toHaveTextContent(
    'Make sure the DockSight server is running and retry the connection. Demo works without the API.',
  );
  expect(screen.getByRole('button', { name: 'Retry connection' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Explore Demo' })).toBeEnabled();
  expect(screen.queryByLabelText('Demo scenario')).not.toBeInTheDocument();
});

it('starts Demo in an empty investigation and preserves the draft when opening an example', async () => {
  vi.spyOn(ApiClient.prototype, 'session').mockRejectedValue(
    new ApiError('Sign in', 'unauthorized', undefined, 'server', 401),
  );
  render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: 'Explore Demo' }));
  expect(screen.getByRole('heading', { name: 'Start an investigation' })).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Why does payments-api keep restarting?' })).not.toBeInTheDocument();

  const draft = screen.getByRole('textbox', { name: 'Ask DockSight' });
  fireEvent.change(draft, { target: { value: 'Which containers are running?' } });
  fireEvent.click(screen.getByRole('button', { name: 'View example' }));
  expect(await screen.findByRole('heading', { name: 'Why does payments-api keep restarting?' })).toBeInTheDocument();
  expect(draft).toHaveValue('Which containers are running?');
});

it('exits Demo to the entry screen and preserves the connection retry option', async () => {
  vi.spyOn(ApiClient.prototype, 'session').mockRejectedValue(new TypeError('offline'));
  render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: 'Explore Demo' }));
  fireEvent.click(screen.getByRole('button', { name: 'Exit Demo' }));
  expect(screen.getByRole('button', { name: 'Retry connection' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Explore Demo' })).toHaveFocus();
});
