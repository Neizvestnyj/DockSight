import { z } from 'zod';
import {
  answerSchema,
  containerTargetSchema,
  diagnosticTargetSchema,
  targetSelectionSchema,
  traceStepSchema,
} from './contracts';
import { modelSelectionSchema } from './model-contracts';
import type { ChatSearchResult, SearchPage } from './search-contracts';

const identifier = z.string().uuid();
const label = z.string().min(1).max(128);
const timestamp = z.iso.datetime({ offset: true });
const nonnegativeCount = z.number().int().min(0).max(Number.MAX_SAFE_INTEGER);
const positiveCount = nonnegativeCount.min(1);
export const revisionSchema = nonnegativeCount;
export const browserSessionSchema = z.strictObject({
  actor: label,
  expires_at: timestamp,
  csrf_token: z.string().regex(/^[A-Za-z0-9_-]{43}$/),
});
export const investigationWorkspaceSchema = z.strictObject({
  revision: revisionSchema,
  draft: z.string().max(8000),
  target: diagnosticTargetSchema.nullable(),
  selected_container: containerTargetSchema.nullable(),
  view: z.enum(['diagnostics', 'containers']),
});
export const actorWorkspaceSchema = z.strictObject({
  revision: revisionSchema,
  last_investigation_id: identifier.nullable(),
  host: label.nullable(),
  model: modelSelectionSchema.nullable(),
});
const summaryFields = {
  id: identifier,
  host: label,
  title: z.string().max(120),
  created_at: timestamp,
  updated_at: timestamp,
  active_turn_id: identifier.nullable(),
  turn_count: z.number().int().min(0).max(200),
};
export const investigationSummarySchema = z.strictObject(summaryFields);
export const investigationViewSchema = z.strictObject({ ...summaryFields, workspace: investigationWorkspaceSchema });
const contextChangeSchema = z
  .strictObject({
    sequence: positiveCount,
    kind: z.enum(['summarized', 'provider_compacted', 'trimmed']),
    before_tokens: nonnegativeCount.nullable(),
    after_tokens: nonnegativeCount.nullable(),
  })
  .refine((change) => (change.before_tokens === null) === (change.after_tokens === null));
const contextBudgetSchema = z.strictObject({
  used_tokens: nonnegativeCount.nullable(),
  window_tokens: positiveCount.nullable(),
  scope: z.enum(['total', 'input']),
  measurement: z.enum(['provider', 'estimate', 'unavailable']),
  state: z.enum(['ready', 'compacting']),
  last_context_change: contextChangeSchema.nullable(),
});
export const savedTurnSchema = z.strictObject({
  schema_version: z.literal(1),
  id: identifier,
  investigation_id: identifier,
  actor: label,
  host: label,
  submission_id: identifier,
  request_id: label,
  query: z.string().min(1).max(8000),
  target: diagnosticTargetSchema.nullable(),
  model: modelSelectionSchema.nullable(),
  clarification_of: identifier.nullable(),
  resolved_by_turn_id: identifier.nullable(),
  state: z.enum(['running', 'completed', 'awaiting_selection', 'failed', 'stopped', 'interrupted']),
  revision: revisionSchema,
  created_at: timestamp,
  updated_at: timestamp,
  finished_at: timestamp.nullable(),
  progress: z.array(z.strictObject({ tool: label, state: z.enum(['running', 'succeeded', 'failed']) })).max(100),
  progress_truncated: z.boolean(),
  trace: z.array(traceStepSchema.refine((step) => step.response === null && !step.response_truncated)).max(133),
  answer: answerSchema.nullable(),
  selection: targetSelectionSchema.nullable(),
  error: z.strictObject({ code: z.string().min(1).max(64), message: z.string().min(1).max(512) }).nullable(),
  context_budget: contextBudgetSchema.nullish(),
});
export const unsupportedTurnSchema = z.strictObject({ id: identifier, code: z.literal('history_unsupported') });
const cursor = z.string().min(1).max(1024).nullable();
export const turnPageSchema = z.strictObject({
  items: z.array(z.union([savedTurnSchema, unsupportedTurnSchema])).max(50),
  next_cursor: cursor,
});
export const investigationPageSchema = z.strictObject({
  items: z.array(investigationSummarySchema).max(50),
  next_cursor: cursor,
});
export const investigationDetailSchema = investigationViewSchema.extend({ turns: turnPageSchema });
export const acceptedTurnSchema = z.strictObject({ snapshot: savedTurnSchema, created: z.boolean() });
const debugCode = z.string().regex(/^[a-z][a-z0-9_]{0,63}$/);
const debugSource = z.string().regex(/^e[1-9][0-9]?$/);
const debugPreviewStepSchema = z.discriminatedUnion('kind', [
  z.strictObject({
    kind: z.literal('exploration'),
    tools: z.array(z.strictObject({ name: debugCode, count: positiveCount })).max(16),
  }),
  z.strictObject({
    kind: z.literal('proposal'),
    uncertain: z.boolean(),
    evidence_ids: z.array(debugSource).max(20),
    widgets: z
      .array(
        z.strictObject({
          widget_type: z.enum(['container_status', 'log_anomalies', 'compose_stack', 'env_inspector']),
          evidence_ids: z.array(debugSource).min(1).max(10),
          action: z.enum(['restart', 'stop']).nullable(),
          action_reason: z
            .string()
            .refine((value) => Array.from(value).length <= 240)
            .nullable(),
        }),
      )
      .max(8),
  }),
  z.strictObject({
    kind: z.literal('rejected'),
    code: debugCode,
    issues: z
      .array(
        z.strictObject({
          type: z.string().max(64),
          loc: z.array(z.union([z.string().max(64), nonnegativeCount])).max(8),
        }),
      )
      .max(8),
  }),
]);
export const debugPreviewSchema = z.strictObject({
  turn_id: identifier,
  steps: z
    .record(z.string().regex(/^step-[1-9][0-9]{0,10}$/), debugPreviewStepSchema)
    .refine((rows) => Object.keys(rows).length <= 133),
  truncated: z.boolean(),
});
const submissionFields = {
  submission_id: identifier,
  expected_revision: revisionSchema,
  model: modelSelectionSchema.nullable(),
};
export const startTurnSchema = z.discriminatedUnion('kind', [
  z.strictObject({
    ...submissionFields,
    kind: z.literal('question'),
    query: z.string().trim().min(1).max(4000),
    target: diagnosticTargetSchema.nullable(),
  }),
  z.strictObject({
    ...submissionFields,
    kind: z.literal('clarification'),
    clarification_of: identifier,
    expected_parent_revision: revisionSchema,
    target: diagnosticTargetSchema,
  }),
]);
export type BrowserSession = z.infer<typeof browserSessionSchema>;
export type InvestigationWorkspace = z.infer<typeof investigationWorkspaceSchema>;
export type ActorWorkspace = z.infer<typeof actorWorkspaceSchema>;
export type InvestigationSummary = z.infer<typeof investigationSummarySchema>;
export type InvestigationView = z.infer<typeof investigationViewSchema>;
export type InvestigationDetail = z.infer<typeof investigationDetailSchema>;
export type InvestigationPage = z.infer<typeof investigationPageSchema>;
export type SavedTurn = z.infer<typeof savedTurnSchema>;
export type ContextBudget = z.infer<typeof contextBudgetSchema>;
export type ContextChange = z.infer<typeof contextChangeSchema>;
export type TurnPage = z.infer<typeof turnPageSchema>;
export type StartTurn = z.infer<typeof startTurnSchema>;
export type AcceptedTurn = z.infer<typeof acceptedTurnSchema> & { debugKey?: string };
export type DebugPreview = z.infer<typeof debugPreviewSchema>;
export type DebugPreviewStep = z.infer<typeof debugPreviewStepSchema>;
export type WorkspaceChanges = Partial<Omit<InvestigationWorkspace, 'revision'>>;
export type ActorChanges = Partial<Omit<ActorWorkspace, 'revision'>>;

export interface HistoryTransport {
  actorWorkspace(signal?: AbortSignal): Promise<ActorWorkspace>;
  saveActorWorkspace(expected_revision: number, changes: ActorChanges): Promise<ActorWorkspace>;
  investigations(signal: AbortSignal, before?: string): Promise<InvestigationPage>;
  searchInvestigations(query: string, signal: AbortSignal, before?: string): Promise<SearchPage<ChatSearchResult>>;
  createInvestigation(id: string, host: string): Promise<InvestigationView>;
  investigation(id: string, signal: AbortSignal): Promise<InvestigationDetail>;
  olderTurns(id: string, before: string, signal: AbortSignal): Promise<TurnPage>;
  saveWorkspace(id: string, expected_revision: number, changes: WorkspaceChanges): Promise<InvestigationWorkspace>;
  deleteInvestigation(id: string): Promise<void>;
  startTurn(id: string, input: StartTurn, signal: AbortSignal, debugTrace?: true): Promise<AcceptedTurn>;
  modelDebugAvailable(signal: AbortSignal): Promise<boolean>;
  consumeDebugTrace(id: string, key: string, signal: AbortSignal): Promise<DebugPreview>;
  turn(id: string, signal: AbortSignal): Promise<SavedTurn>;
  observeTurn(id: string, receive: (snapshot: SavedTurn) => void, signal: AbortSignal): Promise<void>;
  cancelTurn(id: string): Promise<SavedTurn>;
}
