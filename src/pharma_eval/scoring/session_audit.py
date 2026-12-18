"""Arm S's sessions hold the semantic layer, so no other arm may run in one
[snowflake.md step 5.2b].

The history gives each statement its session. A session that ran USE_LAYER_READER
holds the layer for its whole life, and a cached connection runs it once and serves
many runs and retries. So this reads the history over every attempt of the folder at
once, not one run's window. It takes no other USE statement. When an arm S statement
ran and no session in the history ran the USE, it saw too little to pass.

A statement belongs to an arm when that arm's transcript holds its text for the same
role at the same time. Arm S's statements are matched first, one transcript
statement to one history row. A statement left over that another arm sent means the
two shared a connection.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from pharma_eval.records import SNOWFLAKE_LAYER_ARMS, Arm
from pharma_eval.scoring.audit_evidence import calls_from_transcript, normal_sql
from pharma_eval.scoring.audit_history import HistoryStatement, QueryHistorySource
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.sql_guard import strip_sql
from pharma_eval.warehouse_names import USE_LAYER_READER
from pharma_semantic.shared.tool_contract import TIMEOUT_S, Platform
from pharma_settings.roles import Role

_SLACK = timedelta(seconds=30)
# A tool call's statement can start this long after the call did.
_LATE = timedelta(seconds=TIMEOUT_S) + _SLACK


@dataclass(frozen=True)
class _Sent:
    """A Snowflake statement a transcript says a run sent."""

    run_id: str
    arm: Arm
    role: str
    sql: str
    at: datetime
    ran: bool  # it has no error

    def explains(self, row: HistoryStatement) -> bool:
        started = datetime.fromisoformat(row.start_time)
        same = (self.role, self.sql) == (row.role, normal_sql(row.sql))
        return same and self.at - _SLACK <= started <= self.at + _LATE


def _sent(transcript: dict[str, Any], role: str) -> Iterator[_Sent]:
    run_id, arm = str(transcript["run_id"]), Arm(transcript["agent"])
    calls = transcript.get("tool_calls", [])
    for raw, call in zip(calls, calls_from_transcript(transcript), strict=True):
        if not (started := raw.get("started_at")):
            continue
        at = datetime.fromisoformat(started)
        for statement in call.statements:
            platform = statement.platform or call.platform
            if platform in (None, Platform.SNOWFLAKE.value):
                sql, ran = normal_sql(statement.sql), statement.error is None
                yield _Sent(run_id, arm, role, sql, at, ran)


def _refuse_other_use(rows: Sequence[HistoryStatement]) -> None:
    for row in rows:
        first = [w.upper() for w in strip_sql(row.sql).split()[:1]]
        if first == ["USE"] and row.sql != USE_LAYER_READER:
            raise ConfigError(
                f"session {row.session_id} of role {row.role} ran {row.sql!r}; "
                f"the only USE the audit takes is {USE_LAYER_READER!r}"
            )


def _require_layer_session(own: Sequence[_Sent]) -> None:
    if ran := next((s for s in own if s.ran), None):
        raise ConfigError(
            f"arm {ran.arm.value}, run {ran.run_id} holds a statement that ran, but "
            f"no session in the query history ran {USE_LAYER_READER!r}. The history "
            "is incomplete, or the arm ran without the layer reader."
        )


def check_sessions(
    transcripts: Sequence[dict[str, Any]],
    history: QueryHistorySource,
    snowflake_roles: Mapping[Role, str],
) -> None:
    """Raise ConfigError when a session that turned the layer reader on also ran
    another arm's statement, when any session ran another USE, or when arm S ran a
    statement and no session turned the reader on. transcripts holds every attempt."""
    sent = [s for t in transcripts for s in _sent(t, snowflake_roles[Role(t["role"])])]
    if not sent:
        return
    start, end = min(s.at for s in sent) - _SLACK, max(s.at for s in sent) + _LATE
    rows = history.statements(list(snowflake_roles.values()), start, end)
    _refuse_other_use(rows)
    layer = {r.session_id for r in rows if r.sql == USE_LAYER_READER}
    own = sorted((s for s in sent if s.arm in SNOWFLAKE_LAYER_ARMS), key=lambda s: s.at)
    others = [s for s in sent if s.arm not in SNOWFLAKE_LAYER_ARMS]
    if not layer:
        _require_layer_session(own)
    for row in sorted(rows, key=lambda r: datetime.fromisoformat(r.start_time)):
        if row.session_id not in layer or row.sql == USE_LAYER_READER:
            continue
        if (mine := next((s for s in own if s.explains(row)), None)) is not None:
            own.remove(mine)
        elif other := next((s for s in others if s.explains(row)), None):
            raise ConfigError(
                f"session {row.session_id} of role {row.role} holds the layer reader "
                f"and also ran a statement of arm {other.arm.value}, run "
                f"{other.run_id}. No other arm may share arm S's connection."
            )
