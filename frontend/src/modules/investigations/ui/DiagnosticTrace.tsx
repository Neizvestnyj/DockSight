import feedbackStyles from '../../../shared/ui/Feedback.module.css';
import controlStyles from '../../../shared/ui/Controls.module.css';
import { useEffect, useId, useState } from 'react';
import { ArrowLeft, Braces, Check, ChevronDown, Copy, LoaderCircle, Square, TriangleAlert } from 'lucide-react';
import type { TraceStep } from '../../../shared/contracts/contracts';
import { utc } from '../../../shared/lib/format';
import { useLocale } from '../../../shared/i18n/locale';
import { diagnosticOperations } from '../../../shared/i18n/messages';
import type { Turn } from '../model/turns';
import styles from './DiagnosticTrace.module.css';

/** Keep debugging data inside its original turn, with no provider requests or browser persistence. */
export function DiagnosticTrace({
  turn,
  host,
  demo,
  debugPreview,
}: {
  turn: Turn;
  host: string;
  demo: boolean;
  debugPreview?: DebugPreview;
}) {
  const { t, locale } = useLocale();
  const debug = exactPreview(debugPreview, turn.serverTurnId);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showDetail, setShowDetail] = useState(false);
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const detailsId = useId();
  const trace = turn.trace;
  const selected = selectedTraceStep(trace, selectedId);

  useEffect(() => {
    if (!selectedId || !window.matchMedia?.('(max-width: 1100px)').matches) return;
    const target = document.getElementById(showDetail ? detailsId : `${detailsId}-${selectedId}`);
    target?.focus({ preventScroll: true });
    target?.scrollIntoView?.({ block: 'nearest' });
  }, [detailsId, selectedId, showDetail]);

  /** Copy only the public trace, excluding the operator's query, credentials, and action execution keys. */
  async function copyTrace() {
    try {
      await navigator.clipboard.writeText(
        JSON.stringify(
          {
            schema_version: 1,
            simulated: demo,
            host,
            request_id: turn.requestId ?? null,
            turn_id: turn.serverTurnId ?? null,
            state: turn.state,
            ...trace,
          },
          null,
          2,
        ),
      );
      setCopyState('copied');
    } catch {
      setCopyState('failed');
    }
  }

  return (
    <details className={`${styles['diagnostic-trace']} diagnostic-trace`}>
      <summary>
        <ChevronDown size={15} className={`${styles['trace-chevron']}`} aria-hidden="true" />
        <Braces size={15} aria-hidden="true" />
        <span>{t('Diagnostic trace')}</span>
        <span className={`${styles['trace-count']}`}>
          {trace ? t('{count} recorded steps', { count: trace.steps.length }) : t('Not recorded')}
        </span>
      </summary>
      <div className={`${styles['trace-content']}`}>
        {!trace ? (
          <p className={`empty-note ${controlStyles['empty-note']}`}>
            {t('No trace was recorded for this turn. Run a new diagnosis to capture its steps.')}
          </p>
        ) : (
          <>
            <div className={`${styles['trace-heading']}`}>
              <div>
                <strong>
                  {trace.provider ?? t('Unavailable')} · <code>{trace.model ?? t('Unavailable')}</code>
                </strong>
                <p>{demo ? t('Simulated trace · no model request') : t('Recorded by the diagnostic backend')}</p>
              </div>
              <div className={`${styles['trace-copy']}`}>
                <span role="status">
                  {copyState === 'copied' ? t('Trace copied') : copyState === 'failed' ? t('Could not copy trace') : ''}
                </span>
                <button className={`secondary ${controlStyles['secondary']}`} onClick={() => void copyTrace()}>
                  <Copy size={14} />
                  {t('Copy trace')}
                </button>
              </div>
            </div>
            <dl className={`${styles['trace-identifiers']}`}>
              <div>
                <dt>{t('Request ID')}</dt>
                <dd>
                  <code>{turn.requestId ?? t('Unavailable')}</code>
                </dd>
              </div>
              <div>
                <dt>{t('Turn ID')}</dt>
                <dd>
                  <code>{turn.serverTurnId ?? t('Unavailable')}</code>
                </dd>
              </div>
              <div>
                <dt>{t('Started')}</dt>
                <dd>
                  {trace.started_at ? (
                    <time dateTime={trace.started_at}>
                      {trace.started_at.slice(0, 10)} · {utc(trace.started_at)}
                    </time>
                  ) : (
                    t('Unavailable')
                  )}
                </dd>
              </div>
            </dl>
            <div className={`${styles['trace-layout']} trace-layout${showDetail ? ' show-detail' : ''}`}>
              <ol className={`${styles['trace-steps']}`} aria-label={t('Recorded diagnostic steps')}>
                {trace.steps.map((step) => {
                  const interrupted = step.state === 'running' && turn.state !== 'running';
                  const label = diagnosticOperations[step.operation];
                  return (
                    <li key={step.id}>
                      <button
                        id={`${detailsId}-${step.id}`}
                        className={`${styles['trace-step']} trace-step ${selected?.id === step.id ? 'selected' : ''}`}
                        aria-pressed={selected?.id === step.id}
                        aria-controls={detailsId}
                        onClick={() => {
                          setSelectedId(step.id);
                          setShowDetail(true);
                        }}
                      >
                        <span className={`${styles['trace-mark']} ${step.state}`} aria-hidden="true">
                          {interrupted ? (
                            <Square size={14} />
                          ) : step.state === 'running' ? (
                            <LoaderCircle size={14} className={`spin ${feedbackStyles['spin']}`} />
                          ) : step.state === 'failed' ? (
                            <TriangleAlert size={14} />
                          ) : (
                            <Check size={14} />
                          )}
                        </span>
                        <span className={`${styles['trace-step-name']}`}>
                          {label ? t(label) : step.operation}
                          <small>
                            {t(
                              interrupted
                                ? 'Interrupted'
                                : step.state === 'running'
                                  ? 'Running'
                                  : step.state === 'failed'
                                    ? 'Failed'
                                    : 'Succeeded',
                            )}
                          </small>
                        </span>
                        <span className={`${styles['trace-duration']}`}>
                          {step.duration_ms === null
                            ? '—'
                            : t('{duration} ms', { duration: step.duration_ms.toLocaleString(locale) })}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
              <section
                id={detailsId}
                className={`${styles['trace-detail']}`}
                aria-label={t('Trace step details')}
                tabIndex={-1}
              >
                <button
                  className={`text-button ${controlStyles['text-button']} ${styles['trace-back']}`}
                  onClick={() => setShowDetail(false)}
                >
                  <ArrowLeft size={14} />
                  {t('Back to steps')}
                </button>
                <SelectedDetails step={selected} turnState={turn.state} preview={debug} />
              </section>
            </div>
            <DebugLimitNotice preview={debug} />
            <p className={`${styles['trace-note']}`}>
              {t('This trace stays in this tab. Prompts, hidden reasoning, and provider-native data are excluded.')}
            </p>
          </>
        )}
      </div>
    </details>
  );
}

/** Limit debug data to the saved attempt whose trace supplies the step IDs. */
function exactPreview(preview: DebugPreview | undefined, turnId: string | undefined) {
  return preview?.turn_id === turnId ? preview : undefined;
}

/** Show only the preview row associated with the selected recorded step. */
function SelectedDetails({
  step,
  turnState,
  preview,
}: {
  step?: TraceStep;
  turnState: Turn['state'];
  preview?: DebugPreview;
}) {
  const { t } = useLocale();
  return step ? (
    <StepDetails
      step={step}
      interrupted={step.state === 'running' && turnState !== 'running'}
      debug={preview?.steps[step.id]}
    />
  ) : (
    <p className={`empty-note ${controlStyles['empty-note']}`}>{t('Waiting for the first recorded step…')}</p>
  );
}

/** Indicate an omitted row even when the operator selected a different step. */
function DebugLimitNotice({ preview }: { preview?: DebugPreview }) {
  const { t } = useLocale();
  return preview?.truncated ? (
    <p className={controlStyles['warning-text']}>{t('Some debug steps exceeded the preview size limit.')}</p>
  ) : null;
}

/** Retain a selected trace step, falling back to the most recent one. */
function selectedTraceStep(trace: Turn['trace'], selectedId: string | null) {
  return trace?.steps.find((step) => step.id === selectedId) ?? trace?.steps.at(-1);
}

/** Render measured values and sanitized proposal text without interpreting model content as markup. */
function StepDetails({
  step,
  interrupted,
  debug,
}: {
  step: TraceStep;
  interrupted: boolean;
  debug?: DebugPreviewStep;
}) {
  const { t, locale } = useLocale();
  const label = diagnosticOperations[step.operation];
  const count = (value: number | null) => (value === null ? t('Unavailable') : value.toLocaleString(locale));
  return (
    <>
      <h3>{label ? t(label) : step.operation}</h3>
      <p className={`section-note ${controlStyles['section-note']}`}>
        <time dateTime={step.started_at}>{utc(step.started_at)}</time>
        {step.finished_at && (
          <>
            {' '}
            → <time dateTime={step.finished_at}>{utc(step.finished_at)}</time>
          </>
        )}
      </p>
      {interrupted && (
        <p className={`${styles['trace-interrupted']}`}>
          {t('The stream ended before this step reported a result. Its completion is unknown.')}
        </p>
      )}
      <dl className={`${styles['trace-measures']}`}>
        <div>
          <dt>{t('Duration')}</dt>
          <dd>
            {step.duration_ms === null
              ? t('Unavailable')
              : t('{duration} ms', { duration: step.duration_ms.toLocaleString(locale) })}
          </dd>
        </div>
        {step.kind === 'model' && (
          <>
            <div>
              <dt>{t('Input tokens')}</dt>
              <dd>{count(step.input_tokens)}</dd>
            </div>
            <div>
              <dt>{t('Output tokens')}</dt>
              <dd>{count(step.output_tokens)}</dd>
            </div>
          </>
        )}
      </dl>
      {step.code && (
        <p className={`${styles['trace-error']}`}>
          <TriangleAlert size={14} />
          <code>{step.code}</code>
        </p>
      )}
      {step.issues.length > 0 && (
        <ul className={`${styles['trace-issues']}`}>
          {step.issues.map((issue, index) => (
            <li key={index}>
              <code>{issue.loc.join('.') || '$'}</code>
              <span>{issue.type}</span>
            </li>
          ))}
        </ul>
      )}
      {step.kind === 'validation' && step.state === 'succeeded' && (
        <p>{t('The schema and evidence references passed validation. Cards were assembled by the backend.')}</p>
      )}
      {step.kind === 'model' && (debug ? <DebugStepResponse step={debug} /> : <ModelStepResponse step={step} />)}
    </>
  );
}

/** Render the one-time projection as inert text. */
function DebugStepResponse({ step }: { step: DebugPreviewStep }) {
  const { t } = useLocale();
  return (
    <>
      <h4>{t('Debug preview')}</h4>
      {/* eslint-disable-next-line jsx-a11y-x/no-noninteractive-tabindex -- Keyboard users must be able to scroll the preview. */}
      <pre className={styles['trace-response']} tabIndex={0} aria-label={t('Debug preview')}>
        {JSON.stringify(step, null, 2)}
      </pre>
    </>
  );
}

/** Display sanitized model output as text with its truncation state. */
function ModelStepResponse({ step }: { step: TraceStep }) {
  const { t } = useLocale();
  const exploration = step.operation === 'collect_evidence';
  return (
    <>
      <h4>{t(exploration ? 'Model response · sanitized' : 'Model proposal · sanitized')}</h4>
      <p className={`section-note ${controlStyles['section-note']}`}>
        {t(
          exploration
            ? 'Adapter output: assistant text and requested tools. Tool arguments are untrusted until validated.'
            : 'Recognized proposal fields before card assembly. Formatting and secrets may be changed.',
        )}
      </p>
      {step.response !== null ? (
        /* eslint-disable jsx-a11y-x/no-noninteractive-tabindex -- Keyboard users must be able to scroll the response. */
        <pre
          className={`${styles['trace-response']}`}
          tabIndex={0}
          aria-label={t(exploration ? 'Sanitized model response' : 'Sanitized model proposal')}
        >
          {step.response}
        </pre>
      ) : (
        /* eslint-enable jsx-a11y-x/no-noninteractive-tabindex */
        <p className={`empty-note ${controlStyles['empty-note']}`}>
          {t(
            exploration
              ? 'No displayable model response has been received.'
              : 'Proposal unavailable. Invalid or oversized response bodies are withheld.',
          )}
        </p>
      )}
      {step.response_truncated && (
        <p className={`warning-text ${controlStyles['warning-text']}`}>
          {t('Preview limited to 16 KiB. The displayed response is incomplete.')}
        </p>
      )}
    </>
  );
}
import type { DebugPreview, DebugPreviewStep } from '../../../shared/contracts/investigation-contracts';
