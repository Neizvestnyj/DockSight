import json
from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import groupby, islice, zip_longest
from typing import Final, cast

from pydantic import ValidationError

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.logs import collect_logs, fit_logs, log_data, needs_logs
from docksight.application.ports.runtime import RuntimeReadPort
from docksight.application.views.schemas import (
    DiagnosisResponse,
    GroupLogResult,
    GroupTarget,
    HostInspection,
    HostMember,
)
from docksight.domain.diagnostics import EvidenceRef, JsonObject, JsonValue
from docksight.domain.errors import DockSightError, ErrorKind
from docksight.domain.runtime import ContainerSnapshot, LogBatch

MAX_HOST_LOGS: Final = 4
MAX_HOST_MEMBERS: Final = 32
MAX_MODEL_MEMBERS: Final = 8
HOST_LOG_EXCERPT_BYTES: Final = 768
_MODEL_RESULT_BYTES: Final = 65536


def attach_host_log_notice(answer: DiagnosisResponse, language: str) -> None:
    """Report known gaps in Docker collection independently of generated prose."""
    report = answer.host_overview
    if report is None:
        return
    counts = Counter(row.state for row in report.logs)
    if language == "Russian":
        skipped, failed = "Логи некоторых контейнеров не собраны.", "Некоторые журналы не удалось прочитать."
    else:
        skipped, failed = "Some container logs were not collected.", "Some log reads failed."
    notice = " ".join(text for state, text in (("not_collected", skipped), ("failed", failed)) if counts[state])
    if notice:
        answer.summary = f"{notice} {answer.summary}"[:2000]


def _priority(snapshot: ContainerSnapshot) -> tuple[int, str, str]:
    """Prefer concrete failure signals while retaining normally stopped containers as review candidates."""
    return _severity(snapshot), snapshot.name, snapshot.id


def _severity(snapshot: ContainerSnapshot) -> int:
    """Keep automatic and display priority aligned without using group identity as a severity signal."""
    if snapshot.oom_killed or snapshot.health == "unhealthy" or snapshot.state in {"dead", "restarting"}:
        return 0
    if snapshot.state == "exited" and snapshot.exit_code != 0:
        return 1
    if snapshot.restart_count:
        return 2
    return 3 if snapshot.state != "running" else 4


def _member(snapshot: ContainerSnapshot) -> HostMember:
    """Keep only contract-valid group choices while retaining the original container identity and observations."""
    group = None
    if snapshot.compose_project:
        try:
            group = GroupTarget(kind="compose", name=snapshot.compose_project)
        except ValidationError:
            pass
    return HostMember(
        container_id=snapshot.id,
        name=snapshot.name,
        state=snapshot.state,
        health=snapshot.health,
        last_healthcheck=snapshot.last_healthcheck,
        exit_code=snapshot.exit_code,
        oom_killed=snapshot.oom_killed,
        restart_count=snapshot.restart_count,
        observed_at=snapshot.observed_at,
        group=group,
        attention=needs_logs(snapshot),
    )


def _targets(members: list[HostMember], candidates: tuple[GroupTarget, ...]) -> list[GroupTarget]:
    """Keep every displayed member's group selectable before filling other discovered scope choices."""
    result: list[GroupTarget] = []
    for row in [*(member.group for member in members if member.group), *candidates]:
        if row not in result:
            result.append(row)
    return result


def _metadata(report: HostInspection) -> JsonObject:
    """Serialize the overview independently of its assigned evidence reference and later log coverage."""
    return cast(JsonObject, report.model_dump(mode="json", exclude={"evidence_id", "logs"}))


def _bound(report: HostInspection, candidates: tuple[GroupTarget, ...], budget: int) -> None:
    """Make clipping explicit and retain counts for the complete observed, capped inventory."""
    while len(json.dumps(_metadata(report), ensure_ascii=False).encode()) > budget and report.members:
        report.members = report.members[: len(report.members) // 2]
        report.targets = _targets(report.members, candidates)[:32]
        report.truncated = True
    while len(json.dumps(_metadata(report), ensure_ascii=False).encode()) > budget and report.targets:
        report.targets = report.targets[: len(report.targets) // 2]
        report.truncated = True


async def inspect_host(
    runtime: RuntimeReadPort,
    context: EvidenceContext,
    host: str,
    inventory: tuple[ContainerSnapshot, ...],
    candidates: tuple[GroupTarget, ...],
    discovery_code: str | None,
    log_lines: int,
    log_bytes: int,
) -> JsonObject:
    """Collect one bounded local-host overview without choosing a project on the operator's behalf."""
    rows = tuple({row.id: row for row in inventory[:200]}.values())
    if any(row.host != host for row in rows):
        raise DockSightError("invalid_runtime_data", "Inventory is outside the selected host", ErrorKind.DEPENDENCY)
    ordered = sorted(rows, key=_priority)
    try:
        members = [_member(row) for row in ordered[:MAX_HOST_MEMBERS]]
    except ValidationError as exc:
        raise DockSightError(
            "invalid_runtime_data", "Invalid host inventory observation", ErrorKind.DEPENDENCY
        ) from exc
    targets = _targets(members, candidates)
    report = HostInspection(
        host=host,
        evidence_id="pending",
        total=len(rows),
        running=sum(row.state == "running" for row in rows),
        attention=sum(needs_logs(row) for row in rows),
        members=members,
        targets=targets[:32],
        logs=[],
        truncated=len(inventory) >= 200 or len(rows) > len(members) or len(targets) > 32,
        discovery_code=discovery_code,
    )
    _bound(report, candidates, min(context.remaining_bytes, 32768))
    ref = context.record("host", host, _metadata(report))
    report.evidence_id = ref.id
    context.host_overview = report
    await _collect(runtime, context, report, rows, log_lines, log_bytes)
    return host_result(context)


async def _collect(
    runtime: RuntimeReadPort,
    context: EvidenceContext,
    report: HostInspection,
    rows: tuple[ContainerSnapshot, ...],
    log_lines: int,
    log_bytes: int,
) -> None:
    """Allocate at most four attempts, then record coverage in the report's display order."""
    by_id = {row.id: row for row in rows}
    candidates = [by_id[member.container_id] for member in report.members if member.attention]
    results = {
        row.id: await collect_logs(runtime, context, row, log_lines, log_bytes)
        for row in islice(_fair_log_order(candidates), MAX_HOST_LOGS)
    }
    report.logs = [
        results.get(member.container_id)
        or GroupLogResult(
            container_id=member.container_id, name=member.name, state="not_collected", code="host_log_limit"
        )
        for member in report.members
        if member.attention
    ]


def _fair_log_order(candidates: list[ContainerSnapshot]) -> Iterator[ContainerSnapshot]:
    """Within each severity, visit each project's first candidate before returning to any project."""
    for _, ranked in groupby(candidates, key=_severity):
        projects: dict[str | None, list[ContainerSnapshot]] = {}
        for row in ranked:
            projects.setdefault(row.compose_project, []).append(row)
        for batch in zip_longest(*projects.values()):
            yield from (row for row in batch if row is not None)


def update_host_log(
    context: EvidenceContext, snapshot: ContainerSnapshot, evidence_id: str | None = None, code: str | None = None
) -> None:
    """Reconcile later log attempts for displayed members without expanding the bounded preview."""
    report = context.host_overview
    if report is None or not any(row.container_id == snapshot.id for row in report.members):
        return
    result = GroupLogResult(
        container_id=snapshot.id,
        name=snapshot.name,
        state="collected" if evidence_id else "failed",
        evidence_id=evidence_id,
        code=code,
    )
    for index, row in enumerate(report.logs):
        if row.container_id == snapshot.id:
            report.logs[index] = result
            return
    report.logs.append(result)


def refresh_model_log_rows(overview: JsonObject, report: HostInspection) -> None:
    """Use the current log outcomes for the members in this model overview."""
    members = cast(list[JsonObject], overview["members"])
    visible = {identity for row in members if isinstance(identity := row.get("container_id"), str)}
    overview["logs"] = [
        cast(JsonObject, row.model_dump(mode="json")) for row in report.logs if row.container_id in visible
    ]


def has_log_text(batch: LogBatch) -> bool:
    """Distinguish readable log text from an empty successful result."""
    return any(row.message.strip() for row in batch.entries)


def _contains_log_text(data: JsonValue) -> bool:
    """Inspect only the text field of the server-generated log envelope."""
    if not isinstance(data, dict) or not isinstance(entries := data.get("entries"), list):
        return False
    return any(
        isinstance(entry, dict) and isinstance(message := entry.get("message"), str) and message.strip()
        for entry in entries
    )


def visible_log_ids(rows: Iterable[JsonObject], context: EvidenceContext) -> set[str]:
    """Find retained, readable observations with assigned log evidence IDs."""
    return {
        identity
        for row in rows
        if isinstance(identity := row.get("evidence_id"), str)
        and identity in context.logs
        and _contains_log_text(row.get("data"))
    }


def model_log_coverage(report: HostInspection, context: EvidenceContext, visible: set[str]) -> JsonObject:
    """Partition successful Docker reads by the text retained in this model request."""
    rows = {row.container_id: row for row in report.logs}.values()
    counts = Counter(row.state for row in rows)
    text_ids = {identity for identity, batch in context.logs.items() if has_log_text(batch)}
    with_text = [row.evidence_id for row in rows if row.state == "collected" and row.evidence_id in text_ids]
    shown = sum(identity in visible for identity in with_text)
    return {
        "collected": counts["collected"],
        "failed": counts["failed"],
        "not_collected": counts["not_collected"],
        "visible_log_sources": shown,
        "omitted_log_sources": len(with_text) - shown,
        "sources_without_log_text": counts["collected"] - len(with_text),
    }


def _model_observation(ref: EvidenceRef, context: EvidenceContext, snapshot: EvidenceRef | None) -> JsonObject:
    """Keep the exact snapshot and a small log excerpt in one model observation."""
    row: JsonObject = {"kind": ref.kind, "container_id": ref.container_id}
    if (batch := context.logs.get(ref.id)) is None:
        return {**row, "evidence_id": ref.id, "data": ref.data}
    row["container_name"] = ref.container_name
    if snapshot is not None:
        row["container_evidence_id"] = snapshot.id
        row["container_data"] = snapshot.data
    excerpt = fit_logs(batch, HOST_LOG_EXCERPT_BYTES)
    if has_log_text(batch) and not has_log_text(excerpt):
        return {**row, "log_projection": "context_omitted"}
    if excerpt != batch:
        row["log_projection"] = "context_shortened"
    return {**row, "evidence_id": ref.id, "data": log_data(excerpt)}


def trim_host_result(result: JsonObject, measured: JsonObject, separators: tuple[str, str] | None = None) -> bool:
    """Drop the last model observation if the complete host tool payload exceeds its byte limit."""
    observations = result.get("observations")
    if not isinstance(observations, list) or not observations:
        return False
    if len(json.dumps(measured, ensure_ascii=False, separators=separators).encode()) <= _MODEL_RESULT_BYTES:
        return False
    observations.pop()
    result["projection_truncated"] = True
    return True


def _model_observations(context: EvidenceContext, host: str) -> list[JsonObject]:
    """Keep host facts in collection order and bind each readable log to its snapshot."""
    references = [row for row in context.evidence.values() if row.kind != "host" and row.host == host]
    snapshots = {row.container_id: row for row in references if row.kind == "container"}
    paired = {
        snapshot.id
        for row in references
        if row.id in context.logs and (snapshot := snapshots.get(row.container_id)) is not None
    }
    return [
        _model_observation(row, context, snapshots.get(row.container_id)) for row in references if row.id not in paired
    ]


def host_result(context: EvidenceContext) -> JsonObject:
    """Give the model bounded observations and explicit projection coverage without copying hidden context."""
    report = context.host_overview
    if report is None:
        raise DockSightError("host_overview_missing", "No host overview has been collected", ErrorKind.CONFLICT)
    observations = _model_observations(context, report.host)
    metadata = cast(JsonObject, report.model_dump(mode="json", exclude={"members", "logs"}))
    overview: JsonObject = {"log_coverage": {}, **metadata}
    overview["members"] = [cast(JsonObject, row.model_dump(mode="json")) for row in report.members[:MAX_MODEL_MEMBERS]]
    refresh_model_log_rows(overview, report)
    result: JsonObject = {"overview": overview, "observations": cast(list[JsonValue], observations)}
    if len(report.members) > MAX_MODEL_MEMBERS:
        result["projection_truncated"] = True
    while True:
        overview["log_coverage"] = model_log_coverage(report, context, visible_log_ids(observations, context))
        if not trim_host_result(result, result):
            return result
