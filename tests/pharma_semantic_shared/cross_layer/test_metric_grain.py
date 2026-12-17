"""A metric gives its ratified value at its grain and NULL at a coarser grouping.

Days of supply, IC attainment and TRx share are each defined at one grain: one
DC and material, one rep, goal brand and fiscal quarter, and one brand. Grouped
coarser, the ratified formula divides the wrong totals: the largest single stock
level over all demand, all sales over one rep's goal, or one over the brand
count. Each query here is arm N's P3 SQL over the seed-42 warehouse in DuckDB.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pytest
import sqlglot
from sqlglot import exp

from pharma_eval.warehouse_names import COMMITTED_DATABASE
from pharma_semantic.neo4j import tool_metric
from pharma_semantic.shared.manifest import Catalog, load_manifest
from pharma_semantic.shared.metric_specs import SharedMetricSpec, load_metric_specs
from pharma_semantic.shared.native import load_native
from pharma_settings.resources import ResourceNames

from ...pharma_data.conftest import data_dir  # noqa: F401

GRAINED = ("days_of_supply", "ic_attainment", "trx_share_by_market")
RATIFIED = {
    "days_of_supply": "MAX(on_hand_units) / (SUM(units) / 28.0)",
    "ic_attainment": (
        "SUM(trx_qty) / (MAX(trx_goal) * COUNT(DISTINCT wk_end_dt) / 13)"
    ),
    "trx_share_by_market": (
        "SUM(CASE WHEN brand_nm = share_brand THEN trx_qty ELSE 0 END)"
        " / NULLIF(SUM(trx_qty), 0)"
    ),
}
"""The knowledge expression of each metric, the value at its grain."""


@pytest.fixture(scope="module")
def specs(data_dir: Path) -> dict[str, SharedMetricSpec]:  # noqa: F811
    as_of = load_manifest(data_dir / "manifest.json").as_of
    return load_metric_specs(as_of)


@pytest.fixture(scope="module")
def source_store(
    data_dir: Path,  # noqa: F811
    specs: dict[str, SharedMetricSpec],
) -> duckdb.DuckDBPyConnection:
    """Each table the three metric sources read, under the names they read it
    by, with the seed-42 manifest's columns, types and rows."""
    catalog = Catalog(load_manifest(data_dir / "manifest.json"))
    names = ResourceNames.from_env()
    con = duckdb.connect()
    refs: set[tuple[str, str, str]] = set()
    for name in GRAINED:
        tree = sqlglot.parse_one(specs[name].source, read="databricks")
        refs |= {(t.catalog, t.db, t.name) for t in tree.find_all(exp.Table) if t.db}
    for db, schema, table in sorted(refs):
        entry = catalog.table(names.logical(f"{db}.{schema}.{table}"))
        assert entry is not None, (db, schema, table)
        con.execute(f"ATTACH IF NOT EXISTS ':memory:' AS {db}")
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {db}.{schema}")
        cols = ", ".join(
            f"CAST({c.name} AS {c.type}) AS {c.name}" for c in entry.columns
        )
        path = str(data_dir / entry.path).replace("'", "''")
        select = f"SELECT {cols} FROM read_parquet('{path}')"  # noqa: S608 - manifest names.
        con.execute(f"CREATE TABLE {db}.{schema}.{table} AS {select}")
    return con


def _query(
    con: duckdb.DuckDBPyConnection,
    spec: SharedMetricSpec,
    dimensions: Sequence[str],
    filters: Sequence[tuple[str, str]] = (),
    measure: str | None = None,
) -> dict[tuple[object, ...], object]:
    """Arm N's P3 query for the spec, by group: each row's dimension values to
    its metric value. ``measure`` stands in for the spec's own."""
    row = {
        "name": spec.name,
        "source": spec.source,
        "measure": measure or spec.measure,
        "filter": spec.filter,
        "dimensions": [d.name for d in spec.dimensions],
        "dimension_exprs": [d.expr for d in spec.dimensions],
    }
    asked = [{"column": c, "op": "=", "value": v} for c, v in filters]
    args = tool_metric.metric_args(
        {"metric": spec.name, "role": "R", "dimensions": [*dimensions]}
        | {"filters": asked}
    )
    sql, parameters = tool_metric.metric_sql(row, args)
    [duck] = sqlglot.transpile(sql, read="databricks", write="duckdb")
    rows = con.execute(duck, parameters).fetchall()
    return {tuple(r[:-1]): r[-1] for r in rows}


COARSER = [
    ("days_of_supply", ["dc_id"], []),
    ("days_of_supply", ["material_id"], []),
    ("days_of_supply", ["region"], []),
    ("days_of_supply", [], [("material_id", "FG-1001")]),
    ("ic_attainment", ["district"], []),
    ("ic_attainment", ["team", "fiscal_quarter"], []),
    ("ic_attainment", ["brand"], []),
    ("trx_share_by_market", [], []),
    ("trx_share_by_market", ["market"], []),
]
"""Groupings above each metric's grain: the review's three cases and more."""


@pytest.mark.parametrize(("name", "dimensions", "filters"), COARSER)
def test_a_coarser_grouping_gives_no_value(
    name: str,
    dimensions: list[str],
    filters: list[tuple[str, str]],
    specs: dict[str, SharedMetricSpec],
    source_store: duckdb.DuckDBPyConnection,
) -> None:
    got = _query(source_store, specs[name], dimensions, filters)
    assert got
    assert set(got.values()) == {None}, (name, dimensions, got)


@pytest.mark.parametrize(
    ("name", "dimensions", "filters"),
    [
        ("days_of_supply", ["dc_id", "material_id"], []),
        ("days_of_supply", ["dc_name", "material"], []),
        ("days_of_supply", ["material_id"], [("dc_id", "DC-CENTRAL")]),
        ("days_of_supply", [], [("dc_id", "DC-CENTRAL"), ("material_id", "FG-1001")]),
        ("ic_attainment", ["rep_id", "brand", "fiscal_quarter"], []),
        ("ic_attainment", ["district", "rep_name", "brand", "fiscal_quarter"], []),
        ("trx_share_by_market", ["brand"], []),
        ("trx_share_by_market", ["brand", "market", "quarter"], []),
        ("trx_share_by_market", ["market"], [("brand", "GLAUCEX")]),
    ],
)
def test_the_grain_keeps_the_ratified_value(
    name: str,
    dimensions: list[str],
    filters: list[tuple[str, str]],
    specs: dict[str, SharedMetricSpec],
    source_store: duckdb.DuckDBPyConnection,
) -> None:
    """At the grain the guarded measure equals the knowledge expression.

    The expression is the oracle because the knowledge layer ratified it as the
    metric's value at its grain, and the guard must not change that value.
    ``test_a_measure_matches_hand_arithmetic`` checks the measures against
    numbers worked out by hand. Groupings that add a dimension to the grain are
    not run here: days of supply by DC, material and material type, IC
    attainment with team or territory, and TRx share by brand with week, month,
    channel, plan or territory. Each group still holds one grain, so the guard
    passes it.
    """
    spec = specs[name]
    got = _query(source_store, spec, dimensions, filters)
    want = _query(source_store, spec, dimensions, filters, RATIFIED[name])
    assert [v for v in want.values() if v is not None]
    assert got == pytest.approx(want), name


@pytest.mark.parametrize(("name", "dimensions", "filters"), COARSER)
def test_the_snowflake_measure_gives_no_value_either(
    name: str,
    dimensions: list[str],
    filters: list[tuple[str, str]],
    specs: dict[str, SharedMetricSpec],
    source_store: duckdb.DuckDBPyConnection,
) -> None:
    """The native Snowflake spec's measure, run over the same rows."""
    native = load_native(COMMITTED_DATABASE, "2026-09-30").metrics[name]
    got = _query(source_store, specs[name], dimensions, filters, native.measure)
    assert got
    assert set(got.values()) == {None}, (name, dimensions, got)


Rows = list[tuple[object, ...]]
HAND: list[tuple[str, str | None, Rows, float | None]] = [
    (
        "days_of_supply",
        "dc_id, material_id, on_hand_units, units",
        [("DC-A", "M1", 280, 100), ("DC-A", "M1", 280, 40)],
        280 / (140 / 28),
    ),
    ("days_of_supply", None, [("DC-A", "M2", 50, 28)], None),
    ("days_of_supply", None, [("DC-B", "M1", 50, 28)], None),
    (
        "ic_attainment",
        "rep_id, goal_brand, fqtr, trx_qty, trx_goal, wk_end_dt",
        [("R1", "B1", "Q1", 30, 1300, "w1"), ("R1", "B1", "Q1", 20, 1300, "w2")],
        50 / (1300 * 2 / 13),
    ),
    ("ic_attainment", None, [("R2", "B1", "Q1", 20, 1300, "w1")], None),
    ("ic_attainment", None, [("R1", "B2", "Q1", 20, 1300, "w1")], None),
    ("ic_attainment", None, [("R1", "B1", "Q2", 20, 1300, "w1")], None),
    (
        "trx_share_by_market",
        "share_brand, brand_nm, trx_qty",
        [("B1", "B1", 30), ("B1", "B2", 70)],
        30 / 100,
    ),
    ("trx_share_by_market", None, [("B2", "B1", 30), ("B2", "B2", 70)], None),
]
"""Rows of each metric's source columns and the value worked out by hand. A
case without columns adds its rows to the last case with columns: one more DC,
material, rep, goal brand, quarter or share brand, which gives NULL."""


@dataclass(frozen=True)
class HandCase:
    name: str
    columns: str
    rows: tuple[tuple[object, ...], ...]
    want: float | None


def _hand_cases() -> list[HandCase]:
    cases = []
    columns, base = "", []
    for name, cols, rows, want in HAND:
        if cols is not None:
            columns, base = cols, rows
        extra = rows if cols is None else []
        cases.append(HandCase(name, columns, (*base, *extra), want))
    return cases


@pytest.mark.parametrize("arm", ["shared", "snowflake"])
@pytest.mark.parametrize("case", _hand_cases())
def test_a_measure_matches_hand_arithmetic(
    arm: str, case: HandCase, specs: dict[str, SharedMetricSpec]
) -> None:
    """Each measure over a few rows: the value at one grain, NULL over two."""
    if arm == "shared":
        measure = specs[case.name].measure
    else:
        native = load_native(COMMITTED_DATABASE, "2026-09-30")
        measure = native.metrics[case.name].measure
    con = duckdb.connect()
    marks = ", ".join("?" * len(case.columns.split(",")))
    # The SQL is built from this file's constants and the committed specs.
    values = f"(VALUES ({marks})) AS v({case.columns})"
    create = f"CREATE TABLE t AS SELECT * FROM {values}"  # noqa: S608
    con.execute(create, case.rows[0])
    con.executemany(f"INSERT INTO t VALUES ({marks})", case.rows[1:])  # noqa: S608
    select = f"SELECT {measure} FROM t"  # noqa: S608
    [duck] = sqlglot.transpile(select, read="databricks", write="duckdb")
    [(got,)] = con.execute(duck).fetchall()
    assert got == (None if case.want is None else pytest.approx(case.want))
