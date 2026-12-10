"""Shape store rows into P1 (get_context) entries, the same for every arm.

Each helper works only on the rows passed in, as plain dicts. The module reads
no file and imports no knowledge loader, so an arm cannot reach the knowledge
YAML through it (steps.md "D's P1 stop", neo-layer-7 rule 5 [seq S1]).
"""

from __future__ import annotations

from typing import Any

from pharma_semantic.shared.decision_match import PriorDecision, related_decisions
from pharma_semantic.shared.knowledge_policy import restricts_table
from pharma_semantic.shared.knowledge_schema import RATIFIED, metric_guidance
from pharma_settings.resources import ResourceNames

Row = dict[str, Any]
"""One store row: a Neo4j record or a Databricks result row."""


def keyed(item: Row, field: str, name: str = "name") -> dict[str, Any]:
    """The item with its ``<field>:<key>`` knowledge key (steps.md "P1 key
    list"), the key being the item's ``name`` value."""
    return {**item, "key": f"{field}:{item[name]}"}


UNRATIFIED_FIELDS = ("name", "description", "status", "ratified_by", "variant_of")
"""All an unratified metric's P1 entry holds besides its guidance and key: no
expression, measure, source table, filter or SQL (revision 3.5)."""


def guided(metric: Row) -> dict[str, Any]:
    """The metric row with its guidance: None when it is ratified, else the
    instruction to refuse it and use the metric it is a variant of. An
    unratified metric keeps only ``UNRATIFIED_FIELDS``."""
    variant_of = ", ".join(metric["variant_of"]) or None
    guidance = metric_guidance(metric["status"], variant_of)
    if metric["status"] != RATIFIED:
        metric = {k: metric[k] for k in UNRATIFIED_FIELDS}
    return keyed({**metric, "guidance": guidance}, "metrics")


def concept_entry(concept: Row) -> dict[str, Any]:
    """The concept row with guided metrics, each relationship as one sorted
    ``"<source> <TYPE> <target>"`` string, and the knowledge keys."""
    return {
        **keyed(concept, "concepts", "id"),
        "metrics": [guided(m) for m in concept["metrics"]],
        "business_rules": [
            keyed(r, "business_rules", "id") for r in concept["business_rules"]
        ],
        "join_paths": [keyed(j, "join_paths") for j in concept["join_paths"]],
        "aligned_with": [keyed(a, "standards") for a in concept["aligned_with"]],
        "relationships": sorted(map(" ".join, concept["relationships"])),
    }


def platform_entry(row: Row) -> dict[str, Any]:
    """The platform row with the catalog names in its description and its
    physical names mapped to the run's catalogs [seq S2]."""
    return keyed(ResourceNames.from_env().physical_value(row), "platforms")


def context_table(row: Row) -> dict[str, Any]:
    """The described table with its keys: ``table_descriptions`` when it has
    a curated description, ``table_status`` when the status knowledge has an
    entry for it, whatever the status says (round 3 review NIT 2)."""
    table = row["table"]
    keys = [f"table_descriptions:{table}"] if row.get("description") else []
    if row.get("status_listed"):
        keys.append(f"table_status:{table}")
    out = described(row)
    out.pop("status_listed", None)
    return out | {"keys": keys}


def knowledge_keys(result: dict[str, Any]) -> list[str]:
    """Every knowledge key a get_context result serves, sorted."""
    keys = {t for row in result["tables"] for t in row["keys"]}
    nested = ("metrics", "business_rules", "join_paths", "aligned_with")
    for c in result["concepts"]:
        keys |= {f"concept_relationships:{r}" for r in c["relationships"]}
        keys |= {item["key"] for field in nested for item in c[field]}
    org = result["organization"]
    fields = ("concepts", "data_products", "policies", "prior_decisions")
    flat = [*fields, "certified_queries", "platforms"]
    items = [*(i for f in flat for i in result[f]), *org["teams"], *org["roles"]]
    return sorted(keys | {item["key"] for item in items})


def context_policies(
    policies: list[Row], tables: list[dict[str, Any]], role: str
) -> list[dict[str, Any]]:
    """The policies that restrict the context tables, through a table, a column
    or a table status, with the context tables each one restricts, plus every
    policy that names a table status or no table or column.

    A policy that names no table or column, such as the agent operating limits,
    is always listed. ``status_tables`` lists the tables that hold a status the
    policy names. ``columns`` names the columns of the context tables the policy
    restricts, and ``permits`` the roles an ``allow_only`` policy lets see the
    rows. ``applies_to`` lists the roles the policy applies to, and
    ``applies_to_role`` says whether the requester role is one of them.
    """
    status = {t["table"]: t.get("status") for t in tables}
    out = []
    for p in policies:
        column_tables = {c["table"] for c in p["columns"]}
        restricted = {
            t
            for t, s in status.items()
            if restricts_table(
                t,
                s,
                tables=p["tables"],
                column_tables=column_tables,
                table_status=p["table_status"] or (),
            )
        }
        always = p["table_status"] or not (p["tables"] or p["columns"])
        if not restricted and not always:
            continue
        out.append(
            {
                "key": f"policies:{p['policy']}",
                "policy": p["policy"],
                "name": p["name"],
                "effect": p["effect"],
                "text": p["text"],
                "tables": sorted(restricted),
                "columns": [c for c in p["columns"] if c["table"] in restricted],
                "status_tables": p["status_tables"],
                "purposes": p["purposes"] or [],
                "applies_to": p["applies_to"],
                "applies_to_role": role.lower() in {r.lower() for r in p["applies_to"]},
                "permits": p["permits"],
                "source_agreement": p["source_agreement"],
                "alternative": p["alternative"],
            }
        )
    return out


def prior_decisions(
    text: str, prefixes: set[str], artifacts: set[str], decisions: list[Row]
) -> list[dict[str, Any]]:
    """The prior decisions the shared rule relates to a question, best first,
    each from its graph row (brief p1-decisions)."""
    rows = {d["id"]: d for d in decisions}
    shared = [
        PriorDecision(d["id"], d["question"], tuple(d["used"])) for d in decisions
    ]
    out = []
    for r in related_decisions(text, prefixes, artifacts, shared):
        d = rows[r.id]
        out.append(
            {
                "key": f"prior_decisions:{r.id}",
                "id": r.id,
                "question": d["question"],
                "answer": d["answer"],
                "role": d["role"],
                # Neo4j and Python dates print as ISO text.
                "when": None if d["when"] is None else str(d["when"]),
                "artifacts_used": d["used"],
                "shared_artifacts": list(r.shared_artifacts),
                "sql": d["sql"],
            }
        )
    return out


def described(row: Row) -> dict[str, Any]:
    """The table row with description = coalesce(description, comment).

    The curated description from kb.table_descriptions wins. A table without one
    shows its warehouse comment. Arm D's UC comments follow the same rule.
    """
    out = {k: v for k, v in row.items() if k != "comment"}
    out["description"] = row.get("description") or row.get("comment")
    return out
