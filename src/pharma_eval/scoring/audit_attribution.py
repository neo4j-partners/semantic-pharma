"""Which run a query history row belongs to.

A history row is read by principal and time, so the window of one run can hold a row
a neighbouring run sent. A row whose SQL sits in another run's transcript is that
run's. A row no transcript holds that falls in the windows of two or more runs
belongs to none of them. It is reported as unattributed, never counted as a
violation of either run.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from pharma_eval.scoring.audit_evidence import calls_from_transcript, normal_sql
from pharma_eval.scoring.audit_history import HistoryStatement
from pharma_eval.warehouse.config import ConfigError
from pharma_settings.roles import Role

SLACK = timedelta(seconds=30)


def identities(
    transcript: dict[str, Any], snowflake_roles: Mapping[Role, str] | None
) -> list[str]:
    """The history identities of the run's principal. A Snowflake run is told apart
    by its role name alone, because the roles share one service user."""
    if snowflake_roles is not None:
        if (name := snowflake_roles.get(Role(str(transcript["role"])))) is None:
            raise ConfigError(f"no Snowflake role name for {transcript['role']}")
        return [name]
    principals = (transcript.get("principal_id"), transcript.get("principal"))
    return list(dict.fromkeys(str(n) for n in principals if n))


def window(transcript: dict[str, Any]) -> tuple[datetime, datetime] | None:
    """First call - 30 s to first call + latency_s + 30 s, None with no timed call.

    The run starts before its first call and lasts latency_s, so it ends by the
    first call plus latency_s. The last call plus latency_s would run a whole run
    past it, into the next run of the same principal or role."""
    calls = transcript.get("tool_calls", [])
    at = [datetime.fromisoformat(t) for c in calls if (t := c.get("started_at"))]
    if not at:
        return None
    latency = timedelta(seconds=float(transcript.get("latency_s") or 0))
    return min(at) - SLACK, min(at) + latency + SLACK


@dataclass(frozen=True)
class RunClaim:
    """What one run attempt can claim: its identities, window and normalized SQL."""

    ids: frozenset[str]
    start: datetime
    end: datetime
    known: frozenset[str]
    by_role: bool

    def holds(self, row: HistoryStatement) -> bool:
        """The row is in this run's window, under one of its identities."""
        who = row.role if self.by_role else row.executed_by
        return who in self.ids and (
            self.start <= datetime.fromisoformat(row.start_time) <= self.end
        )

    def owns(self, row: HistoryStatement) -> bool:
        return self.holds(row) and normal_sql(row.sql) in self.known


def claim_of(
    transcript: dict[str, Any], snowflake_roles: Mapping[Role, str] | None
) -> RunClaim | None:
    """The claim of a transcript. None when it has no timed call, which has no
    window and so no history."""
    if (span := window(transcript)) is None:
        return None
    sql = (
        normal_sql(s.sql)
        for c in calls_from_transcript(transcript)
        for s in c.statements
    )
    ids = frozenset(identities(transcript, snowflake_roles))
    return RunClaim(ids, *span, frozenset(sql), snowflake_roles is not None)


@dataclass(frozen=True)
class Attribution:
    """The history rows of one run, and the rows no run can be blamed for."""

    own: list[HistoryStatement]
    unattributed: list[HistoryStatement]


def attribute(
    rows: Sequence[HistoryStatement], own: RunClaim, others: Sequence[RunClaim]
) -> Attribution:
    """Split the rows in own's window. A row own's transcript holds stays. A row
    another run's transcript holds goes to that run. A row only another window
    holds is unattributed. The rest are own's."""
    mine: list[HistoryStatement] = []
    lost: list[HistoryStatement] = []
    for row in rows:
        if own.owns(row):
            mine.append(row)
        elif any(o.owns(row) for o in others):
            continue
        elif any(o.holds(row) for o in others):
            lost.append(row)
        else:
            mine.append(row)
    return Attribution(mine, lost)
