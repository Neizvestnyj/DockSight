import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import replace
from typing import Final, cast

from pydantic import TypeAdapter

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.host import (
    has_log_text,
    model_log_coverage,
    refresh_model_log_rows,
    trim_host_result,
    visible_log_ids,
)
from docksight.application.diagnostics.lifecycle import with_model_lifecycle
from docksight.application.diagnostics.logs import fit_logs, log_data
from docksight.application.ports.models import ModelMessage
from docksight.domain.diagnostics import JsonObject, JsonValue
from docksight.domain.runtime import LogBatch

_LOG_BYTES: Final = (0, 1600, 768, 320, 256)
_LOG_BATCH: Final = TypeAdapter(LogBatch)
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
    original = {
        index: cast(JsonObject, json.loads(message.content))
        for index, message in enumerate(messages)
        if message.role == "tool"
    }
    host_index = _refresh_latest_host(original, messages, context)
    results = {
        index: _shorten_object(payload, context, level, set()) if level else payload
        for index, payload in original.items()
    }
    if context.container_id is not None:
        for row in _tool_rows(results.values()):
            _project_selected_snapshot(row, "data", "evidence_id", context)
            _project_selected_snapshot(row, "container_data", "container_evidence_id", context)
    separators = (",", ":") if level else None
    safe, eligible = _retained_results(results, context, host_index, separators)
    projected = list(messages)
    for index, payload in safe.items():
        content = json.dumps(payload, ensure_ascii=False, separators=separators)
        projected[index] = replace(messages[index], content=content)
    return tuple(projected), frozenset(eligible)


def _refresh_latest_host(
    results: dict[int, JsonObject], messages: Sequence[ModelMessage], context: EvidenceContext
) -> int | None:
    """Reconcile displayed log rows against the latest report before clipping member detail."""
    report = context.host_overview
    if report is None:
        return None
    for index in reversed(results):
        overview = results[index].get("overview")
        if (
            messages[index].tool_name == "inspect_host"
            and isinstance(overview, dict)
            and overview.get("evidence_id") == report.evidence_id
        ):
            refresh_model_log_rows(overview, report)
            return index
    return None


def _retained_results(
    results: dict[int, JsonObject],
    context: EvidenceContext,
    host_index: int | None,
    separators: tuple[str, str] | None,
) -> tuple[dict[int, JsonObject], set[str]]:
    """Resolve coverage and citations across the complete sequence, including subsequent tool reads."""
    report = context.host_overview
    while True:
        eligible = _eligible_ids(results, context)
        safe = {index: cast(JsonObject, _hide_unavailable_ids(payload, eligible)) for index, payload in results.items()}
        if host_index is None or report is None:
            return safe, eligible
        overview = cast(JsonObject, safe[host_index]["overview"])
        overview["log_coverage"] = model_log_coverage(
            report, context, visible_log_ids(_tool_rows(safe.values()), context)
        )
        if not trim_host_result(results[host_index], safe[host_index], separators):
            return safe, eligible


def _eligible_ids(results: dict[int, JsonObject], context: EvidenceContext) -> set[str]:
    """Keep only stored evidence whose facts remain in a projected tool result."""
    visible = {ref for row in _tool_rows(results.values()) for ref in _fact_ids(row)}
    return visible.intersection(context.evidence)


def _tool_rows(results: Iterable[JsonObject]) -> Iterator[JsonObject]:
    """Visit observation rows from all tool payloads in request order."""
    for payload in results:
        yield from _observation_rows(payload)


def _project_selected_snapshot(row: JsonObject, data_key: str, reference_key: str, context: EvidenceContext) -> None:
    """Use the retained typed snapshot for an exact target without changing other evidence kinds."""
    identity, data = row.get(reference_key), row.get(data_key)
    if not isinstance(identity, str) or not isinstance(data, dict):
        return
    snapshot = context.snapshots.get(identity)
    if snapshot and snapshot.id == context.container_id and context.evidence[identity].kind in {"container", "stats"}:
        row[data_key] = with_model_lifecycle(data, snapshot)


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
        _shorten_log(row, identity, _LOG_BATCH.validate_python(data), logs, level, retained)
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


def _shorten_log(
    row: JsonObject, identity: str, offered: LogBatch, archived: LogBatch, level: int, retained: set[str]
) -> None:
    """Shorten only the offered excerpt and reserve the tightest sample for readable text."""
    source = _latest_log_line(offered) if level == 4 else offered
    clipped = fit_logs(source, _LOG_BYTES[level])
    readable = has_log_text(clipped)
    quota_used = level == 4 and bool(retained) and identity not in retained
    if has_log_text(archived) and (not readable or quota_used):
        row.pop("data")
        row.pop("evidence_id")
        row["log_projection"] = "context_omitted"
        return
    if readable:
        retained.add(identity)
    row["data"] = log_data(clipped)
    if clipped != offered:
        row["log_projection"] = "context_shortened"


def _latest_log_line(logs: LogBatch) -> LogBatch:
    """Select the latest readable line without misclassifying a successfully empty log."""
    last = next((entry for entry in reversed(logs.entries) if entry.message.strip()), None)
    return LogBatch((last,), logs.truncated or len(logs.entries) > 1) if last is not None else logs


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
