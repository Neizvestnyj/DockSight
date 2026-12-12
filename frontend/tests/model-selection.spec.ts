import { DemoClient, demoSystemStatus } from '../src/infrastructure/demo/demo';
import { openDemo } from './helpers/demo';
import { savedApi } from './helpers/saved-api';
import { chooseOption } from './helpers/select';
import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test('switches simulated models without losing the investigation, draft or prepared action', async ({ page }, info) => {
  const requests: string[] = [];
  page.on('request', (request) => {
    if (request.url().includes('/api/v1/')) requests.push(request.url());
  });
  await openDemo(page, { example: true });
  await page.getByRole('textbox').fill('Keep this follow-up');
  await page.getByRole('button', { name: 'Review stop' }).click();
  const action = await page.getByRole('dialog').locator('.confirmation-facts code').last().innerText();
  await page.keyboard.press('Escape');
  const trigger = page.getByRole('button', { name: /Choose model/ });
  await trigger.click();
  const picker = page.getByRole('dialog', { name: 'Choose model' });
  await expect(picker).toContainText('Demo models · no provider requests');
  const provider = picker.getByRole('combobox', { name: 'Provider' });
  await provider.click();
  await expect(picker.getByRole('option', { name: 'OpenAI · Not configured', exact: true })).toHaveAttribute(
    'aria-disabled',
    'true',
  );
  await provider.press('End');
  await expect(picker.locator('[role="option"][data-active="true"]')).toContainText('Gemini');
  await provider.press('Escape');
  await expect(provider).toContainText('Ollama');
  await chooseOption(picker.getByRole('combobox', { name: 'Provider' }), 'gemini');
  const search = picker.getByRole('searchbox', { name: 'Search models' });
  const searchFrame = search.locator('..');
  const searchBox = await searchFrame.boundingBox();
  await provider.press('Tab');
  await expect(search).toBeFocused();
  await picker.screenshot({ path: info.outputPath('model-search-focus.png') });
  await expect(searchFrame).toHaveCSS('outline-offset', '-2px');
  await expect(searchFrame).toHaveCSS('outline-width', '2px');
  await expect(search).toHaveCSS('outline-style', 'none');
  expect(await searchFrame.boundingBox()).toEqual(searchBox);
  await search.fill('not-a-model');
  await expect(picker).toContainText('No matching models.');
  await search.fill('');
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: `test-results/${info.project.name}-model-picker.png` });
  await picker.getByRole('button', { name: 'gemini-demo' }).click();
  await expect(trigger).toContainText('gemini-demo');
  await expect(trigger).toBeFocused();
  await expect(page.getByRole('textbox')).toHaveValue('Keep this follow-up');
  await expect(page.getByText('Diagnostic conclusion')).toBeVisible();
  await page.getByRole('button', { name: 'Review stop' }).click();
  expect(await page.getByRole('dialog').locator('.confirmation-facts code').last().innerText()).toBe(action);
  await page.keyboard.press('Escape');
  await chooseOption(page.getByRole('combobox', { name: 'Language' }), 'ru');
  await page.getByRole('button', { name: /Выбрать модель/ }).click();
  await expect(page.getByRole('dialog', { name: 'Выбрать модель' })).toContainText('gemini-demo');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('textbox')).toHaveValue('Keep this follow-up');
  expect(requests.every((url) => url.endsWith('/auth/session'))).toBe(true);
});

test('disables selection during a diagnostic turn and resets it after page reload', async ({ page }) => {
  await openDemo(page);
  const trigger = page.getByRole('button', { name: /Choose model/ });
  await trigger.click();
  await chooseOption(page.getByRole('dialog').getByRole('combobox', { name: 'Provider' }), 'gemini');
  await page.getByRole('button', { name: 'gemini-demo' }).click();
  await page.getByRole('textbox').fill('Inspect payments-api');
  await page.getByRole('button', { name: 'Investigate', exact: true }).click();
  await expect(trigger).toBeDisabled();
  await expect(trigger).toBeEnabled({ timeout: 15_000 });
  await page.reload();
  await page.getByRole('button', { name: 'Explore Demo' }).click();
  await expect(trigger).toContainText('qwen3.5:9b');
});

test('selects DeepSeek from the configured API catalog and displays its status', async ({ page }) => {
  await savedApi(page);
  const provider = 'deepseek';
  const model = 'deepseek-flash';
  const providers = await new DemoClient().modelProviders(new AbortController().signal);
  await page.route('**/api/v1/model-providers', (route) =>
    route.fulfill({
      json: {
        ...providers,
        providers: providers.providers.map((row) => (row.id === provider ? { ...row, configured: true } : row)),
      },
    }),
  );
  await page.route('**/api/v1/model-providers/deepseek/models', (route) =>
    route.fulfill({
      json: {
        schema_version: 1,
        provider,
        models: [{ id: model }],
        state: 'ready',
        code: 'ok',
        checked_at: new Date().toISOString(),
        refreshing: false,
      },
    }),
  );
  await page.route(/\/api\/v1\/system\/status(?:\?|$)/, (route) => {
    const query = new URL(route.request().url()).searchParams;
    const status = demoSystemStatus(query.get('host'));
    if (query.get('provider') === provider) {
      expect(query.get('model')).toBe(model);
      return route.fulfill({ json: { ...status, provider, model } });
    }
    return route.fulfill({ json: status });
  });
  await page.goto('/');
  const trigger = page.getByRole('button', { name: /Choose model/ });
  await trigger.click();
  const picker = page.getByRole('dialog', { name: 'Choose model' });
  await chooseOption(picker.getByRole('combobox', { name: 'Provider' }), provider);
  await picker.getByRole('button', { name: model }).click();
  await expect(trigger).toContainText(model);
  await page.getByRole('button', { name: 'System status' }).click();
  await expect(page.getByRole('dialog', { name: 'System status' })).toContainText('DeepSeek · deepseek-flash');
});
