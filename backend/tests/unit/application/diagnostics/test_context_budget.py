import asyncio
from collections.abc import Sequence
from uuid import uuid4

import pytest

from docksight.application.diagnostics import context_budget
from docksight.application.diagnostics.trace import DiagnosticTrace
from docksight.application.diagnostics.working_context import ModelInput, WorkingContext
from docksight.application.investigations.contracts import ContextHistory, ContextPair
from docksight.application.ports import models
from docksight.application.redaction import Redactor
from docksight.domain.diagnostics import JsonObject
from docksight.domain.errors import DockSightError, ErrorKind
from tests.fakes import ScriptedModel


@pytest.mark.parametrize(
    ("scope", "limit", "provider_output", "configured_output", "expected_input", "expected_output"),
    [
        ("total", 16384, None, 4096, 12288, 4096),
        ("total", 16384, None, 16000, 8192, 8192),
        ("input", 16384, 2048, 4096, 16384, 2048),
        ("input", None, None, 4096, None, 4096),
    ],
)
def test_preflight_reserves_output_against_only_a_shared_window(
    scope: models.ContextScope,
    limit: int | None,
    provider_output: int | None,
    configured_output: int,
    expected_input: int | None,
    expected_output: int,
) -> None:
    limits = models.ModelLimits(scope, limit, provider_output)
    payload = {"messages": [{"role": "user", "content": "Check Docker"}]}
    budget = context_budget.assess_input(payload, limits, configured_output)
    assert budget.fits
    assert budget.input_limit == expected_input
    assert budget.output_limit == expected_output


def test_preflight_charges_tool_output_and_estimation_headroom() -> None:
    limits = models.ModelLimits("total", 16384)
    messages = [{"role": "user", "content": "Check Docker"}]
    initial = context_budget.assess_input({"messages": messages}, limits, 4096)
    messages += [{"role": "tool", "content": "Unhealthy task with delayed retries. " * 950}]
    following = context_budget.assess_input({"messages": messages}, limits, 4096)
    assert initial.fits and not following.fits
    assert following.input_tokens > initial.input_tokens


class MeasuredModel(ScriptedModel):
    """Provide a deterministic input budget and a scripted success or failure for recap."""

    def __init__(self, recap: models.ModelReply | None = None) -> None:
        """Return a valid recap reply or fail with a safe provider code."""
        super().__init__([recap] if recap is not None else [])
        self.recap_attempts = 0

    async def assess(
        self,
        messages: Sequence[models.ModelMessage],
        tools: Sequence[models.ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> models.InputAssessment:
        """Count the exact visible text to make the fit decision independent of tokenizer estimates."""
        count = sum(len(row.content) for row in messages)
        return models.InputAssessment(models.ModelLimits("input", 1024), count, 1024, 256)

    async def complete(
        self,
        messages: Sequence[models.ModelMessage],
        tools: Sequence[models.ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> models.ModelReply:
        """Fail after accepting input when no recap answer was scripted."""
        self.recap_attempts += 1
        if not self.replies:
            raise DockSightError("provider_unavailable", "Provider unavailable", ErrorKind.UNAVAILABLE)
        return await super().complete(messages, tools, schema)


def _working(model: MeasuredModel, history: ContextHistory) -> WorkingContext:
    """Own the real recap policy and a fresh bounded deadline."""
    return WorkingContext(
        model, history, asyncio.get_running_loop().time() + 5, DiagnosticTrace(str(uuid4()), Redactor()), 2
    )


def _test_input(history: ContextHistory, _: int) -> ModelInput:
    """Keep measurement differences tied to the history and preserve required current text."""
    text = history.recap + "".join(pair.question + pair.summary for pair in history.pairs) + "Question now. " * 20
    return ModelInput((models.ModelMessage("user", text),))


@pytest.mark.parametrize("recap", [None, models.ModelReply("R" * 550)], ids=["provider-failure", "nonshrinking"])
async def test_unusable_recap_trims_complete_old_pairs(recap: models.ModelReply | None) -> None:
    recent = (ContextPair(question="A" * 225, summary="Recent"), ContextPair(question="B" * 225, summary="Recent"))
    context = ContextHistory(pairs=(ContextPair(question="X" * 440, summary="Oldest"), *recent))
    model = MeasuredModel(recap)
    work = _working(model, context)
    events = [row async for row in work.prepare(_test_input, exploring=True)]
    assert model.recap_attempts == 1
    assert work.history == ContextHistory(pairs=recent)
    assert any(row["type"] == "context.budget" and row["budget"]["last_context_change"] for row in events)


async def test_tighter_model_discards_old_recap_before_two_recent_pairs() -> None:
    recent = (
        ContextPair(question="Recent first", summary="Observed"),
        ContextPair(question="Second", summary="Recent"),
    )
    model = MeasuredModel()
    work = _working(model, ContextHistory(recap="Historical recap. " * 42, pairs=recent))
    events = [row async for row in work.prepare(_test_input, exploring=True)]
    assert model.recap_attempts == 0
    assert work.history == ContextHistory(pairs=recent)
    assert any(row["type"] == "context.budget" and row["budget"]["last_context_change"] for row in events)


async def test_irreducible_current_question_fails_without_generating() -> None:
    def required(_: ContextHistory, level: int) -> ModelInput:
        """Keep the required question even at the smallest allowed projection."""
        assert 0 <= level <= 4
        return ModelInput((models.ModelMessage("user", "Current question. " * 100),))

    model = MeasuredModel()
    work = _working(model, ContextHistory())
    with pytest.raises(DockSightError) as error:
        async for _ in work.prepare(required):
            pytest.fail("No input fits in the current model's window")
    assert error.value.code == "model_context_limit"
    assert model.recap_attempts == 0
