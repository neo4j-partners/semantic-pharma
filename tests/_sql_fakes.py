"""An offline SQL backend for tests. Nothing here touches a network."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlExecutionError
from pharma_semantic.shared.tool_contract import Platform, trim_rows


@dataclass
class FakeSqlBackend:
    """Answers every query with a fixed result, or from a responder function."""

    platform: Platform
    responder: Callable[[str], QueryResult] | None = None
    fail_with: str | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)
    parameters: list[Mapping[str, object] | None] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        """Records the text and the parameters apart. It never binds a value."""
        self.calls.append((principal.name, sql))
        self.parameters.append(parameters)
        if self.fail_with is not None:
            raise SqlExecutionError(self.fail_with)
        if self.responder is not None:
            out = self.responder(sql)
        else:
            out = QueryResult(columns=["n"], rows=[[1]])
        rows, cut = trim_rows(out.rows, max_rows)
        return QueryResult(
            columns=out.columns, rows=rows, truncated=out.truncated or cut
        )
