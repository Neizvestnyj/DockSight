import json

import httpx
import httpx2
import pytest
from openai import AsyncOpenAI

from docksight.adapters.outbound.models import catalog
from docksight.adapters.outbound.models.compatible import GEMINI_OPENAI_BASE_URL, CompatibleModel
from docksight.application.ports import models
from docksight.application.ports.models import ModelMessage, ToolCall, ToolSpec
from docksight.domain.errors import DockSightError, ErrorKind


async def test_gemini_preflight_caches_separate_limits_and_counts_forced_schema() -> None:
    metadata_requests: list[str] = []

    def metadata_reply(request: httpx.Request) -> httpx.Response:
        """Return official-model metadata for this exact model."""
        metadata_requests.append(request.url.path)
        return httpx.Response(200, json={"inputTokenLimit": 16384, "outputTokenLimit": 1024})

    generation = AsyncOpenAI(api_key="test", base_url=GEMINI_OPENAI_BASE_URL, max_retries=0)
    async with (
        generation,
        httpx.AsyncClient(
            transport=httpx.MockTransport(metadata_reply), base_url="https://generativelanguage.googleapis.com/v1beta/"
        ) as metadata,
    ):
        model = CompatibleModel(
            generation, "gemini-test", structured_output="tool", metadata_limits=catalog.GeminiModelLimits(metadata)
        )
        messages = [ModelMessage("user", "Inspect")]
        baseline = await model.assess(messages)
        schema = {"type": "object", "description": "Collected evidence description. " * 150}
        final = await model.assess(messages, schema=schema)
    assert metadata_requests == ["/v1beta/models/gemini-test"]
    assert final.input_limit == 16384 and final.output_limit == 1024
    assert final.limits.scope == "input"
    assert final.input_tokens > baseline.input_tokens + 1200


@pytest.mark.parametrize("known", [False, True])
async def test_custom_preflight_uses_only_the_selected_models_configured_limit(known: bool) -> None:
    async with AsyncOpenAI(api_key="test", base_url="http://proxy.test/v1/", max_retries=0) as client:
        model = CompatibleModel(
            client,
            "selected" if known else "unlisted",
            configured_limits={"selected": models.ModelLimits("total", 8192)},
        )
        budget = await model.assess([ModelMessage("user", "Inspect")])
    assert budget.fits
    assert budget.input_limit == (4096 if known else None)


async def test_official_gemini_uses_declared_limit_before_unavailable_metadata() -> None:
    metadata_paths: list[str] = []
    caps: list[int] = []

    def metadata_reply(request: httpx.Request) -> httpx.Response:
        """Return a forbidden response if the adapter looks up declared model limits."""
        metadata_paths.append(request.url.path)
        return httpx.Response(403)

    def generate(request: httpx2.Request) -> httpx2.Response:
        """Record the exact generation cap and return an ordinary completed diagnosis."""
        caps.append(json.loads(request.content)["max_tokens"])
        return httpx2.Response(
            200,
            json={
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Ready"}}]
            },
        )

    async with (
        AsyncOpenAI(
            api_key="test",
            base_url=GEMINI_OPENAI_BASE_URL,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(generate)),
        ) as generation,
        httpx.AsyncClient(
            transport=httpx.MockTransport(metadata_reply),
            base_url=catalog.GEMINI_METADATA_BASE_URL,
        ) as metadata,
    ):
        model = CompatibleModel(
            generation,
            "selected",
            configured_limits={"selected": models.ModelLimits("input", 8192, 1024)},
            metadata_limits=catalog.GeminiModelLimits(metadata),
        )
        assessment = await model.assess([ModelMessage("user", "Inspect")])
        assert (assessment.input_limit, assessment.output_limit) == (8192, 1024)
        assert assessment.generate is not None
        await assessment.generate()
    assert metadata_paths == []
    assert caps == [1024]


async def test_compatible_preflight_uses_same_generation_cap_after_limit_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generations: list[dict] = []

    def generate(request: httpx2.Request) -> httpx2.Response:
        """Record the outgoing completion cap after the metadata cache expires."""
        generations.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "chatcmpl_1",
                "object": "chat.completion",
                "created": 1,
                "model": "selected",
                "choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Ready"}}
                ],
            },
        )

    def metadata(_: httpx.Request) -> httpx.Response:
        """Expose a different output limit each time an expired entry is fetched."""
        return httpx.Response(200, json={"inputTokenLimit": 16384, "outputTokenLimit": limit})

    moment, limit = 0.0, 1024
    monkeypatch.setattr(catalog, "time", type("Clock", (), {"monotonic": staticmethod(lambda: moment)}))
    async with (
        AsyncOpenAI(
            api_key="test",
            base_url=GEMINI_OPENAI_BASE_URL,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(generate)),
        ) as generation,
        httpx.AsyncClient(
            transport=httpx.MockTransport(metadata),
            base_url=catalog.GEMINI_METADATA_BASE_URL,
        ) as metadata_client,
    ):
        model = CompatibleModel(generation, "selected", metadata_limits=catalog.GeminiModelLimits(metadata_client))
        messages = [ModelMessage("user", "Inspect")]
        old = await model.assess(messages)
        moment, limit = 7200, 2048
        updated = await model.assess(messages)
        assert old.generate is not None and updated.generate is not None
        await old.generate()
        await updated.generate()
    assert [row["max_tokens"] for row in generations] == [1024, 2048]


async def test_gemini_retired_model_error_is_safe_and_distinct_from_unsupported_requests() -> None:
    """Handle Google's observed array-shaped 404 without returning its model advice or private details."""
    upstream = [
        {
            "error": {
                "code": 404,
                "message": (
                    "This model models/gemini-2.5-flash-lite is no longer available to new users. "
                    "Please update your code to use models/gemini-3.5-flash-lite "
                    "for the latest features and improvements. "
                    "We recommend you to use the Interactions API (https://ai.google.dev/gemini-api/docs/get-started)."
                ),
                "status": "NOT_FOUND",
                "details": [{"api_key": "private-provider-key", "request": "private-prompt"}],
            }
        }
    ]
    async with AsyncOpenAI(
        api_key="private-provider-key",
        max_retries=0,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(404, json=upstream))),
    ) as client:
        with pytest.raises(DockSightError) as caught:
            await CompatibleModel(client, "gemini-2.5-flash-lite", require_tool_signatures=True).complete(
                [ModelMessage("user", "private-prompt")]
            )
    error = caught.value
    assert error.code == "model_unavailable"
    assert error.kind == ErrorKind.VALIDATION
    assert "Check the model name and your access" in error.message
    assert all(
        value not in str(error) for value in ("private-provider-key", "private-prompt", "gemini-3.5", "Interactions")
    )


async def test_gemini_tool_signature_survives_tool_result_and_structured_output() -> None:
    """Replay opaque signatures in place so a second Gemini request can consume tool evidence."""
    payloads: list[dict] = []
    signed_call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "list_containers", "arguments": "{}"},
        "extra_content": {"google": {"thought_signature": "opaque-signature"}},
    }

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Return a signed tool call followed by a JSON diagnosis."""
        payloads.append(json.loads(request.content))
        message = (
            {"role": "assistant", "content": None, "tool_calls": [signed_call]}
            if len(payloads) == 1
            else {"role": "assistant", "content": '{"summary":"OK"}'}
        )
        return httpx2.Response(
            200,
            json={
                "id": "chatcmpl_1",
                "object": "chat.completion",
                "created": 1,
                "model": "gemini-2.5-flash-lite",
                "choices": [
                    {"index": 0, "finish_reason": "tool_calls" if len(payloads) == 1 else "stop", "message": message}
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            },
        )

    async with AsyncOpenAI(
        api_key="test",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        model = CompatibleModel(client, "gemini-2.5-flash-lite", require_tool_signatures=True)
        messages = [ModelMessage("user", "Inspect containers")]
        first = await model.complete(messages, [ToolSpec("list_containers", "List containers", {"type": "object"})])
        assert first.tool_calls[0].name == "list_containers"
        messages.extend(
            [
                ModelMessage("assistant", first.content, first.tool_calls, native=first.native),
                ModelMessage("tool", '{"containers":[]}', tool_call_id="call_1", tool_name="list_containers"),
            ]
        )
        final = await model.complete(messages, schema={"type": "object", "properties": {"summary": {"type": "string"}}})
    assert payloads[1]["messages"][1]["tool_calls"] == [signed_call]
    assert payloads[1]["messages"][2]["tool_call_id"] == "call_1"
    assert payloads[1]["response_format"]["type"] == "json_schema"
    assert final.content == '{"summary":"OK"}'
    assert (final.input_tokens, final.output_tokens) == (12, 4)
    assert final.context is not None
    assert (final.context.scope, final.context.used_tokens, final.context.window_tokens) == ("input", 12, None)


async def test_compatible_proxy_preserves_counters_without_claiming_occupancy() -> None:
    payload = {
        "id": "chatcmpl_1",
        "object": "chat.completion",
        "created": 1,
        "model": "gemini-2.5-flash-lite",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Ready"}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 20},
    }
    async with AsyncOpenAI(
        api_key="test",
        base_url="https://generativelanguage.googleapis.com.proxy.test/v1beta/openai/",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json=payload))),
    ) as client:
        model = CompatibleModel(client, "gemini-2.5-flash-lite", require_tool_signatures=True)
        result = await model.complete([ModelMessage("user", "Inspect containers")])
    assert (result.input_tokens, result.output_tokens) == (12, 4)
    assert result.context is None


async def test_gemini_marks_server_precollected_tools_without_model_signatures() -> None:
    """Allow the application's deterministic Docker reads in the current Gemini turn."""
    payloads: list[dict] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Capture a request with server-created evidence and return a completed answer."""
        payloads.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "chatcmpl_1",
                "object": "chat.completion",
                "created": 1,
                "model": "gemini-3.5-flash-lite",
                "choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Ready"}}
                ],
            },
        )

    async with AsyncOpenAI(
        api_key="test",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        await CompatibleModel(client, "gemini-3.5-flash-lite", require_tool_signatures=True).complete(
            [
                ModelMessage("user", "Inspect containers"),
                ModelMessage("assistant", tool_calls=(ToolCall("seed_1", "list_containers", {}),)),
                ModelMessage("tool", '{"containers":[]}', tool_call_id="seed_1", tool_name="list_containers"),
            ]
        )
    call = payloads[0]["messages"][1]["tool_calls"][0]
    assert call["extra_content"]["google"]["thought_signature"] == "skip_thought_signature_validator"


async def test_compatible_endpoint_can_return_schema_through_a_forced_tool() -> None:
    requests: list[dict] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        """Validate the outgoing provider payload and return the next fixture response."""
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "chatcmpl_1",
                "object": "chat.completion",
                "created": 1,
                "model": "custom",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "submit_diagnosis",
                                        "arguments": '{"summary":"OK"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5},
            },
        )

    async with AsyncOpenAI(
        api_key="test",
        base_url="http://custom/v1",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    ) as client:
        result = await CompatibleModel(client, "custom", structured_output="tool").complete(
            [ModelMessage("user", "Respond")],
            schema={"type": "object", "properties": {"summary": {"type": "string"}}},
        )
    assert json.loads(result.content) == {"summary": "OK"}
    assert not result.tool_calls
    assert requests[0]["tool_choice"]["function"]["name"] == "submit_diagnosis"


@pytest.mark.parametrize(
    ("reason", "refusal", "code"),
    [
        ("length", None, "model_incomplete"),
        ("content_filter", None, "model_incomplete"),
        ("stop", "private-sentinel", "model_refusal"),
        ("stop", None, "invalid_model_response"),
    ],
)
async def test_forced_diagnosis_requires_a_complete_submission(reason: str, refusal: str | None, code: str) -> None:
    response = {
        "choices": [
            {
                "finish_reason": reason,
                "message": {"role": "assistant", "content": '{"summary":"partial"}', "refusal": refusal},
            }
        ]
    }
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json=response)))
    async with AsyncOpenAI(api_key="test", max_retries=0, http_client=http) as client:
        with pytest.raises(DockSightError) as caught:
            await CompatibleModel(client, "custom", structured_output="tool").complete(
                [ModelMessage("user", "Respond")], schema={"type": "object"}
            )
    assert caught.value.code == code
    assert "private-sentinel" not in caught.value.message


async def test_empty_compatible_response_is_rejected_as_invalid_provider_data() -> None:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json={"choices": []})))
    async with AsyncOpenAI(api_key="test", max_retries=0, http_client=http) as client:
        with pytest.raises(DockSightError) as caught:
            await CompatibleModel(client, "custom").complete([ModelMessage("user", "Diagnose")])
    assert (caught.value.code, caught.value.kind) == ("invalid_model_response", ErrorKind.DEPENDENCY)
