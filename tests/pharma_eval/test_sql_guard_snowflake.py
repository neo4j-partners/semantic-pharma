"""The read-only guard on Snowflake SQL: each write form, and the reads a SELECT
can hide, are rejected."""

# ruff: noqa: S608
from __future__ import annotations

import pytest

from pharma_eval.warehouse.sql_guard import ReadOnlyViolationError, check_read_only


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO core.t SELECT * FROM core.s",
        "INSERT OVERWRITE INTO core.t SELECT * FROM core.s",
        "INSERT ALL INTO core.t INTO core.u SELECT * FROM core.s",
        "UPDATE core.t SET x = 1",
        "DELETE FROM core.t",
        "MERGE INTO core.t USING core.s ON t.id = s.id WHEN MATCHED THEN DELETE",
        "TRUNCATE TABLE core.t",
        "CREATE OR REPLACE TABLE core.t AS SELECT 1 AS n",
        "CREATE TEMPORARY TABLE t AS SELECT 1 AS n",
        "DROP TABLE core.t",
        "UNDROP TABLE core.t",
        "ALTER SESSION SET QUERY_TAG = 'x'",
        "ALTER WAREHOUSE wh RESUME",
        "USE ROLE ACCOUNTADMIN",
        "USE SECONDARY ROLES ALL",
        "SET v = (SELECT 1)",
        "UNSET v",
        "GRANT SELECT ON TABLE core.t TO ROLE r",
        "REVOKE SELECT ON TABLE core.t FROM ROLE r",
        "COPY INTO core.t FROM @stage",
        "COPY INTO @stage FROM (SELECT * FROM core.t)",
        "PUT file:///tmp/x.csv @stage",
        "GET @stage file:///tmp/",
        "REMOVE @stage",
        "LIST @stage",
        "CALL core.p()",
        "EXECUTE IMMEDIATE 'DROP TABLE core.t'",
        "EXECUTE TASK core.task",
        "BEGIN DELETE FROM core.t; END",
        "DECLARE n INT; BEGIN RETURN n; END",
        "COMMIT",
        "SHOW TABLES",
        "DESCRIBE TABLE core.t",
        "SELECT 1; DELETE FROM core.t",
        "SELECT x INTO :v FROM core.t",
        "WITH s AS (SELECT 1 AS n) INSERT INTO core.t SELECT n FROM s",
        "WITH p AS PROCEDURE () RETURNS INT LANGUAGE SQL AS 'BEGIN RETURN 1; END'"
        " CALL p()",
        "WITH p AS PROCEDURE () RETURNS INT LANGUAGE SQL AS $$ BEGIN RETURN 1; END $$"
        " CALL p()",
        "SELECT $tag$ x $tag$",
    ],
)
def test_snowflake_write_forms_are_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        # Stage reads.
        "SELECT $1 FROM @stage",
        "SELECT $1 FROM @db.sch.stage/path/ (FILE_FORMAT => 'csv')",
        "SELECT $1 FROM @~",
        "SELECT $1 FROM @%t",
        'SELECT $1 FROM @"Stage"',
        "SELECT t.$1 FROM @stage t",
        "WITH s AS (SELECT $1 AS a FROM @stage) SELECT a FROM s",
        "SELECT BUILD_SCOPED_FILE_URL(@stage, 'x.csv')",
        "SELECT * FROM TABLE(INFER_SCHEMA(LOCATION => '@stage'))",
        # SYSTEM$ functions.
        "SELECT SYSTEM$WHITELIST()",
        "select system$cancel_all_queries(1)",
        "SELECT SYSTEM$GET_PRIVATELINK_CONFIG() AS c",
        'SELECT "SYSTEM$WHITELIST"()',
        # GET_DDL.
        "SELECT GET_DDL('table', 'core.t')",
        "select get_ddl ('schema', 'core')",
        "SELECT snowflake.core.GET_DDL('table', 'core.t')",
        "SELECT \"GET_DDL\"('table', 'core.t')",
        # RESULT_SCAN.
        "SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()))",
        "SELECT * FROM TABLE(result_scan('01a2b3c4-0000-0000-0000-000000000000'))",
        "WITH r AS (SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID(-2))))"
        " SELECT * FROM r",
        # Query history, which holds the SQL of other runs on the shared user.
        "SELECT query_text FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY())",
        "SELECT * FROM TABLE(information_schema.query_history_by_user("
        "USER_NAME => 'BENCH'))",
        "SELECT * FROM TABLE(QUERY_HISTORY_BY_SESSION())",
        "SELECT * FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY_BY_WAREHOUSE())",
        "SELECT query_text FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY",
        'SELECT * FROM TABLE(INFORMATION_SCHEMA."QUERY_HISTORY"())',
        "WITH h AS (SELECT * FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY()))"
        " SELECT * FROM h",
    ],
)
def test_reads_hidden_inside_a_select_are_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT email FROM core.t WHERE email LIKE '%@example.com'",
        "SELECT 'SYSTEM$WHITELIST' AS note",
        "SELECT x FROM core.t -- not GET_DDL or RESULT_SCAN or @stage",
        "SELECT system_id, ddl_text, scan_result FROM core.t",
        "SELECT 'QUERY_HISTORY' AS note, last_query_history FROM core.t",
        'SELECT "a@b" FROM core.t',
        "SELECT x FROM CORE.IC_GOAL WHERE y = 1",
    ],
)
def test_lookalikes_outside_code_are_accepted(sql: str) -> None:
    check_read_only(sql)


# Snowflake reads // as a line comment and the tokenizers do not, so what follows can
# look like a string or a comment to the guard and still run.
_NAME = r"('db.PHARMA\x5fSEMANTIC.PAID_RATE')"


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT * FROM TABLE // c\n{_NAME}",
        f"SELECT * FROM TABLE( // c\n{_NAME[1:]}",
        "SELECT * FROM TABLE(TO_QUERY // c\n('SELECT 1'))",
        f"SELECT * FROM IDENTIFIER // c\n{_NAME}",
        "SELECT // '\n GET_DDL('TABLE','t') // '\n",
        "SELECT // '\n SYSTEM$WHITELIST() // '\n",
        "SELECT $1 // '\n FROM @s // '\n",
        "SELECT 1 //* c\n , GET_DDL('TABLE','t')\n -- */\n",
        "SELECT 1 // a plain comment",
    ],
    ids=[
        "table",
        "inside table",
        "to_query",
        "identifier",
        "get_ddl",
        "system function",
        "stage",
        "slash star",
        "plain",
    ],
)
def test_a_slash_comment_is_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError, match="//"):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'http://x' AS u",
        "SELECT x FROM core.t -- see http://x",
        "SELECT /* a // b */ x FROM core.t",
        'SELECT "a//b" FROM core.t',
        "SELECT `a//b` FROM core.t",
    ],
)
def test_slashes_outside_code_are_accepted(sql: str) -> None:
    check_read_only(sql)


# Snowflake has backslash escapes in strings and none in quoted identifiers. Neither
# tokenizer reads both, so live SQL can look quoted to each of them at once.
@pytest.mark.parametrize(
    "sql",
    [
        r"""SELECT 'x\'y' AS q, $1 AS "a\" FROM @s AS "b" -- '""",
        r"""SELECT 1 AS "a\" // " /*""" + "\n , GET_DDL('TABLE','t')\n -- */",
        r"""SELECT 1 AS "a\" , $$ " ' $$ , GET_DDL('TABLE','t') -- '""",
        r"""SELECT 'x\'y' AS q, 1 AS "a\", "GET_DDL"('TABLE','t') AS "b" -- '""",
    ],
    ids=["stage", "slash comment", "dollar quote", "quoted function"],
)
def test_sql_that_only_snowflake_reads_as_live_is_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError):
        check_read_only(sql)


# ->> is Snowflake's flow operator: it runs one statement and feeds its result to the
# next, so a SHOW or DESCRIBE can sit after an allowed SELECT.
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 ->> SHOW TABLES",
        "SELECT 1->>DESCRIBE TABLE core.t",
        "SELECT 1\n->>\nSHOW SEMANTIC VIEWS",
        "SELECT 1 ->> SELECT * FROM $1",
    ],
    ids=["spaced", "unspaced", "newline", "select"],
)
def test_the_flow_operator_is_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError, match="->>"):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'a ->> b' AS note",
        'SELECT "a->>b" FROM core.t',
        "SELECT x FROM core.t -- then ->> SHOW TABLES",
        "SELECT /* ->> */ x FROM core.t",
        "SELECT x FROM core.t WHERE x -->> a comment\n > 1",
    ],
    ids=["string", "identifier", "line comment", "block comment", "double dash"],
)
def test_the_flow_operator_outside_code_is_accepted(sql: str) -> None:
    check_read_only(sql)
