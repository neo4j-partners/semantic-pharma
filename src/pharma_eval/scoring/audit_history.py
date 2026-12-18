"""Query history sources for the governance audit."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_semantic.databricks.common import sql_str
from pharma_semantic.shared.tool_contract import ROW_LIMIT, TIMEOUT_S


@dataclass(frozen=True)
class HistoryStatement:
    """One row of ``system.query.history`` as the auditor needs it. role is the
    Snowflake ROLE_NAME and session_id its SESSION_ID. Both are None on
    Databricks, whose history the audit reads without them."""

    sql: str
    executed_by: str
    start_time: str
    status: str
    statement_id: str = ""
    role: str | None = None
    session_id: int | None = None


class QueryHistorySource(Protocol):
    def statements(
        self, identities: Sequence[str], start: datetime, end: datetime
    ) -> list[HistoryStatement]:
        """Statements any of identities ran in the window. For a service principal,
        executed_by holds its application id."""
        ...


@dataclass
class StaticQueryHistory:
    """An in-memory history, for tests and for replaying an exported history."""

    rows: list[HistoryStatement] = field(default_factory=list)

    def statements(
        self, identities: Sequence[str], start: datetime, end: datetime
    ) -> list[HistoryStatement]:
        mine = [r for r in self.rows if r.executed_by in identities]
        return [r for r in mine if start <= datetime.fromisoformat(r.start_time) <= end]


class QueryHistoryIncompleteError(RuntimeError):
    """The query history could not be read in full, so an audit would undercount."""


@dataclass
class DatabricksQueryHistory:
    """Reads ``system.query.history`` as an auditing principal, paging on statement_id
    with a keyset cursor. It raises rather than return a partial history."""

    backend: SqlBackend
    auditor: Principal
    page_size: int = ROW_LIMIT * 10
    max_pages: int = 50

    def query(
        self,
        identities: Sequence[str],
        start: datetime,
        end: datetime,
        after: str | None = None,
    ) -> str:
        who = ", ".join(sql_str(i) for i in identities)
        cursor = f"AND statement_id > {sql_str(after)} " if after is not None else ""
        return (
            "SELECT statement_text, executed_by, start_time, execution_status, "
            "statement_id FROM system.query.history "
            f"WHERE executed_by IN ({who}) "
            f"AND start_time >= CAST({sql_str(start.isoformat())} AS TIMESTAMP) "
            f"AND start_time <= CAST({sql_str(end.isoformat())} AS TIMESTAMP) "
            f"{cursor}ORDER BY statement_id LIMIT {self.page_size}"
        )

    def statements(
        self, identities: Sequence[str], start: datetime, end: datetime
    ) -> list[HistoryStatement]:
        if not identities:
            raise QueryHistoryIncompleteError("no principal identity to look up")
        out: list[HistoryStatement] = []
        after: str | None = None
        for _ in range(self.max_pages):
            query = self.query(identities, start, end, after)
            page = self.backend.execute(query, self.auditor, self.page_size, TIMEOUT_S)
            rows = []
            for r in page.rows:
                when = r[2].isoformat() if isinstance(r[2], datetime) else str(r[2])
                sql, who, status, sid = str(r[0]), str(r[1]), str(r[3]), str(r[4] or "")
                rows.append(HistoryStatement(sql, who, when, status, sid))
            out.extend(rows)
            if len(rows) < self.page_size and not page.truncated:
                return sorted(out, key=lambda h: (h.start_time, h.statement_id))
            last = rows[-1].statement_id
            if not last or (after is not None and last <= after):
                raise QueryHistoryIncompleteError(
                    "query history paging did not advance past statement "
                    f"{after or '(start)'}"
                )
            after = last
        raise QueryHistoryIncompleteError(
            f"query history has more than {self.max_pages * self.page_size} "
            "statements in the window"
        )


# QUERY_HISTORY_BY_USER returns at most this many rows per call, and only when the
# call passes RESULT_LIMIT. Its default is 100.
SNOWFLAKE_HISTORY_LIMIT = 10_000
SNOWFLAKE_HISTORY_DAYS = 7


def _snowflake_str(value: str) -> str:
    """A Snowflake string literal. Backslash is an escape there, so it is doubled."""
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


class _SnowflakeHistoryRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    query_id: str
    query_text: str
    user_name: str
    role_name: str
    start_time: AwareDatetime
    execution_status: str
    session_id: int


@dataclass
class SnowflakeQueryHistory:
    """Reads ``INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER`` for the shared service
    user as the auditor, one end-time window per call. The function has no
    statement id to page on and covers only the last 7 days. identities are role
    names, matched on ROLE_NAME. It raises rather than return a partial history."""

    backend: SqlBackend
    auditor: Principal
    user: str
    window: timedelta = timedelta(hours=1)
    max_windows: int = 200
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if self.auditor.snowflake is None:
            raise ConfigError(
                f"auditor {self.auditor.name} has no snowflake sign-in block"
            )

    def query(self, start: datetime, end: datetime) -> str:
        since, until = (_snowflake_str(t.isoformat()) for t in (start, end))
        # No WHERE: RESULT_LIMIT applies inside the function, so a filter here
        # would hide a window that hit the limit.
        return (
            "SELECT QUERY_ID, QUERY_TEXT, USER_NAME, ROLE_NAME, START_TIME, "
            "EXECUTION_STATUS, SESSION_ID "
            "FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER("
            f"USER_NAME => {_snowflake_str(self.user)}, "
            f"END_TIME_RANGE_START => TO_TIMESTAMP_LTZ({since}), "
            f"END_TIME_RANGE_END => TO_TIMESTAMP_LTZ({until}), "
            f"RESULT_LIMIT => {SNOWFLAKE_HISTORY_LIMIT}))"
        )

    def _window(self, start: datetime, end: datetime) -> list[_SnowflakeHistoryRow]:
        query = self.query(start, end)
        page = self.backend.execute(
            query, self.auditor, SNOWFLAKE_HISTORY_LIMIT, TIMEOUT_S
        )
        if len(page.rows) >= SNOWFLAKE_HISTORY_LIMIT or page.truncated:
            raise QueryHistoryIncompleteError(
                f"query history from {start.isoformat()} to {end.isoformat()} "
                f"returned {SNOWFLAKE_HISTORY_LIMIT} rows, the per-call limit. "
                "Use a shorter window."
            )
        names = [c.lower() for c in page.columns]
        try:
            return [
                _SnowflakeHistoryRow.model_validate(dict(zip(names, r, strict=True)))
                for r in page.rows
            ]
        except (ValidationError, ValueError) as exc:
            raise QueryHistoryIncompleteError(
                f"cannot read a query history row: {exc}"
            ) from exc

    def statements(
        self, identities: Sequence[str], start: datetime, end: datetime
    ) -> list[HistoryStatement]:
        if not identities:
            raise QueryHistoryIncompleteError("no role name to look up")
        if start < self.now() - timedelta(days=SNOWFLAKE_HISTORY_DAYS):
            raise QueryHistoryIncompleteError(
                f"query history before the last {SNOWFLAKE_HISTORY_DAYS} days is gone: "
                f"{start.isoformat()}"
            )
        # The range is on end time. A statement that started by end has ended
        # within one statement timeout of it.
        last = end + timedelta(seconds=TIMEOUT_S)
        rows: dict[str, _SnowflakeHistoryRow] = {}
        at = start
        for _ in range(self.max_windows):
            upto = min(at + self.window, last)
            rows.update((r.query_id, r) for r in self._window(at, upto))
            if upto >= last:
                break
            at = upto
        else:
            raise QueryHistoryIncompleteError(
                f"query history from {start.isoformat()} to {last.isoformat()} needs "
                f"more than {self.max_windows} windows of {self.window}"
            )
        mine = [
            r
            for r in rows.values()
            if r.role_name in identities and start <= r.start_time <= end
        ]
        return [
            HistoryStatement(
                r.query_text,
                r.user_name,
                r.start_time.isoformat(),
                r.execution_status,
                r.query_id,
                r.role_name,
                r.session_id,
            )
            for r in sorted(mine, key=lambda r: (r.start_time, r.query_id))
        ]
