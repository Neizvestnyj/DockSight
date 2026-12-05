import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from docksight.application.investigations.contracts import ContextHistory, ContextPair, SavedTurn
from docksight.application.views.schemas import ContainerStatusCard
from tests.integration.live_e2e.cases import Case, Language
from tests.integration.live_e2e.checks import check_diagnosis, check_restart_recommendation
from tests.integration.live_e2e.host_checks import check_host_log_limit_narrative
from tests.integration.live_e2e.lab import ComposeLab
from tests.integration.live_e2e.reports import report_path
from tests.integration.live_e2e.server import live_api

pytestmark = [pytest.mark.live, pytest.mark.docker]


def _seed_history(path: Path, identity: str) -> None:
    """Start from a deterministic long history without generating unrelated setup diagnoses."""
    past_questions = "Earlier operator questions covered startup and health status. " * 108
    early = tuple(
        ContextPair(
            question=f"Historical turn {index}. {past_questions}",
            summary="The previous process exited. Its dependency state was unknown.",
        )
        for index in range(3)
    )
    recent = (
        ContextPair(
            question="Remember operator reference ops-note-larch-17 for our follow-up.",
            summary="The operator's reference code is ops-note-larch-17.",
        ),
        ContextPair(
            question="What does our earlier reference identify?",
            summary="ops-note-larch-17 identifies the operator's previous diagnostic notes.",
        ),
    )
    history = ContextHistory(pairs=(*early, *recent))
    with closing(sqlite3.connect(path, autocommit=True)) as connection:
        connection.execute("UPDATE investigations SET context = ? WHERE id = ?", (history.model_dump_json(), identity))


def _observe(
    api: httpx.Client,
    identity: str,
    container_id: str | None,
    query: str,
    revision: int,
) -> list[SavedTurn]:
    """Attach once to the accepted turn while its revisioned usage is published."""
    params = {"include_context_budget": True}
    accepted = api.post(
        f"/api/v1/investigations/{identity}/turns",
        params=params,
        json={
            "kind": "question",
            "submission_id": str(uuid4()),
            "expected_revision": revision,
            "query": query,
            "target": {"kind": "container", "id": container_id, "name": "backend"} if container_id else None,
        },
    )
    assert accepted.status_code == 202, accepted.text
    turn_id = accepted.json()["snapshot"]["id"]
    with api.stream("GET", f"/api/v1/turns/{turn_id}/events", params=params) as response:
        assert response.status_code == 200
        return [SavedTurn.model_validate_json(row[6:]) for row in response.iter_lines() if row.startswith("data: ")]


def test_live_tight_context_keeps_follow_up(
    lab: ComposeLab,
    model_name: str,
    model_endpoint: str,
    tmp_path: Path,
    artifacts: Path,
) -> None:
    """Observe a real recap, a bounded Ollama answer, and historical context on the next turn."""
    path = tmp_path / "context.sqlite3"
    with live_api(
        lab,
        model_name,
        model_endpoint,
        context_length=12288,
        max_output_tokens=1536,
        state_path=path,
    ) as api:
        identity = str(uuid4())
        created = api.post("/api/v1/investigations", json={"id": identity, "host": "e2e"})
        assert created.status_code == 201
        _seed_history(path, identity)
        container_id = lab.containers["backend"].id
        query = "Diagnose the selected container using current observations."
        snapshots = _observe(api, identity, container_id, query, 0)
        (artifacts / "tight-context.json").write_text(
            json.dumps([row.model_dump(mode="json") for row in snapshots], ensure_ascii=False), encoding="utf-8"
        )
        assert snapshots[-1].state == "completed", snapshots[-1].error
        budgets = [row.context_budget for row in snapshots if row.context_budget is not None]
        assert any(row.state == "compacting" for row in budgets)
        assert any(row.last_context_change and row.last_context_change.kind == "summarized" for row in budgets)
        final = budgets[-1]
        assert final.measurement == "provider" and final.window_tokens == 12288
        assert final.used_tokens is not None and final.used_tokens < final.window_tokens
        follow_up = _observe(
            api,
            identity,
            container_id,
            "What was the earlier operator reference code? Include its exact value in your summary, "
            "then state the current condition of the selected container.",
            1,
        )[-1]
        assert follow_up.state == "completed", follow_up.error
        assert follow_up.answer and "ops-note-larch-17" in follow_up.answer.summary


def test_live_host_overview_context(
    lab: ComposeLab,
    case: Case,
    language: Language,
    model_name: str,
    model_endpoint: str,
    artifacts: Path,
) -> None:
    """Observe the first host diagnosis, grounded Restart and provider usage through the saved-turn HTTP path."""
    with live_api(lab, model_name, model_endpoint, context_length=16384) as api:
        identity = str(uuid4())
        created = api.post("/api/v1/investigations", json={"id": identity, "host": "e2e"})
        assert created.status_code == 201, created.text
        query = case.query(lab.project, "", language)
        final = _observe(api, identity, None, query, 0)[-1]
    report_path(artifacts, model_name, case, language, "saved-turn").write_text(
        final.model_dump_json(indent=2), encoding="utf-8"
    )
    assert final.state == "completed", final.error
    budget = final.context_budget
    assert budget and budget.measurement == "provider" and budget.window_tokens == 16384
    assert budget.used_tokens is not None and budget.used_tokens < budget.window_tokens
    answer = final.answer
    assert answer and answer.host_overview and answer.host_overview.total == 26
    check_diagnosis(answer, lab, case, language)
    check_host_log_limit_narrative(answer)
    retry_target = lab.containers["bootstrap-retry"].id
    check_restart_recommendation(answer, retry_target)
    recommended = [
        row.snapshot.id for row in answer.widgets if isinstance(row, ContainerStatusCard) and row.recommendation
    ]
    assert recommended == [retry_target], "Only the retryable container has evidence for a useful operation"
