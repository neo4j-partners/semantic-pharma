"""P1's prior decisions: D and N list each decision's artifacts alike.

N's ``context_decisions`` returns ``coalesce(d.artifactsUsed, [])``, the property
the loader writes from the ``artifacts_used`` row D serves [seq P1 ruling]. So a
DecisionTrace node's ``artifactsUsed`` stands for N's read here: the stored list
in stored order, with entries no node backs. The query itself runs against a
real Neo4j in test_integration_docker.py.
"""

from __future__ import annotations

from typing import Any

from pharma_semantic.databricks import tools
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.neo4j.catalog import ManifestCatalogReader, compile_catalog
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.reference import compile_reference
from pharma_semantic.neo4j.semantic import compile_semantics

from ...pharma_semantic_databricks.conftest import PlanGraph

DECISIONS = "prior_decisions"
TOOL_ENTRY = "tool:a_tool_no_node_backs"


def _rows(ctx: BuildContext, tables: list[str]) -> list[dict[str, Any]]:
    """Three decisions on a real row: tables out of sorted order with a node-less
    entry between them, an empty list and no list."""
    base = ctx.reference[DECISIONS][0]
    used = [tables[1], TOOL_ENTRY, tables[0]]
    return [
        base | {"id": "DEC-USED", "artifacts_used": used},
        base | {"id": "DEC-EMPTY", "artifacts_used": []},
        base | {"id": "DEC-NONE", "artifacts_used": None},
    ]


def _both(
    ctx: BuildContext,
) -> tuple[dict[str, list[str]], dict[str, list[str]], list[str]]:
    plan = LoadPlan()
    compile_catalog(plan, ManifestCatalogReader(ctx.manifest), ctx.kb)
    compile_semantics(plan, ctx.kb)
    tables = sorted(PlanGraph(plan).nodes("Table"))[:2]
    rows = _rows(ctx, tables)
    compile_reference(plan, ctx.kb, ctx.reference | {DECISIONS: rows})
    nodes = PlanGraph(plan).nodes("DecisionTrace")
    n_used = {key: list(node.get("artifactsUsed") or []) for key, node in nodes.items()}
    d_used = {r["id"]: r["used"] for r in tools.decision_rows({DECISIONS: rows})}
    return d_used, n_used, tables


def test_n_keeps_the_stored_list_with_its_node_less_entry(
    ctx: BuildContext,
) -> None:
    _, n_used, tables = _both(ctx)
    assert n_used["DEC-USED"] == [tables[1], TOOL_ENTRY, tables[0]]
    assert n_used["DEC-USED"] != sorted(n_used["DEC-USED"])


def test_d_and_n_list_every_decision_alike_in_length_and_order(
    ctx: BuildContext,
) -> None:
    d_used, n_used, _ = _both(ctx)
    assert set(d_used) == set(n_used)
    for key, used in d_used.items():
        assert (len(used), used) == (len(n_used[key]), n_used[key]), key


def test_an_empty_or_missing_list_is_empty_on_both_sides(ctx: BuildContext) -> None:
    d_used, n_used, _ = _both(ctx)
    for key in ("DEC-EMPTY", "DEC-NONE"):
        assert (d_used[key], n_used[key]) == ([], []), key
