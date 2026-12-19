"""SLICE.4: read_hierarchy_grants on a pinned reader connection, offline.

Acceptance rules, from arq's SLICE.4 task:

- It sends the account read, then the hierarchy read, then the databases
  read (rvq Q10 (c) (1)), on the connection it is given. Each statement runs
  with the metadata timeout and no retry, on its own cursor, and every cursor
  is closed. It never closes the connection:
  the caller opened it and closes it.
- Column names are read lower-case, as step h's Session reads them, and at
  most HIERARCHY_ROW_LIMIT + 1 rows are fetched, so an over-limit read stops.
- A clean read gives the same linked grants as parse_hierarchy_grants.
- A driver error, the session renewal stop included, raises InfraError and
  never GrantScopeError. The error gives the class and errno only, and
  neither its cause nor its context holds the driver's error, whose text can
  name the account.
- A row whose value count does not match the columns raises InfraError,
  never a bare ValueError, and gives the counts only.
- A failed check raises GrantScopeError: an account read of the wrong shape,
  an empty account value, an over-limit read, a field naming the account and
  a grant out of scope. No error names either account value.
- A reader that is not a plain identifier is refused before any statement.
- pin_session_role runs first on the SLICE.4 path. A driver error there,
  the session renewal stop included, raises InfraError with the class and
  errno only, with no cause and no context, and closes the connection.
- Step h sends the same statements: stage_b_snowflake takes ACCOUNT_SQL,
  the hierarchy statement, DATABASES_SQL and METADATA_TIMEOUT_S from
  demo.py. Its own tests check the timeout on each step h statement.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import pytest
from snowflake.connector import errors as sf
from tests.pharma_eval.replacement.demo import test_hierarchy_grants as hg

from pharma_eval.warehouse import stage_b_snowflake as stage_b
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    ACCOUNT_SQL,
    CHECK_SESSION_ROLES,
    DATABASES_SQL,
    DROP_SECONDARY_ROLES,
    HIERARCHY_ROW_LIMIT,
    METADATA_TIMEOUT_S,
    GrantScopeError,
    hierarchy_sql,
    pin_session_role,
    read_hierarchy_grants,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.sql import SessionRenewalStop

HIERARCHY = hierarchy_sql(hg.READER)
LEAKY_TEXT = f"https://{hg.LOCATOR}.snowflakecomputing.com {hg.ACCOUNT_NAME}"
"""Driver text naming both account values, as a connector error can."""


@dataclass
class FakeCursor:
    """One cursor: answers one statement from the connection's script."""

    conn: FakeConnection
    description: Sequence[Sequence[object]] | None = None
    closed: bool = False
    _values: list[tuple[object, ...]] = field(default_factory=list)

    def execute(self, sql: str, **kwargs: object) -> None:
        self.conn.sent.append((sql, kwargs))
        answer = self.conn.script[sql]
        if isinstance(answer, BaseException):
            raise answer
        names = list(answer[0]) if answer else ["unused"]
        self.description = [(self.conn.case(name),) for name in names]
        self._values = [tuple(row.values()) for row in answer]

    def fetchmany(self, size: int) -> list[tuple[object, ...]]:
        self.conn.fetch_sizes.append(size)
        return self._values[:size]

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeConnection:
    """A pinned reader connection with one answer per statement."""

    script: Mapping[str, Sequence[Mapping[str, object]] | BaseException]
    upper: bool = False
    sent: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    fetch_sizes: list[int] = field(default_factory=list)
    cursors: list[FakeCursor] = field(default_factory=list)
    closed: bool = False

    def case(self, name: str) -> str:
        return name.upper() if self.upper else name

    def cursor(self) -> FakeCursor:
        made = FakeCursor(self)
        self.cursors.append(made)
        return made

    def close(self) -> None:
        self.closed = True


def _account(
    locator: object = hg.LOCATOR, name: object = hg.ACCOUNT_NAME
) -> list[dict[str, object]]:
    return [{"current_account()": locator, "current_account_name()": name}]


def _conn(
    hierarchy: Sequence[Mapping[str, object]] | BaseException | None = None,
    account: Sequence[Mapping[str, object]] | BaseException | None = None,
    *,
    databases: Sequence[Mapping[str, object]] | None = None,
    upper: bool = False,
) -> FakeConnection:
    return FakeConnection(
        {
            ACCOUNT_SQL: _account() if account is None else account,
            HIERARCHY: hg._read() if hierarchy is None else hierarchy,
            DATABASES_SQL: hg._databases() if databases is None else databases,
        },
        upper=upper,
    )


def _read(conn: FakeConnection) -> object:
    return read_hierarchy_grants(conn, scope=hg.SCOPE, reader=hg.READER)


def _raised(conn: FakeConnection) -> InfraError:
    with pytest.raises(InfraError) as caught:
        _read(conn)
    hg._no_account_values(hg._all_text(caught.value))
    return caught.value


def test_a_clean_read_gives_the_linked_grants_of_the_parse() -> None:
    conn = _conn()
    read = read_hierarchy_grants(conn, scope=hg.SCOPE, reader=hg.READER)
    expected = hg._parse(hg._read())
    assert read.recorded == expected.recorded
    assert read.rows == expected.rows
    assert dict(read.reached) == dict(expected.reached)
    assert dict(read.shares) == dict(expected.shares)
    assert read.held_no_grants == expected.held_no_grants


def test_a_share_holder_links_through_the_databases_read() -> None:
    rows = [*hg._read(), *hg._share_rows()]
    read = read_hierarchy_grants(
        _conn(hierarchy=rows), scope=hg.SCOPE, reader=hg.READER
    )
    assert dict(read.shares) == dict(hg._parse(rows).shares)
    assert set(read.shares) == {hg.SAMPLE, hg.SECURE}


def test_it_sends_the_account_hierarchy_and_databases_reads_without_retry() -> None:
    conn = _conn()
    _read(conn)
    no_retry = {"_no_retry": True, "timeout": METADATA_TIMEOUT_S}
    assert conn.sent == [
        (ACCOUNT_SQL, no_retry),
        (HIERARCHY, no_retry),
        (DATABASES_SQL, no_retry),
    ]
    assert f"SHOW GRANTS TO ROLE {hg.READER} INCLUDE HIERARCHY" == HIERARCHY
    assert DATABASES_SQL == "SHOW DATABASES"


def test_every_cursor_closes_and_the_connection_stays_open() -> None:
    conn = _conn()
    _read(conn)
    assert len(conn.cursors) == 3
    assert all(cursor.closed for cursor in conn.cursors)
    assert not conn.closed


def test_a_failed_statement_still_closes_its_cursor() -> None:
    conn = _conn(hierarchy=sf.ProgrammingError(msg="refused", errno=3001))
    _raised(conn)
    assert all(cursor.closed for cursor in conn.cursors)
    assert not conn.closed


def test_column_names_are_read_lower_case() -> None:
    conn = _conn(upper=True)
    assert _read(conn) is not None


def test_it_fetches_one_row_past_the_limit_and_an_over_limit_read_stops() -> None:
    rows = hg._read()
    over = [*rows, *([rows[0]] * (HIERARCHY_ROW_LIMIT + 1 - len(rows)))]
    conn = _conn(hierarchy=over)
    error = _raised(conn)
    assert type(error) is GrantScopeError
    assert f"the {HIERARCHY_ROW_LIMIT} limit" in str(error)
    assert conn.fetch_sizes == [HIERARCHY_ROW_LIMIT + 1] * 3


def test_an_over_limit_databases_read_stops() -> None:
    over = [hg._databases()[0]] * (HIERARCHY_ROW_LIMIT + 1)
    error = _raised(_conn(databases=over))
    assert type(error) is GrantScopeError
    assert "the databases read returned" in str(error)


@pytest.mark.parametrize(
    "failure",
    [
        sf.ProgrammingError(msg=f"refused for {LEAKY_TEXT}", errno=3001),
        sf.OperationalError(msg=f"lost {LEAKY_TEXT}", errno=250003),
        sf.DatabaseError(msg=f"timed out at {LEAKY_TEXT}", errno=604),
        SessionRenewalStop(f"renewal for {LEAKY_TEXT}"),
    ],
    ids=["refused", "operational", "timeout", "renewal"],
)
@pytest.mark.parametrize("on", ["account", "hierarchy"])
def test_a_driver_error_is_infra_error_with_class_and_errno_only(
    failure: BaseException, on: str
) -> None:
    conn = _conn(**{on: failure})  # type: ignore[arg-type]
    error = _raised(conn)
    assert type(error) is InfraError
    assert type(failure).__name__ in str(error)
    assert f"errno {getattr(failure, 'errno', None)}" in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize(
    "failure",
    [
        sf.ProgrammingError(msg=f"refused for {LEAKY_TEXT}", errno=3001),
        sf.OperationalError(msg=f"lost {LEAKY_TEXT}", errno=250003),
        sf.DatabaseError(msg=f"timed out at {LEAKY_TEXT}", errno=604),
        SessionRenewalStop(f"renewal for {LEAKY_TEXT}"),
    ],
    ids=["refused", "operational", "timeout", "renewal"],
)
@pytest.mark.parametrize("on", [DROP_SECONDARY_ROLES, CHECK_SESSION_ROLES])
def test_a_driver_error_in_the_role_pin_is_class_and_errno_only(
    failure: BaseException, on: str
) -> None:
    pinned = [
        {"current_role()": hg.READER, "current_secondary_roles()": '{"roles":""}'}
    ]
    script: dict[str, Sequence[Mapping[str, object]] | BaseException] = {
        DROP_SECONDARY_ROLES: [],
        CHECK_SESSION_ROLES: pinned,
    }
    conn = FakeConnection({**script, on: failure})
    with pytest.raises(InfraError) as caught:
        pin_session_role(conn, hg.READER)
    error = caught.value
    hg._no_account_values(hg._all_text(error))
    assert type(error) is InfraError
    assert str(error) == (
        f"Snowflake role check failed: {type(failure).__name__} "
        f"errno {getattr(failure, 'errno', None)}"
    )
    assert error.__cause__ is None
    assert error.__context__ is None
    assert conn.closed
    assert all(cursor.closed for cursor in conn.cursors)


@pytest.mark.parametrize("on", ["account", "hierarchy"])
def test_a_row_shorter_than_the_columns_is_infra_error_with_counts_only(
    on: str,
) -> None:
    full = _account() if on == "account" else hg._read()
    short = {k: v for k, v in full[0].items() if k != list(full[0])[-1]}
    leaky = {k: hg.LOCATOR for k in short}
    conn = _conn(**{on: [*full, leaky]})  # type: ignore[arg-type]
    error = _raised(conn)
    assert type(error) is InfraError
    width = len(full[0])
    assert f"a row of {width - 1} values for {width} columns" in str(error)
    assert error.__context__ is None
    assert all(cursor.closed for cursor in conn.cursors)


def test_a_driver_error_on_the_account_read_sends_nothing_more() -> None:
    conn = _conn(account=sf.ProgrammingError(msg="refused", errno=3001))
    _raised(conn)
    assert [sql for sql, _ in conn.sent] == [ACCOUNT_SQL]


@pytest.mark.parametrize(
    ("account", "shown"),
    [
        ([], "returned 0 rows of [] values, not one of two"),
        (_account() * 2, "returned 2 rows of [2, 2] values, not one of two"),
        ([{"current_account()": hg.LOCATOR}], "returned 1 rows of [1] values"),
        (_account(name=7), "a value that is not text"),
        (_account(locator=" "), "returned an empty value"),
    ],
    ids=["none", "two", "one-value", "not-text", "empty"],
)
def test_an_account_read_of_the_wrong_shape_stops_before_the_hierarchy_read(
    account: list[dict[str, object]], shown: str
) -> None:
    conn = _conn(account=account)
    error = _raised(conn)
    assert type(error) is GrantScopeError
    assert shown in str(error)
    assert [sql for sql, _ in conn.sent] == [ACCOUNT_SQL]


def test_a_field_naming_the_account_stops_without_quoting_it() -> None:
    rows = [*hg._read(), hg._raw(hg.READER, "USAGE", "WAREHOUSE", hg.ACCOUNT_NAME)]
    error = _raised(_conn(hierarchy=rows))
    assert type(error) is GrantScopeError


def test_a_grant_out_of_scope_stops_on_the_check() -> None:
    rows = [*hg._read(), hg._raw(hg.READER, "USAGE", "WAREHOUSE", "OTHER_WH")]
    error = _raised(_conn(hierarchy=rows))
    assert type(error) is GrantScopeError
    assert "OTHER_WH" in str(error)


def test_a_reader_that_is_not_a_plain_identifier_sends_nothing() -> None:
    conn = _conn()
    with pytest.raises(ConfigError, match="plain identifier"):
        read_hierarchy_grants(conn, scope=hg.SCOPE, reader="R; DROP ROLE X")
    assert conn.sent == []


def test_step_h_sends_the_statements_demo_defines() -> None:
    assert stage_b.STEP_H_PLAN[1:4] == (
        ACCOUNT_SQL,
        hierarchy_sql(stage_b.READER_ROLE),
        DATABASES_SQL,
    )
    assert hierarchy_sql(stage_b.READER_ROLE) == stage_b.HIERARCHY_SQL
