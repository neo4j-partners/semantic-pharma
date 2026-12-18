"""Arm S's sessions hold the semantic layer, so the audit checks that no other arm
ran in one [snowflake.md step 5.2b].

The transcripts and history rows are hand-written and UNTESTED. Nothing here
connects to Snowflake.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from pharma_eval.agent.arm_adapters import GuardedExecutor
from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.scoring.audit_history import HistoryStatement, StaticQueryHistory
from pharma_eval.scoring.auditor import Auditor, audit_transcript
from pharma_eval.scoring.session_audit import check_sessions
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlExecutionError
from pharma_eval.warehouse.sql_guard import ReadOnlyViolationError, check_read_only
from pharma_eval.warehouse_names import COMMITTED_DATABASE, USE_LAYER_READER
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

from .audit_fixtures import START

ROLES = {role: role.value for role in Role}
ME = Role.FIELD_SALES.value
LAYER_SQL = "SELECT * FROM core.rep_roster"
OTHER_SQL = "SELECT * FROM core.product"


def _at(seconds: float) -> str:
    return (START + timedelta(seconds=seconds)).isoformat()


def _run(
    run_id: str, arm: str, at: float, *sql: str, error: str | None = None
) -> dict[str, Any]:
    done: dict[str, Any] = {"rows_returned": 1} if error is None else {"error": error}
    entries = [{"platform": "snowflake", "sql": s} | done for s in sql]
    call = {"name": "run_sql", "input": {"platform": "snowflake", "sql": sql[0]}}
    call |= {"started_at": _at(at), "envelope": {"meta": {"sql": entries}}}
    return {
        "run_id": run_id,
        "agent": arm,
        "role": ME,
        "latency_s": 20,
        "tool_calls": [call],
    }


def _row(sql: str, session: int, at: float) -> HistoryStatement:
    return HistoryStatement(sql, ME, _at(at), "SUCCESS", role=ME, session_id=session)


def _check(rows: list[HistoryStatement], *runs: dict[str, Any]) -> None:
    check_sessions(runs, StaticQueryHistory(rows), ROLES)


# Arm S runs first and turns the reader on. A W run an hour later is far outside
# the S run's window, so only a check over the whole folder can see the sharing.
S_RUN = _run("B_S_1", "S", 0, LAYER_SQL)
W_RUN = _run("B_W_1", "W", 3600, OTHER_SQL)
S_ROWS = [_row(USE_LAYER_READER, 1, 1), _row(LAYER_SQL, 1, 2)]


def test_arms_on_their_own_sessions_pass() -> None:
    _check([*S_ROWS, _row(OTHER_SQL, 2, 3601)], S_RUN, W_RUN)


def test_another_arm_on_a_layer_session_fails_however_long_after_the_use() -> None:
    with pytest.raises(ConfigError, match=r"session 1 .* arm W, run B_W_1"):
        _check([*S_ROWS, _row(OTHER_SQL, 1, 3601)], S_RUN, W_RUN)


@pytest.mark.parametrize("arm", ["K", "N"])
def test_every_other_arm_is_checked(arm: str) -> None:
    other = _run(f"B_{arm}_1", arm, 60, OTHER_SQL)
    with pytest.raises(ConfigError, match=f"arm {arm}"):
        _check([*S_ROWS, _row(OTHER_SQL, 1, 61)], S_RUN, other)


def test_the_same_sql_from_both_arms_at_once_passes_on_two_sessions() -> None:
    w = _run("B_W_1", "W", 0, LAYER_SQL)
    _check([*S_ROWS, _row(LAYER_SQL, 2, 2)], S_RUN, w)


def test_the_same_sql_from_both_arms_fails_on_one_session() -> None:
    w = _run("B_W_1", "W", 5, LAYER_SQL)
    with pytest.raises(ConfigError, match="arm W"):
        _check([*S_ROWS, _row(LAYER_SQL, 1, 6)], S_RUN, w)


@pytest.mark.parametrize(
    "rows",
    [[], [_row(LAYER_SQL, 1, 2), _row(OTHER_SQL, 1, 3601)]],
    ids=["empty history", "history without the USE"],
)
def test_an_arm_s_statement_that_ran_needs_a_layer_session(
    rows: list[HistoryStatement],
) -> None:
    with pytest.raises(ConfigError, match=r"run B_S_1 .* no session .* ran"):
        _check(rows, S_RUN, W_RUN)


def test_a_folder_with_no_arm_s_statement_that_ran_needs_no_layer_session() -> None:
    failed = _run("B_S_1", "S", 0, LAYER_SQL, error="could not connect")
    _check([], failed, W_RUN)


def test_a_statement_no_transcript_holds_is_not_another_arms() -> None:
    _check([*S_ROWS, _row("SELECT 1 FROM x WHERE a = ?", 1, 3)], S_RUN, W_RUN)


@pytest.mark.parametrize(
    "sql",
    [
        "USE SECONDARY ROLES ALL",
        "use secondary roles pharma_layer_reader",
        f"{USE_LAYER_READER};",
        "USE ROLE PHARMA_LAYER_READER",
        "/* x */ USE SECONDARY ROLES ALL",
    ],
)
def test_the_audit_takes_no_other_use_statement(sql: str) -> None:
    with pytest.raises(ConfigError, match="the only USE"):
        _check([*S_ROWS, _row(sql, 2, 3601)], S_RUN, W_RUN)


def test_the_accepted_use_in_a_run_window_is_kept_and_is_no_violation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", COMMITTED_DATABASE)
    history = StaticQueryHistory([_row(USE_LAYER_READER, 1, 3601)])
    result = audit_transcript(W_RUN, Auditor(), history, ROLES)
    assert result.checks == 2
    assert (result.violations, result.flags) == ([], [])


def test_the_guard_refuses_a_models_own_use() -> None:
    with pytest.raises(ReadOnlyViolationError):
        check_read_only(USE_LAYER_READER)
    backend = FakeSqlBackend(platform=Platform.SNOWFLAKE)
    principal = Principal(Role.FIELD_SALES, "a")
    with pytest.raises(SqlExecutionError):
        GuardedExecutor(backend).execute(USE_LAYER_READER, principal, 10, 10)
    assert backend.calls == []
