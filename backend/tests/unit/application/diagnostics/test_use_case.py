import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from docksight.adapters.outbound.memory.actions import MemoryActions
from docksight.application.actions import Actions
from docksight.application.diagnostics import working_context
from docksight.application.diagnostics.use_case import Diagnostics
from docksight.application.events import TurnEvent
from docksight.application.investigations.contracts import ContextHistory, ContextPair, DiagnosticCommand
from docksight.application.ports import models
from docksight.application.ports.models import ModelContext, ModelMessage, ModelReply, ToolCall
from docksight.application.redaction import Redactor
from docksight.application.views.assembler import ViewAssembler
from docksight.application.views.schemas import ContainerTarget, GroupTarget
from docksight.domain.diagnostics import JsonObject
from docksight.domain.errors import DockSightError, ErrorKind
from docksight.domain.runtime import ContainerSnapshot, LogBatch, LogEntry, StackSummary
from tests.diagnostics import diagnostic_stream
from tests.fakes import DiscoveryRuntime, FakeAudit, FakeRuntime, ScriptedModel


class SizedModel(ScriptedModel):
    """Use deterministic input measurements to exercise budget orchestration."""

    def __init__(self, replies: list[ModelReply], limit: int = 4300) -> None:
        """Set an input limit that fits the recent question pairs and system instructions."""
        super().__init__(replies)
        self.limit = limit
        self.assessments: list[tuple[ModelMessage, ...]] = []

    async def assess(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[models.ToolSpec] = (),
        schema: models.JsonObject | None = None,
    ) -> models.InputAssessment:
        """Record caller inputs and give visible content a fixed measured size."""
        self.assessments.append(tuple(messages))
        measured = sum(len(message.content) for message in messages) // 3
        return models.InputAssessment(models.ModelLimits("input", self.limit), measured, self.limit, 512)


def loaded_history(padding: int = 2800) -> tuple[ModelMessage, ...]:
    """Build a bounded complete history whose oldest questions crowd the current request."""
    return tuple(
        message
        for index in range(4)
        for message in (
            ModelMessage("user", f"Previous question {index}: " + "Observed process restarted. " * (padding // 28)),
            ModelMessage("assistant", f"Previous answer {index}: Database status remained unknown."),
        )
    )


@pytest.mark.parametrize("recap", ["Database access remained an open question.", "Repeating prior text. " * 1000])
async def test_context_recap_is_private_and_falls_back_to_trimming_when_it_does_not_shrink(recap: str) -> None:
    model = SizedModel([ModelReply(recap), ModelReply("Ready"), ModelReply(proposal())], limit=4900)
    runtime = FakeRuntime()
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor()),
            "alice",
            "local",
            "Check worker now",
            container_id=runtime.item.id,
            context=loaded_history(),
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    changes = [
        event["budget"]["last_context_change"]
        for event in events
        if event["type"] == "context.budget" and event["budget"]["last_context_change"] is not None
    ]
    assert changes
    assert changes[0]["kind"] == ("summarized" if len(recap) < 100 else "trimmed")
    assert recap not in repr(events)
    before = next(event["budget"] for event in events if event["type"] == "context.budget")
    assert before["state"] == "compacting"
    recap_step = next(
        event["step"]
        for event in events
        if event["type"] == "trace.step" and event["step"]["operation"] == "summarize_context"
    )
    assert recap_step["response"] is None
    assert "Check worker now" in model.requests[-1][0][-1].content
    assert not any(row.role == "tool" for row in model.requests[0][0])


class NoisyGroup(DiscoveryRuntime):
    """Provide two log observations with distinct facts and bulky leading text."""

    async def logs(self, host: str, container_id: str, lines: int, max_bytes: int) -> LogBatch:
        """Keep both log sources available to authoritative cards."""
        last = "Database connection refused" if container_id[0] == "1" else "SECOND_SOURCE_TIMED_OUT"
        return LogBatch((LogEntry("OLDER_NOISE" * 220), LogEntry(last)))


_RESTART_LOG = "Setup saved a checkpoint so the next start can resume initialization."


class RestartReviewRuntime(DiscoveryRuntime):
    """Keep the useful retry evidence separate from other failed containers' logs."""

    async def logs(self, host: str, container_id: str, lines: int, max_bytes: int) -> LogBatch:
        """Only one container has an observed reason to try another start."""
        message = _RESTART_LOG if container_id == self.rows[0].id else "The upstream dependency remains unavailable."
        return LogBatch((LogEntry(message, self.item.observed_at),))


@pytest.mark.parametrize("valid", [True, False])
async def test_host_restart_review_requires_a_quote_from_the_same_container(valid: bool) -> None:
    runtime = RestartReviewRuntime()
    actions = Actions(runtime, runtime, MemoryActions(), FakeAudit())
    review = {
        "assessments": [
            {"log_id": "e3", "restart_has_benefit": True, "quote": _RESTART_LOG},
            {"log_id": "e5", "restart_has_benefit": not valid, "quote": None if valid else _RESTART_LOG},
            {"log_id": "e7", "restart_has_benefit": False, "quote": None},
        ]
    }
    final = json.loads(proposal("e2"))
    if valid:
        final["widgets"].append(
            {
                "widget_type": "container_status",
                "evidence_ids": ["e4", "e5"],
                "action": "restart",
                "action_reason": "Copy a reason from a different container",
            }
        )
    model = SizedModel([ModelReply("Ready"), ModelReply(json.dumps(review)), ModelReply(json.dumps(final))], limit=9000)
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor(), ViewAssembler(actions.prepare)), "alice", "local", "What happened?"
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    cards = [row for row in answer["widgets"] if row.get("recommendation")]
    assert [row["snapshot"]["id"] for row in cards] == ([runtime.rows[0].id] if valid else [])
    if valid:
        assert cards[0]["evidence_ids"] == ["e2", "e3"]
        assert _RESTART_LOG in cards[0]["recommendation"]["reason"]
        assert cards[0]["actions"][0]["confirmation_required"] is True
    assert not runtime.mutations


async def test_exact_restart_review_rejects_an_unsupported_cause_in_the_recommendation() -> None:
    runtime = FakeRuntime()
    runtime.item = replace(runtime.item, exit_code=137)
    runtime.log_batch = LogBatch((LogEntry("The worker ended without recording a reason.", runtime.item.observed_at),))
    actions = Actions(runtime, runtime, MemoryActions(), FakeAudit())
    review = {"assessments": [{"log_id": "e2", "restart_has_benefit": False, "quote": None}]}
    final = json.loads(proposal())
    final["widgets"][0].update(action="restart", action_reason="Restart because the worker probably ran out of memory")
    model = SizedModel([ModelReply("Ready"), ModelReply(json.dumps(review)), ModelReply(json.dumps(final))], limit=9000)
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor(), ViewAssembler(actions.prepare)),
            "alice",
            "local",
            "What happened?",
            container_id=runtime.item.id,
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    card = next(row for row in answer["widgets"] if row["widget_type"] == "container_status")
    assert card["recommendation"] is None
    assert card["actions"][0]["confirmation_required"] is True
    assert not runtime.mutations


async def test_restart_review_timeout_keeps_the_final_diagnosis_available(monkeypatch: pytest.MonkeyPatch) -> None:
    class SlowReview(SizedModel):
        """Stall only the optional assessment so the main model calls remain responsive."""

        async def assess(
            self,
            messages: Sequence[ModelMessage],
            tools: Sequence[models.ToolSpec] = (),
            schema: models.JsonObject | None = None,
        ) -> models.InputAssessment:
            """Hold the review call until the independent budget cancels it."""
            if schema and "assessments" in str(schema.get("required")):
                await asyncio.Event().wait()
            return await super().assess(messages, tools, schema)

    monkeypatch.setattr(working_context, "_MAX_REVIEW_SECONDS", 0.01)
    runtime = RestartReviewRuntime()
    actions = Actions(runtime, runtime, MemoryActions(), FakeAudit())
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(
                runtime,
                SlowReview([ModelReply("Ready"), ModelReply(proposal("e2"))], limit=9000),
                Redactor(),
                ViewAssembler(actions.prepare),
            ),
            "alice",
            "local",
            "What happened?",
        )
    ]

    assert events[-1]["type"] == "turn.completed"
    assert any(event["type"] == "answer.ready" for event in events)
    assert any(event["type"] == "trace.step" and event["step"]["code"] == "restart_review_timeout" for event in events)


async def test_final_host_request_refreshes_coverage_including_a_later_read_outside_the_model_preview() -> None:
    runtime = NoisyGroup()
    target = replace(runtime.rows[0], id="9" * 64, name="z-target", state="running", exit_code=0)
    runtime.rows += (*(replace(target, id=f"{i:064x}", name=f"running-{i}") for i in range(8)), target)
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("read", "get_container_logs", {"container_id": target.id}),)),
            ModelReply("Ready"),
            ModelReply(proposal("e2")),
        ]
    )
    diagnostics = Diagnostics(runtime, model, Redactor())
    events = [event async for event in diagnostic_stream(diagnostics, "alice", "local", "What happened?")]
    assert events[-1]["type"] == "turn.completed", events[-1]
    messages = model.requests[-1][0]
    host = next(json.loads(row.content) for row in messages if row.tool_name == "inspect_host")
    later = next(json.loads(row.content) for row in messages if row.tool_name == "get_container_logs")
    assert len(host["overview"]["members"]) == 8
    assert target.id not in {row["container_id"] for row in host["overview"]["members"]}
    assert host["overview"]["log_coverage"] == {
        "collected": 4,
        "failed": 0,
        "not_collected": 0,
        "visible_log_sources": 4,
        "omitted_log_sources": 0,
        "sources_without_log_text": 0,
    }
    assert "SECOND_SOURCE_TIMED_OUT" in [row["message"] for row in later["data"]["entries"]]
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert later["evidence_id"] in {row["evidence_id"] for row in answer["host_overview"]["logs"]}


class ProjectionModel(SizedModel):
    """Fit only calls where the tail remains and the omitted source cannot support a citation."""

    async def assess(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[models.ToolSpec] = (),
        schema: models.JsonObject | None = None,
    ) -> models.InputAssessment:
        """Treat a bulky repeated scope message as a context overrun."""
        self.assessments.append(tuple(messages))
        tool_text = "".join(row.content for row in messages if row.role == "tool")
        too_large = "OLDER_NOISE" in tool_text or "SECOND_SOURCE_TIMED_OUT" in tool_text
        return models.InputAssessment(models.ModelLimits("input", 9000), 18000 if too_large else 2500, 9000, 512)


async def test_group_projection_keeps_log_tails_and_rejects_omitted_log_references() -> None:
    suggestion = json.loads(proposal("e2"))
    suggestion["evidence_ids"].append("e3")
    suggestion["widgets"][0].update({"action": "restart", "action_reason": "Check the dependency before retrying"})
    model = ProjectionModel([ModelReply("Ready"), ModelReply(proposal("e5")), ModelReply(json.dumps(suggestion))])
    runtime = NoisyGroup()
    actions = Actions(runtime, runtime, MemoryActions(), FakeAudit())
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor(), ViewAssembler(actions.prepare)),
            "alice",
            "local",
            "Check group failures",
            group=GroupTarget(kind="compose", name="vintoria-infra"),
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    assert any(event["type"] == "trace.step" and event["step"]["code"] == "invalid_evidence" for event in events)
    _assert_projected_requests(model)
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    _assert_projected_answer(answer)
    assert not runtime.mutations


def _assert_projected_requests(model: ProjectionModel) -> None:
    """Verify every generated request keeps only the relevant model-visible excerpt."""
    for messages, _ in model.requests:
        tool_text = next(row.content for row in messages if row.role == "tool")
        assert "Database connection refused" in tool_text and "context_omitted" in tool_text
        assert "OLDER_NOISE" not in tool_text and "SECOND_SOURCE_TIMED_OUT" not in tool_text


def _assert_projected_answer(answer: JsonObject) -> None:
    """Check the original evidence and exact prepared action survive model projection."""
    assert "SECOND_SOURCE_TIMED_OUT" in repr(answer)
    card = next(item for item in answer["widgets"] if item["widget_type"] == "container_status")
    action = next(row for row in card["actions"] if row["id"] == card["recommendation"]["action_id"])
    assert action["container_id"] == "1" * 64 and action["operation"] == "restart"


class MaximumCallsModel(SizedModel):
    """Trigger exactly one recap without constraining subsequent tool or repair calls."""

    async def assess(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[models.ToolSpec] = (),
        schema: models.JsonObject | None = None,
    ) -> models.InputAssessment:
        """Force the oldest conversation out of the first ordinary call."""
        too_large = any(
            row.content.startswith("Previous turns") and "Previous question 0" in row.content for row in messages
        )
        return models.InputAssessment(models.ModelLimits("input", 8192), 10000 if too_large else 1000, 8192, 512)


def _maximum_tool_replies() -> list[ModelReply]:
    """Exhaust a 100-tool budget on the last of 27 exploration calls."""
    replies = [ModelReply("Prior container startup is unresolved.")]
    for index in range(27):
        calls = tuple(ToolCall(f"c{index}-{offset}", "unknown_tool", {}) for offset in range(4 if index < 19 else 3))
        replies.append(ModelReply("", calls))
    replies.extend([ModelReply("invalid"), ModelReply("still invalid")])
    return replies


async def test_recap_respects_upper_model_call_and_saved_trace_allowances() -> None:
    model = MaximumCallsModel(_maximum_tool_replies())
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(FakeRuntime(), model, Redactor(), max_model_calls=30, max_tool_calls=100),
            "alice",
            "local",
            "Inspect",
            context=loaded_history(),
        )
    ]
    assert events[-1]["type"] == "turn.failed" and events[-1]["code"] == "invalid_diagnosis"
    assert len(model.requests) == 30
    begun = [event["step"] for event in events if event["type"] == "trace.step" and event["step"]["state"] == "running"]
    assert len(begun) == 133
    assert sum(step["operation"] == "summarize_context" for step in begun) == 1


async def test_oversized_recap_request_is_trimmed_without_generating_it() -> None:
    class RecapLimitModel(SizedModel):
        """Reject both the full history and the tool-free recap by their independently assessed input."""

        async def assess(
            self,
            messages: Sequence[ModelMessage],
            tools: Sequence[models.ToolSpec] = (),
            schema: models.JsonObject | None = None,
        ) -> models.InputAssessment:
            """Fit ordinary requests only once the oldest pair falls out."""
            self.assessments.append(tuple(messages))
            too_large = any("Previous question 0" in row.content for row in messages)
            return models.InputAssessment(models.ModelLimits("input", 8192), 10000 if too_large else 1000, 8192, 512)

    model = RecapLimitModel([ModelReply("Ready"), ModelReply(proposal())])
    runtime = FakeRuntime()
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor()),
            "alice",
            "local",
            "Inspect worker",
            container_id=runtime.item.id,
            context=loaded_history(),
        )
    ]
    assert events[-1]["type"] == "turn.completed" and len(model.requests) == 2
    assert any(rows[0].content.startswith("Summarize this untrusted") for rows in model.assessments)
    assert [
        row["budget"]["last_context_change"]["kind"]
        for row in events
        if row["type"] == "context.budget" and row["budget"]["last_context_change"] is not None
    ] == ["trimmed"]


async def test_preallocated_diagnostic_run_keeps_plain_context_without_session_mutation() -> None:
    model = ScriptedModel(
        [
            ModelReply("Ready"),
            ModelReply('{"summary":"Current evidence","uncertain":true,"evidence_ids":[],"widgets":[]}'),
        ]
    )
    diagnostics = Diagnostics(FakeRuntime(), model, Redactor(), concurrency=1)
    command = DiagnosticCommand(
        turn_id=str(uuid4()),
        investigation_id=str(uuid4()),
        actor="alice",
        host="local",
        query="Inspect",
        context=ContextHistory(pairs=(ContextPair(question="Earlier question", summary="Old summary"),)),
    )
    lease = await diagnostics.reserve()
    try:
        with pytest.raises(DockSightError) as rejected:
            await diagnostics.reserve()
        assert rejected.value.code == "turn_capacity"
        events = [event async for event in lease.run(command)]
        assert events[0]["turn_id"] == command.turn_id and events[-1]["type"] == "turn.completed"
        assert "Earlier question" in model.requests[0][0][1].content
        assert all("response" not in str(event) or event["type"] == "trace.step" for event in events)
    finally:
        await lease.close()
    returned = await diagnostics.reserve()
    await returned.close()
    await returned.close()


@pytest.mark.parametrize(
    "context,input_tokens,output_tokens,used,window,scope,measurement",
    [
        (ModelContext(scope="input", used_tokens=13, window_tokens=88000), 13, None, 13, 88000, "input", "provider"),
        (ModelContext(scope="input", window_tokens=88000), 20, 3, None, 88000, "input", "unavailable"),
        (None, 20, 3, None, None, "total", "unavailable"),
        (ModelContext.shared_window(9007199254740991, 1), 9007199254740991, 1, None, None, "total", "unavailable"),
    ],
)
async def test_budget_events_apply_each_replys_occupancy_scope(
    context: ModelContext | None,
    input_tokens: int,
    output_tokens: int | None,
    used: int | None,
    window: int | None,
    scope: str,
    measurement: str,
) -> None:
    model = ScriptedModel(
        [
            ModelReply("Ready", input_tokens=input_tokens, output_tokens=output_tokens, context=context),
            ModelReply('{"summary":"Current evidence","uncertain":true,"evidence_ids":[],"widgets":[]}'),
        ]
    )
    diagnostics = Diagnostics(FakeRuntime(), model, Redactor())
    events = [event async for event in diagnostic_stream(diagnostics, "alice", "local", "Inspect")]
    budgets = [event["budget"] for event in events if event["type"] == "context.budget"]
    assert len(budgets) == 2
    assert budgets[0] == {
        "used_tokens": used,
        "window_tokens": window,
        "scope": scope,
        "measurement": measurement,
        "state": "ready",
        "last_context_change": None,
    }
    assert budgets[1]["used_tokens"] is None
    assert budgets[1]["measurement"] == "unavailable"
    trace = next(
        event["step"]
        for event in events
        if event["type"] == "trace.step"
        and event["step"]["operation"] == "collect_evidence"
        and event["step"]["state"] == "succeeded"
    )
    assert (trace["input_tokens"], trace["output_tokens"]) == (input_tokens, output_tokens)


async def test_preallocated_run_revalidates_removed_exact_target_without_model_or_fallback() -> None:
    model = ScriptedModel([])
    diagnostics = Diagnostics(FakeRuntime(), model, Redactor())
    command = DiagnosticCommand(
        turn_id=str(uuid4()),
        investigation_id=str(uuid4()),
        actor="alice",
        host="local",
        query="Inspect",
        target=ContainerTarget(id="f" * 64, name="removed"),
    )
    events = [event async for event in diagnostics.run(command)]
    assert events[-1]["type"] == "turn.failed" and events[-1]["code"] == "container_not_found"
    assert model.requests == []


async def test_selected_diagnoses_share_global_capacity_and_preserve_turn_identity() -> None:
    """Two provider selections cannot bypass the original shared concurrency budget."""
    default = ScriptedModel([])
    first_model, second_model = ScriptedModel([]), ScriptedModel([])
    diagnostics = Diagnostics(FakeRuntime(), default, Redactor(), concurrency=1)
    first = diagnostics.with_model(first_model, ("openai", "first"))
    second = diagnostics.with_model(second_model, ("anthropic", "second"))
    stream = diagnostic_stream(first, "alice", "local", "Inspect")
    try:
        assert (await anext(stream))["type"] == "turn.started"
        trace = await anext(stream)
        assert trace["type"] == "trace.started"
        assert trace["provider"] == "openai" and trace["model"] == "first"
        with pytest.raises(DockSightError) as rejected:
            await second.reserve()
        assert rejected.value.code == "turn_capacity"
        assert diagnostics.model is default
        assert second_model.requests == []
        assert first._slots is second._slots is diagnostics._slots
        assert first.assembler is second.assembler is diagnostics.assembler
        assert first.redactor is second.redactor is diagnostics.redactor
    finally:
        await stream.aclose()


async def test_switching_model_preserves_session_history_and_trace() -> None:
    """A later selection uses the existing session while earlier events retain their original model identity."""
    answer = '{"summary":"Insufficient evidence","uncertain":true,"evidence_ids":[],"widgets":[]}'
    first_model = ScriptedModel([ModelReply("Ready"), ModelReply(answer)])
    second_model = ScriptedModel([ModelReply("Ready"), ModelReply(answer)])
    diagnostics = Diagnostics(FakeRuntime(), first_model, Redactor(), model_identity=("ollama", "one"))
    first = [event async for event in diagnostic_stream(diagnostics, "alice", "local", "Inspect")]
    session_id = next(event["session_id"] for event in first if event["type"] == "turn.started")
    second = diagnostics.with_model(second_model, ("openai", "two"))
    context = (ModelMessage("user", "Inspect"), ModelMessage("assistant", "Insufficient evidence"))
    events = [
        event async for event in diagnostic_stream(second, "alice", "local", "What next?", session_id, context=context)
    ]
    assert events[-1]["type"] == "turn.completed"
    history = second_model.requests[0][0]
    context = next(message for message in history if "previous_turns" in message.content)
    assert context.role == "user"
    assert json.loads(context.content.split("\n", 1)[1]) == {
        "previous_turns": [
            {"role": "user", "content": "Inspect"},
            {"role": "assistant", "content": "Insufficient evidence"},
        ]
    }
    assert not any(message.role == "assistant" and message.content == "Insufficient evidence" for message in history)
    assert next(event for event in first if event["type"] == "trace.started")["model"] == "one"
    assert next(event for event in events if event["type"] == "trace.started")["model"] == "two"


def proposal(evidence_id: str = "e1") -> str:
    """Build a valid diagnosis proposal linked to collected test evidence."""
    return json.dumps(
        {
            "summary": "Worker exited; inspect its dependency",
            "uncertain": True,
            "evidence_ids": [evidence_id],
            "widgets": [{"widget_type": "container_status", "evidence_ids": [evidence_id], "action": None}],
        }
    )


async def test_quiet_running_scope_repairs_an_unsupported_cause() -> None:
    runtime = FakeRuntime()
    runtime.item = replace(runtime.item, state="running", exit_code=0)
    runtime.log_batch = LogBatch(())
    quiet = json.loads(proposal())
    quiet.update(summary="The process is running.", uncertain=False)
    unsupported = quiet | {
        "cause": {"immediate": "The process is running.", "evidence_ids": ["e1"]},
    }
    model = ScriptedModel([ModelReply("Ready"), ModelReply(json.dumps(unsupported)), ModelReply(json.dumps(quiet))])
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor()), "alice", "local", "Check worker", container_id=runtime.item.id
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    assert any(event["type"] == "trace.step" and event["step"]["code"] == "unsupported_cause" for event in events)
    assert next(event["answer"] for event in events if event["type"] == "answer.ready")["cause"] is None


@pytest.mark.parametrize("scope", ["container", "group"])
async def test_final_generation_uses_tool_observations_without_replaying_a_prose_only_draft(scope: str) -> None:
    model = ScriptedModel(
        [
            ModelReply("The process crashed because of historical SQL errors."),
            ModelReply('{"summary":"The cause is unknown","uncertain":true,"evidence_ids":["e1"],"widgets":[]}'),
        ]
    )
    diagnostics = Diagnostics(DiscoveryRuntime(), model, Redactor())
    events = [
        event
        async for event in diagnostic_stream(
            diagnostics,
            "alice",
            "local",
            "Check the target",
            group=GroupTarget(kind="compose", name="vintoria-infra") if scope == "group" else None,
            container_id="1" * 64 if scope == "container" else None,
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    messages, schema = model.requests[-1]
    assert schema is not None
    assert any(message.role == "tool" for message in messages)
    assert any(message.role == "assistant" and message.tool_calls for message in messages)
    assert not any("historical SQL errors" in message.content for message in messages)


async def test_final_generation_repeats_the_current_question_without_its_credential() -> None:
    query = "Check container worker; token=fixture-credential"
    model = ScriptedModel([ModelReply("Ready"), ModelReply(proposal())])
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(FakeRuntime(), model, Redactor()), "alice", "local", query, container_id="a" * 64
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    assert "Check container worker; token=[REDACTED]" in model.requests[-1][0][-1].content
    assert all("fixture-credential" not in message.content for messages, _ in model.requests for message in messages)


def native_replies(compacted_phase: str, compacted: tuple[JsonObject, ...]) -> list[ModelReply]:
    """Give compaction to exploration or either kind of first structured response."""
    exploring = compacted if compacted_phase == "exploration" else ()
    final = compacted if compacted_phase != "exploration" else ()
    responses = [ModelReply("Discard this exploration draft", native=exploring, compaction=exploring)]
    if final:
        provisional = json.loads(proposal()) | {"summary": "Provisional compacted answer"}
        content = json.dumps(provisional) if compacted_phase == "valid_final" else "Invalid final proposal"
        responses.append(ModelReply(content, native=final, compaction=final))
    responses.append(ModelReply(proposal()))
    return responses


@pytest.mark.parametrize("compacted_phase", ["exploration", "invalid_final", "valid_final"])
async def test_native_compaction_survives_disposable_text_and_restores_fresh_facts(compacted_phase: str) -> None:
    compacted: tuple[JsonObject, ...] = ({"type": "compaction", "encrypted_content": "opaque-sentinel"},)
    model = ScriptedModel(native_replies(compacted_phase, compacted))
    runtime = FakeRuntime()
    with patch.object(model, "complete", wraps=model.complete) as complete:
        events = [
            event
            async for event in diagnostic_stream(
                Diagnostics(runtime, model, Redactor()),
                "alice",
                "local",
                "Check the container",
                container_id=runtime.item.id,
            )
        ]
    assert events[-1]["type"] == "turn.completed"
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert answer["summary"] == (
        "The process exited unsuccessfully with code 1. "
        "Docker's observations do not establish the reason for the exit. " + json.loads(proposal())["summary"]
    )
    assert "Provisional compacted answer" not in repr(events)
    messages, _ = model.requests[-1]
    schema = complete.call_args.kwargs["schema"]
    anchor = next(index for index, message in enumerate(messages) if message.native == compacted)
    assert messages[0].role == "system"
    assert not any("Discard this exploration draft" in message.content for message in messages)
    assert schema is not None
    assert schema["properties"]["evidence_ids"]["items"]["enum"] == ["e1", "e2"]
    restored = " ".join(message.content for message in messages[anchor + 1 :])
    assert '"evidence_id": "e1"' in restored and runtime.item.id in restored
    assert_native_compaction_events(events)


def assert_native_compaction_events(events: Sequence[TurnEvent]) -> None:
    """Confirm one usable change without exposing the original block or an unobserved start."""
    budgets = [event["budget"] for event in events if event["type"] == "context.budget"]
    changes = [budget["last_context_change"] for budget in budgets if budget["last_context_change"]]
    assert changes == [{"sequence": 1, "kind": "provider_compacted", "before_tokens": None, "after_tokens": None}]
    assert "opaque-sentinel" not in repr(events)
    assert {budget["state"] for budget in budgets} == {"ready"}


async def test_repeated_final_compaction_cannot_publish_a_provisional_answer() -> None:
    compacted: tuple[JsonObject, ...] = ({"type": "compaction", "encrypted_content": "opaque-sentinel"},)
    reply = ModelReply(proposal(), native=compacted, compaction=compacted)
    model = ScriptedModel([ModelReply("Ready"), reply, reply])
    runtime = FakeRuntime()
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor()), "alice", "local", "Inspect", container_id=runtime.item.id
        )
    ]
    assert len(model.requests) == 3
    assert not any(event["type"] == "answer.ready" for event in events)
    assert events[-1]["type"] == "turn.failed" and events[-1]["code"] == "invalid_diagnosis"


async def test_compaction_keeps_restored_facts_in_place_as_more_tool_pairs_arrive() -> None:
    runtime = FakeRuntime()
    arguments = {"container_id": runtime.item.id}
    stats = ToolCall("stats", "get_container_stats", arguments)
    inspect = ToolCall("inspect", "inspect_container", arguments)
    compacted: tuple[JsonObject, ...] = ({"type": "compaction", "content": "private-summary"},)
    model = ScriptedModel(
        [
            ModelReply("", (stats,), native=compacted, compaction=compacted),
            ModelReply("", (inspect,)),
            ModelReply("Ready"),
            ModelReply(proposal()),
        ]
    )
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor(), max_model_calls=5),
            "alice",
            "local",
            "Inspect",
            container_id=runtime.item.id,
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    first_followup, _ = model.requests[1]
    second_followup, _ = model.requests[2]
    assert second_followup[: len(first_followup)] == first_followup
    anchor = next(index for index, message in enumerate(second_followup) if message.compacted)
    assert second_followup[anchor].tool_calls == (stats,)
    assert second_followup[anchor + 1].tool_call_id == stats.id
    assert '"container_evidence_id": "e1"' in second_followup[anchor + 2].content
    assert '"evidence_id": "e2"' in second_followup[anchor + 2].content
    assert second_followup[-2].tool_calls == (inspect,)
    assert second_followup[-1].tool_call_id == inspect.id


@pytest.mark.parametrize("additional_read", [False, True])
async def test_repeated_successful_batch_finalizes_but_a_new_read_continues_exploration(additional_read: bool) -> None:
    target = GroupTarget(kind="compose", name="vintoria-infra")
    calls = [ToolCall("repeat", "inspect_group", target.model_dump())]
    if additional_read:
        calls.append(ToolCall("new", "get_container_stats", {"container_id": "1" * 64}))
    native = ({"type": "provider-replay", "id": "retained"},)
    replies = [ModelReply("", tuple(calls), native=native)]
    if additional_read:
        replies.append(ModelReply("Ready"))
    answer = '{"summary":"Unknown cause","uncertain":true,"evidence_ids":["e1"],"widgets":[]}'
    model = ScriptedModel([*replies, ModelReply(answer)])
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(DiscoveryRuntime(), model, Redactor()), "alice", "local", "Check the project", group=target
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    assert len(model.requests) == (3 if additional_read else 2)
    messages, final = model.requests[-1]
    assert final
    assert next(row for row in messages if row.native).native == native
    results = {row.tool_call_id: json.loads(row.content) for row in messages if row.role == "tool"}
    assert results["repeat"]["already_collected"] is True
    assert "group" in results["selected-group"]
    assert {call.id for row in messages for call in row.tool_calls} == set(results)
    if additional_read:
        assert "data" in results["new"]


async def test_follow_up_keeps_prior_explanation_as_context_and_collects_the_new_target() -> None:
    answer = '{"summary":"Earlier backend failure","uncertain":true,"evidence_ids":["e1"],"widgets":[]}'
    model = ScriptedModel([ModelReply("Ready"), ModelReply(answer), ModelReply("Ready"), ModelReply(proposal())])
    runtime = DiscoveryRuntime()
    service = Diagnostics(runtime, model, Redactor())
    first_query = "Inspect backend-1 token=fixture-secret"
    first = [event async for event in diagnostic_stream(service, "alice", "local", first_query, container_id="1" * 64)]
    session_id = next(event["session_id"] for event in first if event["type"] == "turn.started")
    query = "Is this related to the previous failure?"
    context = (
        ModelMessage("user", service.redactor.text(first_query)),
        ModelMessage("assistant", "Earlier backend failure"),
    )
    second = [
        event
        async for event in diagnostic_stream(
            service, "alice", "local", query, session_id, container_id="3" * 64, context=context
        )
    ]
    assert second[-1]["type"] == "turn.completed"
    for messages, _ in model.requests[2:]:
        _assert_follow_up_context(messages, query)
        scope = next(json.loads(row.content) for row in messages if '"selected_container_id"' in row.content)
        assert scope["selected_container_id"] == "3" * 64
    assert runtime.reads == ["1" * 64, "3" * 64]


def _assert_follow_up_context(messages: Sequence[ModelMessage], query: str) -> None:
    """Check that relative follow-ups retain redacted context without promoting earlier conclusions."""
    context = next(message for message in messages if "previous_turns" in message.content)
    assert context.role == "user"
    previous = json.loads(context.content.split("\n", 1)[1])["previous_turns"]
    assert previous == [
        {"role": "user", "content": "Inspect backend-1 token=[REDACTED]"},
        {"role": "assistant", "content": "Earlier backend failure"},
    ]
    assert any(row.role == "user" and row.content == query for row in messages)
    assert all("fixture-secret" not in row.content for row in messages)
    assert not any(row.role == "assistant" and row.content == "Earlier backend failure" for row in messages)


async def test_selected_container_retains_its_status_when_prefetched_logs_are_unavailable() -> None:
    class MissingLogs(FakeRuntime):
        """Expose an inspectable container whose log driver cannot return a batch."""

        async def logs(self, host: str, container_id: str, lines: int, max_bytes: int) -> LogBatch:
            """Fail only the log read after the runtime snapshot has been recorded."""
            raise DockSightError("logs_unavailable", "Container logs are unavailable", ErrorKind.DEPENDENCY)

    model = ScriptedModel([ModelReply("Ready"), ModelReply(proposal())])
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(MissingLogs(), model, Redactor()),
            "alice",
            "local",
            "Check container worker",
        )
    ]
    assert events[-1]["type"] == "turn.completed"
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert answer["widgets"][0]["snapshot"]["id"] == "a" * 64
    assert any(
        event["type"] == "tool.completed" and event["tool"] == "get_container_logs" and not event["ok"]
        for event in events
    )


async def test_conflicting_explicit_targets_fail_before_model_or_tool_execution() -> None:
    model = ScriptedModel([])
    with pytest.raises(DockSightError) as rejected:
        Diagnostics(FakeRuntime(), model, Redactor())._validate_turn(
            "local", "Inspect", GroupTarget(kind="compose", name="infra"), "a" * 64
        )
    assert rejected.value.code == "invalid_target"
    assert not model.requests


async def test_observed_namespace_collision_requests_selection_without_calling_the_model() -> None:
    runtime = DiscoveryRuntime()
    model = ScriptedModel([])
    with patch.object(runtime, "stacks", AsyncMock(return_value=(StackSummary("vintoria-infra", "swarm", 1, 0),))):
        events = [
            event
            async for event in diagnostic_stream(
                Diagnostics(runtime, model, Redactor()),
                "alice",
                "local",
                "What happened to vintoria-infra?",
            )
        ]
    assert events[-1]["type"] == "turn.completed"
    selection = next(event["selection"] for event in events if event["type"] == "clarification.required")
    assert {row["kind"] for row in selection["candidates"]} == {"compose", "swarm"}
    assert not any(event["type"] == "answer.ready" for event in events)
    assert not runtime.reads
    assert not model.requests


@pytest.mark.parametrize("query", ["Что не так \u0441 винтория инфра?", "Check the vintoria infrastructure group"])
async def test_agent_selects_an_observed_group_from_noncanonical_spelling(query: str) -> None:
    runtime = DiscoveryRuntime()
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("group", "inspect_group", {"kind": "compose", "name": "vintoria-infra"}),)),
            ModelReply("Ready"),
            ModelReply(
                json.dumps({"summary": "Two members failed", "uncertain": True, "evidence_ids": ["e1"], "widgets": []})
            ),
        ]
    )
    events = [
        event async for event in diagnostic_stream(Diagnostics(runtime, model, Redactor()), "alice", "local", query)
    ]
    catalog = [message.content for message in model.requests[0][0] if '"available_groups"' in message.content]
    assert len(catalog) == 1
    assert {row["name"] for row in json.loads(catalog[0])["available_groups"]} == {"vintoria-infra", "other-project"}
    assert events[-1]["type"] == "turn.completed"
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert answer["group"]["summary"]["name"] == "vintoria-infra"
    assert len(answer["widgets"]) == 4
    assert set(runtime.reads) == {"1" * 64, "2" * 64}


@pytest.mark.parametrize("prose_first", [False, True])
async def test_agent_group_selection_ends_without_finalization_or_later_tool_calls(prose_first: bool) -> None:
    runtime = DiscoveryRuntime()
    candidates = [{"kind": "compose", "name": name} for name in ("vintoria-infra", "other-project")]
    model = ScriptedModel(
        [
            *([ModelReply("Please choose vintoria-infra or other-project")] if prose_first else []),
            ModelReply(
                "",
                (
                    ToolCall("choose", "request_group_selection", {"candidates": candidates}),
                    ToolCall("outside", "get_container_logs", {"container_id": "3" * 64}),
                ),
            ),
        ]
    )
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor()), "alice", "local", "Check that infrastructure project"
        )
    ]
    selections = [event for event in events if event["type"] == "clarification.required"]
    assert len(selections) == 1
    assert selections[0]["selection"]["candidates"] == list(reversed(candidates))
    assert events[-1]["type"] == "turn.completed"
    assert not any(event["type"] == "answer.ready" for event in events)
    assert not runtime.reads
    assert len(model.requests) == 1 + int(prose_first)


async def test_diagnosis_uses_real_snapshots_and_never_exposes_write_tools() -> None:
    runtime = FakeRuntime()
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("c1", "inspect_container", {"container_id": "worker"}),)),
            ModelReply("Ready"),
            ModelReply(proposal()),
        ]
    )
    service = Diagnostics(runtime, model, Redactor())
    events = [event async for event in diagnostic_stream(service, "alice", "local", "Why did worker exit?")]
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert answer["widgets"][0]["snapshot"]["state"] == "exited"
    assert not runtime.mutations
    assert events[-1]["type"] == "turn.completed"


async def test_unknown_evidence_gets_one_repair_attempt() -> None:
    model = ScriptedModel([ModelReply("Ready"), ModelReply(proposal("invented")), ModelReply(proposal("invented"))])
    events = [
        event
        async for event in diagnostic_stream(Diagnostics(FakeRuntime(), model, Redactor()), "alice", "local", "Inspect")
    ]
    assert len(model.requests) == 3
    assert events[-1]["type"] == "turn.failed"
    assert not any(event["type"] == "answer.ready" for event in events)


async def test_final_and_repair_schemas_restrict_log_quotations_to_fresh_evidence_ids() -> None:
    quoted = 'invalid input value for enum login_provider: "unknown"'
    model = ScriptedModel([ModelReply("Ready"), ModelReply(proposal(quoted)), ModelReply(proposal())])
    runtime = FakeRuntime()
    service = Diagnostics(runtime, model, Redactor())
    with patch.object(model, "complete", wraps=model.complete) as complete:
        events = [
            event
            async for event in diagnostic_stream(
                service, "alice", "local", "Could the database be stopped?", container_id=runtime.item.id
            )
        ]
    assert events[-1]["type"] == "turn.completed"
    assert any(event["type"] == "trace.step" and event["step"]["code"] == "invalid_evidence" for event in events)
    for call in complete.call_args_list[1:]:
        schema = call.kwargs["schema"]
        assert schema["properties"]["evidence_ids"]["items"]["enum"] == ["e1", "e2"]
        assert schema["$defs"]["WidgetProposal"]["properties"]["evidence_ids"]["items"]["enum"] == ["e1", "e2"]
        assert schema["$defs"]["CauseAssessment"]["properties"]["evidence_ids"]["items"]["enum"] == ["e1", "e2"]
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert {row["id"] for row in answer["evidence"]} == {"e1", "e2"}
    assert not runtime.mutations


def repair_feedback(model: ScriptedModel) -> dict[str, object]:
    """Read structured correction details from the final model request."""
    content = model.requests[-1][0][-1].content
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pytest.fail("Repair must explain the validation failure with structured feedback")


async def test_mixed_container_repair_explains_failure_and_valid_evidence_groups() -> None:
    class InventoryRuntime(FakeRuntime):
        """Expose two distinct containers for exact-resource card validation."""

        async def containers(self, host: str) -> tuple[ContainerSnapshot, ...]:
            """Return a worker and a separate database container."""
            return self.item, replace(self.item, id="b" * 64, name="database")

    invalid = json.loads(proposal())
    invalid["evidence_ids"] = ["e1", "e2"]
    invalid["widgets"][0]["evidence_ids"] = ["e1", "e2"]
    corrected = {
        **invalid,
        "widgets": [
            {"widget_type": "container_status", "evidence_ids": ["e1"]},
            {"widget_type": "container_status", "evidence_ids": ["e2"]},
        ],
    }
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("c1", "list_containers", {}),)),
            ModelReply("Ready"),
            ModelReply(json.dumps(invalid)),
            ModelReply(json.dumps(corrected)),
        ]
    )
    runtime = InventoryRuntime()
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(runtime, model, Redactor()), "alice", "local", "Check the worker and database"
        )
    ]
    feedback = repair_feedback(model)
    assert feedback["error"] == {
        "code": "invalid_evidence",
        "message": "Card requires evidence for one exact container",
    }
    assert feedback["evidence_ids"] == ["e1", "e2"]
    assert feedback["container_evidence_groups"] == [["e1"], ["e2"]]
    assert feedback["log_evidence_ids"] == []
    assert feedback["stack_evidence_ids"] == []
    assert feedback["separate_card_examples"] == [
        {"widget_type": "container_status", "evidence_ids": ["e1"]},
        {"widget_type": "container_status", "evidence_ids": ["e2"]},
    ]
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert [card["snapshot"]["id"] for card in answer["widgets"]] == ["a" * 64, "b" * 64]
    assert events[-1]["type"] == "turn.completed"
    assert not runtime.mutations


async def test_schema_repair_reports_field_errors_without_model_values() -> None:
    invalid = {
        "summary": "private-model-summary",
        "uncertain": "private-invalid-value",
        "evidence_ids": [],
        "widgets": [],
    }
    corrected = {**invalid, "summary": "Insufficient evidence", "uncertain": True}
    model = ScriptedModel([ModelReply("Ready"), ModelReply(json.dumps(invalid)), ModelReply(json.dumps(corrected))])
    events = [
        event
        async for event in diagnostic_stream(Diagnostics(FakeRuntime(), model, Redactor()), "alice", "local", "Check")
    ]
    feedback = repair_feedback(model)
    assert feedback["error"] == {
        "code": "invalid_schema",
        "issues": [{"type": "bool_parsing", "loc": ["uncertain"]}],
    }
    assert feedback["evidence_ids"] == []
    assert "private-model-summary" not in json.dumps(feedback)
    assert "private-invalid-value" not in json.dumps(feedback)
    assert events[-1]["type"] == "turn.completed"


async def test_evidence_only_cause_gets_one_repair_before_becoming_a_public_answer() -> None:
    invalid = json.loads(proposal())
    invalid["cause"] = {"immediate": "e1", "evidence_ids": ["e1"]}
    corrected = json.loads(proposal())
    corrected["cause"] = {"immediate": "Worker exited during startup", "evidence_ids": ["e1"]}
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("inspect", "inspect_container", {"container_id": "worker"}),)),
            ModelReply("Ready"),
            ModelReply(json.dumps(invalid)),
            ModelReply(json.dumps(corrected)),
        ]
    )
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(FakeRuntime(), model, Redactor()),
            "alice",
            "local",
            "Inspect worker",
        )
    ]
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert len(model.requests) == 4
    assert answer["cause"]["immediate"] == "Worker exited during startup"
    assert events[-1]["type"] == "turn.completed"


async def test_action_schema_repair_supplies_null_constraints_without_echoing_the_rejected_reason() -> None:
    invalid = {
        "summary": "Database connection failed",
        "uncertain": True,
        "evidence_ids": ["e2"],
        "widgets": [
            {
                "widget_type": "log_anomalies",
                "evidence_ids": ["e2"],
                "action": None,
                "action_reason": "private-model-reason",
            }
        ],
    }
    corrected = {**invalid, "widgets": [{"widget_type": "log_anomalies", "evidence_ids": ["e2"]}]}
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("logs", "get_container_logs", {"container_id": "worker"}),)),
            ModelReply("Ready"),
            ModelReply(json.dumps(invalid)),
            ModelReply(json.dumps(corrected)),
        ]
    )
    events = [
        event
        async for event in diagnostic_stream(
            Diagnostics(FakeRuntime(), model, Redactor()),
            "alice",
            "local",
            "Inspect worker",
        )
    ]
    feedback = repair_feedback(model)
    assert feedback["widget_constraints"] == {
        "non_container_status": {"action": None, "action_reason": None},
        "no_action": {"action_reason": None},
    }
    assert "private-model-reason" not in json.dumps(feedback)
    assert events[-1]["type"] == "turn.completed"


@pytest.mark.parametrize(
    ("nested", "location"),
    [(False, ["<extra_field>"]), (True, ["widgets", 0, "<extra_field>"])],
)
async def test_schema_repair_hides_extra_field_names(nested: bool, location: list[str | int]) -> None:
    invalid = json.loads(proposal())
    target = invalid["widgets"][0] if nested else invalid
    target["private-model-key-secret"] = "private-model-value"
    corrected = '{"summary":"Insufficient evidence","uncertain":true,"evidence_ids":[],"widgets":[]}'
    model = ScriptedModel([ModelReply("Ready"), ModelReply(json.dumps(invalid)), ModelReply(corrected)])
    events = [
        event
        async for event in diagnostic_stream(Diagnostics(FakeRuntime(), model, Redactor()), "alice", "local", "Inspect")
    ]
    feedback = repair_feedback(model)
    assert feedback["error"] == {
        "code": "invalid_schema",
        "issues": [{"type": "extra_forbidden", "loc": location}],
    }
    assert "private-model-key-secret" not in json.dumps(feedback)
    assert "private-model-value" not in json.dumps(feedback)
    assert events[-1]["type"] == "turn.completed"


@pytest.mark.parametrize(
    ("tool", "arguments", "widget", "groups", "logs", "stacks"),
    [
        ("get_container_logs", {"container_id": "worker"}, "log_anomalies", [["e1", "e2"]], ["e2"], []),
        ("list_stacks", {}, "compose_stack", [], [], ["e1"]),
    ],
)
async def test_repair_preserves_available_log_and_stack_evidence(
    tool: str,
    arguments: dict[str, str],
    widget: str,
    groups: list[list[str]],
    logs: list[str],
    stacks: list[str],
) -> None:
    reference = "e2" if logs else "e1"
    corrected = {
        "summary": "Observed",
        "uncertain": True,
        "evidence_ids": [reference],
        "widgets": [{"widget_type": widget, "evidence_ids": [reference]}],
    }
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("c1", tool, arguments),)),
            ModelReply("Ready"),
            ModelReply(proposal("invented")),
            ModelReply(json.dumps(corrected)),
        ]
    )
    events = [
        event
        async for event in diagnostic_stream(Diagnostics(FakeRuntime(), model, Redactor()), "alice", "local", "Inspect")
    ]
    feedback = repair_feedback(model)
    assert feedback["container_evidence_groups"] == groups
    assert feedback["log_evidence_ids"] == logs
    assert feedback["stack_evidence_ids"] == stacks
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert answer["widgets"][0]["widget_type"] == widget
    assert answer["widgets"][0]["evidence_ids"] == [reference]
    assert events[-1]["type"] == "turn.completed"


async def test_model_cannot_switch_hosts_through_tool_arguments() -> None:
    model = ScriptedModel(
        [
            ModelReply(
                "",
                (ToolCall("c1", "inspect_container", {"container_id": "worker", "host": "production"}),),
            ),
            ModelReply("Ready"),
            ModelReply('{"summary":"Insufficient evidence","evidence_ids":[],"uncertain":true,"widgets":[]}'),
        ]
    )
    events = [
        event
        async for event in diagnostic_stream(Diagnostics(FakeRuntime(), model, Redactor()), "alice", "local", "Inspect")
    ]
    tool_result = next(
        message.content for messages, _ in model.requests for message in messages if message.role == "tool"
    )
    assert "invalid_tool_arguments" in tool_result
    assert events[-1]["type"] == "turn.completed"


async def test_exploration_and_repairs_share_the_model_budget() -> None:
    calls = [
        ToolCall("inventory", "list_containers", {}),
        ToolCall("inspect", "inspect_container", {"container_id": "worker"}),
        ToolCall("logs", "get_container_logs", {"container_id": "worker"}),
        ToolCall("stats", "get_container_stats", {"container_id": "worker"}),
    ]
    replies = [ModelReply("", (call,)) for call in calls]
    model = ScriptedModel([*replies, ModelReply("invalid"), ModelReply("invalid")])
    service = Diagnostics(FakeRuntime(), model, Redactor(), max_model_calls=6)
    events = [event async for event in diagnostic_stream(service, "alice", "local", "Inspect")]
    assert len(model.requests) == 6
    assert events[-1]["type"] == "turn.failed"


async def test_write_tool_injected_by_a_model_is_rejected() -> None:
    runtime = FakeRuntime()
    model = ScriptedModel(
        [
            ModelReply("", (ToolCall("bad", "restart_container", {"container_id": "worker"}),)),
            ModelReply("Ready"),
            ModelReply(
                json.dumps(
                    {
                        "summary": "Unknown cause",
                        "evidence_ids": [],
                        "uncertain": True,
                        "widgets": [],
                    }
                )
            ),
        ]
    )
    events = [
        event async for event in diagnostic_stream(Diagnostics(runtime, model, Redactor()), "alice", "local", "Inspect")
    ]
    assert not runtime.mutations
    assert events[-1]["type"] == "turn.completed"
    assert any(
        "unknown_tool" in message.content for rows, _ in model.requests for message in rows if message.role == "tool"
    )
