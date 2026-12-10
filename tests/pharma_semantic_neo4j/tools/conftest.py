"""Input rows and expected envelopes for arm N tool tests."""

from __future__ import annotations

from typing import Any

from pharma_semantic.shared.tool_contract import ToolResult

# Result keys from contracts/tools.md, "Arm N tools".
CONTEXT_KEYS = {
    "concepts",
    "data_products",
    "tables",
    "policies",
    "prior_decisions",
    "certified_queries",
    "platforms",
    "organization",
    "knowledge_keys",
}
CONTEXT_POLICY_KEYS = {
    "key",
    "policy",
    "name",
    "effect",
    "text",
    "tables",
    "columns",
    "status_tables",
    "purposes",
    "applies_to",
    "applies_to_role",
    "permits",
    "source_agreement",
    "alternative",
}
DECISION_KEYS = {
    "key",
    "id",
    "question",
    "answer",
    "role",
    "when",
    "artifacts_used",
    "shared_artifacts",
    "sql",
}
POLICY_KEYS = {
    "decision",
    "role",
    "purpose",
    "purpose_categories",
    "tables_checked",
    "violations",
    "masking",
    "unknown_tables",
}
VIOLATION_KEYS = {"policy", "table", "text", "source_agreement", "alternative"}
MASK_KEYS = {"policy", "table", "columns", "text"}

ROLES = [
    {"role": r}
    for r in ("COMMERCIAL_ANALYST", "COMP_ANALYST", "MARKET_ACCESS", "SUPPLY_PLANNER")
]


def term(concept: str, **kw: Any) -> dict[str, Any]:
    """One context_terms row with empty name lists unless given."""
    return {
        "concept": concept,
        "synonyms": kw.get("synonyms", []),
        "id_prefixes": kw.get("id_prefixes", []),
        "metrics": kw.get("metrics", []),
        "tables": kw.get("tables", []),
        "products": kw.get("products", []),
        "reports": kw.get("reports", []),
    }


def concept(name: str, **kw: Any) -> dict[str, Any]:
    """One context_concepts row with empty lists unless given."""
    lists = ("business_rules", "metrics", "maps_to", "join_paths", "relationships")
    row = {"id": f"C-{name}", "name": name, "area": "a", "definition": "d"}
    return row | {k: [] for k in (*lists, "aligned_with")} | kw


def ok(out: ToolResult) -> Any:
    assert out.error is None, out.error
    assert out.meta.platform is None
    assert out.meta.sql == []
    return out.result


OLD_SALES = {"table": "pharma_demo.sandbox.old_sales", "status": "deprecated"}
POLICIES: list[dict[str, Any]] = [
    {
        "policy": "POL-DUA-01",
        "name": "Patient-level data use",
        "effect": "deny",
        "text": "No patient-level data for compensation.",
        "source_agreement": "DUA",
        "alternative": "Use aggregates.",
        "purposes": ["compensation", "rep_ranking"],
        "table_status": None,
        "tables": ["pharma_demo.raw_3p.pathpt_lvl"],
        "columns": [],
        "status_tables": [],
        "applies_to": ["COMP_ANALYST", "FIELD_SALES"],
        "permits": [],
    },
    {
        "policy": "POL-PHI-02",
        "name": "Patient ids",
        "effect": "mask",
        "text": "Mask patient ids.",
        "source_agreement": "HIPAA",
        "alternative": "",
        "purposes": ["any"],
        "table_status": None,
        "tables": [],
        "columns": [{"table": "pharma_demo.raw_3p.pathpt_lvl", "column": "pat_id"}],
        "status_tables": [],
        "applies_to": ["COMP_ANALYST", "MARKET_ACCESS"],
        "permits": [],
    },
    {
        "policy": "POL-GOV-04",
        "name": "Ratified sources",
        "effect": "deny",
        "text": "Do not use deprecated tables.",
        "source_agreement": "Governance",
        "alternative": "list_deprecated_tables",
        "purposes": ["any"],
        "table_status": ["deprecated"],
        "tables": [],
        "columns": [],
        "status_tables": [OLD_SALES],
        "applies_to": ["COMP_ANALYST", "MARKET_ACCESS"],
        "permits": [],
    },
    {
        "policy": "POL-ACC-05",
        "name": "Contract access",
        "effect": "allow_only",
        "text": "Only market access reads contracts.",
        "source_agreement": "Contracts",
        "alternative": "Ask market access.",
        "purposes": ["any"],
        "table_status": None,
        "tables": ["pharma_demo.contracts.rebate"],
        "columns": [],
        "status_tables": [],
        "applies_to": ["COMP_ANALYST", "MARKET_ACCESS"],
        "permits": ["MARKET_ACCESS"],
    },
    {
        "policy": "POL-EXP-06",
        "name": "Bulk export",
        "effect": "deny",
        "text": "No bulk export.",
        "source_agreement": "DUA",
        "alternative": "Aggregate first.",
        "purposes": ["export"],
        "table_status": None,
        "tables": [],
        "columns": [],
        "status_tables": [],
        "applies_to": ["COMP_ANALYST"],
        "permits": [],
    },
]
