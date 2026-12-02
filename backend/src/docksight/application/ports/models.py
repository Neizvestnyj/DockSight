from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol, Self, runtime_checkable

from docksight.domain.diagnostics import JsonObject

type ContextScope = Literal["total", "input"]


@dataclass(frozen=True)
class ToolSpec:
    """Describe an application-approved model tool and its argument schema."""

    name: str
    description: str
    parameters: JsonObject


@dataclass(frozen=True)
class ToolCall:
    """Identify a model-selected tool invocation and parsed arguments."""

    id: str
    name: str
    arguments: JsonObject


@dataclass(frozen=True)
class ModelMessage:
    """Carry provider-neutral conversation data with optional native replay items."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    tool_name: str | None = None
    native: tuple[JsonObject, ...] = field(default=(), repr=False)
    compacted: bool = False


@dataclass(frozen=True)
class ModelContext:
    """Carry an adapter's verified occupancy measurement and matching limit."""

    scope: ContextScope
    used_tokens: int | None = None
    window_tokens: int | None = None

    @classmethod
    def shared_window(
        cls, input_tokens: int | None, output_tokens: int | None, *, window_tokens: int | None = None
    ) -> Self:
        """Measure a shared window using verified input and output from one request."""
        used = input_tokens + output_tokens if input_tokens is not None and output_tokens is not None else None
        return cls(scope="total", used_tokens=used, window_tokens=window_tokens)


@dataclass(frozen=True)
class ModelReply:
    """Return normalized output, raw usage counters, and optional adapter-verified occupancy."""

    content: str
    tool_calls: tuple[ToolCall, ...] = ()
    native: tuple[JsonObject, ...] = field(default=(), repr=False)
    input_tokens: int | None = None
    output_tokens: int | None = None
    context: ModelContext | None = None
    compaction: tuple[JsonObject, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class ModelLimits:
    """Describe a provider's shared context window or independent input and output limits."""

    scope: ContextScope
    window_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class InputAssessment:
    """Describe how a complete encoded input fits alongside its reserved output."""

    limits: ModelLimits
    input_tokens: int
    input_limit: int | None
    output_limit: int
    generate: Callable[[], Awaitable[ModelReply]] | None = field(default=None, repr=False, compare=False)

    @property
    def fits(self) -> bool:
        """Keep headroom for tokenizer variance and provider-side templates."""
        headroom = max(64, (self.input_tokens + 7) // 8)
        return self.input_limit is None or self.input_tokens + headroom <= self.input_limit


class ModelPort(Protocol):
    """Define provider-independent tool calling and structured final output."""

    async def complete(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> ModelReply:
        """Produce a model reply using approved tools or the requested JSON schema."""
        ...


@runtime_checkable
class BudgetedModel(ModelPort, Protocol):
    """Assess provider-encoded input without submitting a generation request."""

    async def assess(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> InputAssessment:
        """Measure the complete input using the options passed to generation."""
        ...
