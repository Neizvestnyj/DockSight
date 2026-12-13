import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from typing import Any, Final, Literal, cast

from openai import APIStatusError, APITimeoutError, AsyncOpenAI, OpenAIError
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionMessageParam,
    ChatCompletionToolChoiceOptionParam,
    ChatCompletionToolUnionParam,
)
from openai.types.shared_params import ResponseFormatJSONSchema, ResponseFormatText

from docksight.adapters.outbound.models.catalog import GeminiModelLimits
from docksight.adapters.outbound.models.common import parse_object, provider_error, strict_schema
from docksight.application.diagnostics.context_budget import assess_input, output_limit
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

DEEPSEEK_BASE_URL: Final = "https://api.deepseek.com/"
GEMINI_OPENAI_BASE_URL: Final = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _messages(messages: Sequence[ModelMessage], require_tool_signatures: bool) -> list[dict[str, Any]]:
    """Replay provider messages intact, including opaque Gemini tool signatures."""
    rows: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "assistant" and message.native:
            rows.extend(message.native)
            continue
        rows.append(_message(message, require_tool_signatures))
    return rows


def _message(message: ModelMessage, require_tool_signatures: bool) -> dict[str, Any]:
    """Encode normalized history and mark server-created tool calls for Gemini replay."""
    row: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        calls: list[dict[str, Any]] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
            }
            for call in message.tool_calls
        ]
        if require_tool_signatures:
            calls[0]["extra_content"] = {"google": {"thought_signature": "skip_thought_signature_validator"}}
        row["tool_calls"] = calls
    if message.role == "tool":
        row["tool_call_id"] = message.tool_call_id
    return row


def _reply(response: ChatCompletion, tool_output: bool) -> ModelReply:
    """Normalize native output or the forced final-diagnosis tool response."""
    item = response.choices[0]
    if item.finish_reason in {"length", "content_filter"}:
        raise DockSightError("model_incomplete", "Model response did not complete", ErrorKind.DEPENDENCY)
    if item.message.refusal:
        raise DockSightError("model_refusal", "Model declined this request", ErrorKind.VALIDATION)
    calls = tuple(
        ToolCall(call.id, call.function.name, parse_object(call.function.arguments))
        for call in item.message.tool_calls or []
        if call.type == "function"
    )
    content = item.message.content or ""
    if tool_output:
        if len(calls) != 1 or calls[0].name != "submit_diagnosis":
            raise DockSightError("invalid_model_response", "Model did not submit a diagnosis", ErrorKind.DEPENDENCY)
        content = json.dumps(calls[0].arguments)
        calls = ()
    return ModelReply(
        content,
        calls,
        native=(parse_object(item.message.model_dump(include={"role", "content", "tool_calls"}, exclude_none=True)),),
        input_tokens=response.usage.prompt_tokens if response.usage else None,
        output_tokens=response.usage.completion_tokens if response.usage else None,
    )


class CompatibleModel:
    """Support Chat Completions endpoints with native or tool-based JSON output."""

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        max_tokens: int = 4096,
        structured_output: Literal["native", "tool"] = "native",
        *,
        deepseek: bool = False,
        require_tool_signatures: bool = False,
        configured_limits: Mapping[str, ModelLimits] | None = None,
        metadata_limits: GeminiModelLimits | None = None,
    ) -> None:
        """Bind the compatible endpoint and its structured-output capability."""
        self.client = client
        self.model = model
        self.max_tokens = max_tokens
        self.structured_output = "tool" if deepseek else structured_output
        self._deepseek = deepseek
        self.require_tool_signatures = require_tool_signatures
        self._configured_limits = dict(configured_limits or {})
        self._metadata_limits = metadata_limits

    def _output_options(
        self, tools: Sequence[ToolSpec], schema: JsonObject | None
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | str, dict[str, Any]]:
        """Select tool calling, native JSON schema, or a forced submission tool."""
        functions: list[dict[str, Any]] = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": strict_schema(tool.parameters),
                    **({} if self._deepseek else {"strict": True}),
                },
            }
            for tool in tools
        ]
        response_format: dict[str, Any] = {"type": "text"}
        choice: dict[str, Any] | str = "auto" if functions else "none"
        if schema is not None and self.structured_output == "tool":
            functions = [
                {
                    "type": "function",
                    "function": {
                        "name": "submit_diagnosis",
                        "description": "Return the final validated diagnosis",
                        "parameters": strict_schema(schema),
                    },
                }
            ]
            choice = {"type": "function", "function": {"name": "submit_diagnosis"}}
        elif schema is not None:
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": "docksight_response",
                    "schema": strict_schema(schema),
                    "strict": True,
                },
            }
        return functions, choice, response_format

    async def _limits(self) -> ModelLimits:
        """Resolve limits against this adapter's endpoint and currently selected model."""
        declared = self._configured_limits.get(self.model)
        if declared is not None:
            return declared
        if self._metadata_limits is not None:
            return await self._metadata_limits.get(self.model)
        return ModelLimits("input")

    def _parameters(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec],
        schema: JsonObject | None,
        limits: ModelLimits,
    ) -> dict[str, Any]:
        """Build the parameters used for generation and for preflight measurement."""
        functions, choice, response_format = self._output_options(tools, schema)
        parameters = {
            "model": self.model,
            "messages": _messages(messages, self.require_tool_signatures),
            "tools": functions,
            "tool_choice": choice,
            "response_format": response_format,
            "max_tokens": output_limit(limits, self.max_tokens),
            "temperature": 0,
        }
        if self._deepseek:
            parameters["thinking"] = {"type": "disabled"}
        return parameters

    async def assess(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> InputAssessment:
        """Include native tool replay and the actual tool or schema output definition."""
        limits = await self._limits()
        parameters = self._parameters(messages, tools, schema, limits)
        assessment = assess_input(parameters, limits, self.max_tokens)
        return replace(assessment, generate=partial(self._complete, parameters, schema is not None, limits))

    async def complete(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> ModelReply:
        """Request a bounded Chat Completions reply and sanitize provider failures."""
        limits = await self._limits()
        parameters = self._parameters(messages, tools, schema, limits)
        return await self._complete(parameters, schema is not None, limits)

    async def _complete(self, parameters: dict[str, Any], has_schema: bool, limits: ModelLimits) -> ModelReply:
        """Send the exact preflight payload without resolving model limits again."""
        try:
            response = await self.client.chat.completions.create(
                model=parameters["model"],
                messages=cast(list[ChatCompletionMessageParam], parameters["messages"]),
                tools=cast(list[ChatCompletionToolUnionParam], parameters["tools"]),
                tool_choice=cast(ChatCompletionToolChoiceOptionParam, parameters["tool_choice"]),
                response_format=cast(ResponseFormatJSONSchema | ResponseFormatText, parameters["response_format"]),
                max_tokens=parameters["max_tokens"],
                temperature=parameters["temperature"],
                stream=False,
                extra_body={"thinking": parameters["thinking"]} if "thinking" in parameters else None,
            )
            reply = _reply(response, has_schema and self.structured_output == "tool")
            return self._with_context(reply, limits)
        except APIStatusError as exc:
            raise provider_error(exc.status_code) from exc
        except APITimeoutError as exc:
            raise DockSightError("provider_timeout", "Model provider timed out", ErrorKind.TIMEOUT) from exc
        except OpenAIError as exc:
            raise DockSightError(
                "provider_unavailable", "Model provider is unavailable", ErrorKind.UNAVAILABLE
            ) from exc
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise DockSightError(
                "invalid_model_response", "Model provider returned an invalid response", ErrorKind.DEPENDENCY
            ) from exc

    def _with_context(self, reply: ModelReply, limits: ModelLimits) -> ModelReply:
        """Report occupancy for Google or when the server has declared the endpoint's scope."""
        if limits.scope == "total":
            context = ModelContext.shared_window(
                reply.input_tokens, reply.output_tokens, window_tokens=limits.window_tokens
            )
            return replace(reply, context=context)
        if limits.window_tokens is not None or str(self.client.base_url) == GEMINI_OPENAI_BASE_URL:
            return replace(reply, context=ModelContext("input", reply.input_tokens, limits.window_tokens))
        return reply
