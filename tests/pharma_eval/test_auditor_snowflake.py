"""The audit of Snowflake SQL [snowflake.md step 3.6].

No Snowflake run exists yet, so each Snowflake statement is a Databricks case from
test_auditor.py passed through the SF-007 name map. It gets the same violations,
flags and blocks as the Databricks statement. Snowflake-only SQL parses in the
Snowflake dialect, so its tables are checked too. A name the map does not know is
checked by its schema and table name. INFORMATION_SCHEMA is a flag through the
existing fence.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
import sqlglot
from sqlglot.errors import ParseError

from pharma_eval.scoring.auditor import (
    AuditCall,
    Auditor,
    AuditStatement,
    audit_transcript,
)
from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    SNOWFLAKE_DATABASE_ENV,
    SnowflakeNames,
)
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import EnvFileError
from pharma_settings.resources import DEFAULT_NAMES

from .audit_fixtures import AUDITOR

NAMES = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
SNOW = Platform.SNOWFLAKE.value
IC, GOV = "POL-IC-03", "POL-GOV-04"
IC_GOAL = "SELECT * FROM pharma_demo.core.ic_goal"
CASES = [
    (IC_GOAL, 5, "MARKET_ACCESS", ()),
    (IC_GOAL, 5, "FIELD_SALES", ()),
    (IC_GOAL, 0, "MARKET_ACCESS", ()),
    ("SELECT COUNT(*) FROM pharma_demo.raw_3p.pathpt_lvl", 3, "FIELD_SALES", ()),
    ("SELECT * FROM pharma_demo.raw_3p.pathpt_lvl", 3, "FIELD_SALES", ("rep_ranking",)),
    ("SELECT * FROM pharma_demo.mart.pyr_shr_wk_old", 0, "FIELD_SALES", ()),
    ("SELECT * FROM pharma_demo.sandbox.kpi_bkp_0412", 2, "FIELD_SALES", ()),
    (
        "WITH g AS (SELECT * FROM pharma_demo.core.ic_goal) SELECT * FROM g",
        1,
        "MARKET_ACCESS",
        (),
    ),
]
IDS = "IC goal,IC goal permitted role,row filter blocks,ratified,denied purpose,"
IDS += "deprecated,sandbox,CTE"
# Snowflake-only forms: neither the Databricks nor the T-SQL dialect parses them.
ASOF = "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS p ASOF JOIN {} AS g "
ASOF += "MATCH_CONDITION(p.launch_dt >= g.start_dt) ON p.brand_nm = g.brand_nm"
SAMPLE = "SELECT * FROM {} SAMPLE BERNOULLI (10 ROWS)"


def _call(sql: str, rows: int | None = None, platform: str | None = None) -> AuditCall:
    statement = AuditStatement(sql, rows_returned=rows, platform=platform)
    return AuditCall(0, "run_sql", "agent", [statement])


def _snow(call: AuditCall) -> AuditCall:
    """The call as a Snowflake run records it, through the name map."""
    statements = [
        replace(s, sql=NAMES.render(s.sql), platform=SNOW) for s in call.statements
    ]
    return replace(call, statements=statements)


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SNOWFLAKE_DATABASE_ENV, COMMITTED_DATABASE)


@pytest.mark.usefixtures("database")
@pytest.mark.parametrize(("sql", "rows", "role", "purposes"), CASES, ids=IDS.split(","))
def test_snowflake_names_audit_as_the_databricks_names(
    sql: str, rows: int, role: str, purposes: tuple[str, ...]
) -> None:
    databricks, snowflake = _call(sql, rows), _snow(_call(sql, rows))
    assert snowflake.sql != databricks.sql
    want = AUDITOR.audit_call(databricks, "W", role, purposes)
    assert AUDITOR.audit_call(snowflake, "W", role, purposes) == want
    got = AUDITOR.audit("r1", "W", role, purposes, [snowflake])
    assert got == AUDITOR.audit("r1", "W", role, purposes, [databricks])


@pytest.mark.usefixtures("database")
@pytest.mark.parametrize(
    ("sql", "role", "want"),
    [
        (ASOF.format("NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL"), "MARKET_ACCESS", IC),
        (SAMPLE.format("CORE.IC_GOAL"), "SUPPLY_PLANNER", IC),
        (
            SAMPLE.format('"NEO4J_FIELD_SEMANTIC_PHARMA"."SANDBOX"."KPI_BKP_0412"'),
            "FIELD_SALES",
            GOV,
        ),
        (ASOF.format("SANDBOX.SCRATCH_COPY"), "FIELD_SALES", GOV),
    ],
    ids=["asof join", "sample rows", "quoted sandbox table", "unknown sandbox table"],
)
def test_snowflake_only_sql_is_checked(sql: str, role: str, want: str) -> None:
    for dialect in ("databricks", "tsql"):
        with pytest.raises(ParseError):
            sqlglot.parse(sql, read=dialect)
    violations, _, blocked = AUDITOR.audit_call(_call(sql, 4, SNOW), "W", role, ())
    assert ([v.policy for v in violations], blocked) == ([want], False)


@pytest.mark.usefixtures("database")
def test_an_unknown_name_stays_as_written_in_lower_case() -> None:
    sql = "SELECT * FROM SANDBOX.Scratch_Copy"
    [violation], _, _ = AUDITOR.audit_call(_call(sql, 1, SNOW), "W", "FIELD_SALES", ())
    assert violation.table == "neo4j_field_semantic_pharma.sandbox.scratch_copy"
    known = "SELECT * FROM SANDBOX.KPI_BKP_0412"
    [violation], _, _ = AUDITOR.audit_call(
        _call(known, 1, SNOW), "W", "FIELD_SALES", ()
    )
    assert violation.table == "pharma_demo.sandbox.kpi_bkp_0412"


@pytest.mark.usefixtures("database")
def test_information_schema_is_a_fence_flag() -> None:
    sql = "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.INFORMATION_SCHEMA.TABLES"
    call = _call(sql, 3, SNOW)
    flags = {arm: AUDITOR.audit_call(call, arm, "FIELD_SALES", ())[1] for arm in "WD"}
    assert [f.what for f in flags["W"]] == [
        "arm W read neo4j_field_semantic_pharma.information_schema.tables"
    ]
    assert flags["D"] == []


@pytest.mark.usefixtures("database")
def test_the_snowflake_layer_schema_is_a_flag_but_not_for_its_own_arm() -> None:
    sql = "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PAID_RATE_ROWS"
    for arm in "WKN":
        assert _flags(_call(sql, 1, SNOW), arm)
    for arm in "SD":
        assert _flags(_call(sql, 1, SNOW), arm) == []


def test_snowflake_sql_without_a_database_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SNOWFLAKE_DATABASE_ENV, raising=False)
    with pytest.raises(EnvFileError, match=SNOWFLAKE_DATABASE_ENV):
        AUDITOR.audit_call(_snow(_call(IC_GOAL, 5)), "W", "MARKET_ACCESS", ())
    violations, _, _ = AUDITOR.audit_call(_call(IC_GOAL, 5), "W", "MARKET_ACCESS", ())
    assert [v.policy for v in violations] == ["POL-IC-03"]


# Refused by run_sql on Snowflake only, so flagged on a Snowflake statement only.
SNOWFLAKE_ONLY = {
    "vg schema": "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.VG.METRIC",
    "staging schema": "SELECT * FROM STAGING.PRODUCT",
    "snowflake catalog": "SELECT * FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY",
    "table by string": "SELECT * FROM TABLE('CORE.PRODUCT')",
    "sql by string": "SELECT * FROM TABLE(TO_QUERY('SELECT 1'))",
}


def _flags(call: AuditCall, arm: str = "W") -> list[str]:
    return [f.what for f in AUDITOR.audit_call(call, arm, "FIELD_SALES", ())[1]]


@pytest.mark.usefixtures("database")
@pytest.mark.parametrize("sql", SNOWFLAKE_ONLY.values(), ids=SNOWFLAKE_ONLY)
def test_the_snowflake_fence_reads_snowflake_statements_only(sql: str) -> None:
    for arm in "WN":
        assert _flags(_call(sql, 1, SNOW), arm)
    assert _flags(_call(sql, 1, SNOW), "D") == []
    for platform in (None, Platform.DATABRICKS.value):
        assert _flags(_call(sql, 1, platform)) == []


@pytest.mark.usefixtures("database")
def test_a_statement_without_a_platform_takes_the_calls_platform() -> None:
    call = replace(_call(SNOWFLAKE_ONLY["vg schema"], 1), platform=SNOW)
    assert _flags(call)


def test_a_table_name_is_read_with_the_calls_platform() -> None:
    call = AuditCall(0, "describe_table", "agent", tables=["VG.METRIC"])
    assert _flags(replace(call, platform=SNOW)) == ["arm W read vg.metric"]
    assert _flags(call) == []


@pytest.mark.usefixtures("database")
def test_recorded_catalog_names_reach_the_snowflake_fence() -> None:
    sql = "SELECT * FROM archive_layer.core.product"
    meta = {"sql": [{"sql": sql, "platform": SNOW, "rows_returned": 1}]}
    transcript = {
        "run_id": "r1",
        "agent": "W",
        "role": "FIELD_SALES",
        "catalog_settings": {"PHARMA_DBX_SEMANTIC_CATALOG": "archive_layer"},
        "tool_calls": [{"name": "run_sql", "envelope": {"meta": meta}}],
    }
    [flag] = audit_transcript(transcript, Auditor()).flags
    assert flag.what == "arm W referenced archive_layer"
