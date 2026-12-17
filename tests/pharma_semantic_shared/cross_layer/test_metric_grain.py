"""A metric gives its ratified value at its grain and NULL at a coarser grouping.

Days of supply, IC attainment and TRx share are each defined at one grain: one
DC and material, one rep, goal brand and fiscal quarter, and one brand. Grouped
coarser, the ratified formula divides the wrong totals: the largest single stock
level over all demand, all sales over one rep's goal, or one over the brand
count. Each query here is arm N's P3 SQL over the seed-42 warehouse in DuckDB.
"""

from __future__ import annotations

from collections.abc import Sequence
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
