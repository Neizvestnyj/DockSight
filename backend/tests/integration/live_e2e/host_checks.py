import re
from collections.abc import Mapping
from typing import Final

from docker.models.containers import Container

from docksight.application.views.schemas import (
    ComposeStackCard,
    ContainerStatusCard,
    DiagnosisResponse,
    GroupLogResult,
    HostInspection,
    LogAnomalyCard,
)
from tests.integration.live_e2e.lab import ComposeLab

_LOG_TERM: Final = re.compile(r"\b(?:logs?|journals?|лог\w*|журнал\w*)\b", re.I)
_SUMMARY_CLAUSES: Final = re.compile(r"[.!?;\n]+")
_COVERAGE_LIMIT: Final = re.compile(
    r"\b(?:unread|unchecked|uncollected|skipped|unavailable|not all)\b"
    r"|\b(?:log\s+reads?\s+(?:failed|timed\s+out)|failed\s+to\s+(?:read|retrieve|collect))\b"
    r"|\b(?:coverage\s+(?:is\s+)?(?:limited|incomplete)|(?:limited|incomplete)\s+(?:log\s+)?coverage)\b"
    r"|\bnot\s+(?:be\s+)?(?:read|checked|collected|available|reviewed|retrieved)\b"
    r"|\b(?:only.{0,60}\b(?:read|checked|collected|retrieved)|(?:read|checked|collected|retrieved).{0,60}\bonly)\b"
    r"|\b\u043d\u0435\s+(?:бы(?:л|ла|ли|ло)\s+)?(?:все|прочит\w*|провер\w*|собран\w*|получ\w*|изуч\w*)\b"
    r"|\b(?:недоступ\w*|пропущ\w*|неполн\w*|не\s+удался)\b"
    r"|\b\u043d\u0435\s+удалось\s+(?:прочит\w*|провер\w*|\u0441\u043e\u0431\u0440\w*|получ\w*|изуч\w*)\b"
    r"|\b(?:только.{0,60}\b(?:прочит|провер|собран|получ|изуч)\w*"
    r"|(?:прочит|провер|собран|получ|изуч)\w*.{0,60}\bт\u043eльк\u043e)\b",
    re.I,
)


def check_host_log_limit_narrative(answer: DiagnosisResponse) -> None:
    """Require the summary to acknowledge unfinished or failed log reads when they remain."""
    overview = answer.host_overview
    assert overview is not None
    if any(row.state != "collected" for row in overview.logs):
        clauses = _SUMMARY_CLAUSES.split(answer.summary)
        assert any(_LOG_TERM.search(clause) and _COVERAGE_LIMIT.search(clause) for clause in clauses), answer.summary


def check_host(answer: DiagnosisResponse, lab: ComposeLab) -> None:
    """Compare the bounded overview to Docker facts across owned projects and an ungrouped failure."""
    overview = answer.host_overview
    assert overview is not None and answer.group is None
    containers = {row.id: row for row in (*lab.containers.values(), *lab.peers.values(), *lab.standalone.values())}
    assert lab.peers and lab.standalone
    assert (overview.host, overview.total, overview.truncated, overview.discovery_code) == (
        "e2e",
        len(containers),
        False,
        None,
    )
    assert overview.running == sum(row.attrs["State"]["Status"] == "running" for row in containers.values())
    failed = {key for key, row in containers.items() if row.attrs["State"]["Status"] == "exited"}
    assert overview.attention == len(failed)
    assert {row.container_id for row in overview.members} == containers.keys()
    assert {(row.kind, row.name) for row in overview.targets} == {
        ("compose", lab.project),
        ("compose", lab.peer_project),
    }
    references = {row.id: row for row in answer.evidence}
    primary = references[overview.evidence_id]
    assert (primary.kind, primary.host, primary.container_id) == ("host", "e2e", None)
    _check_members(answer, containers, failed)
    _check_logs(answer, failed)
    _check_widgets(answer, set(containers))


def _check_members(answer: DiagnosisResponse, containers: Mapping[str, Container], failed: set[str]) -> None:
    """Require each host row to reproduce its actual identity, state, health and canonical group."""
    assert answer.host_overview is not None
    for member in answer.host_overview.members:
        observed = containers[member.container_id]
        state = observed.attrs["State"]
        assert (member.name, member.state, member.exit_code, member.oom_killed, member.restart_count) == (
            observed.name,
            state["Status"],
            state["ExitCode"],
            state["OOMKilled"],
            observed.attrs["RestartCount"],
        )
        assert member.health == state.get("Health", {}).get("Status")
        expected_project = observed.labels.get("com.docker.compose.project")
        if expected_project is None:
            assert member.group is None
        else:
            assert member.group is not None
            assert (member.group.kind, member.group.name) == ("compose", expected_project)
        assert member.attention is (member.container_id in failed)


def _check_logs(answer: DiagnosisResponse, failed: set[str]) -> None:
    """Require one host-wide log budget, exact evidence provenance and retained server detail cards."""
    assert answer.host_overview is not None
    collected = _check_log_coverage(answer.host_overview, failed)
    references = {row.id: row for row in answer.evidence}
    for result in collected:
        assert result.evidence_id is not None
        reference = references[result.evidence_id]
        assert (reference.kind, reference.container_id) == ("logs", result.container_id)
    collected_ids = {row.container_id for row in collected}
    assert collected_ids <= {row.snapshot.id for row in answer.widgets if isinstance(row, ContainerStatusCard)}
    assert collected_ids <= {row.container_id for row in answer.widgets if isinstance(row, LogAnomalyCard)}


def _check_log_coverage(overview: HostInspection, failed: set[str]) -> list[GroupLogResult]:
    """Require explicit skipped coverage while accepting a later successful model-requested fifth read."""
    results = overview.logs
    identities = {row.container_id for row in results}
    assert failed <= identities
    assert len(results) == len(identities)
    collected = [row for row in results if row.state == "collected"]
    attempted = sum(row.container_id in failed and row.state != "not_collected" for row in results)
    assert attempted >= min(4, len(failed))
    names = {row.container_id: row.name for row in overview.members}
    assert identities <= names.keys()
    for result in results:
        assert result.name == names[result.container_id]
        _check_log_outcome(result, failed)
    return collected


def _check_log_outcome(result: GroupLogResult, review: set[str]) -> None:
    """Keep failures and automatic skips explicit without assigning evidence to unread logs."""
    if result.state == "failed":
        assert result.code and result.evidence_id is None
    elif result.state == "not_collected":
        assert result.container_id in review
        assert (result.code, result.evidence_id) == ("host_log_limit", None)


def _check_widgets(answer: DiagnosisResponse, ids: set[str]) -> None:
    """Reject foreign host, container and group cards even when their own references are syntactically valid."""
    assert answer.host_overview is not None
    targets = {(row.kind, row.name) for row in answer.host_overview.targets}
    for card in answer.widgets:
        if isinstance(card, ComposeStackCard):
            assert card.host == "e2e"
            assert all((row.kind, row.name) in targets for row in card.stacks)
        elif isinstance(card, ContainerStatusCard):
            _check_status(card, answer, ids)
        else:
            assert card.host == "e2e" and card.container_id in ids


def _check_status(card: ContainerStatusCard, answer: DiagnosisResponse, ids: set[str]) -> None:
    """Keep a status card's exact identity aligned with its source observations."""
    references = {row.id: row for row in answer.evidence}
    assert card.snapshot.id in ids and card.snapshot.host == "e2e"
    assert card.evidence_ids
    assert all(references[ref].container_id in {None, card.snapshot.id} for ref in card.evidence_ids)
    assert answer.host_overview is not None
    member = next(row for row in answer.host_overview.members if row.container_id == card.snapshot.id)
    assert (card.snapshot.state, card.snapshot.exit_code, card.snapshot.oom_killed, card.snapshot.restart_count) == (
        member.state,
        member.exit_code,
        member.oom_killed,
        member.restart_count,
    )
    assert card.snapshot.health == member.health
