import json
from dataclasses import replace

import pytest

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.model_evidence import project_evidence
from docksight.application.diagnostics.tools import DiagnosticTools
from docksight.application.ports.models import ModelMessage, ToolCall
from docksight.domain.diagnostics import JsonObject, JsonValue
from docksight.domain.runtime import LogBatch, LogEntry
from tests.fakes import DiscoveryRuntime, snapshot


def test_tight_projection_limits_inventory_and_cites_only_retained_rows() -> None:
    context = EvidenceContext()
    observations: list[JsonValue] = []
    for index in range(12):
        data: JsonObject = {"name": f"worker-{index}", "state": "exited", "environment": {"CACHE": "x" * 512}}
        item = context.record("container", "local", data)
        observations.append({"evidence_id": item.id, "data": data})
    original = ModelMessage("tool", json.dumps({"containers": observations}), tool_call_id="call")
    projected, valid = project_evidence([original], context, 4)
    data = json.loads(projected[0].content)
    assert len(data["containers"]) == 6
    assert data["context_omitted_rows"] == {"containers": 6}
    assert data["containers"][0]["data"] == {"name": "worker-0", "state": "exited"}
    assert valid == {"e1", "e2", "e3", "e4", "e5", "e6"}
    assert len(context.evidence) == 12 and "environment" in context.evidence["e1"].data
    assert projected[0].tool_call_id == original.tool_call_id


def test_tight_projection_retains_stack_totals_and_flags_omitted_members_and_variables() -> None:
    context = EvidenceContext()
    stacks: list[JsonValue] = [
        {"name": f"compose-{index}", "total": 10, "running": 3, "container_ids": ["a" * 64] * 10} for index in range(7)
    ]
    stack_data: JsonObject = {"stacks": stacks}
    env_data: JsonObject = {"variables": {"APP_ENV": "testing", "FEATURE": "x" * 900, "WORKER": "other"}}
    context.record("stack", "local", stack_data)
    context.record("env", "local", env_data)
    original = [
        ModelMessage("tool", json.dumps({"evidence_id": f"e{index}", "data": payload}))
        for index, payload in enumerate((stack_data, env_data), start=1)
    ]
    projected, valid = project_evidence(original, context, 4)
    stack, env = [json.loads(row.content) for row in projected]
    assert stack["data"]["context_omitted_rows"] == {"stacks": 5}
    row = stack["data"]["stacks"][0]
    assert (row["name"], row["running"], row["total"]) == ("compose-0", 3, 10)
    assert row["context_omitted_rows"] == {"container_ids": 8}
    assert env["context_omitted_fields"] is True
    assert env["data"]["variables"] == {"APP_ENV": "testing", "FEATURE": "x" * 128}
    assert valid == {"e1", "e2"}


@pytest.mark.parametrize("level", [0, 4])
def test_exact_tool_projection_replaces_applicable_lifecycle_fields_and_keeps_source_evidence(level: int) -> None:
    item = replace(snapshot("running"), exit_code=0, health=None, last_healthcheck=None)
    context = EvidenceContext(container_id=item.id)
    data: JsonObject = {
        "state": "running",
        "name": item.name,
        "exit_code": 0,
        "oom_killed": False,
        "health": None,
        "last_healthcheck": None,
    }
    source = context.record("container", item.host, data, item)
    logs = context.record("logs", item.host, {"entries": [], "truncated": False}, item, LogBatch(()))
    direct = {"evidence_id": source.id, "data": source.data}
    paired = {"evidence_id": logs.id, "data": logs.data, "container_evidence_id": source.id, "container_data": data}
    messages = [ModelMessage("tool", json.dumps(payload)) for payload in (direct, paired)]

    projected, visible = project_evidence(messages, context, level)

    assert visible == {source.id, logs.id}
    direct_json, paired_json = (json.loads(row.content) for row in projected)
    expected = {
        "state": "running",
        "name": item.name,
        "restart_count": item.restart_count,
        "healthcheck": {"status": "not_reported", "last_probe_result": "not_reported"},
    }
    assert direct_json["data"] == paired_json["container_data"] == expected
    assert paired_json["data"]["entries"] == []
    assert source.data == data and json.loads(messages[0].content) == direct


class HostLogRuntime(DiscoveryRuntime):
    """Return an empty first result and distinguish the remaining sources by their readable tails."""

    async def logs(self, host: str, container_id: str, lines: int, max_bytes: int) -> LogBatch:
        """Return unicode noise before each source marker to exercise a UTF-8 byte limit."""
        if container_id == self.rows[0].id:
            return LogBatch(())
        return LogBatch((LogEntry("ошибка" * 200), LogEntry(f"SOURCE-{container_id[0]}")))


async def test_host_log_excerpts_only_shrink_and_empty_logs_do_not_consume_the_single_sample() -> None:
    runtime, context = HostLogRuntime(), EvidenceContext()
    tools = DiagnosticTools(runtime, context, "local", inventory=runtime.rows)
    result = await tools.execute(ToolCall("host", "inspect_host", {}))
    observations = _assert_host_log_bounds(result["observations"], context)
    original = ModelMessage("tool", json.dumps(result), tool_name="inspect_host")
    expected = {"collected": 3, "failed": 0, "not_collected": 0, "sources_without_log_text": 1}
    for level in (0, 1, 2):
        projected, _ = project_evidence([original], context, level)
        host = json.loads(projected[0].content)
        assert [row for row in host["observations"] if row["kind"] == "logs"] == observations
        assert host["overview"]["log_coverage"] == {**expected, "visible_log_sources": 2, "omitted_log_sources": 0}

    projected, eligible = project_evidence([original], context, 4)
    host = json.loads(projected[0].content)
    empty, visible, omitted = [row for row in host["observations"] if row["kind"] == "logs"]
    assert empty["data"]["entries"] == []
    assert empty["container_data"]["name"] == "backend-1" and "e2" in eligible
    assert visible["data"]["entries"][0]["message"] == "SOURCE-3"
    assert omitted["log_projection"] == "context_omitted" and "evidence_id" not in omitted
    assert omitted["container_data"]["name"] == "grafana-1" and "e6" in eligible
    assert observations[-1]["evidence_id"] not in eligible
    assert host["overview"]["log_coverage"] == {**expected, "visible_log_sources": 1, "omitted_log_sources": 1}


def _assert_host_log_bounds(rows: list[JsonObject], context: EvidenceContext) -> list[JsonObject]:
    """Verify that each bounded host log carries one exact snapshot alongside its excerpt."""
    observations = [row for row in rows if row["kind"] == "logs"]
    assert len(observations) == 3
    assert all(len(json.dumps(row["data"], ensure_ascii=False).encode()) <= 768 for row in observations)
    assert any(len(batch.entries[0].message) > 768 for batch in context.logs.values() if batch.entries)
    sample = observations[1]
    assert sample["container_name"] == "unrelated-1" and sample["container_evidence_id"] == "e4"
    assert sample["container_data"]["id"] == sample["container_id"]
    assert all(row.get("evidence_id") != "e4" for row in rows)
    return observations


async def test_host_result_byte_guard_removes_the_clipped_citation_and_recounts_coverage() -> None:
    runtime, context = HostLogRuntime(), EvidenceContext()
    tools = DiagnosticTools(runtime, context, "local", inventory=runtime.rows)
    result = await tools.execute(ToolCall("host", "inspect_host", {}))
    omitted_id = result["observations"][-1]["evidence_id"]
    prior_size = len(json.dumps(result, ensure_ascii=False).encode())
    filler = {"kind": "env", "container_id": runtime.rows[0].id, "data": {"v": "x" * (65536 - prior_size + 100)}}
    result["observations"].insert(0, filler)
    original = ModelMessage("tool", json.dumps(result), tool_name="inspect_host")
    assert len(original.content.encode()) > 65536

    projected, eligible = project_evidence([original], context, 0)
    assert len(projected[0].content.encode()) <= 65536
    data = json.loads(projected[0].content)
    assert data["projection_truncated"] is True
    assert omitted_id not in eligible
    assert data["overview"]["log_coverage"] == {
        "collected": 3,
        "failed": 0,
        "not_collected": 0,
        "visible_log_sources": 1,
        "omitted_log_sources": 1,
        "sources_without_log_text": 1,
    }
    coverage = next(row for row in data["overview"]["logs"] if row.get("log_projection") == "context_omitted")
    assert coverage["state"] == "collected" and "evidence_id" not in coverage
    assert context.logs[omitted_id].entries[-1].message == "SOURCE-2"


async def test_host_log_snapshot_pointer_does_not_make_an_omitted_snapshot_eligible() -> None:
    runtime, context = HostLogRuntime(), EvidenceContext()
    tools = DiagnosticTools(runtime, context, "local", inventory=runtime.rows)
    result = await tools.execute(ToolCall("host", "inspect_host", {}))
    log = next(row for row in result["observations"] if row.get("evidence_id") == "e5")
    log.pop("container_data")
    original = ModelMessage("tool", json.dumps(result), tool_name="inspect_host")

    projected, eligible = project_evidence([original], context, 0)
    data = json.loads(projected[0].content)
    log = next(row for row in data["observations"] if row.get("evidence_id") == "e5")
    assert "e4" not in eligible and "e5" in eligible
    assert "container_evidence_id" not in log and log["container_name"] == "unrelated-1"
