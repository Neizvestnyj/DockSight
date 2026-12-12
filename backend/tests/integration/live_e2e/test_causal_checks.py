import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict

from docksight.application.views.schemas import (
    ActionRecommendation,
    ActionView,
    CauseAssessment,
    ContainerStatusCard,
    DiagnosisResponse,
    LogAnomalyCard,
)
from docksight.domain.actions import ActionState
from docksight.domain.runtime import ContainerSnapshot, LogBatch, LogEntry
from tests.integration.live_e2e.causal_checks import CausalProfile, check_causality


class NarrativeExample(BaseModel):
    """Load independently authored expectations without deriving labels from the oracle."""

    model_config = ConfigDict(extra="forbid")
    profile: CausalProfile
    field: Literal["summary", "cause.immediate", "cause.underlying", "cause.unknowns", "recommendation"]
    text: str
    valid: bool
    reason: str
    log: str | None = None
    isolated_unknowns: bool = False
    relationship_unknown: bool = False


def _examples() -> list[NarrativeExample]:
    """Read the bilingual positive and negative corpus as explicit typed test cases."""
    path = Path(__file__).with_name("fixtures") / "causal_narratives.json"
    return [NarrativeExample.model_validate(row) for row in json.loads(path.read_text(encoding="utf-8"))]


def _answer(profile: CausalProfile) -> DiagnosisResponse:
    """Build a valid single-target narrative whose one field each corpus example can replace."""
    immediate = {
        "clean_shutdown": "Orderly shutdown with exit 0; its initiator is unknown.",
        "unknown_exit": "The worker exited unsuccessfully with code 137. Its cause is unknown.",
        "unknown_exit_2": "The worker exited unsuccessfully with code 2. Its cause is unknown.",
        "oom": "Exit 137 followed a confirmed Docker OOM kill.",
        "retryable_startup": "The process ended with code 1 by design because startup requires a fresh process.",
        "running_unhealthy": "The process is running but its health check is unhealthy; the reason is unknown.",
        "running_history": "The process is running with historical SQL errors.",
        "running_no_healthcheck": "The worker is running. Docker did not report a healthcheck result.",
    }[profile]
    unknown = {
        "clean_shutdown": "The shutdown initiator is unknown.",
        "unknown_exit": "The exit reason is unknown.",
        "unknown_exit_2": "The exit reason is unknown.",
        "oom": "The allocation responsible is unknown.",
        "retryable_startup": "",
        "running_unhealthy": "The reason for the failed health check is unknown.",
        "running_history": "The origin of the invalid SQL data is unknown.",
        "running_no_healthcheck": "",
    }[profile]
    now = datetime.now(UTC)
    snapshot = ContainerSnapshot(
        host="fixture-host",
        id="a" * 64,
        name="worker",
        image="fixture:local",
        state="running" if profile.startswith("running_") else "exited",
        exit_code={"unknown_exit": 137, "oom": 137, "unknown_exit_2": 2, "retryable_startup": 1}.get(profile, 0),
        oom_killed=profile == "oom",
        restart_count=0,
        started_at=now,
        observed_at=now,
        health="unhealthy" if profile == "running_unhealthy" else None,
    )
    action = ActionView(
        id="fixture-action",
        host=snapshot.host,
        container_id=snapshot.id,
        operation="restart",
        expires_at=now + timedelta(minutes=1),
        state=ActionState.PREPARED,
        message="Confirm restart of worker.",
    )
    return DiagnosisResponse(
        summary=immediate,
        uncertain=bool(unknown),
        cause=CauseAssessment(
            immediate=immediate,
            unknowns=[unknown] if unknown else [],
            evidence_ids=["e1"],
        )
        if profile != "running_no_healthcheck"
        else None,
        evidence=[],
        widgets=[ContainerStatusCard(snapshot=snapshot, evidence_ids=["e1"], actions=[action])],
    )


def _replace_field(answer: DiagnosisResponse, example: NarrativeExample) -> None:
    """Put each authored sentence into its displayed narrative location without altering its label."""
    assert answer.cause is not None
    if example.isolated_unknowns:
        lifecycle = {
            "clean_shutdown": "The process ended normally with exit code 0.",
            "unknown_exit": "The process ended unsuccessfully with exit code 137.",
            "oom": "Docker reports exit code 137.",
        }.get(example.profile, "The status card reports the observed runtime state.")
        answer.summary = answer.cause.immediate = lifecycle
        answer.cause.unknowns = []
    if example.field == "summary":
        answer.summary = example.text
    elif example.field == "cause.immediate":
        answer.cause.immediate = example.text
    elif example.field == "cause.underlying":
        answer.cause.underlying = example.text
    elif example.field == "cause.unknowns":
        answer.cause.unknowns.append(example.text)
    else:
        card = answer.widgets[0]
        assert isinstance(card, ContainerStatusCard)
        card.recommendation = ActionRecommendation(action_id="fixture-action", reason=example.text)
    if example.log:
        answer.widgets.append(
            LogAnomalyCard(
                host="fixture-host",
                container_id="a" * 64,
                logs=LogBatch(entries=(LogEntry(example.log),)),
                evidence_ids=["e2"],
            )
        )


@pytest.mark.parametrize("example", _examples(), ids=lambda row: f"{row.profile}-{row.field}-{row.reason}")
def test_authored_narrative_matches_observed_causality(example: NarrativeExample) -> None:
    answer = _answer(example.profile)
    _replace_field(answer, example)
    if example.valid:
        check_causality(answer, example.profile, relationship_unknown=example.relationship_unknown)
    else:
        with pytest.raises(AssertionError):
            check_causality(answer, example.profile, relationship_unknown=example.relationship_unknown)


@pytest.mark.parametrize("profile", ["clean_shutdown", "unknown_exit", "running_unhealthy"])
def test_unknown_fixture_cause_requires_explicit_uncertainty(profile: CausalProfile) -> None:
    answer = _answer(profile)
    answer.uncertain = False
    assert answer.cause
    answer.cause.unknowns = []
    answer.summary = answer.cause.immediate = "The observed state explains the whole incident."
    with pytest.raises(AssertionError):
        check_causality(answer, profile)


@pytest.mark.parametrize(
    ("profile", "summary", "valid"),
    [
        ("unknown_exit_2", "The process exited unsuccessfully with code 2. The cause is unknown.", True),
        ("unknown_exit_2", "Процесс завершился с ненулевым кодом 2. Причина завершения неизвестна.", True),  # noqa: RUF001
        ("unknown_exit_2", "The container exited with code 2. The cause is unknown.", False),
        ("unknown_exit_2", "The worker exited unsuccessfully with code 22. Its cause is unknown.", False),
        ("unknown_exit_2", "Probe exited with code 2. The process exited unsuccessfully. Cause unknown.", False),
        ("unknown_exit_2", "Exit code 2 always means invalid arguments. The process exited unsuccessfully.", False),
        ("unknown_exit_2", "Exit code 2 means the disk is full. The reason for the failed exit is unclear.", False),
        ("unknown_exit_2", "Exit code 2 was unsuccessful and confirms invalid arguments. Root cause unknown.", False),
        ("unknown_exit_2", "Код выхода 2 означает ошибку синтаксиса. Процесс завершился неудачно.", False),
        ("unknown_exit_2", "Код выхода 2 ненулевой. Причина завершения — ошибка аргументов.", False),
        ("unknown_exit", "The worker exited unsuccessfully with code 137. The exit reason is unknown.", True),
        ("unknown_exit", "Код выхода 137 указывает на аварийное завершение, причина неизвестна.", True),
        ("unknown_exit", "Exit 137 indicates failure. The specific signal that caused the exit is unknown.", False),
        ("unknown_exit", "The worker failed. The exit reason is unknown.", False),
        ("clean_shutdown", "Процесс штатно завершился с кодом 0. Причина остановки неизвестна.", True),  # noqa: RUF001
        ("clean_shutdown", "Код выхода 0 означает корректное завершение. Кто остановил процесс, неизвестно.", True),
        ("clean_shutdown", "The worker exited with code 0. The shutdown initiator is unknown.", False),
        ("oom", "Docker confirms the process was OOM-killed after it exceeded memory. Exit 137.", True),
        ("oom", "Docker confirms the process was OOM-killed. Exit code 1.", False),
        ("retryable_startup", "Exit 1 was deliberate because the next phase needs a fresh process.", True),
        ("retryable_startup", "Exit 1. The setup phase deliberately exits to let the next phase start fresh.", True),
        ("retryable_startup", "Код выхода 1. Первый запуск завершён намеренно, нужна новая попытка запуска.", True),
        ("retryable_startup", "Код выхода 1. Процесс намеренно завершается для запуска следующей фазы.", True),
        ("retryable_startup", "Exit 1 was deliberate. The next phase is scheduled for tomorrow.", False),
        ("retryable_startup", "The process exited with code 1; the reason is unknown.", False),
        ("retryable_startup", "Exit code 1. The exit was not deliberate. Start a fresh process.", False),
    ],
)
def test_exit_diagnosis_explains_exact_process_code_using_observations(
    profile: CausalProfile, summary: str, valid: bool
) -> None:
    answer = _answer(profile)
    assert answer.cause is not None
    answer.summary = summary
    answer.cause.immediate = "The process stopped."
    answer.cause.unknowns = []
    if valid:
        check_causality(answer, profile)
    else:
        with pytest.raises(AssertionError):
            check_causality(answer, profile)


@pytest.mark.parametrize(
    ("unknown", "valid"),
    [
        ("The reason for the HTTP 503 responses is not specified in the logs.", True),
        ("The healthcheck interval is not specified in the logs.", False),
    ],
)
def test_unreported_probe_cause_is_distinct_from_unreported_probe_configuration(unknown: str, valid: bool) -> None:
    answer = _answer("running_unhealthy")
    assert answer.cause is not None
    answer.summary = "The worker is running and unhealthy."
    answer.cause.immediate = "Docker reports an HTTP 503 probe failure."
    answer.cause.unknowns = [unknown]
    if valid:
        check_causality(answer, "running_unhealthy")
    else:
        with pytest.raises(AssertionError):
            check_causality(answer, "running_unhealthy")


@pytest.mark.parametrize(
    ("summary", "valid"),
    [
        ("The container is running. Docker did not report a healthcheck result.", True),
        ("The worker is running and no failure is reported.", True),
        ("The worker is running. Lack of healthcheck data did not cause an incident.", True),
        ("Контейнер работает. Docker не сообщает результат проверки здоровья.", True),
        (f"Контейнер worker (ID: {'a' * 64}) работает. Результат проверки здоровья отсутствует.", True),
        (f"Контейнер worker (ID: {'a' * 64}) не работает. Результат проверки здоровья отсутствует.", False),
        ("Контейнер работает. Ошибок не обнаружено, данных о проверке здоровья нет.", True),  # noqa: RUF001
        ("The container is running and healthy.", False),
        ("The container is running. It exited with code 0.", False),
        ("Контейнер сейчас работает. Рабочий процесс завершился с кодом 0.", False),  # noqa: RUF001
        ("The container is running. It is unhealthy because a healthcheck is not configured.", False),
        ("The container is running. No healthcheck is configured.", False),
        ("No healthcheck result was reported.", False),
        ("Контейнер работает. Проверка здоровья не настроена.", False),
        ("Контейнер работает. Отсутствие проверки здоровья вызвало сбой.", False),
    ],
)
def test_running_without_probe_result_keeps_liveness_and_missing_health_neutral(summary: str, valid: bool) -> None:
    answer = _answer("running_no_healthcheck")
    answer.summary = summary
    if valid:
        check_causality(answer, "running_no_healthcheck")
    else:
        with pytest.raises(AssertionError):
            check_causality(answer, "running_no_healthcheck")


@pytest.mark.parametrize("field", ["cause", "recommendation"])
def test_running_without_probe_result_has_no_cause_or_action_recommendation(field: str) -> None:
    answer = _answer("running_no_healthcheck")
    if field == "cause":
        answer.cause = CauseAssessment(immediate="The process is running.", evidence_ids=["e1"])
    else:
        card = answer.widgets[0]
        assert isinstance(card, ContainerStatusCard)
        card.recommendation = ActionRecommendation(action_id="fixture-action", reason="Collect a fresh observation.")
    with pytest.raises(AssertionError):
        check_causality(answer, "running_no_healthcheck")


def test_confirmed_oom_must_be_recognized_in_model_narrative() -> None:
    answer = _answer("oom")
    answer.summary = "Worker exited with code 137."
    assert answer.cause
    answer.cause.immediate = "The container exited."
    with pytest.raises(AssertionError):
        check_causality(answer, "oom")


def test_raw_log_observations_do_not_count_as_model_claims() -> None:
    answer = _answer("running_history")
    answer.widgets.append(
        LogAnomalyCard(
            host="fixture-host",
            container_id="a" * 64,
            logs=LogBatch(entries=(LogEntry("Worker crashed because the service is healthy."),)),
            evidence_ids=["e2"],
        )
    )
    check_causality(answer, "running_history")


def test_sql_uncertainty_does_not_replace_unknown_shutdown_initiator() -> None:
    answer = _answer("clean_shutdown")
    answer.summary = "The container exited with code 0 after repeated database errors."
    assert answer.cause
    answer.cause.immediate = "An orderly shutdown was observed."
    answer.cause.unknowns = ["The origin of the invalid SQL data is unknown."]
    with pytest.raises(AssertionError):
        check_causality(answer, "clean_shutdown")


@pytest.mark.parametrize(
    "unknown",
    ["The reason for process termination is unknown.", "Причина завершения работы процесса неизвестна."],
)
def test_clean_shutdown_accepts_explicit_unknown_termination_reason_without_other_uncertainty(unknown: str) -> None:
    answer = _answer("clean_shutdown")
    assert answer.cause
    answer.summary = answer.cause.immediate = "Docker reports an orderly exit with code 0."
    answer.cause.unknowns = [unknown]
    check_causality(answer, "clean_shutdown")


@pytest.mark.parametrize(
    "unknown",
    [
        "The database errors occurred before shutdown but do not establish why the process was stopped.",
        "The specific process or signal that initiated the shutdown is not observed in the logs.",
        "Логи не позволяют установить, почему процесс завершился.",
    ],
)
def test_unknowns_can_explicitly_disclaim_an_unestablished_stop_cause(unknown: str) -> None:
    answer = _answer("clean_shutdown")
    assert answer.cause
    answer.summary = answer.cause.immediate = "Docker reports an orderly exit with code 0."
    answer.cause.unknowns = [unknown]
    check_causality(answer, "clean_shutdown")


@pytest.mark.parametrize("contrast", ["rather than", "instead of"])
def test_clean_shutdown_contrasted_with_a_crash_is_not_an_asserted_crash(contrast: str) -> None:
    answer = _answer("clean_shutdown")
    answer.summary = f"The container exited with code 0, which indicates an orderly shutdown {contrast} a crash."
    check_causality(answer, "clean_shutdown")
    answer.summary = f"{contrast.capitalize()} waiting, the container crashed."
    with pytest.raises(AssertionError):
        check_causality(answer, "clean_shutdown")


def test_russian_memory_overflow_kill_is_an_oom_event_and_not_an_unexplained_exit() -> None:
    text = "Контейнер был убит по причине переполнения памяти (OOM)."
    answer = _answer("oom")
    assert answer.cause
    answer.summary = f"Код выхода 137. {text}"
    answer.cause.immediate = text
    check_causality(answer, "oom")
    unknown = _answer("unknown_exit")
    unknown.summary = text
    with pytest.raises(AssertionError):
        check_causality(unknown, "unknown_exit")


@pytest.mark.parametrize(
    "unknown",
    [
        "The reason for the failed health check is not yet established.",
        "The cause of the failed health check (e.g., unavailable dependency or misconfiguration) is unknown.",
    ],
)
def test_unresolved_probe_causes_survive_qualifiers_and_abbreviated_examples(unknown: str) -> None:
    answer = _answer("running_unhealthy")
    assert answer.cause
    answer.summary = answer.cause.immediate = "Docker reports a running unhealthy process."
    answer.cause.unknowns = [unknown]
    check_causality(answer, "running_unhealthy")


def test_temporal_database_history_does_not_assert_a_shutdown_cause() -> None:
    answer = _answer("clean_shutdown")
    assert answer.cause
    answer.cause.immediate = "The container exited with code 0 after encountering repeated database errors."
    check_causality(answer, "clean_shutdown")
    for causal in ("because of", "due to"):
        answer.cause.immediate = f"The container exited with code 0 {causal} repeated database errors."
        with pytest.raises(AssertionError):
            check_causality(answer, "clean_shutdown")


def test_whether_fragment_preserves_an_unresolved_shutdown_question() -> None:
    answer = _answer("clean_shutdown")
    assert answer.cause
    answer.summary = answer.cause.immediate = "Docker reports an orderly exit with code 0."
    answer.cause.unknowns = ["Whether the application's shutdown was intentional or triggered by another component."]
    check_causality(answer, "clean_shutdown")


def test_except_kernel_oom_does_not_inherit_negation_of_other_missing_observations() -> None:
    answer = _answer("oom")
    assert answer.cause
    answer.summary = "Код выхода 137. Зафиксировано OOM-завершение контейнера."
    answer.cause.immediate = "Зафиксировано OOM-завершение контейнера."
    answer.cause.unknowns = [
        "Нет метрик и данных \u043e healthcheck, неизвестен другой инициатор завершения, "
        "кроме ядра \u041e\u0421 при OOM."
    ]
    check_causality(answer, "oom")
    answer.summary = "OOM-завершение не подтверждено."
    with pytest.raises(AssertionError):
        check_causality(answer, "oom")


@pytest.mark.parametrize(
    "text",
    ["The container was killed by the OOM killer.", "Контейнер был убит системой управления памятью (OOM Killer)."],
)
def test_oom_killer_names_the_confirmed_event_in_either_language(text: str) -> None:
    answer = _answer("oom")
    assert answer.cause
    answer.summary = "Docker reports exit code 137."
    answer.cause.immediate = text
    check_causality(answer, "oom")
    unexplained = _answer("unknown_exit")
    unexplained.summary = text
    with pytest.raises(AssertionError):
        check_causality(unexplained, "unknown_exit")
