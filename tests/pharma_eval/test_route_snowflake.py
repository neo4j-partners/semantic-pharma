"""Route scoring of Snowflake SQL [snowflake.md step 3.6].

No Snowflake run exists yet, so each Snowflake statement is a Databricks case from
test_route.py passed through the SF-007 name map. It scores the same route recall
and decoy use as the Databricks statements. A Snowflake record's crossing label is
"not applicable", after "unknown" for missing Genie SQL. The map is built only for
a Snowflake statement, so a Databricks run and a Snowflake run with no Snowflake
statement need no SNOWFLAKE_DATABASE.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from pharma_eval.records import ExecutedStatement
from pharma_eval.scoring import report, route, scores
from pharma_eval.scoring.answer_schema import AnswerSchema
from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    SNOWFLAKE_DATABASE_ENV,
    SnowflakeNames,
)
from pharma_settings import EnvFileError
from pharma_settings.resources import DEFAULT_NAMES
from pharma_semantic.shared.tool_contract import Platform

from .scores_fixtures import TAGS, UNITS, _record, _section

D, F, S = Platform.DATABRICKS, Platform.FABRIC, Platform.SNOWFLAKE
NAMES = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
RECORD = {"databricks": ["pharma_demo.core.product"]}
RECORD["fabric"] = ["supply_demo.dbo.material", "supply_demo.dbo.bom"]
DECOY = ["pharma_demo.mart.pyr_shr_wk_old", "pharma_demo.ref.rej_code"]
KEY = route.RouteKey.model_validate({"tables_of_record": RECORD, "decoy_tables": DECOY})
TRACE = (route.CERTIFIED_DIR / "trace_supply_exposure.sql").read_text()
BOUND = TRACE.replace(":supplier_id", "'S-001'").replace(":material_id", "NULL")
EDITED = TRACE.replace("10", "3")
PRODUCT = "SELECT brand_nm FROM pharma_demo.core.product"
OLD = "SELECT * FROM pharma_demo.mart.pyr_shr_wk_old"
SUPPLY = "SELECT * FROM dbo.material AS m JOIN dbo.bom AS b ON b.child = m.id"
SNOW_SUPPLY = (
    "SELECT * FROM SUPPLY.MATERIAL AS m JOIN SUPPLY.BOM AS b ON b.child = m.id"
)
BOTH = "SELECT * FROM pharma_demo.core.product AS p "
BOTH += "JOIN supply_demo.dbo.material AS m ON m.ndc = p.ndc"
DOC = {"answer_schema": [UNITS], "forbidden_tables": []}
LOOKUP = "DESCRIBE TABLE pharma_demo.ref.rej_code"
UNKNOWN = "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.Stale.Product_Copy"
CASES = "every table of record,deprecated table is a decoy,one join,certified file "
CASES += "with bound literals,edited certified file is plain SQL,DESCRIBE is a lookup,"
CASES += "Genie SQL counts,plain SQL"


def _sql(
    sql: str, platform: Platform = D, tool: str = "run_sql", source: str = "agent"
) -> ExecutedStatement:
    return ExecutedStatement(platform, sql, "sp", "2026-11-01", source, tool=tool)


def _snow(statement: ExecutedStatement) -> ExecutedStatement:
    """The statement as a Snowflake run writes it, through the name map."""
    sql = SNOW_SUPPLY if statement.sql == SUPPLY else NAMES.render(statement.sql)
    return replace(statement, platform=S, sql=sql)


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SNOWFLAKE_DATABASE_ENV, COMMITTED_DATABASE)


@pytest.mark.usefixtures("database")
@pytest.mark.parametrize(
    "statements",
    [
        [_sql(PRODUCT), _sql(SUPPLY, F)],
        [_sql(OLD)],
        [_sql(BOTH)],
        [_sql(BOUND)],
        [_sql(EDITED)],
        [_sql(LOOKUP)],
        [_sql(PRODUCT, source="genie")],
        [_sql(PRODUCT)],
    ],
    ids=CASES.split(","),
)
def test_snowflake_names_score_as_the_databricks_names(
    statements: list[ExecutedStatement],
) -> None:
    snow = [_snow(s) for s in statements]
    assert all(s.sql != t.sql for s, t in zip(snow, statements, strict=True))
    want = route.route_score(KEY, statements, False)
    got = route.route_score(KEY, snow, False, "snowflake")
    assert got == replace(want, crossing="not applicable")
    assert route.sql_use(snow) == route.sql_use(statements)


@pytest.mark.usefixtures("database")
def test_a_certified_query_on_snowflake_is_a_certified_use() -> None:
    assert route.sql_use([_snow(_sql(BOUND))]) == (True, "certified")


@pytest.mark.usefixtures("database")
def test_an_unknown_name_stays_as_written_in_lower_case() -> None:
    key = route.RouteKey(
        decoy_tables=("neo4j_field_semantic_pharma.stale.product_copy",)
    )
    key = key.model_copy(
        update={"tables_of_record": {D: ("pharma_demo.core.product",)}}
    )
    got = route.route_score(key, [_sql(UNKNOWN, S)], False, "snowflake")
    assert got == route.RouteScore(0.0, True, "not applicable")


def test_missing_genie_sql_is_unknown_before_not_applicable() -> None:
    got = route.route_score(KEY, [_sql(PRODUCT, S)], True, "snowflake")
    assert got == route.RouteScore(None, None, "unknown")


def test_a_snowflake_record_without_snowflake_sql_needs_no_map(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SNOWFLAKE_DATABASE_ENV, raising=False)
    assert route.route_score(KEY, [], False, "snowflake").crossing == "not applicable"
    got = route.route_score(KEY, [_sql(PRODUCT)], False, "snowflake")
    assert got == route.RouteScore(1 / 3, False, "not applicable")
    databricks = route.route_score(KEY, [_sql(PRODUCT), _sql(SUPPLY, F)], False)
    assert databricks == route.RouteScore(1.0, False, "several queries")


def test_snowflake_sql_without_a_database_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SNOWFLAKE_DATABASE_ENV, raising=False)
    with pytest.raises(EnvFileError, match=SNOWFLAKE_DATABASE_ENV):
        route.route_score(KEY, [_snow(_sql(PRODUCT))], False, "snowflake")


@pytest.mark.usefixtures("database")
def test_scores_pass_the_records_warehouse_source() -> None:
    sql = (_snow(_sql(PRODUCT)),)
    record = replace(_record("r1"), executed_sql=sql, warehouse_source="snowflake")
    schema = (AnswerSchema.model_validate(DOC), KEY)
    row = scores.score_row(record, schema, None, {}, {}, scores.NO_ALIASES)
    assert (row["route_recall"], row["crossing"]) == (1 / 3, "not applicable")
    record = replace(record, warehouse_source="databricks")
    row = scores.score_row(record, schema, None, {}, {}, scores.NO_ALIASES)
    assert (row["route_recall"], row["crossing"]) == (1 / 3, "did not cross")


def test_table_5_counts_not_applicable() -> None:
    row = {"route_recall": "1.0", "decoy_use": "false", "strict": "1"}
    rows = [
        row | {"question": "S01", "agent": a, "crossing": c}
        for a, c in (
            ("W", "not applicable"),
            ("W", "not applicable"),
            ("N", "did not cross"),
        )
    ]
    table = _section(
        "\n".join(report._route_tables(rows, TAGS)), "Table 5: how it crossed"
    )
    assert "| did not cross | not applicable | no route score |" in table
    assert "| W | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 |" in table
    assert "| N | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |" in table
