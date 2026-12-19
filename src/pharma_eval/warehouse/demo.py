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
import time
import uuid
from collections import Counter, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, Protocol

import requests
import sqlglot
from databricks import sql as dbsql
from databricks.sdk import WorkspaceClient
from databricks.sdk.clock import Clock
from databricks.sdk.core import Config, oauth_service_principal
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.catalog import (
    CredentialPurpose,
    EffectivePrivilege,
    SecurableType,
)
from databricks.sql.auth.retry import DatabricksRetryPolicy
from databricks.sql.backend.thrift_backend import ThriftDatabricksClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from snowflake.connector import errors as sf
from sqlglot import TokenType, exp
from sqlglot.dialects.dialect import Dialect

from pharma_eval.q1_slice import SLICE_TABLES
from pharma_eval.warehouse import accepted_rows
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError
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
from pharma_eval.warehouse_names import SnowflakeNames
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
# Search functions that send the query text to a model index. They are refused
# by name, before parsing, because the parser cannot read every form of them.
_SEARCH_FUNCTIONS = frozenset({"VECTOR_SEARCH", "CORTEX_SEARCH_DATA_SCAN"})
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

    This is the scope boundary. The agent's tool sends a statement only when
    it is one query that reads the four Q1 tables and calls only plain
    built-in functions. Nothing checks the reader's grants: the reader may
    hold more, and the tool never reaches it. A statement that names no table
    and calls only built-ins, such as SELECT CURRENT_ACCOUNT(), passes.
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
            # A search function, named before the parser reads it.
            if (
                after is not None
                and after.token_type is TokenType.L_PAREN
                and token.text.isascii()
                and token.text.upper() in _SEARCH_FUNCTIONS
            ):
                raise ScopeError(f"the demo calls no AI function, not {token.text}")
            if not token.text.isascii():
                raise ScopeError(
                    f"the demo reads only ASCII words outside quotes, not {token.text}"
                )

    def tables_in(self, sql: str) -> frozenset[str]:
        """Every table the one read-only statement names, fully qualified.

        A name a CTE defines is not a table. A table function, a lateral
        source, IDENTIFIER(...), a search function, a name that is not three
        plain parts, a qualified function call, a function the parser does not
        know as built in or an unquoted word that is not ASCII is refused.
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
        # Snowflake IDENTIFIER(...) names a column, table or function at run
        # time, as in IDENTIFIER('SYSTEM$SEND_EMAIL')(...), so no check sees it.
        if any(tree.find_all(exp.DynamicIdentifier)):
            raise ScopeError("the demo names nothing through IDENTIFIER")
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

    Any failure closes the session and ends the run. A driver error gives its
    class and errno only, and is in neither the cause nor the context, since
    its text can name the account.
    """
    failed: InfraError | None = None
    try:
        with contextlib.closing(conn.cursor()) as cursor:
            cursor.execute(DROP_SECONDARY_ROLES)
            cursor.execute(CHECK_SESSION_ROLES)
            rows = cursor.fetchmany(2)
    except (sf.Error, SessionRenewalStop) as exc:
        errno = getattr(exc, "errno", None)
        failed = InfraError(
            f"Snowflake role check failed: {type(exc).__name__} errno {errno}"
        )
    if failed is not None:
        conn.close()
        raise failed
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
    full name and the principal. inherited_from is the securable the platform
    says the privilege comes from, as it names it, or None. It goes into the
    run record and is never part of an exception's key.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    grantee: str
    privilege: str
    on_type: str
    on_name: str
    inherited_from: str | None = None


class GrantScopeError(InfraError):
    """The reader can do more than read the four tables. The run ends here."""


def _grant_key(word: str) -> str:
    return "_".join(word.upper().split())


def _identifier(name: str, what: str) -> str:
    if not _IDENTIFIER.fullmatch(name):
        raise ConfigError(f"the {what} {name!r} is not a plain identifier")
    return name


@dataclass(frozen=True)
class ReaderScope:
    """The only grants a four-table reader may hold, by exact name.

    Each entry is (privilege, object type, object name). Build it with
    snowflake or databricks, which take the names from the committed table
    contract, SLICE_TABLES, never from text typed in by hand. Any other grant
    is refused: one of the right type on another object, and any grant of
    another type, such as a function, procedure, integration, connection,
    model, role or database role, which can run code or reach the network.

    On Databricks the warehouse is not a Unity Catalog grant, so it is not in
    this scope. The warehouse ACL is checked on its own.
    """

    platform: Platform
    allowed: frozenset[tuple[str, str, str]]

    @classmethod
    def snowflake(
        cls, endpoint: SnowflakeEndpoint, names: SnowflakeNames
    ) -> ReaderScope:
        """Canonical Snowflake names: upper case and unquoted."""
        warehouse = _identifier(endpoint.warehouse, "warehouse").upper()
        database = _identifier(endpoint.database, "database").upper()
        if database != names.database:
            raise ConfigError(
                f"the endpoint database {endpoint.database} is not the "
                f"contract's database {names.database}"
            )
        tables = [names.snowflake_name(fq) for fq in SLICE_TABLES]
        schemas = {table.rsplit(".", 1)[0] for table in tables}
        return cls(
            Platform.SNOWFLAKE,
            frozenset(
                {
                    ("USAGE", "WAREHOUSE", warehouse),
                    ("USAGE", "DATABASE", database),
                    *(("USAGE", "SCHEMA", schema) for schema in schemas),
                    *(("SELECT", "TABLE", table) for table in tables),
                }
            ),
        )

    @classmethod
    def databricks(cls, catalog: str) -> ReaderScope:
        """Unity Catalog names: lower case, in the run's catalog.

        The schema and table parts come from the contract. Only the catalog
        part is the run's own, such as pharma_demo or pharma_q1_demo.
        """
        catalog = _identifier(catalog, "catalog").lower()
        tables = [f"{catalog}.{fq.split('.', 1)[1].lower()}" for fq in SLICE_TABLES]
        schemas = {table.rsplit(".", 1)[0] for table in tables}
        return cls(
            Platform.DATABRICKS,
            frozenset(
                {
                    ("USE_CATALOG", "CATALOG", catalog),
                    *(("USE_SCHEMA", "SCHEMA", schema) for schema in schemas),
                    *(("SELECT", "TABLE", table) for table in tables),
                }
            ),
        )

    def allows(self, row: GrantRow) -> bool:
        """Privilege and type in any case and spacing; the name exactly."""
        key = (_grant_key(row.privilege), _grant_key(row.on_type), row.on_name)
        return key in self.allowed


# Grants on these pass on everything the role holds, which the check does
# not read.
_ROLE_TYPES = frozenset({"ROLE", "DATABASE_ROLE", "APPLICATION_ROLE"})

# rvq Q10 (c) (1b): a role type the hierarchy read names but whose grants it
# does not list. USAGE on one passes the link and always stops the check as a
# named row, for Ryan's ruling. No accepted row of any class can name one.
_UNREAD_ROLE_TYPES = frozenset({"INSTANCE_ROLE"})
_NO_ACCEPTED_ROW_TYPES = _ROLE_TYPES | _UNREAD_ROLE_TYPES

# An answer key such as "Q10 (a)" or "Q13 (a2)": a question number and one
# option of Ryan's answer, nothing else.
_ANSWER = re.compile(r"Q[0-9]+ \([a-z][0-9]*\)")


def _answer(answer: str) -> str:
    if not _ANSWER.fullmatch(answer):
        raise ValueError(f"the answer {answer!r} is not in the form 'Q10 (a)'")
    return answer


@dataclass(frozen=True)
class AcceptedGrant:
    """One exact grant row Ryan's answer accepts, outside the reader's scope.

    It matches a row only when grantee, privilege, object type and object
    name are all equal as the platform wrote them. There are no wildcards and
    no case folding.

    A role, database role, application role or instance role can never be
    one. The check does not read what a role holds, so accepting the role
    would accept grants nobody has seen. A role membership passes only as an
    AcceptedRole, through the hierarchy read that lists the role's own grants.
    """

    answer: str
    grantee: str
    privilege: str
    on_type: str
    on_name: str

    def __post_init__(self) -> None:
        _answer(self.answer)
        if not all((self.grantee, self.privilege, self.on_type, self.on_name)):
            raise ValueError("an accepted grant has an empty field")
        if _grant_key(self.on_type) in _NO_ACCEPTED_ROW_TYPES:
            raise ValueError(
                f"a grant on {self.on_type} {self.on_name} cannot be accepted: "
                "the check does not read what a role holds"
            )

    def matches(self, row: GrantRow) -> bool:
        return (self.grantee, self.privilege, self.on_type, self.on_name) == (
            row.grantee,
            row.privilege,
            row.on_type,
            row.on_name,
        )


class AcceptedGrantRow(BaseModel):
    """A grant row a named exception passed, for the run record."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    grantee: str
    privilege: str
    on_type: str
    on_name: str
    answer: str
    inherited_from: str | None = None


# The grant rows Ryan's answers accept, row for row with the committed
# exception-rows files: Q10 (a) for PUBLIC on Snowflake, without the role rows,
# and Q12 (a) for account users on Databricks.
ACCEPTED_GRANTS: tuple[AcceptedGrant, ...] = (
    *(
        AcceptedGrant("Q10 (a)", accepted_rows.Q10_A_GRANTEE, *row)
        for row in accepted_rows.Q10_A_ROWS
    ),
    *(
        AcceptedGrant("Q12 (a)", accepted_rows.Q12_A_GRANTEE, *row)
        for row in accepted_rows.Q12_A_ROWS
    ),
)


def check_reader_grants(
    scope: ReaderScope,
    rows: list[GrantRow],
    accepted: tuple[AcceptedGrant, ...] = ACCEPTED_GRANTS,
) -> list[AcceptedGrantRow]:
    """Raise GrantScopeError unless every grant is in scope or accepted.

    Pass the rows of every identity whose grants reach the reader: on
    Snowflake the reader role and PUBLIC, on Databricks the reader service
    principal and each of its groups, account users included. It returns the
    rows a named exception passed, for the run record. The error names every
    refused grant.

    A scope grant passes whoever holds it. PUBLIC holding SELECT on one of the
    four tables passes, since that table is in the reader's reach anyway.
    """
    matched, refused = _sort_grants(scope, rows, accepted)
    if refused:
        names = "; ".join(
            f"{row.grantee} holds {row.privilege} on {row.on_type} {row.on_name}"
            for row in refused
        )
        raise GrantScopeError(f"the reader may only read the four tables, but {names}")
    return matched


def _sort_grants(
    scope: ReaderScope, rows: Iterable[GrantRow], accepted: tuple[AcceptedGrant, ...]
) -> tuple[list[AcceptedGrantRow], list[GrantRow]]:
    """The rows a named exception passed, and the refused rows, in order.

    A row in scope is in neither list.
    """
    matched: list[AcceptedGrantRow] = []
    refused: list[GrantRow] = []
    for row in rows:
        if scope.allows(row):
            continue
        exception = next((a for a in accepted if a.matches(row)), None)
        if exception is None:
            refused.append(row)
            continue
        matched.append(
            AcceptedGrantRow(
                grantee=row.grantee,
                privilege=row.privilege,
                on_type=row.on_type,
                on_name=row.on_name,
                answer=exception.answer,
                inherited_from=row.inherited_from,
            )
        )
    return matched, refused


# --- Q10 (c): the Snowflake hierarchy read ----------------------------------

ACCOUNT_PLACEHOLDER = "<account_locator>"
"""How every record, fixture and accepted row writes the session's account."""

OTHER_ACCOUNT_PART = "<other>"
"""How the record writes any part of an ACCOUNT row's name that is not the
session's account. Only the shape is kept, so the stop can be fixed offline."""

HIERARCHY_ROW_LIMIT = 5_000
"""More rows than this stops the read. Stage A read 262 for PUBLIC alone."""

ACCOUNT_SQL = "SELECT CURRENT_ACCOUNT(), CURRENT_ACCOUNT_NAME()"
"""The session's account read. Its values are only ever matched, never shown."""

METADATA_TIMEOUT_S = 20
"""The limit on each SHOW, DESCRIBE, ALTER and identity statement."""

type StatementRows = Callable[[str], Sequence[Mapping[str, object]]]
"""Runs one statement and gives its rows, keyed by lower-case column name."""


def hierarchy_sql(reader: str) -> str:
    """SHOW GRANTS TO ROLE <reader> INCLUDE HIERARCHY, for a plain role name."""
    return f"SHOW GRANTS TO ROLE {_identifier(reader, 'reader role')} INCLUDE HIERARCHY"


DATABASES_SQL = "SHOW DATABASES"
"""rvq Q10 (c) (1): the databases the reader sees, read as the reader after
the hierarchy read. It links each share holder to the imported database a
reached role uses. A $0 metadata read that needs no warehouse."""

IMPORTED_DATABASE = "IMPORTED DATABASE"
SHARE_HOLDER = "SHARE"
_HOLDER_TYPES = _ROLE_TYPES | {SHARE_HOLDER}

PUBLIC_ROLE = "PUBLIC"
_MEMBERSHIP_PRIVILEGE = "USAGE"
_PATH = " -> "
_SHOWN_PROBLEMS = 10

PUBLIC_BASELINE: frozenset[tuple[str, str, str]] = frozenset(
    (*accepted_rows.Q10_A_ROWS, *accepted_rows.Q10_PUBLIC_ROLE_ROWS)
)
"""The 262 rows the Stage A read listed for PUBLIC, the account as the
placeholder. A hierarchy read must list each one as held by PUBLIC."""


_PLAIN_PART = re.compile(r"[A-Z_][A-Z0-9_$]*")
"""A name part an unquoted Snowflake identifier can write as stored."""


def _name_parts(name: str) -> tuple[str, ...]:
    """The parts of a dotted Snowflake name, each as stored.

    A part in double quotes may hold dots, and two quotes inside it are one.
    Any other part is taken as written: SHOW output writes stored names. A
    name that does not split into non-empty parts raises GrantScopeError,
    which does not quote it.
    """
    parts: list[str] = []
    i = 0
    while True:
        if name.startswith('"', i):
            text: list[str] = []
            j = i + 1
            while True:
                k = name.find('"', j)
                if k < 0:
                    raise GrantScopeError("a name in the read has an unclosed quote")
                text.append(name[j:k])
                if not name.startswith('"', k + 1):
                    i = k + 1
                    break
                text.append('"')
                j = k + 2
            part = "".join(text)
        else:
            end = name.find(".", i)
            end = len(name) if end < 0 else end
            part, i = name[i:end], end
        if not part:
            raise GrantScopeError("a name in the read has an empty part")
        parts.append(part)
        if i == len(name):
            return tuple(parts)
        if name[i] != ".":
            raise GrantScopeError("a name in the read has text after a closing quote")
        i += 1


def _quote_part(part: str) -> str:
    if _PLAIN_PART.fullmatch(part):
        return part
    return '"' + part.replace('"', '""') + '"'


def canonical_name(name: str) -> str:
    """rvq Q10 (c) (2): a dotted name in Snowflake's identifier form.

    Each part is kept as stored and quoted exactly when an unquoted
    identifier could not write it, so SNOWFLAKE."CORTEX-MODEL-ROLE-ALL" and
    SNOWFLAKE.CORTEX-MODEL-ROLE-ALL are one name. A part in quotes keeps its
    dots. Two names are the same object only when these forms are equal.
    """
    return ".".join(_quote_part(part) for part in _name_parts(name))


class HierarchyGrantRow(BaseModel):
    """One row of SHOW GRANTS TO ROLE ... INCLUDE HIERARCHY, as recorded.

    Only these six columns are read and kept. created_on and granted_by are
    dropped. grant_option arrives as the string "true" or "false", so it alone
    is read lax.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

    privilege: str
    granted_on: str
    name: str
    granted_to: str
    grantee_name: str
    grant_option: bool = Field(strict=False)


HIERARCHY_COLUMNS: tuple[str, ...] = tuple(HierarchyGrantRow.model_fields)


class DatabaseRow(BaseModel):
    """One row of SHOW DATABASES, as recorded: name, kind and origin only.

    origin names the share an imported database comes from. The record
    writes each provider part by shape, as an ACCOUNT row's name, and keeps
    the share, the last part. It is empty or null for other databases.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

    name: str
    kind: str
    origin: str | None


class HierarchyFixture(BaseModel):
    """The recorded hierarchy read as written to a file: the six-column rows
    and, next to them, the check's verdict and its reason."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    source: str
    rows: list[HierarchyGrantRow]
    databases: list[DatabaseRow] | None = None
    """SHOW DATABASES as the reader, recorded. None in a fixture written
    before Q10 (c) read it."""
    verdict: Literal["pass", "stop"]
    reason: str | None = None


@dataclass(frozen=True)
class SessionAccount:
    """CURRENT_ACCOUNT() and CURRENT_ACCOUNT_NAME() of the reading session.

    Neither value is ever shown: not in repr, an error, a log or a record.
    """

    locator: str = field(repr=False)
    name: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self.locator.strip() or not self.name.strip():
            raise GrantScopeError("the session's account read returned an empty value")

    def owns(self, name: str) -> bool:
        """Whether name is the locator or the account name, in any case."""
        return name.casefold() in (self.locator.casefold(), self.name.casefold())

    def named_in(self, text: str) -> bool:
        """Whether text holds either account value anywhere, in any case."""
        folded = text.casefold()
        return self.locator.casefold() in folded or self.name.casefold() in folded


_RECORDING_TOKEN = object()
_HIERARCHY_TOKEN = object()


@dataclass(frozen=True)
class HierarchyRecording:
    """The six recorded columns of a hierarchy read and the recorded
    databases read, safe to write.

    Only record_hierarchy_grants builds one: the account is placed and no
    field names it. No type, completeness or link check has run yet. The
    token stops a hand-built one; dataclasses.replace copies it, which is
    fine inside this package only.
    """

    rows: tuple[HierarchyGrantRow, ...]
    databases: tuple[DatabaseRow, ...] = ()
    _token: object = field(repr=False, compare=False, kw_only=True)

    def __post_init__(self) -> None:
        if self._token is not _RECORDING_TOKEN:
            raise TypeError("only record_hierarchy_grants builds a HierarchyRecording")


@dataclass(frozen=True)
class HierarchyGrants:
    """A complete, linked hierarchy read. Only link_hierarchy_grants builds one.

    rows are the checked form: grantee is the holder, and inherited_from is the
    path from the reader role to it, None for the reader's own rows. A share's
    path ends at the imported database that links it. recorded are the same
    rows in the six recorded columns. reached maps every role reached from
    the reader to its path, and shares every linked share to its path, both
    keyed by canonical_name. held_no_grants are the reached roles the read
    lists no row for. The token stops a hand-built one; dataclasses.replace
    copies it, which is fine inside this package only.
    """

    reader: str
    rows: tuple[GrantRow, ...]
    recorded: tuple[HierarchyGrantRow, ...]
    reached: Mapping[str, str]
    shares: Mapping[str, str]
    held_no_grants: tuple[str, ...]
    _token: object = field(repr=False, compare=False, kw_only=True)

    def __post_init__(self) -> None:
        if self._token is not _HIERARCHY_TOKEN:
            raise TypeError("only link_hierarchy_grants builds a HierarchyGrants")


def _is_membership(privilege: str, on_type: str) -> bool:
    """Only USAGE on a role, database role or application role is an edge."""
    return privilege == _MEMBERSHIP_PRIVILEGE and on_type in _ROLE_TYPES


def _shown(problems: list[str]) -> str:
    more = len(problems) - _SHOWN_PROBLEMS
    text = "; ".join(problems[:_SHOWN_PROBLEMS])
    return text if more <= 0 else f"{text}; and {more} more"


def _parse_rows[M: BaseModel](
    rows: Sequence[Mapping[str, object]], model: type[M], read: str
) -> list[M]:
    """Each row's problems name the column and the error type, never the input.

    A ValidationError's text echoes the input, which can hold the account, so
    the error raised here is built outside the except block and carries
    neither the ValidationError nor its text. read names the read, such as
    "hierarchy read", in the error.
    """
    if len(rows) > HIERARCHY_ROW_LIMIT:
        raise GrantScopeError(
            f"the {read} returned {len(rows)} rows, over the "
            f"{HIERARCHY_ROW_LIMIT} limit"
        )
    parsed: list[M] = []
    problems: list[str] = []
    for index, raw in enumerate(rows):
        try:
            parsed.append(model.model_validate(dict(raw)))
        except ValidationError as error:
            found = error.errors(
                include_url=False, include_context=False, include_input=False
            )
            columns = ", ".join(
                f"{'.'.join(str(part) for part in e['loc'])} {e['type']}" for e in found
            )
            problems.append(f"row {index}: {columns}")
    if problems:
        raise GrantScopeError(
            f"the {read} has {len(problems)} rows that do not fit: {_shown(problems)}"
        )
    return parsed


def _placeholder(row: HierarchyGrantRow, account: SessionAccount) -> HierarchyGrantRow:
    """An ACCOUNT row's name is written by shape: each dotted part that is the
    session's account becomes the placeholder, any other part OTHER_ACCOUNT_PART.
    The session's own account alone is exactly the placeholder."""
    if _grant_key(row.granted_on) != "ACCOUNT":
        return row
    shape = ".".join(
        ACCOUNT_PLACEHOLDER if account.owns(part) else OTHER_ACCOUNT_PART
        for part in row.name.split(".")
    )
    return row.model_copy(update={"name": shape})


def _place_origin(row: DatabaseRow, account: SessionAccount) -> DatabaseRow:
    """A dotted origin is written by shape, as an ACCOUNT row's name: each
    provider part becomes the placeholder or OTHER_ACCOUNT_PART. The share,
    the last part, is kept in its identifier form. Any other origin is kept."""
    if not row.origin:
        return row
    parts = _name_parts(row.origin)
    if len(parts) < 2:
        return row
    shape = [
        ACCOUNT_PLACEHOLDER if account.owns(part) else OTHER_ACCOUNT_PART
        for part in parts[:-1]
    ]
    return row.model_copy(update={"origin": ".".join([*shape, _quote_part(parts[-1])])})


def _scan(
    rows: Sequence[BaseModel], account: SessionAccount, *, read: str, row: str
) -> None:
    """rvq B: no field of any row names either account value, in any case.

    The placeholder covers only ACCOUNT rows and origins. A share, listing or
    integration name could still carry the account, so every field is
    scanned and a hit names the row and column, never the value.
    """
    hits = [
        f"{row} {index} {column}"
        for index, model in enumerate(rows)
        for column, value in model.model_dump().items()
        if isinstance(value, str) and account.named_in(value)
    ]
    if hits:
        raise GrantScopeError(
            f"the {read} names the session's account in {len(hits)} "
            f"fields, not shown: {_shown(hits)}"
        )


def _check_accounts(rows: Sequence[HierarchyGrantRow]) -> None:
    """An ACCOUNT row not exactly the session's account stops, fail-closed.
    An org-qualified name of the session's account stops too."""
    forms = sorted(
        {
            row.name
            for row in rows
            if _grant_key(row.granted_on) == "ACCOUNT"
            and row.name != ACCOUNT_PLACEHOLDER
        }
    )
    if forms:
        raise GrantScopeError(
            "an ACCOUNT row names another account than the session's, "
            f"recorded as {', '.join(repr(f) for f in forms)}"
        )


def _check_types(rows: Sequence[HierarchyGrantRow]) -> None:
    """Every holder is a role type the expansion lists or a share, and every
    grant on a role type is on one of those three or an instance role.
    Service and class roles hold grants the expansion does not list. A share
    must still be linked, and an instance role row always stops the check."""
    problems: list[str] = []
    for row in rows:
        if row.granted_to not in _HOLDER_TYPES:
            problems.append(f"the holder {row.grantee_name} is a {row.granted_to!r}")
        if (
            "ROLE" in row.granted_on.upper()
            and row.granted_on not in _NO_ACCEPTED_ROW_TYPES
        ):
            problems.append(
                f"{row.grantee_name} holds {row.privilege} on "
                f"{row.granted_on!r} {row.name}"
            )
    if problems:
        raise GrantScopeError(
            "the hierarchy read names a role type whose grants it does not "
            f"list: {_shown(problems)}"
        )


def _check_complete(
    rows: Sequence[HierarchyGrantRow], scope: ReaderScope, reader: str
) -> None:
    """R1: a read the reader's privileges cut short must stop, not pass.

    PUBLIC's rows include every Stage A row, and the reader's own rows are
    exactly its scope. The PUBLIC error gives the count only.
    """
    public = {
        (row.privilege, row.granted_on, row.name)
        for row in rows
        if row.grantee_name == PUBLIC_ROLE
    }
    missing = len(PUBLIC_BASELINE - public)
    if missing:
        raise GrantScopeError(
            f"the hierarchy read is short: {missing} of the "
            f"{len(PUBLIC_BASELINE)} Stage A PUBLIC rows are missing"
        )
    direct = Counter(
        (_grant_key(row.privilege), _grant_key(row.granted_on), row.name)
        for row in rows
        if row.grantee_name == reader
    )
    want = Counter(scope.allowed)
    if direct != want:
        raise GrantScopeError(
            f"{reader} does not hold exactly its {len(want)} scope grants: "
            f"extra {sorted((direct - want).elements())}, "
            f"missing {sorted((want - direct).elements())}"
        )


def _role_rows(rows: Sequence[HierarchyGrantRow]) -> list[HierarchyGrantRow]:
    return [row for row in rows if row.granted_to != SHARE_HOLDER]


def _reach(rows: Sequence[HierarchyGrantRow], reader: str) -> dict[str, str]:
    """Each role reached from the reader, PUBLIC included, and its path.

    Breadth first, children in name order, so each path is a shortest one and
    the same on every run. The visited set ends a cycle through PUBLIC. Names
    are keyed and written in canonical_name form. A share holds no role
    membership here: shares link on their own, in _link_shares.
    """
    roles = _role_rows(rows)
    edges: dict[str, set[str]] = {}
    for row in roles:
        if _is_membership(row.privilege, row.granted_on):
            edges.setdefault(canonical_name(row.grantee_name), set()).add(
                canonical_name(row.name)
            )
    start = canonical_name(reader)
    reached = {start: start}
    queue = deque([start])
    while queue:
        holder = queue.popleft()
        children = sorted(edges.get(holder, set()))
        if holder == start:
            children = [PUBLIC_ROLE, *children]
        for child in children:
            if child in reached:
                continue
            reached[child] = f"{reached[holder]}{_PATH}{child}"
            queue.append(child)
    holders = {canonical_name(row.grantee_name) for row in roles}
    unreached = sorted(holders - reached.keys())
    if unreached:
        raise GrantScopeError(
            f"holders not reached from {reader} or {PUBLIC_ROLE} by a USAGE "
            f"membership: {_shown(unreached)}"
        )
    return reached


def _link_shares(
    rows: Sequence[HierarchyGrantRow],
    databases: Sequence[DatabaseRow],
    reached: Mapping[str, str],
) -> dict[str, str]:
    """rvq Q10 (c) (1): each share holder and the path that links it.

    A share links when a reached role holds USAGE on a DATABASE that the
    databases read lists as an IMPORTED DATABASE whose origin ends in that
    share. The first link in reach order, then database name order, is its
    path. An unlinked share stops. A share name alone does not tell two
    providers apart: a known limit, since each share row is still approved
    row for row.
    """
    shares = sorted(
        {canonical_name(r.grantee_name) for r in rows if r.granted_to == SHARE_HOLDER}
    )
    if not shares:
        return {}
    imported = {
        canonical_name(db.name): _quote_part(_name_parts(db.origin)[-1])
        for db in databases
        if db.kind == IMPORTED_DATABASE and db.origin
    }
    order = {role: index for index, role in enumerate(reached)}
    uses = sorted(
        {
            (order[holder], canonical_name(row.name))
            for row in _role_rows(rows)
            if (holder := canonical_name(row.grantee_name)) in order
            and row.privilege == _MEMBERSHIP_PRIVILEGE
            and _grant_key(row.granted_on) == "DATABASE"
        }
    )
    paths = list(reached.values())
    linked: dict[str, str] = {}
    for index, database in uses:
        share = imported.get(database)
        if share is not None and share not in linked:
            linked[share] = (
                f"{paths[index]}{_PATH}{database} (imported from share {share})"
            )
    unlinked = [share for share in shares if share not in linked]
    if unlinked:
        raise GrantScopeError(
            "share holders not linked to a database imported from them that a "
            f"reached role uses: {_shown(unlinked)}"
        )
    return {share: linked[share] for share in shares}


def record_hierarchy_grants(
    rows: Sequence[Mapping[str, object]],
    *,
    account: SessionAccount,
    databases: Sequence[Mapping[str, object]] = (),
) -> HierarchyRecording:
    """The record half: parse, place the account, then scan every field.

    rows are SHOW GRANTS TO ROLE <reader> INCLUDE HIERARCHY and databases
    SHOW DATABASES, as the session returned them. With no databases read,
    any share holder stops the link. The result is safe to write before any
    check runs, so a check that stops still leaves the rows to fix it with.
    Any problem raises GrantScopeError, and no error names either account
    value.
    """
    parsed = _parse_rows(rows, HierarchyGrantRow, "hierarchy read")
    listed = _parse_rows(databases, DatabaseRow, "databases read")
    recorded = tuple(_placeholder(row, account) for row in parsed)
    _scan(recorded, account, read="hierarchy read", row="row")
    placed = tuple(_place_origin(db, account) for db in listed)
    _scan(placed, account, read="databases read", row="database")
    return HierarchyRecording(rows=recorded, databases=placed, _token=_RECORDING_TOKEN)


def link_hierarchy_grants(
    recording: HierarchyRecording, *, scope: ReaderScope, reader: str
) -> HierarchyGrants:
    """The check half: the account form, the types, completeness and links.

    The only way to build a HierarchyGrants. Any problem raises
    GrantScopeError.
    """
    recorded = recording.rows
    _check_accounts(recorded)
    _check_types(recorded)
    _check_complete(recorded, scope, reader)
    reached = _reach(recorded, reader)
    shares = _link_shares(recorded, recording.databases, reached)
    start = canonical_name(reader)

    def path(row: HierarchyGrantRow) -> str | None:
        holder = canonical_name(row.grantee_name)
        if row.granted_to == SHARE_HOLDER:
            return shares[holder]
        return None if holder == start else reached[holder]

    checked = tuple(
        GrantRow(
            grantee=row.grantee_name,
            privilege=row.privilege,
            on_type=row.granted_on,
            on_name=row.name,
            inherited_from=path(row),
        )
        for row in recorded
    )
    holders = {canonical_name(row.grantee_name) for row in _role_rows(recorded)}
    return HierarchyGrants(
        reader=reader,
        rows=checked,
        recorded=recorded,
        reached=MappingProxyType(reached),
        shares=MappingProxyType(shares),
        held_no_grants=tuple(sorted(r for r in reached if r not in holders)),
        _token=_HIERARCHY_TOKEN,
    )


def parse_hierarchy_grants(
    rows: Sequence[Mapping[str, object]],
    *,
    account: SessionAccount,
    scope: ReaderScope,
    reader: str,
    databases: Sequence[Mapping[str, object]] = (),
) -> HierarchyGrants:
    """Both halves at once, for a caller that writes nothing in between."""
    return link_hierarchy_grants(
        record_hierarchy_grants(rows, account=account, databases=databases),
        scope=scope,
        reader=reader,
    )


def read_session_account(run: StatementRows) -> SessionAccount:
    """CURRENT_ACCOUNT() and CURRENT_ACCOUNT_NAME() of run's session.

    A read of any other shape raises GrantScopeError, and the error gives the
    shape only. A driver error is run's own to raise.
    """
    found = [tuple(row.values()) for row in run(ACCOUNT_SQL)]
    if len(found) != 1 or len(found[0]) != 2:
        raise GrantScopeError(
            f"the account read returned {len(found)} rows of "
            f"{[len(row) for row in found]} values, not one of two"
        )
    locator, name = found[0]
    if not isinstance(locator, str) or not isinstance(name, str):
        raise GrantScopeError("the account read returned a value that is not text")
    return SessionAccount(locator=locator, name=name)


def record_hierarchy_read(
    run: StatementRows, *, account: SessionAccount, reader: str
) -> HierarchyRecording:
    """Send the hierarchy read for reader, then the databases read, and
    record both."""
    rows = run(hierarchy_sql(reader))
    databases = run(DATABASES_SQL)
    return record_hierarchy_grants(rows, account=account, databases=databases)


def _metadata_rows(conn: DbApiConnection) -> StatementRows:
    """A StatementRows over conn: each statement on its own cursor, with the
    metadata timeout and no retry, at most one row past the hierarchy limit.

    A driver error raises InfraError with the class and errno only. The
    driver's error is in neither its cause nor its context: its text can carry
    the account URL. A row whose value count does not match the columns raises
    InfraError with the counts only.
    """

    def run(sql: str) -> list[dict[str, object]]:
        failed: InfraError | None = None
        try:
            with contextlib.closing(conn.cursor()) as cursor:
                cursor.execute(sql, _no_retry=True, timeout=METADATA_TIMEOUT_S)
                names = [str(d[0]).lower() for d in cursor.description or ()]
                values = cursor.fetchmany(HIERARCHY_ROW_LIMIT + 1)
        except (sf.Error, SessionRenewalStop) as exc:
            errno = getattr(exc, "errno", None)
            failed = InfraError(
                f"Snowflake reader {sql!r} failed: {type(exc).__name__} errno {errno}"
            )
        if failed is not None:
            raise failed
        for row in values:
            if len(row) != len(names):
                raise InfraError(
                    f"Snowflake reader {sql!r} returned a row of {len(row)} "
                    f"values for {len(names)} columns"
                )
        return [dict(zip(names, row, strict=True)) for row in values]

    return run


def read_hierarchy_grants(
    conn: DbApiConnection, *, scope: ReaderScope, reader: str
) -> HierarchyGrants:
    """The SLICE.4 Snowflake grant read, on a connection pin_session_role pinned.

    Reads the session's account, then the reader's hierarchy and databases,
    records the rows and links them. It does not run check_hierarchy_grants,
    and it never closes conn: the caller opened it and closes it. A driver error raises
    InfraError and a failed check GrantScopeError, and neither names the
    account. Step h runs the same reads through its logged Session.
    """
    _identifier(reader, "reader role")
    run = _metadata_rows(conn)
    account = read_session_account(run)
    recording = record_hierarchy_read(run, account=account, reader=reader)
    return link_hierarchy_grants(recording, scope=scope, reader=reader)


@dataclass(frozen=True)
class AcceptedRole:
    """One role membership Ryan's answer accepts, by exact holder and role.

    Only a hierarchy read can pass one, because only that read also lists and
    checks what the role holds. It matches USAGE only: any other privilege on
    a role is a normal row, and a normal row on a role type never passes.
    """

    answer: str
    grantee: str
    on_type: str
    on_name: str

    def __post_init__(self) -> None:
        _answer(self.answer)
        if not all((self.grantee, self.on_type, self.on_name)):
            raise ValueError("an accepted role has an empty field")
        if self.on_type not in _ROLE_TYPES:
            raise ValueError(
                "an accepted role must be on ROLE, DATABASE_ROLE or "
                f"APPLICATION_ROLE, not {self.on_type}"
            )

    def matches(self, row: GrantRow) -> bool:
        return row.privilege == _MEMBERSHIP_PRIVILEGE and (
            self.grantee,
            self.on_type,
            self.on_name,
        ) == (row.grantee, row.on_type, row.on_name)


class AcceptedRoleRow(BaseModel):
    """A role membership a named exception passed, for the run record."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    grantee: str
    on_type: str
    on_name: str
    answer: str
    inherited_from: str | None = None


@dataclass(frozen=True)
class AcceptedShareGrant:
    """rvq Q10 (c) (1): one exact row a linked share holds, accepted by
    Ryan's answer row for row.

    It matches share, privilege, object type and object name exactly as the
    platform wrote them, and only a row the share holds. A share row passes
    through nothing else, and only once link_hierarchy_grants has linked the
    share. There is no form that accepts a whole share or class: approving a
    class needs Ryan's explicit word and its own change. A role type can
    never be one.
    """

    answer: str
    share: str
    privilege: str
    on_type: str
    on_name: str

    def __post_init__(self) -> None:
        _answer(self.answer)
        if not all((self.share, self.privilege, self.on_type, self.on_name)):
            raise ValueError("an accepted share grant has an empty field")
        if _grant_key(self.on_type) in _NO_ACCEPTED_ROW_TYPES:
            raise ValueError(
                f"a share's grant on {self.on_type} {self.on_name} cannot be "
                "accepted: the check does not read what a role holds"
            )

    def matches(self, row: GrantRow) -> bool:
        return (self.share, self.privilege, self.on_type, self.on_name) == (
            row.grantee,
            row.privilege,
            row.on_type,
            row.on_name,
        )


class AcceptedShareGrantRow(BaseModel):
    """A share's row a named exception passed, for the run record."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    share: str
    privilege: str
    on_type: str
    on_name: str
    answer: str
    inherited_from: str | None = None


class HierarchyRecord(BaseModel):
    """What a passed hierarchy check puts in the run record."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    accepted_roles: list[AcceptedRoleRow]
    accepted_grants: list[AcceptedGrantRow]
    held_no_grants: list[str]
    accepted_share_grants: list[AcceptedShareGrantRow] = Field(default_factory=list)


# Ryan approves the Q10 (c) rows after the live hierarchy read. Until then no
# role membership passes, and each of the 16 role rows stops the run.
ACCEPTED_ROLES: tuple[AcceptedRole, ...] = ()

# Ryan approves linked share rows row for row, as their own class in
# exception-rows-q10c.md. Until then every share row stops the run.
ACCEPTED_SHARE_GRANTS: tuple[AcceptedShareGrant, ...] = ()

_UNREAD_NOTE = ", an instance role whose grants the read does not list"


def _refusal(row: GrantRow, note: str = "") -> str:
    via = "" if row.inherited_from is None else f" via {row.inherited_from}"
    return (
        f"{row.grantee} holds {row.privilege} on {row.on_type} {row.on_name}{via}{note}"
    )


def check_hierarchy_grants(
    scope: ReaderScope,
    read: HierarchyGrants,
    accepted: tuple[AcceptedGrant, ...] = ACCEPTED_GRANTS,
    accepted_roles: tuple[AcceptedRole, ...] = ACCEPTED_ROLES,
    accepted_shares: tuple[AcceptedShareGrant, ...] = ACCEPTED_SHARE_GRANTS,
) -> HierarchyRecord:
    """Raise GrantScopeError unless every row of the read passes.

    A role membership passes only on an AcceptedRole, and a row a share holds
    only on an AcceptedShareGrant. A row on an instance role never passes.
    Every other row, the rows each role holds included, passes as
    check_reader_grants passes it: in scope or an exact AcceptedGrant. The
    error names each refused row, its holder and its path.
    """
    roles: list[AcceptedRoleRow] = []
    shared: list[AcceptedShareGrantRow] = []
    memberships: list[GrantRow] = []
    others: list[GrantRow] = []
    refused: list[str] = []
    unread: list[str] = []
    for row, recorded in zip(read.rows, read.recorded, strict=True):
        if recorded.granted_to == SHARE_HOLDER:
            share = next((a for a in accepted_shares if a.matches(row)), None)
            if share is None:
                refused.append(_refusal(row))
                continue
            shared.append(
                AcceptedShareGrantRow(
                    share=row.grantee,
                    privilege=row.privilege,
                    on_type=row.on_type,
                    on_name=row.on_name,
                    answer=share.answer,
                    inherited_from=row.inherited_from,
                )
            )
        elif _grant_key(row.on_type) in _UNREAD_ROLE_TYPES:
            unread.append(_refusal(row, _UNREAD_NOTE))
        elif _is_membership(row.privilege, row.on_type):
            memberships.append(row)
        else:
            others.append(row)
    for row in memberships:
        role = next((a for a in accepted_roles if a.matches(row)), None)
        if role is None:
            refused.append(_refusal(row))
            continue
        roles.append(
            AcceptedRoleRow(
                grantee=row.grantee,
                on_type=row.on_type,
                on_name=row.on_name,
                answer=role.answer,
                inherited_from=row.inherited_from,
            )
        )
    grants, refused_grants = _sort_grants(scope, others, accepted)
    refused.extend(_refusal(row) for row in refused_grants)
    refused.extend(unread)
    if refused:
        names = "; ".join(refused)
        raise GrantScopeError(f"the reader may only read the four tables, but {names}")
    return HierarchyRecord(
        accepted_roles=roles,
        accepted_grants=grants,
        held_no_grants=list(read.held_no_grants),
        accepted_share_grants=shared,
    )


class EndpointPermissionRow(BaseModel):
    """The reader's own level on one serving endpoint.

    system_endpoint is True when the operator's list shows the endpoint with
    no id, as Databricks lists its own pay-per-token endpoints. It comes from
    that list, never from the name.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    endpoint: str
    level: str
    system_endpoint: bool


class EndpointScopeError(InfraError):
    """The reader can query a serving endpoint. The run ends here."""


# The only endpoint level that cannot query. Every other level, CAN_QUERY,
# CAN_MANAGE or one the API adds later, lets SQL call the endpoint through
# ai_query or another AI function, which the Unity Catalog grants do not show.
_VIEW_ONLY = "CAN_VIEW"
# The one level a named exception can accept.
_QUERY = "CAN_QUERY"
_SYSTEM_ENDPOINT_PREFIX = "databricks-"

EndpointRule = Literal["exact", "databricks-pay-per-token"]
_ENDPOINT_RULES: frozenset[str] = frozenset({"exact", "databricks-pay-per-token"})


@dataclass(frozen=True)
class AcceptedEndpoint:
    """CAN_QUERY on endpoints Ryan's answer accepts. Never CAN_MANAGE.

    The "exact" rule names each endpoint. The "databricks-pay-per-token" rule
    takes no names: it accepts any endpoint the operator lists with no id
    whose name starts with "databricks-", including ones Databricks adds
    later.
    """

    answer: str
    rule: EndpointRule
    names: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        _answer(self.answer)
        if self.rule not in _ENDPOINT_RULES:
            raise ValueError(f"the endpoint rule {self.rule!r} is not a known rule")
        if self.rule == "exact" and not self.names:
            raise ValueError("an exact rule needs names")
        if self.rule != "exact" and self.names:
            raise ValueError(f"the {self.rule} rule takes no names")
        if not all(self.names):
            raise ValueError("an accepted endpoint name is empty")

    def matches(self, row: EndpointPermissionRow) -> bool:
        if _grant_key(row.level) != _QUERY:
            return False
        if self.rule == "exact":
            return row.endpoint in self.names
        return row.system_endpoint and row.endpoint.startswith(_SYSTEM_ENDPOINT_PREFIX)


class AcceptedEndpointRow(BaseModel):
    """An endpoint level a named exception passed, for the run record."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    endpoint: str
    level: str
    answer: str


# The endpoint rules Ryan's answers accept: Q13 (a1), CAN_QUERY on exactly
# the 25 pay-per-token endpoints in the committed exception-rows file.
ACCEPTED_ENDPOINTS: tuple[AcceptedEndpoint, ...] = (
    AcceptedEndpoint("Q13 (a1)", "exact", frozenset(accepted_rows.Q13_A1_ENDPOINTS)),
)


def check_endpoint_permissions(
    rows: list[EndpointPermissionRow],
    accepted: tuple[AcceptedEndpoint, ...] = ACCEPTED_ENDPOINTS,
) -> list[AcceptedEndpointRow]:
    """Raise EndpointScopeError if the reader can query any serving endpoint.

    CAN_VIEW passes. Any other level ends the run, on the answering endpoint
    too, unless a named exception accepts it. It returns the rows a named
    exception passed, for the run record. The error names every refused level.
    """
    if not rows:
        raise InfraError("there are no serving endpoints to check")
    matched: list[AcceptedEndpointRow] = []
    refused: list[EndpointPermissionRow] = []
    for row in rows:
        if _grant_key(row.level) == _VIEW_ONLY:
            continue
        exception = next((a for a in accepted if a.matches(row)), None)
        if exception is None:
            refused.append(row)
            continue
        matched.append(
            AcceptedEndpointRow(
                endpoint=row.endpoint, level=row.level, answer=exception.answer
            )
        )
    if refused:
        names = "; ".join(
            f"it holds {row.level} on endpoint {row.endpoint}" for row in refused
        )
        raise EndpointScopeError(f"the reader may not query endpoints, but {names}")
    return matched


# What a Databricks SDK read can raise: an API error, a transport error it
# does not retry, or TimeoutError when its retries run out.
_SDK_READ_ERRORS = (DatabricksError, requests.RequestException, TimeoutError)


def _listed_endpoints(client: WorkspaceClient, who: str) -> dict[str, bool]:
    """Each endpoint name the client lists, mapped to whether it has no id."""
    listed: dict[str, bool] = {}
    for endpoint in client.serving_endpoints.list():
        if not endpoint.name:
            raise InfraError(f"a serving endpoint the {who} lists has no name")
        if endpoint.name in listed:
            raise InfraError(f"the {who} lists endpoint {endpoint.name} twice")
        listed[endpoint.name] = endpoint.id is None
    return listed


def read_endpoint_permissions(
    reader: WorkspaceClient, operator: WorkspaceClient
) -> list[EndpointPermissionRow]:
    """The reader's own level on every serving endpoint the operator lists.

    Both clients must report the same workspace id. The reader must list
    exactly the operator's endpoint names. As the reader, get(name) gives its
    level on each one; the operator only lists. A failed or incomplete read
    raises InfraError, never an empty list or "no access".
    """
    try:
        if reader.get_workspace_id() != operator.get_workspace_id():
            raise InfraError("the reader and operator are not the same workspace")
        system = _listed_endpoints(operator, "operator")
        if not system:
            raise InfraError("the operator lists no serving endpoints")
        if set(_listed_endpoints(reader, "reader")) != set(system):
            raise InfraError(
                "the reader does not see the same endpoints as the operator"
            )
        rows: list[EndpointPermissionRow] = []
        for name, system_endpoint in system.items():
            level = reader.serving_endpoints.get(name).permission_level
            if level is None:
                raise InfraError(
                    f"the reader has no permission level on endpoint {name}"
                )
            rows.append(
                EndpointPermissionRow(
                    endpoint=name, level=level.value, system_endpoint=system_endpoint
                )
            )
    except _SDK_READ_ERRORS as exc:
        raise InfraError("could not read serving endpoint permissions") from exc
    return rows


class ReaderGroup(BaseModel):
    """A group SCIM Me lists for the reader, with how it belongs."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: str
    membership: Literal["direct", "indirect"]


ACCOUNT_USERS = "account users"
WORKSPACE_USERS = "users"


class ReaderIdentities(BaseModel):
    """Who the reader is: its application id and the groups Me lists.

    A nested account group that Me does not list is missed. Stage B compares
    the service principal's own effective grants with the union over these.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    app_id: str
    groups: list[ReaderGroup]

    def principals(self) -> list[str]:
        """The service principal, each group, then account users once."""
        names = [self.app_id, *(group.name for group in self.groups)]
        return names if ACCOUNT_USERS in names else [*names, ACCOUNT_USERS]


# SCIM Me's group types: a direct member, or a member through another group.
_MEMBERSHIP: dict[str, Literal["direct", "indirect"]] = {
    "direct": "direct",
    "indirect": "indirect",
}


def read_reader_identities(
    reader: WorkspaceClient, app_id: uuid.UUID
) -> ReaderIdentities:
    """The reader's identities from its own SCIM Me, never anyone else's.

    The signed-in user must be the reader's application id. A group with no
    name, an unknown membership type, a group listed twice or a failed read
    raises InfraError.
    """
    try:
        me = reader.current_user.me()
    except _SDK_READ_ERRORS as exc:
        raise InfraError("could not read the reader's groups") from exc
    if me.user_name != str(app_id):
        raise InfraError(
            f"the grant read is for application {app_id}, "
            f"but {me.user_name!r} signed in"
        )
    groups: list[ReaderGroup] = []
    for group in me.groups or []:
        if not group.display:
            raise InfraError("a group the reader belongs to has no name")
        membership = _MEMBERSHIP.get(group.type or "")
        if membership is None:
            raise InfraError(
                f"the reader's group {group.display} has membership {group.type!r}"
            )
        if any(seen.name == group.display for seen in groups):
            raise InfraError(f"SCIM Me lists group {group.display} twice")
        groups.append(ReaderGroup(name=group.display, membership=membership))
    return ReaderIdentities(app_id=str(app_id), groups=groups)


# The grant read stops at these, and never returns part of a read. Stage B
# records the real call count; these are set well above the expected size.
MAX_GRANT_READ_CALLS = 10_000
GRANT_READ_SECONDS = 1_800.0


class UnityCatalogRead(BaseModel):
    """How the Databricks grant read ran, for the run record.

    The reader listed the securables as itself. The operator, named by its
    SCIM id, read each identity's effective grants on them.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    listed_as: str
    grants_read_as: str
    groups: list[ReaderGroup]
    principals: list[str]
    securables: int
    calls: int


@dataclass(frozen=True)
class ReaderGrants:
    """Every grant row in the reader's reach, and how the read ran."""

    rows: tuple[GrantRow, ...]
    read: UnityCatalogRead


class _ReadBudget:
    """Counts calls and checks the deadline before each one.

    A list call counts once when it starts. The SDK iterator fetches further
    pages inside that call without a count; the deadline is still checked for
    each listed item.
    """

    def __init__(
        self, max_calls: int, seconds: float, clock: Callable[[], float]
    ) -> None:
        self.max_calls = max_calls
        self.seconds = seconds
        self.clock = clock
        self.deadline = clock() + seconds
        self.calls = 0

    def check(self) -> None:
        if self.clock() > self.deadline:
            raise InfraError(
                f"reader grant read too large: over {self.seconds} seconds"
            )

    def spend(self) -> None:
        self.check()
        if self.calls >= self.max_calls:
            raise InfraError(
                f"reader grant read too large: more than {self.max_calls} calls"
            )
        self.calls += 1


def _listed_names(
    items: Iterable[Any], attr: str, what: str, budget: _ReadBudget
) -> list[str]:
    """Each name a list returns, read to its end, in order and once."""
    names: list[str] = []
    for item in items:
        budget.check()
        name = getattr(item, attr)
        if not name:
            raise InfraError(f"a {what} the reader lists has no name")
        if name not in names:
            names.append(name)
    return names


def _reader_securables(
    reader: WorkspaceClient, budget: _ReadBudget
) -> list[tuple[str, str]]:
    """Every securable the reader lists, as (grants API type, full name).

    BROWSE-only securables are listed too. A view or materialized view is a
    table to the grants API. A registered model's grants type is function.
    Service credentials are listed by purpose SERVICE, since storage
    credentials have their own list.
    """
    budget.spend()
    metastore = reader.metastores.current().metastore_id
    if not metastore:
        raise InfraError("the reader's metastore has no id")
    found = [("metastore", metastore)]
    budget.spend()
    catalogs = _listed_names(
        reader.catalogs.list(include_browse=True), "full_name", "catalog", budget
    )
    for catalog in catalogs:
        found.append(("catalog", catalog))
        budget.spend()
        schemas = _listed_names(
            reader.schemas.list(catalog, include_browse=True),
            "full_name",
            "schema",
            budget,
        )
        for full_schema in schemas:
            catalog_part, _, schema = full_schema.partition(".")
            if catalog_part != catalog or not schema:
                raise InfraError(
                    f"catalog {catalog} lists schema {full_schema} from elsewhere"
                )
            found.append(("schema", full_schema))
            budget.spend()
            tables = reader.tables.list(
                catalog,
                schema,
                include_browse=True,
                omit_columns=True,
                omit_properties=True,
            )
            found += [
                ("table", n)
                for n in _listed_names(tables, "full_name", "table", budget)
            ]
            budget.spend()
            functions = reader.functions.list(catalog, schema, include_browse=True)
            found += [
                ("function", n)
                for n in _listed_names(functions, "full_name", "function", budget)
            ]
            budget.spend()
            volumes = reader.volumes.list(catalog, schema, include_browse=True)
            found += [
                ("volume", n)
                for n in _listed_names(volumes, "full_name", "volume", budget)
            ]
            budget.spend()
            models = reader.registered_models.list(
                catalog_name=catalog, schema_name=schema, include_browse=True
            )
            found += [
                ("function", n)
                for n in _listed_names(models, "full_name", "registered model", budget)
            ]
    budget.spend()
    locations = reader.external_locations.list(include_browse=True)
    found += [
        ("external_location", n)
        for n in _listed_names(locations, "name", "external location", budget)
    ]
    budget.spend()
    credentials = reader.storage_credentials.list()
    found += [
        ("storage_credential", n)
        for n in _listed_names(credentials, "name", "storage credential", budget)
    ]
    budget.spend()
    services = reader.credentials.list_credentials(purpose=CredentialPurpose.SERVICE)
    found += [
        ("credential", n)
        for n in _listed_names(services, "name", "service credential", budget)
    ]
    budget.spend()
    connections = reader.connections.list()
    found += [
        ("connection", n)
        for n in _listed_names(connections, "name", "connection", budget)
    ]
    return list(dict.fromkeys(found))


def _effective_rows(
    operator: WorkspaceClient,
    securable: tuple[str, str],
    principal: str,
    budget: _ReadBudget,
) -> list[GrantRow]:
    """One principal's effective grants on one securable, every page.

    An inherited privilege becomes a row on the securable it comes from.
    """
    kind, name = securable
    rows: list[GrantRow] = []
    token: str | None = None
    while True:
        budget.spend()
        page = operator.grants.get_effective(
            kind, name, principal=principal, max_results=0, page_token=token
        )
        for assignment in page.privilege_assignments or []:
            if assignment.principal != principal:
                raise InfraError(
                    f"the grant read for {principal} returned a row for "
                    f"{assignment.principal}"
                )
            rows.extend(
                _grant_row(effective, kind, name, principal)
                for effective in assignment.privileges or []
            )
        token = page.next_page_token
        if not token:
            return rows


def _grant_row(
    effective: EffectivePrivilege, kind: str, name: str, principal: str
) -> GrantRow:
    if effective.privilege is None:
        raise InfraError(f"{principal} has a privilege with no name on {kind} {name}")
    source_type = effective.inherited_from_type
    source_name = effective.inherited_from_name
    if (source_type is None) != (not source_name):
        raise InfraError(
            f"{principal}'s {effective.privilege.value} on {kind} {name} has half "
            "an inherited source"
        )
    if source_type is None or not source_name:
        return GrantRow(
            grantee=principal,
            privilege=effective.privilege.value,
            on_type=kind.upper(),
            on_name=name,
        )
    on_type = source_type.value.upper()
    return GrantRow(
        grantee=principal,
        privilege=effective.privilege.value,
        on_type=on_type,
        on_name=source_name,
        inherited_from=f"{on_type} {source_name}",
    )


def read_reader_grants(  # noqa: PLR0913
    reader: WorkspaceClient,
    operator: WorkspaceClient,
    scope: ReaderScope,
    identities: ReaderIdentities,
    *,
    max_calls: int = MAX_GRANT_READ_CALLS,
    seconds: float = GRANT_READ_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> ReaderGrants:
    """Every Unity Catalog grant in the reader's reach, as rows.

    Both clients must report the same workspace id. The reader lists the
    securables it can see; that list is its own view. The operator reads
    grants.get_effective on each one for each identity. Rows are deduplicated
    on principal, privilege, type and name. The read must hold every contract
    grant in scope, or it raises "reader grant read incomplete". It raises
    "reader grant read too large" past max_calls or seconds, and returns
    nothing then. Any SDK or transport error raises InfraError.
    """
    if scope.platform is not Platform.DATABRICKS:
        raise ConfigError("the Unity Catalog grant read takes a Databricks scope")
    budget = _ReadBudget(max_calls, seconds, clock)
    principals = identities.principals()
    rows: dict[tuple[str, str, str, str], GrantRow] = {}
    try:
        budget.spend()
        reader_workspace = reader.get_workspace_id()
        budget.spend()
        if reader_workspace != operator.get_workspace_id():
            raise InfraError("the reader and operator are not the same workspace")
        budget.spend()
        operator_id = operator.current_user.me().id
        if not operator_id:
            raise InfraError("the operator has no SCIM id")
        securables = _reader_securables(reader, budget)
        for securable in securables:
            for principal in principals:
                for row in _effective_rows(operator, securable, principal, budget):
                    key = (row.grantee, row.privilege, row.on_type, row.on_name)
                    rows.setdefault(key, row)
    except _SDK_READ_ERRORS as exc:
        raise InfraError("could not read reader grants") from exc
    held = {
        (_grant_key(row.privilege), _grant_key(row.on_type), row.on_name)
        for row in rows.values()
    }
    missing = sorted(scope.allowed - held)
    if missing:
        names = "; ".join(
            f"no identity holds {privilege} on {kind} {name}"
            for privilege, kind, name in missing
        )
        raise InfraError(f"reader grant read incomplete: {names}")
    return ReaderGrants(
        rows=tuple(rows.values()),
        read=UnityCatalogRead(
            listed_as=identities.app_id,
            grants_read_as=operator_id,
            groups=identities.groups,
            principals=principals,
            securables=len(securables),
            calls=budget.calls,
        ),
    )


class WarehouseScopeError(InfraError):
    """The reader can use more than the bench warehouse. The run ends here."""


def _bench_id(bench: str) -> str:
    if not _WAREHOUSE_ID.fullmatch(bench):
        raise ConfigError(f"the bench warehouse {bench!r} is not a warehouse id")
    if bench == SHARED_WAREHOUSE:
        raise ConfigError("the bench warehouse cannot be the shared warehouse")
    return bench


@dataclass(frozen=True)
class AcceptedWarehouse:
    """One exact warehouse id Ryan's answer accepts in the reader's list.

    The shared warehouse can never be one.
    """

    answer: str
    warehouse_id: str

    def __post_init__(self) -> None:
        _answer(self.answer)
        if not _WAREHOUSE_ID.fullmatch(self.warehouse_id):
            raise ValueError(f"{self.warehouse_id!r} is not a warehouse id")
        if self.warehouse_id == SHARED_WAREHOUSE:
            raise ValueError("the shared warehouse can never be accepted")


class AcceptedWarehouseRow(BaseModel):
    """A listed warehouse a named exception passed, for the run record."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    warehouse_id: str
    answer: str


# The warehouses Ryan's answers accept. Filled only from those answers.
# Empty until then.
ACCEPTED_WAREHOUSES: tuple[AcceptedWarehouse, ...] = ()


def read_reader_warehouses(
    reader: WorkspaceClient, operator: WorkspaceClient
) -> list[str]:
    """Every warehouse id the reader lists, read to the end of the list.

    Both clients must report the same workspace id. The operator makes no
    other call. An empty list, an entry with no id, an id listed twice or a
    failed read raises InfraError.
    """
    ids: list[str] = []
    try:
        if reader.get_workspace_id() != operator.get_workspace_id():
            raise InfraError("the reader and operator are not the same workspace")
        for warehouse in reader.warehouses.list():
            if not warehouse.id:
                raise InfraError("a warehouse the reader lists has no id")
            if warehouse.id in ids:
                raise InfraError(f"the reader lists warehouse {warehouse.id} twice")
            ids.append(warehouse.id)
    except _SDK_READ_ERRORS as exc:
        raise InfraError("could not read the reader's warehouses") from exc
    if not ids:
        raise InfraError("the reader lists no warehouses")
    return ids


def check_reader_warehouses(
    ids: list[str],
    bench: str,
    accepted: tuple[AcceptedWarehouse, ...] = ACCEPTED_WAREHOUSES,
) -> list[AcceptedWarehouseRow]:
    """Raise WarehouseScopeError if the reader lists any other warehouse.

    The bench warehouse must be listed, or InfraError. Another warehouse
    passes only by a named exception on its exact id, whatever its level.
    The shared warehouse always ends the run. It returns the rows a named
    exception passed, for the run record.
    """
    bench = _bench_id(bench)
    if bench not in ids:
        raise InfraError(f"the reader does not list the bench warehouse {bench}")
    matched: list[AcceptedWarehouseRow] = []
    refused: list[str] = []
    for warehouse in ids:
        if warehouse == bench:
            continue
        exception = next((a for a in accepted if a.warehouse_id == warehouse), None)
        if exception is None:
            refused.append(warehouse)
            continue
        matched.append(
            AcceptedWarehouseRow(warehouse_id=warehouse, answer=exception.answer)
        )
    if refused:
        names = "; ".join(
            f"it lists the shared warehouse {w}"
            if w == SHARED_WAREHOUSE
            else f"it lists warehouse {w}"
            for w in refused
        )
        raise WarehouseScopeError(
            f"the reader may only use the bench warehouse {bench}, but {names}"
        )
    return matched


class WarehousePermissionRow(BaseModel):
    """One level one principal holds on the bench warehouse."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    principal: str
    level: str
    inherited: bool


# The levels that let the reader run statements and nothing more.
_WAREHOUSE_PASS = frozenset({"CAN_USE", "CAN_VIEW"})


def read_bench_warehouse_permissions(
    operator: WorkspaceClient, bench: str
) -> list[WarehousePermissionRow]:
    """The bench warehouse's access list, read by the operator by its id.

    The call names the bench id only. An empty list, an entry with no
    principal or more than one, an entry with no levels, a level with no
    name or a failed read raises InfraError.
    """
    bench = _bench_id(bench)
    try:
        acl = operator.warehouses.get_permissions(bench).access_control_list
    except _SDK_READ_ERRORS as exc:
        raise InfraError("could not read the bench warehouse permissions") from exc
    if not acl:
        raise InfraError("the bench warehouse has no permissions to read")
    rows: list[WarehousePermissionRow] = []
    for entry in acl:
        named = [
            n
            for n in (entry.group_name, entry.service_principal_name, entry.user_name)
            if n
        ]
        if not named:
            raise InfraError("the bench warehouse has an entry with no principal")
        if len(named) > 1:
            raise InfraError(
                "the bench warehouse has an entry with more than one principal"
            )
        if not entry.all_permissions:
            raise InfraError(
                f"the bench warehouse entry for {named[0]} has no permissions"
            )
        for permission in entry.all_permissions:
            if permission.permission_level is None:
                raise InfraError(
                    f"the bench warehouse entry for {named[0]} has a permission "
                    "with no level"
                )
            rows.append(
                WarehousePermissionRow(
                    principal=named[0],
                    level=permission.permission_level.value,
                    inherited=bool(permission.inherited),
                )
            )
    return rows


def check_warehouse_permissions(
    rows: list[WarehousePermissionRow], identities: ReaderIdentities, bench: str
) -> None:
    """Raise WarehouseScopeError if the reader's reach holds more than CAN_USE.

    The reach is the reader, each group Me lists, users and account users.
    CAN_USE and CAN_VIEW pass. Any other level, CAN_MONITOR included, ends
    the run. A row held by anyone else is not the reader's.
    """
    bench = _bench_id(bench)
    reach = {*identities.principals(), WORKSPACE_USERS}
    refused = [
        row
        for row in rows
        if row.principal in reach and _grant_key(row.level) not in _WAREHOUSE_PASS
    ]
    if refused:
        names = "; ".join(f"{row.principal} holds {row.level} on it" for row in refused)
        raise WarehouseScopeError(
            f"the reader may only use the bench warehouse {bench}, but {names}"
        )


SYSTEM_AI_NOT_CHECKED = (
    "system.ai AI Functions: not checked server-side. system.ai EXECUTE is "
    "unreadable; AI Functions on system models are covered client-side only"
)
# The securable types the grant read covers. MODEL is read as registered
# models with the function type, which Stage B checks.
GRANT_READ_TYPES = frozenset(
    {
        SecurableType.METASTORE,
        SecurableType.CATALOG,
        SecurableType.SCHEMA,
        SecurableType.TABLE,
        SecurableType.FUNCTION,
        SecurableType.VOLUME,
        SecurableType.MODEL,
        SecurableType.EXTERNAL_LOCATION,
        SecurableType.STORAGE_CREDENTIAL,
        SecurableType.CREDENTIAL,
        SecurableType.CONNECTION,
    }
)
# Every other securable type the SDK knows. The record names each one.
GRANT_TYPES_NOT_READ = frozenset(
    {
        SecurableType.AGENT_SERVICE,
        SecurableType.CLEAN_ROOM,
        SecurableType.EXTERNAL_METADATA,
        SecurableType.FEATURE,
        SecurableType.MCP_SERVICE,
        SecurableType.MODEL_PROVIDER_SERVICE,
        SecurableType.MODEL_SERVICE,
        SecurableType.PIPELINE,
        SecurableType.PROVIDER,
        SecurableType.RECIPIENT,
        SecurableType.SHARE,
        SecurableType.SKILL,
        SecurableType.STAGING_TABLE,
    }
)
UNITY_CATALOG_NOT_READ = (
    "Unity Catalog securable types not read: "
    + ", ".join(sorted(t.value for t in GRANT_TYPES_NOT_READ))
    + ", and online tables. The grant read covers the metastore, catalogs, "
    "schemas, tables and views, functions, volumes, registered models, external "
    "locations, storage credentials, service credentials and connections the "
    "reader lists. Registered models are read with the function type; unverified"
)
# A grant on one of the four AI service types may reach paid model calls, and
# SDK 0.170 has no list call for them. arq's F1 (a) ruling keeps them a named
# known limit.
AI_SERVICES_NOT_READ = (
    "Unity Catalog AI service securables not read: AGENT_SERVICE, "
    "MCP_SERVICE, MODEL_PROVIDER_SERVICE and MODEL_SERVICE. The SDK has no "
    "list call for them, and a grant on one may reach paid model calls. A "
    "known limit: the client-side AI checks are the only block"
)
NESTED_GROUP_NOT_READ = (
    "a grant through a nested account group that SCIM Me does not list is not "
    "read; Stage B compares the reader's own effective grants with the union "
    "over its groups"
)
WAREHOUSE_GROUP_ASSUMPTION = (
    "a warehouse the reader can use through a group is assumed to appear in its "
    "list; unverified"
)
# What a Databricks run's checks leave out, in the record's order.
DATABRICKS_NOT_CHECKED = (
    SYSTEM_AI_NOT_CHECKED,
    UNITY_CATALOG_NOT_READ,
    AI_SERVICES_NOT_READ,
    NESTED_GROUP_NOT_READ,
    WAREHOUSE_GROUP_ASSUMPTION,
)


class ReaderScopeRecord(BaseModel):
    """What the reader-scope checks let through, for the run record."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    accepted_grants: list[AcceptedGrantRow] | Literal["none"]
    accepted_endpoints: list[AcceptedEndpointRow] | Literal["none", "not applicable"]
    accepted_warehouses: list[AcceptedWarehouseRow] | Literal["none", "not applicable"]
    unity_catalog_read: UnityCatalogRead | Literal["not applicable"]
    not_checked: list[str]
    hierarchy: HierarchyRecord | Literal["not applicable"]


def reader_scope_record(  # noqa: PLR0913 - one argument per check's record
    platform: Platform,
    grants: list[AcceptedGrantRow],
    endpoints: list[AcceptedEndpointRow] | None,
    *,
    warehouses: list[AcceptedWarehouseRow] | None,
    unity_catalog: UnityCatalogRead | None,
    hierarchy: HierarchyRecord | None = None,
) -> ReaderScopeRecord:
    """The record of every named exception matched, or "none".

    Pass endpoints, warehouses and the Unity Catalog read on Databricks only.
    Pass the hierarchy check's record on Snowflake only, where it is needed.
    Anything else is ConfigError.
    """
    databricks = (endpoints, warehouses, unity_catalog)
    if platform is Platform.SNOWFLAKE:
        if any(part is not None for part in databricks):
            raise ConfigError(
                "endpoint, warehouse or Unity Catalog rows on a snowflake run"
            )
        if hierarchy is None:
            raise ConfigError("a snowflake run needs the hierarchy check's record")
        return ReaderScopeRecord(
            accepted_grants=grants or "none",
            accepted_endpoints="not applicable",
            accepted_warehouses="not applicable",
            unity_catalog_read="not applicable",
            not_checked=[],
            hierarchy=hierarchy,
        )
    if endpoints is None or warehouses is None or unity_catalog is None:
        raise ConfigError(
            f"a {platform.value} run needs endpoint, warehouse and Unity Catalog rows"
        )
    if hierarchy is not None:
        raise ConfigError(f"a hierarchy record on a {platform.value} run")
    return ReaderScopeRecord(
        accepted_grants=grants or "none",
        accepted_endpoints=endpoints or "none",
        accepted_warehouses=warehouses or "none",
        unity_catalog_read=unity_catalog,
        not_checked=list(DATABRICKS_NOT_CHECKED),
        hierarchy="not applicable",
    )
