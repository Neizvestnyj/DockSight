from typing import Final

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.views.schemas import ContainerStatusCard, DiagnosisResponse
from docksight.domain.diagnostics import JsonObject
from docksight.domain.runtime import ContainerSnapshot

_RAW_FIELDS: Final = frozenset({"exit_code", "oom_killed", "health", "last_healthcheck"})
_SUMMARY_CHARS: Final = 2000


def with_model_lifecycle(data: JsonObject, snapshot: ContainerSnapshot) -> JsonObject:
    """Present applicable process and probe outcomes without inferring an unobserved cause."""
    projected = {key: value for key, value in data.items() if key not in _RAW_FIELDS}
    projected.update(
        state=snapshot.state,
        restart_count=snapshot.restart_count,
        healthcheck={
            "status": snapshot.health or "not_reported",
            "last_probe_result": snapshot.last_healthcheck or "not_reported",
        },
    )
    if snapshot.state == "exited":
        projected["process_exit"] = {
            "outcome": "successful" if snapshot.exit_code == 0 else "unsuccessful",
            "docker_reported_cause": "oom_kill" if snapshot.oom_killed else "not_reported",
        }
    elif snapshot.oom_killed:
        projected["oom_kill_reported"] = True
    return projected


def _latest_exact_snapshot(
    context: EvidenceContext, citations: frozenset[str] | None
) -> tuple[str, ContainerSnapshot] | None:
    """Require the newest status or stats observation of the exact target to remain visible."""
    candidates = (
        (ref, snapshot)
        for ref, snapshot in context.snapshots.items()
        if snapshot.id == context.container_id and context.evidence[ref].kind in {"container", "stats"}
    )
    latest = max(candidates, key=lambda row: row[1].observed_at, default=None)
    return latest if latest is not None and (citations is None or latest[0] in citations) else None


def quiet_exact_observation(context: EvidenceContext, citations: frozenset[str]) -> bool:
    """Identify a running target with complete empty logs and no observed symptoms."""
    latest = _latest_exact_snapshot(context, citations)
    return latest is not None and _quiet_snapshot(latest[1], context, citations)


def _quiet_snapshot(snapshot: ContainerSnapshot, context: EvidenceContext, citations: frozenset[str]) -> bool:
    """Only replace narration when the entire turn observed status and empty logs of one target."""
    if not _is_quiet_running(snapshot):
        return False
    if any(
        row.container_id != snapshot.id or row.kind not in {"container", "logs"} for row in context.evidence.values()
    ):
        return False
    if any(row.fingerprint != snapshot.fingerprint for row in context.snapshots.values()):
        return False
    return bool(context.logs.keys() & citations) and all(
        not logs.truncated and not logs.entries for logs in context.logs.values()
    )


def _is_quiet_running(snapshot: ContainerSnapshot) -> bool:
    """Keep ambiguous or adverse lifecycle and measured-resource observations eligible for explanation."""
    return (
        snapshot.state == "running"
        and snapshot.health is None
        and snapshot.last_healthcheck is None
        and not snapshot.oom_killed
        and snapshot.restart_count == 0
        and snapshot.metrics.cpu_percent is None
        and snapshot.metrics.memory_usage_bytes is None
    )


def attach_lifecycle_summary(
    answer: DiagnosisResponse, context: EvidenceContext, language: str, citations: frozenset[str] | None
) -> None:
    """Render exact lifecycle facts using supported observations, independently of model interpretation."""
    latest = _latest_exact_snapshot(context, citations)
    if latest is None:
        return
    ref, snapshot = latest
    if snapshot.state == "exited":
        _attach_exit_summary(answer, snapshot, language)
        _attach_sources(answer, context, {ref})
    elif citations is not None and _quiet_snapshot(snapshot, context, citations):
        _attach_quiet_summary(answer, snapshot, language)
        _attach_sources(answer, context, {ref} | (context.logs.keys() & citations))


def _attach_sources(answer: DiagnosisResponse, context: EvidenceContext, references: set[str]) -> None:
    """Include every observation behind the rendered facts while retaining existing reference order."""
    present = {source.id for source in answer.evidence}
    answer.evidence.extend(row for ref, row in context.evidence.items() if ref in references - present)


def _attach_exit_summary(answer: DiagnosisResponse, snapshot: ContainerSnapshot, language: str) -> None:
    """Prepend exit facts and the limits of the Docker state without rewriting causal prose."""
    prefix = _exit_sentence(snapshot.exit_code, language)
    if not snapshot.oom_killed:
        prefix += f" {_unreported_exit_reason(snapshot.exit_code, language)}"
    limit = _SUMMARY_CHARS - len(prefix) - 1
    narrative = answer.summary if len(answer.summary) <= limit else f"{answer.summary[: limit - 1].rstrip()}…"
    answer.summary = f"{prefix} {narrative}"


def _exit_sentence(code: int, language: str) -> str:
    """Describe the exit status in the same locale as its diagnostic explanation."""
    if language == "Russian":
        if code:
            return f"Процесс завершился с ненулевым кодом {code}."  # noqa: RUF001
        return "Процесс успешно завершился с кодом выхода 0."  # noqa: RUF001
    outcome = "unsuccessfully" if code else "successfully"
    return f"The process exited {outcome} with code {code}."


def _unreported_exit_reason(code: int, language: str) -> str:
    """State the causal limits of a Docker snapshot independently of any application observations."""
    if language == "Russian":
        if code:
            return "По данным Docker причина выхода неизвестна."
        return "По данным Docker неизвестно, кто или что инициировало остановку."
    if code:
        return "Docker's observations do not establish the reason for the exit."
    return "Docker's observations do not establish who or what initiated the stop."


def _attach_quiet_summary(answer: DiagnosisResponse, snapshot: ContainerSnapshot, language: str) -> None:
    """Describe the observed state and remove recommendations while preserving manually available actions."""
    answer.summary = (
        "Контейнер работает. Docker не сообщил результат проверки здоровья. Собранные логи пусты."
        if language == "Russian"
        else "The container is running. No healthcheck result was reported. Collected logs are empty."
    )
    answer.uncertain = False
    for card in answer.widgets:
        if isinstance(card, ContainerStatusCard) and card.snapshot.id == snapshot.id:
            card.recommendation = None
