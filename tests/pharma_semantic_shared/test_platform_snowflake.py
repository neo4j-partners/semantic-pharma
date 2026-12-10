"""Snowflake is a platform the agent's SQL runs on, not a home of source data
[snowflake.md step 1.2]."""

from __future__ import annotations

import dataclasses

import pytest

from pharma_data.spec import TABLES
from pharma_eval.scoring.route import CATALOGS
from pharma_semantic.shared.manifest import (
    SOURCE_PLATFORMS,
    ManifestError,
    parse_manifest,
)
from pharma_semantic.shared.tool_contract import Platform, StatementStamp, ToolMeta


def test_platform_has_snowflake() -> None:
    assert Platform("snowflake") is Platform.SNOWFLAKE


def test_source_platforms_are_exactly_databricks_and_fabric() -> None:
    assert SOURCE_PLATFORMS == (Platform.DATABRICKS, Platform.FABRIC)


def test_snowflake_is_not_a_scoring_catalog() -> None:
    assert Platform.SNOWFLAKE not in CATALOGS


def test_tool_records_and_statements_carry_snowflake() -> None:
    stamp = StatementStamp(Platform.SNOWFLAKE, "SELECT 1", "field_sales")
    statement = stamp.ok(1)
    assert statement.platform is Platform.SNOWFLAKE
    assert ToolMeta(platform=Platform.SNOWFLAKE).platform is Platform.SNOWFLAKE


def test_no_table_spec_lives_on_snowflake() -> None:
    assert {t.platform for t in TABLES} <= {p.value for p in SOURCE_PLATFORMS}


def test_a_table_spec_on_snowflake_has_no_namespace() -> None:
    table = dataclasses.replace(TABLES[0], platform=Platform.SNOWFLAKE.value)
    with pytest.raises(ValueError, match="snowflake"):
        _ = table.namespace


def test_a_manifest_table_on_snowflake_is_refused() -> None:
    table = {
        "platform": "snowflake",
        "namespace": "PHARMA_DEMO.CORE",
        "name": "T",
        "path": "snowflake/core/t.parquet",
        "row_count": 0,
        "content_hash": "h",
        "columns": [{"name": "A", "type": "STRING"}],
    }
    raw = {"seed": 42, "as_of": "2026-09-30", "manifest_hash": "h", "tables": [table]}
    with pytest.raises(ManifestError, match="no source data lives on snowflake"):
        parse_manifest(raw)
