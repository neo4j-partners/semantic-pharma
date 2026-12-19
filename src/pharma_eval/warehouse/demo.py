"""The demo W path: four tables, one physical submission, one pinned session.

DEMO.2 and DEMO.3. OneSubmission wraps a warehouse backend for one attempt.
It lets exactly one statement reach the driver, and only one that reads the
four Q1 tables. The two factories build sessions that cannot resend a
statement: on Azure Databricks the driver's retry policy is pinned to zero
resends, and on Snowflake the task statement is sent with retries off and the
session is pinned to one role.
"""

from __future__ import annotations

import contextlib
import math
import re
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import sqlglot
from databricks import sql as dbsql
from databricks.sdk import WorkspaceClient
from databricks.sdk.clock import Clock
from databricks.sdk.core import Config, oauth_service_principal
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.serving import ServingEndpointPermissions
from databricks.sql.auth.retry import DatabricksRetryPolicy
from databricks.sql.backend.thrift_backend import ThriftDatabricksClient
from pydantic import BaseModel, ConfigDict, ValidationError
from snowflake.connector import errors as sf
from sqlglot import TokenType, exp
from sqlglot.dialects.dialect import Dialect

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError, infra_error
from pharma_eval.warehouse.principals import Principal, SnowflakeEndpoint
from pharma_eval.warehouse.sql import (
    DbApiBackend,
    DbApiConnection,
    QueryResult,
    SessionRenewalStop,
    SnowflakeBackend,
    SqlExecutionError,
    snowflake_connect,
)
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role, expected_run_roles

# The four tables Q1 reads, as schema.table. Nothing else is in scope.
Q1_TABLES = (
    "raw_3p.rxt_wkly",
    "biz.mkt_def_driver",
    "core.product",
    "ref.chnl",
)
# The workspace's shared warehouse. The demo never runs on it.
SHARED_WAREHOUSE = "1ad956697a680c71"
WAREHOUSE_PATH = "/sql/1.0/warehouses/{}"
DROP_SECONDARY_ROLES = "USE SECONDARY ROLES NONE"
CHECK_SESSION_ROLES = "SELECT CURRENT_ROLE(), CURRENT_SECONDARY_ROLES()"

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_WAREHOUSE_ID = re.compile(r"[0-9a-f]{16}")
_DIALECTS: Mapping[Platform, Literal["databricks", "snowflake"]] = {
    Platform.DATABRICKS: "databricks",
    Platform.SNOWFLAKE: "snowflake",
}
# Real built-ins that sqlglot parses as unknown functions, which TableScope
# would otherwise refuse. Each is allowed only unqualified and unquoted, in any
# case. The list grows only when a probe shows a real built-in being refused.
_UNPARSED_BUILT_INS: Mapping[Platform, frozenset[str]] = {
    Platform.DATABRICKS: frozenset({"MAKE_DATE"}),
    Platform.SNOWFLAKE: frozenset({"RATIO_TO_REPORT"}),
}
# Every counter of the driver's urllib3 retry policy. At zero, any further
# attempt raises MaxRetryError instead of sending the request again.
_RETRY_COUNTERS = ("total", "connect", "read", "other", "status", "redirect")


class ScopeError(SqlExecutionError):
    """The statement reads outside the four tables. Nothing was sent."""


class SubmissionSpentError(InfraError):
    """The attempt already used its one submission. The run ends here."""


def _namespace(name: str) -> str:
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"the namespace {name!r} is not a plain identifier")
    return name


def is_ai_function(func: type[exp.Func]) -> bool:
    """Whether a function the parser knows is an AI function, a paid model call.

    Its billing may not show in any grant or endpoint check, so TableScope
    refuses it. It matches by class name, such as AIForecast, whose SQL name
    is A_I_FORECAST, and by every SQL name starting with AI_ in any ASCII case,
    which also catches one the parser adds later under another class name.
    """
    return func.__name__.startswith("AI") or any(
        name.isascii() and name.upper().startswith("AI_") for name in func.sql_names()
    )


@dataclass(frozen=True)
class TableScope:
    """The fully qualified tables one platform may read, in its own case.

    Defense in depth, not the boundary: a statement that names no table, such
    as SELECT current_metastore(), passes. The reader's grants are the
    boundary, checked by check_reader_grants.
    """

    platform: Platform
    tables: frozenset[str]

    @classmethod
    def databricks(cls, catalog: str) -> TableScope:
        """Unity Catalog names fold to lower case."""
        catalog = _namespace(catalog).lower()
        return cls(Platform.DATABRICKS, frozenset(f"{catalog}.{t}" for t in Q1_TABLES))

    @classmethod
    def snowflake(cls, database: str) -> TableScope:
        """Snowflake folds unquoted names to upper case."""
        database = _namespace(database).upper()
        return cls(
            Platform.SNOWFLAKE,
            frozenset(f"{database}.{t}".upper() for t in Q1_TABLES),
        )

    @property
    def dialect(self) -> Literal["databricks", "snowflake"]:
        return _DIALECTS[self.platform]

    def _part(self, part: object) -> str:
        if not isinstance(part, exp.Identifier) or not part.name:
            raise ScopeError("only plain three-part table names may be read")
        if self.platform is Platform.DATABRICKS:
            return part.name.lower()
        return part.name if part.quoted else part.name.upper()

    def _check_calls(self, tree: exp.Query) -> None:
        """Refuse a qualified call or one the parser cannot name as built in.

        A user-defined function, such as http_request through an external
        access integration or SNOWFLAKE.CORTEX.COMPLETE, can reach the network
        or a paid model. Its name can be anything, so only the built-ins the
        parser knows, and the few in _UNPARSED_BUILT_INS, are allowed. Another
        built-in it does not know is refused too. A quoted name is refused,
        because in Snowflake a quoted name can be a different function.
        An AI function is refused even when the parser knows it.
        """
        for dot in tree.find_all(exp.Dot):
            if isinstance(dot.expression, exp.Func):
                name = f"{dot.this.sql(dialect=self.dialect)}.{dot.expression.name}"
                raise ScopeError(f"the demo calls no qualified function, not {name}")
        known = _UNPARSED_BUILT_INS[self.platform]
        for call in tree.find_all(exp.Anonymous):
            # Only ASCII names match: Unicode case mapping turns look-alikes
            # such as a dotless i or a long s into I or S.
            name = call.name
            if isinstance(call.this, str) and name.isascii() and name.upper() in known:
                continue
            raise ScopeError(f"the demo calls only built-in functions, not {call.name}")
        for func in tree.find_all(exp.Func):
            # Unknown names were checked above; only _UNPARSED_BUILT_INS remain.
            if not isinstance(func, exp.Anonymous) and is_ai_function(type(func)):
                name = type(func).sql_names()[0]
                raise ScopeError(f"the demo calls no AI function, not {name}")

    def _check_words(self, sql: str) -> None:
        """Refuse an unquoted word that is not ASCII.

        The parser maps names to built-ins through Unicode case mapping, so
        a look-alike such as \u017fum, with a long s, would read as SUM while
        the warehouse receives another name. Unquoted names on both platforms
        are ASCII, so this refuses no real statement. Strings and quoted names
        may hold any text, but a quoted name may not be called, as in "sum"(a).
        """
        try:
            tokens = Dialect.get_or_raise(self.dialect).tokenize(sql)
        except sqlglot.errors.SqlglotError as exc:
            raise ScopeError("the statement could not be read") from exc
        for token, after in zip(tokens, [*tokens[1:], None], strict=True):
            # A quoted name used as a call. The parser may read "sum"(a) as
            # SUM, but in Snowflake a quoted name is exact and can be a UDF.
            if (
                token.token_type is TokenType.IDENTIFIER
                and after is not None
                and after.token_type is TokenType.L_PAREN
            ):
                raise ScopeError(
                    f"the demo calls no function by a quoted name, not {token.text}"
                )
            if token.token_type in (TokenType.STRING, TokenType.IDENTIFIER):
                continue
            if not token.text.isascii():
                raise ScopeError(
                    f"the demo reads only ASCII words outside quotes, not {token.text}"
                )

    def tables_in(self, sql: str) -> frozenset[str]:
        """Every table the one read-only statement names, fully qualified.

        A name a CTE defines is not a table. A table function, a lateral
        source, a name that is not three plain parts, a qualified function
        call, a function the parser does not know as built in or an unquoted
        word that is not ASCII is refused.
        """
        self._check_words(sql)
        try:
            statements = [s for s in sqlglot.parse(sql, read=self.dialect) if s]
        except sqlglot.errors.SqlglotError as exc:
            raise ScopeError("the statement could not be read") from exc
        if len(statements) != 1:
            raise ScopeError("send exactly one statement")
        [tree] = statements
        if not isinstance(tree, exp.Query):
            raise ScopeError("only a query may be sent")
        if any(tree.find_all(exp.UDTF)):
            raise ScopeError("table functions may not be read")
        self._check_calls(tree)
        ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
        found: set[str] = set()
        for table in tree.find_all(exp.Table):
            parts = [table.args.get("catalog"), table.args.get("db"), table.this]
            if parts[:2] == [None, None] and table.name.lower() in ctes:
                continue
            found.add(".".join(self._part(part) for part in parts))
        return frozenset(found)

    def check(self, sql: str) -> None:
        """Raise ScopeError unless the statement reads only the four tables."""
        if outside := self.tables_in(sql) - self.tables:
            names = ", ".join(sorted(outside))
            raise ScopeError(f"the demo reads only the four Q1 tables, not {names}")


class SessionBackend(Protocol):
    """A warehouse backend whose sessions can be opened ahead of the run."""

    @property
    def platform(self) -> Platform: ...

    @property
    def session_role(self) -> str | None: ...

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult: ...

    def open(self, principal: Principal, timeout_s: int) -> None: ...

    def close(self) -> None: ...


@dataclass
class OneSubmission:
    """One attempt's warehouse: at most one statement reaches the driver.

    The slot is spent by the first request, before the scope check, so a
    refused statement, invalid SQL or a lost reply leaves no second try. A
    second request raises SubmissionSpentError, which ends the run.
    """

    inner: SessionBackend
    scope: TableScope
    submissions: int = 0
    _spent: bool = field(default=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if self.inner.platform is not self.scope.platform:
            raise ValueError(
                f"a {self.scope.dialect} dialect scope cannot guard a "
                f"{self.inner.platform} backend"
            )

    @property
    def platform(self) -> Platform:
        return self.inner.platform

    @property
    def session_role(self) -> str | None:
        return self.inner.session_role

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        with self._lock:
            if self._spent:
                raise SubmissionSpentError(
                    "the attempt already used its one warehouse submission"
                )
            self._spent = True
        self.scope.check(sql)
        with self._lock:
            self.submissions += 1
        return self.inner.execute(
            sql, principal, max_rows, timeout_s, parameters=parameters
        )

    def open(self, principal: Principal, timeout_s: int) -> None:
        self.inner.open(principal, timeout_s)

    def close(self) -> None:
        self.inner.close()


def pin_no_resend(conn: DbApiConnection) -> None:
    """Set every retry counter of the session's driver policy to zero.

    databricks-sql-connector retries a lost reply to ExecuteStatement even at
    its lowest attempt count, so a statement could run twice. The pin reaches
    into the driver's Thrift client. A session on any other client is closed
    and ends the run, so the demo never runs on an unpinned driver.
    """
    backend = getattr(getattr(conn, "session", None), "backend", None)
    policy = getattr(backend, "retry_policy", None)
    transport = getattr(backend, "_transport", None)
    if not (
        isinstance(backend, ThriftDatabricksClient)
        and isinstance(policy, DatabricksRetryPolicy)
        and getattr(transport, "retry_policy", None) is policy
    ):
        conn.close()
        raise InfraError(
            "the Databricks session is not on the Thrift client whose retry "
            "policy the demo pins, so no statement is sent"
        )
    for counter in _RETRY_COUNTERS:
        setattr(policy, counter, 0)


class OneAttemptClock(Clock):
    """A clock for the SDK's retry loop that allows one attempt.

    It never sleeps. The first retry wait moves it past every deadline, so the
    loop stops and raises TimeoutError instead of trying again.
    """

    def __init__(self) -> None:
        self._now = 0.0

    def time(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now = math.inf


def confirm_reader(config: Config, reader: uuid.UUID) -> None:
    """Raise InfraError unless config signs in as the reader service principal.

    SCIM Me is a workspace REST read with no warehouse compute. A service
    principal's userName is its application id. Any failure of the read, such
    as a rejected OAuth secret or a retry limit, raises InfraError.
    """
    try:
        me = WorkspaceClient(config=config).current_user.me()
    except Exception as exc:
        raise InfraError("could not read which principal signed in") from exc
    try:
        signed_in = uuid.UUID(me.user_name or "")
    except ValueError:
        signed_in = None
    if signed_in != reader:
        raise InfraError(
            f"the demo reads as application {reader}, but {me.user_name!r} signed in"
        )


def databricks_demo_backend(
    *,
    host: str,
    http_path: str,
    warehouse_id: str,
    catalog: str,
    reader_application_id: str,
) -> DbApiBackend:
    """Azure Databricks SQL warehouse for one demo run, with no resends.

    The target is checked before sign-in: the path must be the configured
    warehouse's, and never the shared warehouse. Each principal signs in with
    its role's OAuth client from the environment, and must be the reader
    service principal named by reader_application_id before any SQL session
    opens. One session per principal serves every thread, so the checked
    session is the one the task statement uses.
    """
    try:
        reader = uuid.UUID(reader_application_id)
    except ValueError as exc:
        raise ConfigError(
            f"the reader application id {reader_application_id!r} is not a UUID"
        ) from exc
    if not _WAREHOUSE_ID.fullmatch(warehouse_id) or warehouse_id == SHARED_WAREHOUSE:
        raise ConfigError(f"the demo cannot run on warehouse {warehouse_id!r}")
    if http_path != WAREHOUSE_PATH.format(warehouse_id):
        raise ConfigError(
            f"the HTTP path {http_path!r} is not warehouse {warehouse_id}'s"
        )
    if not _IDENTIFIER.fullmatch(catalog):
        raise ConfigError(f"the catalog {catalog!r} is not a plain identifier")
    url = f"https://{host}"

    def connect(principal: Principal, timeout_s: int) -> DbApiConnection:
        if (profile := principal.databricks) is None:
            raise ConfigError(
                f"principal {principal.name} has no Databricks credentials"
            )
        # The identity read is tried once and waits at most the statement
        # timeout. The SQL driver's OAuth sign-in does not read this clock.
        config = profile.sdk_config(url, clock=OneAttemptClock())
        config.http_timeout_seconds = timeout_s
        confirm_reader(config, reader)

        def credentials_provider() -> object:
            return oauth_service_principal(config)

        conn: DbApiConnection = dbsql.connect(
            server_hostname=host,
            http_path=http_path,
            credentials_provider=credentials_provider,
            catalog=catalog,
            session_configuration={"STATEMENT_TIMEOUT": str(timeout_s)},
            # One Thrift attempt, no resend on any status, and no telemetry
            # requests. pin_no_resend closes the urllib3 retries.
            _retry_stop_after_attempts_count=1,
            _retry_dangerous_codes=[],
            _respect_server_retry_after_header=True,
            enable_telemetry=False,
        )
        pin_no_resend(conn)
        return conn

    return DbApiBackend(
        platform=Platform.DATABRICKS,
        connect=connect,
        driver_errors=(dbsql.exc.Error,),
        connect_errors=(ConfigError, DatabricksError),
        connection_errors=(dbsql.exc.InterfaceError, dbsql.exc.OperationalError),
        per_thread=False,
    )


class _SecondaryRoles(BaseModel):
    """CURRENT_SECONDARY_ROLES() output, such as {"roles":"","value":""}."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    roles: str


def _role_problem(rows: list[Any], role: str) -> str | None:
    """Why the checked session is not pinned to role alone, or None."""
    if len(rows) != 1 or len(rows[0]) != 2:
        return "the role check returned no single row"
    current, secondary = rows[0]
    if current != role:
        return f"the session role is {current}, not {role}"
    try:
        active = _SecondaryRoles.model_validate_json(str(secondary)).roles
    except ValidationError:
        return "the secondary roles could not be read"
    if active:
        return f"secondary roles {active} are still active"
    return None


def pin_session_role(conn: DbApiConnection, role: str) -> None:
    """Drop every secondary role and prove the session runs as role alone.

    Any failure closes the session and ends the run.
    """
    try:
        with contextlib.closing(conn.cursor()) as cursor:
            cursor.execute(DROP_SECONDARY_ROLES)
            cursor.execute(CHECK_SESSION_ROLES)
            rows = cursor.fetchmany(2)
    except (sf.Error, SessionRenewalStop) as exc:
        conn.close()
        raise infra_error("Snowflake role check", exc) from exc
    if (problem := _role_problem(rows, role)) is not None:
        conn.close()
        raise InfraError(f"Snowflake role check: {problem}")


def snowflake_demo_backend(
    endpoint: SnowflakeEndpoint, role: Role, *, run_role: str | None = None
) -> SnowflakeBackend:
    """Snowflake virtual warehouse for one demo run, as one role alone, no resends.

    The session runs as run_role, by default the persona role's own name. The
    persona's own four-table reader role can stand in for it; any role outside
    expected_run_roles is refused here. A
    principal of another persona, or whose credentials name another Snowflake
    role, is refused before sign-in. Each new session is pinned with
    pin_session_role before any task statement. One session per principal
    serves every thread, so the checked session is the one the task statement
    uses. session_role names the pinned role for the tool layer's checks.
    """
    name = role.value if run_role is None else run_role
    if name not in expected_run_roles(role):
        allowed = ", ".join(sorted(expected_run_roles(role)))
        raise ConfigError(
            f"the run role {name!r} is not one of {role.value}'s: {allowed}"
        )

    def connect(principal: Principal, timeout_s: int) -> DbApiConnection:
        credentials = principal.snowflake
        if (
            principal.role is not role
            or credentials is None
            or credentials.role != name
        ):
            raise InfraError(
                f"the demo signs in as {name} for {role.value} only, "
                f"not as {principal.name}"
            )
        conn = snowflake_connect(credentials, endpoint, timeout_s, stop_on_renewal=True)
        pin_session_role(conn, name)
        return conn

    return SnowflakeBackend(
        platform=Platform.SNOWFLAKE,
        connect=connect,
        driver_errors=(sf.Error,),
        connection_errors=(sf.InterfaceError, sf.OperationalError),
        timeout_markers=(),
        per_thread=False,
        session_role=name,
        no_retry=True,
    )


class GrantRow(BaseModel):
    """One grant a reader identity holds, as the platform lists it.

    On Snowflake a row of SHOW GRANTS TO ROLE: privilege, granted_on, name and
    grantee_name. On Databricks one effective privilege from the Unity Catalog
    grants API: the privilege, the securable type where it was granted, its
    full name and the principal.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    grantee: str
    privilege: str
    on_type: str
    on_name: str


class GrantScopeError(InfraError):
    """The reader can do more than read the four tables. The run ends here."""


# The only grants a four-table reader needs, as (privilege, object type). Any
# other grant is refused, whatever its name: a function, procedure, external
# access integration, connection, model, service, role or database role can
# each run code or reach the network, and their names can be anything.
READER_GRANTS: Mapping[Platform, frozenset[tuple[str, str]]] = {
    Platform.SNOWFLAKE: frozenset(
        {
            ("USAGE", "DATABASE"),
            ("USAGE", "SCHEMA"),
            ("USAGE", "WAREHOUSE"),
            ("SELECT", "TABLE"),
        }
    ),
    Platform.DATABRICKS: frozenset(
        {
            ("USE_CATALOG", "CATALOG"),
            ("USE_SCHEMA", "SCHEMA"),
            ("SELECT", "TABLE"),
        }
    ),
}


def _grant_key(word: str) -> str:
    return "_".join(word.upper().split())


def check_reader_grants(platform: Platform, rows: list[GrantRow]) -> None:
    """Raise GrantScopeError unless every grant is one a table reader needs.

    Pass the rows of every identity whose grants reach the reader: on
    Snowflake the reader role and PUBLIC, on Databricks the reader service
    principal and each of its groups, account users included. The error names
    every refused grant.
    """
    allowed = READER_GRANTS[platform]
    refused = [
        row
        for row in rows
        if (_grant_key(row.privilege), _grant_key(row.on_type)) not in allowed
    ]
    if refused:
        names = "; ".join(
            f"{row.grantee} holds {row.privilege} on {row.on_type} {row.on_name}"
            for row in refused
        )
        raise GrantScopeError(f"the reader may only read tables, but {names}")


class EndpointPermissionRow(BaseModel):
    """One serving-endpoint permission that reaches the Databricks reader.

    The endpoint name, the principal or group that holds the permission as the
    permissions API names it, and the level, such as CAN_QUERY.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    endpoint: str
    grantee: str
    level: str


class EndpointScopeError(InfraError):
    """The reader can query a serving endpoint. The run ends here."""


# The only endpoint level that cannot query. Every other level, CAN_QUERY,
# CAN_MANAGE or one the API adds later, lets SQL call the endpoint through
# ai_query or another AI function, which the Unity Catalog grants do not show.
_VIEW_ONLY = frozenset({"CAN_VIEW"})

# The groups every principal belongs to, which current_user.me may not list:
# the workspace users group and, in an identity-federated workspace, the
# account-level account users group.
_ALL_PRINCIPALS = frozenset({"users", "account users"})


def check_endpoint_permissions(
    rows: list[EndpointPermissionRow],
    *,
    answering_endpoint: str,
    reader_calls_gateway: bool,
) -> None:
    """Raise EndpointScopeError if the reader can query any serving endpoint.

    The one exception is the answering endpoint, and only when the SQL reader
    is also the Gateway caller, since that caller must query it. The error
    names every refused permission.
    """
    refused = [
        row
        for row in rows
        if _grant_key(row.level) not in _VIEW_ONLY
        and not (reader_calls_gateway and row.endpoint == answering_endpoint)
    ]
    if refused:
        names = "; ".join(
            f"{row.grantee} holds {row.level} on endpoint {row.endpoint}"
            for row in refused
        )
        raise EndpointScopeError(f"the reader may not query endpoints, but {names}")


def _reader_holders(client: WorkspaceClient) -> set[str]:
    """The names a permission reaching the signed-in principal can carry."""
    me = client.current_user.me()
    if not me.user_name:
        raise InfraError("the signed-in principal has no user name")
    holders = {me.user_name, *_ALL_PRINCIPALS}
    for group in me.groups or []:
        if not group.display:
            raise InfraError("a group of the reader has no name")
        holders.add(group.display)
    return holders


def _endpoint_rows(
    endpoint: str, acl: ServingEndpointPermissions, holders: set[str]
) -> list[EndpointPermissionRow]:
    """The permissions on one endpoint whose holder is in holders."""
    rows: list[EndpointPermissionRow] = []
    for entry in acl.access_control_list or []:
        holder = entry.service_principal_name or entry.user_name or entry.group_name
        if holder is None:
            raise InfraError(f"an access entry on endpoint {endpoint} has no holder")
        if holder not in holders:
            continue
        for permission in entry.all_permissions or []:
            if permission.permission_level is None:
                raise InfraError(f"a permission on endpoint {endpoint} has no level")
            rows.append(
                EndpointPermissionRow(
                    endpoint=endpoint,
                    grantee=holder,
                    level=permission.permission_level.value,
                )
            )
    return rows


def read_endpoint_permissions(client: WorkspaceClient) -> list[EndpointPermissionRow]:
    """The endpoint permissions that reach the principal client signs in as.

    Run it with the reader's client. It lists every serving endpoint the
    reader can see and keeps the permissions held by the reader, by a group
    current_user.me lists for it, or by users or account users. A failed or
    incomplete read raises InfraError, never an empty list.
    """
    try:
        holders = _reader_holders(client)
        rows: list[EndpointPermissionRow] = []
        for endpoint in client.serving_endpoints.list():
            if not endpoint.id or not endpoint.name:
                raise InfraError("a serving endpoint has no id or name")
            acl = client.serving_endpoints.get_permissions(endpoint.id)
            rows.extend(_endpoint_rows(endpoint.name, acl, holders))
    except DatabricksError as exc:
        raise InfraError("could not read serving endpoint permissions") from exc
    return rows
