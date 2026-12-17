"""SQL text for Databricks and T-SQL, which tests cannot run locally."""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_load.dialects import DatabricksDialect, DuckDbDialect, TsqlDialect
from pharma_load.fingerprint import fingerprint_sql
from pharma_load.manifest import ColumnSpec, TableSpec
from pharma_load.sqltypes import parse_type
from pharma_semantic.shared.tool_contract import Platform


def _table(comment: str, columns: list[tuple[str, str, str]]) -> TableSpec:
    return TableSpec(
        platform=Platform.DATABRICKS,
        namespace="pharma_demo.core",
        name="Product",
        rel_path="databricks/core/product.parquet",
        path=Path("/data/databricks/core/product.parquet"),
        row_count=3,
        content_hash="",
        comment=comment,
        columns=tuple(ColumnSpec(n, parse_type(t), c) for n, t, c in columns),
    )


def test_databricks_literal_escapes_with_backslashes() -> None:
    dialect = DatabricksDialect()
    assert dialect.literal("client's") == "'client\\'s'"
    assert dialect.literal("a\\b") == "'a\\\\b'"
    assert dialect.quote("we`ird") == "`we``ird`"


def test_databricks_create_table_applies_only_manifest_comments() -> None:
    table = _table(
        "One row per NDC, including the client's own.",
        [("ndc11", "STRING", "11-digit NDC"), ("price", "DECIMAL(12,2)", "")],
    )
    [sql] = DatabricksDialect().create_table_sql(table)
    assert sql == (
        "CREATE OR REPLACE TABLE `pharma_demo`.`core`.`product` (\n"
        "  `ndc11` STRING COMMENT '11-digit NDC',\n"
        "  `price` DECIMAL(12,2)\n"
        ")\n"
        "COMMENT 'One row per NDC, including the client\\'s own.'"
    )


def test_databricks_create_table_without_comments() -> None:
    [sql] = DatabricksDialect().create_table_sql(_table("", [("week", "DATE", "")]))
    assert "COMMENT" not in sql


def test_databricks_insert_casts_to_manifest_types() -> None:
    table = _table("", [("ndc11", "STRING", ""), ("week", "DATE", "")])
    sql = DatabricksDialect().insert_from_parquet_sql(
        table, "/Volumes/pharma_demo/staging/load/databricks/core/product.parquet"
    )
    assert sql == (
        "INSERT INTO `pharma_demo`.`core`.`product`\n"
        "SELECT\n"
        "  CAST(`ndc11` AS STRING) AS `ndc11`,\n"
        "  CAST(`week` AS DATE) AS `week`\n"
        "FROM read_files('/Volumes/pharma_demo/staging/load/databricks/core/"
        "product.parquet', format => 'parquet')"
    )


def test_databricks_metadata_sql() -> None:
    dialect = DatabricksDialect()
    assert dialect.columns_sql("pharma_demo", "Core", "Product") == (
        "SELECT column_name, full_data_type, numeric_precision, numeric_scale, "
        "comment FROM `pharma_demo`.information_schema.columns "
        "WHERE table_schema = 'core' AND table_name = 'product' "
        "ORDER BY ordinal_position"
    )
    assert dialect.create_schema_sql("pharma_demo", "raw_3p") == (
        "CREATE SCHEMA IF NOT EXISTS `pharma_demo`.`raw_3p`"
    )
    assert dialect.canonical_type("decimal(18, 6)", 18, 6) == "DECIMAL(18,6)"
    assert dialect.canonical_type("string", None, None) == "STRING"


def test_tsql_metadata_and_types() -> None:
    dialect = TsqlDialect()
    assert dialect.table_ref("SUPPLY_DEMO", "dbo", "BOM") == "[SUPPLY_DEMO].[dbo].[BOM]"
    assert "[SUPPLY_DEMO].INFORMATION_SCHEMA.COLUMNS" in dialect.columns_sql(
        "SUPPLY_DEMO", "dbo", "BOM"
    )
    assert dialect.literal("O'Brien") == "'O''Brien'"
    expected = {
        ("varchar", None, None): "STRING",
        ("int", 10, 0): "INT",
        ("bigint", 19, 0): "BIGINT",
        ("float", 53, None): "DOUBLE",
        ("decimal", 18, 6): "DECIMAL(18,6)",
        ("date", None, None): "DATE",
        ("datetime2", None, None): "TIMESTAMP",
        ("bit", None, None): "BOOLEAN",
    }
    for (raw, precision, scale), name in expected.items():
        assert dialect.canonical_type(raw, precision, scale) == name


def test_fingerprint_sql_sums_the_numeric_columns() -> None:
    """A changed number moves a sum, even when the count, min and max stay put."""
    types = [("A", "INT"), ("B", "BIGINT"), ("C", "DECIMAL(12,2)"), ("D", "DOUBLE")]
    columns = tuple(ColumnSpec(n, parse_type(t), "") for n, t in types)
    sql = fingerprint_sql("t", columns, TsqlDialect())
    assert "SUM(CAST([A] AS BIGINT)) AS s0" in sql  # T-SQL SUM of an INT overflows
    assert "SUM(CAST([B] AS BIGINT)) AS s1" in sql
    assert "SUM([C]) AS s2" in sql
    assert "SUM([D]) AS s3" in sql
    text = tuple(ColumnSpec(n, parse_type(t), "") for n, t in [("S", "STRING")])
    assert " AS s0" not in fingerprint_sql("t", text, TsqlDialect())


def test_tsql_is_read_only() -> None:
    with pytest.raises(NotImplementedError):
        TsqlDialect().create_schema_sql("SUPPLY_DEMO", "dbo")


def test_fingerprint_sql_is_portable() -> None:
    columns = tuple(
        ColumnSpec(n, parse_type(t), "")
        for n, t in [("NDC", "STRING"), ("IS_ACTIVE", "BOOLEAN"), ("EFF_TO", "DATE")]
    )
    sql = fingerprint_sql("[SUPPLY_DEMO].[dbo].[X]", columns, TsqlDialect())
    assert sql == (
        "SELECT\n"
        "  COUNT(*) AS row_count,\n"
        "  COUNT(*) - COUNT([NDC]) AS n0,\n"
        "  COUNT(DISTINCT [NDC]) AS d0,\n"
        "  MIN([NDC]) AS lo0,\n"
        "  MAX([NDC]) AS hi0,\n"
        "  SUM(CASE WHEN [NDC] LIKE '0%' THEN 1 ELSE 0 END) AS z0,\n"
        "  SUM(CASE WHEN [NDC] LIKE '%-%' THEN 1 ELSE 0 END) AS h0,\n"
        "  COUNT(*) - COUNT(CAST([IS_ACTIVE] AS INT)) AS n1,\n"
        "  COUNT(DISTINCT CAST([IS_ACTIVE] AS INT)) AS d1,\n"
        "  MIN(CAST([IS_ACTIVE] AS INT)) AS lo1,\n"
        "  MAX(CAST([IS_ACTIVE] AS INT)) AS hi1,\n"
        "  COUNT(*) - COUNT([EFF_TO]) AS n2,\n"
        "  COUNT(DISTINCT [EFF_TO]) AS d2,\n"
        "  MIN([EFF_TO]) AS lo2,\n"
        "  MAX([EFF_TO]) AS hi2\n"
        "FROM [SUPPLY_DEMO].[dbo].[X]"
    )
    databricks = fingerprint_sql("t", columns, DatabricksDialect())
    duckdb = fingerprint_sql("t", columns, DuckDbDialect())
    assert databricks.replace("`", "") == sql.replace("[", "").replace("]", "").replace(
        "SUPPLY_DEMO.dbo.X", "t"
    )
    assert duckdb.replace('"', "") == databricks.replace("`", "")
