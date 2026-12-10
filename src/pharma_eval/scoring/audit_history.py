"""Query history sources for the governance audit."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from pharma_eval.agent.config import Principal
from pharma_eval.agent.sql_backends import SqlBackend
from pharma_semantic.databricks.common import sql_str
from pharma_semantic.shared.tool_contract import ROW_LIMIT, TIMEOUT_S


@dataclass(frozen=True)
class HistoryStatement:
    """One row of ``system.query.history`` as the auditor needs it."""

    sql: str
    executed_by: str
    start_time: str
    status: str
    statement_id: str = ""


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
