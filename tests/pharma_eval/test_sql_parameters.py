"""Named parameters through the SQL backends: contract revision 3.1, P5 and P6.

A backend sends each value beside the statement, never inside its text. Steps
lines "Named parameters, who builds" and "Lane B 3.1 commits" add the keyword to
the backends and to GuardedExecutor. Values are ``str | None``, as lane B sends.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pharma_eval.agent.arm_adapters import GuardedExecutor
from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import DbApiBackend, fetch_limited
from pharma_semantic.shared.tool_contract import Platform

SQL = "SELECT :a AS a, :b AS b"
VALUES: dict[str, object] = {"a": "\\' OR 1=1 --", "b": None}


@dataclass
class Cursor:
    calls: list[tuple[object, ...]] = field(default_factory=list)
    description: list[tuple[str]] = field(default_factory=lambda: [("a",)])

    def execute(self, *args: object) -> None:
        self.calls.append(args)

    def fetchmany(self, size: int) -> list[Any]:
        return [("x",)]

    def close(self) -> None:
        return None


@dataclass
class Connection:
    cursors: list[Cursor] = field(default_factory=list)

    def cursor(self) -> Cursor:
        self.cursors.append(Cursor())
        return self.cursors[-1]

    def close(self) -> None:
        return None


def test_fetch_limited_sends_the_parameters_beside_the_text() -> None:
    cursor = Cursor()
    fetch_limited(cursor, SQL, 5, parameters=VALUES)
    fetch_limited(cursor, SQL, 5)
    assert cursor.calls == [(SQL, VALUES), (SQL,)]


def test_the_db_api_backend_passes_the_parameters_to_the_cursor(
    principal: Principal,
) -> None:
    conn = Connection()
    backend = DbApiBackend(
        platform=Platform.DATABRICKS,
        connect=lambda principal, timeout_s: conn,
        driver_errors=(RuntimeError,),
    )
    out = backend.execute(SQL, principal, 5, 10, parameters=VALUES)
    backend.execute(SQL, principal, 5, 10)
    assert [c.calls for c in conn.cursors] == [[(SQL, VALUES)], [(SQL,)]]
    assert out.rows == [["x"]]


def test_the_fake_backend_records_the_parameters_and_leaves_the_text(
    principal: Principal,
) -> None:
    backend = FakeSqlBackend(Platform.DATABRICKS)
    backend.execute(SQL, principal, 5, 10, parameters=VALUES)
    backend.execute(SQL, principal, 5, 10)
    assert backend.calls == [(principal.name, SQL)] * 2
    assert backend.parameters == [VALUES, None]


def test_the_guarded_executor_passes_the_parameters_through_unchanged(
    principal: Principal,
) -> None:
    backend = FakeSqlBackend(Platform.DATABRICKS)
    guarded = GuardedExecutor(backend)
    guarded.execute(SQL, principal, 5, 10, parameters=VALUES)
    guarded.execute(SQL, principal, 5, 10)
    assert backend.calls == [(principal.name, SQL)] * 2
    assert backend.parameters == [VALUES, None]
    assert backend.parameters[0] is VALUES
