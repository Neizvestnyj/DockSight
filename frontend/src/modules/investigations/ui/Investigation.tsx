import feedbackStyles from '../../../shared/ui/Feedback.module.css';
import sharedStyles from '../../../shared/ui/Shared.module.css';
import controlStyles from '../../../shared/ui/Controls.module.css';
import {
  diagnosticErrors,
  diagnosticOperations,
  isMessageKey,
  stateLabel,
  targetKindLabel,
  type MessageKey,
} from '../../../shared/i18n/messages';
import { useLocale } from '../../../shared/i18n/locale';
import { useLayoutEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowRight, ArrowUpRight, Check, LoaderCircle, Terminal, TriangleAlert } from 'lucide-react';
import { targetKey } from '../../../shared/contracts/contracts';
import type {
  Action,
  Answer,
  Container,
  DiagnosticTarget,
  Evidence,
  GroupTarget,
} from '../../../shared/contracts/contracts';
import type { Transport } from '../../../shared/contracts/transport';
import type { SavedTurn } from '../../../shared/contracts/investigation-contracts';
import type { ModelSelection } from '../../../shared/contracts/model-contracts';
import { evidenceResource, type EvidenceInspection } from '../model/evidence';
import { useQuestionView } from '../model/useQuestionView';
import type { Turn } from '../model/turns';
import { ActionReview } from '../../actions';
import type { useInvestigation } from '../model/useInvestigation';
import { DiagnosticTrace } from './DiagnosticTrace';
import { GroupReport } from './GroupReport';
import { AnswerGrid } from './AnswerGrid';
import { QuestionComposer } from './QuestionComposer';
import { TurnNavigation } from './TurnNavigation';
import { GroupClarification } from './GroupClarification';
import { HostOverview } from './HostOverview';
import { utc } from '../../../shared/lib/format';
import styles from './Investigation.module.css';

const EVIDENCE_HIGHLIGHT_MS = 2500;

interface Props {
  investigation: ReturnType<typeof useInvestigation>;
  client: Transport;
  demo: boolean;
  containers: Container[];
  draft: string;
  setDraft: (value: string) => void;
  host: string;
  selectedModel?: ModelSelection;
  blockedReason?: MessageKey;
  group?: GroupTarget;
  target?: DiagnosticTarget;
  searchTurn?: SavedTurn;
  active?: boolean;
  debugScope?: string;
  openExample?: () => void;
}

/** Compose conclusions, typed observations, and an always-available follow-up query. */
export function Investigation({
  investigation,
  client,
  demo,
  containers,
  draft,
  setDraft,
  host,
  selectedModel,
  blockedReason,
  group,
  target,
  searchTurn,
  active = true,
  debugScope,
  openExample,
}: Props) {
  const { t } = useLocale();
  const blocked = Boolean(blockedReason);
  const { turns, running, run, chooseTarget, stop } = investigation;
  const { turn, question, chooseView, anchoring, readOnlyAnchor } = useQuestionView(turns, searchTurn, active);
  const { inspection, selected, inspect, panel } = useEvidenceInspection(turn, active);
  const [review, setReview] = useState<Action | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, Action>>({});
  const [keys] = useState(() => new Map<string, string>());
  const answer = turn?.answer;
  const displayedQuery = queryText();
  const localError = turn?.errorSource === 'client' && turn.error;
  const errorMessage = localizedError();
  const narrative = (text: string) => (demo && isMessageKey(text) ? t(text) : text);

  /** Translate only a known Demo query, leaving operator text verbatim. */
  function queryText() {
    return turn?.exampleQuery && isMessageKey(turn.query) ? t(turn.query) : turn?.query;
  }

  /** Keep server-authored errors verbatim while translating known client and Demo messages. */
  function localizedError() {
    const diagnosticError =
      turn?.code && Object.hasOwn(diagnosticErrors, turn.code) ? diagnosticErrors[turn.code] : undefined;
    return localError
      ? t(isMessageKey(localError) ? localError : 'Connection failed. Retry manually.')
      : diagnosticError
        ? t(diagnosticError)
        : demo && turn?.error && isMessageKey(turn.error)
          ? t(turn.error)
          : turn?.error;
  }

  /** Submit one host-bound query and keep its text available for a manual retry. */
  function submit(query: string, target?: DiagnosticTarget, debugOptIn = false) {
    if (blocked) return;
    chooseView();
    void run(query, false, target, debugOptIn);
    if (demo) setDraft('');
  }

  /** Clear a one-time preview when the operator chooses a different question in this archive. */
  function navigateQuestion(id?: string) {
    if ((id ?? turns.at(-1)?.id) !== turn?.id) investigation.discardDebug?.();
    chooseView(id);
  }

  /** Start an explicit scope-specific turn while retaining the operator's unrelated draft and history. */
  function narrow(target: DiagnosticTarget) {
    if (blocked || running) return;
    const query =
      target.kind === 'container'
        ? t('Investigate this container ({id}). What happened, and what evidence supports it?', { id: target.id })
        : t('Investigate the {kind} group {name}. Check every member and explain the failures.', {
            kind: target.kind === 'compose' ? 'Compose' : 'Swarm',
            name: target.name,
          });
    chooseView();
    const boundedTarget =
      client.history && target.kind === 'container' ? { ...target, name: target.name.slice(0, 256) } : target;
    void run(query, true, boundedTarget);
  }

  /** Show the selected question, scope, attempts, and progress. */
  function questionHistory(turn: Turn) {
    return (
      <>
        <div className={`${styles['query-line']} query-line`}>
          <span className={`${styles['query-glyph']}`} aria-hidden="true">
            ↳
          </span>
          <h2 ref={question} tabIndex={-1}>
            {displayedQuery}
          </h2>
          <span className={`muted ${controlStyles['muted']} ${styles['query-author']}`}>{t('Operator')}</span>
        </div>
        {turn.createdAt && (
          <p className={`section-note ${controlStyles['section-note']}`}>
            {t('Saved {time} · historical evidence', { time: utc(turn.createdAt, true) })}
          </p>
        )}
        {turn.attempts && turn.attempts.length > 1 && (
          <details className={`${styles['saved-attempts']}`}>
            <summary>{t('{count} diagnostic attempts', { count: turn.attempts.length })}</summary>
            {turn.attempts.map((attempt) => (
              <p key={attempt.id}>
                <time dateTime={attempt.updated_at}>{utc(attempt.updated_at, true)}</time> ·{' '}
                {stateLabel(attempt.state, t, true)} · <code>{attempt.request_id}</code>
              </p>
            ))}
          </details>
        )}
        {turn.target && (
          <p className={`section-note ${controlStyles['section-note']} ${styles['query-scope']} query-scope`}>
            {t('Scope')}: {targetKindLabel(turn.target.kind, t)} / {turn.target.name}
          </p>
        )}
        {turn.progress.length > 0 && (
          <div className={`${styles['progress']}`} role="status" aria-label={t('Diagnostic progress')}>
            {turn.progress.map((row, index) => (
              <span
                key={index}
                className={row.state === 'failed' ? `warning-text ${controlStyles['warning-text']}` : ''}
              >
                {row.state === 'running' ? (
                  <LoaderCircle size={13} className={`spin ${feedbackStyles['spin']}`} />
                ) : row.state === 'failed' ? (
                  <TriangleAlert size={13} />
                ) : (
                  <Check size={13} />
                )}
                {diagnosticOperations[row.tool]
                  ? t(diagnosticOperations[row.tool]!)
                  : t('Read tool: {tool}', { tool: row.tool })}
                {demo && row.state === 'running' ? t(' · simulated') : ''}
              </span>
            ))}
          </div>
        )}
      </>
    );
  }

  /** Show the current evidence collection state. */
  function pendingObservation(turn: Turn) {
    return (
      <>
        {turn.state === 'running' && !answer && (
          <div className={`${styles['collecting']} collecting`}>
            <LoaderCircle className={`spin ${feedbackStyles['spin']}`} size={19} />
            <div>
              <strong>{t('Following the evidence')}</strong>
              <p>{t('Collecting read-only Docker observations. Cards arrive with the validated answer.')}</p>
            </div>
          </div>
        )}
      </>
    );
  }

  /** Show the interpretation and its retained supporting evidence. */
  function answerConclusion() {
    return (
      <>
        {answer && (
          <>
            <section className={`${styles['conclusion']} conclusion`} aria-label={t('Model explanation')}>
              <div className={`${styles['conclusion-label']}`}>
                <span className={`${styles['sight-line']}`} aria-hidden="true" />
                <h2>{t('Diagnostic conclusion')}</h2>
                <span className={answer.uncertain ? styles.uncertainty : styles['model-label']}>
                  {t(
                    answer.cause
                      ? answer.uncertain || answer.cause.unknowns.length
                        ? 'Partially explained'
                        : 'Model explanation'
                      : answer.uncertain
                        ? 'Cause uncertain'
                        : 'Model explanation',
                  )}
                </span>
              </div>
              <p>{demo && isMessageKey(answer.summary) ? t(answer.summary) : answer.summary}</p>
              {answer.cause && (
                <dl className={`${styles['cause-details']}`}>
                  <div>
                    <dt>{t('Immediate failure')}</dt>
                    <dd>{narrative(answer.cause.immediate)}</dd>
                  </div>
                  {answer.cause.underlying && (
                    <div>
                      <dt>{t('Underlying cause')}</dt>
                      <dd>{narrative(answer.cause.underlying)}</dd>
                    </div>
                  )}
                  {answer.cause.unknowns.length > 0 && (
                    <div>
                      <dt>{t('Still unknown')}</dt>
                      <dd>
                        {answer.cause.unknowns.map((text, index) => (
                          <p key={index}>{narrative(text)}</p>
                        ))}
                      </dd>
                    </div>
                  )}
                  <div>
                    <dt className={`sr-only ${sharedStyles['sr-only']}`}>{t('Source')}</dt>
                    <dd>
                      <button
                        type="button"
                        className={`evidence-link ${controlStyles['evidence-link']}`}
                        onClick={() => inspect(answer.cause!.evidence_ids[0]!)}
                      >
                        {t('Supporting observations')}
                        <ArrowUpRight size={13} />
                      </button>
                    </dd>
                  </div>
                </dl>
              )}
              {answer.uncertain && !answer.cause && (
                <p className={`${styles['uncertain-note']}`}>
                  {t('The collected observations do not establish a definitive cause.')}
                </p>
              )}
              <div className={`${styles['evidence-chain']}`}>
                <span>{t('Trace the evidence')}</span>
                <ArrowRight size={13} />
                {answer.evidence
                  .filter((row) => row.kind === 'container' || row.kind === 'logs')
                  .slice(0, 3)
                  .map((row) => (
                    <ConclusionEvidenceLink key={row.id} answer={answer} source={row} inspect={inspect} />
                  ))}
                {!answer.evidence.length && <span>{t('No supporting evidence returned')}</span>}
              </div>
            </section>
          </>
        )}
      </>
    );
  }

  /** Explain interrupted or failed turns and preserve explicit retry. */
  function turnFailure(turn: Turn) {
    return (
      <>
        {(turn.state === 'failed' || turn.state === 'stopped' || turn.state === 'interrupted') && (
          <section className={`turn-error ${sharedStyles['turn-error']}`} aria-label={t('Diagnostic interruption')}>
            <TriangleAlert size={18} />
            <div>
              <h3>{t(turn.state === 'stopped' ? 'Diagnosis stopped' : 'Diagnosis could not finish')}</h3>
              <p role={turn.state === 'failed' ? 'alert' : undefined}>
                {errorMessage ?? t('Collection was cancelled. Submit again when you are ready.')}
              </p>
              {turn.code && (
                <p className={`section-note ${controlStyles['section-note']}`}>
                  {turn.code}
                  {turn.requestId ? t(' · Request {id}', { id: turn.requestId }) : ''}
                </p>
              )}
              {localError && !isMessageKey(localError) && (
                <details>
                  <summary>{t('Technical details')}</summary>
                  <p>{localError}</p>
                </details>
              )}
              <button
                className={`secondary ${controlStyles['secondary']}`}
                disabled={running || blocked || turn.code === 'history_unsupported'}
                onClick={() => submit(turn.query, turn.target)}
              >
                {t('Retry diagnosis')}
                <ArrowRight size={14} />
              </button>
            </div>
          </section>
        )}
      </>
    );
  }

  /** Keep clarification, trace, and historical evidence attached to the selected turn. */
  function turnEvidence(turn: Turn) {
    return (
      <>
        {turn.state === 'awaiting_selection' && turn.selection && (
          <GroupClarification
            selection={turn.selection}
            host={host}
            disabled={clarificationBlocked()}
            choose={(target) => {
              chooseView(turn.id);
              void chooseTarget(turn.id, target);
            }}
          />
        )}
        <DiagnosticTrace
          key={`${turn.id}:${turn.target ? targetKey(turn.target) : ''}`}
          turn={turn}
          host={host}
          demo={demo}
          debugPreview={investigation.debugPreview}
        />
        {answer?.group && <GroupReport report={answer.group} evidence={answer.evidence} inspect={inspect} />}
        {answer?.host_overview && (
          <HostOverview
            report={answer.host_overview}
            evidence={answer.evidence}
            inspect={inspect}
            narrow={narrow}
            disabled={running || blocked}
          />
        )}
        {answer && (
          <AnswerGrid
            key={`answer-${turn.serverTurnId ?? turn.id}`}
            answer={answer}
            selected={selected?.id ?? null}
            inspection={inspection}
            panel={panel}
            inspect={inspect}
            review={setReview}
            outcomes={outcomes}
            demo={demo}
          />
        )}
      </>
    );
  }

  /** Clarification needs a question in the currently loaded turn owner. */
  function clarificationBlocked() {
    return running || blocked || readOnlyAnchor;
  }

  /** Return from the matched snapshot to the live end of the investigation. */
  function searchNavigation() {
    return anchoring ? (
      <button type="button" className={controlStyles['text-button']} onClick={() => navigateQuestion()}>
        {t('Back to latest answer')}
      </button>
    ) : null;
  }

  return (
    <>
      <div className="investigation-content">
        {investigation.error && (
          <p className={`inline-warning ${controlStyles['inline-warning']}`} role="status">
            {investigation.errorSource !== 'server' && isMessageKey(investigation.error)
              ? t(investigation.error)
              : investigation.error}
          </p>
        )}
        {investigation.nextCursor && (
          <button
            className={`secondary ${controlStyles['secondary']}`}
            disabled={investigation.olderLoading}
            onClick={() => void investigation.older()}
          >
            {t('Older answers')}
          </button>
        )}
        <TurnNavigation turns={turns} saved={Boolean(client.history)} choose={navigateQuestion} />
        {searchNavigation()}
        {turn ? (
          <>
            {questionHistory(turn)}
            {pendingObservation(turn)}
            {answerConclusion()}
            {turnFailure(turn)}
            {turnEvidence(turn)}
          </>
        ) : (
          <section className={`${styles['first-run']}`}>
            <div className={`${styles['first-run-mark']}`}>
              <Terminal size={26} />
            </div>
            <h2>{t('Start an investigation')}</h2>
            <p>
              {t('Ask what happened on {host}. DockSight will gather observations before explaining them.', {
                host: host || t('a configured host'),
              })}
            </p>
            <div className={styles['first-run-actions']}>
              <button
                className={`secondary ${controlStyles['secondary']}`}
                onClick={() => setDraft(t('Which containers need attention, and why?'))}
              >
                {t('Check this host')}
                <ArrowDown size={14} />
              </button>
              {openExample && (
                <button className={`secondary ${controlStyles['secondary']}`} onClick={openExample}>
                  {t('View example')}
                  <ArrowRight size={14} aria-hidden="true" />
                </button>
              )}
            </div>
          </section>
        )}
      </div>
      <QuestionComposer
        draft={draft}
        setDraft={setDraft}
        host={host}
        context={investigation.contextReading(selectedModel)}
        contextAnnouncements={investigation.contextAnnouncements}
        demo={demo}
        blockedReason={blockedReason}
        running={running}
        hasTurn={Boolean(turn)}
        group={group}
        target={target}
        debugScope={debugScope}
        submit={submit}
        stop={() => void stop()}
      />
      {review && (
        <ActionReview
          key={review.id}
          action={outcomes[review.id] ?? review}
          client={client}
          demo={demo}
          name={containers.find((row) => row.id === review.container_id)?.name}
          close={() => setReview(null)}
          keys={keys}
          update={(action) => setOutcomes((previous) => ({ ...previous, [action.id]: action }))}
        />
      )}
    </>
  );
}

/** Keep the selected source and its temporary highlight within the currently displayed attempt. */
function useEvidenceInspection(turn: Turn | undefined, active: boolean) {
  const attempt = active ? (turn?.serverTurnId ?? turn?.id) : undefined;
  const rows = turn?.answer?.evidence;
  const [selection, setSelection] = useState<{ attempt?: string; id?: string; inspection?: EvidenceInspection }>({
    attempt,
  });
  const panel = useRef<HTMLElement>(null);
  if (selection.attempt !== attempt) setSelection({ attempt });
  const current = selection.attempt === attempt ? selection : undefined;
  const inspection = current?.inspection;
  const selected = rows?.find((row) => row.id === current?.id) ?? rows?.[0];

  useLayoutEffect(() => {
    if (!inspection) return;
    const destination = panel.current;
    if (inspection.mode === 'navigate' && destination?.dataset.evidenceId === inspection.id) {
      destination.focus({ preventScroll: true });
      const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      destination.scrollIntoView?.({ behavior: reduceMotion ? 'instant' : 'smooth', block: 'start' });
    }

    const timer = window.setTimeout(() => {
      setSelection((previous) =>
        previous.inspection === inspection ? { ...previous, inspection: undefined } : previous,
      );
    }, EVIDENCE_HIGHLIGHT_MS);
    return () => window.clearTimeout(timer);
  }, [inspection]);

  /** Select and highlight the retained observation again on a repeated click. */
  function inspect(id: string, mode: EvidenceInspection['mode'] = 'navigate') {
    if (attempt && rows?.some((row) => row.id === id)) setSelection({ attempt, id, inspection: { id, mode } });
  }

  return { inspection, selected, inspect, panel };
}

/** Name a retained source with the same resource label used at the destination. */
function ConclusionEvidenceLink({
  answer,
  source,
  inspect,
}: {
  answer: Answer;
  source: Evidence;
  inspect: (id: string) => void;
}) {
  const { t } = useLocale();
  const name = evidenceResource(source, answer).observedName;
  const logs = source.kind === 'logs';
  const label = name
    ? t(logs ? 'Log evidence: {name}' : 'Container evidence: {name}', { name })
    : t(logs ? 'Log evidence' : 'Container evidence');
  const accessibleName = name
    ? t(logs ? 'View log evidence: {name}' : 'View container evidence: {name}', { name })
    : t(logs ? 'View log evidence' : 'View container evidence');
  return (
    <button
      className={`evidence-link ${controlStyles['evidence-link']}`}
      type="button"
      aria-controls="evidence-observation"
      aria-label={accessibleName}
      onClick={() => inspect(source.id)}
    >
      {label}
      <ArrowUpRight size={13} aria-hidden="true" />
    </button>
  );
}
