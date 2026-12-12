import controlStyles from '../../../shared/ui/Controls.module.css';
import type { Ref } from 'react';
import type { Action, Answer } from '../../../shared/contracts/contracts';
import { useLocale } from '../../../shared/i18n/locale';
import { containerWidgetGroups, evidenceResource, widgetSource, type EvidenceInspection } from '../model/evidence';
import { ContainerEvidence } from './ContainerEvidence';
import { EvidenceTrail } from './EvidenceTrail';
import { EvidenceInspector, WidgetCard } from './Widgets';
import styles from './AnswerGrid.module.css';

/** Keep each container's retained observations together beside their sources and group context. */
export function AnswerGrid({
  answer,
  selected,
  inspection,
  panel,
  inspect,
  review,
  outcomes,
  demo,
}: {
  answer: Answer;
  selected: string | null;
  inspection?: EvidenceInspection;
  panel: Ref<HTMLElement>;
  inspect: (id: string, mode?: EvidenceInspection['mode']) => void;
  review: (action: Action) => void;
  outcomes: Record<string, Action>;
  demo: boolean;
}) {
  const { t } = useLocale();
  const evidence = answer.evidence.find((row) => row.id === selected);
  const resource = evidence && evidenceResource(evidence, answer);
  const highlighted = inspection?.id;
  const card = (widget: Answer['widgets'][number], index: number, embedded = false) => (
    <WidgetCard
      key={`${widget.widget_type}-${index}`}
      widget={widget}
      inspection={inspection}
      evidence={answer.evidence}
      inspect={inspect}
      review={review}
      outcomes={outcomes}
      demo={demo}
      embedded={embedded}
    />
  );
  return (
    <div className={`${styles['answer-grid']}`}>
      <div className={`${styles['facts-column']}`}>
        <div className={`${styles['column-label']}`}>
          <h2>{t('Runtime evidence')}</h2>
          <span>{t('Server observations')}</span>
        </div>
        {containerWidgetGroups(answer).map((group) => (
          <ContainerEvidence
            key={group.key}
            group={group}
            active={
              highlighted !== undefined &&
              group.widgets.some((widget) => widgetSource(widget, answer.evidence) === highlighted)
            }
          >
            {group.widgets.map((widget, index) => card(widget, index, true))}
          </ContainerEvidence>
        ))}
        {!answer.widgets.length && (
          <p className={`empty-note ${controlStyles['empty-note']}`}>
            {t('No UI cards were returned for this answer.')}
          </p>
        )}
      </div>
      <aside className={`${styles['context-column']}`} aria-label={t('Evidence and context')}>
        <div className={`${styles['column-label']}`}>
          <h2>{t('Evidence trail')}</h2>
          <span>{t('{count} references', { count: answer.evidence.length })}</span>
        </div>
        <EvidenceTrail answer={answer} selected={selected} inspect={(id) => inspect(id, 'select')} />
        <EvidenceInspector
          evidence={evidence}
          resourceName={resource?.name}
          observedName={resource?.observedName}
          highlighted={highlighted !== undefined && highlighted === evidence?.id}
          panel={panel}
        />
        {answer.widgets
          .filter((row) => row.widget_type === 'compose_stack')
          .map((widget, index) => card(widget, index))}
      </aside>
    </div>
  );
}
