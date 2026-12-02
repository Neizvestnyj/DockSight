import type { ContextBudget, ContextChange } from '../../../shared/contracts/investigation-contracts';
import { useLocale } from '../../../shared/i18n/locale';
import { providerNames } from '../../../shared/contracts/model-contracts';
import { Hint } from '../../../shared/ui/Hint';
import sharedStyles from '../../../shared/ui/Shared.module.css';
import type { ContextAnnouncement, ContextReading } from '../model/turns';
import styles from './QuestionComposer.module.css';

/** Label the completed change consistently in details and announcements. */
function changeLabel(change: ContextChange) {
  return change.kind === 'trimmed' ? 'Some history was omitted from model input' : 'Context compacted';
}

/** Show a compact occupancy ring with labelled measurement and context-change details. */
export function ContextBudgetIndicator({
  reading,
  announcements = [],
  demo,
}: {
  reading: ContextReading;
  announcements?: readonly ContextAnnouncement[];
  demo: boolean;
}) {
  const { t } = useLocale();
  return (
    <>
      <Hint
        label={t('Context budget')}
        icon={{ className: styles['context-trigger'], content: <ContextRing budget={reading.budget} /> }}
      >
        <ContextDetails reading={reading} demo={demo} />
      </Hint>
      {!demo && (
        <span
          role="status"
          aria-atomic="false"
          aria-relevant="additions"
          aria-label={t('Context changes')}
          className={sharedStyles['sr-only']}
        >
          {announcements.map((announcement) => (
            <span key={`${announcement.turnId}:${announcement.change.sequence}`}>
              {t(changeLabel(announcement.change))}
            </span>
          ))}
        </span>
      )}
    </>
  );
}

/** Show a dashed track if a comparable occupancy ratio is unavailable. */
function ContextRing({ budget }: { budget?: ContextBudget }) {
  const used = measuredTokens(budget);
  const limit = budget?.window_tokens;
  const percent = used !== null && limit ? Math.min(100, (used / limit) * 100) : null;
  return (
    <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
      <circle
        className={styles['context-track']}
        cx="12"
        cy="12"
        r="8"
        pathLength="100"
        strokeDasharray={percent === null ? '4 5' : undefined}
      />
      {percent !== null && percent > 0 && (
        <circle
          className={styles['context-fill']}
          cx="12"
          cy="12"
          r="8"
          pathLength="100"
          strokeDasharray={`${percent} 100`}
          transform="rotate(-90 12 12)"
        />
      )}
    </svg>
  );
}

/** Separate current context usage from changes to the model's context. */
function ContextDetails({ reading: { model, budget }, demo }: { reading: ContextReading; demo: boolean }) {
  const { t } = useLocale();
  const change = budget?.last_context_change;
  const compacting = budget?.state === 'compacting';
  return (
    <span className={styles['context-details']}>
      {demo && <span>{t('Demo · Simulated context')}</span>}
      {model && (
        <span>
          {providerNames[model.provider]} · {model.model}
        </span>
      )}
      <ContextUsage budget={budget} />
      {(compacting || change) && (
        <span className={styles['context-change-details']} role="group" aria-label={t('Context changes')}>
          {compacting && <span>{t('Compacting context…')}</span>}
          {change && <ContextChangeDetails change={change} />}
        </span>
      )}
    </span>
  );
}

/** Identify the usage scope and retain a known count when the limit is unknown. */
function ContextUsage({ budget }: { budget?: ContextBudget }) {
  const { t, locale } = useLocale();
  const used = measuredTokens(budget);
  const limit = budget?.window_tokens ?? null;
  const estimatePrefix = budget?.measurement === 'estimate' ? '≈' : '';
  const measured = used === null ? null : `${estimatePrefix}${used.toLocaleString(locale)}`;
  const usage = [measured, limit?.toLocaleString(locale)].filter((value) => value != null).join(' / ');
  const tokenLabel = budget?.scope === 'input' ? '{usage} input tokens' : '{usage} tokens';
  return (
    <>
      <strong>{used === null ? t('Context usage unavailable') : t(tokenLabel, { usage })}</strong>
      {budget && limit === null && <span>{t('Context window unknown')}</span>}
    </>
  );
}

/** Keep the source of historical input counts independent of current usage. */
function ContextChangeDetails({ change }: { change: ContextChange }) {
  const { t, locale } = useLocale();
  const before = change.before_tokens?.toLocaleString(locale);
  const after = change.after_tokens?.toLocaleString(locale);
  const prefix = change.kind === 'provider_compacted' ? '' : '≈';
  return (
    <>
      <strong>{t(changeLabel(change))}</strong>
      {before && after && <span>{t('{usage} input tokens', { usage: `${prefix}${before} → ${prefix}${after}` })}</span>}
    </>
  );
}

/** Distinguish unavailable usage from a genuine zero measurement. */
function measuredTokens(budget?: ContextBudget) {
  return budget?.measurement === 'unavailable' ? null : (budget?.used_tokens ?? null);
}
