from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from typing import Any, Final, cast

from anthropic import AnthropicError, APIStatusError, APITimeoutError, AsyncAnthropic
from anthropic.types import Message
from anthropic.types.beta import BetaMessage
from anthropic.types.beta.message_create_params import MessageCreateParamsNonStreaming as BetaCreateParams
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming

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

_OFFICIAL_ENDPOINT: Final = "https://api.anthropic.com"
_KNOWN_MODELS: Final = frozenset(
    {
        "claude-fable-5",
        "claude-fable-5-1",
        "claude-fable-5-2",
        "claude-mythos-5",
        "claude-mythos-5-1",
        "claude-mythos-5-2",
        "claude-mythos-preview",
        "claude-opus-4-6",
        "claude-opus-4-7",
        "claude-opus-4-8",
        "claude-opus-5",
        "claude-opus-5-5",
        "claude-sonnet-4-6",
        "claude-sonnet-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
    }
)
_PRESERVED_THINKING_MODELS: Final = frozenset(
    {
        "claude-fable-5-1",
        "claude-fable-5-2",
        "claude-mythos-5-1",
        "claude-mythos-5-2",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
    }
)
_NATIVE_LIMITS: Final = ModelLimits("total", 1_000_000, 128_000)


def _messages(messages: Sequence[ModelMessage]) -> list[dict[str, Any]]:
    """Encode tool results and preserve native thinking and tool-use blocks."""
    rows: list[dict[str, Any]] = []
    tool_results: list[dict[str, str | None]] | None = None
    for message in messages:
        if message.role == "system":
            continue
        if message.role == "tool":
            tool_results = _append_tool_result(rows, tool_results, message)
            continue
        tool_results = None
        rows.append({"role": message.role, "content": _message_content(message)})
    return rows


def _append_tool_result(
    rows: list[dict[str, Any]], results: list[dict[str, str | None]] | None, message: ModelMessage
) -> list[dict[str, str | None]]:
    """Put all results for consecutive assistant tool uses in the same user message."""
    if results is None:
        results = []
        rows.append({"role": "user", "content": results})
    results.append({"type": "tool_result", "tool_use_id": message.tool_call_id, "content": message.content})
    return results


def _message_content(message: ModelMessage) -> str | list[JsonObject]:
    """Preserve Anthropic blocks and encode trusted tool calls originated by DockSight."""
    if message.native:
        return list(message.native)
    if message.tool_calls:
        return [
            {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
            for call in message.tool_calls
        ]
    return message.content


def _replay(response: Message | BetaMessage) -> tuple[tuple[JsonObject, ...], tuple[JsonObject, ...]]:
    """Ignore no-op compaction blocks and keep the latest usable summary verbatim."""
    native: list[JsonObject] = []
    compacted: tuple[JsonObject, ...] = ()
    for item in response.content:
        block = parse_object(item.model_dump(mode="json", by_alias=True, exclude_none=True, warnings=False))
        if item.type == "compaction":
            content = block.get("content")
            if not isinstance(response, BetaMessage) or not isinstance(content, str) or not content.strip():
                continue
            compacted = (block,)
        native.append(block)
    return tuple(native), compacted


def _context(response: Message | BetaMessage, limits: ModelLimits) -> ModelContext:
    """Measure the effective last sampling iteration, including cache reads and writes."""
    usage = response.usage
    if isinstance(response, BetaMessage):
        iterations = response.usage.iterations
        if not iterations or iterations[-1].type != "message":
            return ModelContext(limits.scope, window_tokens=limits.window_tokens)
        usage = iterations[-1]
    cached = (getattr(usage, "cache_read_input_tokens", None) or 0) + (
        getattr(usage, "cache_creation_input_tokens", None) or 0
    )
    context_input = usage.input_tokens + cached
    if limits.scope == "input":
        return ModelContext("input", context_input, limits.window_tokens)
    return ModelContext.shared_window(context_input, usage.output_tokens, window_tokens=limits.window_tokens)


def _reply(response: Message | BetaMessage, limits: ModelLimits) -> ModelReply:
    """Validate stop reasons and retain native blocks for the next Messages request."""
    if response.stop_reason == "refusal":
        raise DockSightError("model_refusal", "Model declined this request", ErrorKind.VALIDATION)
    if response.stop_reason == "max_tokens":
        raise DockSightError("model_truncated", "Model output exceeded its token limit", ErrorKind.DEPENDENCY)
    usage = response.usage
    native, compacted = _replay(response)
    return ModelReply(
        "".join(block.text for block in response.content if block.type == "text"),
        tuple(
            ToolCall(block.id, block.name, parse_object(block.input))
            for block in response.content
            if block.type == "tool_use"
        ),
        native,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        context=_context(response, limits),
        compaction=compacted,
    )


class AnthropicModel:
    """Implement the model port with native Anthropic Messages and structured output."""

    def __init__(
        self,
        client: AsyncAnthropic,
        model: str,
        max_tokens: int = 4096,
        configured_limits: Mapping[str, ModelLimits] | None = None,
    ) -> None:
        """Bind the Messages client and limits declared for its effective endpoint."""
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
        """Request a native Messages reply and translate provider failures safely."""
        limits, body = self._payload(messages, tools, schema)
        return await self._send(body, limits)

    async def assess(
        self, messages: Sequence[ModelMessage], tools: Sequence[ToolSpec] = (), schema: JsonObject | None = None
    ) -> InputAssessment:
        """Budget the encoded Messages payload without contacting the provider."""
        limits, body = self._payload(messages, tools, schema)
        measured = assess_input(body, limits, cloud_output_limit(limits, self.max_tokens))
        return replace(measured, generate=partial(self._send, body, limits))

    def _payload(
        self, messages: Sequence[ModelMessage], tools: Sequence[ToolSpec], schema: JsonObject | None
    ) -> tuple[ModelLimits, dict[str, Any]]:
        """Encode the full native request and decide whether to enable threshold compaction."""
        official = str(self.client.base_url).rstrip("/") == _OFFICIAL_ENDPOINT
        known = official and self.model in _KNOWN_MODELS
        supported = known and self.model not in _PRESERVED_THINKING_MODELS
        limits = self._limits.get(self.model, _NATIVE_LIMITS if known else ModelLimits("total"))
        maximum = cloud_output_limit(limits, self.max_tokens)
        threshold = native_threshold(limits, maximum, 50_000, 150_000) if supported else None
        functions: list[dict[str, Any]] = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": strict_schema(tool.parameters),
                "strict": True,
            }
            for tool in tools
        ]
        output: dict[str, Any] = {}
        if schema is not None:
            output["format"] = {"type": "json_schema", "schema": strict_schema(schema)}
        body: dict[str, Any] = {
            "model": self.model,
            "system": "\n".join(message.content for message in messages if message.role == "system"),
            "messages": _messages(messages),
            "tools": functions,
            "output_config": output,
            "max_tokens": maximum,
            "stream": False,
        }
        if threshold is not None:
            body["betas"] = ["compact-2026-01-12"]
            body["context_management"] = {
                "edits": [{"type": "compact_20260112", "trigger": {"type": "input_tokens", "value": threshold}}]
            }
        return limits, body

    async def _send(self, body: dict[str, Any], limits: ModelLimits) -> ModelReply:
        """Send a single beta or stable Messages request without a generation fallback."""
        try:
            response = (
                await self.client.beta.messages.create(**cast(BetaCreateParams, body))
                if "context_management" in body
                else await self.client.messages.create(**cast(MessageCreateParamsNonStreaming, body))
            )
            return _reply(response, limits)
        except APIStatusError as exc:
            raise provider_error(exc.status_code) from exc
        except APITimeoutError as exc:
            raise DockSightError("provider_timeout", "Model provider timed out", ErrorKind.TIMEOUT) from exc
        except AnthropicError as exc:
            raise DockSightError(
                "provider_unavailable", "Model provider is unavailable", ErrorKind.UNAVAILABLE
            ) from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise DockSightError(
                "invalid_model_response", "Model provider returned an invalid response", ErrorKind.DEPENDENCY
            ) from exc
