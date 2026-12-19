"""Stage B on Azure Databricks: reuse check, Q1 reader setup and access checks.

Three steps, each released on its own:

a. ``reuse``: the operator reads the four Q1 tables in ``pharma_demo`` on the
   bench warehouse. Each statement names the contract columns in contract
   order. The row count and ``warehouse_table_hash`` of each table must equal
   the frozen slice file's. Bound $1.17.
b. ``reader``: the operator creates the reader service principal, writes its
   OAuth secret to a new file outside the repository, adds the exact grants
   and reads them back. No warehouse statement runs. $0.
c. ``access``: the reader runs four allowed reads, whose counts must match the
   slice, and two reads that must be refused. Bound $0.94.

Steps a and c reserve their full bound on the round ledger first, try each
statement once, stop the bench warehouse and settle at the bound. A step that
stops after the reservation, or whose warehouse stop is not confirmed, stays
unsettled, so the ledger blocks the next step. Results hold matches and
mismatches only, never row values, counts or secrets.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol, cast

import pyarrow.parquet as pq
from databricks import sql as dbsql
from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config, oauth_service_principal
from databricks.sdk.service.catalog import PermissionsChange, Privilege
from databricks.sdk.service.sql import (
    State,
    WarehouseAccessControlRequest,
    WarehousePermissionLevel,
)

from pharma_eval import budget
from pharma_eval.budget import BudgetStopError, Ledger, Service
from pharma_eval.q1_slice import SLICE_TABLES, SliceTable, VerifiedSlice
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    SHARED_WAREHOUSE,
    OneAttemptClock,
    confirm_reader,
    pin_no_resend,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import DatabricksCredentials
from pharma_load.content_hash import (
    RowHashError,
    arrow_table_hash,
    warehouse_table_hash,
)
from pharma_settings import read_env_file
from pharma_settings.databricks_profiles import ProfileError, read_profile

ROUND_CAP_MICROS = 25_000_000
"""The DEMO round's Databricks cap, Gateway included."""
REUSE_BOUND_MICROS = 1_170_000
ACCESS_BOUND_MICROS = 940_000
SETTLED_AS = "bound, not metered"

READER_NAME = "pharma-sp-q1-market-access"
CATALOG = "pharma_demo"
CLIENT_ID_KEY = "PHARMA_DBX_Q1_READER_CLIENT_ID"
# Env key names, not secrets.
CLIENT_SECRET_KEY = "PHARMA_DBX_Q1_READER_CLIENT_SECRET"  # noqa: S105
SECRET_EXPIRES_KEY = "PHARMA_DBX_Q1_READER_SECRET_EXPIRES"  # noqa: S105

REFUSED_TABLES = ("pharma_demo.core.account", "pharma_demo.mart.pyr_shr_wk")
"""One table in a granted schema and one in a schema the reader cannot use."""
REFUSAL_CLASSES = frozenset({"INSUFFICIENT_PERMISSIONS", "PERMISSION_DENIED"})
"""The Databricks error classes that count as a refused read."""

FETCH_ROWS = 50_000
STOP_TIMEOUT = timedelta(minutes=10)
_WAREHOUSE_ID_CHARS = frozenset("0123456789abcdef")
_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")

Committed = Callable[[Ledger, Service], int]
"""budget.committed_micros: settled charges plus open reservations."""
OpenServices = Callable[[Ledger], frozenset[Service]]
"""The services that hold an unsettled charge on the ledger."""

OTHER_LEG_OPEN = (
    "another leg holds an open charge on the round ledger; wait for it to "
    "settle and run this step again; this is not a ledger fault"
)


class StageBError(Exception):
    """A Stage B check failed. The step stops and the message says why."""


# Ports. The live adapters below wrap the SDK and SQL connector; tests use fakes.


class Cursor(Protocol):
    @property
    def description(self) -> Sequence[Sequence[object]] | None: ...

    def execute(self, operation: str) -> object: ...

    def fetchmany(self, size: int) -> Sequence[Sequence[object]]: ...

    def close(self) -> None: ...


class Connection(Protocol):
    def cursor(self) -> Cursor: ...

    def close(self) -> None: ...


class Warehouses(Protocol):
    def stop(self, warehouse_id: str) -> None:
        """Stop the warehouse. Returns only once it reports STOPPED."""
        ...


@dataclass(frozen=True)
class Principal:
    scim_id: str
    application_id: str


@dataclass(frozen=True)
class Secret:
    value: str
    expires: str


class ReaderAdmin(Protocol):
    def principals_named(self, name: str) -> list[Principal]: ...

    def create_principal(self, name: str) -> Principal: ...

    def create_secret(self, principal: Principal, lifetime_s: int) -> Secret: ...

    def grant(
        self, securable: str, full_name: str, application_id: str, privilege: str
    ) -> None: ...

    def direct_privileges(
        self, securable: str, full_name: str, application_id: str
    ) -> frozenset[str]: ...

    def grant_warehouse_use(self, warehouse_id: str, application_id: str) -> None: ...

    def warehouse_levels(
        self, warehouse_id: str, application_id: str
    ) -> frozenset[str]: ...


Log = Callable[[str], None]
Now = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


# Values.


@dataclass(frozen=True)
class StageBTarget:
    """The bench warehouse and the reuse catalog. Checked before any call."""

    host: str
    warehouse_id: str

    def __post_init__(self) -> None:
        if (
            len(self.warehouse_id) != 16
            or not set(self.warehouse_id) <= _WAREHOUSE_ID_CHARS
            or self.warehouse_id == SHARED_WAREHOUSE
        ):
            raise ConfigError(f"Stage B cannot run on warehouse {self.warehouse_id!r}")
        if not self.host or "/" in self.host or ":" in self.host:
            raise ConfigError(f"the host {self.host!r} is not a bare host name")

    @property
    def url(self) -> str:
        return f"https://{self.host}"

    @property
    def http_path(self) -> str:
        return f"/sql/1.0/warehouses/{self.warehouse_id}"


@dataclass(frozen=True)
class RoundBudget:
    """The DEMO round ledger and its Databricks cap."""

    ledger: Ledger
    open_services: OpenServices
    committed: Committed = budget.committed_micros

    def reserve(self, step: str, ceiling_micros: int) -> str:
        """Reserve the step's full bound under a new operation id.

        The legs share one ledger and reserve refuses while any charge is
        open, so an open Snowflake charge gets its own stop text.
        """
        if Service.SNOWFLAKE_SQL in self.open_services(self.ledger):
            raise BudgetStopError(OTHER_LEG_OPEN)
        if (
            self.committed(self.ledger, Service.DATABRICKS_SQL) + ceiling_micros
            > ROUND_CAP_MICROS
        ):
            raise BudgetStopError(
                f"stage B {step} would take the Databricks round past "
                f"${ROUND_CAP_MICROS / 1_000_000:.2f}"
            )
        operation = f"stage-b-azure-{step}-{uuid.uuid4()}"
        budget.reserve(self.ledger, operation, Service.DATABRICKS_SQL, ceiling_micros)
        return operation

    def settle(self, operation: str, ceiling_micros: int) -> None:
        budget.settle(self.ledger, operation, ceiling_micros)


@dataclass(frozen=True)
class WarehouseWindow:
    """From just before the connection opened until the stop was confirmed."""

    opened: datetime
    stopped: datetime

    @property
    def seconds(self) -> float:
        return (self.stopped - self.opened).total_seconds()


@dataclass(frozen=True)
class Spend:
    operation: str
    reserved_micros: int
    settled_micros: int
    settled_as: str
    window: WarehouseWindow


@dataclass(frozen=True)
class TableReuse:
    fq_name: str
    columns_match: bool
    count_match: bool
    hash_match: bool

    @property
    def ok(self) -> bool:
        return self.columns_match and self.count_match and self.hash_match


@dataclass(frozen=True)
class ReuseResult:
    tables: tuple[TableReuse, ...]
    spend: Spend

    @property
    def reusable(self) -> bool:
        return len(self.tables) == 4 and all(t.ok for t in self.tables)


@dataclass(frozen=True)
class GrantCheck:
    securable: str
    full_name: str
    privilege: str
    exact: bool
    """The reader holds exactly this privilege here, directly."""


@dataclass(frozen=True)
class ReaderResult:
    display_name: str
    application_id: str
    secret_file: Path
    secret_expires: str
    grants: tuple[GrantCheck, ...]
    warehouse_use_exact: bool

    @property
    def exact(self) -> bool:
        return self.warehouse_use_exact and all(g.exact for g in self.grants)


@dataclass(frozen=True)
class AccessCheck:
    fq_name: str
    expected: Literal["allowed", "refused"]
    outcome: Literal["allowed", "refused"]
    count_match: bool | None
    """For an allowed read: whether count(*) equals the slice's count."""

    @property
    def ok(self) -> bool:
        return self.outcome == self.expected and self.count_match is not False


@dataclass(frozen=True)
class AccessResult:
    checks: tuple[AccessCheck, ...]
    spend: Spend

    @property
    def isolated(self) -> bool:
        return len(self.checks) == 6 and all(c.ok for c in self.checks)


# Statements.


def _quoted(name: str) -> str:
    """A backquoted identifier. Only lower-case letters, digits and _ pass."""
    if not name or not set(name) <= _NAME_CHARS:
        raise ConfigError(f"{name!r} is not a plain lower-case identifier")
    return f"`{name}`"


def _table(fq_name: str) -> str:
    parts = fq_name.split(".")
    if len(parts) != 3 or parts[0] != CATALOG:
        raise ConfigError(f"{fq_name!r} is not a {CATALOG} table")
    return ".".join(_quoted(p) for p in parts)


def columns_of(table: SliceTable) -> tuple[tuple[str, str], ...]:
    """The contract's (name, type) list in contract order."""
    return tuple((c.name, c.type) for c in table.columns)


def reuse_statement(table: SliceTable) -> str:
    """The table's contract columns, named in contract order. Never SELECT *."""
    names = ", ".join(_quoted(name) for name, _ in columns_of(table))
    return f"SELECT {names} FROM {_table(table.fq_name)}"  # noqa: S608 - names pass _quoted.


def count_statement(fq_name: str) -> str:
    return f"SELECT count(*) FROM {_table(fq_name)}"  # noqa: S608 - names pass _quoted.


def probe_statement(fq_name: str) -> str:
    """A read that returns at most one constant, so no table value comes back."""
    return f"SELECT 1 FROM {_table(fq_name)} LIMIT 1"  # noqa: S608 - names pass _quoted.


def _rows(cursor: Cursor) -> Iterator[Sequence[object]]:
    while batch := cursor.fetchmany(FETCH_ROWS):
        yield from batch


def _description_names(cursor: Cursor) -> tuple[str, ...]:
    if cursor.description is None:
        raise InfraError("the warehouse returned no column description")
    return tuple(str(column[0]) for column in cursor.description)


# Step a: reuse check.


def check_table(cursor: Cursor, table: SliceTable, parquet: Path) -> TableReuse:
    """Compare one warehouse table with its frozen slice file."""
    columns = columns_of(table)
    cursor.execute(reuse_statement(table))
    columns_match = _description_names(cursor) == tuple(n for n, _ in columns)
    expected = arrow_table_hash(columns, pq.read_table(parquet))
    try:
        found = warehouse_table_hash(columns, _rows(cursor))
    except RowHashError:
        # A value the contract type cannot hold. Drain nothing more: the
        # session closes at the end of the step.
        return TableReuse(table.fq_name, columns_match, False, False)
    return TableReuse(
        fq_name=table.fq_name,
        columns_match=columns_match,
        count_match=found.row_count == table.row_count == expected.row_count,
        hash_match=found.digest == expected.digest,
    )


@dataclass(frozen=True)
class WindowPorts:
    """What a paid step needs: the ledger, one session and the warehouse stop."""

    target: StageBTarget
    funds: RoundBudget
    connect: Callable[[], Connection]
    warehouses: Warehouses
    log: Log
    now: Now = _now


def _windowed[T](
    ports: WindowPorts, step: str, bound: int, work: Callable[[Cursor], T]
) -> tuple[T, Spend]:
    """Reserve, open one session, run ``work``, close, stop the warehouse, settle.

    Any exception after the reservation leaves it unsettled and propagates.
    """
    log, warehouse_id = ports.log, ports.target.warehouse_id
    operation = ports.funds.reserve(step, bound)
    log(f"{step} reserved micros={bound}")
    opened = ports.now()
    try:
        conn = ports.connect()
        try:
            cursor = conn.cursor()
            try:
                result = work(cursor)
            finally:
                cursor.close()
        finally:
            conn.close()
    except BaseException:
        # The reservation stays open. Stop the warehouse anyway, so no idle
        # compute is left; a failed stop is logged and the first error raised.
        try:
            ports.warehouses.stop(warehouse_id)
            log(f"{step} stopped early; warehouse stopped; reservation unsettled")
        except Exception as stop_error:  # noqa: BLE001 - the first error must win.
            log(f"{step} stopped early; warehouse stop failed: {stop_error}")
        raise
    ports.warehouses.stop(warehouse_id)
    window = WarehouseWindow(opened, ports.now())
    log(f"{step} warehouse stopped window_s={window.seconds:.0f}")
    ports.funds.settle(operation, bound)
    log(f"{step} settled micros={bound} as={SETTLED_AS!r}")
    return result, Spend(operation, bound, bound, SETTLED_AS, window)


def run_reuse(ports: WindowPorts, slice_: VerifiedSlice) -> ReuseResult:
    """Step a. Reads as the operator; matches and mismatches only."""
    files = slice_.files()
    if tuple(t.fq_name for t, _ in files) != SLICE_TABLES:
        raise StageBError("the slice does not hold the four Q1 tables in order")
    for table, _ in files:
        reuse_statement(table)  # refuse a bad name before any reservation

    def work(cursor: Cursor) -> tuple[TableReuse, ...]:
        checks = []
        for table, parquet in files:
            check = check_table(cursor, table, parquet)
            ports.log(f"reuse {table.fq_name} {'match' if check.ok else 'mismatch'}")
            checks.append(check)
        return tuple(checks)

    tables, spend = _windowed(ports, "reuse", REUSE_BOUND_MICROS, work)
    return ReuseResult(tables, spend)


# Step b: reader principal, secret and grants.


def expected_grants(slice_: VerifiedSlice) -> tuple[tuple[str, str, str], ...]:
    """(securable, full name, privilege): the catalog, four schemas, four tables."""
    tables = [t.fq_name for t, _ in slice_.files()]
    schemas = list(dict.fromkeys(name.rsplit(".", 1)[0] for name in tables))
    if tuple(tables) != SLICE_TABLES or len(schemas) != 4:
        raise StageBError("the slice does not name four tables in four schemas")
    for name in tables:
        _table(name)
    return (
        ("catalog", CATALOG, Privilege.USE_CATALOG.value),
        *(("schema", s, Privilege.USE_SCHEMA.value) for s in schemas),
        *(("table", t, Privilege.SELECT.value) for t in tables),
    )


def _inside(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def check_secret_path(path: Path, *, repo_root: Path) -> None:
    """The secret file must be new, absolute and outside the repository."""
    if not path.is_absolute():
        raise ConfigError(f"the secret file {path} is not an absolute path")
    if _inside(path, repo_root):
        raise ConfigError(f"the secret file {path} is inside the repository")
    if path.exists():
        raise ConfigError(f"the secret file {path} already exists")
    if not path.parent.is_dir():
        raise ConfigError(f"the secret file's folder {path.parent} does not exist")


def open_secret_file(path: Path, *, repo_root: Path) -> int:
    """Create the secret file, mode 600, and never over an existing one."""
    check_secret_path(path, repo_root=repo_root)
    try:
        return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise ConfigError(f"the secret file {path} already exists") from exc
    except OSError as exc:
        raise ConfigError(f"cannot create the secret file {path}: {exc}") from exc


def _env_line(key: str, value: str) -> str:
    if any(ch in value for ch in '\n\r"\\'):
        raise InfraError(f"the value for {key} cannot be written as one line")
    return f'{key}="{value}"\n'


def run_reader(  # noqa: PLR0913
    *,
    target: StageBTarget,
    slice_: VerifiedSlice,
    admin: ReaderAdmin,
    secret_file: Path,
    secret_lifetime_s: int,
    repo_root: Path,
    log: Log,
) -> ReaderResult:
    """Step b. Creates the reader, writes its secret, adds and reads its grants.

    A bad secret path or an existing principal of that name stops the step
    before anything is created. The secret file is created before the
    principal. A stop after that leaves what was done; the log names each
    action.
    """
    if secret_lifetime_s <= 0:
        raise ConfigError("the secret lifetime must be a positive number of seconds")
    grants = expected_grants(slice_)
    check_secret_path(secret_file, repo_root=repo_root)
    if found := admin.principals_named(READER_NAME):
        raise StageBError(
            f"{len(found)} service principals are already named {READER_NAME}"
        )
    fd = open_secret_file(secret_file, repo_root=repo_root)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        principal = admin.create_principal(READER_NAME)
        log("reader created; its application id goes only to the secret file")
        secret = admin.create_secret(principal, secret_lifetime_s)
        stream.write(_env_line(CLIENT_ID_KEY, principal.application_id))
        stream.write(_env_line(CLIENT_SECRET_KEY, secret.value))
        stream.write(_env_line(SECRET_EXPIRES_KEY, secret.expires))
        stream.flush()
        os.fsync(stream.fileno())
        log(f"reader secret written expires={secret.expires}")
    for securable, full_name, privilege in grants:
        admin.grant(securable, full_name, principal.application_id, privilege)
        log(f"reader granted {privilege} on {securable} {full_name}")
    admin.grant_warehouse_use(target.warehouse_id, principal.application_id)
    log(f"reader granted CAN_USE on warehouse {target.warehouse_id}")
    checks = tuple(
        GrantCheck(
            securable,
            full_name,
            privilege,
            admin.direct_privileges(securable, full_name, principal.application_id)
            == {privilege},
        )
        for securable, full_name, privilege in grants
    )
    levels = admin.warehouse_levels(target.warehouse_id, principal.application_id)
    result = ReaderResult(
        display_name=READER_NAME,
        application_id=principal.application_id,
        secret_file=secret_file,
        secret_expires=secret.expires,
        grants=checks,
        warehouse_use_exact=levels == {WarehousePermissionLevel.CAN_USE.value},
    )
    log(f"reader grants {'exact' if result.exact else 'NOT exact'}")
    return result


# Step c: allowed and refused reads as the reader.


def refusal_class(exc: Exception) -> str | None:
    """The bracketed Databricks error class that starts the message, if any."""
    message = str(getattr(exc, "message", None) or exc).lstrip()
    if not message.startswith("["):
        return None
    name, closed, _ = message[1:].partition("]")
    return name if closed else None


def check_access(
    cursor: Cursor,
    slice_: VerifiedSlice,
    *,
    refused_errors: tuple[type[Exception], ...],
    log: Log,
) -> tuple[AccessCheck, ...]:
    """Four counts that must match the slice, then two reads that must fail.

    A refused read must fail with a permission error class. Any other error
    stops the step, because the check would not show what it claims.
    """
    checks: list[AccessCheck] = []
    for table, _ in slice_.files():
        cursor.execute(count_statement(table.fq_name))
        rows = cursor.fetchmany(2)
        count = rows[0][0] if len(rows) == 1 and len(rows[0]) == 1 else None
        if type(count) is not int:
            raise InfraError(f"count(*) on {table.fq_name} returned no single number")
        check = AccessCheck(
            table.fq_name, "allowed", "allowed", count == table.row_count
        )
        verdict = "match" if check.ok else "mismatch"
        log(f"access {table.fq_name} allowed count {verdict}")
        checks.append(check)
    for fq_name in REFUSED_TABLES:
        try:
            cursor.execute(probe_statement(fq_name))
            cursor.fetchmany(1)
        except refused_errors as exc:
            if (name := refusal_class(exc)) not in REFUSAL_CLASSES:
                raise StageBError(
                    f"the read of {fq_name} failed with {name or 'no error class'}, "
                    "not a permission error"
                ) from exc
            outcome: Literal["allowed", "refused"] = "refused"
        else:
            outcome = "allowed"
        log(f"access {fq_name} {outcome} (expected refused)")
        checks.append(AccessCheck(fq_name, "refused", outcome, None))
    return tuple(checks)


def run_access(
    ports: WindowPorts,
    slice_: VerifiedSlice,
    refused_errors: tuple[type[Exception], ...],
) -> AccessResult:
    """Step c. ``connect`` must sign in as the reader and confirm it first."""
    for table, _ in slice_.files():
        count_statement(table.fq_name)
    for fq_name in REFUSED_TABLES:
        probe_statement(fq_name)
    checks, spend = _windowed(
        ports,
        "access",
        ACCESS_BOUND_MICROS,
        lambda cursor: check_access(
            cursor, slice_, refused_errors=refused_errors, log=ports.log
        ),
    )
    return AccessResult(checks, spend)


# Live adapters. Each SDK call is tried once; the clients carry OneAttemptClock.


class SdkWarehouses:
    """warehouses.stop, waiting until the warehouse reports STOPPED."""

    def __init__(self, client: WorkspaceClient) -> None:
        self._client = client

    def stop(self, warehouse_id: str) -> None:
        if warehouse_id == SHARED_WAREHOUSE:
            raise ConfigError("Stage B never stops the shared warehouse")
        try:
            info = self._client.warehouses.stop(warehouse_id).result(
                timeout=STOP_TIMEOUT
            )
        except Exception as exc:
            raise InfraError("the warehouse stop was not confirmed") from exc
        if info.state != State.STOPPED:
            raise InfraError(f"the warehouse reports {info.state} after the stop")


class SdkReaderAdmin:
    """The operator's workspace client, for step b only."""

    def __init__(self, client: WorkspaceClient) -> None:
        self._client = client

    def principals_named(self, name: str) -> list[Principal]:
        found = self._client.service_principals.list(
            filter=f'displayName eq "{name}"', attributes="id,applicationId"
        )
        return [Principal(p.id or "", p.application_id or "") for p in found]

    def create_principal(self, name: str) -> Principal:
        made = self._client.service_principals.create(display_name=name, active=True)
        if not made.id or not made.application_id:
            raise InfraError("the new service principal has no id or application id")
        return Principal(made.id, made.application_id)

    def create_secret(self, principal: Principal, lifetime_s: int) -> Secret:
        made = self._client.service_principal_secrets_proxy.create(
            principal.scim_id, lifetime=f"{lifetime_s}s"
        )
        if not made.secret or not made.expire_time:
            raise InfraError("the new OAuth secret has no value or expiry")
        return Secret(made.secret, made.expire_time)

    def grant(
        self, securable: str, full_name: str, application_id: str, privilege: str
    ) -> None:
        self._client.grants.update(
            securable,
            full_name,
            changes=[
                PermissionsChange(principal=application_id, add=[Privilege(privilege)])
            ],
        )

    def direct_privileges(
        self, securable: str, full_name: str, application_id: str
    ) -> frozenset[str]:
        got = self._client.grants.get(securable, full_name, principal=application_id)
        return frozenset(
            p.value
            for a in got.privilege_assignments or []
            if a.principal == application_id
            for p in a.privileges or []
        )

    def grant_warehouse_use(self, warehouse_id: str, application_id: str) -> None:
        if warehouse_id == SHARED_WAREHOUSE:
            raise ConfigError("Stage B never changes the shared warehouse")
        self._client.warehouses.update_permissions(
            warehouse_id,
            access_control_list=[
                WarehouseAccessControlRequest(
                    service_principal_name=application_id,
                    permission_level=WarehousePermissionLevel.CAN_USE,
                )
            ],
        )

    def warehouse_levels(
        self, warehouse_id: str, application_id: str
    ) -> frozenset[str]:
        got = self._client.warehouses.get_permissions(warehouse_id)
        return frozenset(
            p.permission_level.value
            for entry in got.access_control_list or []
            if entry.service_principal_name == application_id
            for p in entry.all_permissions or []
            if p.permission_level is not None
        )


STATEMENT_TIMEOUT_S = 180
"""The per-statement limit the step bounds were priced with."""


def operator_config(target: StageBTarget, profile: str, path: Path) -> Config:
    """The operator's CLI profile, refused unless it names the target workspace."""
    try:
        found = read_profile(path, profile)
    except ProfileError as exc:
        raise ConfigError(f"Databricks profile {profile}: {exc}") from exc
    if (found.host or "").rstrip("/") != target.url:
        raise ConfigError(
            f"Databricks profile {profile} is for another workspace than {target.host}"
        )
    return Config(
        host=target.url,
        profile=profile,
        auth_type="databricks-cli",
        clock=OneAttemptClock(),
    )


def _sql_connect(
    target: StageBTarget, credentials_provider: Callable[[], object]
) -> Connection:
    conn = dbsql.connect(
        server_hostname=target.host,
        http_path=target.http_path,
        credentials_provider=credentials_provider,
        session_configuration={"STATEMENT_TIMEOUT": str(STATEMENT_TIMEOUT_S)},
        # One Thrift attempt and no telemetry; pin_no_resend closes the rest.
        _retry_stop_after_attempts_count=1,
        _retry_dangerous_codes=[],
        _respect_server_retry_after_header=True,
        enable_telemetry=False,
    )
    pin_no_resend(conn)
    return cast(Connection, conn)


def operator_connect(target: StageBTarget, config: Config) -> Callable[[], Connection]:
    """A SQL session as the operator on the bench warehouse, for step a."""
    return lambda: _sql_connect(target, lambda: config.authenticate)


def reader_application_id(secret_file: Path) -> uuid.UUID:
    """The reader's application id from the step b file. The secret is not read."""
    env = read_env_file(secret_file)
    try:
        return uuid.UUID(
            DatabricksCredentials(CLIENT_ID_KEY, CLIENT_SECRET_KEY).client_id(env)
        )
    except ValueError as exc:
        raise ConfigError(f"{CLIENT_ID_KEY} in {secret_file} is not a UUID") from exc


def reader_connect(target: StageBTarget, secret_file: Path) -> Callable[[], Connection]:
    """A SQL session as the reader, opened only after SCIM Me names the reader."""

    def connect() -> Connection:
        env = read_env_file(secret_file)
        reader = reader_application_id(secret_file)
        config = DatabricksCredentials(CLIENT_ID_KEY, CLIENT_SECRET_KEY).sdk_config(
            target.url, env=env, clock=OneAttemptClock()
        )
        confirm_reader(config, reader)
        return _sql_connect(target, lambda: oauth_service_principal(config))

    return connect


REFUSED_ERRORS: tuple[type[Exception], ...] = (dbsql.exc.ServerOperationError,)
"""The connector error a refused read raises."""
