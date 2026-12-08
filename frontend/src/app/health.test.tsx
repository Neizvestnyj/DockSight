import '@testing-library/jest-dom/vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderDemoApp } from '../../test-utils/demo';
import { containerSchema, stackSchema, type Container } from '../shared/contracts/contracts';
import { DemoClient, demoAnswer, demoContainer } from '../infrastructure/demo/demo';
import { GroupReport } from '../modules/investigations/ui/GroupReport';
import { LocaleContext } from '../shared/i18n/locale';
import { translate, type Locale } from '../shared/i18n/messages';
import { WidgetCard } from '../modules/investigations/ui/Widgets';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

/** Render an observed card in either layout and language without a live provider. */
function renderCard(
  health: 'healthy' | 'unhealthy' | 'starting' | null | undefined,
  embedded = false,
  locale: Locale = 'en',
  lifecycle?: Pick<Container, 'state' | 'exit_code' | 'last_healthcheck'>,
) {
  const answer = demoAnswer('dependency');
  const original = answer.widgets.find((row) => row.widget_type === 'container_status')!;
  const widget = {
    ...original,
    actions: [],
    snapshot: { ...original.snapshot, state: 'running' as const, health, ...lifecycle },
  };
  return render(
    <LocaleContext
      value={{
        locale,
        preference: locale,
        setPreference: () => undefined,
        t: (key, values) => translate(locale, key, values),
      }}
    >
      <WidgetCard
        widget={widget}
        embedded={embedded}
        evidence={answer.evidence}
        selected={null}
        inspect={() => undefined}
        review={() => undefined}
        outcomes={{}}
      />
    </LocaleContext>,
  );
}

describe('container health observations', async () => {
  it('accepts only reported health states while allowing null and older snapshots without health', async () => {
    const snapshot = demoContainer(2, 'demo-eu', '2026-10-27T12:00:00Z');
    expect(containerSchema.safeParse(snapshot).success).toBe(true);
    for (const health of ['starting', 'healthy', 'unhealthy', null])
      expect(containerSchema.parse({ ...snapshot, health })).toHaveProperty('health', health);
    for (const health of ['none', 'running', '', 1, { Status: 'healthy' }])
      expect(containerSchema.safeParse({ ...snapshot, health }).success).toBe(false);
  });

  it('validates Compose member health without requiring it from older servers', async () => {
    const member = {
      id: 'a'.repeat(64),
      name: 'api',
      kind: 'container',
      state: 'running',
      total: 1,
      running: 1,
      exit_code: 0,
    };
    const stack = { name: 'app', kind: 'compose', total: 1, running: 1, container_ids: [member.id], members: [member] };
    expect(stackSchema.safeParse(stack).success).toBe(true);
    for (const health of ['starting', 'healthy', 'unhealthy', null])
      expect(stackSchema.parse({ ...stack, members: [{ ...member, health }] }).members?.[0]).toHaveProperty(
        'health',
        health,
      );
    expect(stackSchema.safeParse({ ...stack, members: [{ ...member, health: 'ready' }] }).success).toBe(false);
  });

  it.each([false, true])('shows a running unhealthy card with a distinct failure signal (embedded=%s)', (embedded) => {
    const { container } = renderCard('unhealthy', embedded);
    expect(screen.getByText('running', { exact: true })).toBeVisible();
    expect(screen.getByText('Unhealthy')).toBeVisible();
    expect(screen.getByText('Unhealthy')).toHaveClass('negative');
    expect(screen.getByText('Healthcheck').nextElementSibling).toHaveTextContent('Unhealthy');
    const heading = container.querySelector(embedded ? '.widget-head' : '.container-heading')!;
    expect(within(heading as HTMLElement).queryByText('Unhealthy')).not.toBeInTheDocument();
    expect(container.querySelectorAll('.actions button')).toHaveLength(0);
  });

  it.each([
    ['healthy', 'Healthy', 'positive'],
    ['starting', 'Starting', 'warning'],
    [null, 'Not reported', 'neutral'],
    [undefined, 'Not reported', 'neutral'],
  ] as const)('presents health %s honestly', (health, label, tone) => {
    renderCard(health);
    expect(screen.getByText(label)).toBeVisible();
    expect(screen.getByText(label)).toHaveClass(tone);
  });

  it.each([
    ['healthy', 'В норме'],
    ['unhealthy', 'Сбой'],
    ['starting', 'Проверяется'],
    [null, 'Нет данных'],
  ] as const)('localizes health %s without translating external observations', (health, label) => {
    renderCard(health, true, 'ru');
    expect(screen.getByText(label)).toBeVisible();
    expect(screen.getByText(label)).toHaveAttribute('title', 'Проверка здоровья Docker');
    expect(screen.getByText('ghcr.io/northstar/checkout:3.2.4')).toBeVisible();
  });

  it.each([false, true])('shows a successful last check after a normal stop (embedded=%s)', (embedded) => {
    const { container } = renderCard('unhealthy', embedded, 'ru', {
      state: 'exited',
      exit_code: 0,
      last_healthcheck: 'passed',
    });
    const heading = container.querySelector(embedded ? '.widget-head' : '.container-heading')!;
    expect(within(heading as HTMLElement).getByText('завершён')).toHaveClass('neutral');
    expect(within(heading as HTMLElement).queryByText('Сбой')).not.toBeInTheDocument();
    expect(screen.getByText('Последняя проверка').nextElementSibling).toHaveTextContent('Пройдена');
    expect(screen.getByText('Пройдена')).toHaveClass('positive');
  });

  it.each([
    ['failed', 'Не пройдена', 'negative'],
    [null, 'Нет данных', 'neutral'],
    [undefined, 'Нет данных', 'neutral'],
  ] as const)('shows last check %s independently of the aggregate Docker status', (result, label, tone) => {
    renderCard('unhealthy', true, 'ru', { state: 'exited', exit_code: 1, last_healthcheck: result });
    expect(screen.getByText('Последняя проверка').nextElementSibling).toHaveTextContent(label);
    expect(screen.getByText(label)).toHaveClass(tone);
  });

  it.each([0, 1])('distinguishes exit code %s from a neutral exited process', (exit_code) => {
    renderCard(null, true, 'en', { state: 'exited', exit_code });
    expect(screen.getByText('exited', { exact: true })).toHaveClass('neutral');
    const exit = screen.getByText('Exit code').closest('dt')?.nextElementSibling;
    expect(exit).toHaveTextContent(String(exit_code));
    if (exit_code) expect(exit).toHaveClass('negative');
    else expect(exit).not.toHaveClass('negative');
    expect(screen.getByText('Last healthcheck').nextElementSibling).toHaveTextContent('Not reported');
  });

  it('explains exit code 2 from the status card on hover and keyboard focus', async () => {
    renderCard(null, true, 'en', { state: 'exited', exit_code: 2 });
    const trigger = screen.getByRole('button', { name: 'About exit codes' });
    expect(screen.queryByRole('tooltip', { hidden: true })).not.toBeInTheDocument();
    fireEvent.mouseEnter(trigger);
    // jsdom does not expose native popovers as visible to accessibility role queries.
    expect(await screen.findByRole('tooltip', { hidden: true })).toHaveTextContent(
      /0 indicates successful completion.*nonzero/i,
    );
    fireEvent.keyDown(trigger, { key: 'Escape' });
    expect(screen.queryByRole('tooltip', { hidden: true })).not.toBeInTheDocument();
    act(() => trigger.focus());
    expect(trigger).toHaveFocus();
    expect(trigger).toHaveAccessibleDescription(/nonzero.*unsuccessful/i);
  });

  it('shows localized exit guidance only for an exited process', async () => {
    const { unmount } = renderCard(null, true, 'ru', { state: 'running', exit_code: 0 });
    expect(screen.queryByRole('button', { name: 'О кодах выхода' })).not.toBeInTheDocument();
    unmount();
    renderCard(null, true, 'ru', { state: 'exited', exit_code: 2 });
    fireEvent.click(screen.getByRole('button', { name: 'О кодах выхода' }));
    expect(await screen.findByRole('tooltip', { hidden: true })).toHaveTextContent(
      /успешное завершение.*ненулевой код/i,
    );
  });

  it('opens exit code guidance in the direct container facts when tapped', async () => {
    const snapshot = {
      ...demoContainer(2, 'demo-eu', '2026-10-27T12:00:00Z'),
      state: 'exited' as const,
      exit_code: 2,
    };
    vi.spyOn(DemoClient.prototype, 'containers').mockResolvedValue([snapshot]);
    vi.spyOn(DemoClient.prototype, 'container').mockResolvedValue(snapshot);
    await renderDemoApp();
    fireEvent.click(await screen.findByTitle(snapshot.name));
    const trigger = await screen.findByRole('button', { name: 'About exit codes' });
    expect(screen.queryByRole('tooltip', { hidden: true })).not.toBeInTheDocument();
    fireEvent.click(trigger);
    expect(await screen.findByRole('tooltip', { hidden: true })).toHaveTextContent(/nonzero.*unsuccessful/i);
  });

  it('shows the same running unhealthy observation in inventory and direct container facts', async () => {
    const snapshot = {
      ...demoContainer(2, 'demo-eu', '2026-10-27T12:00:00Z'),
      state: 'running' as const,
      health: 'unhealthy' as const,
      last_healthcheck: 'passed' as const,
    };
    vi.spyOn(DemoClient.prototype, 'containers').mockResolvedValue([snapshot]);
    vi.spyOn(DemoClient.prototype, 'container').mockResolvedValue(snapshot);
    await renderDemoApp();
    const row = await screen.findByTitle(snapshot.name);
    expect(within(row).getByText('Unhealthy')).toBeVisible();
    expect(within(row).getByText('Healthcheck')).toBeVisible();
    fireEvent.click(row);
    const facts = await screen.findByRole('region', { name: 'Container facts' });
    expect(await within(facts).findByText('Unhealthy')).toBeVisible();
    expect(within(facts).getByText('running', { exact: true })).toBeVisible();
  });

  it('keeps failed exits distinguishable from normal completion in compact inventory', async () => {
    const failed = {
      ...demoContainer(2, 'demo-eu', '2026-10-27T12:00:00Z'),
      state: 'exited' as const,
      exit_code: 1,
      health: null,
    };
    const completed = { ...failed, id: 'b'.repeat(64), name: 'batch-completed', exit_code: 0 };
    vi.spyOn(DemoClient.prototype, 'containers').mockResolvedValue([failed, completed]);
    await renderDemoApp();
    const failedRow = await screen.findByTitle(failed.name);
    expect(within(failedRow).getByText('exited', { exact: true })).toHaveClass('neutral');
    expect(within(failedRow).getByText('Exit code 1')).toHaveClass('negative');
    const completedRow = screen.getByTitle(completed.name);
    expect(within(completedRow).getByText('exited', { exact: true })).toHaveClass('neutral');
    expect(within(completedRow).queryByText('Exit code 0')).not.toBeInTheDocument();
  });

  it('retains running totals while showing unhealthy Compose members and unknown health', async () => {
    render(
      <GroupReport
        evidence={[]}
        inspect={() => undefined}
        report={{
          evidence_id: 'stack',
          summary: {
            name: 'app',
            kind: 'compose',
            total: 2,
            running: 2,
            container_ids: ['a', 'b'],
            members: [
              {
                id: 'a',
                name: 'api',
                kind: 'container',
                state: 'running',
                total: 1,
                running: 1,
                exit_code: 0,
                health: 'unhealthy',
              },
              { id: 'b', name: 'db', kind: 'container', state: 'running', total: 1, running: 1, exit_code: 0 },
            ],
          },
          logs: [],
        }}
      />,
    );
    expect(screen.getByText('Unhealthy')).toHaveClass('negative');
    expect(screen.getByText('Not reported')).toBeVisible();
    expect(screen.getByText('containers running').parentElement).toHaveTextContent('2 / 2');
  });
});
