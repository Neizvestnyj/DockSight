import json

import httpx2
import pytest
from anthropic import AsyncAnthropic
from anthropic.types import ToolUseBlockParam
from pydantic import TypeAdapter

from docksight.adapters.outbound.models.anthropic import AnthropicModel
from docksight.application.ports.models import ModelLimits, ModelMessage, ToolCall, ToolSpec
from docksight.domain.errors import DockSightError, ErrorKind


async def test_anthropic_tool_results_use_native_message_blocks() -> None:
    requests: list[dict] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Validate the outgoing provider payload and return the next fixture response."""
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tool_1",
                        "name": "inspect_container",
                        "input": {"container_id": "abc", "optional": None},
                        "caller": None,
                    }
                ],
                "stop_reason": "tool_use",
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 4,
                    "cache_creation_input_tokens": 30,
                    "cache_read_input_tokens": 20,
                },
            },
        )

    async with AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(reply),
        ),
    ) as client:
        model = AnthropicModel(client, "claude-test")
        tool = ToolSpec(
            "inspect_container",
            "Inspect",
            {
                "type": "object",
                "properties": {
                    "container_id": {"type": "string"},
                    "optional": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                },
                "required": ["container_id", "optional"],
                "additionalProperties": False,
            },
        )
        result = await model.complete([ModelMessage("system", "Read only"), ModelMessage("user", "Inspect")], [tool])
        assert result.tool_calls[0].id == "tool_1"
        assert (result.input_tokens, result.output_tokens) == (10, 4)
        assert result.context is not None
        assert (result.context.scope, result.context.used_tokens) == ("total", 64)
        await model.complete(
            [
                ModelMessage("assistant", result.content, result.tool_calls, native=result.native),
                ModelMessage("tool", "{}", tool_call_id="tool_1", tool_name="inspect_container"),
            ],
            [tool],
        )
    assert requests[0]["system"] == "Read only"
    assert requests[1]["messages"][-1]["content"][0]["tool_use_id"] == "tool_1"
    replayed = requests[1]["messages"][0]["content"][0]
    TypeAdapter(ToolUseBlockParam).validate_python(replayed)
    assert replayed["input"]["optional"] is None


async def test_anthropic_replays_beta_compaction_and_reports_last_message_iteration() -> None:
    bodies: list[dict] = []
    beta_headers: list[str] = []
    compact = {"type": "compaction", "content": "private-provider-summary", "signature": "summary-signature"}
    thinking = {"type": "thinking", "thinking": "private-thinking", "signature": "thinking-signature"}
    call = {"type": "tool_use", "id": "tool_1", "name": "inspect", "input": {}}

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Capture beta controls and emit a compacted tool call with conflicting aggregate usage."""
        bodies.append(json.loads(request.content))
        beta_headers.append(request.headers.get("anthropic-beta", ""))
        return httpx2.Response(
            200,
            json={
                "content": [compact, thinking, call] if len(bodies) == 1 else [],
                "stop_reason": "tool_use" if len(bodies) == 1 else "end_turn",
                "usage": {
                    "input_tokens": 90_000,
                    "output_tokens": 900,
                    "iterations": [
                        {
                            "type": "compaction",
                            "input_tokens": 79_000,
                            "output_tokens": 500,
                            "cache_read_input_tokens": 0,
                            "cache_creation_input_tokens": 0,
                        },
                        {
                            "type": "message",
                            "input_tokens": 4_000,
                            "output_tokens": 10,
                            "cache_read_input_tokens": 100,
                            "cache_creation_input_tokens": 200,
                        },
                    ],
                },
            },
        )

    tool = ToolSpec("inspect", "Read", {"type": "object", "properties": {}})
    schema = {"type": "object", "properties": {"summary": {"type": "string"}}}
    system = ModelMessage("system", "Current instructions")
    async with AsyncAnthropic(
        api_key="test",
        base_url="https://api.anthropic.com/",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        model = AnthropicModel(client, "claude-sonnet-4-6")
        selected = ToolCall("selected", "inspect", {})
        first = await model.complete(
            [
                system,
                ModelMessage("user", "Inspect"),
                ModelMessage("assistant", tool_calls=(selected,)),
                ModelMessage("tool", "{}", tool_call_id=selected.id),
            ],
            (tool,),
        )
        edit = bodies[0]["context_management"]["edits"][0]
        assert edit["type"] == "compact_20260112"
        assert edit["trigger"]["value"] >= 50_000
        assert not edit.get("pause_after_compaction")
        assert first.context is not None and first.context.used_tokens == 4310
        assert bodies[0]["messages"][-2]["content"][0]["id"] == "selected"
        assert bodies[0]["messages"][-1]["content"][0]["tool_use_id"] == "selected"
        assert first.compaction == (compact,)
        await model.complete(
            [
                system,
                ModelMessage("assistant", native=first.native, tool_calls=first.tool_calls),
                ModelMessage("tool", '{"observation":"live"}', tool_call_id="tool_1", tool_name="inspect"),
                ModelMessage("user", "Return the final diagnosis"),
            ],
            schema=schema,
        )
    assert bodies[0]["tools"][0]["name"] == "inspect"
    assert beta_headers == ["compact-2026-01-12", "compact-2026-01-12"]
    final = bodies[1]
    assert final["system"] == "Current instructions"
    assert final["messages"][0]["content"] == [compact, thinking, call]
    assert final["messages"][1]["content"][0]["tool_use_id"] == "tool_1"
    assert final["output_config"]["format"]["schema"]["required"] == ["summary"]


@pytest.mark.parametrize("content", [None, "", "  ", 123, "usable summary"])
async def test_anthropic_requires_usable_compaction_and_ignores_aggregate_beta_usage(content: object) -> None:
    def reply(request: httpx2.Request) -> httpx2.Response:
        """Return compaction alongside aggregate usage without a final message iteration."""
        assert request.headers.get("anthropic-beta") == "compact-2026-01-12"
        return httpx2.Response(
            200,
            json={
                "stop_reason": "end_turn",
                "content": [{"type": "compaction", "content": content}, {"type": "text", "text": "Done"}],
                "usage": {
                    "input_tokens": 150_000,
                    "output_tokens": 60,
                    "iterations": [{"type": "compaction", "input_tokens": 100_000, "output_tokens": 20}],
                },
            },
        )

    async with AsyncAnthropic(
        api_key="test",
        base_url="https://api.anthropic.com/",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        answer = await AnthropicModel(client, "claude-sonnet-4-6").complete([ModelMessage("user", "Inspect")])
    assert bool(answer.compaction) == (content == "usable summary")
    assert len(answer.native) == (2 if answer.compaction else 1)
    assert answer.content == "Done"
    assert answer.context is not None and answer.context.used_tokens is None


@pytest.mark.parametrize(
    ("identity", "declared_window", "input_limit"),
    [("claude-sonnet-4-6", 50_001, 45_905), ("claude-fable-5-2", None, 995_904)],
)
async def test_anthropic_uses_managed_budget_if_native_replay_is_unavailable(
    identity: str, declared_window: int | None, input_limit: int
) -> None:
    def reply(request: httpx2.Request) -> httpx2.Response:
        """Verify the stable endpoint receives the bounded case rather than an unusable beta configuration."""
        assert not request.headers.get("anthropic-beta")
        assert "context_management" not in json.loads(request.content)
        return httpx2.Response(
            200, json={"stop_reason": "end_turn", "content": [], "usage": {"input_tokens": 8, "output_tokens": 2}}
        )

    limits = {identity: ModelLimits("total", declared_window)} if declared_window else {}
    async with AsyncAnthropic(
        api_key="test",
        base_url="https://api.anthropic.com/",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        model = AnthropicModel(client, identity, configured_limits=limits)
        assessment = await model.assess([ModelMessage("user", "Inspect")])
        assert assessment.input_limit == input_limit
        assert assessment.generate is not None
        response = await assessment.generate()
    assert response.context is not None and response.context.used_tokens == 10


@pytest.mark.parametrize(
    ("failure", "kind", "code"),
    [
        (None, ErrorKind.RATE_LIMIT, "provider_rate_limit"),
        (httpx2.ReadTimeout, ErrorKind.TIMEOUT, "provider_timeout"),
        (httpx2.ConnectError, ErrorKind.UNAVAILABLE, "provider_unavailable"),
    ],
)
async def test_provider_failures_are_reported_without_automatic_retries(
    failure: type[httpx2.RequestError] | None, kind: ErrorKind, code: str
) -> None:
    requests: list[str] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Validate the outgoing provider payload and return the next fixture response."""
        requests.append(str(request.url))
        if failure is not None:
            raise failure("private-sentinel", request=request)
        return httpx2.Response(
            429,
            json={
                "type": "error",
                "error": {"type": "rate_limit_error", "message": "private-sentinel"},
            },
        )

    async with AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(reply),
        ),
    ) as client:
        with pytest.raises(DockSightError) as error:
            await AnthropicModel(client, "claude-test").complete([ModelMessage("user", "Test")])
    assert len(requests) == 1
    assert (error.value.kind, error.value.code) == (kind, code)
    assert "private-sentinel" not in str(error.value)


@pytest.mark.parametrize(("reason", "code"), [("refusal", "model_refusal"), ("max_tokens", "model_truncated")])
async def test_incomplete_structured_messages_are_diagnosis_failures(reason: str, code: str) -> None:
    def reply(request: httpx2.Request) -> httpx2.Response:
        """Return a stopped response that contains text despite its unsuccessful stop reason."""
        output_format = json.loads(request.content)["output_config"]["format"]
        assert output_format["type"] == "json_schema"
        assert output_format["schema"]["required"] == ["summary"]
        return httpx2.Response(
            200,
            json={"stop_reason": reason, "content": [{"type": "text", "text": "private-sentinel"}]},
        )

    async with AsyncAnthropic(
        api_key="test", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply))
    ) as client:
        with pytest.raises(DockSightError) as caught:
            await AnthropicModel(client, "claude-test").complete(
                [ModelMessage("user", "Diagnose")],
                schema={"type": "object", "properties": {"summary": {"type": "string"}}},
            )
    assert caught.value.code == code
    assert "private-sentinel" not in caught.value.message
