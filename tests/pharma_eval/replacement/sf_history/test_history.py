"""Synthetic R3-06 substitutes only. No recorded Snowflake history is present."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from pharma_eval.evaluation.snowflake_history import (
    HistoryRow,
    SnowflakeHistory,
    reconcile_snowflake_history,
)
from pharma_eval.tool_context import Arm, StatementEvidence, ToolEvidence
from pharma_eval.warehouse_names import USE_LAYER_READER

NOW = datetime(2026, 1, 1, tzinfo=UTC)
READER = 11
PLAIN = 12
USER = "synthetic-user"
ROLE = "FIELD_SALES"
METRIC = """SELECT brand, paid_rate FROM SEMANTIC_VIEW(
 DEMO.PHARMA_SEMANTIC.PAID_RATE METRICS metric_rows.paid_rate
 DIMENSIONS metric_rows.brand WHERE metric_rows.brand = :f0
) ORDER BY brand"""
POLICY = """SELECT decision FROM TABLE(DEMO.PHARMA_SEMANTIC.CHECK_POLICY(
 PARSE_JSON(:tables)::ARRAY, :role, :purpose))"""
BOUND_METRIC = METRIC.replace(":f0", "?")
BOUND_POLICY = (
    POLICY.replace(":tables", "?").replace(":role", "?").replace(":purpose", "?")
)


def at(seconds: int) -> datetime:
    return NOW + timedelta(seconds=seconds)


def row(query_id: str, sql: str, session: int = PLAIN, seconds: int = 0) -> HistoryRow:
    return HistoryRow(query_id, sql, USER, ROLE, at(seconds), "SUCCESS", session)


SETUP = row("open", USE_LAYER_READER, READER, -1)


def history(*rows: HistoryRow) -> SnowflakeHistory:
    return SnowflakeHistory(USER, at(-60), at(7300), rows, True)


def call(
    arm: Arm,
    query_id: str | None,
    sql: str,
    *,
    attempt: str = "a1",
    seconds: int = 0,
) -> ToolEvidence:
    stmt = StatementEvidence(
        sql=sql,
        started_at=at(seconds).isoformat(),
        statement_id=query_id,
        status="success",
        rows_returned=1,
    )
    return ToolEvidence(
        run_id="run-" + arm,
        attempt_id=attempt,
        experiment_id="experiment",
        question_id="q1",
        warehouse="snowflake",
        arm=arm,
        role=ROLE,
        principal="display-name",
        purposes=[],
        tool_call_id="tool",
        started_at=at(seconds).isoformat(),
        status="success",
        truncated=False,
        statements=[stmt],
    )


@pytest.mark.parametrize(
    "sql,submitted", [(METRIC, BOUND_METRIC), (POLICY, BOUND_POLICY)]
)
@pytest.mark.parametrize("identified", [True, False])
@pytest.mark.parametrize("submitted_recorded", [True, False])
def test_synthetic_r3_06_one_execution(
    sql: str, submitted: str, identified: bool, submitted_recorded: bool
) -> None:
    tool = call(
        "S",
        "read" if identified else None,
        sql,
    )
    if submitted_recorded:
        tool["statements"][0]["submitted_sql"] = submitted
    result = reconcile_snowflake_history(
        [tool], history=history(row("read", submitted, READER), SETUP)
    )
    assert result.complete and len(result.matches) == 1
    [match] = result.matches
    assert match.query_id == "read" and match.session_id == READER
    assert (
        match.key.run_id,
        match.key.attempt_id,
        match.key.tool_call_id,
        match.key.ordinal,
    ) == ("run-S", "a1", "tool", 0)


def test_same_template_order_and_attempts_are_preserved() -> None:
    first = call("W", "first", "SELECT :value")
    second = call("W", "second", "SELECT :value", attempt="a2")
    second["statements"].append({**second["statements"][0], "statement_id": "third"})
    rows = history(*(row(id_, "select ?;") for id_ in ("third", "first", "second")))
    result = reconcile_snowflake_history([first, second], history=rows)
    assert result.complete
    assert [(m.query_id, m.key.attempt_id, m.key.ordinal) for m in result.matches] == [
        ("first", "a1", 0),
        ("second", "a2", 0),
        ("third", "a2", 1),
    ]


@pytest.mark.parametrize("arm", ["W", "K", "N"])
def test_bound_non_s_statement_on_reader_in_another_attempt_fails(arm: Arm) -> None:
    first = call("S", "first", METRIC)
    other = call(arm, None, "SELECT :id::VARCHAR", attempt="retry", seconds=3600)
    leaked = row("second", "SELECT ?::VARCHAR", READER, 3601)
    rows = (SETUP, row("first", BOUND_METRIC, READER))
    bad = reconcile_snowflake_history([first, other], history=history(*rows, leaked))
    assert not bad.complete and bad.session_issues
    corrected = replace(leaked, session_id=PLAIN)
    assert reconcile_snowflake_history(
        [first, other], history=history(*rows, corrected)
    ).complete


def test_repeated_binds_and_protected_tokens() -> None:
    sql = """SELECT :id::VARCHAR, :id, ':id', ":id", $$:id$$, obj:id
    FROM inventory WHERE x = /* :id */ :id -- :id"""
    submitted = """select ?::varchar, ?, ':id', ":id", $$:id$$, obj:id
    from inventory where x = /* :id */ ? -- :id"""
    tool = call("W", None, sql)
    assert reconcile_snowflake_history(
        [tool], history=history(row("x", submitted))
    ).complete
    for before, after in [
        ("?::varchar", "?::number"),
        ("?,", ":id,"),
        ("':id'", "'?'"),
        ('":id"', '"?"'),
        ("$$:id$$", "$$?$$"),
        ("obj:id", "obj?"),
        ("/* :id */", "/* ? */"),
        ("-- :id", "-- ?"),
        ("':id'", "':ID'"),
        ('":id"', '":ID"'),
        ("?::varchar", "'unsafe-value'"),
    ]:
        changed = row("x", submitted.replace(before, after))
        result = reconcile_snowflake_history([tool], history=history(changed))
        assert result.missing and result.unexpected and not result.complete
        assert "unsafe-value" not in repr((changed, result))


@pytest.mark.parametrize(
    "original",
    [
        "SELECT : id",
        "SELECT :id::INT",
        "SELECT obj:key",
        "SELECT ':id'",
        "SELECT 1 /* :id */",
        "SELECT :other",
        "SELECT 'unterminated",
    ],
)
def test_submitted_template_cannot_override_original(original: str) -> None:
    tool = call("W", "x", original)
    tool["statements"][0]["submitted_sql"] = (
        "SELECT ?" if original != "SELECT :other" else "SELECT :id"
    )
    snapshot = history(row("x", tool["statements"][0]["submitted_sql"]))
    assert not reconcile_snowflake_history([tool], history=snapshot).complete


def test_exact_submitted_template_has_priority() -> None:
    tool = call("S", "x", POLICY)
    tool["statements"][0]["submitted_sql"] = BOUND_POLICY
    original = history(SETUP, row("x", POLICY, READER))
    assert not reconcile_snowflake_history([tool], history=original).complete


def test_reserve_ids_before_fallback_and_never_relax_mismatched_ids() -> None:
    unknown = call("W", None, "SELECT :p")
    known = call("K", "x", "SELECT :a")
    snapshot = history(row("x", "SELECT ?"), row("y", "SELECT ?"))
    result = reconcile_snowflake_history([unknown, known], history=snapshot)
    assert result.complete and [m.query_id for m in result.matches] == ["y", "x"]
    stale = call("K", "x", "SELECT 2")
    result = reconcile_snowflake_history(
        [unknown, stale], history=history(*snapshot.rows, row("z", "SELECT 2"))
    )
    assert result.missing and result.conflicts and result.unexpected == ("x", "z")
    assert [m.query_id for m in result.matches] == ["y"]


def test_ambiguous_across_arms_never_guess_by_role_setup_or_order() -> None:
    own = call("S", None, "SELECT :p")
    other = call("W", None, "SELECT :p")
    for rows in [
        (row("x", "SELECT ?", READER),),
        (row("x", "SELECT ?", READER), row("y", "SELECT ?")),
    ]:
        result = reconcile_snowflake_history(
            [own, other], history=history(SETUP, *rows)
        )
        assert not result.complete and not result.matches and not result.missing
        assert [key.run_id for key in result.ambiguous] == ["run-S", "run-W"]
        assert result.unexpected == tuple(r.query_id for r in rows)


def test_duplicate_ids_on_either_side_are_not_reused() -> None:
    one = call("W", "x", "SELECT 1")
    two = call("W", "x", "SELECT 1", attempt="a2")
    duplicate = row("x", "SELECT 1")
    for tools, rows in [([one, two], (duplicate,)), ([one], (duplicate, duplicate))]:
        result = reconcile_snowflake_history(tools, history=history(*rows))
        assert not result.complete and result.duplicate_ids == ("x",)
        assert result.ambiguous and not result.matches


def test_status_and_local_refusal_preserve_ordinals() -> None:
    tool = call("W", None, "SELECT 1")
    tool["status"] = "failed"
    stmt = tool["statements"][0]
    stmt["status"] = "blocked"
    assert reconcile_snowflake_history([tool], history=history()).complete
    stmt["statement_id"] = "x"
    assert not reconcile_snowflake_history([tool], history=history()).complete
    stmt["statement_id"] = None
    tool["statements"].append({**stmt, "status": "failed", "statement_id": "failed"})
    error = replace(row("failed", "SELECT 1"), execution_status="FAILED_WITH_ERROR")
    result = reconcile_snowflake_history([tool], history=history(error))
    assert result.complete and result.matches[0].key.ordinal == 1
    tool["statements"][1]["status"] = "missing"
    assert reconcile_snowflake_history([tool], history=history(error)).missing
    assert reconcile_snowflake_history([], history=history(error)).unexpected == (
        "failed",
    )


@pytest.mark.parametrize(
    "bad",
    [
        row("missing", "SELECT 1"),
        row("x", "SELECT 2"),
        row("x", "SELECT 1", seconds=-31),
        row("x", "SELECT 1", seconds=91),
        row("x", "SELECT 1", session=0),
        replace(row("x", "SELECT 1"), user_name="wrong"),
        replace(row("x", "SELECT 1"), role_name="COMP_ANALYST"),
        replace(row("x", "SELECT 1"), execution_status="RUNNING"),
        replace(row("x", "SELECT 1"), execution_status="FAILED"),
        replace(row("x", "SELECT 1"), start_time=NOW.replace(tzinfo=None)),
    ],
)
def test_known_query_id_still_requires_independent_checks(bad: HistoryRow) -> None:
    result = reconcile_snowflake_history(
        [call("W", "x", "SELECT 1")], history=history(bad)
    )
    assert result.missing and result.unexpected and not result.complete


def test_partial_or_invalid_scope_and_invalid_timestamp() -> None:
    tool = call("W", "x", "SELECT 1")
    snapshot = history(row("x", "SELECT 1"))
    for bad in [
        replace(snapshot, complete=False),
        replace(snapshot, start=at(1)),
        replace(snapshot, end=at(-1)),
        replace(snapshot, user=""),
        replace(snapshot, start=NOW.replace(tzinfo=None)),
    ]:
        result = reconcile_snowflake_history([tool], history=bad)
        assert not result.complete and result.coverage_issues
    for stamp in ["not a timestamp", NOW.replace(tzinfo=None).isoformat()]:
        tool["statements"][0]["started_at"] = stamp
        assert reconcile_snowflake_history([tool], history=snapshot).coverage_issues


@pytest.mark.parametrize(
    "setup",
    [
        replace(SETUP, execution_status="FAIL"),
        replace(SETUP, session_id=PLAIN),
        replace(SETUP, start_time=at(1)),
        replace(SETUP, role_name="COMP_ANALYST"),
        replace(SETUP, query_text="/* ok? */ USE ROLE FIELD_SALES"),
        replace(SETUP, query_text=USE_LAYER_READER + ";"),
        replace(SETUP, query_text=USE_LAYER_READER.lower()),
    ],
)
def test_setup_must_succeed_on_the_same_session_before_read(setup: HistoryRow) -> None:
    bad = history(setup, row("read", "SELECT 1", READER))
    result = reconcile_snowflake_history([call("S", "read", "SELECT 1")], history=bad)
    assert result.session_issues and not result.complete


def test_reconnect_needs_new_setup_and_cannot_borrow_other_roles_session() -> None:
    first = call("S", "first", METRIC)
    retry = call("S", "retry", METRIC, attempt="a2", seconds=60)
    retry["role"] = "COMP_ANALYST"
    new = replace(row("retry", BOUND_METRIC, PLAIN, 60), role_name="COMP_ANALYST")
    rows = (SETUP, row("first", BOUND_METRIC, READER), new)
    setup = replace(
        SETUP,
        session_id=PLAIN,
        role_name="COMP_ANALYST",
        start_time=at(59),
        query_id="open2",
    )
    assert reconcile_snowflake_history(
        [first, retry], history=history(*rows)
    ).session_issues
    assert reconcile_snowflake_history(
        [first, retry], history=history(*rows, setup)
    ).complete
    leaked = replace(new, session_id=READER)
    assert reconcile_snowflake_history(
        [first, retry], history=history(*rows[:2], leaked)
    ).session_issues
