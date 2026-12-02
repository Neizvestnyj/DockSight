import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { ContextBudgetIndicator } from './ContextBudgetIndicator';

afterEach(cleanup);

it.each([
  ['provider', '0 input tokens'],
  ['estimate', '≈0 input tokens'],
] as const)('describes the estimated reduction with %s occupancy', (measurement, usage) => {
  render(
    <ContextBudgetIndicator
      demo={false}
      reading={{
        model: { provider: 'ollama', model: 'local-demo' },
        budget: {
          used_tokens: 0,
          window_tokens: null,
          scope: 'input',
          measurement,
          state: 'ready',
          last_context_change: { sequence: 1, kind: 'trimmed', before_tokens: 1_200, after_tokens: 0 },
        },
      }}
    />,
  );
  const trigger = screen.getByRole('button', { name: 'Context budget' });
  fireEvent.focus(trigger);
  // Chrome verifies native popover visibility in the composer browser spec.
  const details = screen.getByRole('tooltip', { hidden: true });
  expect(within(details).getByText(usage)).toBeInTheDocument();
  expect(details).toHaveTextContent('Context window unknown');
  expect(details).not.toHaveTextContent(/estimate/i);
  const changes = within(details).getByRole('group', { hidden: true });
  expect(within(changes).getByText('Some history was omitted from model input')).toBeInTheDocument();
  expect(within(changes).getByText('≈1,200 → ≈0 input tokens')).toBeInTheDocument();
  expect(changes).not.toContainElement(within(details).getByText(usage));
  expect(trigger).toHaveAccessibleDescription(/Context window unknown/);
  fireEvent.keyDown(trigger, { key: 'Escape' });
  expect(screen.queryByRole('tooltip', { hidden: true })).toBeNull();
});
