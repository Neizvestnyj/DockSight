from dataclasses import replace
from typing import Any, Literal

import pytest

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.views.registry import proposal_schema
from docksight.domain.runtime import LogBatch, LogEntry, StackSummary
from tests.fakes import snapshot


@pytest.mark.parametrize("references", [[], ["e1", "e2"]])
def test_model_schema_limits_every_reference_field_to_current_evidence(references: list[str]) -> None:
    context = EvidenceContext()
    for _ in references:
        context.record("host", "local", {})
    schema: dict[str, Any] = proposal_schema(context)
    fields = [
        schema["properties"]["evidence_ids"],
        schema["$defs"]["CauseAssessment"]["properties"]["evidence_ids"],
        schema["$defs"]["WidgetProposal"]["properties"]["evidence_ids"],
    ]
    for field in fields:
        if references:
            assert field["items"]["enum"] == references
        else:
            assert field["maxItems"] == 0
            assert "enum" not in field["items"]
    assert schema["properties"]["widgets"]["type"] == "null"
    assert "enum" not in proposal_schema()["properties"]["evidence_ids"]["items"]


def test_model_schema_does_not_reuse_a_previous_turns_reference_allowlist() -> None:
    previous = EvidenceContext()
    for _ in range(3):
        previous.record("host", "local", {})
    proposal_schema(previous)
    current = EvidenceContext()
    current.record("host", "local", {})
    schema: dict[str, Any] = proposal_schema(current)
    assert schema["properties"]["evidence_ids"]["items"]["enum"] == ["e1"]


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("container", ["container_status", "env_inspector"]),
        ("logs", ["container_status", "log_anomalies", "env_inspector"]),
        ("stack", ["compose_stack"]),
    ],
)
def test_model_schema_only_offers_widget_types_supported_by_typed_evidence(
    kind: Literal["container", "logs", "stack"], expected: list[str]
) -> None:
    context = EvidenceContext()
    context.record(
        kind,
        "local",
        {},
        snapshot=snapshot() if kind != "stack" else None,
        logs=LogBatch(()) if kind == "logs" else None,
        stacks=(StackSummary("demo", "compose", 1, 1),) if kind == "stack" else None,
    )
    schema: dict[str, Any] = proposal_schema(context)
    assert schema["$defs"]["WidgetProposal"]["properties"]["widget_type"]["enum"] == expected
    assert schema["properties"]["widgets"]["maxItems"] == 8


def test_model_schema_does_not_retain_a_previous_turns_widget_restrictions() -> None:
    group = EvidenceContext()
    group.record("stack", "local", {}, stacks=(StackSummary("demo", "compose", 1, 1),))
    proposal_schema(group)
    container = EvidenceContext()
    container.record("container", "local", {}, snapshot=snapshot())
    schema: dict[str, Any] = proposal_schema(container)
    assert schema["$defs"]["WidgetProposal"]["properties"]["widget_type"]["enum"] == [
        "container_status",
        "env_inspector",
    ]
    unrestricted: dict[str, Any] = proposal_schema()
    assert unrestricted["$defs"]["WidgetProposal"]["properties"]["widget_type"]["enum"] == [
        "container_status",
        "log_anomalies",
        "compose_stack",
        "env_inspector",
    ]


@pytest.mark.parametrize(
    "boundary", ["quiet", "no_logs", "hidden_logs", "truncated", "nonempty", "failed_probe", "environment", "healthy"]
)
def test_model_schema_offers_no_cause_only_for_observed_quiet_exact_target(boundary: str) -> None:
    running = replace(
        snapshot("running"),
        health="healthy" if boundary == "healthy" else None,
        last_healthcheck="failed" if boundary == "failed_probe" else None,
    )
    context = EvidenceContext(container_id=running.id)
    status = context.record("container", running.host, {}, running)
    logs = LogBatch((LogEntry("warning"),) if boundary == "nonempty" else (), truncated=boundary == "truncated")
    visible = {status.id}
    if boundary != "no_logs":
        log_ref = context.record("logs", running.host, {}, running, logs=logs)
        if boundary != "hidden_logs":
            visible.add(log_ref.id)
    if boundary == "environment":
        environment = context.record("env", running.host, {"APP_ENV": "testing"}, running)
        visible.add(environment.id)

    schema: dict[str, Any] = proposal_schema(context, frozenset(visible))

    if boundary == "quiet":
        assert schema["properties"]["cause"]["type"] == "null"
    else:
        assert "anyOf" in schema["properties"]["cause"]
