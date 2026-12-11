"""Base tools on a Snowflake run [snowflake.md step 3.3].

A Snowflake run reads eval/config/tables.snowflake.json when the harness names
contracts/tables.json, with the database part swapped for SNOWFLAKE_DATABASE.
The tools stamp the backend's platform and send the Snowflake descriptions, which
name no Databricks catalog. A Databricks run keeps today's text.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from pharma_eval.agent.base_tools import BaseTools, TableCatalog
from pharma_eval.agent.cli import table_catalog_path
from pharma_eval.agent.config import HarnessConfig, WarehouseSource
from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.agent.sql_backends import QueryResult
from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG
from pharma_semantic.shared.tool_contract import (
    BASE_TOOL_SCHEMAS,
    SNOWFLAKE_BASE_TOOL_SCHEMAS,
    Platform,
)
from pharma_settings import EnvFileError

DATABRICKS_TERMS = ("pharma_demo", "supply_demo", "unity catalog", "foreign catalog")


@pytest.fixture
def snowflake_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "NEO4J_FIELD_SEMANTIC_PHARMA")


def _tools(backend: FakeSqlBackend) -> BaseTools:
    return BaseTools(TableCatalog.load(SNOWFLAKE_CATALOG), backend)


def test_snowflake_run_swaps_the_contract_catalog() -> None:
    harness = HarnessConfig()
    assert harness.table_catalog == "contracts/tables.json"
    path = table_catalog_path(harness, WarehouseSource.SNOWFLAKE)
    assert path == SNOWFLAKE_CATALOG


def test_databricks_run_keeps_the_contract_catalog() -> None:
    path = table_catalog_path(HarnessConfig(), WarehouseSource.DATABRICKS)
    assert path == Path("contracts/tables.json")


@pytest.mark.parametrize("source", list(WarehouseSource))
def test_another_catalog_is_used_as_written(source: WarehouseSource) -> None:
    harness = replace(HarnessConfig(), table_catalog="tmp/my_tables.json")
    assert table_catalog_path(harness, source) == Path("tmp/my_tables.json")


def test_list_tables_returns_lower_case_snowflake_names(
    snowflake_env: None, ctx: ToolContext
) -> None:
    out = _tools(FakeSqlBackend(platform=Platform.SNOWFLAKE)).list_tables({}, ctx)
    names = [t["table_name"] for t in out.result]
    committed = json.loads(SNOWFLAKE_CATALOG.read_text(encoding="utf-8"))
    assert names == sorted(t["fq_name"].lower() for t in committed["tables"])
    assert "neo4j_field_semantic_pharma.core.product" in names
    assert "neo4j_field_semantic_pharma.supply.bom" in names
    assert out.meta.platform is Platform.SNOWFLAKE


def test_catalog_load_swaps_the_database(
    monkeypatch: pytest.MonkeyPatch, ctx: ToolContext
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "pharma_dev")
    backend = FakeSqlBackend(platform=Platform.SNOWFLAKE)
    names = [t["table_name"] for t in _tools(backend).list_tables({}, ctx).result]
    assert "pharma_dev.core.product" in names
    assert all(n.startswith("pharma_dev.") for n in names)
    out = _tools(backend).describe_table({"table": "core.product"}, ctx)
    assert backend.calls == [
        (ctx.principal.name, "SELECT * FROM pharma_dev.core.product LIMIT 3")
    ]
    assert out.meta.sql[0].sql == "SELECT * FROM pharma_dev.core.product LIMIT 3"


def test_snowflake_catalog_needs_the_database_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SNOWFLAKE_DATABASE", raising=False)
    with pytest.raises(EnvFileError, match="SNOWFLAKE_DATABASE"):
        TableCatalog.load(SNOWFLAKE_CATALOG)


def test_describe_table_samples_rows_through_the_snowflake_backend(
    snowflake_env: None, ctx: ToolContext
) -> None:
    backend = FakeSqlBackend(
        platform=Platform.SNOWFLAKE,
        responder=lambda sql: QueryResult(columns=["PROD_NDC11"], rows=[["1"]]),
    )
    out = _tools(backend).describe_table({"table": "CORE.PRODUCT"}, ctx)
    assert out.error is None
    sql = "SELECT * FROM neo4j_field_semantic_pharma.core.product LIMIT 3"
    assert backend.calls == [(ctx.principal.name, sql)]
    assert out.result["table"] == "neo4j_field_semantic_pharma.core.product"
    assert out.result["sample_rows"] == [{"PROD_NDC11": "1"}]
    assert out.meta.platform is Platform.SNOWFLAKE
    assert [s.platform for s in out.meta.sql] == [Platform.SNOWFLAKE]


def test_run_sql_stamps_snowflake(snowflake_env: None, ctx: ToolContext) -> None:
    backend = FakeSqlBackend(platform=Platform.SNOWFLAKE)
    sql = "SELECT COUNT(*) FROM neo4j_field_semantic_pharma.core.product"
    out = _tools(backend).run_sql({"sql": sql}, ctx)
    assert out.error is None
    assert out.meta.platform is Platform.SNOWFLAKE
    assert [(s.platform, s.sql) for s in out.meta.sql] == [(Platform.SNOWFLAKE, sql)]
    refused = _tools(backend).run_sql({"sql": "DROP TABLE x"}, ctx)
    assert refused.error is not None
    assert [s.platform for s in refused.meta.sql] == [Platform.SNOWFLAKE]


def test_the_schema_sets_have_the_same_keys() -> None:
    assert list(SNOWFLAKE_BASE_TOOL_SCHEMAS) == list(BASE_TOOL_SCHEMAS)
    for name, schema in SNOWFLAKE_BASE_TOOL_SCHEMAS.items():
        expected = BASE_TOOL_SCHEMAS[name].input_schema
        assert schema.input_schema.keys() == expected.keys()
        assert schema.input_schema["required"] == expected["required"]


def test_snowflake_definitions_name_no_databricks_catalog(snowflake_env: None) -> None:
    registry = ToolRegistry()
    _tools(FakeSqlBackend(platform=Platform.SNOWFLAKE)).register(registry)
    text = json.dumps(registry.definitions()).lower()
    assert registry.names() == list(BASE_TOOL_SCHEMAS)
    for term in DATABRICKS_TERMS:
        assert term not in text
    assert "snowflake sql" in text
    assert "databricks" not in text


def test_databricks_definitions_keep_todays_text() -> None:
    registry = ToolRegistry()
    BaseTools(TableCatalog(), FakeSqlBackend(platform=Platform.DATABRICKS)).register(
        registry
    )
    by_name = {d["name"]: d for d in registry.definitions()}
    assert by_name["list_tables"]["description"] == (
        "List the tables of the pharma_demo and supply_demo catalogs with row counts "
        "and table comments."
    )
    assert by_name["describe_table"]["description"] == (
        "Describe one table: its columns, types, comments and a few sample rows."
    )
    table = by_name["describe_table"]["input_schema"]["properties"]["table"]
    assert table["description"] == (
        "Fully qualified table name, for example "
        "pharma_demo.mart.pyr_shr_wk or supply_demo.dbo.bom."
    )
    assert by_name["run_sql"]["description"] == (
        "Run one read-only Databricks SQL query. It may read and join tables of "
        "both catalogs. Returns at most 200 rows and times out after 60 seconds."
    )
