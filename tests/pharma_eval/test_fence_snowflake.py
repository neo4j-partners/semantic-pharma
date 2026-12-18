"""The semantic fence on a Snowflake run [snowflake.md step 3.5].

On Snowflake the fence also refuses the STAGING and VG schemas and the SNOWFLAKE
system database, and keeps every POL-GOV-04 entry. A Databricks fence is unchanged.
"""

# ruff: noqa: S608
from __future__ import annotations

from pathlib import Path

import pytest

from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.fakes import FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.registry import ToolContext
from pharma_eval.records import Arm
from pharma_eval.warehouse.sql_guard import (
    ReadOnlyViolationError,
    check_read_only,
    semantic_fence,
)
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.resources import DEFAULT_NAMES

SNOWFLAKE_ONLY = [
    ("SELECT * FROM neo4j_field_semantic_pharma.staging.product", "staging"),
    ('SELECT * FROM "NEO4J_FIELD_SEMANTIC_PHARMA"."STAGING"."PRODUCT"', "staging"),
    ("SELECT * FROM staging.product", "staging"),
    ("SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.VG.PRODUCT_NODE", "vg"),
    ("SELECT * FROM vg.product_node", "vg"),
    # Query history would stop at the read-only check first, so another view.
    ("SELECT * FROM SNOWFLAKE.ACCOUNT_USAGE.LOGIN_HISTORY", "snowflake"),
    ('SELECT * FROM "SNOWFLAKE"."ACCOUNT_USAGE"."GRANTS_TO_ROLES"', "snowflake"),
]
POL_GOV_04 = [
    "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.INFORMATION_SCHEMA.TABLES",
    "SELECT * FROM pharma_semantic.metrics.x",
    "SELECT * FROM system.access.audit",
    "SELECT * FROM IDENTIFIER('core.product')",
    "SHOW TABLES",
]
ALLOWED = [
    "SELECT * FROM neo4j_field_semantic_pharma.core.product",
    "SELECT b.parent_material_id FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM b",
    "SELECT cvg_tier FROM neo4j_field_semantic_pharma.raw_3p.fmly_map",
]


@pytest.mark.parametrize(("sql", "target"), SNOWFLAKE_ONLY)
def test_snowflake_fence_refuses_staging_vg_and_the_system_database(
    sql: str, target: str
) -> None:
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    refusal = fence.refusal(sql)
    assert refusal is not None
    assert target in refusal
    assert semantic_fence(DEFAULT_NAMES).refusal(sql) is None


@pytest.mark.parametrize("sql", POL_GOV_04)
def test_snowflake_fence_keeps_pol_gov_04(sql: str) -> None:
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert fence.refusal(sql) is not None


@pytest.mark.parametrize("sql", ALLOWED)
def test_snowflake_fence_allows_the_data_tables(sql: str) -> None:
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert fence.refusal(sql) is None


# Snowflake reads the table a string or a variable names, and \x escapes inside it.
TABLE_BY_STRING = [
    r"SELECT * FROM TABLE('NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA\x5fSEMANTIC.PAID_RATE')",
    r"SELECT * FROM TABLE('NEO4J_FIELD_SEMANTIC_PHARMA.INFORMATION\x5fSCHEMA.TABLES')",
    "SELECT * FROM table ( /* c */ 'core.product')",
    "SELECT * FROM TABLE(('core.product'))",
    "SELECT * FROM core.a JOIN TABLE(\"x\") ON 1 = 1, TABLE('core.product')",
    "SELECT * FROM TABLE($t)",
    "SELECT * FROM TABLE($$core.product$$)",
]
IDENTIFIER_BY_STRING = [
    r"SELECT * FROM IDENTIFIER('db.PHARMA\x5fSEMANTIC.PAID_RATE')",
    "SELECT * FROM IDENTIFIER($t)",
    "SELECT * FROM TABLE(IDENTIFIER($t))",
]
TABLE_CALLS = [
    "SELECT * FROM TABLE(FLATTEN(INPUT => ARRAY_CONSTRUCT('a')))",
    "SELECT * FROM TABLE(GENERATOR(ROWCOUNT => 5))",
    "SELECT * FROM core.product WHERE note = 'TABLE($x)'",
    "SELECT my_table('a') FROM core.product",
]


@pytest.mark.parametrize("sql", TABLE_BY_STRING)
def test_snowflake_fence_refuses_a_table_named_by_a_string(sql: str) -> None:
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert "TABLE()" in (fence.refusal(sql) or "")
    assert semantic_fence(DEFAULT_NAMES).refusal(sql) is None


@pytest.mark.parametrize("sql", IDENTIFIER_BY_STRING)
def test_snowflake_fence_refuses_identifier(sql: str) -> None:
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert "IDENTIFIER()" in (fence.refusal(sql) or "")


@pytest.mark.parametrize("sql", TABLE_CALLS)
def test_snowflake_fence_allows_table_functions(sql: str) -> None:
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert fence.refusal(sql) is None


# A string Snowflake compiles as SQL, or a name in a string it reads an object by.
HIDDEN = r"db.PHARMA\x5fSEMANTIC.PAID_RATE"
TO_QUERY_CALLS = [
    f"SELECT * FROM TABLE(TO_QUERY('SELECT * FROM {HIDDEN}'))",
    f"SELECT * FROM TABLE(to_query (SQL => 'SELECT * FROM {HIDDEN}'))",
    f"SELECT * FROM TABLE(To_Query\n  /* c */ ('SELECT * FROM {HIDDEN}'))",
    "SELECT * FROM TABLE(TO_QUERY($q))",
    "SELECT * FROM TABLE(TO_QUERY(SQL => $q, dno => '10'))",
    'SELECT * FROM TABLE("TO_QUERY"($q))',
]
STRING_READERS = {
    "CORTEX_SEARCH_BATCH": (
        f"SELECT * FROM TABLE(CORTEX_SEARCH_BATCH(SERVICE_NAME => '{HIDDEN}'))"
    ),
    "CORTEX_SEARCH_DATA_SCAN": (
        f"SELECT * FROM TABLE(cortex_search_data_scan (SERVICE_NAME => '{HIDDEN}'))"
    ),
    "EXPLAIN_PRIVILEGES": "SELECT EXPLAIN_PRIVILEGES(statement => $q)",
    "EXTRACT_SEMANTIC_CATEGORIES": f"SELECT EXTRACT_SEMANTIC_CATEGORIES('{HIDDEN}')",
    "GET_OBJECT_REFERENCES": (
        "SELECT * FROM TABLE(GET_OBJECT_REFERENCES(DATABASE_NAME => 'db', "
        r"SCHEMA_NAME => 'PHARMA\x5fSEMANTIC', OBJECT_NAME => 'V'))"
    ),
}
# The read-only guard refuses these already, on every platform, so the fence adds
# nothing for them.
NOT_READ_ONLY = [
    f"SELECT GET_DDL('TABLE', '{HIDDEN}')",
    "SELECT * FROM TABLE(RESULT_SCAN($q))",
    f"SELECT * FROM TABLE(SYSTEM$DATA_METRIC_SCAN(REF_ENTITY_NAME => '{HIDDEN}'))",
    "SELECT SYSTEM$EXPLAIN_PLAN_JSON($q)",
    f"SELECT SYSTEM$EXPORT_TDS_FROM_SEMANTIC_VIEW('{HIDDEN}')",
    "SELECT SYSTEM$QUERY_REFERENCE($q)",
    f"SELECT system$read_yaml_from_semantic_view ('{HIDDEN}')",
    f"SELECT SYSTEM$REFERENCE('TABLE', '{HIDDEN}')",
]


@pytest.mark.parametrize("sql", TO_QUERY_CALLS)
def test_snowflake_fence_refuses_to_query(sql: str) -> None:
    check_read_only(sql)
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert "TO_QUERY()" in (fence.refusal(sql) or "")
    assert semantic_fence(DEFAULT_NAMES).refusal(sql) is None


@pytest.mark.parametrize("function", sorted(STRING_READERS))
def test_snowflake_fence_refuses_string_readers(function: str) -> None:
    sql = STRING_READERS[function]
    check_read_only(sql)
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert f"{function}()" in (fence.refusal(sql) or "")
    assert semantic_fence(DEFAULT_NAMES).refusal(sql) is None


@pytest.mark.parametrize("sql", NOT_READ_ONLY)
def test_read_only_guard_already_refuses(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError):
        check_read_only(sql)


def test_snowflake_fence_reads_identifiers_without_backslash_escapes() -> None:
    # Snowflake ends "a\" at its second quote, so FROM TABLE() is live SQL.
    sql = r"""SELECT 'x\'y' AS q, 1 AS "a\" FROM TABLE('""" + HIDDEN
    sql += r"""') AS "b" -- '"""
    check_read_only(sql)
    fence = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert "TABLE() of a string" in (fence.refusal(sql) or "")


def test_databricks_fence_is_unchanged() -> None:
    default = semantic_fence(DEFAULT_NAMES)
    assert semantic_fence(DEFAULT_NAMES, platform=Platform.DATABRICKS) == default
    snowflake = semantic_fence(DEFAULT_NAMES, platform=Platform.SNOWFLAKE)
    assert snowflake.schemas == default.schemas | {"staging", "vg"}
    assert snowflake.catalogs == default.catalogs | {"snowflake"}
    assert (snowflake.arms, snowflake.names) == (default.arms, default.names)
    assert snowflake.statements == default.statements
    assert default.functions < snowflake.functions
    assert "TO_QUERY" not in default.functions
    assert (
        default.refusal("SELECT * FROM snowflake.account_usage.query_history") is None
    )


@pytest.mark.parametrize(("sql", "target"), SNOWFLAKE_ONLY)
@pytest.mark.parametrize("arm", [Arm.WAREHOUSE, Arm.KNOWLEDGE])
def test_run_sql_refuses_and_records_on_a_snowflake_run(
    root: Path, ctx: ToolContext, arm: Arm, sql: str, target: str
) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    backend = FakeSqlBackend(platform=Platform.SNOWFLAKE)
    base = BaseTools(dry_run_catalog(), backend)
    registry = _registries(arms, [arm], base, None)[arm]
    out = registry.dispatch("run_sql", {"sql": sql}, ctx)
    assert out.error is not None
    assert out.error.startswith("permission denied")
    assert backend.calls == []
    assert [(s.platform, s.sql, s.error) for s in out.meta.sql] == [
        (Platform.SNOWFLAKE, sql, out.error)
    ]
