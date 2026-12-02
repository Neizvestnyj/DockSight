from typing import Final

from pydantic import TypeAdapter

from docksight.application.diagnostics.context_budget import output_limit
from docksight.application.ports.models import ModelLimits
from docksight.domain.diagnostics import JsonObject, JsonValue
from docksight.domain.errors import DockSightError, ErrorKind

_OBJECT: Final = TypeAdapter(JsonObject)
_UNSUPPORTED: Final = {
    "default",
    "title",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "pattern",
}


def parse_object(value: object) -> JsonObject:
    """Decode a JSON object and reject non-object response values."""
    return _OBJECT.validate_json(value) if isinstance(value, (str, bytes)) else _OBJECT.validate_python(value)


def cloud_output_limit(limits: ModelLimits, maximum: int) -> int:
    """Fit output against both the shared context window and a separate provider cap."""
    return output_limit(limits, min(maximum, limits.output_tokens or maximum))


def native_threshold(limits: ModelLimits, output: int, minimum: int, preferred: int) -> int | None:
    """Keep the native trigger below the budgeted boundary even after input estimation margin."""
    if limits.window_tokens is None:
        return None
    usable = limits.window_tokens - (output if limits.scope == "total" else 0)
    threshold = min(preferred, usable - max(4096, usable // 4))
    return threshold if threshold >= minimum else None


def provider_error(status: int) -> DockSightError:
    """Map an HTTP provider status to a safe public domain error."""
    if status == 429:
        return DockSightError("provider_rate_limit", "Model provider rate limit reached", ErrorKind.RATE_LIMIT)
    if status == 404:
        return DockSightError(
            "model_unavailable",
            "The configured model was not found or is unavailable to this API key. "
            "Check the model name and your access.",
            ErrorKind.VALIDATION,
        )
    if status in {400, 422}:
        return DockSightError(
            "model_not_supported",
            "Model request rejected; verify model capabilities and configuration",
            ErrorKind.VALIDATION,
        )
    if status in {401, 403}:
        return DockSightError("provider_authentication", "Model provider authentication failed", ErrorKind.DEPENDENCY)

    return DockSightError("provider_unavailable", "Model provider is unavailable", ErrorKind.UNAVAILABLE)


def strict_schema(schema: JsonObject) -> JsonObject:
    """Convert nullable optional fields into the provider's required strict schema."""
    return parse_object(_strict_value(schema))


def _strict_value(value: JsonValue) -> JsonValue:
    """Recursively normalize schema objects without changing the original contract."""
    if isinstance(value, list):
        return [_strict_value(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: _strict_value(item) for key, item in value.items() if key not in _UNSUPPORTED}
    if result.get("type") == "object":
        properties = result.get("properties", {})
        result["additionalProperties"] = False
        if isinstance(properties, dict):
            result["required"] = list(properties)

    return result
