from datetime import UTC, datetime, timedelta
from uuid import uuid4

from docksight.application.diagnostics.debug_trace import (
    DebugCaptures,
    ExplorationPreview,
    ProposalPreview,
    ProposedWidget,
    RejectedPreview,
    TraceIssue,
    fingerprint,
)


def test_capture_reserves_room_for_all_widgets_in_the_final_proposal() -> None:
    captures = DebugCaptures(True)
    turn = str(uuid4())
    captures.create("alice", "archive", turn, fingerprint("synthetic-session"))
    capture = captures.capture(turn)
    assert capture is not None
    issue = TraceIssue(type="я" * 64, loc=["widgets", 0, "action_reason"])
    for step in range(1, 133):
        capture.record(f"step-{step}", RejectedPreview(code="invalid_schema", issues=[issue] * 8))
    widget = ProposedWidget(
        widget_type="container_status",
        evidence_ids=["e12"] * 10,
        action="restart",
        action_reason=("\x00😀" * 120),
    )
    capture.record("step-133", ProposalPreview(uncertain=False, evidence_ids=["e12"] * 20, widgets=[widget] * 8))
    preview = capture.preview()
    encoded = preview.model_dump_json()
    assert len(encoded) < len(encoded.encode()) <= 32 * 1024
    assert preview.truncated and isinstance(preview.steps["step-133"], ProposalPreview)


async def test_expiry_and_registry_clear_revoke_existing_worker_references() -> None:
    captures = DebugCaptures(True)
    turn, session = str(uuid4()), fingerprint("synthetic-session")
    key = captures.create("alice", "archive", turn, session)
    worker = captures.capture(turn)
    assert worker is not None and key is not None
    worker.record("step-1", ExplorationPreview(tools=[]))
    old = datetime.now(UTC) - timedelta(seconds=61)
    captures.seal(turn, old)
    initial = worker.expiry
    assert captures.consume("alice", turn, session, key, old) is None
    captures.seal(turn, datetime.now(UTC))
    assert initial is not None and initial.cancelled()
    captures.clear()
    worker.record("step-2", ExplorationPreview(tools=[]))
    assert not worker.steps and worker.revoked
    assert captures.capture(turn) is None


def test_archive_deletion_revokes_only_its_captures() -> None:
    captures = DebugCaptures(True)
    session = fingerprint("synthetic-session")
    removed, other = str(uuid4()), str(uuid4())
    captures.create("alice", "removed", removed, session)
    captures.create("alice", "retained", other, session)
    retained = captures.capture(other)
    captures.discard_archive("alice", "removed")
    assert retained is not None and captures.capture(other) is retained
    assert captures.capture(removed) is None
