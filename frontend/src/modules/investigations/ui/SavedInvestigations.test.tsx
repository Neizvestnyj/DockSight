import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { SavedInvestigations } from './SavedInvestigations';
import { LocaleProvider } from '../../../app/providers/LocaleProvider';
import { ApiClient } from '../../../infrastructure/api/api';

afterEach(cleanup);
it('shows the full delete title and removes only the confirmed chat', () => {
  const remove = vi.fn();
  const firstId = '11111111-1111-4111-8111-111111111111';
  const longId = '22222222-2222-4222-8222-222222222222';
  const title = 'W'.repeat(120);
  render(
    <LocaleProvider>
      <SavedInvestigations
        items={[
          {
            id: firstId,
            title: 'Worker failed',
            host: 'local',
            created_at: '2026-11-04T12:00:00Z',
            updated_at: '2026-11-04T12:00:00Z',
            turn_count: 1,
            active_turn_id: null,
          },
          {
            id: longId,
            title,
            host: 'local',
            created_at: '2026-11-04T12:00:00Z',
            updated_at: '2026-11-04T12:00:00Z',
            turn_count: 1,
            active_turn_id: null,
          },
        ]}
        selected={firstId}
        loading={false}
        error=""
        nextCursor={null}
        open={vi.fn()}
        older={vi.fn()}
        refresh={vi.fn()}
        remove={remove}
      />
    </LocaleProvider>,
  );
  const deleteChat = screen.getByRole('button', { name: `Delete saved chat: ${title}` });
  fireEvent.click(deleteChat);
  const dialog = screen.getByRole('dialog', { name: 'Delete saved chat' });
  expect(within(dialog).getByText(`Delete the chat “${title}” with all its messages and its draft?`)).toBeVisible();
  expect(within(dialog).getByRole('button', { name: 'Delete chat' })).toBeVisible();
  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('dialog', { name: 'Delete saved chat' })).toBeNull();
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(deleteChat);
  const reopened = screen.getByRole('dialog', { name: 'Delete saved chat' });
  fireEvent.click(within(reopened).getByRole('button', { name: 'Delete chat' }));
  expect(remove).toHaveBeenCalledExactlyOnceWith(longId);
  expect(screen.queryByRole('dialog', { name: 'Delete saved chat' })).toBeNull();
});

it('keeps chat search separate from recent history and opens the matched question', async () => {
  const id = '11111111-1111-4111-8111-111111111111';
  const turnId = '22222222-2222-4222-8222-222222222222';
  const open = vi.fn();
  const api = new ApiClient('/api/v1', '', async () =>
    Response.json({
      items: [
        {
          id,
          host: 'old-host',
          title: 'Previous incident',
          updated_at: '2026-11-04T12:00:00Z',
          match: { turn_id: turnId, excerpt: 'Check timeout during startup', start: 6, end: 13 },
        },
      ],
      next_cursor: null,
    }),
  );
  render(
    <SavedInvestigations
      items={[]}
      selected={id}
      loading={false}
      error=""
      nextCursor={null}
      open={open}
      older={vi.fn()}
      refresh={vi.fn()}
      remove={vi.fn()}
      searchHistory={api}
    />,
  );
  const trigger = screen.getByRole('button', { name: 'Search chats' });
  fireEvent.click(trigger);
  const field = screen.getByRole('searchbox');
  fireEvent.change(field, { target: { value: 'timeout' } });
  const match = await screen.findByRole('button', { name: /Previous incident.*timeout.*old-host/ });
  expect(match.querySelector('mark')).toHaveTextContent('timeout');
  expect(match).toHaveAttribute('aria-current', 'page');
  expect(screen.queryByText('No saved chats yet.')).toBeNull();
  const refresh = screen.getByRole('button', { name: 'Refresh saved chats' });
  refresh.focus();
  fireEvent.click(refresh);
  expect(field).toBeVisible();
  expect(field).toHaveValue('timeout');
  expect(match).toBeVisible();
  expect(refresh).toHaveFocus();

  fireEvent.click(match);
  expect(open).toHaveBeenCalledExactlyOnceWith(id, turnId);

  fireEvent.keyDown(field, { key: 'Escape' });
  expect(trigger).toHaveFocus();
  expect(screen.queryByRole('searchbox')).toBeNull();
  expect(screen.getByText('No saved chats yet.')).toBeVisible();

  fireEvent.click(trigger);
  refresh.focus();
  fireEvent.click(refresh);
  expect(screen.queryByRole('searchbox')).toBeNull();
  expect(refresh).toHaveFocus();
});
