from typing import Annotated, Final, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PrivateAttr, RootModel, TypeAdapter, model_validator

from docksight.application.diagnostics.debug_trace import DebugCapture
from docksight.application.diagnostics.trace import TraceStep
from docksight.application.model_catalog import ModelSelection
from docksight.application.ports.models import ContextScope
from docksight.application.views.schemas import ContainerTarget, DiagnosisResponse, GroupTarget, TargetSelection

type Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
type Label = Annotated[str, Field(min_length=1, max_length=128)]
type Target = Annotated[GroupTarget | ContainerTarget, Field(discriminator="kind")]
type TurnState = Literal["running", "completed", "awaiting_selection", "failed", "stopped", "interrupted"]
SNAPSHOT_BYTES: Final = 2 * 1024 * 1024
MAX_CONTEXT_TOKENS: Final = 9007199254740991
MAX_CONTEXT_TEXT: Final = 32000
MAX_RECAP_TEXT: Final = 4000

type ContextTokens = Annotated[int, Field(strict=True, ge=0, le=MAX_CONTEXT_TOKENS)]
type PositiveContextTokens = Annotated[int, Field(strict=True, ge=1, le=MAX_CONTEXT_TOKENS)]


class FrozenContract(BaseModel):
    """Reject unknown persisted fields and prevent reassignment of owned values."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class StorageLimits(FrozenContract):
    """Bound persisted history without automatic age-based eviction."""

    investigations_per_actor: int = Field(default=500, ge=1, le=500)
    turns_per_investigation: int = Field(default=200, ge=1, le=200)
    investigation_bytes: int = Field(default=32 * 1024 * 1024, ge=1, le=32 * 1024 * 1024)
    actor_bytes: int = Field(default=256 * 1024 * 1024, ge=1, le=256 * 1024 * 1024)
    snapshot_bytes: int = Field(default=SNAPSHOT_BYTES, ge=1, le=SNAPSHOT_BYTES)


class InvestigationWorkspace(FrozenContract):
    """Retain an acknowledged draft and exact selections with independent revision control."""

    revision: int = Field(default=0, ge=0)
    draft: str = Field(default="", max_length=8000)
    target: Target | None = None
    selected_container: ContainerTarget | None = None
    view: Literal["diagnostics", "containers"] = "diagnostics"


class WorkspacePatch(FrozenContract):
    """Apply only explicitly supplied fields after comparing the acknowledged revision."""

    expected_revision: int = Field(ge=0)
    draft: str = Field(default="", max_length=8000)
    target: Target | None = None
    selected_container: ContainerTarget | None = None
    view: Literal["diagnostics", "containers"] = "diagnostics"


class ActorWorkspace(FrozenContract):
    """Retain configured actor preferences without credentials or navigation side effects."""

    revision: int = Field(default=0, ge=0)
    last_investigation_id: Identifier | None = None
    host: Label | None = None
    model: ModelSelection | None = None


class ActorWorkspacePatch(FrozenContract):
    """Compare and replace explicitly supplied actor preferences."""

    expected_revision: int = Field(ge=0)
    last_investigation_id: Identifier | None = None
    host: Label | None = None
    model: ModelSelection | None = None


class InvestigationSummary(FrozenContract):
    """Identify saved actor-owned history without loading its complete turn archive."""

    id: Identifier
    host: Label
    title: str = Field(default="", max_length=120)
    created_at: AwareDatetime
    updated_at: AwareDatetime
    active_turn_id: Identifier | None = None
    turn_count: int = Field(default=0, ge=0, le=200)


class InvestigationView(InvestigationSummary):
    """Return archive metadata and detached revisioned workspace values."""

    workspace: InvestigationWorkspace = Field(default_factory=InvestigationWorkspace)


class InvestigationPage(FrozenContract):
    """Return bounded activity-ordered summaries with an opaque continuation cursor."""

    items: tuple[InvestigationSummary, ...] = Field(max_length=50)
    next_cursor: str | None = Field(default=None, max_length=1024)


class InvestigationQuestionMatch(FrozenContract):
    """Show a bounded saved question excerpt with a half-open UTF-16 match range."""

    turn_id: Identifier
    excerpt: str = Field(min_length=1, max_length=512)
    start: int = Field(ge=0, lt=1024)
    end: int = Field(gt=0, le=1024)


class InvestigationSearchHit(FrozenContract):
    """Identify one owned investigation and its latest matching submitted question, if any."""

    id: Identifier
    host: Label
    title: str = Field(max_length=120)
    updated_at: AwareDatetime
    match: InvestigationQuestionMatch | None


class InvestigationSearchPage(FrozenContract):
    """Page distinct archived investigations matched by one literal query."""

    items: tuple[InvestigationSearchHit, ...] = Field(max_length=50)
    next_cursor: str | None = Field(default=None, max_length=1024)


class TurnError(FrozenContract):
    """Persist only safe public error codes and messages."""

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=512)


class TurnProgress(FrozenContract):
    """Record bounded read-only tool progress without arguments or raw output."""

    tool: str = Field(min_length=1, max_length=128)
    state: Literal["running", "succeeded", "failed"]


class ContextChange(FrozenContract):
    """Identify the last confirmed context change and any comparable input counts."""

    sequence: Annotated[int, Field(strict=True, ge=1, le=MAX_CONTEXT_TOKENS)]
    kind: Literal["summarized", "provider_compacted", "trimmed"]
    before_tokens: ContextTokens | None = None
    after_tokens: ContextTokens | None = None

    @model_validator(mode="after")
    def require_comparable_pair(self) -> Self:
        """Require both counts when the producer supplies a comparable measurement."""
        if (self.before_tokens is None) != (self.after_tokens is None):
            raise ValueError("Context change counts must be supplied together")
        return self


class ContextBudget(FrozenContract):
    """Expose only bounded context usage and safe state for the accepted model."""

    used_tokens: ContextTokens | None = None
    window_tokens: PositiveContextTokens | None = None
    scope: ContextScope
    measurement: Literal["provider", "estimate", "unavailable"]
    state: Literal["ready", "compacting"] = "ready"
    last_context_change: ContextChange | None = None


class SavedTurn(FrozenContract):
    """Own the versioned public turn snapshot independently of database schema revisions."""

    schema_version: Literal[1] = 1
    id: Identifier
    investigation_id: Identifier
    actor: Label
    host: Label
    submission_id: Identifier
    request_id: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=8000)
    target: Target | None = None
    model: ModelSelection | None = None
    clarification_of: Identifier | None = None
    resolved_by_turn_id: Identifier | None = None
    state: TurnState
    revision: int = Field(default=0, ge=0)
    created_at: AwareDatetime
    updated_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    progress: tuple[TurnProgress, ...] = Field(default=(), max_length=100)
    progress_truncated: bool = False
    trace: tuple[TraceStep, ...] = Field(default=(), max_length=133)
    context_budget: ContextBudget | None = None
    answer: DiagnosisResponse | None = None
    selection: TargetSelection | None = None
    error: TurnError | None = None

    @model_validator(mode="after")
    def withhold_previews(self) -> Self:
        """Prevent persisted snapshots from retaining transient model output previews."""
        if any(step.response is not None or step.response_truncated for step in self.trace):
            raise ValueError("Saved trace previews must be omitted")
        return self


class UnsupportedTurn(FrozenContract):
    """Keep an unreadable item's identity visible without exposing or discarding its payload."""

    id: Identifier
    code: Literal["history_unsupported"] = "history_unsupported"


class TurnPage(FrozenContract):
    """Return older turn snapshots in chronological display order."""

    items: tuple[SavedTurn | UnsupportedTurn, ...] = Field(max_length=50)
    next_cursor: str | None = Field(default=None, max_length=1024)


class Submission(FrozenContract):
    """Carry immutable logical input and optimistic workspace admission metadata."""

    investigation_id: Identifier
    submission_id: Identifier
    expected_revision: int = Field(ge=0)
    model: ModelSelection | None = None


class QuestionTurn(Submission):
    """Submit a sanitized question with its explicit requested target."""

    kind: Literal["question"] = "question"
    query: str = Field(min_length=1, max_length=8000)
    target: Target | None = None


class ClarificationTurn(Submission):
    """Choose one parent candidate without replacing the original question."""

    kind: Literal["clarification"] = "clarification"
    clarification_of: Identifier
    expected_parent_revision: int = Field(ge=0)
    target: Target


class StartTurn(RootModel[Annotated[QuestionTurn | ClarificationTurn, Field(discriminator="kind")]]):
    """Validate distinct question and clarification submission envelopes."""

    model_config = ConfigDict(frozen=True)


class AcceptedTurn(FrozenContract):
    """Distinguish a newly committed turn from an existing submission receipt."""

    snapshot: SavedTurn
    created: bool
    _debug_trace_key: str | None = PrivateAttr(default=None)

    @property
    def debug_trace_key(self) -> str | None:
        """Return the ephemeral capability for the admission response header only."""
        return self._debug_trace_key

    def attach_debug_key(self, key: str | None) -> None:
        """Keep the capability out of the accepted JSON and logical receipt."""
        self._debug_trace_key = key


class TurnUpdate(FrozenContract):
    """Replace safe nonterminal observations at a compare-and-swap boundary."""

    expected_revision: int = Field(ge=0)
    progress: tuple[TurnProgress, ...] = Field(default=(), max_length=100)
    progress_truncated: bool = False
    trace: tuple[TraceStep, ...] = Field(default=(), max_length=133)
    context_budget: ContextBudget | None = None


class ContextPair(FrozenContract):
    """Retain only a successful question and its plain answer summary."""

    question: str = Field(min_length=1, max_length=8000)
    summary: str = Field(min_length=1, max_length=MAX_CONTEXT_TEXT)


class _LegacyMessage(FrozenContract):
    """Recognize only the role and text keys stored by previous versions."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_CONTEXT_TEXT)


class ContextHistory(FrozenContract):
    """Keep a bounded recap and whole recent pairs independent of the visible archive."""

    version: Literal[1] = 1
    recap: str = Field(default="", max_length=MAX_RECAP_TEXT)
    pairs: tuple[ContextPair, ...] = Field(default=(), max_length=10)

    @model_validator(mode="before")
    @classmethod
    def legacy_pairs(cls, value: object) -> object:
        """Read legacy arrays as complete ordered pairs with no provider replay fields."""
        if not isinstance(value, (list, tuple)):
            return value
        messages = TypeAdapter(Annotated[tuple[_LegacyMessage, ...], Field(max_length=20)]).validate_python(value)
        pairs: list[ContextPair] = []
        for question, answer in zip(messages[::2], messages[1::2], strict=True):
            if (question.role, answer.role) != ("user", "assistant"):
                raise ValueError("Context must contain complete question and summary pairs")
            pairs.append(ContextPair(question=question.content, summary=answer.content))
        return {"pairs": pairs}

    @model_validator(mode="after")
    def bounded_text(self) -> Self:
        """Cap the total text regardless of the retained pair count."""
        if len(self.recap) + sum(len(pair.question) + len(pair.summary) for pair in self.pairs) > MAX_CONTEXT_TEXT:
            raise ValueError("Context exceeds the supported text budget")
        return self


class TurnOutcome(FrozenContract):
    """Commit one terminal validated result before publishing it to observers."""

    expected_revision: int = Field(ge=0)
    state: Literal["completed", "awaiting_selection", "failed", "stopped", "interrupted"]
    answer: DiagnosisResponse | None = None
    selection: TargetSelection | None = None
    error: TurnError | None = None
    context: ContextHistory | None = Field(default=None, exclude=True)


class DiagnosticCommand(FrozenContract):
    """Bind preallocated IDs to sanitized input and bounded provider-neutral context."""

    turn_id: Identifier
    investigation_id: Identifier
    actor: Label
    request_id: str | None = Field(default=None, min_length=1, max_length=128)
    host: Label
    query: str = Field(min_length=1, max_length=8000)
    target: Target | None = None
    identity: ModelSelection | None = None
    context: ContextHistory = Field(default_factory=ContextHistory)
    _retained_context: ContextHistory | None = PrivateAttr(default=None)
    _saved: bool = PrivateAttr(default=False)
    _debug_capture: DebugCapture | None = PrivateAttr(default=None)

    @property
    def saved(self) -> bool:
        """Identify commands whose streamed trace is persisted as ordinary observations."""
        return self._saved

    @property
    def debug_capture(self) -> DebugCapture | None:
        """Return the private debug sink owned by the initiating saved worker."""
        return self._debug_capture

    def attach_saved_trace(self, capture: DebugCapture | None) -> None:
        """Bind saved trace processing without adding fields to public command data."""
        self._saved, self._debug_capture = True, capture

    @property
    def retained_context(self) -> ContextHistory | None:
        """Return the working context privately to this turn's owner."""
        return self._retained_context

    def retain_context(self, context: ContextHistory) -> None:
        """Hand the final working context back without transmitting it in turn events."""
        self._retained_context = context
