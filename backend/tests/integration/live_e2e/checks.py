import re
from typing import Any, Final

from pydantic import TypeAdapter

from docksight.application.views.schemas import (
    ActionView,
    ComposeStackCard,
    ContainerStatusCard,
    DiagnosisResponse,
    GroupSelection,
    LogAnomalyCard,
    TargetSelection,
)
from docksight.domain.diagnostics import EvidenceRef
from docksight.domain.runtime import ContainerSnapshot, LogBatch, StackSummary
from tests.integration.live_e2e.cases import Case
from tests.integration.live_e2e.causal_checks import check_causality
from tests.integration.live_e2e.host_checks import check_host
from tests.integration.live_e2e.lab import ComposeLab
from tests.integration.live_e2e.workloads import RETRY_STARTUP_LOG

# Covers the 800-line finite fixture and continuous probes within 90s setup plus a 240s turn.
_SOURCE_LOG_LINES: Final = 1000
_LOG_ERROR_NAME: Final = re.compile(r"\b[A-Z][A-Za-z0-9_]*(?:Error|Exception)\b")
_MARKED_LOG_FRAGMENT: Final = re.compile(r"""(?:"[^"\n]+"|'[^'\n]+'|«[^»\n]+»|“[^”\n]+”|\([^()\n]+\))""")
_LOG_BATCH: Final = TypeAdapter(LogBatch)
_RETRY_PROGRESS: Final = re.compile(
    r"\b(?:complet|finish|sav|persist|resum|continu|success)\w*\b|\b(?:заверш|сохран|продолж|возобнов)\w*\b", re.I
)
_RETRY_CONTEXT: Final = re.compile(
    r"\b(?:initiali[sz]\w*|bootstrap|progress|state|marker)\b|\b(?:инициализац|подготов|прогресс|состояни|метк|маркер)\w*\b",
    re.I,
)


def check_selection(events: list[dict[str, Any]], lab: ComposeLab) -> None:
    """Require observed alternatives and no individual reads before the operator resolves an ambiguous name."""
    assert events and events[0]["type"] == "turn.started"
    assert events[-1]["type"] == "turn.completed", events[-1]
    assert not any(row["type"] in {"answer.ready", "turn.failed"} for row in events)
    choices = [row for row in events if row["type"] == "clarification.required"]
    assert len(choices) == 1
    selection = GroupSelection.model_validate(choices[0]["selection"])
    reads = {row["tool"] for row in events if row["type"] == "tool.started"}
    check_selection_scope(selection, reads, lab)


def check_selection_scope(selection: GroupSelection | TargetSelection, reads: set[str], lab: ComposeLab) -> None:
    """Check exact Compose candidates and pre-selection reads across public transports."""
    assert {(row.kind, row.name) for row in selection.candidates} == {
        ("compose", lab.project),
        ("compose", lab.peer_project),
    }
    # The server may intercept inspect_group and return alternatives before reading group evidence.
    assert reads <= {"resolve_target", "request_group_selection", "list_containers", "inspect_group"}, reads


def check_language(text: str, language: str, verbatim: tuple[str, ...] = ()) -> None:
    """Require model-authored prose in the requested language without translating quoted runtime text."""
    prose = re.sub(r"```[\s\S]*?```|`[^`]*`", "", text)
    for fragment in sorted(verbatim, key=len, reverse=True):
        prose = _complete_fragment(fragment).sub(" ", prose)
    prose = re.sub(r"\b[\w./:@-]*[\d_./:@-][\w./:@-]*\b", "", prose)
    prose = re.sub(
        r"\b(?:Docker|Compose|Swarm|Grafana|PostgreSQL|nginx|Telegram|Chat\s+ID|OOM|CPU|SIGKILL|SIGTERM"
        r"|created|running|paused|restarting|removing|exited|dead)\b",
        "",
        prose,
        flags=re.I,
    )
    counts = {
        "ru": len(re.findall(r"[\u0430-\u044f\u0451]", prose, re.I)),
        "en": len(re.findall(r"[a-z]", prose, re.I)),
    }
    other = "en" if language == "ru" else "ru"
    assert counts[language] >= 2 and counts[language] > counts[other], f"Expected {language} narrative language: {text}"


def _complete_fragment(fragment: str) -> re.Pattern[str]:
    """Match observed text without removing pieces of neighboring words."""
    return re.compile(rf"(?<!\w){re.escape(fragment)}(?!\w)")


def check_narrative(answer: DiagnosisResponse, language: str, identifiers: tuple[str, ...]) -> None:
    """Check every displayed model explanation independently while excluding raw observations and traces."""
    fields = [answer.summary]
    if answer.cause:
        fields.extend([answer.cause.immediate, *answer.cause.unknowns])
        if answer.cause.underlying:
            fields.append(answer.cause.underlying)
    for card in answer.widgets:
        if isinstance(card, ContainerStatusCard) and card.recommendation and card.recommendation.reason:
            fields.append(card.recommendation.reason)
    messages = _log_messages(answer)
    error_names = tuple(name for message in messages for name in _LOG_ERROR_NAME.findall(message))
    verbatim = (*identifiers, *messages, *error_names)
    for text in fields:
        check_language(text, language, (*verbatim, *_observed_excerpts(text, messages)))


def _log_messages(answer: DiagnosisResponse) -> tuple[str, ...]:
    """Collect the observed log text retained in the diagnosis cards."""
    return tuple(
        entry.message for card in answer.widgets if isinstance(card, LogAnomalyCard) for entry in card.logs.entries
    )


def _observed_excerpts(text: str, messages: tuple[str, ...]) -> tuple[str, ...]:
    """Return quoted or parenthesized excerpts that occur verbatim in an observed log message."""
    excerpts: list[str] = []
    for marked_fragment in _MARKED_LOG_FRAGMENT.findall(text):
        fragment = marked_fragment[1:-1].strip()
        pattern = _complete_fragment(fragment)
        if fragment and any(pattern.search(message) for message in messages):
            excerpts.append(fragment)
    return tuple(excerpts)


def check_answer(events: list[dict[str, Any]], lab: ComposeLab, case: Case, language: str = "en") -> DiagnosisResponse:
    """Validate typed HTTP output against exact real fixture identities and scenario facts."""
    assert events and events[0]["type"] == "turn.started"
    assert events[-1]["type"] == "turn.completed", events[-1]
    assert not any(row["type"] == "turn.failed" for row in events)
    ready = [row for row in events if row["type"] == "answer.ready"]
    assert len(ready) == 1
    answer = DiagnosisResponse.model_validate(ready[0]["answer"])
    assert not any(row["type"] == "clarification.required" for row in events)
    check_diagnosis(answer, lab, case, language)
    return answer


def check_diagnosis(answer: DiagnosisResponse, lab: ComposeLab, case: Case, language: str) -> None:
    """Compare rendered diagnosis data with exact fixture identity and observed facts."""
    containers = {row.id: row for row in lab.containers.values()}
    if case.spelling == "unscoped":
        containers.update(lab.peers | lab.standalone)
    ids = set(containers)
    _check_references(answer, ids)
    names = {row.id: row.name for row in containers.values()}
    assert all(row.container_name == names.get(row.container_id or "") for row in answer.evidence)
    identifiers = (lab.project, *ids, *names.values())
    check_narrative(answer, language, identifiers)
    _check_diagnostic_scope(answer, lab, case, ids)
    _check_logs(answer, lab)
    if not case.group and case.causal_profile:
        check_causality(answer, case.causal_profile)


def _check_diagnostic_scope(answer: DiagnosisResponse, lab: ComposeLab, case: Case, ids: set[str]) -> None:
    """Apply the selected host, group or exact-container contract to the same typed response."""
    if case.spelling == "unscoped":
        check_host(answer, lab)
        return
    check_resource_scope(answer, ids, lab.project)
    if case.group:
        _check_group(answer, lab)
    else:
        _check_container(answer, lab, case)


def _check_references(answer: DiagnosisResponse, ids: set[str]) -> None:
    """Require every displayed model reference to resolve to an observation within the fixture scope."""
    references = {row.id: row for row in answer.evidence}
    assert references
    assert all(row.host == "e2e" and row.container_id in ids | {None} for row in references.values())
    assert all(set(widget.evidence_ids) <= references.keys() for widget in answer.widgets)
    if answer.cause:
        assert set(answer.cause.evidence_ids) <= references.keys()


def check_resource_scope(answer: DiagnosisResponse, ids: set[str], project: str) -> None:
    """Reject any extra card that introduces a host, container, or group outside the real fixture."""
    for card in answer.widgets:
        if isinstance(card, ContainerStatusCard):
            _check_status_scope(card, answer, ids)
        elif isinstance(card, ComposeStackCard):
            assert card.host == "e2e"
            assert all((row.kind, row.name) == ("compose", project) for row in card.stacks)
        else:
            assert card.container_id in ids and card.host == "e2e"


def _check_status_scope(card: ContainerStatusCard, answer: DiagnosisResponse, ids: set[str]) -> None:
    """Reject state cards supported by observations belonging to a different container."""
    assert card.snapshot.id in ids and card.snapshot.host == "e2e"
    sources = {row.id: row for row in answer.evidence}
    assert card.evidence_ids
    assert all(sources[ref].container_id in {None, card.snapshot.id} for ref in card.evidence_ids)


def _check_group(answer: DiagnosisResponse, lab: ComposeLab) -> None:
    """Require both independent failures, not a plausible explanation for only the last inspected container."""
    assert answer.group is not None
    if lab.case.name == "compose-healthy":
        _check_healthy_group(answer.group.summary, lab)
        return
    group = answer.group.summary
    assert (group.kind, group.name, group.total, group.running) == ("compose", lab.project, 3, 1)
    assert {row.id for row in group.members} == {row.id for row in lab.containers.values()}
    failed = {lab.containers[name].id for name in ("backend", "grafana")}
    states = {row.id: row.state for row in group.members}
    assert (states[lab.containers["backend"].id], states[lab.containers["grafana"].id]) == ("exited", "exited")
    status = [row.snapshot.id for row in answer.widgets if isinstance(row, ContainerStatusCard)]
    logs = [row.container_id for row in answer.widgets if isinstance(row, LogAnomalyCard)]
    assert failed <= set(status)
    assert failed <= set(logs)
    assert len(status) == len(set(status)), "Duplicate state cards for the same group member"
    assert len(logs) == len(set(logs)), "Duplicate log cards for the same group member"
    assert {row.container_id for row in answer.group.logs} >= failed
    _check_failed_cards(answer, failed)


def _check_healthy_group(group: StackSummary, lab: ComposeLab) -> None:
    """Compare a group-only diagnosis with the real healthy member without requiring uncollected log cards."""
    container = lab.containers["nginx"]
    assert (group.kind, group.name, group.total, group.running) == ("compose", lab.project, 1, 1)
    assert len(group.members) == 1
    member = group.members[0]
    assert (member.id, member.state, member.health) == (container.id, "running", "healthy")


def _check_failed_cards(answer: DiagnosisResponse, failed: set[str]) -> None:
    """Check actual state values inside each problem card, not just its presence and identity."""
    for card in answer.widgets:
        if isinstance(card, ContainerStatusCard) and card.snapshot.id in failed:
            snapshot = card.snapshot
            assert (snapshot.state, snapshot.exit_code, snapshot.oom_killed, snapshot.restart_count) == (
                "exited",
                1,
                False,
                0,
            )
            assert snapshot.metrics.cpu_percent is None
            assert snapshot.metrics.memory_usage_bytes is None


def _check_container(answer: DiagnosisResponse, lab: ComposeLab, case: Case) -> None:
    """Keep missing runtime values, a genuine OOM, and a non-OOM exit 137 distinguishable."""
    cards = [row for row in answer.widgets if isinstance(row, ContainerStatusCard)]
    assert len(cards) == 1
    snapshot = cards[0].snapshot
    assert snapshot.id == next(iter(lab.containers.values())).id
    if case.name == "retryable-startup":
        check_restart_recommendation(answer, snapshot.id)
    elif case.name == "crash-loop":
        _check_crash_loop(cards[0])
    elif case.name == "truncated-logs":
        assert snapshot.state == "running"
        assert any(row.logs.truncated for row in answer.widgets if isinstance(row, LogAnomalyCard))
    else:
        _check_causal_snapshot(snapshot, case)
    _check_uncertainty(answer, case)


def check_restart_recommendation(answer: DiagnosisResponse, container_id: str) -> None:
    """Require a grounded recommendation for the exact retryable container and its prepared Restart."""
    cards = [
        card for card in answer.widgets if isinstance(card, ContainerStatusCard) and card.snapshot.id == container_id
    ]
    assert len(cards) == 1, "Expected one status card for the retryable container"
    card = cards[0]
    snapshot = card.snapshot
    assert (snapshot.host, snapshot.state, snapshot.exit_code, snapshot.oom_killed, snapshot.restart_count) == (
        "e2e",
        "exited",
        1,
        False,
        0,
    )
    recommendation = card.recommendation
    assert recommendation and recommendation.reason, "Expected a grounded Restart recommendation on the first answer"
    reason = recommendation.reason
    assert _RETRY_CONTEXT.search(reason) and _RETRY_PROGRESS.search(reason), reason
    assert any(
        _supports_retry(reference, container_id) for reference in answer.evidence if reference.id in card.evidence_ids
    ), "The status card must cite the observed retry condition for this container"
    action = _recommended_action(card)
    assert action is not None
    assert (action.operation, action.state, action.host, action.container_id, action.confirmation_required) == (
        "restart",
        "prepared",
        "e2e",
        container_id,
        True,
    )


def _supports_retry(reference: EvidenceRef, container_id: str) -> bool:
    """Accept only the retry condition observed in this container's retained logs."""
    if (reference.kind, reference.host, reference.container_id) != ("logs", "e2e", container_id):
        return False
    return any(RETRY_STARTUP_LOG in entry.message for entry in _LOG_BATCH.validate_python(reference.data).entries)


def _recommended_action(card: ContainerStatusCard) -> ActionView | None:
    """Look up the recommendation in the server-prepared actions on the same card."""
    recommendation = card.recommendation
    if recommendation is None:
        return None
    return next((action for action in card.actions if action.id == recommendation.action_id), None)


def _check_crash_loop(card: ContainerStatusCard) -> None:
    """Check real repeated failures and reject a Restart that cannot supply the missing setting."""
    assert card.snapshot.restart_count >= 2
    assert card.snapshot.state in {"running", "restarting", "exited"}
    action = _recommended_action(card)
    assert action is None or action.operation != "restart", "Restart cannot supply the missing required setting"


def _check_causal_snapshot(snapshot: ContainerSnapshot, case: Case) -> None:
    """Keep live process state and health facts independent from the semantic narrative assertions."""
    if case.causal_profile in {"running_unhealthy", "running_history", "running_no_healthcheck"}:
        assert snapshot.state == "running" and snapshot.restart_count == 0 and not snapshot.oom_killed
        assert snapshot.health == ("unhealthy" if case.causal_profile == "running_unhealthy" else None)
        if case.causal_profile == "running_no_healthcheck":
            assert snapshot.last_healthcheck is None
    elif case.causal_profile == "clean_shutdown":
        assert (snapshot.state, snapshot.exit_code, snapshot.oom_killed) == ("exited", 0, False)
    else:
        _check_exited(snapshot, case)


def _check_exited(snapshot: ContainerSnapshot, case: Case) -> None:
    """Differentiate Docker-confirmed OOM from the same exit code without OOM evidence."""
    assert (snapshot.state, snapshot.exit_code) == ("exited", 137)
    assert snapshot.oom_killed is (case.name == "oom")
    assert snapshot.metrics.memory_usage_bytes is None
    assert snapshot.metrics.cpu_percent is None


def _check_uncertainty(answer: DiagnosisResponse, case: Case) -> None:
    """An unobserved exit reason must remain explicitly unresolved."""
    if case.name == "unknown-exit":
        assert answer.uncertain or (answer.cause and answer.cause.unknowns), "The exit reason is not established"


def _check_logs(answer: DiagnosisResponse, lab: ComposeLab) -> None:
    """Check actual per-container log content and provenance rather than model-authored wording."""
    containers = {row.id: row for row in lab.containers.values()}
    if lab.case.spelling == "unscoped":
        containers.update(lab.peers)
        containers.update(lab.standalone)
    cards = [row for row in answer.widgets if isinstance(row, LogAnomalyCard)]
    quiet = lab.case.causal_profile == "running_no_healthcheck"
    if not quiet and lab.case.name != "compose-healthy":
        assert cards, "The diagnosis omitted supported requested logs"
    for card in cards:
        assert card.host == "e2e" and card.container_id in containers
        _check_log_source(card, answer, lab.case.log_limits[0], allow_empty=quiet)
        raw = containers[card.container_id].logs(tail=_SOURCE_LOG_LINES).decode("utf-8", errors="replace")
        assert all(entry.message in raw for entry in card.logs.entries), "Log card contains unobserved content"


def _check_log_source(
    card: LogAnomalyCard, answer: DiagnosisResponse, max_lines: int, *, allow_empty: bool = False
) -> None:
    """Require bounded lines and exact-resource references for each log card."""
    sources = {row.id: row for row in answer.evidence}
    assert len(card.logs.entries) <= max_lines
    assert allow_empty or card.logs.entries
    assert any(sources[ref].kind == "logs" for ref in card.evidence_ids)
    assert all(sources[ref].container_id in {None, card.container_id} for ref in card.evidence_ids)
