"""The two sides the cross-layer pairs run on, built from one build context: D's
compiled layer, its store in DuckDB and its UC information schema, and arm N's
load plan with the metric specs and reference sets."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.neo4j.catalog import ManifestCatalogReader, compile_catalog
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.reference import compile_reference
from pharma_semantic.neo4j.semantic import compile_metric_specs, compile_semantics
from pharma_semantic.shared.manifest import Catalog, load_manifest
from pharma_settings.resources import ResourceNames

from ...pharma_data.conftest import data_dir  # noqa: F401
from ...pharma_semantic_databricks.conftest import compiled, ctx  # noqa: F401
from ...pharma_semantic_databricks.test_get_context import store  # noqa: F401
from ...pharma_semantic_databricks.test_tools import UcExecutor, uc  # noqa: F401
from .sides import (
    DSide,
    NSide,
    PairGraph,
    SharedMetric,
    shared_metrics,
    warehouse_tables,
)


@pytest.fixture(scope="module")
def warehouse(
    store: duckdb.DuckDBPyConnection,  # noqa: F811
    data_dir: Path,  # noqa: F811
    ctx: BuildContext,  # noqa: F811
) -> duckdb.DuckDBPyConnection:
    """D's store with each table the warehouse P7 sets read, under the run's
    ResourceNames, with the seed-42 manifest's columns and types and its rows
    from the manifest's parquet file [p7-seed rule 1, cross-layer rule 13]."""
    catalog = Catalog(load_manifest(data_dir / "manifest.json"))
    names = ResourceNames.from_env()
    databases = store.execute("SELECT database_name FROM duckdb_databases()")
    attached = {r[0] for r in databases.fetchall()}
    for ref in warehouse_tables(ctx.kb.warehouse_sets):
        table = catalog.table(ref)
        assert table is not None, ref
        target = names.physical(ref)
        db, schema, _ = target.split(".")
        if db not in attached:
            store.execute(f"ATTACH ':memory:' AS {db}")
            attached.add(db)
        store.execute(f"CREATE SCHEMA IF NOT EXISTS {db}.{schema}")
        casts = (f"CAST({c.name} AS {c.type}) AS {c.name}" for c in table.columns)
        cols = ", ".join(casts)
        source = str(data_dir / table.path).replace("'", "''")
        select = f"SELECT {cols} FROM read_parquet('{source}')"  # noqa: S608 - names from the manifest.
        store.execute(f"CREATE TABLE {target} AS {select}")
    return store


@pytest.fixture(scope="module")
def d_side(
    warehouse: duckdb.DuckDBPyConnection,
    uc: UcExecutor,  # noqa: F811
    compiled: Path,  # noqa: F811
    ctx: BuildContext,  # noqa: F811
) -> DSide:
    imported = frozenset(s.name for s in ctx.kb.imported_sets)
    return DSide(warehouse, uc, compiled, imported)


@pytest.fixture(scope="module")
def n_side(
    ctx: BuildContext,  # noqa: F811
    warehouse: duckdb.DuckDBPyConnection,
) -> NSide:
    plan = LoadPlan()
    compile_catalog(plan, ManifestCatalogReader(ctx.manifest), ctx.kb)
    compile_semantics(plan, ctx.kb)
    compile_metric_specs(plan, ctx.kb, ctx.manifest.as_of)
    compile_reference(plan, ctx.kb, ctx.reference)
    return NSide(PairGraph(plan), warehouse)


@pytest.fixture(scope="module")
def metrics(ctx: BuildContext) -> list[SharedMetric]:  # noqa: F811
    return shared_metrics(ctx.manifest.as_of)
