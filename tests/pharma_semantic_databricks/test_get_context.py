"""D's P1, ``uc_get_context``, over D's store loaded in DuckDB (dbx-layer-9,
rules 1 to 7 of dbx-layer-7.md). N's P1 runs over the arm N load plan."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pytest
import sqlglot

from pharma_eval.warehouse.sql_guard import check_read_only
from pharma_semantic.databricks import common, tools
from pharma_semantic.databricks.common import uc_table
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.context_shape import UNRATIFIED_FIELDS, prior_decisions
from pharma_semantic.shared.knowledge_schema import RATIFIED

from .test_reference_store import _duck, _load_sql
from .test_store_function import _create
from .test_tools import Ctx, Rows

Ask = tuple[str, str, list[str]]
QUESTIONS: list[Ask] = [
    ("Which payer share of TRx can I trust per market?", "MARKET_ACCESS", []),
    ("Shortest bill of materials path from RM-221", "SUPPLY_PLANNER", []),
    ("Which customers are exposed if a supplier fails?", "SUPPLY_PLANNER", []),
    ("How did each rep do against the call plan?", "FIELD_SALES", ["SalesRep"]),
    ("What is the weather today?", "COMMERCIAL_ANALYST", []),
    ("Which patient fields can I see in the claims extract?", "COMMERCIAL_ANALYST", []),
]
KEY_FORMS = {
    "business_rules",
    "certified_queries",
    "concept_relationships",
    "concepts",
    "data_products",
    "join_paths",
    "metrics",
    "platforms",
    "policies",
    "roles",
    "standards",
    "table_descriptions",
    "table_status",
    "teams",
}
DECISIONS = "prior_decisions"


@dataclass
class StoreExecutor:
    """Runs D's Databricks SQL on the DuckDB store, as the Databricks layer."""

    con: duckdb.DuckDBPyConnection
    calls: list[str] = field(default_factory=list)
    spark: bool = False
    """Drop null JSON fields, as Databricks does (review MUST 2)."""

    def execute(
        self,
        sql: str,
        principal: object,
        max_rows: int,
        _: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        self.calls.append(sql)
        [duck] = sqlglot.transpile(sql, read="databricks", write="duckdb")
        cur = self.con.execute(duck)
        rows = [list(r) for r in cur.fetchall()]
        if self.spark:
            rows = [
                [n, json.dumps(_spark_json(json.loads(b or "[]")))] for n, b in rows
            ]
        names = [d[0] for d in cur.description]
        return Rows(names, rows[:max_rows], len(rows) > max_rows)


def _spark_json(value: object) -> object:
    """``value`` as Spark's ``to_json`` writes it: a null struct field is left
    out (``spark.sql.jsonGenerator.ignoreNullFields``)."""
    if isinstance(value, dict):
        return {k: _spark_json(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_spark_json(v) for v in value]
    return value


def _store_rows(store: duckdb.DuckDBPyConnection, spark: bool = False) -> Rows:
    return StoreExecutor(store, spark=spark).execute(tools.context_sql(), None, 99, 0)


def _fields(rows: Rows) -> int:
    return sum(len(r) for _, body in rows.rows for r in json.loads(body or "[]"))


@dataclass
class FixedExecutor:
    """Returns one fixed result for any statement."""

    result: Rows

    def execute(self, *_: object, **__: object) -> Rows:
        return self.result


@pytest.fixture(scope="module")
def store(compiled: Path) -> duckdb.DuckDBPyConnection:
    con = _duck(_load_sql(compiled))
    body = _create(compiled, common.CONTEXT_STORE_FUNCTION).split("\nRETURN\n", 1)[1]
    [duck] = sqlglot.transpile(body, read="databricks", write="duckdb")
    con.execute(f"CREATE SCHEMA {common.TOOLS_SCHEMA}")
    con.execute(f"CREATE MACRO {common.CONTEXT_STORE_FUNCTION}() AS TABLE {duck}")
    return con


def test_p1_runs_one_select_over_the_store_function() -> None:
    fn = common.CONTEXT_STORE_FUNCTION
    assert tools.context_sql() == f"SELECT name, body FROM {fn}()"  # noqa: S608


def _d(
    store: duckdb.DuckDBPyConnection, ask: Ask, spark: bool = False
) -> dict[str, Any]:
    question, role, focus = ask
    executor = StoreExecutor(store, spark=spark)
    tool_input: dict[str, Any] = {"question": question, "role": role}
    out = tools.DatabricksTools(executor).uc_get_context(
        tool_input | ({"focus": focus} if focus else {}), Ctx()
    )
    assert out.error is None, out.error
    [sql] = executor.calls
    check_read_only(sql)
    result: dict[str, Any] = out.result
    return result


def _without_decisions(result: dict[str, Any]) -> dict[str, Any]:
    keys = [k for k in result["knowledge_keys"] if not k.startswith(DECISIONS)]
    rest = {k: v for k, v in result.items() if k != DECISIONS}
    return rest | {"knowledge_keys": keys}


@pytest.mark.parametrize("ask", QUESTIONS, ids=lambda a: a[0])
def test_d_p1_equals_n_p1_without_prior_decisions(
    store: duckdb.DuckDBPyConnection, arm_n: NeoTools, ask: Ask
) -> None:
    question, role, focus = ask
    n = arm_n.get_context({"question": question, "role": role, "focus": focus})
    assert n.error is None, n.error
    assert n.result[DECISIONS] == []
    d = _without_decisions(_d(store, ask))
    assert d["knowledge_keys"] == n.result["knowledge_keys"]
    assert d == _without_decisions(n.result)


@pytest.mark.parametrize("ask", QUESTIONS, ids=lambda a: a[0])
def test_d_p1_without_null_fields_equals_n_p1(
    store: duckdb.DuckDBPyConnection, arm_n: NeoTools, ask: Ask
) -> None:
    question, role, focus = ask
    n = arm_n.get_context({"question": question, "role": role, "focus": focus})
    assert _fields(_store_rows(store, spark=True)) < _fields(_store_rows(store))
    d = _d(store, ask, spark=True)
    assert d == _d(store, ask)
    assert _without_decisions(d) == _without_decisions(n.result)


@pytest.mark.parametrize(
    ("cut", "error"),
    [
        (lambda r: Rows(r.columns, r.rows, True), "the store result was truncated"),
        (
            lambda r: Rows(r.columns, [x for x in r.rows if x[0] != "catalog_tables"]),
            "the store result has no table ['catalog_tables']",
        ),
    ],
    ids=["truncated", "missing"],
)
def test_an_incomplete_store_result_is_an_error(
    store: duckdb.DuckDBPyConnection, cut: Callable[[Rows], Rows], error: str
) -> None:
    rows = cut(_store_rows(store))
    tool_input = {"question": "patient", "role": "COMMERCIAL_ANALYST"}
    out = tools.DatabricksTools(FixedExecutor(rows)).uc_get_context(tool_input, Ctx())
    assert (out.result, out.error) == (None, error)
    with pytest.raises(tools.ContextStoreError, match=re.escape(error)):
        tools.context_store(rows)


def test_the_questions_cover_every_key_form(store: duckdb.DuckDBPyConnection) -> None:
    keys = {k for ask in QUESTIONS for k in _d(store, ask)["knowledge_keys"]}
    assert {k.split(":", 1)[0] for k in keys} - {DECISIONS} == KEY_FORMS


def test_a_question_reaches_a_column_only_a_policy_restricts(
    store: duckdb.DuckDBPyConnection,
) -> None:
    tables = [t for ask in QUESTIONS for t in _d(store, ask)["tables"]]
    columns = [c for t in tables for c in t["columns"]]
    assert any(c["policies"] and not c["metrics"] for c in columns)


def _memory(store: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    cur = store.execute("SELECT * FROM pharma_semantic.memory.prior_decisions")
    names = [d[0] for d in cur.description]
    rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
    return [
        {**r, "used": r["artifacts_used"] or [], "sql": r["sql"] or []} for r in rows
    ]


def _expected(
    ctx: BuildContext, ask: Ask, result: dict[str, Any], memory: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The shared helper over the memory rows, given the result's artifacts."""
    if not result["concepts"]:
        return []
    question, _, focus = ask
    prefixes = {p for c in ctx.kb.concepts for p in c.id_prefixes}
    artifacts = {c["name"] for c in result["concepts"]}
    artifacts |= {t["table"] for t in result["tables"]}
    artifacts |= {p["name"] for p in result["data_products"]}
    artifacts |= {m["name"] for c in result["concepts"] for m in c["metrics"]}
    text = f"{question} {' '.join(focus)}"
    return prior_decisions(text, prefixes, artifacts, sorted(memory, key=_id))


def _id(row: dict[str, Any]) -> str:
    return str(row["id"])


def test_d_prior_decisions_follow_the_shared_rule(
    store: duckdb.DuckDBPyConnection, ctx: BuildContext
) -> None:
    memory = _memory(store)
    assert memory
    asks = [*QUESTIONS, *((r["question"], r["role"], []) for r in memory)]
    related = 0
    for ask in asks:
        result = _d(store, ask)
        assert result[DECISIONS] == _expected(ctx, ask, result, memory)
        related += bool(result[DECISIONS])
    assert related


def test_an_unratified_metric_has_no_expression(
    store: duckdb.DuckDBPyConnection, ctx: BuildContext
) -> None:
    [link] = [m for m in ctx.kb.metric_links if m.status != RATIFIED]
    models = [m for s in ctx.kb.semantic_models for m in s.metrics]
    assert [m.expression for m in models if m.name == link.name] != [None]
    result = _d(store, (f"{link.measures} {link.name}", "FIELD_SALES", []))
    metrics = [m for c in result["concepts"] for m in c["metrics"]]
    [metric] = [m for m in metrics if m["name"] == link.name]
    assert set(metric) == {*UNRATIFIED_FIELDS, "guidance", "key"}
    assert metric["guidance"] and metric["variant_of"] == [link.variant_of]


def test_a_replaced_table_names_its_knowledge_replacement(
    store: duckdb.DuckDBPyConnection, ctx: BuildContext
) -> None:
    old = next(
        s
        for s in ctx.kb.table_status
        if s.replaced_by and uc_table(s.replaced_by) != s.replaced_by
    )
    assert old.replaced_by is not None
    bare = old.replaced_by.rsplit(".", 1)[-1].lower()
    tables = {t["table"]: t for t in _d(store, (bare, "SUPPLY_PLANNER", []))["tables"]}
    assert old.replaced_by in tables
    row = tables[old.table]
    assert (row["status"], row["reason"]) == (old.status, old.reason)
    assert row["replaced_by"] == old.replaced_by
    assert f"table_status:{old.table}" in row["keys"]
    assert tables[old.replaced_by]["replaced_by"] is None
