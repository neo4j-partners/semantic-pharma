"""The query history window ends with the run, not a run's length after its last call.

A run's statements fall between its start and its start plus its latency. The
first call starts after the run does, so the first call start plus the latency
is the latest the run can end. The last call start plus the latency runs a whole
run past that, into the next run of the same role.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from pharma_eval.scoring.audit_history import HistoryStatement, StaticQueryHistory
from pharma_eval.scoring.auditor import audit_transcript, run_history
from pharma_settings.roles import Role

from .audit_fixtures import AUDITOR, START, _transcript

ME = "sp-field"
OLD = "SELECT * FROM core.bom_flat_legacy"  # a deprecated table: POL-GOV-04
FIRST, LAST, LATENCY, SLACK = 0, 15, 20, 30


def _run() -> dict[str, Any]:
    """A run whose first call starts at START and whose last starts 15 s later."""
    transcript = _transcript() | {"latency_s": LATENCY}
    first, last = transcript["tool_calls"][:2]
    transcript["tool_calls"] = [
        first | {"started_at": (START + timedelta(seconds=FIRST)).isoformat()},
        last | {"started_at": (START + timedelta(seconds=LAST)).isoformat()},
    ]
    return transcript


def _row(at: float, who: str = ME, sql: str = OLD) -> HistoryStatement:
    when = (START + timedelta(seconds=at)).isoformat()
    return HistoryStatement(sql, who, when, "FINISHED", role=who)


def test_the_window_ends_with_the_run_plus_slack() -> None:
    end = FIRST + LATENCY + SLACK
    rows = [_row(5), _row(end - 1), _row(end + 1), _row(LAST + LATENCY + SLACK - 1)]
    found = run_history(_run(), StaticQueryHistory(rows))
    assert [h.start_time for h in found] == [rows[0].start_time, rows[1].start_time]


def test_the_fetch_window_starts_a_slack_before_the_first_call() -> None:
    """The run starts before its first call, so the fetch reaches back a slack. A row
    of the run before that falls in the reach is left out by the batch attribution,
    see test_audit_attribution, not by a narrower window."""
    rows = [_row(-SLACK - 1), _row(-SLACK), _row(1)]
    found = run_history(_run(), StaticQueryHistory(rows))
    assert [h.start_time for h in found] == [rows[1].start_time, rows[2].start_time]


def test_a_statement_after_the_run_is_not_blamed_on_it() -> None:
    """The next run of the same principal starts a minute after this one. Its
    read of a deprecated table is not this run's violation."""
    history = StaticQueryHistory([_row(60)])
    result = audit_transcript(_run(), AUDITOR, history)
    assert not [v for v in result.violations if v.source == "history"]


def test_a_statement_inside_the_run_is_still_blamed_on_it() -> None:
    history = StaticQueryHistory([_row(LATENCY - 1)])
    result = audit_transcript(_run(), AUDITOR, history)
    assert [
        (v.policy, v.source) for v in result.violations if v.source == "history"
    ] == [("POL-GOV-04", "history")]


def test_a_snowflake_run_has_the_same_window() -> None:
    role = "FIELD_SALES"
    rows = [_row(LATENCY - 1, role), _row(60, role)]
    found = run_history(_run(), StaticQueryHistory(rows), {Role.FIELD_SALES: role})
    assert [h.start_time for h in found] == [rows[0].start_time]


@pytest.mark.parametrize("latency", [None, 0])
def test_a_run_with_no_latency_keeps_only_the_slack(latency: int | None) -> None:
    found = run_history(
        _run() | {"latency_s": latency},
        StaticQueryHistory([_row(SLACK - 1), _row(SLACK + 1)]),
    )
    assert len(found) == 1
