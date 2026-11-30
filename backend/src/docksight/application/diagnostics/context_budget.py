import json
from collections.abc import Mapping, Sequence
from typing import cast

from docksight.application.ports.models import InputAssessment, ModelLimits


def output_limit(limits: ModelLimits, configured_output: int) -> int:
    """Cap output against the applicable provider limit or half a managed shared window."""
    if limits.scope == "total" and limits.window_tokens is not None:
        return min(configured_output, limits.window_tokens // 2)
    return min(configured_output, limits.output_tokens) if limits.output_tokens is not None else configured_output


def assess_input(payload: Mapping[str, object], limits: ModelLimits, configured_output: int) -> InputAssessment:
    """Estimate encoded messages and controls, including message framing and template overhead."""
    reserved = output_limit(limits, configured_output)
    maximum = limits.window_tokens
    if maximum is not None and limits.scope == "total":
        maximum -= reserved
    size = len(json.dumps(dict(payload), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    messages = payload.get("messages")
    message_count = len(cast(Sequence[object], messages)) if isinstance(messages, (list, tuple)) else 0
    return InputAssessment(limits, (size + 2) // 3 + 64 + 6 * message_count, maximum, reserved)
