import json

import httpx2
import pytest
from openai import AsyncOpenAI
from openai.types.responses import ResponseFunctionToolCallParam
from pydantic import TypeAdapter

from docksight.adapters.outbound.models.openai import OpenAIModel
from docksight.application.ports.models import ModelMessage, ToolCall, ToolSpec
from docksight.domain.errors import DockSightError, ErrorKind


async def test_responses_preserves_native_reasoning_and_call_ids() -> None:
    requests: list[dict] = []
    output = [
        {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque-state"},
        {
            "type": "function_call",
            "id": "fc_1",
            "call_id": "call_1",
            "name": "inspect_container",
            "arguments": '{"container_id":"abc"}',
            "status": "completed",
            "async": False,
            "namespace": None,
        },
    ]

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Validate the outgoing provider payload and return the next fixture response."""
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "resp_1",
                "object": "response",
                "created_at": 1,
                "model": "gpt-test",
                "status": "completed",
                "output": output,
                "usage": {
                    "input_tokens": 9,
                    "input_tokens_details": {"cached_tokens": 6},
                    "output_tokens": 3,
                    "output_tokens_details": {"reasoning_tokens": 2},
                    "total_tokens": 12,
                },
            },
        )

    async with AsyncOpenAI(
        api_key="test",
        max_retries=0,
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(reply),
        ),
    ) as client:
        model = OpenAIModel(client, "gpt-test")
        tool = ToolSpec(
            "inspect_container",
            "Inspect",
            {
                "type": "object",
                "properties": {"container_id": {"type": "string"}},
                "required": ["container_id"],
                "additionalProperties": False,
            },
        )
        result = await model.complete([ModelMessage("user", "Inspect")], [tool])
        assert result.tool_calls[0].id == "call_1"
        assert result.tool_calls[0].arguments == {"container_id": "abc"}
        assert result.context is not None
        assert (result.context.scope, result.context.used_tokens) == ("total", 12)
        await model.complete(
            [
                ModelMessage("user", "Inspect"),
                ModelMessage("assistant", result.content, result.tool_calls, native=result.native),
                ModelMessage("tool", "{}", tool_call_id="call_1", tool_name="inspect_container"),
            ],
            [tool],
        )
    assert requests[0]["store"] is False
    assert requests[1]["input"][1]["encrypted_content"] == "opaque-state"
    assert requests[1]["input"][-1]["call_id"] == "call_1"
    replayed = next(item for item in requests[1]["input"] if item.get("type") == "function_call")
    TypeAdapter(ResponseFunctionToolCallParam).validate_python(replayed)
    assert "async_" not in replayed
    assert replayed["async"] is False


async def test_responses_stateless_compaction_replays_tool_pairs_and_current_controls() -> None:
    bodies: list[dict] = []
    compact = {"type": "compaction", "id": "cmp_1", "encrypted_content": "opaque-compaction"}
    update = {"type": "configuration_update", "id": "cu_1", "text": {"format": {"type": "text"}}}
    call = {
        "type": "function_call",
        "id": "fc_1",
        "call_id": "call_1",
        "name": "inspect",
        "arguments": "{}",
        "status": "completed",
    }

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Capture the serialized request and return a compacted response on the first call."""
        bodies.append(json.loads(request.content))
        output = [compact, update, call] if len(bodies) == 1 else []
        return httpx2.Response(200, json={"status": "completed", "output": output})

    tool = ToolSpec("inspect", "Read", {"type": "object", "properties": {}})
    schema = {"type": "object", "properties": {"summary": {"type": "string"}}}
    system = ModelMessage("system", "Current instructions")
    async with AsyncOpenAI(
        api_key="test",
        base_url="https://api.openai.com/v1/",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        model = OpenAIModel(client, "gpt-5.4")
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
        assert bodies[0]["context_management"][0]["type"] == "compaction"
        assert bodies[0]["input"][-2]["call_id"] == bodies[0]["input"][-1]["call_id"] == "selected"
        assert first.compaction == (compact, update)
        await model.complete(
            [
                system,
                ModelMessage("assistant", native=first.native, tool_calls=first.tool_calls),
                ModelMessage("tool", '{"observation":"live"}', tool_call_id="call_1", tool_name="inspect"),
                ModelMessage("user", "Return the final diagnosis"),
            ],
            schema=schema,
        )
    assert bodies[0]["tools"][0]["name"] == "inspect"
    final = bodies[1]
    assert final["store"] is False
    assert "previous_response_id" not in final
    assert final["instructions"] == "Current instructions"
    assert [item.get("type") for item in final["input"][:4]] == [
        "compaction",
        "configuration_update",
        "function_call",
        "function_call_output",
    ]
    assert final["input"][:2] == [compact, update]
    assert final["input"][2]["call_id"] == final["input"][3]["call_id"]
    assert final["text"]["format"]["schema"]["required"] == ["summary"]
    assert final["input"][-2] == {"type": "configuration_update", "text": final["text"]}


@pytest.mark.parametrize("bad_payload", [None, "", "  ", 123])
async def test_responses_discards_unusable_compaction_without_using_aggregate_occupancy(bad_payload: object) -> None:
    def reply(request: httpx2.Request) -> httpx2.Response:
        """Supply malformed compaction alongside otherwise usable generation."""
        assert json.loads(request.content)["store"] is False
        return httpx2.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {"type": "compaction", "id": "cmp_1", "encrypted_content": bad_payload},
                    {"type": "message", "content": [{"type": "output_text", "text": "Done"}]},
                ],
                "usage": {"input_tokens": 200_000, "output_tokens": 300, "total_tokens": 200_300},
            },
        )

    async with AsyncOpenAI(
        api_key="test",
        base_url="https://api.openai.com/v1/",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        answer = await OpenAIModel(client, "gpt-5.4").complete([ModelMessage("user", "Inspect")])
    assert answer.content == "Done"
    assert not answer.compaction
    assert all(item["type"] != "compaction" for item in answer.native)
    assert answer.context is not None and answer.context.used_tokens is None


@pytest.mark.parametrize(
    ("failure", "code", "kind"),
    [
        ("incomplete", "model_incomplete", ErrorKind.DEPENDENCY),
        ("refusal", "model_refusal", ErrorKind.VALIDATION),
        ("authorization", "provider_authentication", ErrorKind.DEPENDENCY),
        ("timeout", "provider_timeout", ErrorKind.TIMEOUT),
        ("disconnected", "provider_unavailable", ErrorKind.UNAVAILABLE),
        ("malformed_tool", "invalid_model_response", ErrorKind.DEPENDENCY),
    ],
)
async def test_responses_reject_unusable_diagnoses_without_retries(failure: str, code: str, kind: ErrorKind) -> None:
    requests: list[httpx2.Request] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Exercise the provider SDK's real HTTP and response decoding paths."""
        requests.append(request)
        if failure == "authorization":
            return httpx2.Response(401, json={"error": {"message": "private-sentinel"}})
        if failure == "timeout":
            raise httpx2.ReadTimeout("private-sentinel", request=request)
        if failure == "disconnected":
            raise httpx2.ConnectError("private-sentinel", request=request)
        output = (
            [{"type": "message", "content": [{"type": "refusal", "refusal": "private-sentinel"}]}]
            if failure == "refusal"
            else [{"type": "function_call", "call_id": "call_1", "name": "inspect", "arguments": "private-sentinel"}]
        )
        return httpx2.Response(
            200,
            json={"status": "incomplete" if failure == "incomplete" else "completed", "output": output},
        )

    async with AsyncOpenAI(
        api_key="test", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply))
    ) as client:
        with pytest.raises(DockSightError) as caught:
            await OpenAIModel(client, "gpt-test").complete([ModelMessage("user", "Diagnose")])
    assert (caught.value.code, caught.value.kind) == (code, kind)
    assert "private-sentinel" not in caught.value.message
    assert len(requests) == 1
