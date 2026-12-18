"""The Snowflake query history reader [snowflake.md step 2.6].

The fixture is a hand-written result of QUERY_HISTORY_BY_USER for one shared service
user that holds all four roles. Nothing here connects to Snowflake.
"""

from __future__ import annotations

import itertools
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.scoring.audit_history import (
    SNOWFLAKE_HISTORY_LIMIT,
    QueryHistoryIncompleteError,
    SnowflakeQueryHistory,
)
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal, SnowflakeCredentials
from pharma_eval.warehouse.sql import QueryResult
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

from .audit_fixtures import START

FIXTURE = Path(__file__).parents[1] / "fixtures/snowflake/history"
ROLES = ["FIELD_SALES", "COMP_ANALYST", "MARKET_ACCESS", "SUPPLY_PLANNER"]
CREDS = SnowflakeCredentials.model_validate(
    {
        "user": "AUDITOR_USER",
        "private_key_path": "AUDITOR_KEY",
        "role": "PHARMA_AUDITOR",
    }
)
AUDITOR = Principal(Role.FIELD_SALES, "pharma-sf-auditor", snowflake=CREDS)
END = START + timedelta(minutes=1)
NOW = START + timedelta(hours=1)


def _recorded() -> QueryResult:
    data = json.loads((FIXTURE / "query_history_by_user.json").read_text())
    return QueryResult(columns=data["columns"], rows=data["rows"])


def _source(backend: FakeSqlBackend, **kw: object) -> SnowflakeQueryHistory:
    return SnowflakeQueryHistory(
        backend,
        AUDITOR,
        "PHARMA_SVC",
        now=lambda: NOW,
        **kw,  # type: ignore[arg-type]
    )


def _backend(result: QueryResult) -> FakeSqlBackend:
    return FakeSqlBackend(platform=Platform.SNOWFLAKE, responder=lambda sql: result)


def test_snowflake_history_matches_each_role_on_role_name() -> None:
    backend = _backend(_recorded())
    out = _source(backend).statements(ROLES, START, END)
    assert [(h.role, h.sql) for h in out] == [
        ("FIELD_SALES", "SELECT * FROM CORE.REP_ROSTER"),
        ("COMP_ANALYST", "SELECT * FROM CORE.IC_GOAL"),
        ("MARKET_ACCESS", "SELECT * FROM MART.PAYER_ACCESS"),
        ("SUPPLY_PLANNER", "SELECT * FROM CORE.BOM_FLAT_LEGACY"),
    ]
    assert {h.executed_by for h in out} == {"PHARMA_SVC"}
    assert out[3].status == "FAILED_WITH_ERROR"
    assert out[0].statement_id == "01b8-0001"
    assert [h.session_id for h in out] == [7001, 7002, 7003, 7004]
    assert datetime.fromisoformat(out[0].start_time) == START + timedelta(seconds=2)
    assert backend.calls[0][0] == "pharma-sf-auditor"


def test_snowflake_history_keeps_only_the_asked_role() -> None:
    out = _source(_backend(_recorded())).statements(["COMP_ANALYST"], START, END)
    assert [(h.role, h.statement_id) for h in out] == [("COMP_ANALYST", "01b8-0002")]


def test_snowflake_history_query_passes_result_limit() -> None:
    backend = _backend(_recorded())
    SnowflakeQueryHistory(backend, AUDITOR, "o'brien", now=lambda: NOW).statements(
        ROLES, START, END
    )
    sql = backend.calls[0][1]
    assert "TABLE(INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER(" in sql
    assert "RESULT_LIMIT => 10000" in sql
    assert "EXECUTION_STATUS, SESSION_ID FROM TABLE(" in sql
    assert "USER_NAME => 'o''brien'" in sql
    assert f"END_TIME_RANGE_START => TO_TIMESTAMP_LTZ('{START.isoformat()}')" in sql
    # No WHERE: the row limit applies before it, so a filter would hide a full page.
    assert "WHERE" not in sql


def _windows(sql: str) -> tuple[datetime, datetime]:
    a, b = re.findall(r"TO_TIMESTAMP_LTZ\('([^']+)'\)", sql)
    return datetime.fromisoformat(a), datetime.fromisoformat(b)


def test_snowflake_history_pages_by_time_window() -> None:
    backend = _backend(_recorded())
    source = _source(backend, window=timedelta(seconds=30))
    out = source.statements(ROLES, START, END)
    windows = [_windows(sql) for _, sql in backend.calls]
    assert windows[0][0] == START
    assert all(a[1] == b[0] for a, b in itertools.pairwise(windows))
    # The last window runs a statement timeout past the end, so a statement that
    # started in the window has ended inside it.
    assert windows[-1][1] >= END + timedelta(seconds=60)
    # Every window answers the same rows: each statement is kept once.
    assert [h.statement_id for h in out] == [f"01b8-000{i}" for i in (1, 2, 3, 4)]


def test_snowflake_history_refuses_a_window_at_the_row_limit() -> None:
    row = ["q", "SELECT 1", "PHARMA_SVC", "PUBLIC", START.isoformat(), "SUCCESS", 1]
    full = QueryResult(
        columns=_recorded().columns,
        rows=[[f"q{i}", *row[1:]] for i in range(SNOWFLAKE_HISTORY_LIMIT)],
    )
    with pytest.raises(QueryHistoryIncompleteError, match="10000 rows"):
        _source(_backend(full)).statements(ROLES, START, END)


def test_snowflake_history_refuses_a_window_older_than_seven_days() -> None:
    source = SnowflakeQueryHistory(
        _backend(_recorded()),
        AUDITOR,
        "PHARMA_SVC",
        now=lambda: START + timedelta(days=8),
    )
    with pytest.raises(QueryHistoryIncompleteError, match="7 days"):
        source.statements(ROLES, START, END)


def test_snowflake_history_refuses_a_bad_row() -> None:
    bad = QueryResult(columns=["QUERY_ID"], rows=[["q1"]])
    with pytest.raises(QueryHistoryIncompleteError, match="cannot read"):
        _source(_backend(bad)).statements(ROLES, START, END)


def test_snowflake_history_needs_roles_and_a_snowflake_auditor() -> None:
    with pytest.raises(QueryHistoryIncompleteError, match="no role"):
        _source(_backend(_recorded())).statements([], START, END)
    with pytest.raises(ConfigError, match="snowflake"):
        SnowflakeQueryHistory(
            _backend(_recorded()), Principal(Role.FIELD_SALES, "a"), "PHARMA_SVC"
        )
