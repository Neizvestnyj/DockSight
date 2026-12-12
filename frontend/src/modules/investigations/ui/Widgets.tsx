import controlStyles from '../../../shared/ui/Controls.module.css';
import { isMessageKey } from '../../../shared/i18n/messages';
import { useLocale } from '../../../shared/i18n/locale';
import { useId, useState, type Ref } from 'react';
import { ArrowUpRight, ChevronDown, FileText, Layers, LockKeyhole, Terminal, Box } from 'lucide-react';
import type { Action, Evidence, Widget } from '../../../shared/contracts/contracts';
import { ExitCodeFact, HealthFact, Status } from '../../../shared/ui/ui';
import { bytes, utc } from '../../../shared/lib/format';
import { EnvironmentContent, LogContent } from '../../runtime/presentation';
import { CardActions } from '../../actions';
import { widgetSource, type EvidenceInspection } from '../model/evidence';
import styles from '../../../shared/ui/Widget.module.css';
import factStyles from '../../../shared/ui/FactStrip.module.css';
import localStyles from './Widgets.module.css';

interface Props {
  widget: Widget;
  inspection?: EvidenceInspection;
  evidence: Evidence[];
  inspect: (id: string) => void;
  review: (action: Action) => void;
  outcomes: Record<string, Action>;
  demo?: boolean;
  embedded?: boolean;
}

/** Label widgets with observed source data, keeping narrative out of fact cards. */
export function WidgetCard({
  widget,
  inspection,
  evidence,
  inspect,
  review,
  outcomes,
  demo = false,
  embedded = false,
}: Props) {
  const { t, locale } = useLocale();
  const primary = widgetSource(widget, evidence);
  const [expanded, toggleLogs] = useLogDisclosure(widget.widget_type, primary, inspection);
  const logsOpen = !embedded || expanded;
  const logId = useId();
  const observed = evidence.find((row) => row.id === primary);
  const Heading = embedded ? 'h4' : 'h3';
  const linked = inspection !== undefined && inspection.id === primary;
  const name = t(
    widget.widget_type === 'container_status'
      ? 'Container status'
      : widget.widget_type === 'log_anomalies'
        ? 'Container logs'
        : widget.widget_type === 'compose_stack'
          ? 'Stack context'
          : 'Environment',
  );
  const Icon =
    widget.widget_type === 'container_status'
      ? Box
      : widget.widget_type === 'log_anomalies'
        ? Terminal
        : widget.widget_type === 'compose_stack'
          ? Layers
          : LockKeyhole;
  /** Render the observed widget heading and source controls. */
  function widgetHeader() {
    return (
      <>
        <header className={`${styles['widget-head']} widget-head`}>
          <Heading>
            <Icon size={16} />
            {name}
            {embedded && widget.widget_type === 'container_status' && <Status state={widget.snapshot.state} />}
          </Heading>
          {embedded && widget.widget_type === 'log_anomalies' && (
            <button
              className={`text-button ${controlStyles['text-button']} ${localStyles['log-toggle']} log-toggle`}
              type="button"
              aria-label={t(expanded ? 'Collapse logs' : 'Expand logs')}
              aria-expanded={expanded}
              aria-controls={logId}
              onClick={toggleLogs}
            >
              <ChevronDown size={14} className={expanded ? '' : 'collapsed'} />
              {t(expanded ? 'Collapse logs' : 'Expand logs')}
            </button>
          )}
          {primary && (
            <button
              className={`text-button ${controlStyles['text-button']} ${localStyles['source-link']} source-link`}
              onClick={() => inspect(primary)}
              aria-label={t('View {name} source', { name: name.toLowerCase() })}
            >
              <FileText size={13} />
              {t('Source')}
              <ArrowUpRight size={13} />
            </button>
          )}
        </header>
      </>
    );
  }

  /** Retain the collapsed log summary and original timestamp. */
  function collapsedLogs() {
    return (
      <>
        {embedded && widget.widget_type === 'log_anomalies' && (
          <div className={`${localStyles['log-disclosure']}`} data-open={!logsOpen} aria-hidden={logsOpen}>
            <div>
              <div className={`${localStyles['log-collapsed-note']}`}>
                <span>
                  {t('{count} lines returned', { count: widget.logs.entries.length })} ·{' '}
                  {t(widget.logs.truncated ? 'Truncated · partial evidence' : 'Within requested bounds')}
                </span>
                {observed && <time dateTime={observed.observed_at}>{utc(observed.observed_at)}</time>}
              </div>
            </div>
          </div>
        )}
      </>
    );
  }

  /** Render the retained container facts and permitted action review. */
  function containerFacts() {
    return (
      <>
        {widget.widget_type === 'container_status' && (
          <>
            {!embedded && (
              <div className={`${localStyles['container-heading']} container-heading`}>
                <strong>{widget.snapshot.name}</strong>
                <Status state={widget.snapshot.state} />
              </div>
            )}
            <p className={`${localStyles['image-name']}`}>
              <code>{widget.snapshot.image}</code>
            </p>
            <HealthFact
              state={widget.snapshot.state}
              health={widget.snapshot.health}
              last_healthcheck={widget.snapshot.last_healthcheck}
            />
            <dl className={factStyles['fact-strip']}>
              <ExitCodeFact state={widget.snapshot.state} exit_code={widget.snapshot.exit_code} />
              <div>
                <dt>{t('OOM killed')}</dt>
                <dd>{t(widget.snapshot.oom_killed ? 'Yes' : 'No')}</dd>
              </div>
              <div>
                <dt>{t('Restarts')}</dt>
                <dd>{widget.snapshot.restart_count}</dd>
              </div>
              <div>
                <dt>{t('CPU')}</dt>
                <dd className={widget.snapshot.metrics.cpu_percent === null ? 'unavailable' : ''}>
                  {widget.snapshot.metrics.cpu_percent === null
                    ? t('Unavailable')
                    : `${widget.snapshot.metrics.cpu_percent.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`}
                </dd>
              </div>
            </dl>
            <div className={`${localStyles['memory-row']}`}>
              <span>{t('Memory')}</span>
              <span>
                {bytes(widget.snapshot.metrics.memory_usage_bytes, locale, t('Unavailable'))}{' '}
                <span className={`muted ${controlStyles['muted']}`}>
                  / {bytes(widget.snapshot.metrics.memory_limit_bytes, locale, t('Unavailable'))}
                </span>
              </span>
            </div>
            {widget.recommendation && (
              <div className={`${localStyles['action-suggestion']}`} aria-label={t('Suggested by model')}>
                <span>{t('Suggested by model')}</span>
                {widget.recommendation.reason && (
                  <p>
                    {demo && isMessageKey(widget.recommendation.reason)
                      ? t(widget.recommendation.reason)
                      : widget.recommendation.reason}
                  </p>
                )}
                {primary && (
                  <button
                    className={`text-button ${controlStyles['text-button']} evidence-link ${controlStyles['evidence-link']}`}
                    onClick={() => inspect(primary)}
                  >
                    {t('Supporting evidence')}
                    <ArrowUpRight size={13} />
                  </button>
                )}
              </div>
            )}
            {widget.actions_code && (
              <p
                className={`section-note ${controlStyles['section-note']} warning-text ${controlStyles['warning-text']}`}
              >
                {t('Actions unavailable')} · <code>{widget.actions_code}</code>
              </p>
            )}
            <footer className={`${styles['widget-foot']} widget-foot`}>
              <time dateTime={widget.snapshot.observed_at}>{utc(widget.snapshot.observed_at)}</time>
              <CardActions
                actions={widget.actions}
                recommendedId={widget.recommendation?.action_id}
                outcomes={outcomes}
                review={review}
              />
            </footer>
          </>
        )}
      </>
    );
  }

  /** Render sanitized logs with their retained evidence time. */
  function logFacts() {
    return (
      <>
        {widget.widget_type === 'log_anomalies' && (
          <div
            id={logId}
            className={`${localStyles['log-disclosure']}`}
            data-open={logsOpen}
            aria-hidden={!logsOpen}
            inert={!logsOpen}
          >
            <div>
              <LogContent logs={widget.logs} grouped={embedded} />
              <footer className={`${styles['widget-foot']} widget-foot`}>
                <span>{t('Docker logs · sanitized text')}</span>
                {observed && <time dateTime={observed.observed_at}>{utc(observed.observed_at)}</time>}
                {widget.logs.truncated && (
                  <span className={`warning-text ${controlStyles['warning-text']}`}>
                    {t('Earlier output was omitted')}
                  </span>
                )}
              </footer>
            </div>
          </div>
        )}
      </>
    );
  }

  /** Render bounded stack observations. */
  function stackFacts() {
    return (
      <>
        {widget.widget_type === 'compose_stack' && (
          <div className={`${localStyles['stack-list']}`}>
            {widget.stacks.length ? (
              widget.stacks.map((stack) => (
                <div className={`${localStyles['stack-row']}`} key={`${stack.kind}-${stack.name}`}>
                  <div>
                    <strong>{stack.name}</strong>
                    <span className={`muted ${controlStyles['muted']}`}>
                      {t(stack.kind === 'compose' ? 'Docker Compose' : 'Docker Swarm')}
                    </span>
                  </div>
                  <div className={`${localStyles['stack-total']}`}>
                    <strong>
                      {stack.running}
                      <span className={`muted ${controlStyles['muted']}`}> / {stack.total}</span>
                    </strong>
                    <span className={`muted ${controlStyles['muted']}`}>{t('running')}</span>
                  </div>
                  <div
                    className={`${localStyles['stack-segments']}`}
                    role="img"
                    aria-label={t('{running} of {total} running', { running: stack.running, total: stack.total })}
                  >
                    {Array.from({ length: Math.min(stack.total, 32) }, (_, i) => (
                      <span className={i < stack.running ? 'is-running' : ''} key={i} />
                    ))}
                  </div>
                </div>
              ))
            ) : (
              <p className={`empty-note ${controlStyles['empty-note']}`}>{t('No stacks in this observation.')}</p>
            )}
          </div>
        )}
      </>
    );
  }

  /** Render the observed allowlisted environment. */
  function environmentFacts() {
    return (
      <>
        {widget.widget_type === 'env_inspector' && (
          <>
            <EnvironmentContent variables={widget.variables} />
            {observed && (
              <footer className={`${styles['widget-foot']} widget-foot`}>
                <time dateTime={observed.observed_at}>{utc(observed.observed_at)}</time>
              </footer>
            )}
          </>
        )}
      </>
    );
  }

  return (
    <section
      className={`${styles.widget} ${localStyles['widget-root']} widget widget-${widget.widget_type}${linked ? ' linked' : ''}${embedded ? ' embedded' : ''}`}
      role={embedded ? 'group' : undefined}
      aria-label={name}
      data-evidence-id={primary}
    >
      {widgetHeader()}
      {collapsedLogs()}
      {containerFacts()}
      {logFacts()}
      {stackFacts()}
      {environmentFacts()}
    </section>
  );
}

/** Apply each explicit reveal to its source before paint, then leave disclosure under manual control. */
function useLogDisclosure(
  kind: Widget['widget_type'],
  source: string | undefined,
  inspection: EvidenceInspection | undefined,
) {
  const [display, setDisplay] = useState<{ expanded: boolean; inspection?: EvidenceInspection }>({ expanded: true });
  if (kind === 'log_anomalies' && inspection && inspection.id === source && display.inspection !== inspection)
    setDisplay({ expanded: true, inspection });

  /** Toggle only this card, retaining the last reveal to avoid reopening on ordinary renders. */
  function toggle() {
    setDisplay((previous) => ({ ...previous, expanded: !previous.expanded }));
  }

  return [display.expanded, toggle] as const;
}

/** Show a selected server observation as safe text with its exact provenance. */
export function EvidenceInspector({
  evidence,
  resourceName,
  observedName,
  highlighted,
  panel,
}: {
  evidence?: Evidence;
  resourceName?: string;
  observedName?: string;
  highlighted: boolean;
  panel: Ref<HTMLElement>;
}) {
  const { t } = useLocale();
  const sources = {
    container: 'Docker inspect',
    logs: 'Docker logs',
    stats: 'Docker stats',
    stack: 'Docker stack inventory',
    host: 'Docker host inventory',
    env: 'Allowlisted environment',
  } as const;
  const title =
    evidence && observedName
      ? t('{name} · {source}', { name: observedName, source: t(sources[evidence.kind]) })
      : t('Observation');
  return (
    <section
      ref={panel}
      className={`${localStyles['observation']} observation${highlighted ? ' linked' : ''}`}
      tabIndex={-1}
      aria-label={t('Evidence observation')}
      id="evidence-observation"
      data-evidence-id={evidence?.id}
    >
      <header className={`${styles['widget-head']} widget-head`}>
        <h3>{title}</h3>
        <span className={`${localStyles['observed-label']}`}>{t('Observed fact')}</span>
      </header>
      {evidence ? (
        <>
          <dl className={`${localStyles['provenance']}`}>
            <div>
              <dt>{t('Source')}</dt>
              <dd>{t(sources[evidence.kind])}</dd>
            </div>
            <div>
              <dt>{t('Host')}</dt>
              <dd>{evidence.host}</dd>
            </div>
            <div>
              <dt>{t(evidence.container_id ? 'Container' : 'Scope')}</dt>
              <dd title={evidence.container_id ?? undefined}>
                {resourceName ?? (evidence.container_id ? `${evidence.container_id.slice(0, 12)}…` : t('Host scope'))}
              </dd>
            </div>
            <div>
              <dt>{t('Observed')}</dt>
              <dd>
                <time dateTime={evidence.observed_at}>
                  {new Date(evidence.observed_at).toISOString().slice(0, 10)} · {utc(evidence.observed_at)}
                </time>
              </dd>
            </div>
          </dl>
          <details className={`${localStyles['raw-evidence']} raw-evidence`}>
            <summary>{t('Inspect observation data')}</summary>
            {/* eslint-disable-next-line jsx-a11y-x/no-noninteractive-tabindex -- Keyboard users must be able to scroll raw evidence. */}
            <pre tabIndex={0}>{JSON.stringify(evidence.data, null, 2)}</pre>
            <p className={`${localStyles['evidence-id']}`}>
              <span>{t('Observation ID')}</span>
              <code>{evidence.id}</code>
            </p>
          </details>
        </>
      ) : (
        <p className={`empty-note ${controlStyles['empty-note']}`}>
          {t('Select an evidence reference to inspect its source and observation.')}
        </p>
      )}
    </section>
  );
}
