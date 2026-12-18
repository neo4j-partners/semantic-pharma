from __future__ import annotations

import pytest

from pharma_eval.agent.registry import ToolError
from pharma_eval.agent.sql_guard import (
    ReadOnlyViolationError,
    SemanticFence,
    check_read_only,
    semantic_fence,
    strip_sql,
)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "with t as (select 1 as n) select n from t;",
        "SELECT 'drop table x' AS note",
        "-- delete everything\nSELECT * FROM a",
        'SELECT "update" FROM t',
        "SELECT 'it''s' AS a",
        "SELECT 'it\\'s' AS a",
        "SELECT '--' AS a FROM t",
        "/* note */ SELECT 1",
        "SELECT m['key'] FROM t",
        "SELECT [a]]b] FROM t",
        "SELECT 'r' AS a, r FROM t",
        "SELECT * FROM t WHERE bar = 'x'",
        # Under T-SQL quoting the \' shifts the quote pairs, so the R of 'R' looked
        # like a raw string's prefix. Only Spark has raw strings.
        "SELECT x FROM pharma_demo.core.t"
        " WHERE seg = 'Women\\'s Health' AND tier = 'R' AND y = 'z'",
        "SELECT x FROM SUPPLY_DEMO.dbo.t WHERE p LIKE '%\\' AND q IN ('l','r','c')",
        "SELECT 'it\\'s' AS a, 'r' AS b, r FROM t",
        # Spark reads a raw string with no backslash as the tokenizer does.
        "SELECT r'x' AS a, R\"y\" AS b, r'a''b' AS c",
        # A line comment ends at the line break, so a /* inside it opens nothing.
        "SELECT x FROM pharma_demo.core.t -- share of trx /* approx */\nWHERE y = 1",
        "SELECT x FROM pharma_demo.core.t --/*\nWHERE y = 1",
        "SELECT /*+ BROADCAST(t), REPARTITION(10, c) */ * FROM t",
        "SELECT 1 -- a \\ in the middle\nFROM t",
        "SELECT '$$' AS a, `$x$` FROM t -- $$",
        "SELECT 1 /* a $$ note */ FROM t",
    ],
)
def test_read_only_statements_pass(sql: str) -> None:
    check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "DROP TABLE a",
        "SELECT 1; DELETE FROM a",
        "INSERT INTO a SELECT 1",
        "SELECT * INTO new_t FROM a",
        "WITH t AS (SELECT 1) UPDATE a SET x = 1",
        "MERGE INTO a USING b ON 1=1 WHEN MATCHED THEN DELETE",
        "EXEC sp_who",
        "/* hi */ GRANT SELECT ON a TO b",
        "SHOW TABLES",
        "DESCRIBE pharma_demo.core.product",
        "DESC pharma_demo.core.product",
        "EXPLAIN SELECT 1",
    ],
)
def test_writes_are_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError):
        check_read_only(sql)


def test_strip_sql_removes_literals_and_comments() -> None:
    out = strip_sql("SELECT 'PATHPT_LVL' -- pathpt_lvl\n FROM t /* x */")
    assert "pathpt" not in out.lower()


def test_strip_sql_can_keep_quoted_names() -> None:
    sql = "SELECT * FROM [dbo].[PURCH ORD] JOIN `a`.`b c` ON 1 = 1"
    kept = strip_sql(sql, backslash_escapes=False, keep_identifiers=True)
    assert kept == "SELECT * FROM dbo.PURCH_ORD JOIN a.b_c ON 1 = 1"
    exact = strip_sql(
        sql, backslash_escapes=False, keep_identifiers=True, exact_names=True
    )
    assert exact == "SELECT * FROM dbo.x JOIN a.x ON 1 = 1"


@pytest.mark.parametrize(
    ("sql", "stripped"),
    [
        ("SELECT * FROM IDENTIFIER('a.b.c')", "SELECT * FROM IDENTIFIER(a.b.c)"),
        ("SELECT * FROM identifier ( 'a.`b`' )", "SELECT * FROM identifier ( a.b )"),
        (
            "SELECT * FROM table_changes('a.b', 0)",
            "SELECT * FROM table_changes(a.b, 0)",
        ),
        # Only a plain dotted name, and only as the first argument.
        ("SELECT * FROM IDENTIFIER('a' || 'b')", "SELECT * FROM IDENTIFIER('' || '')"),
        ("SELECT * FROM IDENTIFIER('a b')", "SELECT * FROM IDENTIFIER('')"),
        ("SELECT f('a.b') FROM t", "SELECT f('') FROM t"),
        ("SELECT my_identifier('a.b') FROM t", "SELECT my_identifier('') FROM t"),
    ],
)
def test_strip_sql_can_keep_the_name_identifier_reads(sql: str, stripped: str) -> None:
    assert strip_sql(sql, name_arguments=True) == stripped
    assert "a.b" not in strip_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT '--', 1; DROP TABLE t",
        "SELECT '/*'; DROP TABLE t; SELECT '*/'",
        'SELECT "--", 1; DROP TABLE t',
        "SELECT `/*`; DROP TABLE t; SELECT `*/`",
        "SELECT [--], 1; DROP TABLE t",
        # T-SQL has no backslash escapes, so this string ends after the backslash.
        "SELECT 'a\\'; DROP TABLE t; --'",
        # Spark ends a line comment at a bare carriage return.
        "SELECT 1 -- x\r; DROP TABLE t",
        # T-SQL escapes ] as ]] inside brackets.
        "SELECT [x]]--], 1; DROP TABLE t",
        # Brackets are subscripts in Databricks SQL, so the quote opens a string.
        "SELECT m[']'], '--', 1; DROP TABLE t",
    ],
)
def test_quoted_comment_markers_do_not_hide_statements(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError, match="exactly one statement"):
        check_read_only(sql)


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("SELECT * /* /* */ -- */ FROM t", "nested block comments"),
        ("SELECT 1 /*/*/ */", "nested block comments"),
        ("SELECT r'\\', '--', 'a\\' -- ', * FROM t", "raw strings"),
        ('SELECT R"x\\" AS a, "y"', "raw strings"),
        ("SELECT 1 AS a, r'x\\y' AS b", "raw strings"),
        # Spark runs a line comment on past a backslash at the end of the line, so
        # the quote below is in the comment and the DROP is live.
        ("SELECT 1 -- x \\\n'\n; DROP TABLE t --'", "ends in a backslash"),
        # Spark lexes a hint as tokens, so '*/' is a string and -- a comment there.
        ("SELECT /*+ x('*/') */ 1; DROP TABLE t -- '", "hints holding"),
        ("SELECT /*+ x -- */ '\n*/ 1; DROP TABLE t --'", "hints holding"),
        ('SELECT /*+ x("a") */ 1', "hints holding"),
        # Spark reads $$...$$ and $tag$...$tag$ as strings.
        ("SELECT $$ ' $$, 1; DROP TABLE t -- '", "dollar-quoted"),
        ("SELECT $tag$x$tag$ AS a", "dollar-quoted"),
    ],
)
def test_syntax_the_tokenizers_cannot_read_is_rejected(sql: str, reason: str) -> None:
    """Forms that Spark or T-SQL read differently from the tokenizers."""
    with pytest.raises(ReadOnlyViolationError, match=reason):
        check_read_only(sql)


@pytest.mark.parametrize("sql", ["", "   ", "'abc'", "42", ";", "-- only a comment"])
def test_non_sql_is_a_tool_error(sql: str) -> None:
    with pytest.raises(ToolError, match="empty or non-SQL statement"):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 WAITFOR DELAY '00:01'",
        "SELECT 1 FROM t WHERE 1 = 1 DBCC FREEPROCCACHE",
        "SELECT 1 KILL 52",
        "SELECT 1 SHUTDOWN",
        "SELECT 1 RECONFIGURE",
    ],
)
def test_tsql_admin_keywords_are_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError, match="is not allowed"):
        check_read_only(sql)


FENCE = SemanticFence(
    arms=frozenset({"W", "N"}),
    names=frozenset({"pharma_semantic"}),
    schemas=frozenset({"information_schema"}),
    statements=frozenset({"SHOW", "DESCRIBE", "DESC"}),
    catalogs=frozenset({"system"}),
    functions=frozenset({"IDENTIFIER", "TABLE_CHANGES"}),
)


def test_the_fence_comes_from_policies_yaml() -> None:
    fence = semantic_fence()
    assert fence.arms == {"W", "N", "K"}
    assert "pharma_semantic" in fence.names
    assert "information_schema" in fence.schemas
    assert "system" in fence.catalogs
    assert fence.functions == {"IDENTIFIER", "TABLE_CHANGES"}


@pytest.mark.parametrize(
    ("sql", "reasons"),
    [
        (
            "SELECT pharma_semantic.tools.check_policy('MARKET_ACCESS', 'x')",
            ["referenced pharma_semantic"],
        ),
        (
            "SELECT * FROM `pharma_semantic`.`ref`.policies",
            ["referenced pharma_semantic"],
        ),
        (
            "SELECT routine_name FROM pharma_demo.information_schema.routines",
            ["read pharma_demo.information_schema.routines"],
        ),
        (
            "SELECT table_name FROM system.information_schema.tables"
            " WHERE table_schema = 'pharma_semantic'",
            [
                "referenced pharma_semantic",
                "read system.information_schema.tables",
            ],
        ),
        ("SHOW SCHEMAS", ["ran SHOW"]),
        (
            "SELECT * FROM IDENTIFIER('pharma_' || 'semantic.metrics.x')",
            ["called IDENTIFIER()"],
        ),
        (
            "SELECT * FROM identifier ('system.information_schema.tables')",
            ["read system.information_schema.tables", "called IDENTIFIER()"],
        ),
        (
            "SELECT statement_text FROM system.query.history",
            ["read system.query.history"],
        ),
        ("SELECT * FROM `system`.access.audit", ["read system.access.audit"]),
        (
            "SELECT * FROM table_changes('system.access.audit', 0)",
            ["read system.access.audit", "called TABLE_CHANGES()"],
        ),
        (
            "SELECT * FROM TABLE_CHANGES('pharma_' || 'semantic.ref.policies', 0)",
            ["called TABLE_CHANGES()"],
        ),
        (
            "SELECT * FROM system.access.audit a"
            " JOIN pharma_demo.information_schema.tables t ON a.x = t.x",
            [
                "read system.access.audit",
                "read pharma_demo.information_schema.tables",
            ],
        ),
        (
            "SELECT * FROM `table_changes`(concat('pharma_', 'semantic.ref.t'), 0)",
            ["called TABLE_CHANGES()"],
        ),
        (
            "SELECT * FROM builtin.table_changes('pharma_' 'semantic.ref.t', 0)",
            ["called TABLE_CHANGES()"],
        ),
        (
            "SELECT * FROM `system`.`builtin`.`table_changes` ('t', 0)",
            ["read system.builtin.table_changes", "called TABLE_CHANGES()"],
        ),
        (
            "SELECT * FROM `identifier`('pharma_' || 'semantic.metrics.x')",
            ["called IDENTIFIER()"],
        ),
        # Comments and strings count too, so a tokenizer gap cannot hide a target.
        (
            "SELECT 'IDENTIFIER(x)' AS note FROM core.rxt_wkly",
            ["called IDENTIFIER()"],
        ),
        (
            "SELECT * FROM core.rxt_wkly /* IDENTIFIER('a') */",
            ["called IDENTIFIER()"],
        ),
        (
            "SELECT * FROM core.rxt_wkly -- not pharma_semantic",
            ["referenced pharma_semantic"],
        ),
        (
            "SELECT * /* /* */ -- */ FROM pharma_semantic.metrics.x",
            ["referenced pharma_semantic"],
        ),
        (
            "SELECT r'\\', '--', 'a\\' -- ', * FROM pharma_semantic.ref.t",
            ["referenced pharma_semantic"],
        ),
        ("SELECT 1 -- x\rFROM system.access.audit", ["read system.access.audit"]),
        (
            "SELECT * FROM [system].[access].[audit]",
            ["read system.access.audit"],
        ),
        (
            "SELECT * FROM system /* x */ . access.audit",
            ["read system.access.audit"],
        ),
        # A CTE named like a fenced function fails closed.
        (
            "WITH table_changes (a) AS (SELECT 1) SELECT * FROM table_changes",
            ["called TABLE_CHANGES()"],
        ),
        ("SELECT * FROM core.table_changes_log", []),
        ("SELECT t.identifier FROM core.rxt_wkly t", []),
        ("SELECT identifier FROM core.rxt_wkly", []),
        ("SELECT system FROM core.rxt_wkly", []),
        ("SELECT * FROM pharma_demo.system.x", []),
        ("SELECT t.system.version.major FROM core.t t", []),
        ("SELECT m['system.x'] FROM core.rxt_wkly m", []),
        ("SELECT pharma_semantic_notes FROM core.rxt_wkly", []),
        ("SELECT * FROM core.rxt_wkly", []),
    ],
)
def test_fence_reasons(sql: str, reasons: list[str]) -> None:
    assert FENCE.reasons(sql) == reasons


def test_fence_refusal_names_what_the_statement_reached() -> None:
    sql = "SELECT * FROM pharma_demo.information_schema.routines"
    assert FENCE.refusal(sql) == (
        "permission denied: this agent cannot use "
        "pharma_demo.information_schema.routines"
    )
    assert FENCE.refusal("SELECT * FROM core.rxt_wkly") is None


def test_fence_refusal_names_every_table_it_reached() -> None:
    sql = (
        "SELECT * FROM system.query.history h"
        " JOIN system.query.history h2 ON h.id = h2.id"
        " JOIN pharma_demo.information_schema.tables t ON h.x = t.x"
    )
    assert FENCE.refusal(sql) == (
        "permission denied: this agent cannot use "
        "system.query.history, pharma_demo.information_schema.tables"
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM ${catalog}.core.product",
        "SELECT ${n} AS n",
        "SELECT x FROM t WHERE y = '${v}'",
        "SELECT 1 -- ${v}\nFROM t",
        "WITH t AS (SELECT 1 AS a) SELECT a FROM t WHERE a = ${a}",
    ],
)
def test_variable_substitution_is_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError, match="variable substitution"):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        # Databricks AI functions.
        "SELECT ai_query('endpoint', 'hello') AS a",
        "SELECT AI_SUMMARIZE(note) FROM t",
        "SELECT ai_classify (note, ARRAY('a', 'b')) FROM t",
        "WITH t AS (SELECT 1 AS a) SELECT ai_gen('x') FROM t",
        "SELECT * FROM VECTOR_SEARCH(index => 'i', query_text => 'q')",
        "SELECT `ai_query`('endpoint', 'hello') AS a",
        # Snowflake AI and Cortex functions.
        "SELECT AI_COMPLETE('model', 'hello')",
        "SELECT SNOWFLAKE.CORTEX.COMPLETE('model', 'hello')",
        "SELECT snowflake . cortex . sentiment(note) FROM t",
        "SELECT CORTEX.SUMMARIZE(note) FROM t",
        "SELECT \"AI_COMPLETE\"('model', 'hello')",
        "SELECT SNOWFLAKE.\"CORTEX\".COMPLETE('model', 'hello')",
        # A comment between a quoted name and its call is whitespace to the engine.
        "SELECT \"AI_COMPLETE\"/* c */('m', 'x')",
        "SELECT `ai_query` /* c */ ('e', 'x')",
        "SELECT SNOWFLAKE.\"CORTEX\"/**/.COMPLETE('m','x')",
        "SELECT \"AI_COMPLETE\" -- c\n('m', 'x')",
    ],
)
def test_model_calls_are_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError, match="calls a model"):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'ai_query(x)' AS a, 'CORTEX.COMPLETE' AS b",
        "SELECT ai_score, cortex_flag, vector_search_id FROM t",
        "SELECT x FROM t -- ai_query( and cortex.complete(",
        "SELECT '$' || '{v}' AS a, price$ FROM t",
        'SELECT my_ai_score(x), retail_ai_x(1), "my_ai_score"(x) FROM t',
    ],
)
def test_model_and_variable_lookalikes_pass(sql: str) -> None:
    check_read_only(sql)


# Every word the read-only check forbids, written out so that dropping one from
# the guard fails its own case. Each hides after a WITH, so the first-word rule
# cannot be what rejects it.
FORBIDDEN_WORDS = (
    "INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER", "TRUNCATE",
    "GRANT", "REVOKE", "DENY", "COPY", "PUT", "CALL", "EXEC", "EXECUTE",
    "OPTIMIZE", "VACUUM", "REFRESH", "RESTORE", "INTO", "USE", "SET", "DECLARE",
    "BACKUP", "BULK", "OPENROWSET", "SP_EXECUTESQL", "WAITFOR", "DBCC", "KILL",
    "SHUTDOWN", "RECONFIGURE",
)  # fmt: skip


@pytest.mark.parametrize("word", FORBIDDEN_WORDS)
def test_each_forbidden_word_is_rejected_after_with(word: str) -> None:
    sql = f"WITH s AS (SELECT 1 AS n) SELECT n FROM s {word.lower()} t"  # noqa: S608
    with pytest.raises(ReadOnlyViolationError, match=f"keyword {word} is not"):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "WITH s AS (SELECT 1 AS n) INSERT INTO pharma_demo.core.t SELECT n FROM s",
        "WITH s AS (SELECT 1 AS n) DELETE FROM pharma_demo.core.t",
        "WITH s AS (SELECT 1 AS n) MERGE INTO t USING s ON t.n = s.n"
        " WHEN MATCHED THEN UPDATE SET n = s.n",
        "WITH s AS (SELECT 1 AS n) SELECT n INTO t FROM s",
        "WITH s AS (SELECT 1 AS n) SELECT n FROM s; DROP TABLE t",
    ],
)
def test_writes_hidden_after_with_are_rejected(sql: str) -> None:
    with pytest.raises(ReadOnlyViolationError):
        check_read_only(sql)
