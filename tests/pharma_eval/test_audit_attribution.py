"""A history row belongs to one run of a batch, never to two.

Runs of one principal go back to back, so their history windows overlap by a slack
at each end. A row whose SQL sits in a run's transcript is that run's. A row no
transcript holds that falls in two windows is unattributed.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pharma_eval.records import Role
from pharma_eval.scoring.audit_history import HistoryStatement, StaticQueryHistory
from pharma_eval.scoring.audit_models import AuditResult
from pharma_eval.scoring.auditor import audit_batch, audit_transcript

from .audit_fixtures import AUDITOR, START, _transcript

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


def test_a_snowflake_batch_attributes_by_role_name() -> None:
    runs = [_transcript_at(A, 0), _transcript_at(B, 25, OLD)]
    for run in runs:
        run |= {"role": "FIELD_SALES"}
    row = HistoryStatement(
        OLD,
        "SVC",
        (START + timedelta(seconds=25)).isoformat(),
        "FINISHED",
        role="FIELD_SALES_ROLE",
    )
    done = audit_batch(runs, runs, AUDITOR, StaticQueryHistory([row]), ROLES)
    assert done[0].violations == [] or all(
        v.source != "history" for v in done[0].violations
    )
    assert done[0].unattributed == []


def test_a_run_with_no_other_run_audits_as_before() -> None:
    run = _transcript_at(A, 0)
    alone = audit_transcript(run, AUDITOR, StaticQueryHistory([_row(5, OLD)]))
    assert _from_history(alone) == ["core.bom_flat_legacy"]
    assert alone.unattributed == []
