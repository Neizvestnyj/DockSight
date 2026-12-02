import json

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.model_evidence import project_evidence
from docksight.application.ports.models import ModelMessage
from docksight.domain.diagnostics import JsonObject, JsonValue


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
