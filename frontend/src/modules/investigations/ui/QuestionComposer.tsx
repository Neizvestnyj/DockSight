import sharedStyles from '../../../shared/ui/Shared.module.css';
import controlStyles from '../../../shared/ui/Controls.module.css';
import { ArrowRight, MessageSquare, Square } from 'lucide-react';
import type { DiagnosticTarget, GroupTarget } from '../../../shared/contracts/contracts';
import { useLocale } from '../../../shared/i18n/locale';
import type { MessageKey } from '../../../shared/i18n/messages';
import { Hint } from '../../../shared/ui/Hint';
import type { ContextAnnouncement, ContextReading } from '../model/turns';
import { ContextBudgetIndicator } from './ContextBudgetIndicator';
import styles from './QuestionComposer.module.css';

/** Render the existing question controls while the investigation owns its draft and lifecycle. */
export function QuestionComposer({
  draft,
  setDraft,
  host,
  context,
  contextAnnouncements,
  demo,
  blockedReason,
  running,
  hasTurn,
  group,
  target,
  debugScope,
  submit,
  stop,
}: {
  draft: string;
  setDraft: (value: string) => void;
  host: string;
  context: ContextReading;
  contextAnnouncements: readonly ContextAnnouncement[];
  demo: boolean;
  blockedReason?: MessageKey;
  running: boolean;
  hasTurn: boolean;
  group?: GroupTarget;
  target?: DiagnosticTarget;
  debugScope?: string;
  submit: (query: string, target?: DiagnosticTarget, debugOptIn?: boolean) => void;
  stop: () => void;
}) {
  const { t, locale } = useLocale();
  const debug = useRef<HTMLInputElement>(null);
  const reason = blockedReason ?? (!host ? 'Select a host' : undefined);
  const canSubmit = !running && !reason && Boolean(draft.trim());

  /** Consume the one-shot choice identically for button and keyboard submission. */
  function submitDraft() {
    const choice = debug.current;
    const optedIn = choice?.checked ?? false;
    if (choice) choice.checked = false;
    submit(draft, group ?? target, optedIn);
  }
  const submitButton = (
    <button className={`primary ${controlStyles['primary']}`} type="submit" disabled={!canSubmit}>
      {t('Investigate')}
      <ArrowRight size={15} />
    </button>
  );
  return (
    <form
      className={styles['composer']}
      aria-labelledby="composer-title"
      onSubmit={(event) => {
        event.preventDefault();
        if (canSubmit) submitDraft();
      }}
    >
      <div className={styles['composer-heading']}>
        <MessageSquare size={18} aria-hidden="true" />
        <h2 id="composer-title">{t('Ask DockSight')}</h2>
        <p>{t(composerStatus(context, running, hasTurn))}</p>
      </div>
      <div className={`${styles['composer-entry']} ${controlStyles['editable-frame']}`}>
        <label htmlFor="query" className={`sr-only ${sharedStyles['sr-only']}`}>
          {t(hasTurn ? 'Continue the investigation' : 'Ask DockSight')}
        </label>
        <textarea
          id="query"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={4000}
          rows={3}
          aria-describedby="composer-scope"
          placeholder={t(hasTurn ? 'What else should we check?' : 'Why did this container exit?')}
          onKeyDown={(event) => {
            if ((event.metaKey || event.ctrlKey) && event.key === 'Enter' && canSubmit) {
              event.preventDefault();
              submitDraft();
            }
          }}
        />
        <div className={`${styles['composer-foot']} composer-foot`}>
          <span id="composer-scope">
            <span className={`scope-dot ${sharedStyles['scope-dot']}`} />
            {host || t('Select a host')}
            {group && (
              <span className={styles['composer-group']}>
                {' '}
                · {group.kind === 'compose' ? 'Compose' : 'Swarm'} / {group.name}
              </span>
            )}
            <span className={styles['composer-hint']}>{t(' · Read-only diagnosis')}</span>
          </span>
          {debugScope && !running && (
            <label key={debugScope} className={styles['debug-choice']}>
              <input ref={debug} type="checkbox" /> {t('Debug next request')}
            </label>
          )}
          <div className={styles['composer-actions']}>
            <span className={`${styles['query-limit']} query-limit`}>
              {draft.length
                ? `${draft.length.toLocaleString(locale)} / ${Number(4000).toLocaleString(locale)}`
                : t('Ctrl / ⌘ + Enter to send')}
            </span>
            <ContextBudgetIndicator reading={context} announcements={contextAnnouncements} demo={demo} />
            {running ? (
              <button type="button" className={`primary ${controlStyles['primary']}`} onClick={stop}>
                <Square size={12} />
                {t('Stop diagnosis')}
              </button>
            ) : (
              <Hint label={t('Why diagnosis is unavailable')} control={submitButton}>
                {reason ? t(reason) : undefined}
              </Hint>
            )}
          </div>
        </div>
      </div>
    </form>
  );
}

/** Describe the current composer state, giving confirmed compaction precedence. */
function composerStatus(context: ContextReading, running: boolean, hasTurn: boolean): MessageKey {
  if (context.budget?.state === 'compacting') return 'Compacting context…';
  if (running) return 'Following the evidence';
  return hasTurn ? 'Continue the investigation' : 'Read-only diagnosis';
}
import { useRef } from 'react';
