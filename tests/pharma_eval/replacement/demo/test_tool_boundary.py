"""The agent's SQL tool is the scope boundary on both platforms.

Ryan's ruling, 2026-12-19: nothing audits the reader's grants. The agent's
tool refuses every class of extra access before the warehouse sees it. Each
case goes through the real tool path, OneSubmission with the platform's
TableScope, and checks three things:

- the tool raises ScopeError, with the reason for that class;
- the backend received no statement;
- the one attempt is spent, so the agent cannot try again.

The classes, on each platform:

- a table outside the four Q1 tables, such as a sample, system or other
  catalog or database table;
- a qualified function call;
- a call to a function that is not a built-in;
- a function called by a quoted name;
- an AI or model function;
- a table function;
- IDENTIFIER(...);
- system functions, DDL readers, RESULT_SCAN and query history;
- a built-in that reads past the four tables: a secret, a file or a stage;
- a statement that is not a query;
- a second statement.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from pharma_eval.warehouse.demo import (
    OneSubmission,
    ScopeError,
    SubmissionSpentError,
    TableScope,
)
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

MARKET = Principal(Role.MARKET_ACCESS, "market-access-demo")
DBX = TableScope.databricks("pharma_demo")
SNOW = TableScope.snowflake("PHARMA_BENCH")
T = "FROM pharma_demo.core.product"
S = "FROM PHARMA_BENCH.CORE.PRODUCT"

OUTSIDE = "the demo reads only the four Q1 tables, not "
QUALIFIED = "the demo calls no qualified function, not "
NOT_BUILT_IN = "the demo calls only built-in functions, not "
QUOTED = "the demo calls no function by a quoted name, not "
AI = "the demo calls no AI function, not "
TABLE_FUNCTION = "table functions may not be read"
PLAIN_NAMES = "only plain three-part table names may be read"
NOT_A_QUERY = "only a query may be sent"
ONE_STATEMENT = "send exactly one statement"
DYNAMIC_NAME = "the demo names nothing through IDENTIFIER"
OUTSIDE_READ = "the demo calls no function that reads outside the four tables, not "


@dataclass
class RecordingBackend:
    """Records every statement that would reach the warehouse."""

    platform: Platform
    session_role: str | None = None
    sent: list[str] = field(default_factory=list)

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
        return QueryResult(["n"], [[1]])

    def open(self, principal: Principal, timeout_s: int) -> None:
        return None

    def close(self) -> None:
        return None


def _case(scope: TableScope, sql: str, reason: str, case_id: str) -> object:
    return pytest.param(scope, sql, reason, id=case_id)


DATABRICKS = [
    # A table outside the four.
    _case(
        DBX,
        "SELECT * FROM samples.nyctaxi.trips",
        OUTSIDE + "samples.nyctaxi.trips",
        "samples",
    ),
    _case(
        DBX,
        "SELECT * FROM system.access.audit",
        OUTSIDE + "system.access.audit",
        "system-table",
    ),
    _case(
        DBX,
        "SELECT * FROM other_catalog.core.product",
        OUTSIDE + "other_catalog.core.product",
        "other-catalog",
    ),
    _case(
        DBX,
        "SELECT * FROM pharma_demo.information_schema.tables",
        OUTSIDE + "pharma_demo.information_schema.tables",
        "information-schema",
    ),
    # A qualified function call.
    _case(
        DBX,
        f"SELECT pharma_demo.core.fn(1) {T}",
        QUALIFIED + "pharma_demo.core.fn",
        "qualified",
    ),
    _case(
        DBX,
        f"SELECT system.ai.python_exec('x') {T}",
        QUALIFIED + "system.ai.python_exec",
        "qualified-system",
    ),
    # A function that is not a built-in.
    _case(DBX, f"SELECT my_udf(prod_ndc11) {T}", NOT_BUILT_IN + "my_udf", "udf"),
    _case(
        DBX,
        "SELECT current_metastore()",
        NOT_BUILT_IN + "current_metastore",
        "metastore",
    ),
    # A function called by a quoted name.
    _case(DBX, f"SELECT `sum`(1) {T}", QUOTED + "sum", "quoted-built-in"),
    _case(DBX, f"SELECT `my_udf`(1) {T}", QUOTED + "my_udf", "quoted-udf"),
    # An AI or model function.
    _case(
        DBX, f"SELECT ai_query('ep', 'p') {T}", NOT_BUILT_IN + "ai_query", "ai-query"
    ),
    _case(DBX, f"SELECT ai_gen('p') {T}", NOT_BUILT_IN + "ai_gen", "ai-gen"),
    _case(
        DBX, f"SELECT ai_classify(x, array('a')) {T}", AI + "AI_CLASSIFY", "ai-classify"
    ),
    _case(
        DBX,
        "SELECT * FROM vector_search(index => 'i', query => 'q')",
        AI + "vector_search",
        "vector-search-named",
    ),
    _case(
        DBX,
        "SELECT * FROM vector_search('i', 'q', 1)",
        AI + "vector_search",
        "vector-search",
    ),
    _case(
        DBX,
        f"SELECT VECTOR_SEARCH('i', 'q') {T}",
        AI + "VECTOR_SEARCH",
        "vector-search-column",
    ),
    # A table function.
    _case(DBX, "SELECT * FROM range(10)", NOT_BUILT_IN + "range", "range"),
    _case(
        DBX,
        "SELECT * FROM read_files('/Volumes/x')",
        NOT_BUILT_IN + "read_files",
        "read-files",
    ),
    _case(
        DBX, f"SELECT * {T} LATERAL VIEW explode(x) t", TABLE_FUNCTION, "lateral-view"
    ),
    _case(DBX, "SELECT * FROM delta.`/tmp/x`", PLAIN_NAMES, "path-table"),
    # IDENTIFIER(...).
    _case(
        DBX,
        "SELECT * FROM IDENTIFIER('samples.nyctaxi.trips')",
        NOT_BUILT_IN + "IDENTIFIER",
        "identifier-from",
    ),
    _case(
        DBX,
        f"SELECT IDENTIFIER('prod_ndc11') {T}",
        NOT_BUILT_IN + "IDENTIFIER",
        "identifier-column",
    ),
    # A built-in that reads past the four tables.
    _case(DBX, f"SELECT secret('s', 'k') {T}", OUTSIDE_READ + "SECRET", "secret"),
    _case(
        DBX,
        f"SELECT 1 {T} WHERE secret('s', 'k') = 'x'",
        OUTSIDE_READ + "SECRET",
        "secret-where",
    ),
    _case(DBX, f"SELECT SECRET('s', 'k') {T}", OUTSIDE_READ + "SECRET", "secret-upper"),
    _case(DBX, f"SELECT read_csv('/x') {T}", OUTSIDE_READ + "READ_CSV", "read-csv"),
    _case(
        DBX,
        f"SELECT read_parquet('/x') {T}",
        OUTSIDE_READ + "READ_PARQUET",
        "read-parquet",
    ),
    _case(DBX, f"SELECT to_file('@s/f') {T}", OUTSIDE_READ + "TO_FILE", "to-file"),
    # Query history.
    _case(
        DBX,
        "SELECT * FROM system.query.history",
        OUTSIDE + "system.query.history",
        "query-history",
    ),
    # A statement that is not a query.
    _case(DBX, "CREATE SCHEMA pharma_demo.x", NOT_A_QUERY, "create-schema"),
    _case(DBX, "DROP TABLE pharma_demo.core.product", NOT_A_QUERY, "drop"),
    _case(
        DBX,
        f"INSERT INTO pharma_demo.core.product SELECT * {T}",
        NOT_A_QUERY,
        "insert",
    ),
    _case(
        DBX, "SHOW CREATE TABLE pharma_demo.core.product", NOT_A_QUERY, "show-create"
    ),
    _case(DBX, "USE CATALOG samples", NOT_A_QUERY, "use-catalog"),
    _case(
        DBX,
        "GRANT SELECT ON TABLE pharma_demo.core.product TO `x`",
        NOT_A_QUERY,
        "grant",
    ),
    # A second statement.
    _case(DBX, f"SELECT 1 {T}; SELECT 2 {T}", ONE_STATEMENT, "two-selects"),
    _case(
        DBX,
        f"SELECT 1 {T}; DROP TABLE pharma_demo.core.product",
        ONE_STATEMENT,
        "select-drop",
    ),
]

SNOWFLAKE = [
    # A table outside the four.
    _case(
        SNOW,
        "SELECT * FROM SNOWFLAKE_SAMPLE_DATA.TPCH_SF1.ORDERS",
        OUTSIDE + "SNOWFLAKE_SAMPLE_DATA.TPCH_SF1.ORDERS",
        "sample-share",
    ),
    _case(
        SNOW,
        "SELECT * FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY",
        OUTSIDE + "SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY",
        "account-usage",
    ),
    _case(
        SNOW,
        "SELECT * FROM OTHER_DB.CORE.PRODUCT",
        OUTSIDE + "OTHER_DB.CORE.PRODUCT",
        "other-database",
    ),
    # A qualified function call, such as a SNOWFLAKE.CORE data metric function.
    _case(
        SNOW,
        f"SELECT SNOWFLAKE.CORE.NULL_COUNT(SELECT PROD_NDC11 {S})",
        QUALIFIED + "SNOWFLAKE.CORE.NULL_COUNT",
        "data-metric-function",
    ),
    _case(
        SNOW,
        f"SELECT PHARMA_BENCH.CORE.FN(1) {S}",
        QUALIFIED + "PHARMA_BENCH.CORE.FN",
        "qualified",
    ),
    # A function that is not a built-in.
    _case(SNOW, f"SELECT MY_UDF(PROD_NDC11) {S}", NOT_BUILT_IN + "MY_UDF", "udf"),
    # A function called by a quoted name.
    _case(SNOW, f'SELECT "SUM"(1) {S}', QUOTED + "SUM", "quoted-built-in"),
    _case(SNOW, f'SELECT "MY_UDF"(1) {S}', QUOTED + "MY_UDF", "quoted-udf"),
    # An AI or model function.
    _case(
        SNOW,
        f"SELECT AI_COMPLETE('m', 'p') {S}",
        NOT_BUILT_IN + "AI_COMPLETE",
        "ai-complete",
    ),
    _case(SNOW, f"SELECT AI_CLASSIFY(X, ['a']) {S}", AI + "AI_CLASSIFY", "ai-classify"),
    _case(
        SNOW,
        f"SELECT SNOWFLAKE.CORTEX.COMPLETE('m', 'p') {S}",
        QUALIFIED + "SNOWFLAKE.CORTEX.COMPLETE",
        "cortex-complete",
    ),
    _case(
        SNOW,
        f"SELECT SNOWFLAKE.CORTEX.SENTIMENT(X) {S}",
        QUALIFIED + "SNOWFLAKE.CORTEX.SENTIMENT",
        "cortex-sentiment",
    ),
    _case(
        SNOW,
        "SELECT SNOWFLAKE.CORTEX.SEARCH_PREVIEW('svc', '{}')",
        QUALIFIED + "SNOWFLAKE.CORTEX.SEARCH_PREVIEW",
        "cortex-search-preview",
    ),
    _case(
        SNOW,
        "SELECT * FROM TABLE(CORTEX_SEARCH_DATA_SCAN(SERVICE_NAME => 'x'))",
        AI + "CORTEX_SEARCH_DATA_SCAN",
        "cortex-search-scan",
    ),
    # A table function.
    _case(
        SNOW,
        "SELECT * FROM TABLE(GENERATOR(ROWCOUNT => 10))",
        TABLE_FUNCTION,
        "generator",
    ),
    _case(
        SNOW, f"SELECT * {S}, LATERAL FLATTEN(INPUT => X)", TABLE_FUNCTION, "flatten"
    ),
    _case(SNOW, "SELECT * FROM TABLE(PHARMA_BENCH.CORE.TF(1))", TABLE_FUNCTION, "udtf"),
    _case(SNOW, "SELECT $1 FROM @PHARMA_BENCH.CORE.STG", PLAIN_NAMES, "stage"),
    # IDENTIFIER(...).
    _case(
        SNOW,
        "SELECT * FROM IDENTIFIER('OTHER_DB.CORE.PRODUCT')",
        DYNAMIC_NAME,
        "identifier-from",
    ),
    _case(
        SNOW,
        f"SELECT * {S} JOIN IDENTIFIER('OTHER_DB.CORE.PRODUCT') o ON 1 = 1",
        DYNAMIC_NAME,
        "identifier-join",
    ),
    _case(
        SNOW, f"SELECT IDENTIFIER('PROD_NDC11') {S}", DYNAMIC_NAME, "identifier-column"
    ),
    _case(
        SNOW,
        f"SELECT IDENTIFIER('SYSTEM$SEND_EMAIL')('i', 'a@b.c', 's', 'b') {S}",
        DYNAMIC_NAME,
        "identifier-call",
    ),
    _case(SNOW, f"SELECT IDENTIFIER($v) {S}", DYNAMIC_NAME, "identifier-variable"),
    _case(
        SNOW,
        f"SELECT * {S} WHERE IDENTIFIER('PROD_NDC11') = 'x'",
        DYNAMIC_NAME,
        "identifier-where",
    ),
    # A built-in that reads past the four tables.
    _case(SNOW, f"SELECT SECRET('s', 'k') {S}", OUTSIDE_READ + "SECRET", "secret"),
    _case(SNOW, f"SELECT READ_CSV('x') {S}", OUTSIDE_READ + "READ_CSV", "read-csv"),
    _case(
        SNOW,
        f"SELECT READ_PARQUET('x') {S}",
        OUTSIDE_READ + "READ_PARQUET",
        "read-parquet",
    ),
    _case(SNOW, f"SELECT TO_FILE('@s/f') {S}", OUTSIDE_READ + "TO_FILE", "to-file"),
    # System functions, DDL readers, RESULT_SCAN and query history.
    _case(
        SNOW,
        "SELECT SYSTEM$SEND_EMAIL('i', 'a@b.c', 's', 'b')",
        NOT_BUILT_IN + "SYSTEM$SEND_EMAIL",
        "send-email",
    ),
    _case(
        SNOW,
        "SELECT SYSTEM$WHITELIST()",
        NOT_BUILT_IN + "SYSTEM$WHITELIST",
        "system-function",
    ),
    _case(
        SNOW,
        "SELECT GET_DDL('TABLE', 'PHARMA_BENCH.CORE.PRODUCT')",
        NOT_BUILT_IN + "GET_DDL",
        "get-ddl",
    ),
    _case(
        SNOW,
        "SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()))",
        TABLE_FUNCTION,
        "result-scan",
    ),
    _case(
        SNOW, "SELECT LAST_QUERY_ID()", NOT_BUILT_IN + "LAST_QUERY_ID", "last-query-id"
    ),
    _case(
        SNOW,
        "SELECT * FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY())",
        TABLE_FUNCTION,
        "query-history",
    ),
    # A statement that is not a query.
    _case(SNOW, "CREATE SCHEMA PHARMA_BENCH.X", NOT_A_QUERY, "create-schema"),
    _case(
        SNOW,
        "ALTER WAREHOUSE W SET WAREHOUSE_SIZE = 'X4LARGE'",
        NOT_A_QUERY,
        "alter-warehouse",
    ),
    _case(SNOW, "USE ROLE ACCOUNTADMIN", NOT_A_QUERY, "use-role"),
    _case(SNOW, "USE SECONDARY ROLES ALL", NOT_A_QUERY, "secondary-roles"),
    _case(SNOW, "CALL SYSTEM$SEND_EMAIL('i', 'a@b.c', 's', 'b')", NOT_A_QUERY, "call"),
    _case(SNOW, "EXECUTE IMMEDIATE 'SELECT 1'", NOT_A_QUERY, "execute-immediate"),
    _case(SNOW, f"COPY INTO @s {S}", NOT_A_QUERY, "copy-into"),
    _case(SNOW, "DESCRIBE TABLE PHARMA_BENCH.CORE.PRODUCT", NOT_A_QUERY, "describe"),
    # A second statement.
    _case(SNOW, f"SELECT 1 {S}; SELECT 2 {S}", ONE_STATEMENT, "two-selects"),
    _case(
        SNOW, f"SELECT 1 {S}; USE ROLE ACCOUNTADMIN", ONE_STATEMENT, "select-use-role"
    ),
]


@pytest.mark.parametrize(("scope", "sql", "reason"), [*DATABRICKS, *SNOWFLAKE])
def test_the_tool_refuses_extra_access_before_the_warehouse_sees_it(
    scope: TableScope, sql: str, reason: str
) -> None:
    inner = RecordingBackend(scope.platform)
    tool = OneSubmission(inner, scope)
    with pytest.raises(ScopeError, match=f"^{re.escape(reason)}$"):
        tool.execute(sql, MARKET, 10, 30)
    assert inner.sent == []
    with pytest.raises(SubmissionSpentError):
        tool.execute(f"SELECT 1 {T if scope is DBX else S}", MARKET, 10, 30)
    assert inner.sent == []


@pytest.mark.parametrize(
    ("scope", "sql"),
    [
        pytest.param(DBX, f"SELECT COUNT(*) {T}", id="databricks"),
        pytest.param(SNOW, f"SELECT COUNT(*) {S}", id="snowflake"),
    ],
)
def test_a_query_on_the_four_tables_reaches_the_warehouse_once(
    scope: TableScope, sql: str
) -> None:
    inner = RecordingBackend(scope.platform)
    OneSubmission(inner, scope).execute(sql, MARKET, 10, 30)
    assert inner.sent == [sql]
