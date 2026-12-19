"""Stage B on Snowflake: the reuse check (a), the reader (b), the reader's checks (c).

Step a reads the four PHARMA_BENCH tables as PHARMA_DEPLOYER and compares each
one's row count and sorted-row hash with the frozen SLICE.1 parquet file. Step b
creates the four-table reader role and its service user, with no warehouse.
Step c signs in as the reader, reads the four tables and checks two refusals.
Step h, the Q10 (c) recording read, signs in as the reader and records SHOW
GRANTS TO ROLE <reader> INCLUDE HIERARCHY, with no warehouse and no reserve.

Steps a and c run on PHARMA_BENCH_WH. Each reserves its full bound on the round
ledger before it opens a session, runs one attempt with no retries, suspends the
warehouse and confirms the suspend, then settles at the bound. The settled
amount is a bound, not a metered charge.

Each step ends with one verdict:

- pass: every check held. The step is settled at its bound.
- fail: the step ran and a check failed. The step is settled at its bound.
- stop: refused before any reserve. Nothing was reserved or sent.
- fault: an unexpected connector or driver error, an unconfirmed suspend or a
  window past its price. The reservation is left open on purpose, so the
  ledger blocks the next step until it is reconciled.

Every statement is built from module constants and the committed table
contract, never from typed-in text. Each runs with the connector's retries off.
No driver error text goes into a report: it can carry the account URL. A
report names the error class and errno only.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import json
import stat
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, cast

import pyarrow.parquet as pq
import snowflake.connector
from pydantic import BaseModel, ConfigDict, ValidationError
from snowflake.connector import errors as sf

from pharma_eval.budget import (
    BudgetStopError,
    Ledger,
    Service,
    committed_micros,
    open_services,
    reserve,
    settle,
)
from pharma_eval.q1_slice import SLICE_TABLES, VerifiedSlice
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    ACCEPTED_GRANTS,
    ACCEPTED_ROLES,
    ACCEPTED_SHARE_GRANTS,
    ACCOUNT_SQL,
    DATABASES_SQL,
    METADATA_TIMEOUT_S,
    GrantScopeError,
    HierarchyFixture,
    HierarchyRecording,
    ReaderScope,
    SessionAccount,
    check_hierarchy_grants,
    hierarchy_sql,
    link_hierarchy_grants,
    pin_session_role,
    read_session_account,
    record_hierarchy_read,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import (
    SnowflakeCredentials,
    SnowflakeEndpoint,
    load_principals,
)
from pharma_eval.warehouse.sql import (
    DbApiCursor,
    SessionRenewalStop,
    snowflake_connect,
)
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_load.content_hash import (
    RowHashError,
    arrow_table_hash,
    warehouse_table_hash,
)
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

DATABASE = "PHARMA_BENCH"
WAREHOUSE = "PHARMA_BENCH_WH"
READER_ROLE = "PHARMA_Q1_MARKET_ACCESS"
READER_USER = "PHARMA_Q1_SVC"
READER_PERSONA = Role.MARKET_ACCESS
"""The reader signs in with this persona's principals.yaml env keys, as
candidate.py's run_role leg does. The env must name READER_USER."""
STEP_A_ROLE = "PHARMA_DEPLOYER"
IDENTITY_ROLE = "USERADMIN"
GRANT_ROLES = ("SECURITYADMIN", "PHARMA_DEPLOYER")
"""The only roles that may run step b's object grants, in the order tried."""
CLEANUP_ANSWER = 44
"""The more-questions.md answer that rules how a partial step b is cleaned up."""
REFUSED_ROLE = "PHARMA_DATA_READER"
OUTSIDE_SCHEMA = "CORE"
OUTSIDE_TABLE = "PRESCRIBER"
"""A table in PHARMA_BENCH outside the four, in a schema the reader can use."""
WAREHOUSE_SIZE = "X-Small"
AUTO_SUSPEND_S = 60

EXPECTED_ROWS = (259_059, 12, 12, 6)
"""Row counts of the four tables, in SLICE_TABLES order."""
SNOWFLAKE_TYPES = {"STRING": "VARCHAR(16777216)", "INT": "NUMBER(10,0)", "DATE": "DATE"}
"""The DESCRIBE TABLE type each contract type must load as. Any other is refused.

The loader DDL infra/snowflake/snowflake_load.sql declares and casts every INT
column as NUMBER(10,0), RAW_3P.RXT_WKLY's TRX_QTY and NRX_QTY among them, and
every STRING column as VARCHAR, which DESCRIBE shows at its 16777216 maximum."""
_PYTHON_TYPES: dict[str, type] = {"STRING": str, "INT": int, "DATE": date}

STATEMENT_TIMEOUT_S = 60
"""The limit on each priced statement, and the session's own
STATEMENT_TIMEOUT_IN_SECONDS, which also bounds the two role-pin statements."""
LOGIN_TIMEOUT_S = 30
"""The sign-in limit the caller's connect must pass to the connector."""
PIN_STATEMENTS = 2
"""pin_session_role sends USE SECONDARY ROLES NONE and one role SELECT."""
RESUME_ALLOWANCE_S = 60
MICROS_PER_SECOND = 750
"""X-Small at 1.35 credits an hour and $2 a credit."""
MICROS_PER_STATEMENT = 135_000
"""Each priced statement is priced at 180 s: the 60 s timeout plus 120 s."""
STEP_A_STATEMENTS = 8
STEP_C_STATEMENTS = 6
HIERARCHY_SQL = hierarchy_sql(READER_ROLE)
STEP_H_PLAN = (
    f"SHOW WAREHOUSES LIKE '{WAREHOUSE}'",
    ACCOUNT_SQL,
    HIERARCHY_SQL,
    DATABASES_SQL,
    f"SHOW WAREHOUSES LIKE '{WAREHOUSE}'",
)
"""What step h sends after the reader's sign-in, its identity read included
in neither. The account read is counted here (R6). The databases read links
each share holder to its imported database (rvq Q10 (c) (1))."""
STEP_H_STATEMENTS = PIN_STATEMENTS + 1 + len(STEP_H_PLAN)
STEP_A_MICROS = STEP_A_STATEMENTS * MICROS_PER_STATEMENT
STEP_C_MICROS = STEP_C_STATEMENTS * MICROS_PER_STATEMENT
SNOWFLAKE_ROUND_CAP_MICROS = 10_000_000
DATABRICKS_ROUND_CAP_MICROS = 25_000_000
OPERATION_A = "demo-round:stage-b:snowflake:a"
OPERATION_C = "demo-round:stage-b:snowflake:c"
SETTLE_LABEL = "bound, not metered"

SUSPEND_DEADLINE_S = 240.0
SUSPEND_POLL_S = 10.0
SUSPEND_WAIT_S = (
    METADATA_TIMEOUT_S + SUSPEND_DEADLINE_S + SUSPEND_POLL_S + METADATA_TIMEOUT_S
)
"""The ALTER, the poll deadline, the sleep that can carry past it, and the poll
after that sleep."""

ERRNO_NOT_AUTHORIZED = 2003
"""Object does not exist or not authorized."""
ERRNO_ROLE_NOT_GRANTED = 3013
"""Requested role is not assigned to the executing user (SQLSTATE 42501)."""
TIMEOUT_ERRNOS = frozenset({604, 630})
"""Canceled by the client's timeout, or by the statement timeout. The spend of a
canceled statement is not known, so either one is a fault, not a refusal."""

EXIT_CODES = {"pass": 0, "fail": 1, "fault": 2, "stop": 3}

_RSA_SPKI_PREFIX = bytes.fromhex("300d06092a864886f70d0101010500")
"""The AlgorithmIdentifier of an RSA SubjectPublicKeyInfo: rsaEncryption, NULL."""


@dataclass(frozen=True)
class WindowPlan:
    """A step's worst case in seconds against the window its bound prices."""

    sessions: int
    metadata_statements: int
    priced_statements: int
    bound_micros: int

    @property
    def priced_window_s(self) -> int:
        return self.bound_micros // MICROS_PER_SECOND

    @property
    def worst_case_s(self) -> int:
        per_session = LOGIN_TIMEOUT_S + PIN_STATEMENTS * STATEMENT_TIMEOUT_S
        return int(
            self.sessions * per_session
            + self.metadata_statements * METADATA_TIMEOUT_S
            + self.priced_statements * STATEMENT_TIMEOUT_S
            + RESUME_ALLOWANCE_S
            + SUSPEND_WAIT_S
        )

    @property
    def statement_deadline_s(self) -> float:
        """No statement may start unless it can end by this offset."""
        return self.priced_window_s - SUSPEND_WAIT_S - RESUME_ALLOWANCE_S


PLAN_A = WindowPlan(1, 7, STEP_A_STATEMENTS, STEP_A_MICROS)
"""One operator session. Metadata: identity, SHOW WAREHOUSES, 4 DESCRIBE TABLE
and SHOW TABLES. Priced: 4 COUNT(*) and 4 contract-column SELECTs."""
PLAN_C = WindowPlan(2, 3, STEP_C_STATEMENTS, STEP_C_MICROS)
"""Operator and reader sessions. Metadata: two identities and SHOW WAREHOUSES.
Priced: the outside SELECT, 4 COUNT(*) and USE ROLE."""

if STEP_A_MICROS + STEP_C_MICROS > SNOWFLAKE_ROUND_CAP_MICROS:
    raise AssertionError("the planned Snowflake bounds exceed the round cap")
for _plan in (PLAN_A, PLAN_C):
    if _plan.worst_case_s > _plan.priced_window_s:
        raise AssertionError(f"{_plan} can run past its priced window")


class StageBStop(Exception):  # noqa: N818 - a stop, not a failure to handle
    """The step ran into a check or guard. The message says which."""


class StageBFault(Exception):  # noqa: N818 - a fault the run cannot price
    """An unexpected connector or driver error. The spend is not known."""


class SfCursor(DbApiCursor, Protocol):
    @property
    def sfqid(self) -> str | None: ...

    def fetchall(self) -> list[Any]: ...


class SfConnection(Protocol):
    def cursor(self) -> SfCursor: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class Clock:
    """Wall time for the record, monotonic time and sleep for the window."""

    now: Callable[[], datetime]
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]


@dataclass(frozen=True)
class Statement:
    """One statement sent, as the record shows it. No secret is ever in sql."""

    user: str | None
    role: str
    sql: str
    query_id: str | None
    outcome: Literal["ok", "refused", "error"]
    errno: int | None = None


@dataclass(frozen=True)
class Identity:
    """CURRENT_USER and CURRENT_ROLE of one session, read after its role pin."""

    label: str
    user: str
    role: str


@dataclass(frozen=True)
class TableCheck:
    table: str
    expected_rows: int
    counted_rows: int | None
    expected_hash: str | None
    warehouse_hash: str | None
    problem: str | None


@dataclass(frozen=True)
class Window:
    """The measured warehouse window: reserve to confirmed suspend."""

    started: str
    ended: str
    seconds: float
    priced_seconds: int
    suspend_confirmed: bool
    suspend_polls: int


Verdict = Literal["pass", "fail", "stop", "fault"]


@dataclass
class StepReport:
    step: Literal["a", "b", "c", "h"]
    verdict: Verdict = "stop"
    reason: str | None = None
    reserved_micros: int = 0
    settled_micros: int | None = None
    settle_label: str | None = None
    operation: str | None = None
    identities: list[Identity] = field(default_factory=list)
    statements: list[Statement] = field(default_factory=list)
    tables: list[TableCheck] = field(default_factory=list)
    window: Window | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.verdict]


class _Row(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class WarehouseRow(_Row):
    name: str
    state: str
    size: str
    auto_suspend: int | None
    auto_resume: bool
    running: int
    queued: int


class ColumnRow(_Row):
    name: str
    type: str
    kind: str


class NamedRow(_Row):
    name: str


class RoleGrantRow(_Row):
    privilege: str
    granted_on: str
    name: str
    granted_to: str
    grantee_name: str
    grant_option: bool
    granted_by: str | None = None

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.privilege, self.granted_on, self.name)


class UserGrantRow(_Row):
    """One row of SHOW GRANTS TO USER, in the layout with privilege columns.

    A role grant reads USAGE on ROLE <role> with role set. A privilege granted
    straight to the user has role NULL. A user's own USER$<user> database and
    the objects in it show up this way.
    """

    privilege: str
    granted_on: str
    name: str
    role: str | None
    granted_to: str
    grantee_name: str
    granted_by: str | None


@dataclass(frozen=True)
class UserGrants:
    """SHOW GRANTS TO USER for one user, each row in exactly one class.

    A role grant is USAGE-style on ROLE: granted_on ROLE, role set, name equal
    to role, granted to USER and to this user. A skipped row has role NULL,
    is not on ROLE, is granted to USER and to this user, and names the user's
    own USER$<user> database or an object in it. Every other row is unknown.
    The user is the canonical name the caller passes, never a row value.
    """

    roles: tuple[str, ...]
    skipped: int
    unknown: tuple[tuple[str, str], ...]
    """(privilege, granted_on) of each row in neither class."""

    @classmethod
    def of(cls, rows: list[UserGrantRow], user: str) -> UserGrants:
        own = f"USER${user}"
        roles: list[str] = []
        skipped = 0
        unknown: list[tuple[str, str]] = []
        for r in rows:
            mine = r.granted_to == "USER" and r.grantee_name == user
            if mine and r.granted_on == "ROLE" and r.role is not None:
                if r.name == r.role:
                    roles.append(r.role)
                    continue
            elif (
                mine
                and r.role is None
                and r.granted_on != "ROLE"
                and (r.name == own or r.name.startswith(f"{own}."))
            ):
                skipped += 1
                continue
            unknown.append((r.privilege, r.granted_on))
        return cls(tuple(roles), skipped, tuple(unknown))

    def note(self, who: str) -> str:
        return (
            f"{who}: {len(self.roles)} role grants, {self.skipped} grant rows on "
            f"its own USER$ objects skipped, {len(self.unknown)} of no known shape"
        )


class RoleHolderRow(_Row):
    """One row of SHOW GRANTS OF ROLE."""

    role: str
    granted_to: str
    grantee_name: str


class UserRow(_Row):
    name: str
    type: str
    disabled: bool
    has_password: bool
    has_rsa_public_key: bool
    default_role: str
    default_secondary_roles: str


class PropertyRow(_Row):
    property: str
    value: str


@dataclass(frozen=True)
class SliceTarget:
    """One of the four tables: its contract columns, file and expected rows."""

    fq_name: str
    snowflake_name: str
    columns: tuple[tuple[str, str], ...]
    expected_rows: int
    path: Path

    def describe(self) -> list[tuple[str, str]]:
        return [(name.upper(), SNOWFLAKE_TYPES[t]) for name, t in self.columns]

    def select(self) -> str:
        quoted = ", ".join(f'"{name.upper()}"' for name, _ in self.columns)
        # Names come from module constants and the committed contract.
        return f"SELECT {quoted} FROM {self.snowflake_name}"  # noqa: S608


def slice_targets(frozen: VerifiedSlice) -> tuple[SliceTarget, ...]:
    """The four tables as PHARMA_BENCH holds them, from the verified slice."""
    names = SnowflakeNames(DEFAULT_NAMES, DATABASE)
    targets = []
    files = frozen.files()
    if tuple(t.fq_name for t, _ in files) != SLICE_TABLES:
        raise StageBStop("the slice does not list the four tables in order")
    for (table, path), rows in zip(files, EXPECTED_ROWS, strict=True):
        columns = tuple((c.name, c.type) for c in table.columns)
        unknown = sorted({t for _, t in columns} - SNOWFLAKE_TYPES.keys())
        if unknown:
            raise StageBStop(f"{table.fq_name}: no pinned Snowflake type for {unknown}")
        if table.row_count != rows:
            raise StageBStop(
                f"{table.fq_name}: the slice records {table.row_count} rows, not {rows}"
            )
        targets.append(
            SliceTarget(
                table.fq_name,
                names.snowflake_name(table.fq_name),
                columns,
                rows,
                path,
            )
        )
    return tuple(targets)


def _driver_error(error: BaseException) -> str:
    """The error class and errno only: driver text can carry the account URL."""
    return f"{type(error).__name__} errno {getattr(error, 'errno', None)}"


def _qid(error: BaseException) -> str | None:
    value = getattr(error, "sfqid", None)
    return value if isinstance(value, str) else None


class Session:
    """One pinned connection as one role. Every statement goes into the record.

    With a deadline, no statement starts unless its limit lets it end by then.
    """

    def __init__(
        self,
        conn: SfConnection,
        role: str,
        report: StepReport,
        clock: Clock | None,
        deadline: float | None,
    ) -> None:
        self._conn = conn
        self.role = role
        self.user: str | None = None
        self._report = report
        self._clock = clock
        self._deadline = deadline

    @classmethod
    def open(  # noqa: PLR0913
        cls,
        opener: Callable[[], SfConnection],
        role: str,
        label: str,
        report: StepReport,
        *,
        clock: Clock | None = None,
        deadline: float | None = None,
        user: str | None = None,
    ) -> Session:
        """Sign in, pin the role, then log and check CURRENT_USER and CURRENT_ROLE.

        user, when given, is the only user the session may run as.
        """
        session_worst = (
            LOGIN_TIMEOUT_S + PIN_STATEMENTS * STATEMENT_TIMEOUT_S + METADATA_TIMEOUT_S
        )
        _check_deadline(clock, deadline, session_worst, f"the {label} session")
        try:
            conn = opener()
        except (
            sf.Error,
            SessionRenewalStop,
            InfraError,
            ConfigError,
            OSError,
        ) as error:
            raise StageBFault(
                f"the {label} session as {role} did not open: {_driver_error(error)}"
            ) from error
        try:
            pin_session_role(conn, role)
        except InfraError as error:
            cause = error.__cause__
            detail = _driver_error(cause) if cause is not None else str(error)
            raise StageBFault(
                f"the {label} session's role pin to {role} failed: {detail}"
            ) from error
        session = cls(conn, role, report, clock, deadline)
        try:
            session._identify(label, user)
        except (StageBStop, StageBFault):
            session.close()
            raise
        return session

    def _identify(self, label: str, user: str | None) -> None:
        sql = "SELECT CURRENT_USER(), CURRENT_ROLE()"
        values = self.rows(sql)
        found = [tuple(row.values()) for row in values]
        if len(found) != 1 or not all(isinstance(v, str) for v in found[0]):
            raise StageBStop(f"the {label} session's identity read returned {found}")
        current_user, current_role = (str(v) for v in found[0])
        self.user = current_user
        self._report.identities.append(Identity(label, current_user, current_role))
        if current_role != self.role:
            raise StageBStop(
                f"the {label} session runs as role {current_role}, not {self.role}"
            )
        if user is not None and current_user != user:
            raise StageBStop(
                f"the {label} session runs as user {current_user}, not {user}"
            )

    def close(self) -> None:
        with contextlib.suppress(sf.Error):
            self._conn.close()

    def release_deadline(self) -> None:
        """The suspend and its polls must run even after the deadline."""
        self._deadline = None

    def _send(self, sql: str, timeout: int) -> tuple[list[str], list[Any], str | None]:
        cursor = self._conn.cursor()
        try:
            cursor.execute(sql, _no_retry=True, timeout=timeout)
            names = [str(d[0]).lower() for d in cursor.description or ()]
            return names, cursor.fetchall(), cursor.sfqid
        finally:
            with contextlib.suppress(sf.Error):
                cursor.close()

    def _log(
        self,
        sql: str,
        query_id: str | None,
        outcome: Literal["ok", "refused", "error"],
        errno: int | None = None,
    ) -> Statement:
        entry = Statement(self.user, self.role, sql, query_id, outcome, errno)
        self._report.statements.append(entry)
        return entry

    def rows(
        self,
        sql: str,
        *,
        timeout: int = METADATA_TIMEOUT_S,
        shown: str | None = None,
    ) -> list[dict[str, Any]]:
        """The rows of one statement, keyed by lower-case column name.

        A refusal from the server is a StageBStop: the step ran a check that
        failed. A timeout or any other driver error is a StageBFault.
        """
        text = sql if shown is None else shown
        _check_deadline(self._clock, self._deadline, timeout, repr(text))
        try:
            names, values, query_id = self._send(sql, timeout)
        except sf.ProgrammingError as error:
            self._log(text, _qid(error), "error", error.errno)
            if error.errno in TIMEOUT_ERRNOS:
                raise StageBFault(
                    f"{self.role}: {text!r} timed out: {_driver_error(error)}"
                ) from error
            raise StageBStop(
                f"{self.role}: {text!r} was refused: {_driver_error(error)}"
            ) from error
        except (sf.Error, SessionRenewalStop) as error:
            self._log(text, _qid(error), "error", getattr(error, "errno", None))
            raise StageBFault(
                f"{self.role}: {text!r} failed: {_driver_error(error)}"
            ) from error
        self._log(text, query_id, "ok")
        return [dict(zip(names, row, strict=True)) for row in values]

    def refused(self, sql: str, errno: int) -> Statement:
        """Send sql and require the refusal errno. Success is a failed check."""
        _check_deadline(self._clock, self._deadline, STATEMENT_TIMEOUT_S, repr(sql))
        try:
            _, _, query_id = self._send(sql, STATEMENT_TIMEOUT_S)
        except sf.ProgrammingError as error:
            got: int | None = error.errno
            if got == errno:
                return self._log(sql, _qid(error), "refused", got)
            self._log(sql, _qid(error), "error", got)
            if got in TIMEOUT_ERRNOS:
                raise StageBFault(
                    f"{self.role}: {sql!r} timed out: {_driver_error(error)}"
                ) from error
            raise StageBStop(
                f"{self.role}: {sql!r} was refused with errno {got}, not {errno}"
            ) from error
        except (sf.Error, SessionRenewalStop) as error:
            self._log(sql, _qid(error), "error", getattr(error, "errno", None))
            raise StageBFault(
                f"{self.role}: {sql!r} failed: {_driver_error(error)}"
            ) from error
        self._log(sql, query_id, "ok")
        raise StageBStop(f"{self.role}: {sql!r} succeeded; it must be refused")


def _check_deadline(
    clock: Clock | None, deadline: float | None, limit: float, what: str
) -> None:
    if clock is None or deadline is None:
        return
    if clock.monotonic() + limit > deadline:
        raise StageBStop(
            f"{what} could run past the step's priced window, so it was not sent"
        )


def _models[M: _Row](model: type[M], rows: list[dict[str, Any]], what: str) -> list[M]:
    """Validate rows. A bad row names the model, each field and error type only.

    Row values never reach the message: SHOW USERS and DESC USER rows carry
    login names, emails and comments. The stop is raised outside the except
    block, so the validation error is neither its cause nor its context.
    """
    try:
        return [model.model_validate(row) for row in rows]
    except ValidationError as error:
        errors = error.errors(include_input=False, include_url=False)
    problems = "; ".join(
        f"{'.'.join(str(part) for part in e['loc'])} {e['type']}" for e in errors
    )
    raise StageBStop(f"{what}: unexpected row shape: {model.__name__} {problems}")


def _exact[M: NamedRow | WarehouseRow | UserRow](rows: list[M], name: str) -> list[M]:
    """LIKE is case-insensitive and treats _ as a wildcard, so filter exactly."""
    return [row for row in rows if row.name == name]


def warehouse_state(session: Session) -> WarehouseRow:
    rows = _models(
        WarehouseRow,
        session.rows(f"SHOW WAREHOUSES LIKE '{WAREHOUSE}'"),
        "SHOW WAREHOUSES",
    )
    found = _exact(rows, WAREHOUSE)
    if len(found) != 1:
        raise StageBStop(f"SHOW WAREHOUSES found {len(found)} rows named {WAREHOUSE}")
    return found[0]


def check_warehouse_idle(
    session: Session, *, allow_started: bool = False
) -> WarehouseRow:
    """The warehouse is the planned X-Small, suspended, with nothing queued.

    allow_started also passes STARTED with nothing running or queued: in steps a
    and c the session's own role check may have resumed it inside the window.
    """
    row = warehouse_state(session)
    problems = []
    states = {"SUSPENDED", "STARTED"} if allow_started else {"SUSPENDED"}
    if row.state not in states:
        problems.append(f"state {row.state}")
    if row.size != WAREHOUSE_SIZE:
        problems.append(f"size {row.size}")
    if row.auto_suspend != AUTO_SUSPEND_S:
        problems.append(f"auto_suspend {row.auto_suspend}")
    if not row.auto_resume:
        problems.append("auto_resume off")
    if row.running or row.queued:
        problems.append(f"{row.running} running, {row.queued} queued")
    if problems:
        raise StageBStop(f"{WAREHOUSE} is not idle as planned: {', '.join(problems)}")
    return row


def suspend_and_confirm(session: Session, clock: Clock) -> tuple[bool, int]:
    """Suspend the warehouse, then poll until SHOW reports it SUSPENDED.

    An ALTER refused because the warehouse already suspended is not a problem:
    only the polled state counts. Returns whether it was confirmed and the
    number of polls.
    """
    session.release_deadline()
    with contextlib.suppress(StageBStop, StageBFault):
        session.rows(f"ALTER WAREHOUSE {WAREHOUSE} SUSPEND")
    deadline = clock.monotonic() + SUSPEND_DEADLINE_S
    polls = 0
    while True:
        polls += 1
        try:
            state = warehouse_state(session).state
        except (StageBStop, StageBFault):
            return False, polls
        if state == "SUSPENDED":
            return True, polls
        if clock.monotonic() >= deadline:
            return False, polls
        clock.sleep(SUSPEND_POLL_S)


def open_charge_stop(ledger: Ledger) -> str | None:
    """Why an open charge blocks the next reserve, or None when none is open.

    An open Snowflake charge is this leg's own unsettled step. Any other open
    charge belongs to the other leg, which has not settled yet.
    """
    try:
        services = open_services(ledger)
    except BudgetStopError as error:
        raise StageBStop(f"the round ledger refused the read: {error}") from error
    if not services:
        return None
    listed = ", ".join(sorted(services))
    if Service.SNOWFLAKE_SQL in services:
        return (
            f"a Snowflake step is unsettled on the round ledger (open: {listed}). "
            "It must be reconciled before any new Snowflake step."
        )
    return (
        f"another leg holds an open charge on the round ledger (open: {listed}). "
        "Wait for it to settle, then retry. This is not a ledger fault; "
        "do not reconcile."
    )


def reserve_step(ledger: Ledger, operation: str, ceiling: int) -> None:
    """Reserve the step's full bound, within the Snowflake round cap."""
    if (problem := open_charge_stop(ledger)) is not None:
        raise StageBStop(problem)
    try:
        committed = committed_micros(ledger, Service.SNOWFLAKE_SQL)
    except BudgetStopError as error:
        raise StageBStop(f"the round ledger refused the read: {error}") from error
    # The cap check and reserve are two transactions, so the check can go stale
    # between them. That is safe only while one runner dispatches per platform
    # group: snow for Snowflake, dbx for Databricks and the Gateway.
    if committed + ceiling > SNOWFLAKE_ROUND_CAP_MICROS:
        raise StageBStop(
            f"the round has {committed} micro$ committed on Snowflake; "
            f"{ceiling} more would pass the {SNOWFLAKE_ROUND_CAP_MICROS} cap"
        )
    try:
        reserve(ledger, operation, Service.SNOWFLAKE_SQL, ceiling)
    except BudgetStopError as error:
        problem = open_charge_stop(ledger) if "unsettled" in str(error) else None
        raise StageBStop(problem or f"the round ledger refused: {error}") from error


def _check_values(target: SliceTarget, rows: Sequence[Sequence[object]]) -> None:
    """Each value has the Python type its contract type loads as, or is NULL."""
    for index, row in enumerate(rows):
        if len(row) != len(target.columns):
            raise RowHashError(
                f"{target.snowflake_name} row {index}: {len(row)} values for "
                f"{len(target.columns)} columns"
            )
        for (name, sql_type), value in zip(target.columns, row, strict=True):
            wanted = _PYTHON_TYPES[sql_type]
            if value is None:
                continue
            wrong = (
                not isinstance(value, wanted)
                or isinstance(value, bool)
                or (wanted is date and isinstance(value, datetime))
            )
            if wrong:
                raise RowHashError(
                    f"{target.snowflake_name}.{name.upper()} row {index}: a "
                    f"{type(value).__name__}, not the {sql_type} the contract names"
                )


def _single_count(rows: list[dict[str, Any]], what: str) -> int:
    if len(rows) != 1 or len(rows[0]) != 1:
        raise StageBStop(f"{what}: no single count")
    (value,) = rows[0].values()
    if type(value) is not int:
        raise StageBStop(f"{what}: the count is a {type(value).__name__}")
    return value


@dataclass(frozen=True)
class _Start:
    wall: datetime
    mono: float

    @classmethod
    def now(cls, clock: Clock) -> _Start:
        return cls(clock.now(), clock.monotonic())


def _finish(  # noqa: PLR0913
    ledger: Ledger,
    report: StepReport,
    operator: Session | None,
    *,
    clock: Clock,
    start: _Start,
    plan: WindowPlan,
    fault: str | None,
) -> bool:
    """Suspend, measure the window and settle at the bound when that is safe.

    Returns True when settled. Otherwise the report is a fault and the
    reservation is left open on purpose for reconciliation.
    """
    confirmed, polls = False, 0
    if operator is not None:
        confirmed, polls = suspend_and_confirm(operator, clock)
        operator.close()
    seconds = clock.monotonic() - start.mono
    report.window = Window(
        start.wall.isoformat(),
        clock.now().isoformat(),
        seconds,
        plan.priced_window_s,
        confirmed,
        polls,
    )
    reason = fault
    if reason is None and not confirmed:
        reason = f"{WAREHOUSE} was not confirmed suspended"
    if reason is None and seconds > plan.priced_window_s:
        reason = (
            f"the measured window ran {seconds:.0f} s, past the "
            f"{plan.priced_window_s} s its bound prices"
        )
    if reason is None and report.operation is None:
        reason = "no operation to settle"
    if reason is None and report.operation is not None:
        try:
            settle(ledger, report.operation, report.reserved_micros)
        except BudgetStopError as error:
            reason = f"the settle was refused: {error}"
    if reason is not None:
        report.verdict = "fault"
        report.reason = (
            f"{reason}. The reservation {report.operation} is left open on "
            "purpose for billing reconciliation; the round ledger blocks the "
            f"next step until it is reconciled. Suspend confirmed: {confirmed}."
        )
        return False
    report.settled_micros = report.reserved_micros
    report.settle_label = SETTLE_LABEL
    return True


def run_step_a(  # noqa: C901 - one branch per ruled outcome
    *,
    ledger: Ledger,
    frozen: VerifiedSlice,
    connect: Callable[[str, str | None], SfConnection],
    clock: Clock,
) -> StepReport:
    """The reuse check: counts and sorted-row hashes against SLICE.1.

    connect(role, warehouse) opens an operator session.
    """
    report = StepReport("a")
    try:
        targets = slice_targets(frozen)
        expected = [
            arrow_table_hash(t.columns, pq.read_table(t.path)).digest for t in targets
        ]
        reserve_step(ledger, OPERATION_A, STEP_A_MICROS)
    except (StageBStop, RowHashError, OSError) as error:
        report.reason = f"nothing reserved and nothing sent: {error}"
        return report
    report.operation, report.reserved_micros = OPERATION_A, STEP_A_MICROS
    start = _Start.now(clock)
    session: Session | None = None
    fetched: list[tuple[int, list[tuple[object, ...]]]] = []
    problems: dict[str, str] = {}
    fault: str | None = None
    failure: str | None = None
    try:
        session = Session.open(
            lambda: connect(STEP_A_ROLE, WAREHOUSE),
            STEP_A_ROLE,
            "operator",
            report,
            clock=clock,
            deadline=start.mono + PLAN_A.statement_deadline_s,
        )
        check_warehouse_idle(session, allow_started=True)
        problems = _describe_problems(session, targets)
        report.notes.append(f"outside table for the deny check: {_outside(session)}")
        if problems:
            report.notes.append("a table's columns differ, so no table was read")
        for target in [] if problems else targets:
            count = _single_count(
                session.rows(
                    f"SELECT COUNT(*) FROM {target.snowflake_name}",  # noqa: S608
                    timeout=STATEMENT_TIMEOUT_S,
                ),
                target.snowflake_name,
            )
            selected = session.rows(target.select(), timeout=STATEMENT_TIMEOUT_S)
            fetched.append((count, [tuple(r.values()) for r in selected]))
    except StageBFault as error:
        fault = str(error)
    except StageBStop as error:
        failure = str(error)
    if not _finish(
        ledger, report, session, clock=clock, start=start, plan=PLAN_A, fault=fault
    ):
        if failure is not None:
            report.reason = f"{failure}. {report.reason}"
        return report
    if failure is not None:
        report.verdict, report.reason = "fail", failure
        return report
    if problems:
        report.tables = [
            TableCheck(
                t.snowflake_name,
                t.expected_rows,
                None,
                digest,
                None,
                problems.get(t.snowflake_name, "not read: another table differs"),
            )
            for t, digest in zip(targets, expected, strict=True)
        ]
        report.verdict = "fail"
        return report
    for target, digest, (count, values) in zip(targets, expected, fetched, strict=True):
        report.tables.append(_table_check(target, digest, count, values))
    passed = all(t.problem is None for t in report.tables)
    report.verdict = "pass" if passed else "fail"
    return report


def _table_check(
    target: SliceTarget,
    digest: str,
    count: int,
    values: list[tuple[object, ...]],
) -> TableCheck:
    problem: str | None = None
    actual: str | None = None
    try:
        _check_values(target, values)
        actual = warehouse_table_hash(target.columns, values).digest
    except RowHashError as error:
        problem = str(error)
    if problem is None and count != target.expected_rows:
        problem = f"counted {count} rows, not {target.expected_rows}"
    if problem is None and len(values) != count:
        problem = f"selected {len(values)} rows but counted {count}"
    if problem is None and actual != digest:
        problem = "the sorted-row hash differs from the SLICE.1 file"
    return TableCheck(
        target.snowflake_name, target.expected_rows, count, digest, actual, problem
    )


def _describe_problems(
    session: Session, targets: Sequence[SliceTarget]
) -> dict[str, str]:
    """Tables whose columns are not exactly the contract's, names and types."""
    problems = {}
    for target in targets:
        rows = _models(
            ColumnRow,
            session.rows(f"DESCRIBE TABLE {target.snowflake_name}"),
            f"DESCRIBE TABLE {target.snowflake_name}",
        )
        found = [(r.name, r.type) for r in rows]
        kinds = {r.kind for r in rows}
        if found != target.describe() or kinds != {"COLUMN"}:
            problems[target.snowflake_name] = (
                f"columns {found} (kinds {sorted(kinds)}) are not the contract's "
                f"{target.describe()}"
            )
    return problems


def _outside(session: Session) -> str:
    """The deny check's table exists, seen with no warehouse as PHARMA_DEPLOYER."""
    schema = f"{DATABASE}.{OUTSIDE_SCHEMA}"
    rows = _models(
        NamedRow,
        session.rows(f"SHOW TABLES LIKE '{OUTSIDE_TABLE}' IN SCHEMA {schema}"),
        "SHOW TABLES",
    )
    if len(_exact(rows, OUTSIDE_TABLE)) != 1:
        raise StageBStop(f"{schema}.{OUTSIDE_TABLE} was not found exactly once")
    return f"{schema}.{OUTSIDE_TABLE}"


SESSION_PARAMETERS = {"STATEMENT_TIMEOUT_IN_SECONDS": STATEMENT_TIMEOUT_S}
"""Also bounds the two pin statements, which send no timeout of their own."""


def operator_connect(
    connection: str,
    role: str,
    warehouse: str | None,
    *,
    open_: Callable[..., SfConnection] = snowflake.connector.connect,
) -> SfConnection:
    """The operator's sign-in through its connections.toml entry, as role.

    The keyword arguments override the entry, so warehouse=None names no
    warehouse even when the entry names one, and role= at login sets the step's
    exact role, so the entry's default role is never relied on. No statement is
    sent here: Session.open drops the secondary roles, checks that CURRENT_ROLE
    is this role and logs CURRENT_USER before any step statement.

    external_browser_timeout is passed because the connector's default, 120 s,
    is not below the outer timeouts. In connector 4.8.1 it bounds only an OAuth
    authorization-code sign-in. A SAML externalbrowser sign-in waits for the
    browser callback with no limit, so only the outer timeout ends that wait.
    """
    return open_(
        connection_name=connection,
        role=role,
        warehouse=warehouse,
        login_timeout=LOGIN_TIMEOUT_S,
        external_browser_timeout=LOGIN_TIMEOUT_S,
        session_parameters=dict(SESSION_PARAMETERS),
        client_session_keep_alive=False,
    )


def reader_credentials(principals: Path) -> SnowflakeCredentials:
    """The READER_PERSONA principal's env keys, signing in as READER_ROLE."""
    found = load_principals(principals)[READER_PERSONA].snowflake
    if found is None:
        raise StageBStop(
            f"principals.yaml gives {READER_PERSONA.value} no Snowflake sign-in"
        )
    return found.model_copy(update={"role": READER_ROLE})


def check_endpoint(endpoint: SnowflakeEndpoint) -> None:
    """The reader's endpoint names the planned warehouse and database."""
    if (endpoint.warehouse, endpoint.database) != (WAREHOUSE, DATABASE):
        raise StageBStop(
            f"SNOWFLAKE_WAREHOUSE and SNOWFLAKE_DATABASE must be {WAREHOUSE} and "
            f"{DATABASE}, not {endpoint.warehouse} and {endpoint.database}"
        )


def reader_connect(
    credentials: SnowflakeCredentials, endpoint: SnowflakeEndpoint
) -> SfConnection:
    """The reader's key-pair sign-in through the one shared Snowflake path.

    A 390112 renewal request stops the session rather than resend a statement.
    """
    conn = snowflake_connect(
        credentials,
        endpoint,
        STATEMENT_TIMEOUT_S,
        stop_on_renewal=True,
        login_timeout=LOGIN_TIMEOUT_S,
    )
    # snowflake_connect returns the driver's SnowflakeConnection, whose cursor
    # carries the sfqid this module records.
    return cast("SfConnection", conn)


@dataclass(frozen=True)
class PublicKey:
    """An RSA public key in PEM SubjectPublicKeyInfo form, and its fingerprint."""

    body: str
    fingerprint: str

    @classmethod
    def read(cls, path: Path) -> PublicKey:
        text = "\n".join(path.read_text(encoding="ascii").strip().splitlines())
        head, tail = "-----BEGIN PUBLIC KEY-----", "-----END PUBLIC KEY-----"
        if not (text.startswith(head) and text.endswith(tail)):
            raise StageBStop(f"{path.name} is not a PEM BEGIN PUBLIC KEY file")
        body = "".join(text[len(head) : -len(tail)].split())
        try:
            der = base64.b64decode(body, validate=True)
        except binascii.Error as error:
            raise StageBStop(f"{path.name}: the key body is not base64") from error
        if len(der) < 270 or der[0] != 0x30 or der[4:19] != _RSA_SPKI_PREFIX:
            raise StageBStop(f"{path.name} is not an RSA SubjectPublicKeyInfo key")
        digest = base64.b64encode(hashlib.sha256(der).digest()).decode()
        return cls(body, f"SHA256:{digest}")


def check_private_key(path: Path, repo: Path) -> None:
    """The reader's private key is mode 600 and outside the repository."""
    resolved = path.resolve()
    if resolved.is_relative_to(repo.resolve()):
        raise StageBStop("the reader's private key is inside the repository")
    mode = stat.S_IMODE(resolved.stat().st_mode)
    if mode != 0o600:
        raise StageBStop(f"the reader's private key has mode {mode:o}, not 600")


def reader_scope() -> ReaderScope:
    """The ten grants of the reader role. The account part is not used."""
    endpoint = SnowflakeEndpoint("<account_locator>", WAREHOUSE, DATABASE)
    return ReaderScope.snowflake(endpoint, SnowflakeNames(DEFAULT_NAMES, DATABASE))


GrantKey = tuple[str, str, str]
"""(privilege, granted_on, name), as SHOW GRANTS TO ROLE lists a grant."""


def planned_grants() -> list[tuple[GrantKey, str]]:
    """The ten reader grants: warehouse, database, schemas, then tables."""
    order = {"WAREHOUSE": 0, "DATABASE": 1, "SCHEMA": 2, "TABLE": 3}
    allowed = sorted(reader_scope().allowed, key=lambda g: (order[g[1]], g[2]))
    return [
        (key, f"GRANT {key[0]} ON {key[1]} {key[2]} TO ROLE {READER_ROLE}")
        for key in allowed
    ]


def grant_statements() -> list[str]:
    return [sql for _, sql in planned_grants()]


@dataclass
class _Made:
    """What step b has created so far, for any stop after the first CREATE."""

    role: bool = False
    user: bool = False
    role_to_user: bool = False
    grants: list[str] = field(default_factory=list)

    def text(self, *, confirmed: bool = False) -> str:
        """confirmed says the list holds only what is confirmed, as after a
        fault whose statement may have taken effect."""
        if not (self.role or self.user):
            return (
                "Nothing was confirmed created" if confirmed else "Nothing was created"
            )
        made = []
        if self.role:
            made.append(f"the role {READER_ROLE}")
        if self.user:
            held = " holding that role" if self.role_to_user else ""
            made.append(f"the user {READER_USER}{held}")
        grants = "; ".join(self.grants) if self.grants else "none"
        return (
            f"{'Confirmed' if confirmed else 'Now'} in the account: "
            f"{' and '.join(made)}, with "
            f"{len(self.grants)} of the 10 object grants ({grants}). Do not rerun "
            "step b: a rerun stops at its 'already exists' check. Cleanup follows "
            f"answer {CLEANUP_ANSWER} and needs its own release"
        )


@dataclass(frozen=True)
class GrantPrecheck:
    """One grant role's $0 precheck: None when it can run all ten grants."""

    role: str
    problem: str | None


class _GrantsRefused(Exception):  # noqa: N818 - a ruled outcome, not a bug
    """Every grant role tried was refused a GRANT after the CREATEs."""


def run_step_b(
    *,
    connect: Callable[[str, str | None], SfConnection],
    public_key: PublicKey,
) -> StepReport:
    """Create the reader role and its service user, with no warehouse.

    No ledger charge: no warehouse runs. Cloud services time is unpriced.
    Before any CREATE, a metadata precheck picks the grant role. After step b,
    the warehouse must still be suspended.
    """
    report = StepReport("b")
    sessions: list[Session] = []

    def opened(role: str, label: str) -> Session:
        session = Session.open(lambda: connect(role, None), role, label, report)
        sessions.append(session)
        return session

    try:
        observer = opened(STEP_A_ROLE, "observer")
        if not _check_no_compute(observer, report, "before"):
            return report
        check_warehouse_idle(observer)
        _run_step_b(observer, opened, report, public_key)
        _check_no_compute(observer, report, "after")
    except StageBStop as error:
        report.verdict, report.reason = "fail", str(error)
    except StageBFault as error:
        report.verdict = "fault"
        report.reason = f"{error}. Nothing was created; no reservation is held"
    finally:
        for session in sessions:
            session.close()
    return report


def _run_step_b(
    observer: Session,
    opened: Callable[[str, str], Session],
    report: StepReport,
    public_key: PublicKey,
) -> None:
    """Precheck, create, grant and check. Sets the verdict.

    The caller checks the warehouse after this returns.
    """
    granters: dict[str, Session] = {}

    def granter(role: str) -> Session:
        if role not in granters:
            granters[role] = opened(role, "granter")
        return granters[role]

    grants, checks = precheck_grant_roles(observer, granter)
    held = frozenset(() if grants is None else grants.roles)
    if grants is not None:
        report.notes.append(grants.note("grant role precheck: the operator user"))
    report.notes.extend(
        f"grant role precheck: {c.role} {'passed' if c.problem is None else c.problem}"
        for c in checks
    )
    chosen = next((c.role for c in checks if c.problem is None), None)
    if chosen is None:
        report.verdict = "stop"
        report.reason = "nothing created: no grant role passed the precheck: " + (
            "; ".join(f"{c.role}: {c.problem}" for c in checks)
        )
        return
    report.notes.append(f"grant role {chosen} chosen: the first in order that passed")
    made = _Made()
    try:
        identity = opened(IDENTITY_ROLE, "identity")
        _refuse_existing(identity)
        _create_reader(identity, public_key, made)
        used = _grant_all(
            identity, granter, chosen=chosen, held=held, made=made, report=report
        )
        _check_reader(identity, granter(used), public_key, report)
    except _GrantsRefused as error:
        report.verdict = "fault"
        report.reason = f"{error}. {made.text()}"
        return
    except StageBFault as error:
        report.verdict = "fault"
        report.reason = (
            f"{error}. No reservation: step b runs no warehouse. The statement "
            f"that faulted may also have taken effect. {made.text(confirmed=True)}"
        )
        return
    except StageBStop as error:
        report.verdict = "fail"
        report.reason = f"{error}. {made.text()}"
        return
    report.verdict = "pass"


def _quoted(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def precheck_grant_roles(
    observer: Session, granter: Callable[[str], Session]
) -> tuple[UserGrants | None, list[GrantPrecheck]]:
    """The $0 metadata precheck, in GRANT_ROLES order, up to the first pass.

    A role passes when the operator user holds it, per SHOW GRANTS TO USER, and
    it can grant on all ten objects: SECURITYADMIN through MANAGE GRANTS on the
    account and a SHOW GRANTS ON that succeeds for each object, PHARMA_DEPLOYER
    through OWNERSHIP of each object. Only role grants count as held: a row of
    no known shape is ignored, which can only fail the precheck. Returns the
    classified grants, None when they could not be read, and each result.
    """
    user = observer.user
    if user is None:
        raise StageBStop("the observer session has no CURRENT_USER")
    try:
        rows = _models(
            UserGrantRow,
            observer.rows(f"SHOW GRANTS TO USER {_quoted(user)}"),
            "GRANTS TO USER",
        )
    except StageBStop as error:
        return None, [GrantPrecheck(r, str(error)) for r in GRANT_ROLES]
    grants = UserGrants.of(rows, user)
    held = frozenset(grants.roles)
    checks: list[GrantPrecheck] = []
    for role in GRANT_ROLES:
        if role not in held:
            checks.append(
                GrantPrecheck(role, f"not held by {user} (holds {sorted(held)})")
            )
            continue
        try:
            problem = _grant_problem(granter(role), role)
        except StageBStop as error:
            problem = str(error)
        checks.append(GrantPrecheck(role, problem))
        if problem is None:
            break
    return grants, checks


def _grant_problem(session: Session, role: str) -> str | None:
    if role == "SECURITYADMIN":
        own = _models(
            RoleGrantRow,
            session.rows(f"SHOW GRANTS TO ROLE {role}"),
            "GRANTS TO ROLE",
        )
        if ("MANAGE GRANTS", "ACCOUNT") not in {
            (g.privilege, g.granted_on) for g in own
        }:
            return f"{role} does not hold MANAGE GRANTS on the account"
    objects = sorted({(on_type, name) for _, on_type, name in reader_scope().allowed})
    not_owned = []
    for on_type, name in objects:
        grants = _models(
            RoleGrantRow,
            session.rows(f"SHOW GRANTS ON {on_type} {name}"),
            "GRANTS ON",
        )
        owners = {g.grantee_name for g in grants if g.privilege == "OWNERSHIP"}
        if role != "SECURITYADMIN" and owners != {role}:
            not_owned.append(f"{on_type} {name} owned by {sorted(owners)}")
    if not_owned:
        return f"{role} does not own {len(not_owned)} objects: {'; '.join(not_owned)}"
    return None


def _create_reader(identity: Session, public_key: PublicKey, made: _Made) -> None:
    identity.rows(f"CREATE ROLE {READER_ROLE}")
    made.role = True
    create_user = (
        f"CREATE USER {READER_USER} TYPE = SERVICE RSA_PUBLIC_KEY = '{{}}' "
        f"DEFAULT_ROLE = {READER_ROLE} DEFAULT_SECONDARY_ROLES = ()"
    )
    identity.rows(
        create_user.format(public_key.body),
        shown=create_user.format(f"<key {public_key.fingerprint}>"),
    )
    made.user = True
    identity.rows(f"GRANT ROLE {READER_ROLE} TO USER {READER_USER}")
    made.role_to_user = True


def _grant_all(  # noqa: PLR0913 - the sessions, the plan and the record
    identity: Session,
    granter: Callable[[str], Session],
    *,
    chosen: str,
    held: frozenset[str],
    made: _Made,
    report: StepReport,
) -> str:
    """The ten grants as chosen. On a refusal, the next held role in order
    reads what is granted and sends only what is missing, once. Returns the
    grant role that sent the last grant."""
    try:
        for _, sql in planned_grants():
            granter(chosen).rows(sql)
            made.grants.append(sql)
    except StageBStop as error:
        first = str(error)
    else:
        return chosen
    later = GRANT_ROLES[GRANT_ROLES.index(chosen) + 1 :]
    second = next((role for role in later if role in held), None)
    if second is None:
        raise _GrantsRefused(f"{first}; no later grant role is held to switch to")
    report.notes.append(f"grant role switched from {chosen} to {second}: {first}")
    present = {g.key for g in _role_grants(granter(second))}
    try:
        for key, sql in planned_grants():
            if key in present:
                continue
            granter(second).rows(sql)
            made.grants.append(sql)
    except StageBStop as error:
        raise _GrantsRefused(f"{first}; then {error}") from error
    return second


def _role_grants(session: Session) -> list[RoleGrantRow]:
    """The reader role's grants, read as a grant role.

    SHOW GRANTS lists only objects the current role holds a privilege on, or
    every object with MANAGE GRANTS. The identity role holds neither on the
    ten objects, so live it saw none. The grant role passed the precheck:
    SECURITYADMIN through MANAGE GRANTS, PHARMA_DEPLOYER through OWNERSHIP
    of each object. So the session must be the chosen grant role.
    """
    return _models(
        RoleGrantRow,
        session.rows(f"SHOW GRANTS TO ROLE {READER_ROLE}"),
        "GRANTS TO ROLE",
    )


_NOTHING_DONE = {"b": "Nothing was created", "h": "Nothing was read"}


def _check_no_compute(
    observer: Session,
    report: StepReport,
    when: Literal["before", "after"],
    step: Literal["b", "h"] = "b",
) -> bool:
    """Before and after steps b and h: the warehouse is suspended.

    Neither step reserves, so a warehouse that is not suspended, or a state
    that cannot be read, is compute no bound priced. That is a fault. Returns
    whether the warehouse was suspended.
    """
    try:
        row = warehouse_state(observer)
    except (StageBStop, StageBFault) as error:
        problem = f"the {WAREHOUSE} state {when} step {step} could not be read: {error}"
    else:
        if row.state == "SUSPENDED" and not (row.running or row.queued):
            return True
        problem = (
            f"{WAREHOUSE} is {row.state} with {row.running} running and "
            f"{row.queued} queued {when} step {step}"
        )
    text = (
        f"{problem}: unpriced compute, needs reconciliation. Step {step} holds "
        "no reservation, so the ledger has no charge open for it"
    )
    if when == "before":
        text += f". {_NOTHING_DONE[step]}"
    report.reason = text if report.reason is None else f"{report.reason}. {text}"
    report.verdict = "fault"
    return False


def _check_role_grants(grants: list[RoleGrantRow], report: StepReport) -> None:
    """Exactly the ten keys, none with the grant option, all to the reader role.

    No OWNERSHIP may appear: the reader owns nothing. A key listed once per
    grantor, as after a grant role switch, is allowed and noted.
    """
    found = {g.key for g in grants}
    if found != reader_scope().allowed:
        raise StageBStop(
            f"{READER_ROLE} grants are not the ten: extra "
            f"{sorted(found - reader_scope().allowed)}, missing "
            f"{sorted(reader_scope().allowed - found)}"
        )
    if any(g.grant_option or g.grantee_name != READER_ROLE for g in grants):
        raise StageBStop(
            f"a {READER_ROLE} grant has the grant option or another grantee"
        )
    grantors: dict[GrantKey, list[str | None]] = {}
    for g in grants:
        grantors.setdefault(g.key, []).append(g.granted_by)
    for grant_key, by in sorted(grantors.items()):
        if len(by) == 1:
            continue
        if len(set(by)) != len(by):
            raise StageBStop(f"{grant_key} is listed twice by the same grantor {by}")
        report.notes.append(f"{grant_key} is granted once by each of {by}")


def _refuse_existing(identity: Session) -> None:
    """No reuse: neither the role nor the user may exist before the step."""
    roles = _models(
        NamedRow, identity.rows(f"SHOW ROLES LIKE '{READER_ROLE}'"), "SHOW ROLES"
    )
    if _exact(roles, READER_ROLE):
        raise StageBStop(f"the role {READER_ROLE} already exists")
    users = _models(
        NamedRow, identity.rows(f"SHOW USERS LIKE '{READER_USER}'"), "SHOW USERS"
    )
    if _exact(users, READER_USER):
        raise StageBStop(f"the user {READER_USER} already exists")


def _check_reader(
    session: Session, grants_as: Session, key: PublicKey, report: StepReport
) -> None:
    """The reader holds exactly its one role, ten grants and a key, no password.

    The role, user and ownership reads run as the identity role, which owns
    the role and the user. The ten object grants are read as grants_as, the
    grant role that sent the last grant, which can see the objects.
    """
    rows = _models(
        UserGrantRow,
        session.rows(f"SHOW GRANTS TO USER {READER_USER}"),
        "GRANTS TO USER",
    )
    grants = UserGrants.of(rows, READER_USER)
    if grants.unknown:
        raise StageBStop(
            f"{READER_USER} has {len(grants.unknown)} grant rows of no known "
            f"shape: {list(grants.unknown)}"
        )
    if grants.roles != (READER_ROLE,):
        raise StageBStop(f"{READER_USER} holds roles {list(grants.roles)}")
    report.notes.append(grants.note(READER_USER))
    holders = _models(
        RoleHolderRow,
        session.rows(f"SHOW GRANTS OF ROLE {READER_ROLE}"),
        "GRANTS OF ROLE",
    )
    if [(r.granted_to, r.grantee_name) for r in holders] != [("USER", READER_USER)]:
        raise StageBStop(
            f"{READER_ROLE} is held by "
            f"{[(r.granted_to, r.grantee_name) for r in holders]}"
        )
    _check_role_grants(_role_grants(grants_as), report)
    owners = _models(
        RoleGrantRow,
        session.rows(f"SHOW GRANTS ON ROLE {READER_ROLE}"),
        "GRANTS ON ROLE",
    )
    if [(g.privilege, g.granted_to, g.grantee_name) for g in owners] != [
        ("OWNERSHIP", "ROLE", IDENTITY_ROLE)
    ]:
        raise StageBStop(
            f"{READER_ROLE} grants on it: "
            f"{[(g.privilege, g.grantee_name) for g in owners]}"
        )
    users = _exact(
        _models(UserRow, session.rows(f"SHOW USERS LIKE '{READER_USER}'"), "USERS"),
        READER_USER,
    )
    if len(users) != 1:
        raise StageBStop(f"{READER_USER} was not found exactly once")
    user = users[0]
    if (
        user.type != "SERVICE"
        or user.disabled
        or user.has_password
        or not user.has_rsa_public_key
        or user.default_role != READER_ROLE
        or user.default_secondary_roles != "[]"
    ):
        raise StageBStop(f"{READER_USER} is not a keyed SERVICE user: {user}")
    properties = {
        p.property: p.value
        for p in _models(
            PropertyRow, session.rows(f"DESC USER {READER_USER}"), "DESC USER"
        )
    }
    if properties.get("RSA_PUBLIC_KEY_FP") != key.fingerprint:
        raise StageBStop(f"{READER_USER}'s key fingerprint is not the planned key")


def run_step_c(
    *,
    ledger: Ledger,
    frozen: VerifiedSlice,
    connect: Callable[[str, str | None], SfConnection],
    connect_reader: Callable[[], SfConnection],
    clock: Clock,
) -> StepReport:
    """As the reader: the outside-table refusal, the four counts, the role refusal.

    The deny check runs in the ruled order. Step a confirmed the outside table
    exists. Here the reader's SELECT on it must fail with errno 2003, and then
    a SELECT on each of the four tables in the same session must succeed.
    USE ROLE PHARMA_DATA_READER must fail with errno 3013.
    """
    report = StepReport("c")
    try:
        targets = slice_targets(frozen)
        reserve_step(ledger, OPERATION_C, STEP_C_MICROS)
    except StageBStop as error:
        report.reason = f"nothing reserved and nothing sent: {error}"
        return report
    report.operation, report.reserved_micros = OPERATION_C, STEP_C_MICROS
    start = _Start.now(clock)
    deadline = start.mono + PLAN_C.statement_deadline_s
    operator: Session | None = None
    reader: Session | None = None
    fault: str | None = None
    failure: str | None = None
    try:
        operator = Session.open(
            lambda: connect(STEP_A_ROLE, WAREHOUSE),
            STEP_A_ROLE,
            "operator",
            report,
            clock=clock,
            deadline=deadline,
        )
        check_warehouse_idle(operator, allow_started=True)
        reader = Session.open(
            connect_reader,
            READER_ROLE,
            "reader",
            report,
            clock=clock,
            deadline=deadline,
            user=READER_USER,
        )
        outside = f"{DATABASE}.{OUTSIDE_SCHEMA}.{OUTSIDE_TABLE}"
        deny = f"SELECT COUNT(*) FROM {outside}"  # noqa: S608
        reader.refused(deny, ERRNO_NOT_AUTHORIZED)
        for target in targets:
            count = _single_count(
                reader.rows(
                    f"SELECT COUNT(*) FROM {target.snowflake_name}",  # noqa: S608
                    timeout=STATEMENT_TIMEOUT_S,
                ),
                target.snowflake_name,
            )
            report.tables.append(_count_check(target, count))
        reader.refused(f"USE ROLE {REFUSED_ROLE}", ERRNO_ROLE_NOT_GRANTED)
    except StageBFault as error:
        fault = str(error)
    except StageBStop as error:
        failure = str(error)
    finally:
        if reader is not None:
            reader.close()
    if not _finish(
        ledger, report, operator, clock=clock, start=start, plan=PLAN_C, fault=fault
    ):
        if failure is not None:
            report.reason = f"{failure}. {report.reason}"
        return report
    if failure is not None:
        report.verdict, report.reason = "fail", failure
        return report
    passed = all(t.problem is None for t in report.tables)
    report.verdict = "pass" if passed else "fail"
    return report


def _count_check(target: SliceTarget, count: int) -> TableCheck:
    problem = (
        None
        if count == target.expected_rows
        else f"counted {count} rows, not {target.expected_rows}"
    )
    return TableCheck(
        target.snowflake_name, target.expected_rows, count, None, None, problem
    )


# --- step h: the Q10 (c) hierarchy recording read ------------------------------


@dataclass(frozen=True)
class StepH:
    """Step h's report and, when the record half passed, the fixture to write."""

    report: StepReport
    fixture: HierarchyFixture | None


_HIDDEN = (
    "the step's record would name the session's account, so it holds no text "
    "from the read and no fixture is written"
)


def session_account(session: Session) -> SessionAccount:
    """CURRENT_ACCOUNT() and CURRENT_ACCOUNT_NAME(), never shown.

    demo.read_session_account through the logged session. A read of any other
    shape stops, and the error gives the shape only.
    """
    try:
        return read_session_account(session.rows)
    except GrantScopeError as error:
        raise StageBStop(str(error)) from None


def _hierarchy_verdict(
    recording: HierarchyRecording, report: StepReport
) -> tuple[Literal["pass", "stop"], str | None]:
    """The check half, after the rows are safe to write. Notes the roles the
    read reaches but lists no grants for (R4), whenever the links hold."""
    scope = reader_scope()
    try:
        read = link_hierarchy_grants(recording, scope=scope, reader=READER_ROLE)
    except GrantScopeError as error:
        return "stop", str(error)
    report.notes.append(f"held, no grants listed: {', '.join(read.held_no_grants)}")
    report.notes.append(f"linked shares: {', '.join(read.shares)}")
    try:
        check_hierarchy_grants(
            scope, read, ACCEPTED_GRANTS, ACCEPTED_ROLES, ACCEPTED_SHARE_GRANTS
        )
    except GrantScopeError as error:
        return "stop", str(error)
    return "pass", None


def _record_hierarchy(
    reader: Session, report: StepReport, account: SessionAccount
) -> HierarchyFixture | None:
    try:
        recording = record_hierarchy_read(
            reader.rows, account=account, reader=READER_ROLE
        )
    except GrantScopeError as error:
        report.verdict, report.reason = "stop", str(error)
        return None
    report.notes.append(
        f"recorded {len(recording.rows)} rows and {len(recording.databases)} databases"
    )
    verdict, reason = _hierarchy_verdict(recording, report)
    report.verdict, report.reason = verdict, reason
    fixture = HierarchyFixture(
        source=f"{HIERARCHY_SQL} and {DATABASES_SQL}, Stage B step h, as {READER_USER}",
        rows=list(recording.rows),
        databases=list(recording.databases),
        verdict=verdict,
        reason=reason,
    )
    return fixture


def _hidden(step: StepH, account: SessionAccount | None) -> StepH:
    """rvq B: nothing that names either account value leaves the step."""
    if account is None:
        return step
    texts = [json.dumps(asdict(step.report), default=str)]
    if step.fixture is not None:
        texts.append(step.fixture.model_dump_json())
    if not any(account.named_in(text) for text in texts):
        return step
    verdict: Verdict = "fault" if step.report.verdict == "fault" else "stop"
    return StepH(StepReport("h", verdict=verdict, reason=_HIDDEN), None)


def run_step_h(*, connect_reader: Callable[[], SfConnection]) -> StepH:
    """As the reader: record the hierarchy grants, then check them.

    Reserves nothing and needs no warehouse: the warehouse must be suspended
    before and after. The rows are recorded, the account placed and scanned,
    before the type, completeness, link and acceptance checks run, so a check
    that stops still leaves its rows. A refusal stops at exit 3. The account
    is read first, so even a failed hierarchy read is scanned for it.
    """
    report = StepReport("h")
    try:
        reader = Session.open(
            connect_reader, READER_ROLE, "reader", report, user=READER_USER
        )
    except StageBStop as error:
        report.reason = f"nothing read: {error}"
        return StepH(report, None)
    except StageBFault as error:
        report.verdict, report.reason = "fault", f"nothing read: {error}"
        return StepH(report, None)
    account: SessionAccount | None = None
    fixture: HierarchyFixture | None = None
    try:
        if not _check_no_compute(reader, report, "before", "h"):
            return StepH(report, None)
        try:
            account = session_account(reader)
            fixture = _record_hierarchy(reader, report, account)
        except StageBStop as error:
            report.verdict, report.reason = "stop", str(error)
        except StageBFault as error:
            report.verdict, report.reason = "fault", str(error)
        _check_no_compute(reader, report, "after", "h")
    finally:
        reader.close()
    return _hidden(StepH(report, fixture), account)
