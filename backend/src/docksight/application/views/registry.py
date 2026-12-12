from typing import Final, cast

from pydantic import TypeAdapter

from docksight.application.diagnostics.context import EvidenceContext
from docksight.application.diagnostics.lifecycle import quiet_exact_observation
from docksight.application.views.schemas import DiagnosisProposal, Widget
from docksight.domain.diagnostics import JsonObject

_WIDGETS: Final = TypeAdapter(Widget)


def proposal_schema(context: EvidenceContext | None = None, citations: frozenset[str] | None = None) -> JsonObject:
    """Offer only collected references and card types backed by this turn's owned observations."""
    schema = cast(JsonObject, DiagnosisProposal.model_json_schema())
    if context is None:
        return schema
    visible = context.evidence.keys() if citations is None else citations
    evidence_ids = [ref for ref in context.evidence if ref in visible]
    definitions = cast(dict[str, JsonObject], schema["$defs"])
    for definition in [schema, *definitions.values()]:
        _constrain_references(definition, evidence_ids)
    offered = frozenset(evidence_ids)
    _constrain_widgets(schema, definitions["WidgetProposal"], context, offered)
    if quiet_exact_observation(context, offered):
        cast(JsonObject, schema["properties"])["cause"] = {"type": "null", "default": None}
    return schema


def _constrain_references(definition: JsonObject, evidence_ids: list[str]) -> None:
    """Enumerate offered IDs or require an empty reference list."""
    properties = cast(JsonObject, definition.get("properties", {}))
    references = properties.get("evidence_ids")
    if not isinstance(references, dict):
        return
    if evidence_ids:
        references["items"] = {"type": "string", "enum": list(evidence_ids)}
    else:
        references["items"] = {"type": "string"}
        references["maxItems"] = 0


def _constrain_widgets(
    schema: JsonObject, definition: JsonObject, context: EvidenceContext, evidence: frozenset[str]
) -> None:
    """Match selectable cards to the typed data required by server assembly."""
    supported = {
        "container_status": bool(context.snapshots.keys() & evidence),
        "log_anomalies": bool(context.logs.keys() & context.snapshots.keys() & evidence),
        "compose_stack": bool(context.stacks.keys() & evidence),
        "env_inspector": bool(context.snapshots.keys() & evidence),
    }
    properties = cast(dict[str, JsonObject], definition["properties"])
    if any(supported.values()):
        properties["widget_type"]["enum"] = [kind for kind, available in supported.items() if available]
    else:
        cast(dict[str, JsonObject], schema["properties"])["widgets"] = {
            "type": "null",
            "description": "No card data is available; use null.",
        }


def widget_schema() -> JsonObject:
    """Resolve a public widget schema from the allowlisted registry."""
    return {"schema_version": 1, "widgets": cast(JsonObject, _WIDGETS.json_schema())}
