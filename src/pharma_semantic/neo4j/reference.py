"""Reference data: the knowledge-only sets and the Q14 prior decision.

Every imported set becomes a ``ReferenceSet`` with one ``ReferenceRow`` per row,
which is what ``get_reference`` serves. Rows also get typed nodes where the tools
or the original graph use them: supply contracts, DC service states, lead times,
approved substitutes and the prior decision as a ``DecisionTrace``.

Warehouse sets get a ``ReferenceSet`` node with their source table, key, fields
and join, and no rows. ``get_reference`` reads their rows on the warehouse.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.semantic import concept_ids, node_key, product_ids
from pharma_semantic.shared.knowledge import ImportedSet, KnowledgeBase
from pharma_semantic.shared.reference_sql import row_json

LEAD_TIMES = "lead_times"
PRIOR_DECISIONS = "prior_decisions"
ARTIFACT_LABELS = ("Table", "Concept", "DataProduct", "JoinPath", "Metric")
"""Labels a decision's ``artifacts_used`` entry may resolve to, in lookup order.
Concepts and data products are named by name and keyed by id."""


class ReferenceDataError(ValueError):
    """An imported set is missing. Run ``pharma-knowledge import-reference`` first."""


def key_values(spec: ImportedSet, row: Mapping[str, Any]) -> list[str]:
    return [str(row[k]) for k in spec.key if row.get(k) is not None]


def row_id(spec: ImportedSet, row: Mapping[str, Any]) -> str:
    return f"{spec.name}|{'|'.join(key_values(spec, row))}"


def lead_time_id(row: Mapping[str, Any]) -> str:
    if row.get("material_id"):
        return f"material:{row['material_id']}"
    return f"type:{row['material_typ']}"


def compile_reference(
    plan: LoadPlan, kb: KnowledgeBase, imported: Mapping[str, list[dict[str, Any]]]
) -> None:
    if missing := sorted(s.name for s in kb.imported_sets if s.name not in imported):
        raise ReferenceDataError(
            f"imported reference sets missing: {', '.join(missing)}. "
            "Run `pharma-knowledge import-reference` first."
        )
    for spec in kb.imported_sets:
        _imported_set(plan, spec, imported[spec.name])
    for wset in kb.warehouse_sets:
        plan.node(
            "ReferenceSet",
            wset.name,
            {
                "kind": "warehouse",
                "source": wset.from_table,
                "key": [wset.key],
                "fields": sorted(wset.fields),
                "columns": [wset.fields[f] for f in sorted(wset.fields)],
                "join": wset.join,
            },
        )
        plan.rel("SOURCED_FROM", "ReferenceSet", wset.name, "Table", wset.from_table)

    _contracts(plan, imported["supply_contracts"])
    _regions(plan, imported["dc_service_regions"])
    _lead_times(plan, imported[LEAD_TIMES])
    _substitutes(plan, imported["approved_substitutes"])
    _decisions(plan, kb, imported[PRIOR_DECISIONS])


def _imported_set(
    plan: LoadPlan, spec: ImportedSet, rows: list[dict[str, Any]]
) -> None:
    plan.node(
        "ReferenceSet",
        spec.name,
        {
            "kind": "imported",
            "source": spec.source,
            "key": list(spec.key),
            "fields": list(spec.fields),
            "rowCount": len(rows),
        },
    )
    for rule in spec.rules:
        plan.rel("GOVERNED_BY", "ReferenceSet", spec.name, "BusinessRule", rule)
    for ordinal, row in enumerate(rows, start=1):
        rid = row_id(spec, row)
        plan.node(
            "ReferenceRow",
            rid,
            {
                "set": spec.name,
                "ordinal": ordinal,
                "keyValues": key_values(spec, row),
                # D's row_json text [contract 3.9, seq M1].
                "data": row_json(row),
            },
        )
        plan.rel("HAS_ROW", "ReferenceSet", spec.name, "ReferenceRow", rid)


def _contracts(plan: LoadPlan, rows: list[dict[str, Any]]) -> None:
    for r in rows:
        plan.node(
            "SupplyContract",
            r["account_id"],
            {"account": r["account"], "tier": r["tier"], "expires": r["expires"]},
        )


def _regions(plan: LoadPlan, rows: list[dict[str, Any]]) -> None:
    for r in rows:
        for state in r["states"]:
            plan.node("State", state)


def _lead_times(plan: LoadPlan, rows: list[dict[str, Any]]) -> None:
    for r in rows:
        plan.node(
            "LeadTime",
            lead_time_id(r),
            {
                "materialTyp": r.get("material_typ"),
                "materialId": r.get("material_id"),
                "transitDays": r.get("transit_days"),
                "makeDays": r.get("make_days"),
                "qcDays": r.get("qc_days"),
                "note": r.get("note"),
            },
        )


def _substitutes(plan: LoadPlan, rows: list[dict[str, Any]]) -> None:
    for r in rows:
        plan.node("MedicinalProduct", r["brand"])
        if r.get("substitute"):
            plan.node("MedicinalProduct", r["substitute"])
            plan.rel(
                "APPROVED_SUBSTITUTE",
                "MedicinalProduct",
                r["brand"],
                "MedicinalProduct",
                r["substitute"],
                {"condition": r.get("condition")},
            )


def _artifact_node(
    plan: LoadPlan, ids: Mapping[str, Mapping[str, str]], artifact: str
) -> tuple[str, str] | None:
    """The label and key of the node a decision's artifact names, if the plan
    holds one."""
    for label in ARTIFACT_LABELS:
        key = node_key(ids.get(label, {}), artifact)
        if plan.has_node(label, key):
            return label, key
    return None


def _decisions(plan: LoadPlan, kb: KnowledgeBase, rows: list[dict[str, Any]]) -> None:
    ids = {"Concept": concept_ids(kb), "DataProduct": product_ids(kb)}
    for r in rows:
        artifacts = list(r.get("artifacts_used") or [])
        plan.node(
            "DecisionTrace",
            r["id"],
            {
                "question": r["question"],
                "answer": r["answer"],
                "role": r["role"],
                "when": r["when"],
                "artifactsUsed": artifacts,
            },
        )
        plan.rel("MADE_BY", "DecisionTrace", r["id"], "Role", r["role"])
        for artifact in artifacts:
            if found := _artifact_node(plan, ids, artifact):
                label, key = found
                plan.rel("USED", "DecisionTrace", r["id"], label, key)
        for ordinal, step in enumerate(r.get("sql") or [], start=1):
            sid = f"{r['id']}|{ordinal}"
            plan.node(
                "SqlStep",
                sid,
                {"ordinal": ordinal, "platform": step["platform"], "sql": step["sql"]},
            )
            plan.rel("HAS_STEP", "DecisionTrace", r["id"], "SqlStep", sid)
