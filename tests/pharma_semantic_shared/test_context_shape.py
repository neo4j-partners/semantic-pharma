"""neo-layer-7, steps.md "D's P1 stop": the shared P1 row shaping gives one
pinned entry of each kind from small store rows, so D and N shape alike."""

from __future__ import annotations

import ast
import datetime
import importlib.util
from pathlib import Path
from typing import Any

import pytest

from pharma_semantic.shared.context_shape import (
    concept_entry,
    context_policies,
    context_table,
    described,
    guided,
    keyed,
    knowledge_keys,
    platform_entry,
    prior_decisions,
)

OWN = {"pharma_semantic", "pharma_settings"}
T = "pharma_demo.core.product"
METRIC: dict[str, Any] = {"name": "paid_rate", "description": "d"}
METRIC |= {"status": "ratified", "ratified_by": "gov", "variant_of": []}
METRIC |= {"expression": "sum(paid)"}


def _tree(module: str) -> ast.Module:
    spec = importlib.util.find_spec(module)
    assert spec is not None and spec.origin is not None, module
    return ast.parse(Path(spec.origin).read_text())


def _is_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False


def _imports(module: str) -> set[str]:
    """Every module importing ``module`` loads, through this repo's packages."""
    seen: set[str] = set()
    todo = [module]
    while todo:
        name = todo.pop()
        parts = name.split(".")
        found = {".".join(parts[:i]) for i in range(1, len(parts))}
        for n in ast.walk(_tree(name)):
            if isinstance(n, ast.Import):
                found |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                base = "." * n.level + (n.module or "")
                base = importlib.util.resolve_name(base, name.rpartition(".")[0])
                # ``from X import Y`` loads X.Y too when Y is a module.
                found |= {base} | {
                    m for a in n.names if _is_module(m := f"{base}.{a.name}")
                }
        new = {m for m in found - seen if m.split(".")[0] in OWN}
        seen |= found
        todo += [m for m in new if m != name]
    return seen


def test_it_reads_rows_only() -> None:
    """Rule 5 [seq S1]: it opens no file and loads no knowledge loader, even
    through what it imports, so D cannot reach the YAML through it."""
    module = "pharma_semantic.shared.context_shape"
    names = {getattr(n, "id", getattr(n, "attr", "")) for n in ast.walk(_tree(module))}
    banned = {"open", "Path", "read_text", "read_bytes", "load_knowledge"}
    banned |= {"import_module", "__import__"}
    assert not names & banned
    loaders = {"pharma_semantic.shared.knowledge", "yaml", "pharma_semantic.neo4j"}
    reach = _imports(module)
    assert "pharma_semantic.shared.knowledge_schema" in reach and not reach & loaders
    # The walk does find the loaders where they are imported, as in N's tools.
    assert loaders <= _imports("pharma_semantic.neo4j.tools")


def _policy(policy: str, **row: object) -> dict[str, Any]:
    base: dict[str, Any] = {"policy": policy, "name": policy, "effect": "deny"}
    base["text"] = "t"
    base |= {"tables": [], "columns": [], "table_status": None, "status_tables": []}
    base |= {"purposes": None, "applies_to": ["supply_planner"], "permits": []}
    return base | {"source_agreement": None, "alternative": None} | row


def test_each_kind_of_p1_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    variant = METRIC | {"name": "paid_rate_v1", "status": "unratified"}
    assert guided(variant | {"variant_of": ["paid_rate"]}) == {
        **{k: variant[k] for k in ("name", "description", "status", "ratified_by")},
        "variant_of": ["paid_rate"],
        "guidance": "Refuse to report it. Use paid_rate instead.",
        "key": "metrics:paid_rate_v1",
    }
    rels = [["Claim", "HAS", "Plan"], ["Claim", "FOR", "Product"]]
    concept = {"id": "Claim", "metrics": [METRIC], "business_rules": [{"id": "BR-1"}]}
    concept |= {"join_paths": [{"name": "J"}], "aligned_with": [{"name": "NCPDP"}]}
    entry = concept_entry(concept | {"relationships": rels})
    assert entry == {
        "id": "Claim",
        "key": "concepts:Claim",
        "metrics": [METRIC | {"guidance": None, "key": "metrics:paid_rate"}],
        "business_rules": [{"id": "BR-1", "key": "business_rules:BR-1"}],
        "join_paths": [{"name": "J", "key": "join_paths:J"}],
        "aligned_with": [{"name": "NCPDP", "key": "standards:NCPDP"}],
        "relationships": ["Claim FOR Product", "Claim HAS Plan"],
    }
    monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "run_data")
    platform = platform_entry({"name": "databricks", "text": "in pharma_demo.core"})
    assert platform == {
        "name": "databricks",
        "text": "in run_data.core",
        "key": "platforms:databricks",
    }
    assert described({"table": T, "comment": "c", "description": "kb"}) == {
        "table": T,
        "description": "kb",
    }
    row = {"table": T, "comment": "c", "description": None, "status": "ratified"}
    table = context_table(row | {"status_listed": True})
    assert table == {
        "table": T,
        "description": "c",
        "status": "ratified",
        "keys": [f"table_status:{T}"],
    }
    by_column = _policy("POL-A", columns=[{"table": T, "column": "ndc"}])
    policies = [by_column, _policy("POL-B"), _policy("POL-C", tables=["x.y.z"])]
    shaped = context_policies(policies, [table], "SUPPLY_PLANNER")
    assert [p["policy"] for p in shaped] == ["POL-A", "POL-B"]
    del by_column["table_status"]
    assert shaped[0] == by_column | {"key": "policies:POL-A", "tables": [T]} | {
        "purposes": [],
        "applies_to_role": True,
    }
    when = datetime.date(2026, 3, 1)
    decision: dict[str, Any] = {"id": "DEC-1", "question": "claim rejection rate"}
    decision |= {"answer": "a", "role": "r", "when": when, "sql": "SELECT 1"}
    decisions = prior_decisions(
        "Why did the claim rejection rate rise?",
        set(),
        {"metrics:paid_rate"},
        [decision | {"used": ["metrics:paid_rate", "concepts:Claim"]}],
    )
    assert decisions == [
        {
            "key": "prior_decisions:DEC-1",
            "id": "DEC-1",
            "question": "claim rejection rate",
            "answer": "a",
            "role": "r",
            "when": "2026-03-01",
            "artifacts_used": ["metrics:paid_rate", "concepts:Claim"],
            "shared_artifacts": ["metrics:paid_rate"],
            "sql": "SELECT 1",
        }
    ]
    org = {"teams": [keyed({"name": "Ops"}, "teams")], "roles": []}
    result = {"tables": [table], "concepts": [entry], "organization": org}
    result |= {"data_products": [], "policies": shaped, "prior_decisions": decisions}
    result |= {"certified_queries": [], "platforms": [platform]}
    assert knowledge_keys(result) == sorted(
        [
            f"table_status:{T}",
            "concept_relationships:Claim FOR Product",
            "concept_relationships:Claim HAS Plan",
            "concepts:Claim",
            "metrics:paid_rate",
            "business_rules:BR-1",
            "join_paths:J",
            "standards:NCPDP",
            "platforms:databricks",
            "policies:POL-A",
            "policies:POL-B",
            "prior_decisions:DEC-1",
            "teams:Ops",
        ]
    )
