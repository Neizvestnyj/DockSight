from dataclasses import replace
from datetime import timedelta

import pytest

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.restart_review import RestartCandidate, RestartReview, restart_candidates
from docksight.application.views.schemas import ActionRecommendation, ActionView, ContainerStatusCard
from docksight.domain.actions import PreparedAction
from docksight.domain.runtime import LogBatch, LogEntry
from tests.fakes import snapshot


def test_restart_candidates_exclude_cumulative_log_lines_from_previous_runs() -> None:
    item = snapshot()
    assert item.started_at is not None
    context = EvidenceContext(container_id=item.id)
    context.record("container", item.host, {}, item)
    batch = LogBatch(
        (
            LogEntry("An earlier start saved a checkpoint.", item.started_at - timedelta(seconds=1)),
            LogEntry("The timestamp of this message is unknown."),
            LogEntry("The current run stopped.", item.started_at),
        )
    )
    logs = context.record("logs", item.host, {}, item, batch)
    last = replace(item, observed_at=item.observed_at + timedelta(seconds=1))
    stats = context.record("stats", item.host, {}, last)

    assert restart_candidates(context) == (
        RestartCandidate(last, stats.id, logs.id, ("The current run stopped.",), False),
    )


def test_a_newer_running_stats_observation_disqualifies_a_failed_restart_candidate() -> None:
    item = snapshot("exited")
    context = EvidenceContext(container_id=item.id)
    context.record("container", item.host, {}, item)
    batch = LogBatch((LogEntry("Setup saved a checkpoint.", item.observed_at),))
    context.record("logs", item.host, {}, item, batch)
    context.record(
        "stats", item.host, {}, replace(item, state="running", observed_at=item.observed_at + timedelta(seconds=1))
    )

    assert not restart_candidates(context)


@pytest.mark.parametrize("complete", [False, True])
def test_negative_review_only_overrides_a_recommendation_with_a_complete_excerpt(complete: bool) -> None:
    item = snapshot()
    action = ActionView.from_prepared(
        PreparedAction("restart", "alice", item.host, item.id, "restart", item.fingerprint, item.observed_at)
    )
    recommendation = ActionRecommendation(action_id=action.id, reason="Resume initialization from a saved checkpoint.")
    card = ContainerStatusCard(
        snapshot=item, evidence_ids=["e1", "e2"], actions=[action], recommendation=recommendation
    )
    candidate = RestartCandidate(item, "e1", "e2", ("Initialization stopped.",), complete)

    reviewed = RestartReview("English", {item.id: (candidate, None)}).apply(card)

    assert reviewed.recommendation == (None if complete else recommendation)
    assert reviewed.actions == [action]
