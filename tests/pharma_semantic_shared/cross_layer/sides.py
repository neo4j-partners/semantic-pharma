"""The seam between the cross-layer tests and the two layers' tools.

The tests in this folder hold docs/b3/tool-contract.md's "equal when" rules. They
reach each layer only through a side. Each side method runs one tool offline: D
through its compiled layer, its store in DuckDB and its UC information schema;
N through its load plan, read by ``PairGraph``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
import yaml

from pharma_semantic.databricks import tools
from pharma_semantic.databricks.common import METRICS_SCHEMA, TOOLS_SCHEMA, uc_table
from pharma_semantic.neo4j import tool_metric
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge import WarehouseSet
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_settings.resources import ResourceNames

from ...pharma_semantic_databricks.conftest import PlanGraph, Row
from ...pharma_semantic_databricks.test_get_context import (
    DECISIONS,
    FixedExecutor,
    _d,
)
from ...pharma_semantic_databricks.test_tools import Ctx, Rows, UcExecutor

ROLE = "MARKET_ACCESS"
"""P3's role is checked and otherwise unused on both sides [revision 3.3]."""
D_PATH_COLUMNS = "path from_concept to_concept description transform max_depth "
D_PATH_COLUMNS += "ordinal step"


@dataclass(frozen=True)
class MetricFilter:
    column: str
    op: str
    value: str


@dataclass(frozen=True)
class MetricQuery:
    """What a side compiles a P3 call to, before any SQL runs: the shared spec's
    source and expression, and the call's dimensions and filters."""

    source_table: str
    expression: str
    dimensions: tuple[str, ...]
    filters: tuple[MetricFilter, ...]


@dataclass(frozen=True)
class SharedMetric:
    """A ratified metric spec from the shared knowledge."""

    name: str
    source_table: str
    expression: str
    dimensions: tuple[str, ...]
    filter_columns: tuple[str, ...]


@dataclass(frozen=True)
class JoinAnswer:
    """A P4 answer: the chosen approved paths in order, each with its steps and
    transform, or the error."""

    paths: tuple[str, ...]
    steps: tuple[tuple[str, ...], ...]
    transforms: tuple[str | None, ...]
    error: str | None = None


def shared_metrics(as_of: str) -> list[SharedMetric]:
    """The ratified metric specs of the shared knowledge."""
    return [
        SharedMetric(
            name,
            s.source,
            s.measure,
            tuple(d.name for d in s.dimensions),
            s.filter_columns,
        )
        for name, s in load_metric_specs(as_of).items()
        if s.status == "ratified"
    ]


def _answer(result: Mapping[str, Any] | None, error: str | None) -> JoinAnswer:
    if result is None:
        return JoinAnswer((), (), (), error)
    paths = result["paths"]
    return JoinAnswer(
        tuple(p["name"] for p in paths),
        tuple(tuple(p["steps"]) for p in paths),
        tuple(p["transform"] for p in paths),
        error,
    )


def _run_cut(
    store: duckdb.DuckDBPyConnection,
    sql: str,
    parameters: Mapping[str, object],
    max_rows: int,
) -> Rows:
    """Databricks ``sql`` run on the store in DuckDB's dialect, its ``:name``
    markers bound, cut at the row limit as the warehouse cuts it."""
    [duck] = sqlglot.transpile(sql, read="databricks", write="duckdb")
    cur = store.execute(duck, dict(parameters))
    columns = [c[0] for c in cur.description]
    rows = [list(r) for r in cur.fetchall()]
    return Rows(columns, rows[:max_rows], len(rows) > max_rows)


def warehouse_tables(sets: Sequence[WarehouseSet]) -> list[str]:
    """The UC name of each table a warehouse P7 set reads."""
    fields = {f.rpartition(".")[0] for ws in sets for f in ws.fields.values()}
    return sorted({uc_table(r) for r in fields | {ws.from_table for ws in sets}})


@dataclass(frozen=True)
class StoreRunner:
    """N's warehouse in the pair tests: N's statement on D's seeded store with
    the parameters N bound, cut at the row limit as the warehouse cuts it.
    ``ran`` keeps each statement in the order it ran [seq S1]."""

    store: duckdb.DuckDBPyConnection
    ran: list[str] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: object,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        self.ran.append(sql)
        return _run_cut(self.store, sql, parameters or {}, max_rows)


def _function_body(compiled: Path, name: str) -> str:
    """D's compiled function ``name``, with its parameters as ``:name`` markers."""
    sql = (compiled / "sql" / "60_functions.sql").read_text(encoding="utf-8")
    head = f"CREATE OR REPLACE FUNCTION {TOOLS_SCHEMA}.{name}("
    [create] = [s for s in sql.split(";\n") if head in s]
    body = create.split("\nRETURN\n", 1)[1].rstrip().rstrip(";")
    return re.sub(rf"(?<![.\w]){name}\.(\w+)", r":\1", body)


@dataclass(frozen=True)
class BranchExecutor:
    """The warehouse for D's ``uc_get_reference`` call: it checks the call the
    handler sends, then runs the asked set's branch of the compiled function on
    the store with the parameters the handler bound, cut at the row limit as
    the warehouse cuts it."""

    store: duckdb.DuckDBPyConnection
    sql: str
    set_name: str
    key: str | None

    def execute(
        self,
        sql: str,
        principal: object,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        bound = self._check_call(sql, parameters)
        return _run_cut(self.store, self.sql, bound, max_rows)

    def _check_call(
        self, sql: str, parameters: Mapping[str, object] | None
    ) -> dict[str, object]:
        """The call names D's function with the two inputs as markers, each cast
        to STRING, and binds exactly the asked set and the normalised key, so a
        wrong set, a wrong key or a stray parameter fails. An empty key is no
        key, a typed STRING NULL [contract S1, neo-layer-9 rule 21]. Returns
        the parameters as received, for the branch to run with."""
        function = ResourceNames.from_env().physical(f"{TOOLS_SCHEMA}.get_reference")
        markers = "CAST(:set_name AS STRING), CAST(:key AS STRING)"
        call = f"SELECT * FROM {function}({markers})"  # noqa: S608 - no input in the text.
        expected = {"set_name": self.set_name, "key": self.key or None}
        assert parameters is not None, (sql, parameters)
        bound = dict(parameters)
        assert (sql, bound) == (call, expected), (sql, bound)
        return bound


def d_name(name: str) -> str:
    """A shared knowledge name as D names it: a metric's view, a certified
    query's function or a table's UC name, after the ResourceNames mapping
    [contract 3.8, P2 ``object``]."""
    if name in load_metric_specs("2000-01-01"):
        name = f"{METRICS_SCHEMA}.{name}"
    elif name in tools.certified_queries():
        name = f"{TOOLS_SCHEMA}.{name}"
    else:
        name = uc_table(name)
    return ResourceNames.from_env().physical(name)


@dataclass(frozen=True)
class DSide:
    store: duckdb.DuckDBPyConnection
    uc: UcExecutor
    compiled: Path
    imported_sets: frozenset[str]

    def context_keys(
        self, question: str, role: str, focus: Sequence[str]
    ) -> frozenset[str]:
        result = _d(self.store, (question, role, [*focus]))
        return frozenset(k for k in result["knowledge_keys"] if DECISIONS not in k)

    def describe_object(self, name: str) -> Mapping[str, Any]:
        out = tools.DatabricksTools(self.uc).uc_describe_object(
            {"object": d_name(name)}, Ctx()
        )
        assert out.error is None, out.error
        result: Mapping[str, Any] = out.result
        return result

    def metric_query(
        self,
        metric: str,
        dimensions: Sequence[str],
        filters: Sequence[MetricFilter],
    ) -> MetricQuery | str:
        """D's P3 input check, then the source and measure of the metric view it
        runs ``MEASURE()`` over."""
        args = {"metric": metric, "role": ROLE, "dimensions": [*dimensions]}
        given = tools.metric_input(args | {"filters": [vars(f) for f in filters]})
        try:
            _, parameters = tools.metric_sql(given)
        except tools.ToolInputError as exc:
            return str(exc)
        view = yaml.safe_load(
            (self.compiled / "metric_views" / f"{metric}.yaml").read_text()
        )
        [measure] = [m["expr"] for m in view["measures"] if m["name"] == metric]
        assert len(parameters) == len(filters)
        return MetricQuery(
            view["source"], measure, tuple(dict.fromkeys(dimensions)), tuple(filters)
        )

    def join_path(
        self, paths: Sequence[Mapping[str, Any]], start: str, end: str
    ) -> JoinAnswer:
        """D's P4 over the rows its compiled ``join_paths`` function gives for
        these paths: one per step, by path name, then step."""
        rows = [
            [
                *(p["name"], p["from_concept"], p["to_concept"], p["description"]),
                *(p.get("transform"), p.get("max_depth"), i, step),
            ]
            for p in sorted(paths, key=lambda p: p["name"])
            for i, step in enumerate(p["steps"], 1)
        ]
        executor = FixedExecutor(Rows(D_PATH_COLUMNS.split(), rows))
        out = tools.DatabricksTools(executor).uc_join_path(
            {"from": start, "to": end}, Ctx()
        )
        return _answer(out.result, out.error)

    def certified_sql(self, name: str) -> str:
        return _function_body(self.compiled, name)

    def reference(self, set_name: str, key: str | None) -> Mapping[str, Any]:
        """The whole envelope of D's ``uc_get_reference`` handler as the model
        sees it (review NIT 3), its call run as the asked set's branch of the
        compiled function, in the function's order. An imported set's branch
        reads ``reference_rows``. A warehouse
        set's branch reads the seeded warehouse tables [p7-seed rule 1]. Any
        other set, or a set whose branch is missing, raises (review R2-S1)."""
        body = _function_body(self.compiled, "get_reference")
        inner, order = body.split("SELECT * FROM (\n  ", 1)[1].rsplit("\n)\n", 1)
        branches = inner.split("\n  UNION ALL\n  ")
        own = [b for b in branches if f"'{set_name}' AS set_name" in b]
        if not own and set_name in self.imported_sets:
            own = [b for b in branches if "' AS set_name" not in b]
        if not own:
            raise ValueError(f"no get_reference branch for set {set_name!r}")
        [branch] = own
        sql = f"SELECT * FROM (\n  {branch}\n)\n{order}"  # noqa: S608
        executor = BranchExecutor(self.store, sql, set_name, key)
        [tool] = [t for t in tools.MIRRORED if t.tool == "uc_get_reference"]
        handler = tools.DatabricksTools(executor).mirrored(tool)
        return handler({"set_name": set_name, "key": key}, Ctx()).model_view()


class PairGraph(PlanGraph):
    """``PlanGraph`` with the reads P2's metric and query branches, P3's spec,
    P6's node text and P7 need."""

    def __init__(self, plan: LoadPlan) -> None:
        super().__init__(plan)
        self._answers |= {
            "describe_object": self._describe_any,
            "metric_spec": self._metric_spec,
            "certified_query": self._certified_query,
            "reference_sets": self._reference_sets,
            "reference_imported": self._reference_imported,
            "context_decisions": lambda _: [],
        }
        """P1 is equal without prior decisions offline, so none are read."""

    def _describe_any(self, params: Row) -> list[Row]:
        name = params["objectName"].lower()
        rows = [
            {
                "rank": 1,
                "name": k,
                "description": m.get("description"),
                "comment": None,
                "warehouse_comment": None,
                "columns": [],
                "definition": m.get("measure"),
            }
            for k, m in self.nodes("Metric").items()
            if k.lower() == name and m.get("status") == params["ratified"]
        ] + [
            {
                "rank": 2,
                "name": k,
                "description": q["description"],
                "comment": None,
                "warehouse_comment": None,
                "columns": [],
                "definition": q["text"],
            }
            for k, q in self.nodes("CertifiedQuery").items()
            if k.lower() == name
        ]
        return rows or self._describe_object(params)

    def _metric_spec(self, params: Row) -> list[Row]:
        m = self.nodes("Metric")[params["metricName"]]
        return [
            {
                "name": params["metricName"],
                "source": m["source"],
                "measure": m["measure"],
                "filter": m["filter"],
                "dimensions": m["dimensions"],
                "dimension_exprs": m["dimensionExprs"],
            }
        ]

    def _certified_query(self, params: Row) -> list[Row]:
        q = self.nodes("CertifiedQuery")[params["queryName"]]
        return [{"name": params["queryName"], **q}]

    def _reference_sets(self, _: Row) -> list[Row]:
        return [
            {
                "name": k,
                "kind": s["kind"],
                "source": s["source"],
                "key": s["key"],
                "fields": s["fields"],
                "columns": s.get("columns"),
                "join": s.get("join"),
            }
            for k, s in self.nodes("ReferenceSet").items()
        ]

    def _reference_imported(self, params: Row) -> list[Row]:
        """The rule 4 query: the key parts and data of every row of one set, in
        stored order. The key match, order and cut are ``tools.py``'s, so the
        pair test checks them [neo-layer-9 rule 25]."""
        assert set(params) == {"setName"}, params
        rows = self.nodes("ReferenceRow")
        has_row = self.plan.rel_rows("HAS_ROW:ReferenceSet->ReferenceRow")
        return [
            {"keyValues": rows[r["end"]]["keyValues"], "data": rows[r["end"]]["data"]}
            for r in has_row
            if r["start"] == params["setName"]
        ]


@dataclass(frozen=True)
class NSide:
    graph: PairGraph
    store: duckdb.DuckDBPyConnection | None = None
    """D's seeded store, for N's warehouse P7 sets [p7-seed]."""

    @property
    def tools(self) -> NeoTools:
        if self.store is None:
            return NeoTools(self.graph)
        warehouse = Warehouse(StoreRunner(self.store), (duckdb.Error,))
        return NeoTools(self.graph, warehouse=warehouse)

    def context_keys(
        self, question: str, role: str, focus: Sequence[str]
    ) -> frozenset[str]:
        out = self.tools.get_context(
            {"question": question, "role": role, "focus": [*focus]}
        )
        assert out.error is None, out.error
        return frozenset(k for k in out.result["knowledge_keys"] if DECISIONS not in k)

    def describe_object(self, name: str) -> Mapping[str, Any]:
        out = self.tools.describe_object({"object": name})
        assert out.error is None, out.error
        result: Mapping[str, Any] = out.result
        return result

    def metric_query(
        self,
        metric: str,
        dimensions: Sequence[str],
        filters: Sequence[MetricFilter],
    ) -> MetricQuery | str:
        """N's P3 SQL build over the Metric node's spec."""
        args = {"metric": metric, "role": ROLE, "dimensions": [*dimensions]}
        given = tool_metric.metric_args(args | {"filters": [vars(f) for f in filters]})
        [spec] = self.graph._metric_spec({"metricName": metric})
        try:
            _, parameters = tool_metric.metric_sql(spec, given)
        except tool_metric.MetricInputError as exc:
            return str(exc)
        assert len(parameters) == len(filters)
        return MetricQuery(
            spec["source"],
            spec["measure"],
            tuple(dict.fromkeys(dimensions)),
            tuple(filters),
        )

    def join_path(
        self, paths: Sequence[Mapping[str, Any]], start: str, end: str
    ) -> JoinAnswer:
        rows = [
            {
                "name": p["name"],
                "from_concept": p["from_concept"],
                "to_concept": p["to_concept"],
                "description": p["description"],
                "steps": p["steps"],
                "transform": p.get("transform"),
                "max_depth": p.get("max_depth"),
            }
            for p in paths
        ]
        graph = PairGraph(self.graph.plan)
        graph._answers["join_paths"] = lambda _: rows
        out = NeoTools(graph).join_path({"from": start, "to": end})
        return _answer(out.result, out.error)

    def certified_sql(self, name: str) -> str:
        text: str = self.graph.nodes("CertifiedQuery")[name]["text"]
        return text

    def reference(self, set_name: str, key: str | None) -> Mapping[str, Any]:
        """The whole envelope of N's ``get_reference`` as the model sees it, as
        the run's principal: a warehouse set's statement is its shown text
        [neo-layer-9 rule 22 R2]."""
        args = {"set_name": set_name, "key": key}
        return self.tools.get_reference(args, Ctx()).model_view()

    def reference_record(
        self, set_name: str, key: str | None
    ) -> tuple[Mapping[str, Any], list[str]]:
        """N's ``get_reference`` audit record, ``to_dict``, with each statement
        its warehouse ran, in order [seq S1]."""
        assert self.store is not None, set_name
        runner = StoreRunner(self.store)
        neo = NeoTools(self.graph, warehouse=Warehouse(runner, (duckdb.Error,)))
        args = {"set_name": set_name, "key": key}
        return neo.get_reference(args, Ctx()).to_dict(), runner.ran
