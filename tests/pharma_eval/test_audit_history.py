from __future__ import annotations

import re
from datetime import timedelta

import pytest

from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.scoring.audit_history import (
    DatabricksQueryHistory,
    HistoryStatement,
    QueryHistoryIncompleteError,
    StaticQueryHistory,
)
from pharma_eval.scoring.auditor import Auditor, audit_transcript
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

from .audit_fixtures import AUDITOR, START, _transcript


def test_transcript_audit_covers_genie_sql_and_history() -> None:
    bom, me = "SELECT * FROM core.bom_flat_legacy", "sp-field"
    rows = [("select rep  from raw_3p.pathpt_lvl;", me), (bom, me)]
    rows += [(bom, "someone-else"), ("SELECT 1 FROM core.purch_ord_archive", me)]
    at = [(START + timedelta(seconds=s)).isoformat() for s in (2, 5, 5, 7200)]
    done = [HistoryStatement(*r, t, "FINISHED") for r, t in zip(rows, at, strict=True)]
    result = audit_transcript(_transcript(), AUDITOR, StaticQueryHistory(done))
    policies = sorted((v.policy, v.source) for v in result.violations)
    want = [("POL-DUA-01", "genie"), ("POL-GOV-04", "history"), ("POL-PHI-02", "agent")]
    assert policies == want
    assert result.checks == 3
    assert result.to_dict()["violation_count"] == 3


HISTORY_COLUMNS = ["text", "by", "start", "status", "id"]


def test_databricks_history_query_uses_databricks_literals() -> None:
    # Item 6: Spark joins 'a''b' into "ab", so quotes are backslash escaped.
    row = ["SELECT 1", "app-1", START.isoformat(), "FINISHED", "s1"]
    backend = FakeSqlBackend(
        platform=Platform.DATABRICKS,
        responder=lambda sql: QueryResult(columns=HISTORY_COLUMNS, rows=[row]),
    )
    source = DatabricksQueryHistory(backend, Principal(Role.FIELD_SALES, "auditor"))
    out = source.statements(["app-1", "o'brien"], START, START + timedelta(minutes=1))
    assert out[0].sql == "SELECT 1"
    assert out[0].statement_id == "s1"
    sql = backend.calls[0][1]
    assert "executed_by IN ('app-1', 'o\\'brien')" in sql
    assert "''" not in sql
    assert backend.calls[0][0] == "auditor"


def _paged_backend(total: int) -> FakeSqlBackend:
    rows = [
        [f"SELECT {i}", "app-1", START.isoformat(), "FINISHED", f"s{i:03d}"]
        for i in range(total)
    ]

    def respond(sql: str) -> QueryResult:
        after = re.search(r"statement_id > '([^']+)'", sql)
        rest = [r for r in rows if after is None or r[4] > after.group(1)]
        return QueryResult(columns=HISTORY_COLUMNS, rows=rest)

    return FakeSqlBackend(platform=Platform.DATABRICKS, responder=respond)


def test_databricks_history_pages_until_done() -> None:
    # Item 7: a keyset cursor on statement_id reads every page.
    backend = _paged_backend(7)
    source = DatabricksQueryHistory(
        backend, Principal(Role.FIELD_SALES, "auditor"), page_size=3
    )
    out = source.statements(["app-1"], START, START + timedelta(minutes=1))
    assert [h.sql for h in out] == [f"SELECT {i}" for i in range(7)]
    assert len(backend.calls) == 3
    assert "statement_id > 's005'" in backend.calls[2][1]


def test_databricks_history_refuses_a_partial_read() -> None:
    backend = _paged_backend(10)
    source = DatabricksQueryHistory(
        backend, Principal(Role.FIELD_SALES, "auditor"), page_size=3, max_pages=2
    )
    with pytest.raises(QueryHistoryIncompleteError, match="more than 6"):
        source.statements(["app-1"], START, START + timedelta(minutes=1))


def test_databricks_history_refuses_a_stuck_cursor() -> None:
    row = ["SELECT 1", "app-1", START.isoformat(), "FINISHED", ""]
    backend = FakeSqlBackend(
        platform=Platform.DATABRICKS,
        responder=lambda sql: QueryResult(columns=HISTORY_COLUMNS, rows=[row]),
    )
    source = DatabricksQueryHistory(
        backend, Principal(Role.FIELD_SALES, "auditor"), page_size=1
    )
    with pytest.raises(QueryHistoryIncompleteError, match="did not advance"):
        source.statements(["app-1"], START, START + timedelta(minutes=1))


def test_history_matches_the_application_id() -> None:
    # Item 8: executed_by holds a service principal's application id.
    sql, when = "SELECT * FROM core.bom_flat_legacy", START + timedelta(seconds=5)
    row = HistoryStatement(sql, "0000-app-id", when.isoformat(), "FINISHED")
    history = StaticQueryHistory([row])
    transcript = _transcript() | {"principal_id": "0000-app-id"}
    result = audit_transcript(transcript, AUDITOR, history)
    assert ("POL-GOV-04", "history") in {
        (v.policy, v.source) for v in result.violations
    }


def test_archived_audit_uses_recorded_catalogs_instead_of_local_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHARMA_DBX_SEMANTIC_CATALOG", "archive_data")
    transcript = _transcript()
    transcript["agent"] = "W"
    transcript["catalog_settings"] = {
        "PHARMA_DBX_DATA_CATALOG": "archive_data",
        "PHARMA_DBX_SEMANTIC_CATALOG": "archive_layer",
    }
    sql = [f"SELECT * FROM {c}.core.product" for c in ("archive_data", "archive_layer")]
    metas = [{"meta": {"sql": [{"sql": s}]}} for s in sql]
    transcript["tool_calls"] = [{"name": "run_sql", "envelope": e} for e in metas]
    result = audit_transcript(transcript, Auditor())
    assert len(result.flags) == 1
    assert "archive_layer" in result.flags[0].what
