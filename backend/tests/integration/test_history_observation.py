import asyncio
import json
import sqlite3
import threading
import time
from collections.abc import AsyncGenerator, Iterator, Sequence
from contextlib import ExitStack, aclosing, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from docksight.adapters.outbound.persistence.database import PersistentDatabase
from docksight.adapters.outbound.persistence.turns import SQLiteTurnStore
from docksight.application.diagnostics.trace import DiagnosticTrace
from docksight.application.diagnostics.use_case import Diagnostics
from docksight.application.events import ContextBudgetEvent, TurnEvent
from docksight.application.investigations.contracts import DiagnosticCommand, QuestionTurn, SavedTurn, StartTurn
from docksight.application.investigations.lifecycle import input_digest
from docksight.application.investigations.observations import TurnObservations
from docksight.application.ports.models import (
    InputAssessment,
    ModelContext,
    ModelLimits,
    ModelMessage,
    ModelReply,
    ToolSpec,
)
from docksight.application.redaction import Redactor
from docksight.bootstrap import Components, Settings, build_components
from docksight.domain.diagnostics import JsonObject
from docksight.main import create_app
from tests.fakes import FakeRuntime
from tests.http_server import http_server

TOKEN = "observer-token-at-least-24-characters"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


class BlockingModel:
    """Keep accepted generation in flight while actual HTTP observers attach and disconnect."""

    def __init__(self, final_usage: tuple[int | None, int | None] = (30, 0)) -> None:
        """Expose thread-safe test barriers without adding HTTP control routes."""
        self.started = threading.Event()
        self.release = asyncio.Event()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.calls = 0
        self.final_usage = final_usage

    def unblock(self) -> None:
        """Release generation from the HTTP test thread through its owning event loop."""
        assert self.loop is not None
        self.loop.call_soon_threadsafe(self.release.set)

    async def complete(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> ModelReply:
        """Block evidence generation until released, then return a valid bounded answer."""
        self.calls += 1
        self.loop = asyncio.get_running_loop()
        self.started.set()
        await self.release.wait()
        input_tokens, output_tokens = self.final_usage if schema is not None else (20, 5)
        return ModelReply(
            '{"summary":"Retained answer","uncertain":true,"evidence_ids":[],"widgets":[]}'
            if schema is not None
            else "Ready",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            context=ModelContext.shared_window(input_tokens, output_tokens, window_tokens=16384),
        )


def app_factory(path: Path, model: BlockingModel):
    """Bind all server state to a temporary file and the allocated first-party origin."""

    def create(origin: str) -> FastAPI:
        """Build one production-wired server with deterministic runtime and model ports."""
        settings = Settings(
            api_token=TOKEN, state_path=path, browser_origin=origin, cookie_secure=False, _env_file=None
        )
        runtime = FakeRuntime()
        components = build_components(settings, reader=runtime, writer=runtime, model=model)
        components.runner.shutdown_timeout = 0.01
        return create_app(settings, components)

    return create


def frame(lines: Iterator[str]) -> dict:
    """Read one SSE JSON data frame while skipping event names and heartbeats."""
    for line in lines:
        if line.startswith("data: "):
            return json.loads(line[6:])
    raise AssertionError("Stream closed before a data frame")


def submission(api: httpx.Client) -> tuple[str, dict[str, str | int]]:
    """Create an owned investigation and prepare a replayable question body."""
    identity = str(uuid4())
    assert api.post("/api/v1/investigations", json={"id": identity, "host": "local"}).status_code == 201
    return identity, {"kind": "question", "submission_id": str(uuid4()), "expected_revision": 0, "query": "Inspect"}


def accept(api: httpx.Client) -> tuple[str, str]:
    """Create an owned investigation and accept one question before observation."""
    identity, body = submission(api)
    response = api.post(f"/api/v1/investigations/{identity}/turns", json=body)
    assert response.status_code == 202
    return identity, response.json()["snapshot"]["id"]


def wait_terminal(api: httpx.Client, turn_id: str, *, include_budget: bool = False) -> dict:
    """Poll saved state with a bounded deadline without triggering generation or replay."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        saved = api.get(f"/api/v1/turns/{turn_id}", params={"include_context_budget": include_budget}).json()
        if saved["state"] != "running":
            return saved
        time.sleep(0.01)
    raise AssertionError("Retained diagnostic did not settle")


def test_snapshot_disconnect_observer_capacity_and_repeat_reads_keep_one_job(tmp_path: Path) -> None:
    model = BlockingModel()
    with (
        http_server(app_factory(tmp_path / "state.sqlite3", model)) as origin,
        httpx.Client(
            base_url=origin,
            headers=HEADERS,
            timeout=15,
        ) as api,
    ):
        identity, turn_id = accept(api)
        assert model.started.wait(2)
        live_lines: list[Iterator[str]] = []
        with ExitStack() as observers:
            for _ in range(4):
                response = observers.enter_context(api.stream("GET", f"/api/v1/turns/{turn_id}/events"))
                assert response.status_code == 200
                live_lines.append(response.iter_lines())
                assert frame(live_lines[-1])["id"] == turn_id
            with api.stream("GET", f"/api/v1/turns/{turn_id}/events") as denied:
                assert denied.status_code == 409
                assert json.loads(denied.read())["code"] == "turn_observer_capacity"
            assert api.delete(f"/api/v1/investigations/{identity}").json()["code"] == "turn_busy"
        assert api.get(f"/api/v1/turns/{turn_id}").json()["state"] == "running"
        assert api.get(f"/api/v1/investigations/{identity}").json()["active_turn_id"] == turn_id
        assert model.calls == 1
        model.unblock()
        saved = wait_terminal(api, turn_id)
        assert saved["state"] == "completed"
        for _ in range(3):
            assert api.get(f"/api/v1/turns/{turn_id}/events").status_code == 200
        assert model.calls == 2


@pytest.mark.parametrize("stream_kind", ["snapshot", "legacy"])
def test_revoked_cookie_detaches_real_observer_without_cancelling_job(tmp_path: Path, stream_kind: str) -> None:
    model = BlockingModel()
    with (
        http_server(app_factory(tmp_path / "state.sqlite3", model)) as origin,
        httpx.Client(
            base_url=origin,
            headers=HEADERS,
            timeout=15,
        ) as api,
        httpx.Client(base_url=origin, timeout=15) as browser,
    ):
        login = browser.post("/api/v1/auth/login", headers={**HEADERS, "Origin": origin}, json={})
        assert login.status_code == 200
        unsafe = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}
        if stream_kind == "snapshot":
            _, turn_id = accept(api)
            method, path, options = "GET", f"/api/v1/turns/{turn_id}/events", {}
        else:
            turn_id = ""
            method, path, options = (
                "POST",
                "/api/v1/chat/turns",
                {
                    "headers": unsafe,
                    "json": {"host": "local", "query": "Inspect"},
                },
            )
        with browser.stream(method, path, **options) as response:
            assert response.status_code == 200
            lines = response.iter_lines()
            first = frame(lines)
            turn_id = first["id"] if stream_kind == "snapshot" else first["turn_id"]
            assert model.started.wait(2)
            assert browser.post("/api/v1/auth/logout", headers=unsafe, json={}).status_code == 204
            list(lines)
        assert api.get(f"/api/v1/turns/{turn_id}").json()["state"] == "running"
        assert model.calls == 1
        model.unblock()
        assert wait_terminal(api, turn_id)["state"] == "completed"


def test_legacy_disconnect_keeps_accepted_work_and_submission_receipt(tmp_path: Path) -> None:
    model = BlockingModel()
    body = {"host": "local", "query": "Inspect", "submission_id": str(uuid4())}
    with (
        http_server(app_factory(tmp_path / "state.sqlite3", model)) as origin,
        httpx.Client(
            base_url=origin,
            headers=HEADERS,
            timeout=15,
        ) as api,
    ):
        with api.stream("POST", "/api/v1/chat/turns", json=body) as response:
            assert response.status_code == 200
            first = frame(response.iter_lines())
            assert model.started.wait(2)
        turn_id = first["turn_id"]
        assert api.get(f"/api/v1/turns/{turn_id}").json()["state"] == "running"
        model.unblock()
        assert wait_terminal(api, turn_id)["state"] == "completed"
        replay = api.post("/api/v1/chat/turns", json=body)
        assert frame(iter(replay.text.splitlines()))["turn_id"] == turn_id
        assert model.calls == 2


def test_explicit_stop_saves_one_terminal_winner_and_does_not_restart_on_observation(tmp_path: Path) -> None:
    model = BlockingModel()
    with (
        http_server(app_factory(tmp_path / "state.sqlite3", model)) as origin,
        httpx.Client(
            base_url=origin,
            headers=HEADERS,
            timeout=15,
        ) as api,
    ):
        _, turn_id = accept(api)
        assert model.started.wait(2)
        stopped = api.post(f"/api/v1/turns/{turn_id}/cancel")
        assert stopped.status_code == 200 and stopped.json()["state"] == "stopped"
        assert api.post(f"/api/v1/turns/{turn_id}/cancel").json() == stopped.json()
        observed = api.get(f"/api/v1/turns/{turn_id}/events")
        assert frame(iter(observed.text.splitlines()))["state"] == "stopped"
        assert model.calls == 1


@pytest.mark.parametrize(
    "input_tokens,output_tokens,used_tokens,measurement",
    [(30, 0, 30, "provider"), (0, 0, 0, "provider"), (30, None, None, "unavailable")],
)
def test_saved_snapshot_routes_opt_in_to_the_same_budget_after_disconnection(
    tmp_path: Path, input_tokens: int | None, output_tokens: int | None, used_tokens: int | None, measurement: str
) -> None:
    model = BlockingModel((input_tokens, output_tokens))
    opt_in = {"include_context_budget": True}
    with (
        http_server(app_factory(tmp_path / "state.sqlite3", model)) as origin,
        httpx.Client(base_url=origin, headers=HEADERS, timeout=15) as api,
    ):
        identity, body = submission(api)
        detail_path = f"/api/v1/investigations/{identity}"
        turns_path = f"{detail_path}/turns"
        accepted = api.post(turns_path, json=body, params=opt_in)
        assert accepted.status_code == 202
        snapshot = accepted.json()["snapshot"]
        turn_id = snapshot["id"]
        turn_path = f"/api/v1/turns/{turn_id}"
        assert snapshot["context_budget"] is None
        assert model.started.wait(2)
        with api.stream("GET", f"{turn_path}/events", params=opt_in) as stream:
            assert frame(stream.iter_lines())["context_budget"] is None

        model.unblock()
        terminal = wait_terminal(api, turn_id, include_budget=True)
        assert terminal["context_budget"] == {
            "used_tokens": used_tokens,
            "window_tokens": 16384,
            "scope": "total",
            "measurement": measurement,
            "state": "ready",
            "last_context_change": None,
        }
        final = next(step for step in terminal["trace"] if step["operation"] == "final_response")
        assert (final["input_tokens"], final["output_tokens"]) == (input_tokens, output_tokens)
        assert terminal["state"] == "completed" and model.calls == 2
        assert_snapshot_routes(api, detail_path, turns_path, turn_path, body, terminal)


def assert_snapshot_routes(
    api: httpx.Client, detail_path: str, turns_path: str, turn_path: str, body: dict[str, str | int], terminal: dict
) -> None:
    """Check all envelopes against the terminal snapshot and its compatible default projection."""
    for query in (None, {"include_context_budget": True}):
        expected = terminal.copy()
        if query is None:
            del expected["context_budget"]
        receipt = api.post(turns_path, json=body, params=query)
        assert receipt.status_code == 202 and receipt.json() == {"created": False, "snapshot": expected}
        assert api.get(detail_path, params=query).json()["turns"]["items"] == [expected]
        assert api.get(turns_path, params=query).json()["items"] == [expected]
        assert api.get(turn_path, params=query).json() == expected
        assert api.post(f"{turn_path}/cancel", params=query).json() == expected
        observed = api.get(f"{turn_path}/events", params=query)
        assert frame(iter(observed.text.splitlines())) == expected


class NativeCompactionModel(BlockingModel):
    """Emit one usable private compaction before returning a measured final answer."""

    async def complete(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> ModelReply:
        """Add private continuation only to the exploration response."""
        reply = await super().complete(messages, tools, schema)
        if schema is not None:
            assert any(message.native for message in messages)
            return reply
        block: JsonObject = {"type": "compaction", "encrypted_content": "private-opaque-compaction-sentinel"}
        return ModelReply(reply.content, native=(block,), context=reply.context, compaction=(block,))


def test_saved_snapshot_keeps_native_compaction_signal_with_later_provider_occupancy(tmp_path: Path) -> None:
    model = NativeCompactionModel()
    with (
        http_server(app_factory(tmp_path / "state.sqlite3", model)) as origin,
        httpx.Client(base_url=origin, headers=HEADERS, timeout=15) as api,
    ):
        _, turn_id = accept(api)
        assert model.started.wait(2)
        model.unblock()
        terminal = wait_terminal(api, turn_id, include_budget=True)
    assert terminal["state"] == "completed"
    assert terminal["context_budget"] == {
        "used_tokens": 30,
        "window_tokens": 16384,
        "scope": "total",
        "measurement": "provider",
        "state": "ready",
        "last_context_change": {
            "sequence": 1,
            "kind": "provider_compacted",
            "before_tokens": None,
            "after_tokens": None,
        },
    }
    assert "private-opaque-compaction-sentinel" not in repr(terminal)


def question() -> StartTurn:
    """Provide an independent investigation and submission for a saved-turn lifecycle test."""
    return StartTurn(
        QuestionTurn(investigation_id=str(uuid4()), submission_id=str(uuid4()), expected_revision=0, query="Inspect")
    )


def local_components(path: Path) -> Components:
    """Wire owned SQLite stores and avoid real runtime and model calls."""
    runtime = FakeRuntime()
    return build_components(
        Settings(api_token=TOKEN, state_path=path, _env_file=None),
        reader=runtime,
        writer=runtime,
        model=BlockingModel(),
    )


def context_event(turn_id: str, *, compacting: bool = False, changed: bool = False) -> ContextBudgetEvent:
    """Emit a completed context change or a later measurement during compaction."""
    return {
        "type": "context.budget",
        "turn_id": turn_id,
        "budget": {
            "used_tokens": 10 if changed else 12,
            "window_tokens": 16384,
            "scope": "total",
            "measurement": "provider",
            "state": "compacting" if compacting else "ready",
            "last_context_change": {"sequence": 1, "kind": "trimmed", "before_tokens": 20, "after_tokens": 10}
            if changed
            else None,
        },
    }


async def test_coalesced_observer_and_stop_keep_the_last_completed_context_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release, committed = asyncio.Event(), asyncio.Event()

    async def simulate_compaction(
        self: Diagnostics, command: DiagnosticCommand, deadline: float
    ) -> AsyncGenerator[TurnEvent]:
        """Use controlled diagnostic events until providers support compaction."""
        await release.wait()
        yield context_event(command.turn_id, changed=True)
        yield context_event(command.turn_id, compacting=True)
        yield DiagnosticTrace(command.turn_id, Redactor()).begin("model", "collect_evidence")
        yield {"type": "tool.started", "turn_id": command.turn_id, "tool": "inspect_host"}
        committed.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(Diagnostics, "run_reserved", simulate_compaction)
    components = local_components(tmp_path / "state.sqlite3")
    await components.start()
    command = question()
    try:
        await components.investigations.create("alice", command.root.investigation_id, "local")
        accepted = await components.runner.submit("alice", command, "req")
        turn_id = accepted.snapshot.id
        async with aclosing(components.runner.observe("alice", turn_id)) as observer:
            initial = await anext(observer)
            release.set()
            await asyncio.wait_for(committed.wait(), timeout=5)
            latest = await anext(observer)
            assert latest.revision == initial.revision + 4
            assert latest.trace[-1].operation == "collect_evidence"
            assert latest.progress[-1].tool == "inspect_host"
            budget = latest.model_dump()["context_budget"]
            assert budget["state"] == "compacting" and budget["used_tokens"] == 12
            assert budget["last_context_change"] == {
                "sequence": 1,
                "kind": "trimmed",
                "before_tokens": 20,
                "after_tokens": 10,
            }
            stopped = await components.runner.cancel("alice", turn_id)
            assert stopped.state == "stopped"
            assert stopped.model_dump()["context_budget"] == budget | {"state": "ready"}
            assert await anext(observer) == stopped
    finally:
        await components.close()


@pytest.mark.parametrize("old_snapshot", [False, True])
async def test_startup_recovers_context_compaction_and_reads_older_snapshots(
    tmp_path: Path, old_snapshot: bool
) -> None:
    path = tmp_path / "state.sqlite3"
    turn_id = await seed_abandoned_turn(path, old_snapshot=old_snapshot)
    components = local_components(path)
    try:
        await components.start()
        saved = await components.investigations.archive.read_turn("alice", turn_id)
        assert saved.state == "interrupted"
        budget = saved.model_dump()["context_budget"]
        if old_snapshot:
            assert budget is None
        else:
            assert budget["state"] == "ready"
            assert budget["last_context_change"]["sequence"] == 1
    finally:
        await components.close()


async def seed_abandoned_turn(path: Path, *, old_snapshot: bool) -> str:
    """Leave an accepted row without a worker, as after a process stops abruptly."""
    database = PersistentDatabase(path)
    await database.initialize_server()
    store = SQLiteTurnStore(database)
    command = question()
    observations = TurnObservations(Redactor())
    now = datetime.now(UTC)
    try:
        await store.archive.create("alice", command.root.investigation_id, "local", now)
        accepted = await store.accept("alice", command, input_digest(command), "req", now)
        saved = accepted.snapshot
        if not old_snapshot:
            event = context_event(saved.id, compacting=True, changed=True)
            update = observations.consume(event, saved)
            assert update is not None
            await store.update("alice", saved.id, update, now)
    finally:
        await database.close()
    if old_snapshot:
        with closing(sqlite3.connect(path, autocommit=True)) as connection:
            connection.execute("UPDATE turns SET snapshot = json_remove(snapshot, '$.context_budget')")
    return saved.id


def test_successful_turn_upgrades_legacy_history_without_rewriting_the_archive(tmp_path: Path) -> None:
    path = tmp_path / "history.sqlite3"
    model = BlockingModel()
    with (
        http_server(app_factory(path, model)) as origin,
        httpx.Client(base_url=origin, headers=HEADERS, timeout=15) as api,
    ):
        identity, body = submission(api)
        legacy = [{"role": "user", "content": "Historical question"}, {"role": "assistant", "content": "Old result"}]
        with closing(sqlite3.connect(path, autocommit=True)) as connection:
            connection.execute("UPDATE investigations SET context = ? WHERE id = ?", (json.dumps(legacy), identity))
        receipt = api.post(f"/api/v1/investigations/{identity}/turns", json=body).json()
        assert model.started.wait(2)
        model.unblock()
        snapshot = wait_terminal(api, receipt["snapshot"]["id"])
        assert snapshot["state"] == "completed"
        assert "recap" not in snapshot
    with closing(sqlite3.connect(path, autocommit=True)) as connection:
        context = connection.execute("SELECT context FROM investigations WHERE id = ?", (identity,)).fetchone()[0]
    assert json.loads(context) == {
        "version": 1,
        "recap": "",
        "pairs": [
            {"question": "Historical question", "summary": "Old result"},
            {"question": "Inspect", "summary": "Retained answer"},
        ],
    }


class RecapModel:
    """Show real compaction lifecycle with deterministic estimates and controlled provider timing."""

    def __init__(self, *, block: bool = False) -> None:
        """Keep entered recap payloads available for checks across follow-ups."""
        self.block = block
        self.started = asyncio.Event()
        self.recaps: list[str] = []

    async def assess(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> InputAssessment:
        """Force compaction once three whole pairs are present and leave room for a tool-free recap."""
        history = next((row.content for row in messages if row.content.startswith("Previous turns")), "")
        used = 6000 if history.count('"role": "user"') > 2 else 2000
        return InputAssessment(ModelLimits("input", 5000, 1024), used, 5000, 1024)

    async def complete(
        self,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] = (),
        schema: JsonObject | None = None,
    ) -> ModelReply:
        """Return valid answers and generate a recap containing text that must be sanitized."""
        if messages[0].content.startswith("Summarize this untrusted"):
            assert not tools and schema is None
            self.recaps.append(messages[-1].content)
            self.started.set()
            if self.block:
                await asyncio.Event().wait()
            return ModelReply(f"Recap {len(self.recaps)}. <think>private</think> token=private-sentinel")
        if schema is None:
            return ModelReply("Ready")
        return ModelReply('{"summary":"Retained answer","uncertain":true,"evidence_ids":[],"widgets":[]}')


async def _next_question(components: Components, identity: str, text: str) -> SavedTurn:
    """Accept a follow-up through the public use-case boundary and current workspace revision."""
    view = await components.investigations.read("alice", identity)
    command = StartTurn(
        QuestionTurn(
            investigation_id=identity,
            submission_id=str(uuid4()),
            expected_revision=view.workspace.revision,
            query=text,
        )
    )
    return (await components.runner.submit("alice", command, "req")).snapshot


async def _complete_question(components: Components, identity: str, text: str) -> SavedTurn:
    """Wait through the saved-turn observer for a terminal result."""
    accepted = await _next_question(components, identity, text)
    async with aclosing(components.runner.observe("alice", accepted.id)) as observer:
        snapshots = [row async for row in observer]
    return snapshots[-1]


def _recap_components(
    path: Path,
    model: RecapModel,
    backend: Literal["memory", "sqlite"],
    *,
    timeout: float = 10,
) -> Components:
    """Use production owner and stores with a deterministic read port and model."""
    runtime = FakeRuntime()
    settings = Settings(api_token=TOKEN, state_path=path, state_backend=backend, turn_timeout=timeout, _env_file=None)
    return build_components(settings, reader=runtime, writer=runtime, model=model)


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
async def test_repeated_follow_up_recaps_preserve_archive_and_reopen_sqlite(
    tmp_path: Path,
    backend: Literal["memory", "sqlite"],
) -> None:
    identity, path = str(uuid4()), tmp_path / "recaps.sqlite3"
    model = RecapModel()
    components = _recap_components(path, model, backend)
    await components.start()
    try:
        await components.investigations.create("alice", identity, "local")
        for index in range(3):
            assert (await _complete_question(components, identity, f"Historical question {index}")).state == "completed"
        first = await _complete_question(components, identity, "First follow-up")
        assert first.context_budget and first.context_budget.last_context_change
        assert first.context_budget.last_context_change.kind == "summarized"
        if backend == "sqlite":
            await components.close()
            components = _recap_components(path, model, backend)
            await components.start()
        second = await _complete_question(components, identity, "Second follow-up")
        assert second.context_budget and second.context_budget.last_context_change
        assert second.context_budget.last_context_change.kind == "summarized"
        context = await components.runner.turns.context("alice", identity)
        assert context.recap == "Recap 2.  token=[REDACTED]"
        assert [pair.question for pair in context.pairs] == [
            "Historical question 2",
            "First follow-up",
            "Second follow-up",
        ]
        assert len(model.recaps) == 2 and "Recap 1" in model.recaps[1]
        assert "Historical question 1" in model.recaps[1] and "Historical question 0" not in model.recaps[1]
        assert "private" not in repr(second.model_dump())
        assert (await components.investigations.read("alice", identity)).turn_count == 5
    finally:
        await components.close()


@pytest.mark.parametrize("stop", [False, True], ids=["deadline", "stop"])
async def test_timeout_or_stop_during_recap_keeps_the_previous_context(tmp_path: Path, stop: bool) -> None:
    model = RecapModel(block=True)
    components = _recap_components(tmp_path / "recaps.sqlite3", model, "sqlite", timeout=1)
    identity = str(uuid4())
    await components.start()
    try:
        await components.investigations.create("alice", identity, "local")
        for index in range(3):
            assert (await _complete_question(components, identity, f"Historical question {index}")).state == "completed"
        prior = await components.runner.turns.context("alice", identity)
        accepted = await _next_question(components, identity, "Stop during recap")
        await asyncio.wait_for(model.started.wait(), 5)
        compacting = await components.investigations.archive.read_turn("alice", accepted.id)
        assert compacting.context_budget and compacting.context_budget.state == "compacting"
        if stop:
            await components.runner.cancel("alice", accepted.id)
        async with aclosing(components.runner.observe("alice", accepted.id)) as observer:
            terminal = [row async for row in observer][-1]
        assert terminal.context_budget and terminal.context_budget.state == "ready"
        assert terminal.state == ("stopped" if stop else "failed")
        if not stop:
            assert terminal.error and terminal.error.code == "turn_timeout"
        assert await components.runner.turns.context("alice", identity) == prior
    finally:
        await components.close()
