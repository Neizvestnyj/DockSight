import { routeSavedApi } from './helpers/saved-server';
import { openDemo } from './helpers/demo';
import { chooseOption } from './helpers/select';
import { expect, test, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { DemoClient, demoAnswer, demoContainer, demoSystemStatus } from '../src/infrastructure/demo/demo';
import { demoGroupAnswer } from '../src/infrastructure/demo/demoGroup';
import type { StartTurn } from '../src/shared/contracts/investigation-contracts';

/** Locate optional diagnostic scope in the main workspace on every viewport. */
async function openScope(page: Page) {
  return page.getByRole('combobox', { name: 'Investigation scope' });
}

test('diagnoses the whole Compose project and preserves its historical group observations', async ({ page }, info) => {
  await openDemo(page);
  await chooseOption(page.getByRole('combobox', { name: 'Language' }), 'en');
  await page.getByRole('textbox').fill('Keep this follow-up draft');
  await chooseOption(await openScope(page), 'compose');
  await chooseOption(page.getByRole('combobox', { name: 'Group', exact: true }).filter({ visible: true }), 'commerce');
  await page.getByRole('button', { name: 'Diagnose group' }).filter({ visible: true }).click();
  const report = page.getByRole('region', { name: 'Group observations' });
  await expect(report).toBeVisible();
  await expect(report.locator('.group-member')).toHaveCount(6);
  await expect(report.getByText('checkout-api', { exact: true })).toBeVisible();
  await expect(report.getByText('report-worker', { exact: true })).toBeVisible();
  await expect(report).toContainText('Problem containers with logs: 1 / 5');
  await expect(page.getByText('Immediate failure', { exact: true })).toBeVisible();
  await expect(page.getByText('Still unknown', { exact: true })).toBeVisible();
  await expect(page.getByRole('textbox')).toHaveValue('Keep this follow-up draft');
  await report.getByRole('button', { name: 'Logs', exact: true }).click();
  await expect(page.getByLabel('Evidence observation')).toBeFocused();
  await expect(page.getByLabel('Evidence observation')).toContainText('Docker logs');
  await report.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `test-results/${info.project.name}-compose-group.png` });
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  const member = page.getByRole('region', { name: 'Observation sources' }).getByRole('group', { name: 'checkout-api' });
  const observation = page.getByRole('region', { name: 'Evidence observation' });
  for (const [label, source] of [
    [/^State/, 'Docker inspect'],
    [/^Logs/, 'Docker logs'],
  ] as const) {
    const button = member.getByRole('button', { name: label });
    await button.scrollIntoViewIfNeeded();
    const before = await button.boundingBox();
    await button.click();
    await expect(button).toBeFocused();
    await expect(button).toHaveAttribute('aria-pressed', 'true');
    await expect(observation.getByRole('heading')).toHaveText(`checkout-api · ${source}`);
    await expect(observation).toHaveClass(/\blinked\b/);
    await expect(observation).not.toHaveClass(/\blinked\b/);
    await expect(button).toHaveAttribute('aria-pressed', 'true');
    expect((await button.boundingBox())!.y).toBeCloseTo(before!.y);
  }
  await chooseOption(await openScope(page), 'all');
  await expect(report.locator('.group-member')).toHaveCount(6);
  await expect(page.getByRole('textbox')).toHaveValue('Keep this follow-up draft');
  await chooseOption(page.getByRole('combobox', { name: 'Language' }), 'ru');
  await expect(page.getByText('Непосредственная причина сбоя', { exact: true })).toBeVisible();
  await expect(page.getByText('Пока неизвестно', { exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Наблюдения группы' }).locator('.group-member')).toHaveCount(6);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('keeps empty Swarm discovery explicit without calling the model', async ({ page }) => {
  await openDemo(page);
  await chooseOption(page.getByRole('combobox', { name: 'Language' }), 'en');
  await chooseOption(await openScope(page), 'swarm');
  await expect(page.getByText('No groups of this kind were returned.').filter({ visible: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Diagnose group' }).filter({ visible: true })).toBeDisabled();
});

for (const motion of ['no-preference', 'reduce'] as const) {
  test(`settles repeated log toggles and preserves evidence with motion preference ${motion}`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion: motion });
    await openDemo(page, { example: true });
    await chooseOption(page.getByRole('combobox', { name: 'Language' }), 'en');
    const card = page.getByRole('group', { name: 'Container logs', exact: true });
    const toggle = card.getByRole('button', { name: /^(Collapse|Expand) logs$/ });
    const content = page.locator(`[id="${await toggle.getAttribute('aria-controls')}"]`);
    const lines = await content.locator('.log-line').allTextContents();
    await toggle.focus();
    await page.keyboard.press('Enter');
    await toggle.click();
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await expect(content).toHaveAttribute('aria-hidden', 'true');
    await expect(content).toHaveAttribute('inert', '');
    await expect.poll(() => content.evaluate((node) => node.getBoundingClientRect().height)).toBe(0);
    await page.keyboard.press('Tab');
    const source = card.getByRole('button', { name: 'View container logs source' });
    await expect(source).toBeFocused();
    await source.click();
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
    await expect(content).not.toHaveAttribute('inert');
    await expect.poll(() => content.evaluate((node) => node.getBoundingClientRect().height)).toBeGreaterThan(0);
    expect(await content.locator('.log-line').allTextContents()).toEqual(lines);
    await expect(page.getByRole('region', { name: 'Evidence observation' })).toBeFocused();
    if (motion === 'reduce') expect(await content.evaluate((node) => node.getAnimations().length)).toBe(0);
  });
}

test('sends an authenticated exact group target and retries its original scope after a filter change', async ({
  page,
}, info) => {
  const rows = Array.from({ length: 6 }, (_, index) => demoContainer(index, 'test-host', '2026-10-28T10:00:00Z'));
  const groups = await new DemoClient().stacks('demo-eu', 'compose', new AbortController().signal);
  const answer = demoGroupAnswer(demoAnswer('dependency', 'test-host'), rows, groups[0]!);
  const second = rows[3]!;
  second.state = 'running';
  second.health = 'unhealthy';
  const secondMember = answer.group?.summary.members?.find((row) => row.id === second.id);
  if (secondMember) {
    secondMember.state = 'running';
    secondMember.running = 1;
    secondMember.health = 'unhealthy';
    answer.group!.summary.running = answer.group!.summary.members!.reduce((total, row) => total + row.running, 0);
    answer.evidence.find((row) => row.kind === 'stack')!.data = { stacks: [answer.group!.summary] };
  }
  const state = answer.evidence.find((row) => row.kind === 'container')!;
  const log = answer.evidence.find((row) => row.kind === 'logs')!;
  const status = answer.widgets.find((row) => row.widget_type === 'container_status')!;
  const logCard = answer.widgets.find((row) => row.widget_type === 'log_anomalies')!;
  const entries = [{ timestamp: '2026-10-28T10:00:00Z', message: 'Migration failed: database connection refused' }];
  answer.evidence.push(
    { ...state, id: 'second-state', container_id: second.id, data: { name: second.name, state: second.state } },
    { ...log, id: 'second-logs', container_id: second.id, data: { entries, truncated: false } },
  );
  answer.widgets.push(
    { ...status, snapshot: second, evidence_ids: ['second-state'], actions: [], recommendation: null },
    { ...logCard, container_id: second.id, evidence_ids: ['second-logs'], logs: { entries, truncated: false } },
  );
  const inputs: StartTurn[] = [];
  await routeSavedApi(page, (route) => {
    const request = route.request();
    expect(request.headers()['authorization']).toBeUndefined();
    const url = new URL(request.url());
    if (url.pathname.endsWith('/hosts')) return route.fulfill({ json: [{ id: 'test-host', name: 'Test host' }] });
    if (url.pathname.endsWith('/system/status'))
      return route.fulfill({ json: demoSystemStatus(url.searchParams.get('host')) });
    if (url.pathname.endsWith('/containers')) return route.fulfill({ json: rows });
    if (url.pathname.endsWith('/stacks')) {
      expect(url.searchParams.get('kind')).toBe('compose');
      return route.fulfill({ json: groups });
    }
    expect(url.pathname.endsWith('/turns')).toBe(true);
    inputs.push(request.postDataJSON() as StartTurn);
    const envelope = { schema_version: 1, request_id: 'r', turn_id: `t-${inputs.length}` };
    const events = [
      { ...envelope, type: 'turn.started', session_id: '4a59a145-0037-4934-92e0-f422105583b9' },
      ...(inputs.length === 1
        ? [{ ...envelope, type: 'turn.failed', code: 'model_timeout', message: 'Retry this group' }]
        : [
            { ...envelope, type: 'answer.ready', answer },
            { ...envelope, type: 'turn.completed' },
          ]),
    ];
    return route.fulfill({
      contentType: 'text/event-stream',
      body: events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(''),
    });
  });
  await openDemo(page);
  await chooseOption(page.getByRole('combobox', { name: 'Language' }), 'en');
  if ((page.viewportSize()?.width ?? 1440) <= 560) {
    await page.getByRole('button', { name: 'Open host and containers' }).click();
    await page.getByRole('button', { name: 'Connect your API' }).click();
  } else await page.getByRole('button', { name: 'Connect API', exact: true }).click();
  await page.getByLabel('Bearer token').fill('browser-test-token');
  await page.getByRole('button', { name: 'Connect', exact: true }).click();
  await expect(page.locator('.composer-foot')).toContainText('test-host');
  await chooseOption(await openScope(page), 'compose');
  await chooseOption(page.getByRole('combobox', { name: 'Group', exact: true }).filter({ visible: true }), 'commerce');
  expect(inputs).toHaveLength(0);
  await page.getByRole('button', { name: 'Diagnose group' }).filter({ visible: true }).click();
  await expect(page.getByRole('button', { name: 'Retry diagnosis' })).toBeVisible();
  expect(inputs[0]?.target).toEqual({ kind: 'compose', name: 'commerce' });
  await chooseOption(await openScope(page), 'all');
  await page.getByRole('button', { name: 'Retry diagnosis' }).click();
  await expect(page.getByRole('region', { name: 'Group observations' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Group observations' }).getByText('Unhealthy')).toBeVisible();
  expect(inputs).toHaveLength(2);
  expect(inputs[1]?.target).toEqual(inputs[0]?.target);
  await expect(page.getByRole('group', { name: 'Container status', exact: true })).toHaveCount(2);
  await expect(page.getByRole('group', { name: 'Container logs', exact: true })).toHaveCount(2);
  const panels = page.locator('.container-evidence');
  await expect(panels).toHaveCount(2);
  const secondPanel = page.getByRole('region', { name: `Container evidence: ${second.name}`, exact: true });
  await expect(secondPanel.getByRole('group', { name: 'Container status', exact: true })).toContainText(second.image);
  const statusCard = secondPanel.getByRole('group', { name: 'Container status', exact: true });
  await expect(statusCard.locator('.widget-head')).not.toContainText('Unhealthy');
  await expect(statusCard.locator('.health-fact')).toContainText('Healthcheck');
  await expect(statusCard.locator('.health-fact')).toContainText('Unhealthy');
  await expect(secondPanel.getByRole('group', { name: 'Container logs', exact: true })).toContainText(
    entries[0]!.message,
  );
  const collapse = secondPanel.getByRole('button', { name: 'Collapse logs' });
  await collapse.focus();
  await page.keyboard.press('Enter');
  await expect(secondPanel.getByRole('button', { name: 'Expand logs' })).toHaveAttribute('aria-expanded', 'false');
  await expect(secondPanel.getByRole('group', { name: 'Timestamped container logs' })).toBeHidden();
  await secondPanel.getByRole('button', { name: 'View container logs source' }).click();
  await expect(secondPanel.getByRole('group', { name: 'Timestamped container logs' })).toBeVisible();
  await panels.first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: `test-results/${info.project.name}-container-evidence.png`, fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  const sources = page.getByRole('region', { name: 'Observation sources' });
  const member = sources.getByRole('group', { name: 'migration-runner', exact: true });
  const logs = member.getByRole('button', { name: /^Logs/ });
  await logs.click();
  await expect(page.getByRole('region', { name: 'Evidence observation' })).toContainText('migration-runner');
  await expect(logs).toBeFocused();
  await sources.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `test-results/${info.project.name}-group-sources.png` });
});

test('keeps Russian group controls inside the workspace with an accessible consistent action', async ({
  page,
}, info) => {
  await openDemo(page);
  await chooseOption(page.getByRole('combobox', { name: 'Language' }), 'ru');
  const scope = page.getByRole('region', { name: 'Область диагностики' });
  await chooseOption(scope.getByRole('combobox', { name: 'Область диагностики' }), 'compose');
  await chooseOption(scope.getByRole('combobox', { name: 'Группа', exact: true }), 'commerce');
  const button = scope.getByRole('button', { name: 'Диагностировать группу' });
  await expect(button).toBeEnabled();
  const frame = (await scope.boundingBox())!;
  const control = (await button.boundingBox())!;
  expect(control.x).toBeGreaterThanOrEqual(frame.x);
  expect(control.x + control.width).toBeLessThanOrEqual(frame.x + frame.width + 1);
  expect(await button.locator('svg').count()).toBe(1);
  await button.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('region', { name: 'Наблюдения группы' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await scope.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `test-results/${info.project.name}-group-controls-ru.png` });
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});
