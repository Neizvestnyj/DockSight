import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from typing import Final, cast

from openai import APIStatusError, APITimeoutError, AsyncOpenAI, OpenAIError
from openai.types.responses import Response, ResponseInputParam, ResponseTextConfigParam, ToolParam
from openai.types.responses.response_create_params import ResponseCreateParamsNonStreaming

from docksight.adapters.outbound.models.common import (
    cloud_output_limit,
    native_threshold,
    parse_object,
    provider_error,
    strict_schema,
)
from docksight.application.diagnostics.context_budget import assess_input
from docksight.application.ports.models import (
    InputAssessment,
    ModelContext,
    ModelLimits,
    ModelMessage,
    ModelReply,
    ToolCall,
    ToolSpec,
)
from docksight.domain.diagnostics import JsonObject
from docksight.domain.errors import DockSightError, ErrorKind

_OFFICIAL_ENDPOINT: Final = "https://api.openai.com/v1"
_LARGE_WINDOW: Final = ModelLimits("total", 1_050_000, 128_000)
_MINI_WINDOW: Final = ModelLimits("total", 400_000, 128_000)
_NATIVE_LIMITS: Final = {
    "gpt-6.2-astra": _LARGE_WINDOW,
    "gpt-6.2-sol": _LARGE_WINDOW,
    "gpt-6.1-terra": _LARGE_WINDOW,
    "gpt-5.4": _LARGE_WINDOW,
    "gpt-5.4-2026-03-05": _LARGE_WINDOW,
    "gpt-5.4-mini": _MINI_WINDOW,
    "gpt-5.4-mini-2026-03-17": _MINI_WINDOW,
    "gpt-5.2-codex": _MINI_WINDOW,
}


def _messages(messages: Sequence[ModelMessage]) -> list[JsonObject]:
    """Encode tool results and replay native Responses items without losing reasoning."""
    return [item for message in messages for item in _message_items(message)]


def _message_items(message: ModelMessage) -> Sequence[JsonObject]:
    """Encode provider state, including trusted tool calls originated by DockSight."""
    if message.native:
        return message.native
    if message.tool_calls:
        return [
            {
                "type": "function_call",
                "call_id": call.id,
                "name": call.name,
                "arguments": json.dumps(call.arguments),
            }
            for call in message.tool_calls
        ]
    if message.role == "tool":
        return [{"type": "function_call_output", "call_id": message.tool_call_id, "output": message.content}]
    return [{"role": message.role, "content": message.content}]


def _usable_compaction(item: JsonObject) -> bool:
    """Accept only an identified opaque block the Responses API can replay."""
    identity, encrypted = item.get("id"), item.get("encrypted_content")
    return (
        isinstance(identity, str) and bool(identity.strip()) and isinstance(encrypted, str) and bool(encrypted.strip())
    )


def _replay(response: Response, enabled: bool) -> tuple[tuple[JsonObject, ...], tuple[JsonObject, ...], bool]:
    """Keep usable native items and isolate continuation state from generated prose."""
    native: list[JsonObject] = []
    retained: list[JsonObject] = []
    attempted = False
    for item in response.output:
        block = parse_object(item.model_dump(mode="json", by_alias=True, exclude_none=True, warnings=False))
        kind = block.get("type")
        if kind == "compaction":
            attempted = True
            if not enabled or not _usable_compaction(block):
                continue
            retained = [block]
        elif kind == "configuration_update" and retained:
            retained.append(block)
        native.append(block)
    return tuple(native), tuple(retained), attempted


def _reply(response: Response, limits: ModelLimits, enabled: bool) -> ModelReply:
    """Reject incomplete or refused output and preserve replayable native items."""
    if response.status != "completed":
        raise DockSightError("model_incomplete", "Model response did not complete", ErrorKind.DEPENDENCY)
    calls: list[ToolCall] = []
    for item in response.output:
        if item.type == "function_call":
            calls.append(ToolCall(item.call_id, item.name, parse_object(item.arguments)))
        if item.type == "message" and any(block.type == "refusal" for block in item.content):
            raise DockSightError("model_refusal", "Model declined this request", ErrorKind.VALIDATION)
    input_tokens = response.usage.input_tokens if response.usage else None
    output_tokens = response.usage.output_tokens if response.usage else None
    native, compacted, attempted = _replay(response, enabled)
    context = (
        ModelContext(limits.scope, window_tokens=limits.window_tokens)
        if attempted
        else _context(limits, input_tokens, output_tokens)
    )
    return ModelReply(
        response.output_text,
        tuple(calls),
        native,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        context=context,
        compaction=compacted,
    )


def _context(limits: ModelLimits, input_tokens: int | None, output_tokens: int | None) -> ModelContext:
    """Report usable occupancy in the declared scope for a non-compacting request."""
    if limits.scope == "input":
        return ModelContext("input", input_tokens, limits.window_tokens)
    return ModelContext.shared_window(input_tokens, output_tokens, window_tokens=limits.window_tokens)


def _format(schema: JsonObject | None) -> JsonObject:
    """Return the strict format for final and repair responses."""
    if schema is None:
        return {}
    return {
        "format": {
            "type": "json_schema",
            "name": "docksight_response",
            "schema": strict_schema(schema),
            "strict": True,
        }
    }


def _apply_format(items: list[JsonObject], text: JsonObject) -> None:
    """Override replayed format updates before the final input without editing native items."""
    if any(item.get("type") == "configuration_update" for item in items):
        position = len(items) - int(items[-1].get("role") == "user")
        items.insert(position, {"type": "configuration_update", "text": text or {"format": {"type": "text"}}})


class OpenAIModel:
    """Implement the model port with native Responses and preserved reasoning items."""

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        max_tokens: int = 4096,
        configured_limits: Mapping[str, ModelLimits] | None = None,
    ) -> None:
        """Bind the client and the limits declared for its effective endpoint."""
        self.client = client
        self.model = model
        self.max_tokens = max_tokens
        self._limits = dict(configured_limits or {})

    async def complete(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> ModelReply:
        """Request a native Responses reply without storage or automatic retries."""
        limits, body = self._payload(messages, tools, schema)
        return await self._send(body, limits)

    async def assess(
        self, messages: Sequence[ModelMessage], tools: Sequence[ToolSpec] = (), schema: JsonObject | None = None
    ) -> InputAssessment:
        """Budget the exact Responses payload without a provider request."""
        limits, body = self._payload(messages, tools, schema)
        measured = assess_input(body, limits, cloud_output_limit(limits, self.max_tokens))
        return replace(measured, generate=partial(self._send, body, limits))

    def _payload(
        self, messages: Sequence[ModelMessage], tools: Sequence[ToolSpec], schema: JsonObject | None
    ) -> tuple[ModelLimits, ResponseCreateParamsNonStreaming]:
        """Encode instructions, tools, schema, and the selected model's eligible compaction settings."""
        official = str(self.client.base_url).rstrip("/") == _OFFICIAL_ENDPOINT
        supported = _NATIVE_LIMITS.get(self.model) if official else None
        limits = self._limits.get(self.model, supported or ModelLimits("total"))
        maximum = cloud_output_limit(limits, self.max_tokens)
        threshold = native_threshold(limits, maximum, 1_000, 200_000) if supported else None
        return limits, self._controls(messages, tools, schema, maximum, threshold)

    def _controls(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec],
        schema: JsonObject | None,
        maximum: int,
        threshold: int | None,
    ) -> ResponseCreateParamsNonStreaming:
        """Build a stateless request and reapply the current instructions, tools, and format."""
        functions: list[JsonObject] = [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": strict_schema(tool.parameters),
                "strict": True,
            }
            for tool in tools
        ]
        text = _format(schema)
        body: ResponseCreateParamsNonStreaming = {
            "model": self.model,
            "tools": cast(list[ToolParam], functions),
            "text": cast(ResponseTextConfigParam, text),
            "store": False,
            "include": ["reasoning.encrypted_content"],
            "max_output_tokens": maximum,
            "stream": False,
        }
        if threshold is not None:
            body["context_management"] = [{"type": "compaction", "compact_threshold": threshold}]
            body["instructions"] = "\n".join(message.content for message in messages if message.role == "system")
            messages = tuple(message for message in messages if message.role != "system")
        items = _messages(messages)
        if threshold is not None:
            _apply_format(items, text)
        body["input"] = cast(ResponseInputParam, items)
        return body

    async def _send(self, body: ResponseCreateParamsNonStreaming, limits: ModelLimits) -> ModelReply:
        """Send the assessed request and translate typed SDK failures."""
        try:
            response = await self.client.responses.create(**body)
            return _reply(response, limits, "context_management" in body)
        except APIStatusError as exc:
            raise provider_error(exc.status_code) from exc
        except APITimeoutError as exc:
            raise DockSightError("provider_timeout", "Model provider timed out", ErrorKind.TIMEOUT) from exc
        except OpenAIError as exc:
            raise DockSightError(
                "provider_unavailable", "Model provider is unavailable", ErrorKind.UNAVAILABLE
            ) from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise DockSightError(
                "invalid_model_response", "Model provider returned an invalid response", ErrorKind.DEPENDENCY
            ) from exc
