from dataclasses import replace
from datetime import timedelta

import pytest

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.lifecycle import attach_lifecycle_summary, quiet_exact_observation
from docksight.application.views.schemas import (
    ActionRecommendation,
    ActionView,
    CauseAssessment,
    ContainerStatusCard,
    DiagnosisResponse,
)
from docksight.domain.actions import ActionState
from docksight.domain.runtime import LogBatch
from tests.fakes import snapshot


@pytest.mark.parametrize(
    ("code", "language", "prefix"),
    [
        (0, "English", "The process exited successfully with code 0."),
        (137, "English", "The process exited unsuccessfully with code 137."),
        (0, "Russian", "Процесс успешно завершился с кодом выхода 0."),  # noqa: RUF001
        (137, "Russian", "Процесс завершился с ненулевым кодом 137."),  # noqa: RUF001
    ],
)
def test_exit_outcome_uses_exact_observation_and_keeps_causal_assessment(code: int, language: str, prefix: str) -> None:
    item = replace(snapshot("exited"), exit_code=code)
    context = EvidenceContext(container_id=item.id)
    observation = context.record("container", item.host, {}, item)
    cause = CauseAssessment(immediate="The reason is unknown.", evidence_ids=[observation.id])
    answer = DiagnosisResponse(
        summary="Prior requests were observed.", uncertain=True, cause=cause, evidence=[], widgets=[]
    )

    attach_lifecycle_summary(answer, context, language, frozenset({observation.id}))

    assert answer.summary.startswith(prefix)
    assert answer.summary.endswith("Prior requests were observed.")
    assert answer.cause is cause and answer.uncertain
    assert answer.evidence == [observation]


def test_exit_outcome_does_not_use_stale_exit_after_a_newer_observation() -> None:
    previous = snapshot("exited")
    running = replace(previous, state="running", observed_at=previous.observed_at + timedelta(seconds=1))
    context = EvidenceContext(container_id=running.id)
    old = context.record("container", previous.host, {}, previous)
    new = context.record("container", running.host, {}, running)
    answer = DiagnosisResponse(summary="The container is running.", uncertain=False, evidence=[new], widgets=[])

    attach_lifecycle_summary(answer, context, "English", frozenset({old.id}))
    attach_lifecycle_summary(answer, context, "English", frozenset({old.id, new.id}))

    assert answer.summary == "The container is running."
    assert answer.evidence == [new]


def test_exit_outcome_keeps_maximum_length_model_summary_within_the_saved_answer_limit() -> None:
    item = snapshot("exited")
    context = EvidenceContext(container_id=item.id)
    observation = context.record("container", item.host, {}, item)
    answer = DiagnosisResponse(summary="x" * 2000, uncertain=True, evidence=[observation], widgets=[])

    attach_lifecycle_summary(answer, context, "English", frozenset({observation.id}))

    assert len(answer.summary) == 2000
    assert answer.summary.startswith("The process exited unsuccessfully with code 1. ")
    assert answer.summary.endswith("…")
    assert answer.evidence == [observation]


def test_exit_outcome_attributes_unknown_shutdown_initiator_to_docker_observations() -> None:
    item = replace(snapshot("exited"), exit_code=0)
    context = EvidenceContext(container_id=item.id)
    source = context.record("container", item.host, {}, item)
    answer = DiagnosisResponse(
        summary="An earlier application error appeared in logs.", uncertain=True, evidence=[], widgets=[]
    )

    attach_lifecycle_summary(answer, context, "English", frozenset({source.id}))

    assert "Docker's observations do not establish who or what initiated the stop." in answer.summary
    assert answer.summary.endswith("An earlier application error appeared in logs.")
    assert answer.uncertain


def test_quiet_summary_uses_observations_and_preserves_manually_available_actions() -> None:
    item = snapshot("running")
    context = EvidenceContext(container_id=item.id)
    status = context.record("container", item.host, {}, item)
    logs = context.record("logs", item.host, {}, item, LogBatch(()))
    action = ActionView(
        id="restart",
        host=item.host,
        container_id=item.id,
        operation="restart",
        expires_at=item.observed_at + timedelta(minutes=5),
        state=ActionState.PREPARED,
        message="Confirm restart.",
    )
    card = ContainerStatusCard(
        snapshot=item,
        evidence_ids=[status.id],
        actions=[action],
        recommendation=ActionRecommendation(action_id=action.id, reason="Verify liveness."),
    )
    answer = DiagnosisResponse(summary="No probe is configured.", uncertain=True, evidence=[status], widgets=[card])

    attach_lifecycle_summary(answer, context, "English", frozenset({status.id, logs.id}))

    assert answer.summary == "The container is running. No healthcheck result was reported. Collected logs are empty."
    assert not answer.uncertain and answer.cause is None
    assert answer.evidence == [status, logs]
    observed_card = answer.widgets[0]
    assert isinstance(observed_card, ContainerStatusCard)
    assert observed_card.recommendation is None and observed_card.actions == [action]


@pytest.mark.parametrize("logs_from_current_run", [False, True])
def test_quiet_summary_preserves_an_observed_lifecycle_change(logs_from_current_run: bool) -> None:
    previous = snapshot("exited")
    current = replace(previous, state="running", observed_at=previous.observed_at + timedelta(seconds=1))
    context = EvidenceContext(container_id=current.id)
    context.record("container", previous.host, {}, previous)
    status = context.record("container", current.host, {}, current)
    logs = context.record("logs", current.host, {}, current if logs_from_current_run else previous, LogBatch(()))

    assert not quiet_exact_observation(context, frozenset({status.id, logs.id}))
