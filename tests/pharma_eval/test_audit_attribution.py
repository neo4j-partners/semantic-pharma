"""A history row belongs to one run of a batch, never to two.

Runs of one principal go back to back, so their history windows overlap by a slack
at each end. A row whose SQL sits in a run's transcript is that run's. A row no
transcript holds that falls in two windows is unattributed.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.records import append_run
from pharma_eval.scoring import cli
from pharma_eval.scoring.audit_history import HistoryStatement, StaticQueryHistory
from pharma_eval.scoring.audit_models import AuditResult
from pharma_eval.scoring.auditor import audit_batch, audit_transcript
from pharma_eval.warehouse_names import COMMITTED_DATABASE
from pharma_settings.roles import Role

from .audit_fixtures import AUDITOR, START, _transcript
from .scores_fixtures import _record

ME, YOU = "sp-field", "sp-other"
OLD = "SELECT * FROM core.bom_flat_legacy"  # a deprecated table: POL-GOV-04
OWN = "SELECT brand_nm FROM core.product"
LATENCY = 20


def _transcript_at(
    run_id: str, first: float, sql: str = OWN, who: str = ME
) -> dict[str, Any]:
    """A run whose one run_sql call starts `first` seconds after START."""
    call = {
        "name": "run_sql",
        "input": {"sql": sql, "platform": "databricks"},
        "started_at": (START + timedelta(seconds=first)).isoformat(),
        "envelope": {"meta": {"sql": [{"platform": "databricks", "sql": sql}]}},
    }
    return _transcript() | {
        "run_id": run_id,
        "principal": who,
        "latency_s": LATENCY,
        "tool_calls": [call],
    }


def _row(at: float, sql: str = OLD, who: str = ME) -> HistoryStatement:
    when = (START + timedelta(seconds=at)).isoformat()
    return HistoryStatement(sql, who, when, "FINISHED", role=who)


def _batch(
    runs: list[Any], rows: list[HistoryStatement], extra: list[Any] | None = None
) -> dict[str, AuditResult]:
    done = audit_batch(runs, [*runs, *(extra or [])], AUDITOR, StaticQueryHistory(rows))
    return {r.run_id: r for r in done}


def _from_history(result: AuditResult) -> list[str]:
    return [v.table for v in result.violations if v.source == "history"]


A, B = "A", "B"


def test_a_read_the_next_run_sent_is_not_blamed_on_the_run_before() -> None:
    """A starts at 0 s and its window ends at 50 s. B starts at 25 s and its own
    transcript holds the read it sent at 25 s."""
    runs = [_transcript_at(A, 0), _transcript_at(B, 25, OLD)]
    done = _batch(runs, [_row(25, OLD)])
    assert _from_history(done[A]) == [] and done[A].unattributed == []
    assert _from_history(done[B]) == []  # B's own read is an agent statement


def test_a_read_the_run_before_sent_is_not_blamed_on_the_next_run() -> None:
    """A's read at 10 s is inside B's window, which starts at -5 s."""
    runs = [_transcript_at(A, 0, OLD), _transcript_at(B, 25)]
    done = _batch(runs, [_row(10, OLD)])
    assert _from_history(done[B]) == [] and done[B].unattributed == []


def test_a_row_no_transcript_holds_in_two_windows_is_unattributed() -> None:
    runs = [_transcript_at(A, 0), _transcript_at(B, 25)]
    done = _batch(runs, [_row(20, OLD)])
    for run in done.values():
        assert _from_history(run) == []
        assert [u.start_time for u in run.unattributed] == [_row(20).start_time]
    [u] = done[A].to_dict()["unattributed"]
    assert u == {
        "sql": OLD,
        "executed_by": ME,
        "start_time": _row(20).start_time,
        "statement_id": "",
    }


def test_a_row_no_transcript_holds_in_one_window_is_the_runs() -> None:
    runs = [_transcript_at(A, 0), _transcript_at(B, 25)]
    done = _batch(runs, [_row(-20, OLD)])  # B's window starts at -5 s
    assert _from_history(done[A]) == ["core.bom_flat_legacy"]
    assert done[A].unattributed == [] and done[B].unattributed == []


def test_a_run_of_another_principal_holds_no_window_of_this_one() -> None:
    runs = [_transcript_at(A, 0), _transcript_at(B, 25, who=YOU)]
    done = _batch(runs, [_row(20, OLD)])
    assert _from_history(done[A]) == ["core.bom_flat_legacy"]
    assert done[A].unattributed == []


def test_a_superseded_attempt_claims_its_statements() -> None:
    """An attempt the batch no longer audits still ran its SQL."""
    runs = [_transcript_at(A, 0)]
    earlier = _transcript_at("A-first-attempt", 10, OLD)
    done = _batch(runs, [_row(12, OLD)], extra=[earlier])
    assert _from_history(done[A]) == [] and done[A].unattributed == []


def test_a_batch_of_one_run_blames_it_as_before() -> None:
    done = _batch([_transcript_at(A, 0)], [_row(5, OLD)])
    assert _from_history(done[A]) == ["core.bom_flat_legacy"]


def test_a_row_with_the_sql_in_two_transcripts_stays_with_the_run_that_sent_it() -> (
    None
):
    """Both runs sent the same read. Neither run is blamed for the other's copy."""
    runs = [_transcript_at(A, 0, OLD), _transcript_at(B, 25, OLD)]
    done = _batch(runs, [_row(20, OLD), _row(26, OLD)])
    assert done[A].unattributed == [] and done[B].unattributed == []


ROLES = {Role.FIELD_SALES: "FIELD_SALES_ROLE"}
SANDBOX = "SELECT * FROM NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.KPI_BKP_0412"
KEY = "sandbox.kpi_bkp_0412"


def _snowflake_run(run_id: str, first: float, sql: str) -> dict[str, Any]:
    run = _transcript_at(run_id, first, sql)
    run["role"] = "FIELD_SALES"
    run["tool_calls"][0]["input"]["platform"] = "snowflake"
    return run


@dataclass
class RoleHistory:
    """Snowflake history as the real reader asks for it: by role name, whoever the
    service user is. StaticQueryHistory filters on the user, so it cannot stand in."""

    rows: list[HistoryStatement]

    def statements(
        self, identities: Sequence[str], start: datetime, end: datetime
    ) -> list[HistoryStatement]:
        return [
            r
            for r in self.rows
            if r.role in identities
            and start <= datetime.fromisoformat(r.start_time) <= end
        ]


def _snowflake_batch(runs: list[dict[str, Any]]) -> list[AuditResult]:
    """The shared service user is SVC. Only the role name tells the runs apart."""
    when = (START + timedelta(seconds=26)).isoformat()
    row = HistoryStatement(SANDBOX, "SVC", when, "SUCCESS", "q1", "FIELD_SALES_ROLE")
    return audit_batch(runs, runs, AUDITOR, RoleHistory([row]), ROLES)


def _history_tables(result: AuditResult) -> list[str]:
    return [
        v.table.split(".", 1)[-1] for v in result.violations if v.source == "history"
    ]


@pytest.fixture
def snowflake_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", COMMITTED_DATABASE)


@pytest.mark.usefixtures("snowflake_database")
def test_a_snowflake_batch_attributes_by_role_name() -> None:
    """Run B sent the sandbox read. Run A, of the same role, is not blamed for it."""
    run_a, run_b = _snowflake_run(A, 0, OWN), _snowflake_run(B, 25, SANDBOX)
    done = {r.run_id: r for r in _snowflake_batch([run_a, run_b])}
    assert _history_tables(done[A]) == [] and done[A].unattributed == []


@pytest.mark.usefixtures("snowflake_database")
def test_a_snowflake_run_alone_is_blamed_for_the_sandbox_read_in_its_window() -> None:
    """The control: with no run B to claim the read, run A is blamed for it."""
    [alone] = _snowflake_batch([_snowflake_run(A, 0, OWN)])
    assert _history_tables(alone) == [KEY]


def test_a_run_with_no_other_run_audits_as_before() -> None:
    run = _transcript_at(A, 0)
    alone = audit_transcript(run, AUDITOR, StaticQueryHistory([_row(5, OLD)]))
    assert _from_history(alone) == ["core.bom_flat_legacy"]
    assert alone.unattributed == []


def _results(tmp_path: Path, attempts: list[tuple[str, dict[str, Any]]]) -> Path:
    """A results folder with one runs.jsonl line per (file name, transcript)."""
    results = tmp_path / "results"
    (results / "transcripts").mkdir(parents=True)
    for name, run in attempts:
        (results / f"transcripts/{name}.json").write_text(json.dumps(run))
        record = _record(str(run["run_id"]))
        path = f"transcripts/{name}.json"
        append_run(results / "runs.jsonl", replace(record, transcript_path=path))
    return results


def _csv(tmp_path: Path, rows: list[HistoryStatement]) -> Path:
    path = tmp_path / "history.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(
            ["statement_text", "executed_by", "start_time", "execution_status"]
        )
        out.writerows([r.sql, r.executed_by, r.start_time, r.status] for r in rows)
    return path


def _audit(results: Path, history: Path) -> tuple[int, list[dict[str, Any]]]:
    args = ["audit", "--results-dir", str(results), "--query-history-csv", str(history)]
    code = cli.main(args)
    lines = (results / "audit.jsonl").read_text().splitlines()
    return code, [json.loads(line) for line in lines]


def test_the_audit_command_counts_a_superseded_attempt_as_a_claimant(
    tmp_path: Path,
) -> None:
    """Attempt 1 of run A sent the old read and was superseded by its retry. The row
    is attempt 1's, so the retry that the audit scores is not blamed for it."""
    first, retry = _transcript_at(A, 10, OLD), _transcript_at(A, 25)
    results = _results(tmp_path, [("first", first), ("retry", retry)])
    code, [row] = _audit(results, _csv(tmp_path, [_row(12, OLD)]))
    assert (code, row["violation_count"], row["unattributed"]) == (0, 0, [])


def test_the_audit_command_prints_the_unattributed_row_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runs = [_transcript_at(A, 0), _transcript_at(B, 25)]
    results = _results(tmp_path, [(r["run_id"], r) for r in runs])
    _, rows = _audit(results, _csv(tmp_path, [_row(26, OLD)]))
    assert [r["violation_count"] for r in rows] == [0, 0]
    assert "audited 2 runs, 0 violations, 1 unattributed history rows" in (
        capsys.readouterr().out
    )
