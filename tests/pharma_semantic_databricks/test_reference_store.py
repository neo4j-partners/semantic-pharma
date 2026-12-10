"""Arm D's own store: a reference table for each kind of knowledge P1 serves.

Contract P1, own store. The compiled load SQL runs in DuckDB. sqlglot reads it
with Databricks' string rules, so each backslash escape means what Databricks
reads, and the SQL is never changed to suit DuckDB.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import duckdb
import pytest
import sqlglot
from sqlglot import exp

from pharma_semantic.databricks.common import LAYER_CATALOG
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.reference_load import (
    CATALOG_DOCS,
    CERTIFIED_DOCS,
    COLUMN_DOCS,
    KNOWLEDGE_TABLES,
    STORE_TABLES,
    load_statements,
)
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.knowledge import KnowledgeBase

KINDS = (
    "platforms",
    "semantic_models",
    "metric_links",
    "business_rules",
    "standards",
    "concepts",
    "concept_relationships",
    "data_products",
    "reports",
    "teams",
    "roles",
    "join_paths",
)
STORE = (*KINDS, "certified_queries", "catalog_tables")
"""Every table P1 reads its knowledge from (dbx-layer-8)."""
# ref.roles came first, for check_policy, which reads the role name as ``role``.
RENAMED = {"roles": {"name": "role"}}
ODD = "it's a \\ back\nslash"
"""An apostrophe, a backslash and a newline (acceptance rule 8)."""
ODD_SQL = "SELECT 'it''s a \\ back' AS a,\n  1 AS slash"
"""A certified query text with a quote, a backslash and a newline
(dbx-layer-8 rule 6)."""


def _load_sql(compiled: Path) -> list[str]:
    return [p.read_text() for p in sorted(compiled.glob("sql/50_reference_load*.sql"))]


def _duck(scripts: Iterable[str]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"ATTACH ':memory:' AS {LAYER_CATALOG}")
    for schema in ("ref", "memory"):
        con.execute(f"CREATE SCHEMA {LAYER_CATALOG}.{schema}")
    for script in scripts:
        for duck in sqlglot.transpile(script, read="databricks", write="duckdb"):
            con.execute(duck)
    return con


def _sorted(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: json.dumps(r, sort_keys=True))


def _rows(con: duckdb.DuckDBPyConnection, kind: str) -> list[dict[str, Any]]:
    sql = f"SELECT * FROM {LAYER_CATALOG}.ref.{kind}"  # noqa: S608 - names from KINDS
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return _sorted(dict(zip(names, r, strict=True)) for r in cur.fetchall())


def _items(kb: KnowledgeBase, kind: str) -> list[dict[str, Any]]:
    rename = RENAMED.get(kind, {})
    items = (json.loads(json.dumps(asdict(i))) for i in getattr(kb, kind))
    return _sorted({rename.get(k, k): v for k, v in i.items()} for i in items)


@pytest.fixture(scope="module")
def store(compiled: Path) -> duckdb.DuckDBPyConnection:
    return _duck(_load_sql(compiled))


@pytest.mark.parametrize("kind", KINDS)
def test_each_knowledge_table_holds_every_item(
    kind: str, ctx: BuildContext, store: duckdb.DuckDBPyConnection
) -> None:
    assert _items(ctx.kb, kind), kind
    assert _rows(store, kind) == _items(ctx.kb, kind)


def test_the_load_reads_literals_with_databricks_string_rules(
    ctx: BuildContext,
) -> None:
    kb = ctx.kb
    teams = (replace(kb.teams[0], description=ODD), *kb.teams[1:])
    paths = (replace(kb.join_paths[0], description=ODD), *kb.join_paths[1:])
    docs = kb.table_descriptions
    docs = (replace(docs[0], description=ODD), *docs[1:])
    kb = replace(kb, teams=teams, join_paths=paths, table_descriptions=docs)
    queries = load_certified()
    queries = [replace(queries[0], text=ODD_SQL), *queries[1:]]
    con = _duck(s.sql for s in load_statements(replace(ctx, kb=kb), queries))
    assert ODD in [row["description"] for row in _rows(con, "teams")]
    for kind in ("teams", "join_paths"):
        assert _rows(con, kind) == _items(kb, kind)
    assert ODD in [row["description"] for row in _rows(con, "catalog_tables")]
    assert ODD_SQL in [row["text"] for row in _rows(con, "certified_queries")]


def _n_nodes(plan: LoadPlan, label: str) -> dict[str, dict[str, Any]]:
    return {row["key"]: row["props"] for row in plan.node_rows(label)}


def _n_ends(plan: LoadPlan, rel: str, start: str) -> list[str]:
    return sorted(r["end"] for r in plan.rel_rows(rel) if r["start"] == start)


def test_certified_query_rows_equal_what_n_loads(
    store: duckdb.DuckDBPyConnection, n_plan: LoadPlan
) -> None:
    """Contract P1, certified_queries: the name, description, inputs and text N
    serves, and the knowledge names of the tables each reads."""
    want = _sorted(
        {
            "name": name,
            "description": q["description"],
            "inputs": q["inputs"],
            "text": q["text"],
            "tables": _n_ends(n_plan, "READS:CertifiedQuery->Table", name),
        }
        for name, q in _n_nodes(n_plan, "CertifiedQuery").items()
    )
    assert want and all(row["tables"] for row in want)
    assert _rows(store, "certified_queries") == want


def test_catalog_table_rows_equal_what_n_loads(
    store: duckdb.DuckDBPyConnection, n_plan: LoadPlan
) -> None:
    """Contract P1, tables: each table's platform, curated description, comment,
    status_listed, and its columns in ordinal order, as N's Table nodes hold."""
    columns = _n_nodes(n_plan, "Column")
    want = []
    for fq, t in _n_nodes(n_plan, "Table").items():
        keys = _n_ends(n_plan, "HAS_COLUMN:Table->Column", fq)
        ordered = sorted((columns[k] for k in keys), key=lambda c: c["ordinal"])
        want.append(
            {
                "table": fq,
                "platform": t["platform"],
                "description": t["description"],
                "comment": t["comment"],
                "status_listed": t["statusListed"],
                "columns": [c["name"] for c in ordered],
            }
        )
    assert any(w["description"] for w in want) and any(w["comment"] for w in want)
    assert any(w["status_listed"] for w in want)
    assert _rows(store, "catalog_tables") == _sorted(want)


def test_each_knowledge_table_and_column_has_a_comment(compiled: Path) -> None:
    tables = {f"{LAYER_CATALOG}.ref.{kind}" for kind in STORE}
    seen = set()
    for script in _load_sql(compiled):
        for tree in sqlglot.parse(script, read="databricks"):
            if not isinstance(tree, exp.Create):
                continue
            if (name := tree.this.this.sql("databricks")) not in tables:
                continue
            seen.add(name)
            assert tree.find(exp.SchemaCommentProperty), name
            cols = tree.this.expressions
            bare = [c.name for c in cols if not c.find(exp.CommentColumnConstraint)]
            assert not bare, (name, bare)
    assert seen == tables


def test_no_knowledge_table_comment_names_a_contract_rule() -> None:
    """D's agent reads these comments, so each says what the table holds and
    names no contract revision (dbx-layer-6 review NIT 3)."""
    docs = [*COLUMN_DOCS.values(), *CERTIFIED_DOCS.values(), *CATALOG_DOCS.values()]
    for text in [*KNOWLEDGE_TABLES.values(), *STORE_TABLES.values(), *docs]:
        assert "contract" not in text.lower() and "revision" not in text, text
