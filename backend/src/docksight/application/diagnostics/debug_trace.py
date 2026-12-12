import asyncio
import hashlib
import hmac
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from docksight.application.redaction import Redactor, without_reasoning
from docksight.domain.actions import Operation

_CAPACITY: Final = 16
_MAX_BYTES: Final = 32 * 1024
_FINAL_RESERVE: Final = 16 * 1024
_TTL: Final = timedelta(seconds=60)
_FRAGMENT_LENGTH: Final = 24
_KEY: Final = re.compile(r"[A-Za-z0-9_-]{43}")
_WORDS: Final = re.compile(r"[\w-]{2,}")


type StepId = Annotated[str, Field(pattern=r"^step-[1-9][0-9]{0,10}$")]
type EvidenceId = Annotated[str, Field(pattern=r"^e[1-9][0-9]?$")]
type Code = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")]


class PreviewContract(BaseModel):
    """Forbid arbitrary fields in all public debug rows and their nested values."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class TraceIssue(PreviewContract):
    """Expose validation codes and known field paths without submitted names or values."""

    type: str = Field(max_length=64)
    loc: list[str | int] = Field(max_length=8)


class ToolCount(PreviewContract):
    """Count requests for a single tool from the runtime-owned offer."""

    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    count: int = Field(ge=1, le=9_007_199_254_740_991)


class ExplorationPreview(PreviewContract):
    """Expose only counts of approved tools requested during an exploration step."""

    kind: Literal["exploration"] = "exploration"
    tools: list[ToolCount] = Field(max_length=16)


class ProposedWidget(PreviewContract):
    """Expose the validated card choice and optionally its safe recommendation reason."""

    widget_type: Literal["container_status", "log_anomalies", "compose_stack", "env_inspector"]
    evidence_ids: list[EvidenceId] = Field(min_length=1, max_length=10)
    action: Operation | None
    action_reason: str | None = Field(max_length=240)


class ProposalPreview(PreviewContract):
    """Expose selected structured fields after evidence and card validation."""

    kind: Literal["proposal"] = "proposal"
    uncertain: bool
    evidence_ids: list[EvidenceId] = Field(max_length=20)
    widgets: list[ProposedWidget] = Field(max_length=8)


class RejectedPreview(PreviewContract):
    """Describe why a model step was rejected using the same redaction as ordinary validation."""

    kind: Literal["rejected"] = "rejected"
    code: Code
    issues: list[TraceIssue] = Field(max_length=8)


type PreviewStep = Annotated[ExplorationPreview | ProposalPreview | RejectedPreview, Field(discriminator="kind")]


class DebugPreview(PreviewContract):
    """Return only the transient, version-independent rows for one exact turn."""

    turn_id: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    steps: dict[StepId, PreviewStep] = Field(max_length=133)
    truncated: bool


def fingerprint(value: str) -> bytes:
    """Bind a random transport credential without retaining its plaintext."""
    return hashlib.sha256(value.encode()).digest()


def _normalized(value: str) -> str:
    """Compare verbatim echoes despite casing or spacing changes."""
    return " ".join(value.casefold().split())


def _literal_match(value: str, source: str) -> bool:
    """Match a whole value without consuming substrings of ordinary words."""
    return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", source) is not None


def _echoes(reason: str, source: str, identifiers: tuple[str, ...]) -> bool:
    """Detect complete source lines and substantial excerpts embedded in a reason."""
    normalized = _normalized(source)
    if not normalized:
        return False
    if len(normalized) <= len(reason) and _literal_match(normalized, reason):
        return True
    if any(_literal_match(marker, normalized) for marker in identifiers):
        return True
    return any(
        reason[offset : offset + _FRAGMENT_LENGTH] in normalized for offset in range(len(reason) - _FRAGMENT_LENGTH + 1)
    )


def _looks_like_identifier(word: str) -> bool:
    """Recognize short markers while allowing ordinary numeric facts in a paraphrase."""
    return "_" in word or (any(char.isalpha() for char in word) and any(char.isdecimal() for char in word))


def safe_action_reason(value: str | None, redactor: Redactor, sources: Iterable[str]) -> str | None:
    """Keep a reason only when it carries no detected literal input echo or tagged reasoning."""
    if value is None:
        return None
    clean = redactor.text(without_reasoning(value)).strip()
    comparison = _normalized(clean)
    identifiers = tuple(word for word in _WORDS.findall(comparison) if _looks_like_identifier(word))
    if not comparison or any(
        _echoes(comparison, line, identifiers) for source in sources for line in source.splitlines()
    ):
        return None
    return clean[:240]


@dataclass
class DebugCapture:
    """Retain bounded, already-safe rows until an authoritative terminal result can disclose them."""

    actor: str
    investigation_id: str
    turn_id: str
    session_hash: bytes = field(repr=False)
    key_hash: bytes = field(repr=False)
    steps: dict[str, PreviewStep] = field(default_factory=dict[str, PreviewStep], repr=False)
    truncated: bool = False
    expires_at: datetime | None = None
    expiry: asyncio.TimerHandle | None = field(default=None, repr=False)
    revoked: bool = False

    def preview(self) -> DebugPreview:
        """Return the same UTF-8 envelope used to check budget and deliver the response."""
        return DebugPreview(turn_id=self.turn_id, steps=self.steps, truncated=self.truncated)

    def record(self, step: str, row: PreviewStep) -> None:
        """Drop whole rows beyond the wire budget while reserving space for the accepted proposal."""
        if self.revoked or self.expires_at is not None:
            return
        if len(self.steps) >= 133:
            self.truncated = True
            return
        self.steps[step] = row
        limit = _MAX_BYTES if isinstance(row, ProposalPreview) else _MAX_BYTES - _FINAL_RESERVE
        if len(self.preview().model_dump_json().encode()) > limit:
            self.steps.pop(step)
            self.truncated = True

    def revoke(self) -> None:
        """Erase retained rows and disable references still held by a worker."""
        if self.expiry is not None:
            self.expiry.cancel()
        self.expiry = None
        self.steps.clear()
        self.revoked = True


class DebugCaptures:
    """Own bounded process-local authority for one-time previews on the event loop."""

    def __init__(self, enabled: bool) -> None:
        """Limit collection to a deployment that expressly enables debug."""
        self.enabled = enabled
        self._captures: dict[str, DebugCapture] = {}

    def create(self, actor: str, investigation: str, turn: str, session_hash: bytes | None) -> str | None:
        """Reserve capacity before the worker starts and show the key only to the new admission."""
        if not self.enabled or session_hash is None or len(self._captures) >= _CAPACITY:
            return None
        key = secrets.token_urlsafe(32)
        self._captures[turn] = DebugCapture(actor, investigation, turn, session_hash, fingerprint(key))
        return key

    def capture(self, turn: str) -> DebugCapture | None:
        """Give the exact worker its private capture sink."""
        return self._captures.get(turn)

    def seal(self, turn: str, finished_at: datetime) -> None:
        """Freeze rows before committing the terminal timestamp."""
        capture = self.capture(turn)
        if capture is not None:
            if capture.expiry is not None:
                capture.expiry.cancel()
            capture.expires_at = finished_at + _TTL
            capture.expiry = asyncio.get_running_loop().call_later(_TTL.total_seconds(), self.discard, turn)

    def consume(
        self, actor: str, turn: str, session_hash: bytes, key: str, finished_at: datetime
    ) -> DebugPreview | None:
        """Atomically match fingerprints and consume a still-current sealed capture."""
        capture = self.capture(turn)
        expiry = capture.expires_at if capture is not None else None
        if capture is None or expiry is None or expiry != finished_at + _TTL or expiry <= datetime.now(UTC):
            return None
        if capture.actor != actor or not hmac.compare_digest(capture.session_hash, session_hash):
            return None
        if not _KEY.fullmatch(key) or not hmac.compare_digest(capture.key_hash, fingerprint(key)):
            return None
        preview = capture.preview()
        self.discard(turn)
        return preview

    def discard(self, turn: str) -> None:
        """Release an individual capture and cancel its expiry callback."""
        capture = self._captures.pop(turn, None)
        if capture is not None:
            capture.revoke()

    def discard_archive(self, actor: str, investigation: str) -> None:
        """Purge all captures that belonged to a successfully deleted archive."""
        for turn, capture in list(self._captures.items()):
            if capture.actor == actor and capture.investigation_id == investigation:
                self.discard(turn)

    def clear(self) -> None:
        """Invalidate all process-held authority at shutdown or on storage failure."""
        for turn in tuple(self._captures):
            self.discard(turn)
