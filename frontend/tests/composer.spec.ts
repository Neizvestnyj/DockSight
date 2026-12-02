import { openDemo } from './helpers/demo';
import { savedApi } from './helpers/saved-api';
import { chooseOption } from './helpers/select';
import { expect, test } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { DemoClient } from '../src/infrastructure/demo/demo';
import type { ContextBudget, SavedTurn } from '../src/shared/contracts/investigation-contracts';
import { AxeBuilder } from '@axe-core/playwright';

for (const locale of ['en', 'ru'] as const) {
  test(`keeps composer hints clear of submit and stop buttons in ${locale}`, async ({ page }, info) => {
    await openDemo(page);
    await chooseOption(page.getByRole('combobox', { name: 'Language' }), locale);
    const composer = page.getByRole('form', { name: locale === 'ru' ? 'Спросить DockSight' : 'Ask DockSight' });
    const field = composer.getByRole('textbox');
    const hint = composer.locator('.query-limit');
    await composer.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `test-results/${info.project.name}-${locale}-composer-empty.png` });

    const frame = field.locator('..');
    await field.click();
    await expect(frame).toHaveCSS('outline-offset', '-2px');
    await expect(field).toHaveCSS('outline-style', 'none');
    await field.fill('x'.repeat(4000));
    const submit = composer.getByRole('button', { name: locale === 'ru' ? 'Исследовать' : 'Investigate', exact: true });
    await submit.focus();
    await expect(frame).toHaveCSS('outline-style', 'none');
    if (info.project.name === 'desktop') await expect(hint).toBeVisible();
    if (await hint.isVisible()) {
      const text = (await hint.boundingBox())!;
      const button = (await submit.boundingBox())!;
      expect(text.x + text.width).toBeLessThanOrEqual(button.x);
    }
    await submit.click();
    const stop = composer.getByRole('button', { name: locale === 'ru' ? 'Остановить диагностику' : 'Stop diagnosis' });
    await expect(stop).toBeVisible();
    if (info.project.name === 'desktop') await expect(hint).toBeVisible();
    if (await hint.isVisible()) {
      const text = (await hint.boundingBox())!;
      const button = (await stop.boundingBox())!;
      expect(text.x + text.width).toBeLessThanOrEqual(button.x);
    }
    await composer.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `test-results/${info.project.name}-${locale}-composer-running.png` });
    await field.fill('y'.repeat(4000));
    if (info.project.name === 'desktop') await expect(hint).toBeVisible();
    if (await hint.isVisible()) {
      const text = (await hint.boundingBox())!;
      const button = (await stop.boundingBox())!;
      expect(text.x + text.width).toBeLessThanOrEqual(button.x);
    }
    const form = (await composer.boundingBox())!;
    const button = (await stop.boundingBox())!;
    expect(button.x + button.width).toBeLessThanOrEqual(form.x + form.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await stop.click();
    if (locale === 'en') {
      const ring = composer.getByRole('button', { name: 'Context budget' });
      await ring.click();
      await expect(page.getByRole('tooltip')).toContainText('Demo · Simulated context');
    }
  });
}

test('restores a legacy context snapshot as a neutral ring', async ({ page }) => {
  await savedApi(page);
  await page.goto('/');
  const ring = page.getByRole('button', { name: 'Context budget' });
  await ring.click();
  await expect(page.getByRole('tooltip')).toContainText('Context usage unavailable');
});

test('shows and announces only the accepted turn’s live context', async ({ page }, info) => {
  const api = await savedApi(page);
  const chat = api.chats[0]!;
  const old = chat.turns.items[0] as SavedTurn;
  const model = { provider: 'ollama', model: 'qwen3.5:9b' } as const;
  api.actor.model = { provider: 'ollama', model: 'local-demo' };
  const measured = {
    used_tokens: 11_800,
    window_tokens: 16_384,
    scope: 'input',
    measurement: 'provider',
    state: 'ready',
    last_context_change: null,
  } as const;
  const running = {
    ...old,
    id: randomUUID(),
    query: 'Check the live context',
    model,
    revision: 1,
    state: 'running' as SavedTurn['state'],
    finished_at: null as SavedTurn['finished_at'],
    answer: null,
  };
  const turn = { ...running, context_budget: measured as ContextBudget };
  chat.turns.items.push(turn);
  chat.active_turn_id = turn.id;
  chat.turn_count++;
  const demo = new DemoClient();
  const signal = new AbortController().signal;
  await page.route('**/model-providers', async (route) => route.fulfill({ json: await demo.modelProviders(signal) }));
  await page.route('**/model-providers/ollama/models', async (route) =>
    route.fulfill({ json: await demo.models('ollama', signal) }),
  );
  let releaseFirst!: () => void;
  const firstSnapshot = new Promise<void>((resolve) => {
    releaseFirst = resolve;
  });
  await page.route(
    (url) => url.pathname === `/api/v1/turns/${turn.id}/events`,
    async (route) => {
      await firstSnapshot;
      await route.fallback();
    },
    { times: 1 },
  );

  await page.goto('/');
  const ring = page.getByRole('button', { name: 'Context budget' });
  const detail = page.getByRole('tooltip');
  const announcement = page.getByRole('status', { name: 'Context changes' });
  await ring.focus();
  await expect(ring).toBeFocused();
  await expect(detail).toContainText('11,800 / 16,384 input tokens');
  await expect(detail).toContainText('qwen3.5:9b');
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
  if (info.project.name === 'mobile') await ring.tap();
  else await ring.hover();
  await expect(detail).toContainText('11,800 / 16,384 input tokens');
  expect(
    (await new AxeBuilder({ page }).include('form[aria-labelledby="composer-title"]').analyze()).violations,
  ).toEqual([]);
  await page.screenshot({ path: `test-results/${info.project.name}-context-budget.png` });
  await page.keyboard.press('Escape');

  await page.getByText('2 saved questions', { exact: true }).click();
  await page.getByRole('button', { name: `${old.query} completed`, exact: true }).click();
  await expect(page.getByRole('heading', { name: old.query })).toBeVisible();
  await ring.click();
  await expect(detail).toContainText('11,800 / 16,384 input tokens');
  const wasAbove = (await detail.boundingBox())!.y < (await ring.boundingBox())!.y;
  turn.revision++;
  turn.context_budget = {
    ...measured,
    used_tokens: 0,
    window_tokens: null,
    measurement: 'estimate',
    state: 'compacting',
  };
  releaseFirst();
  await expect(detail).toContainText('≈0 input tokens');
  await expect(detail).toContainText('Context window unknown');
  await expect(detail).not.toContainText('Estimate');
  const changes = detail.getByRole('group', { name: 'Context changes' });
  await expect(changes).toContainText('Compacting context…');
  await expect(changes).toHaveCSS('border-top-style', 'solid');
  if (wasAbove)
    await expect
      .poll(async () => (await detail.boundingBox())!.y + (await detail.boundingBox())!.height)
      .toBeLessThanOrEqual((await ring.boundingBox())!.y);
  await expect(
    page.getByRole('form', { name: 'Ask DockSight' }).locator('p', { hasText: 'Compacting context…' }),
  ).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  const change = { sequence: 1, kind: 'summarized', before_tokens: 11_800, after_tokens: 6_000 } as const;
  turn.revision++;
  turn.context_budget = { ...measured, used_tokens: 6_000, last_context_change: change };
  await expect(announcement).toHaveText('Context compacted');
  await expect(changes).toContainText('≈11,800 → ≈6,000 input tokens');
  turn.revision++;
  turn.context_budget = { ...turn.context_budget, used_tokens: 6_100 };
  await expect(detail).toContainText('6,100 / 16,384 input tokens');
  await expect(changes).toContainText('≈11,800 → ≈6,000 input tokens');

  turn.revision++;
  turn.state = 'completed';
  turn.finished_at = turn.updated_at;
  chat.active_turn_id = null;
  await expect(page.getByRole('button', { name: 'Stop diagnosis' })).toBeHidden();
  await ring.click();
  await expect(detail).toContainText('Context usage unavailable');
  await expect(detail).toContainText('local-demo');
  await page.getByRole('button', { name: /Choose model/ }).click();
  await page.getByRole('button', { name: model.model, exact: true }).click();
  await ring.click();
  await expect(detail).toContainText('6,100 / 16,384 input tokens');
  await page.getByRole('button', { name: /Choose model/ }).click();
  await page.getByRole('button', { name: 'local-demo', exact: true }).click();
  await ring.click();
  await expect(detail).toContainText('Context usage unavailable');
  await expect(detail).toContainText('local-demo');
  await page.keyboard.press('Escape');

  const next = {
    ...running,
    id: randomUUID(),
    model: { provider: 'ollama', model: 'local-demo' } as const,
    query: 'Follow up with another model',
    context_budget: { ...measured, used_tokens: 0 } as ContextBudget,
  };
  chat.turns.items.push(next);
  chat.active_turn_id = next.id;
  chat.turn_count++;
  await page.evaluate(() => dispatchEvent(new Event('focus')));
  await expect(page.getByRole('button', { name: 'Stop diagnosis' })).toBeVisible();
  await expect.poll(() => api.reads).toContain(`GET /turns/${next.id}/events`);
  next.revision++;
  next.context_budget = {
    ...measured,
    used_tokens: 0,
    last_context_change: { sequence: 1, kind: 'trimmed', before_tokens: null, after_tokens: null },
  };
  await expect(announcement).toHaveText('Some history was omitted from model input');
  await page.getByRole('button', { name: 'Stop diagnosis' }).click();
  await expect.poll(() => api.cancellations).toEqual([next.id]);
  await page.reload();
  await ring.click();
  await expect(changes).toContainText('Some history was omitted from model input');
  await expect(detail).toContainText('0 / 16,384 input tokens');
  await expect(announcement).toBeEmpty();
});
