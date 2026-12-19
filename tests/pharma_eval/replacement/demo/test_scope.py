"""The demo W path reads four tables and submits at most one statement.

DEMO.2 and DEMO.3 acceptance rules, both dialects, fake backends only:

- A statement that names any table outside the four, or that cannot be read
  as one statement, is refused before the warehouse sees it.
- A qualified function call, or a call to a function the parser does not
  know as built in, is refused before the warehouse sees it. The refusal names
  the function. Built-ins such as SUM, DATE_TRUNC and COALESCE pass.
- The few built-ins the parser does not know that the demo allows, Databricks
  make_date and Snowflake RATIO_TO_REPORT, pass unqualified and unquoted in
  any case, on their own platform only. Qualified, quoted or spelled with a
  non-ASCII look-alike such as a dotless i, they are refused. So is any
  unquoted word that is not ASCII, such as \u017fum, which the parser would
  read as SUM. Strings and quoted names may hold any text, but a quoted name
  used as a call, such as "sum"(a), is refused by name on both platforms.
- An AI function is refused by name even when the parser knows it as a
  built-in, such as Databricks ai_classify or Snowflake AI_EMBED, because it
  is a paid model call. A typed built-in that is not an AI function, such as
  AVG, still passes.
- One attempt gets one physical submission. Invalid SQL, an extra tool request
  or a lost reply cannot cause a second one. A second request ends the run.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import ClassVar

import pytest
from sqlglot import exp

from pharma_eval.warehouse.demo import (
    Q1_TABLES,
    OneSubmission,
    ScopeError,
    SubmissionSpentError,
    TableScope,
    is_ai_function,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlBackend, SqlExecutionError
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

MARKET = Principal(Role.MARKET_ACCESS, "market-access-demo")
DBX = TableScope.databricks("pharma_demo")
SNOW = TableScope.snowflake("PHARMA_BENCH")
Q1_DBX = (
    "WITH x AS (SELECT r.wk_end_dt, c.chnl_nm, "
    "SUM(CASE WHEN p.brand_nm = 'LACRIVIA' THEN r.trx_qty ELSE 0 END) AS lac, "
    "SUM(r.trx_qty) AS mkt FROM pharma_demo.raw_3p.rxt_wkly r "
    "JOIN pharma_demo.biz.mkt_def_driver m ON m.prod_ndc11 = r.prod_ndc11 "
    "AND m.mkt_def = 'DRY_EYE' AND r.wk_end_dt BETWEEN m.eff_from AND m.eff_to "
    "JOIN pharma_demo.core.product p ON p.prod_ndc11 = r.prod_ndc11 "
    "JOIN pharma_demo.ref.chnl c ON c.chnl_cd = r.chnl_cd "
    "WHERE r.wk_end_dt >= DATE '2026-07-03' GROUP BY 1, 2) "
    "SELECT chnl_nm, SUM(lac) / SUM(mkt) AS share_13w FROM x GROUP BY 1"
)
Q1_SNOW = Q1_DBX.replace("pharma_demo.", "pharma_bench.")


@dataclass
class FakeBackend:
    """Counts what reaches the driver. Fails or loses the reply on request."""

    platform: Platform
    error: Exception | None = None
    session_role: str | None = None
    sent: list[str] = field(default_factory=list)
    opened: list[Principal] = field(default_factory=list)
    closed: bool = False

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        self.sent.append(sql)
        if self.error is not None:
            raise self.error
        return QueryResult(["n"], [[1]])

    def open(self, principal: Principal, timeout_s: int) -> None:
        self.opened.append(principal)

    def close(self) -> None:
        self.closed = True


CASES = [
    pytest.param(Platform.DATABRICKS, DBX, Q1_DBX, id="databricks"),
    pytest.param(Platform.SNOWFLAKE, SNOW, Q1_SNOW, id="snowflake"),
]


@pytest.mark.parametrize(("platform", "scope", "q1"), CASES)
def test_q1_reads_only_the_four_tables(
    platform: Platform, scope: TableScope, q1: str
) -> None:
    assert scope.tables_in(q1) == scope.tables


@pytest.mark.parametrize(
    ("scope", "sql"),
    [
        (DBX, "SELECT * FROM pharma_demo.core.hcp"),
        (DBX, "SELECT * FROM pharma_semantic.core.product"),
        (DBX, "SELECT * FROM core.product"),
        (DBX, "SELECT * FROM product"),
        (DBX, "SELECT * FROM pharma_demo.information_schema.tables"),
        (DBX, "SELECT * FROM read_files('/Volumes/x')"),
        (DBX, "SELECT 1; SELECT * FROM pharma_demo.core.product"),
        (DBX, "SELECT * FROM (((("),
        (DBX, "WITH product AS (SELECT 1) SELECT * FROM pharma_demo.core.hcp"),
        (DBX, "DELETE FROM pharma_demo.core.product"),
        (DBX, "SELECT * FROM pharma_demo.core.product LATERAL VIEW explode(x) t"),
        (SNOW, "SELECT * FROM PHARMA_BENCH.CORE.HCP"),
        (SNOW, 'SELECT * FROM PHARMA_BENCH.CORE."product"'),
        (SNOW, "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT"),
        (SNOW, "SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()))"),
        (SNOW, "SELECT * FROM PHARMA_BENCH.INFORMATION_SCHEMA.TABLES"),
    ],
)
def test_a_statement_outside_the_four_tables_is_refused(
    scope: TableScope, sql: str
) -> None:
    with pytest.raises(ScopeError):
        scope.check(sql)


T = "FROM pharma_demo.core.product"
S = "FROM PHARMA_BENCH.CORE.PRODUCT"


@pytest.mark.parametrize(
    ("scope", "sql", "name"),
    [
        pytest.param(
            DBX,
            f"SELECT http_request(conn => 'c') {T}",
            "http_request",
            id="dbx-http-request-named-argument",
        ),
        pytest.param(DBX, f"SELECT ai_gen('p') {T}", "ai_gen", id="dbx-ai-gen"),
        pytest.param(
            DBX,
            f"SELECT pharma_demo.core.fn(1) {T}",
            "pharma_demo.core.fn",
            id="dbx-qualified",
        ),
        pytest.param(
            SNOW,
            f"SELECT http_request('x') {S}",
            "http_request",
            id="snow-http-request",
        ),
        pytest.param(
            SNOW,
            "SELECT SNOWFLAKE.CORTEX.COMPLETE('m', 'p')",
            "SNOWFLAKE.CORTEX.COMPLETE",
            id="snow-cortex",
        ),
        pytest.param(
            SNOW, f"SELECT MYDB.MYSCH.fn(1) {S}", "MYDB.MYSCH.fn", id="snow-qualified"
        ),
    ],
)
def test_a_call_that_is_not_a_known_built_in_is_refused_by_name(
    scope: TableScope, sql: str, name: str
) -> None:
    with pytest.raises(ScopeError, match=rf"not {re.escape(name)}$"):
        scope.check(sql)


@pytest.mark.parametrize(
    ("scope", "sql"),
    [
        pytest.param(
            DBX,
            f"SELECT SUM(trx_qty), date_trunc('WEEK', wk_end_dt), "
            f"COALESCE(x, 0), try_divide(a, b), current_user() {T}",
            id="databricks",
        ),
        pytest.param(
            SNOW,
            f"SELECT SUM(TRX_QTY), DATE_TRUNC('week', WK_END_DT), COALESCE(X, 0), "
            f"IFF(A > 1, 1, 0), DIV0(A, B), CURRENT_ROLE() {S}",
            id="snowflake",
        ),
    ],
)
def test_known_built_ins_pass(scope: TableScope, sql: str) -> None:
    scope.check(sql)


@pytest.mark.parametrize(
    ("scope", "sql", "name"),
    [
        (DBX, f"SELECT ai_classify(x, array('a', 'b')) {T}", "AI_CLASSIFY"),
        (DBX, f"SELECT ai_similarity(a, b) {T}", "AI_SIMILARITY"),
        (DBX, f"SELECT AI_Similarity(a, b) {T}", "AI_SIMILARITY"),
        (SNOW, f"SELECT AI_CLASSIFY(X, ['a', 'b']) {S}", "AI_CLASSIFY"),
        (SNOW, f"SELECT AI_SIMILARITY(A, B) {S}", "AI_SIMILARITY"),
        (SNOW, f"SELECT AI_AGG(X, 'sum up') {S}", "AI_AGG"),
        (SNOW, f"SELECT AI_SUMMARIZE_AGG(X) {S}", "AI_SUMMARIZE_AGG"),
        (SNOW, f"SELECT ai_embed('m', X) {S}", "AI_EMBED"),
        (SNOW, f"SELECT A_I_FORECAST(X) {S}", "A_I_FORECAST"),
        (
            SNOW,
            f"SELECT SUM(TRX_QTY) / NULLIF(AI_SIMILARITY(A, B), 0) {S}",
            "AI_SIMILARITY",
        ),
    ],
)
def test_an_ai_function_the_parser_knows_is_refused_by_name(
    scope: TableScope, sql: str, name: str
) -> None:
    with pytest.raises(ScopeError, match=rf"no AI function, not {name}$"):
        scope.check(sql)


def test_ai_functions_match_by_class_name_or_sql_name() -> None:
    class ModelCall(exp.Func):
        """A typed AI function a later parser might add under another name."""

        _sql_names: ClassVar[list[str]] = ["ai_model_call"]

    class AinsleyRank(exp.Func):
        _sql_names: ClassVar[list[str]] = ["RANK_BY_AINSLEY"]

    assert is_ai_function(exp.AIForecast)
    assert is_ai_function(ModelCall)
    assert not is_ai_function(exp.Avg)
    assert not is_ai_function(AinsleyRank)


@pytest.mark.parametrize(
    ("scope", "sql"),
    [
        (DBX, f"SELECT AVG(trx_qty), avg(nrx_qty) {T}"),
        (SNOW, f"SELECT AVG(TRX_QTY), avg(NRX_QTY) {S}"),
    ],
)
def test_a_typed_built_in_that_is_not_ai_passes(scope: TableScope, sql: str) -> None:
    scope.check(sql)


@pytest.mark.parametrize(
    ("scope", "sql"),
    [
        pytest.param(DBX, f"SELECT make_date(2026, 7, 3) {T}", id="dbx-make-date"),
        pytest.param(
            DBX, f"SELECT MAKE_DATE(2026, 7, 3) {T}", id="dbx-make-date-upper"
        ),
        pytest.param(
            SNOW,
            f"SELECT RATIO_TO_REPORT(SUM(TRX_QTY)) OVER (PARTITION BY CHNL_CD) {S}",
            id="snow-ratio-to-report",
        ),
        pytest.param(
            SNOW,
            f"SELECT ratio_to_report(trx_qty) OVER () {S}",
            id="snow-ratio-to-report-lower",
        ),
    ],
)
def test_an_allowed_built_in_the_parser_does_not_know_passes(
    scope: TableScope, sql: str
) -> None:
    scope.check(sql)


@pytest.mark.parametrize(
    ("scope", "sql", "name"),
    [
        pytest.param(
            DBX,
            f"SELECT pharma_demo.core.make_date(2026, 7, 3) {T}",
            "pharma_demo.core.make_date",
            id="dbx-make-date-qualified",
        ),
        pytest.param(
            DBX, f"SELECT `make_date`(2026, 7, 3) {T}", "make_date", id="dbx-quoted"
        ),
        pytest.param(
            SNOW,
            f"SELECT X.Y.RATIO_TO_REPORT(TRX_QTY) OVER () {S}",
            "X.Y.RATIO_TO_REPORT",
            id="snow-ratio-to-report-qualified",
        ),
        pytest.param(
            SNOW,
            f'SELECT "ratio_to_report"(TRX_QTY) OVER () {S}',
            "ratio_to_report",
            id="snow-quoted",
        ),
        pytest.param(
            SNOW,
            f"SELECT make_date(2026, 7, 3) {S}",
            "make_date",
            id="dbx-name-on-snowflake",
        ),
        pytest.param(
            DBX,
            f"SELECT ratio_to_report(trx_qty) OVER () {T}",
            "ratio_to_report",
            id="snowflake-name-on-dbx",
        ),
        pytest.param(
            SNOW,
            f"SELECT rat\u0131o_to_report(TRX_QTY) OVER () {S}",
            "rat\u0131o_to_report",
            id="snow-dotless-i",
        ),
        pytest.param(
            DBX,
            f"SELECT make_date(2026, 7, 3), \u017fum(1) {T}",
            "\u017fum",
            id="dbx-long-s",
        ),
        pytest.param(
            SNOW,
            f"SELECT \ufb01rst_value(TRX_QTY) OVER () {S}",
            "\ufb01rst_value",
            id="snow-fi-ligature",
        ),
    ],
)
def test_an_allowed_built_in_is_refused_qualified_quoted_or_elsewhere(
    scope: TableScope, sql: str, name: str
) -> None:
    with pytest.raises(ScopeError, match=rf"not {re.escape(name)}$"):
        scope.check(sql)


@pytest.mark.parametrize(
    ("scope", "sql", "name"),
    [
        pytest.param(SNOW, f'SELECT "sum"(TRX_QTY) {S}', "sum", id="snow-sum"),
        pytest.param(SNOW, f'SELECT "SUM"(TRX_QTY) {S}', "SUM", id="snow-SUM"),
        pytest.param(
            SNOW, f'SELECT "\u017fum"(TRX_QTY) {S}', "\u017fum", id="snow-long-s"
        ),
        pytest.param(
            SNOW,
            f'SELECT "first_value"(TRX_QTY) OVER () {S}',
            "first_value",
            id="snow-first-value",
        ),
        pytest.param(
            SNOW, f'SELECT "sum" /*x*/ (TRX_QTY) {S}', "sum", id="snow-block-comment"
        ),
        pytest.param(SNOW, f'SELECT "sum"\n(TRX_QTY) {S}', "sum", id="snow-newline"),
        pytest.param(
            SNOW, f'SELECT "sum" -- x\n (TRX_QTY) {S}', "sum", id="snow-line-comment"
        ),
        pytest.param(DBX, f"SELECT `sum`(trx_qty) {T}", "sum", id="dbx-sum"),
        pytest.param(
            DBX, f"SELECT `sum` /* x */\n(trx_qty) {T}", "sum", id="dbx-comment-newline"
        ),
        pytest.param(
            DBX, f"SELECT `\u017fum`(trx_qty) {T}", "\u017fum", id="dbx-long-s"
        ),
    ],
)
def test_a_quoted_name_used_as_a_call_is_refused_by_name(
    scope: TableScope, sql: str, name: str
) -> None:
    with pytest.raises(ScopeError, match=rf"quoted name, not {re.escape(name)}$"):
        scope.check(sql)


def test_strings_and_quoted_names_may_hold_any_text() -> None:
    DBX.check(f"SELECT 'caf\u00e9 \u017f' AS `n\u00e9` {T}")
    SNOW.check(f"SELECT '\u0131' AS \"N\u00c9\" {S}")


def test_identifier_case_follows_each_platform() -> None:
    DBX.check("SELECT * FROM `PHARMA_DEMO`.`Core`.`PRODUCT`")
    SNOW.check('SELECT * FROM pharma_bench.core.product, "PHARMA_BENCH"."REF"."CHNL"')


def test_the_scope_needs_a_namespace_identifier() -> None:
    with pytest.raises(ValueError, match="namespace"):
        TableScope.databricks("pharma_demo; DROP")
    with pytest.raises(ValueError, match="namespace"):
        TableScope.snowflake("")


def test_the_four_tables_are_the_q1_tables() -> None:
    assert Q1_TABLES == (
        "raw_3p.rxt_wkly",
        "biz.mkt_def_driver",
        "core.product",
        "ref.chnl",
    )
    assert DBX.tables == frozenset(f"pharma_demo.{t}" for t in Q1_TABLES)
    assert SNOW.tables == frozenset(f"PHARMA_BENCH.{t}".upper() for t in Q1_TABLES)


@pytest.mark.parametrize(("platform", "scope", "q1"), CASES)
def test_one_statement_reaches_the_driver(
    platform: Platform, scope: TableScope, q1: str
) -> None:
    inner = FakeBackend(platform)
    backend = OneSubmission(inner, scope)
    assert backend.execute(q1, MARKET, 10, 30).rows == [[1]]
    with pytest.raises(SubmissionSpentError):
        backend.execute(q1, MARKET, 10, 30)
    assert inner.sent == [q1]
    assert backend.submissions == 1
    assert isinstance(SubmissionSpentError("x"), InfraError)


@pytest.mark.parametrize(("platform", "scope", "q1"), CASES)
@pytest.mark.parametrize(
    "first",
    [
        pytest.param(SqlExecutionError("syntax error"), id="invalid-sql"),
        pytest.param(InfraError("connection reset"), id="lost-reply"),
    ],
)
def test_a_failed_submission_spends_the_attempt(
    platform: Platform, scope: TableScope, q1: str, first: Exception
) -> None:
    inner = FakeBackend(platform, error=first)
    backend = OneSubmission(inner, scope)
    with pytest.raises(type(first)):
        backend.execute(q1, MARKET, 10, 30)
    inner.error = None
    with pytest.raises(SubmissionSpentError):
        backend.execute(q1, MARKET, 10, 30)
    assert inner.sent == [q1]


@pytest.mark.parametrize(("platform", "scope", "q1"), CASES)
def test_a_refused_statement_sends_nothing_and_spends_the_attempt(
    platform: Platform, scope: TableScope, q1: str
) -> None:
    inner = FakeBackend(platform)
    backend = OneSubmission(inner, scope)
    with pytest.raises(ScopeError):
        backend.execute("SELECT * FROM somewhere.else.entirely", MARKET, 10, 30)
    with pytest.raises(SubmissionSpentError):
        backend.execute(q1, MARKET, 10, 30)
    assert inner.sent == []
    assert backend.submissions == 0


def test_a_wrapper_needs_a_matching_platform() -> None:
    with pytest.raises(ValueError, match="dialect"):
        OneSubmission(FakeBackend(Platform.SNOWFLAKE), DBX)


def test_open_and_close_reach_the_session_without_a_submission() -> None:
    inner = FakeBackend(Platform.DATABRICKS)
    backend = OneSubmission(inner, DBX)
    backend.open(MARKET, 30)
    backend.close()
    assert inner.opened == [MARKET]
    assert inner.closed
    assert inner.sent == []
    assert backend.submissions == 0


def test_a_wrapped_backend_is_a_sql_backend() -> None:
    # Also a type check: mypy refuses this line if SqlBackend.platform is settable.
    backend: SqlBackend = OneSubmission(FakeBackend(Platform.DATABRICKS), DBX)
    assert backend.platform is Platform.DATABRICKS


@pytest.mark.parametrize("role", [None, "PHARMA_Q1_READER"])
def test_a_wrapper_names_the_role_its_backend_pins(role: str | None) -> None:
    inner = FakeBackend(Platform.SNOWFLAKE, session_role=role)
    assert OneSubmission(inner, SNOW).session_role == role
