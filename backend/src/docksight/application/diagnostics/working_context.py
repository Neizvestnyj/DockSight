import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Final, Literal, cast

from docksight.application.diagnostics.prompts import recap_prompt
from docksight.application.diagnostics.trace import DiagnosticTrace
from docksight.application.events import ContextBudgetEvent, TurnEvent
from docksight.application.investigations.contracts import (
    MAX_CONTEXT_TEXT,
    MAX_CONTEXT_TOKENS,
    MAX_RECAP_TEXT,
    ContextBudget,
    ContextChange,
    ContextHistory,
)
from docksight.application.ports.models import (
    BudgetedModel,
    InputAssessment,
    ModelMessage,
    ModelPort,
    ModelReply,
    ToolSpec,
)
from docksight.application.redaction import without_reasoning
from docksight.domain.diagnostics import JsonObject
from docksight.domain.errors import DockSightError, ErrorKind

_PROJECTION_LEVELS: Final = (1, 2, 3, 4)
_MAX_REVIEW_SECONDS: Final = 30


async def before_deadline[T](deadline: float, operation: Callable[[], Awaitable[T]]) -> T:
    """Keep the deadline across yields without keeping a task-bound timeout scope."""
    if asyncio.get_running_loop().time() >= deadline:
        raise TimeoutError
    async with asyncio.timeout_at(deadline):
        return await operation()


@dataclass(frozen=True)
class ModelInput:
    """Hold the exact generation arguments and the evidence those arguments expose."""

    messages: tuple[ModelMessage, ...]
    tools: tuple[ToolSpec, ...] = ()
    schema: JsonObject | None = None
    citations: frozenset[str] | None = None


type BuildInput = Callable[[ContextHistory, int], ModelInput]


class WorkingContext:
    """Fit each generation to the selected adapter and own compaction within this turn."""

    def __init__(
        self, model: ModelPort, history: ContextHistory, deadline: float, trace: DiagnosticTrace, exploration_calls: int
    ) -> None:
        """Keep private text and all remaining allowances within the active turn."""
        self.model, self.history, self.deadline, self.trace = model, history, deadline, trace
        self.exploration_calls = exploration_calls
        self._recap_attempted = False
        self._change_sequence = 0
        self._projection_level = 0
        self._measurement: InputAssessment | None = None
        self.current: ModelInput

    async def prepare(self, build: BuildInput, *, exploring: bool = False) -> AsyncGenerator[TurnEvent]:
        """Reassess the full next input after any tool result, history change, or schema change."""
        self.current = build(self.history, self._projection_level)
        if not isinstance(self.model, BudgetedModel):
            return
        measurement = await self._assess(self.model, self.current)
        if not measurement.fits:
            async for event in self._fit(self.model, build, measurement, exploring=exploring):
                yield event
        else:
            self._measurement = measurement
        yield self._estimate(self._measurement or measurement)

    async def _fit(
        self, model: BudgetedModel, build: BuildInput, first: InputAssessment, *, exploring: bool
    ) -> AsyncGenerator[TurnEvent]:
        """Try recap, remove oldest history, then reduce only current tool projections."""
        async for event in self._summarize(model, build, first, exploring=exploring):
            yield event
        before_trim = self._measurement or first
        measurement = await self._trim_history(model, build, before_trim)
        if measurement.input_tokens < before_trim.input_tokens:
            yield self._change("trimmed", before_trim, measurement)
        before_projection = measurement
        if not measurement.fits:
            measurement = await self._fit_projection(model, build, measurement)
        if not measurement.fits:
            raise DockSightError("model_context_limit", "Model context window is full", ErrorKind.DEPENDENCY)
        if measurement.input_tokens < before_projection.input_tokens:
            yield self._change("trimmed", before_projection, measurement)
        self._measurement = measurement

    async def _trim_history(
        self, model: BudgetedModel, build: BuildInput, measurement: InputAssessment
    ) -> InputAssessment:
        """Remove whole oldest pairs and an unusable recap while keeping the current question."""
        while not measurement.fits and (self.history.pairs or self.history.recap):
            self.history = _drop_oldest(self.history)
            self.current = build(self.history, self._projection_level)
            measurement = await self._assess(model, self.current)
        return measurement

    async def _fit_projection(self, model: BudgetedModel, build: BuildInput, prior: InputAssessment) -> InputAssessment:
        """Try increasingly small model-facing results without modifying stored observations."""
        for level in _PROJECTION_LEVELS:
            if level <= self._projection_level:
                continue
            candidate = build(self.history, level)
            measurement = await self._assess(model, candidate)
            if measurement.fits:
                self.current, self._projection_level = candidate, level
                return measurement
        return prior

    async def _summarize(
        self, model: BudgetedModel, build: BuildInput, before: InputAssessment, *, exploring: bool
    ) -> AsyncGenerator[TurnEvent]:
        """Spend one available exploration call on a private, shrinking replacement recap."""
        self._measurement = before
        evicted = self.history.pairs[:-2]
        if not evicted or self._recap_attempted or self.exploration_calls <= int(exploring):
            return
        self._recap_attempted = True
        prompt = ModelInput(recap_prompt(ContextHistory(recap=self.history.recap, pairs=evicted)))
        recap_measurement = await self._assess(model, prompt)
        if not recap_measurement.fits:
            return
        self.exploration_calls -= 1
        yield self._estimate(before, state="compacting")
        yield self.trace.begin("model", "summarize_context")
        try:
            reply = await self._generate(prompt, recap_measurement)
        except DockSightError as error:
            if error.kind == ErrorKind.TIMEOUT:
                raise
            yield self.trace.finish(code=error.code)
            return
        yield self.trace.finish(reply=reply, hide_response=True)
        candidate = self._with_recap(reply)
        if candidate is not None:
            compacted = build(candidate, self._projection_level)
            after = await self._assess(model, compacted)
            if after.input_tokens < before.input_tokens:
                self.history, self.current, self._measurement = candidate, compacted, after
                yield self._change("summarized", before, after)

    def _with_recap(self, reply: ModelReply) -> ContextHistory | None:
        """Accept bounded redacted prose and leave retained question pairs intact."""
        recap = self.trace.redactor.text(without_reasoning(reply.content)).strip()
        recent = self.history.pairs[-2:]
        size = len(recap) + sum(len(pair.question) + len(pair.summary) for pair in recent)
        if reply.tool_calls or not recap or len(recap) > MAX_RECAP_TEXT or size > MAX_CONTEXT_TEXT:
            return None
        return ContextHistory(recap=recap, pairs=recent)

    async def _assess(self, model: BudgetedModel, prompt: ModelInput) -> InputAssessment:
        """Apply the same deadline to metadata acquisition and generation."""
        return await before_deadline(self.deadline, lambda: model.assess(prompt.messages, prompt.tools, prompt.schema))

    async def generate(self) -> ModelReply:
        """Submit only the last fitted arguments."""
        return await self._generate(self.current, self._measurement)

    async def generate_review(self, prompt: ModelInput) -> ModelReply:
        """Spend a spare exploration call without changing the main model input or history."""
        self.exploration_calls -= 1
        now = asyncio.get_running_loop().time()
        review_seconds = min(_MAX_REVIEW_SECONDS, (self.deadline - now) / 4)
        async with asyncio.timeout_at(now + review_seconds):
            measurement = await self._assess(self.model, prompt) if isinstance(self.model, BudgetedModel) else None
            if measurement is not None and not measurement.fits:
                raise DockSightError("model_context_limit", "Model context window is full", ErrorKind.DEPENDENCY)
            return await self._generate(prompt, measurement)

    async def _generate(self, prompt: ModelInput, measurement: InputAssessment | None) -> ModelReply:
        """Send the adapter's exact assessed payload when supplied."""
        if measurement is not None and measurement.generate is not None:
            return await before_deadline(self.deadline, measurement.generate)
        return await before_deadline(
            self.deadline, lambda: self.model.complete(prompt.messages, prompt.tools, schema=prompt.schema)
        )

    def reply_event(self, reply: ModelReply) -> ContextBudgetEvent:
        """Prefer verified processed occupancy when available and otherwise keep the estimate."""
        context = reply.context
        used = _bounded(context.used_tokens) if context is not None else None
        change = None
        if reply.compaction:
            self._change_sequence += 1
            change = ContextChange(sequence=self._change_sequence, kind="provider_compacted")
        if used is None and self._measurement is not None and change is None:
            return self._estimate(self._measurement)
        return self._event(
            ContextBudget(
                used_tokens=used,
                window_tokens=_bounded(context.window_tokens, minimum=1) if context is not None else None,
                scope=context.scope if context is not None else "total",
                measurement="provider" if used is not None else "unavailable",
                last_context_change=change,
            )
        )

    def _estimate(
        self,
        measurement: InputAssessment,
        *,
        state: Literal["ready", "compacting"] = "ready",
        change: ContextChange | None = None,
    ) -> ContextBudgetEvent:
        """Publish a bounded estimate in the selected provider's occupancy scope."""
        scope = measurement.limits.scope
        used = measurement.input_tokens + (measurement.output_limit if scope == "total" else 0)
        return self._event(
            ContextBudget(
                used_tokens=_bounded(used),
                window_tokens=_bounded(measurement.limits.window_tokens, minimum=1),
                scope=scope,
                measurement="estimate",
                state=state,
                last_context_change=change,
            )
        )

    def _change(
        self, kind: Literal["summarized", "trimmed"], before: InputAssessment, after: InputAssessment
    ) -> ContextBudgetEvent:
        """Report comparable input estimates and a new turn-local context change."""
        self._change_sequence += 1
        old, new = _bounded(before.input_tokens), _bounded(after.input_tokens)
        if old is None or new is None:
            old = new = None
        return self._estimate(
            after,
            change=ContextChange(
                sequence=self._change_sequence,
                kind=kind,
                before_tokens=old,
                after_tokens=new,
            ),
        )

    def _event(self, budget: ContextBudget) -> ContextBudgetEvent:
        """Expose only the public numeric context budget contract."""
        return {
            "type": "context.budget",
            "turn_id": self.trace.turn_id,
            "budget": cast(JsonObject, budget.model_dump(mode="json")),
        }


def _bounded(value: int | None, *, minimum: int = 0) -> int | None:
    """Keep only counts that fit the public numeric contract."""
    return value if value is not None and minimum <= value <= MAX_CONTEXT_TOKENS else None


def _drop_oldest(history: ContextHistory) -> ContextHistory:
    """Keep the two newest complete pairs ahead of an older recap."""
    if history.recap and len(history.pairs) <= 2:
        return ContextHistory(pairs=history.pairs)
    return ContextHistory(recap=history.recap, pairs=history.pairs[1:])
