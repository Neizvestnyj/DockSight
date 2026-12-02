import json
from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import Final, cast

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.logs import fit_logs, log_data
from docksight.application.ports.models import ModelMessage
from docksight.domain.diagnostics import JsonObject, JsonValue
from docksight.domain.runtime import LogBatch

_LOG_BYTES: Final = (0, 1600, 768, 320, 256)
_OPAQUE_FIELDS: Final = frozenset({"data", "container_data"})
_MEMBER_FIELDS: Final = frozenset({"members", "container_ids", "targets", "stacks", "logs"})
_OBSERVATION_FIELDS: Final = frozenset({"observations", "containers"})
_FACT_FIELDS: Final = frozenset({"data", "summary", "total"})
_REFERENCE_FIELDS: Final = frozenset({"evidence_id", "container_evidence_id"})
_SNAPSHOT_FIELDS: Final = frozenset(
    {
        "id",
        "host",
        "name",
        "state",
        "exit_code",
        "oom_killed",
        "restart_count",
        "health",
        "last_healthcheck",
        "started_at",
        "finished_at",
        "observed_at",
        "image",
        "compose_project",
        "metrics",
    }
)


def project_evidence(
    messages: Sequence[ModelMessage],
    context: EvidenceContext,
    level: int,
) -> tuple[tuple[ModelMessage, ...], frozenset[str]]:
    """Shorten only model tool results and return evidence with actual retained facts."""
    results: dict[int, JsonObject] = {}
    visible: set[str] = set()
    for index, message in enumerate(messages):
        if message.role != "tool":
            continue
        payload = cast(JsonObject, json.loads(message.content))
        results[index] = _shorten_object(payload, context, level, set()) if level else payload
        for row in _observation_rows(results[index]):
            visible.update(_fact_ids(row))
    eligible = visible.intersection(context.evidence)
    projected = list(messages)
    for index, payload in results.items():
        safe = _hide_unavailable_ids(payload, eligible)
        separators = (",", ":") if level else None
        content = json.dumps(safe, ensure_ascii=False, separators=separators)
        projected[index] = replace(messages[index], content=content)
    return tuple(projected), frozenset(eligible)


def _observation_rows(value: JsonValue) -> Iterator[JsonObject]:
    """Walk server-created observation and coverage envelopes without entering raw observation data."""
    if isinstance(value, list):
        for row in value:
            yield from _observation_rows(row)
    elif isinstance(value, dict):
        yield value
        for key, row in value.items():
            if key not in _OPAQUE_FIELDS:
                yield from _observation_rows(row)


def _fact_ids(row: JsonObject) -> Iterator[str]:
    """Accept only reference metadata accompanied by an actual retained fact."""
    primary = row.get("evidence_id")
    if isinstance(primary, str) and not _FACT_FIELDS.isdisjoint(row):
        yield primary
    container = row.get("container_evidence_id")
    if isinstance(container, str) and "container_data" in row:
        yield container


def _shorten_object(value: JsonObject, context: EvidenceContext, level: int, retained: set[str]) -> JsonObject:
    """Reduce repeated scope details and log observations without modifying the evidence store."""
    projected = {
        key: item if key in _OPAQUE_FIELDS else _shorten_value(key, item, context, level, retained)
        for key, item in value.items()
    }
    if "data" in projected:
        _shorten_observation(projected, context, level, retained)
    _mark_omitted_rows(value, projected)
    container = projected.get("container_data")
    if level >= 3 and isinstance(container, dict):
        projected["container_data"] = _snapshot_facts(container)
    return projected


def _shorten_value(key: str, value: JsonValue, context: EvidenceContext, level: int, retained: set[str]) -> JsonValue:
    """Clip repeated inventory previews before descending into known observation containers."""
    if isinstance(value, dict):
        return _shorten_object(value, context, level, retained)
    if isinstance(value, list):
        rows = _bounded_rows(key, value, level)
        return [_shorten_value(key, row, context, level, retained) for row in rows]
    return value


def _bounded_rows(key: str, rows: list[JsonValue], level: int) -> list[JsonValue]:
    """Keep leading scope and problem observations within progressively tighter per-result bounds."""
    if level < 3:
        return rows
    if key in _MEMBER_FIELDS:
        return rows[: (2 if level == 4 else 8)]
    if key in _OBSERVATION_FIELDS:
        return rows[: (6 if level == 4 else 16)]
    return rows


def _mark_omitted_rows(original: JsonObject, projected: JsonObject) -> None:
    """Identify which lists omit collected rows without calling them uncollected."""
    omitted: JsonObject = {}
    for key in _MEMBER_FIELDS | _OBSERVATION_FIELDS:
        before, after = original.get(key), projected.get(key)
        if isinstance(before, list) and isinstance(after, list) and len(before) > len(after):
            omitted[key] = len(before) - len(after)
    if omitted:
        projected["context_omitted_rows"] = omitted


def _shorten_observation(row: JsonObject, context: EvidenceContext, level: int, retained: set[str]) -> None:
    """Retain a safe excerpt for each log reference kept available to generation."""
    identity, data = row.get("evidence_id"), row.get("data")
    if not isinstance(identity, str) or not isinstance(data, dict):
        return
    logs = context.logs.get(identity)
    if logs is not None:
        _shorten_log(row, identity, logs, level, retained)
    elif level >= 3 and identity in context.evidence:
        row["data"] = _compact_data(data, context, identity, level, retained)
        if row["data"] != data:
            row["context_omitted_fields"] = True


def _compact_data(
    data: JsonObject, context: EvidenceContext, identity: str, level: int, retained: set[str]
) -> JsonObject:
    """Retain compact lifecycle, metric, environment, or stack facts for available references."""
    match context.evidence[identity].kind:
        case "container" | "stats":
            return _snapshot_facts(data)
        case "stack":
            return _shorten_object(data, context, level, retained)
        case "env":
            return _environment_facts(data, level)
        case _:
            return data


def _snapshot_facts(data: JsonObject) -> JsonObject:
    """Keep exact identity, runtime state, and metrics without bulky duplicate inspect fields."""
    return {key: item for key, item in data.items() if key in _SNAPSHOT_FIELDS}


def _environment_facts(data: JsonObject, level: int) -> JsonObject:
    """Keep a bounded preview of allowlisted observed variables and flag clipped values."""
    values = data.get("variables")
    if not isinstance(values, dict):
        return data
    limit, size = (2, 128) if level == 4 else (8, 256)
    visible: JsonObject = {}
    for key, item in list(values.items())[:limit]:
        visible[key] = item[:size] if isinstance(item, str) else item
    return {"variables": visible}


def _shorten_log(row: JsonObject, identity: str, logs: LogBatch, level: int, retained: set[str]) -> None:
    """Keep the latest available log text and mark any source omitted by preflight."""
    source = LogBatch(logs.entries[-1:], logs.truncated or len(logs.entries) > 1) if level == 4 else logs
    clipped = fit_logs(source, _LOG_BYTES[level])
    if logs.entries and (not clipped.entries or (level == 4 and retained and identity not in retained)):
        row.pop("data")
        row.pop("evidence_id")
        row["log_projection"] = "context_omitted"
        return
    retained.add(identity)
    row["data"] = log_data(clipped)
    if clipped != logs:
        row["log_projection"] = "context_shortened"


def _hide_unavailable_ids(value: JsonValue, eligible: set[str]) -> JsonValue:
    """Drop unsupported IDs from coverage and distinguish omitted logs from failed collection."""
    if isinstance(value, list):
        return [_hide_unavailable_ids(row, eligible) for row in value]
    if not isinstance(value, dict):
        return value
    projected: JsonObject = {}
    for key, item in value.items():
        projected.update(_visible_field(key, item, value.get("state") == "collected", eligible))
    return projected


def _visible_field(key: str, item: JsonValue, collected: bool, eligible: set[str]) -> JsonObject:
    """Remove unsupported reference fields while preserving independent coverage state."""
    if key in _REFERENCE_FIELDS:
        return _visible_reference(key, item, collected, eligible)
    if key == "evidence_ids" and isinstance(item, list):
        return {key: [ref for ref in item if isinstance(ref, str) and ref in eligible]}
    return {key: item if key in _OPAQUE_FIELDS else _hide_unavailable_ids(item, eligible)}


def _visible_reference(key: str, item: JsonValue, collected: bool, eligible: set[str]) -> JsonObject:
    """Keep a reference only when its fact is available to this request."""
    if not isinstance(item, str) or item in eligible:
        return {key: item}
    return {"log_projection": "context_omitted"} if collected else {}
