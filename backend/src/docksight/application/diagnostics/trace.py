import json
import time
from collections import Counter
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import Final, Literal, cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.debug_trace import (
    DebugCapture,
    ExplorationPreview,
    ProposalPreview,
    ProposedWidget,
    RejectedPreview,
    ToolCount,
    TraceIssue,
    safe_action_reason,
)
from docksight.application.events import TraceStepEvent, TurnEvent
from docksight.application.ports.models import ModelMessage, ModelReply, ToolSpec
from docksight.application.redaction import Redactor, secret_name, without_reasoning
from docksight.application.views.schemas import CauseAssessment, DiagnosisProposal, DiagnosisResponse, WidgetProposal
from docksight.domain.actions import Operation
from docksight.domain.diagnostics import JsonObject, JsonValue
from docksight.domain.errors import DockSightError

_PREVIEW_BYTES: Final = 16384
_PREVIEW_INPUT_BYTES: Final = 65536
_SENSITIVE_HEADERS: Final = frozenset(
    {"auth", "authentication", "authorization", "proxy-authorization", "cookie", "set-cookie"}
)


class TraceStep(BaseModel):
    """Describe one measured application operation without prompts or provider-native data."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(max_length=16)
    kind: Literal["model", "tool", "validation"]
    operation: str = Field(max_length=128)
    state: Literal["running", "succeeded", "failed"] = "running"
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    code: str | None = Field(default=None, max_length=64)
    issues: list[TraceIssue] = Field(default_factory=list[TraceIssue], max_length=8)
    response: str | None = Field(default=None, max_length=_PREVIEW_BYTES)
    response_truncated: bool = False


def schema_issues(error: ValidationError) -> list[TraceIssue]:
    """Keep bounded error codes and schema paths without reflecting arbitrary model fields."""
    fields = (
        DiagnosisProposal.model_fields.keys() | WidgetProposal.model_fields.keys() | CauseAssessment.model_fields.keys()
    )
    return [
        TraceIssue(
            type=issue["type"][:64],
            loc=[part if isinstance(part, int) or part in fields else "<extra_field>" for part in issue["loc"][:8]],
        )
        for issue in error.errors(include_url=False, include_input=False, include_context=False)[:8]
    ]


def _redact_values(value: JsonValue, redactor: Redactor) -> JsonValue:
    """Redact string values before JSON escaping can obscure exact configured secrets."""
    if isinstance(value, str):
        return redactor.text(without_reasoning(value))
    if isinstance(value, list):
        return [_redact_values(item, redactor) for item in value]
    if isinstance(value, dict):
        return {redactor.text(key): _redact_field(key, item, redactor) for key, item in value.items()}
    return value


def _redact_field(name: str, value: JsonValue, redactor: Redactor) -> JsonValue:
    """Withhold reasoning and sensitive argument values while retaining useful field names."""
    if "reasoning" in name.casefold() or name.casefold() in {"analysis", "thinking", "encrypted_content"}:
        return "[OMITTED]"
    if name.casefold().replace("_", "-") in _SENSITIVE_HEADERS or secret_name(name):
        return "[REDACTED]"
    return _redact_values(value, redactor)


def _encode_preview(value: JsonObject, redactor: Redactor) -> tuple[str | None, bool]:
    """Bound normalized model output and redact values before JSON escaping or UTF-8 clipping."""
    try:
        if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > _PREVIEW_INPUT_BYTES:
            return None, True
        encoded = json.dumps(_redact_values(value, redactor), ensure_ascii=False, indent=2).encode("utf-8")
    except (RecursionError, ValueError):
        return None, True
    return encoded[:_PREVIEW_BYTES].decode("utf-8", errors="ignore"), len(encoded) > _PREVIEW_BYTES


def _exploration_preview(reply: ModelReply, redactor: Redactor) -> tuple[str | None, bool]:
    """Expose assistant text and requested calls without serializing native provider replay data."""
    return _encode_preview(
        {
            "content": reply.content,
            "tool_calls": [
                {"id": call.id, "name": call.name, "arguments": call.arguments} for call in reply.tool_calls
            ],
        },
        redactor,
    )


def _proposal_preview(reply: ModelReply, redactor: Redactor) -> tuple[str | None, bool]:
    """Preview only recognized final proposal fields, withholding invalid or oversized input."""
    if reply.tool_calls or len(reply.content.encode("utf-8")) > _PREVIEW_INPUT_BYTES:
        return None, len(reply.content.encode("utf-8")) > _PREVIEW_INPUT_BYTES
    try:
        proposal = DiagnosisProposal.model_validate_json(reply.content)
    except ValidationError:
        return None, False
    return _encode_preview(cast(JsonObject, proposal.model_dump(mode="json")), redactor)


def _published_reasons(answer: DiagnosisResponse) -> set[tuple[tuple[str, ...], Operation, str | None]]:
    """Index reasons the assembler published with an exact prepared card action."""
    return {
        (tuple(card.evidence_ids), action.operation, card.recommendation.reason)
        for card in answer.widgets
        if card.widget_type == "container_status" and card.recommendation
        for action in card.actions
        if action.id == card.recommendation.action_id
    }


def _is_replayed_proposal(item: ModelMessage, rejected: ModelReply | None) -> bool:
    """Allow a public reason to survive repair of a different field in the same proposal."""
    return rejected is not None and item.role == "assistant" and item.content == rejected.content


def _debug_sources(
    query: str, inputs: Sequence[ModelMessage], context: EvidenceContext, rejected: ModelReply | None
) -> tuple[str, ...]:
    """Gather the input patterns that must stay outside the optional action reason."""
    return (
        query,
        *(item.content for item in inputs if not _is_replayed_proposal(item, rejected)),
        *(json.dumps(call.arguments, ensure_ascii=False) for item in inputs for call in item.tool_calls),
        *(line.message for batch in context.logs.values() for line in batch.entries),
    )


class DiagnosticTrace:
    """Measure sequential diagnostic steps and produce immutable public event snapshots."""

    def __init__(
        self, turn_id: str, redactor: Redactor, *, saved: bool = False, capture: DebugCapture | None = None
    ) -> None:
        """Keep one active operation; completed events belong only to the current SSE stream."""
        self.turn_id = turn_id
        self.redactor = redactor
        self.sequence = 0
        self.active: TraceStep | None = None
        self.started = 0.0
        self.saved = saved
        self.capture = capture

    @property
    def step_id(self) -> str:
        """Identify the most recently started operation within this turn."""
        return f"step-{self.sequence}"

    def begin(self, kind: Literal["model", "tool", "validation"], operation: str) -> TraceStepEvent:
        """Announce an operation before awaiting its external or validation work."""
        self.sequence += 1
        self.active = TraceStep(id=self.step_id, kind=kind, operation=operation, started_at=datetime.now(UTC))
        self.started = time.monotonic()
        return self._event(self.active)

    def finish(
        self,
        *,
        code: str | None = None,
        reply: ModelReply | None = None,
        preview: bool = False,
        hide_response: bool = False,
        issues: list[TraceIssue] | None = None,
    ) -> TraceStepEvent:
        """Finish the active step with measured duration and optional sanitized model output."""
        if self.active is None:
            raise RuntimeError("A trace step must start before it finishes")
        response, clipped = (None, False)
        if reply and self.active.kind == "model" and not hide_response and not self.saved:
            response, clipped = (
                _proposal_preview(reply, self.redactor) if preview else _exploration_preview(reply, self.redactor)
            )
        completed = self.active.model_copy(
            update={
                "state": "failed" if code else "succeeded",
                "finished_at": datetime.now(UTC),
                "duration_ms": max(0, round((time.monotonic() - self.started) * 1000)),
                "code": code,
                "issues": issues or [],
                "input_tokens": reply.input_tokens if reply else None,
                "output_tokens": reply.output_tokens if reply else None,
                "response": response,
                "response_truncated": clipped,
            }
        )
        self.active = None
        return self._event(completed)

    def exploration_preview(self, reply: ModelReply, offered: Sequence[ToolSpec]) -> None:
        """Retain counts of offered tool names without reflecting arbitrary model fields."""
        if self.capture is None:
            return
        names = {tool.name for tool in offered}
        counts = Counter(call.name for call in reply.tool_calls if call.name in names)
        self.capture.record(
            self.step_id,
            ExplorationPreview(tools=[ToolCount(name=name, count=count) for name, count in counts.items()]),
        )

    def proposal_preview(
        self,
        step: str,
        proposal: DiagnosisProposal,
        answer: DiagnosisResponse,
        query: str,
        messages: Sequence[ModelMessage],
        context: EvidenceContext,
        rejected_reply: ModelReply | None,
    ) -> None:
        """Capture the post-validation projection with only a checked reason as optional prose."""
        if self.capture is None:
            return
        sources = _debug_sources(query, messages, context, rejected_reply)
        published = _published_reasons(answer)
        widgets = [
            ProposedWidget(
                widget_type=row.widget_type,
                evidence_ids=row.evidence_ids,
                action=row.action,
                action_reason=safe_action_reason(row.action_reason, self.redactor, sources)
                if row.action and (tuple(row.evidence_ids), row.action, row.action_reason) in published
                else None,
            )
            for row in proposal.widgets
        ]
        self.capture.record(
            step,
            ProposalPreview(uncertain=proposal.uncertain, evidence_ids=proposal.evidence_ids, widgets=widgets),
        )

    def reject_proposal(self, step: str, error: ValidationError | DockSightError) -> TraceStepEvent:
        """Finish validation without retaining the rejected proposal or its field values."""
        code, issues = (
            ("invalid_schema", schema_issues(error)) if isinstance(error, ValidationError) else (error.code, [])
        )
        if self.capture is not None:
            self.capture.record(step, RejectedPreview(code=code, issues=issues))
        return self.finish(code=code, issues=issues)

    def _event(self, step: TraceStep) -> TraceStepEvent:
        """Serialize the owned DTO rather than exposing mutable recorder state."""
        return {"type": "trace.step", "turn_id": self.turn_id, "step": cast(JsonObject, step.model_dump(mode="json"))}

    def failed(self, error: TimeoutError | DockSightError) -> Iterator[TurnEvent]:
        """Finish an active operation and expose a safe terminal diagnostic failure."""
        code, message = (
            (error.code, error.message)
            if isinstance(error, DockSightError)
            else ("turn_timeout", "Diagnostic turn timed out")
        )
        if self.active:
            if self.active.kind == "tool":
                yield {"type": "tool.completed", "turn_id": self.turn_id, "tool": self.active.operation, "ok": False}
            yield self.finish(code=code)
        yield {"type": "turn.failed", "turn_id": self.turn_id, "code": code, "message": message}
