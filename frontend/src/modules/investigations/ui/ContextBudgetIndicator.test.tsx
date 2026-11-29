import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { ContextBudgetIndicator } from './ContextBudgetIndicator';

afterEach(cleanup);

it('describes estimated usage and retains zero in a completed input reduction', () => {
  render(
    <ContextBudgetIndicator
      demo={false}
      reading={{
        model: { provider: 'ollama', model: 'local-demo' },
        budget: {
          used_tokens: 0,
          window_tokens: null,
          scope: 'input',
          measurement: 'estimate',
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
  expect(details).toHaveTextContent('0 input tokens');
  expect(details).toHaveTextContent('Context window unknown');
  expect(details).toHaveTextContent('Estimate');
  expect(details).toHaveTextContent('Older context trimmed');
  expect(details).toHaveTextContent('1,200 → 0 input tokens');
  expect(trigger).toHaveAccessibleDescription(/Context window unknown/);
  fireEvent.keyDown(trigger, { key: 'Escape' });
  expect(screen.queryByRole('tooltip', { hidden: true })).toBeNull();
});
