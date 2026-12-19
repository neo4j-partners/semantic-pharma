"""DB-API execution, result limits and Snowflake connection setup."""

from __future__ import annotations

import contextlib
import logging
import re
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, NoReturn, Protocol

import numpy as np
import snowflake.connector
from snowflake.connector import SnowflakeConnection
from snowflake.connector import errors as sf

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import (
    InfraError,
    error_text,
    infra_error,
    is_infra_failure,
    is_statement_timeout,
)
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeCredentials,
    SnowflakeEndpoint,
)
from pharma_eval.warehouse_names import USE_LAYER_READER
from pharma_semantic.shared.tool_contract import Platform, trim_rows

log = logging.getLogger(__name__)

# How every SqlTimeoutError's message starts. The runner finds a SQL timeout in the
# tool envelopes by it, for the load stop above 1 worker and the timeout count.
SQL_TIMEOUT_TEXT = "query timed out after"


class SqlExecutionError(Exception):
    """A statement failed on the platform. The message is shown to the model."""

    def __init__(self, message: str, *, statement_id: str | None = None) -> None:
        super().__init__(message)
        self.statement_id = statement_id


class SqlTimeoutError(SqlExecutionError):
    """A statement ran past the time limit."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False
    statement_id: str | None = None


def _statement_id(source: object) -> str | None:
    """Read the driver's per-statement identity without issuing another query."""
    for attribute in ("sfqid", "query_id"):
        value = getattr(source, attribute, None)
        if isinstance(value, str) and value.strip():
            return value
    return None


class SqlBackend(Protocol):
    """Runs one statement. ``parameters`` are the values of the statement's
    ``:name`` markers. A backend sends them beside the text and never writes a
    value into it (B3 tool contract revision 3.1, P5 and P6 binding)."""

    @property
    def platform(self) -> Platform: ...

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult: ...


class DbApiCursor(Protocol):
    @property
    def description(self) -> Sequence[Sequence[object]] | None: ...

    @property
    def execute(self) -> Callable[..., object]: ...

    def fetchmany(self, size: int) -> list[Any]: ...

    def close(self) -> object: ...


class DbApiConnection(Protocol):
    def cursor(self) -> DbApiCursor: ...

    def close(self) -> None: ...


def plain_value(value: object) -> object:
    """``value`` with numpy types made plain Python, so a cell reaches the model
    as JSON shows it. databricks-sql-connector returns each ARRAY cell as a numpy
    array, which ``to_json`` would print as its repr. An array becomes a list and
    a numpy scalar its Python value, through lists, tuples and dict values. Every
    other value is returned exactly as it is."""
    if isinstance(value, np.ndarray):
        return plain_value(value.tolist())
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, list):
        return [plain_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(plain_value(item) for item in value)
    if isinstance(value, dict):
        return {key: plain_value(item) for key, item in value.items()}
    return value


def fetch_limited(
    cursor: DbApiCursor,
    sql: str,
    max_rows: int,
    *,
    parameters: Mapping[str, object] | Sequence[object] | None = None,
    options: Mapping[str, object] | None = None,
) -> QueryResult:
    """Execute and fetch at most max_rows rows; flag truncation. ``parameters``
    go to the cursor beside the text, as the DB-API named-parameter dict, or as
    a list for a driver that binds by position. ``options`` are the driver's own
    execute keywords."""
    extra = dict(options or {})
    if parameters is None:
        cursor.execute(sql, **extra)
    elif isinstance(parameters, Mapping):
        cursor.execute(sql, dict(parameters), **extra)
    else:
        cursor.execute(sql, list(parameters), **extra)
    columns = [str(col[0]) for col in cursor.description or ()]
    fetched = cursor.fetchmany(max_rows + 1) if columns else []
    kept, truncated = trim_rows(fetched, max_rows)
    rows = [[plain_value(cell) for cell in row] for row in kept]
    return QueryResult(columns, rows, truncated, statement_id=_statement_id(cursor))


@dataclass(frozen=True)
class _ConnectionKey:
    """Display names can be shared across roles and sign-in configurations."""

    thread_id: int
    principal: Principal = field(repr=False)


@dataclass
class DbApiBackend:
    """A backend over any DB-API connection factory keyed by principal.

    driver_errors fail one statement. connect_errors cover credentials, auth and
    driver failures while opening a connection. connection_errors, and any
    infrastructure failure, mean the cached connection may be broken, so it is closed
    and dropped and the next call reconnects.

    A DB-API connection is not safe across threads, so by default each thread
    gets its own connection per principal. With per_thread False one connection
    per principal serves every thread, for a backend used by one thread at a
    time, so the session opened ahead of a run is the one its statement uses.
    The lock guards only the cache.

    session_role is the warehouse role every session is pinned to and checked
    against, or None when the backend pins no role beyond the credentials'.

    pharma_eval.warehouse.errors decides which errors are infrastructure failures. Those
    raise InfraError and end the run. The rest are statement errors the model sees.
    """

    platform: Platform
    connect: Callable[[Principal, int], DbApiConnection] = field(repr=False)
    driver_errors: tuple[type[BaseException], ...]
    connect_errors: tuple[type[BaseException], ...] = (ConfigError,)
    connection_errors: tuple[type[BaseException], ...] = ()
    timeout_markers: tuple[str, ...] = ("timeout", "timed out", "time limit")
    per_thread: bool = True
    session_role: str | None = None
    _connections: dict[_ConnectionKey, DbApiConnection] = field(
        default_factory=dict, repr=False
    )
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _key(self, principal: Principal) -> _ConnectionKey:
        thread_id = threading.get_ident() if self.per_thread else 0
        return _ConnectionKey(thread_id, principal)

    def _connection(self, principal: Principal, timeout_s: int) -> DbApiConnection:
        key = self._key(principal)
        with self._lock:
            conn = self._connections.get(key)
        if conn is None:
            try:
                conn = self.connect(principal, timeout_s)
            except (*self.connect_errors, *self.driver_errors) as exc:
                if is_infra_failure(exc):
                    raise infra_error(f"{self.platform} connect", exc) from exc
                raise SqlExecutionError(
                    f"could not connect as {principal.name}: {error_text(exc)}"
                ) from exc
            with self._lock:
                self._connections[key] = conn
        return conn

    def open(self, principal: Principal, timeout_s: int) -> None:
        """Open the session for principal now, this thread's unless per_thread
        is False, so its sign-in and session checks run before any task
        statement."""
        self._connection(principal, timeout_s)

    def _drop(self, principal: Principal) -> None:
        with self._lock:
            conn = self._connections.pop(self._key(principal), None)
        if conn is None:
            return
        try:
            conn.close()
        except self.driver_errors:
            log.warning("closing a broken %s connection failed", self.platform)

    def classify(
        self, exc: BaseException, timeout_s: int
    ) -> InfraError | SqlExecutionError:
        """How a driver error is reported: InfraError or a statement error.

        is_infra_failure is the rule. A statement that runs past the time limit is
        the model's to handle, so it stays a SqlTimeoutError.
        """
        if is_infra_failure(exc):
            return infra_error(str(self.platform), exc)
        if is_statement_timeout(exc) or any(
            marker in str(exc).lower() for marker in self.timeout_markers
        ):
            return SqlTimeoutError(f"{SQL_TIMEOUT_TEXT} {timeout_s} s")
        return SqlExecutionError(error_text(exc))

    def _bound(
        self, sql: str, parameters: Mapping[str, object] | None
    ) -> tuple[str, Mapping[str, object] | Sequence[object] | None]:
        """The text and the parameters as this driver takes them."""
        return sql, parameters

    def _options(self) -> Mapping[str, object]:
        """The driver's own execute keywords for every statement."""
        return {}

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        sql, values = self._bound(sql, parameters)
        conn = self._connection(principal, timeout_s)
        statement_id = None
        try:
            with contextlib.closing(conn.cursor()) as cursor:
                try:
                    return fetch_limited(
                        cursor,
                        sql,
                        max_rows,
                        parameters=values,
                        options=self._options(),
                    )
                except self.driver_errors:
                    # Databricks clears query_id when the cursor closes.
                    statement_id = _statement_id(cursor)
                    raise
        except self.driver_errors as exc:
            error = self.classify(exc, timeout_s)
            error.statement_id = _statement_id(exc) or statement_id
            if isinstance(exc, self.connection_errors) or is_infra_failure(exc):
                self._drop(principal)
            raise error from exc

    def close(self) -> None:
        """Close every cached connection. A connection that fails to close is
        logged and skipped, so the others still close."""
        with self._lock:
            connections = list(self._connections.items())
            self._connections.clear()
        for key, conn in connections:
            # The cleanup boundary: a dead socket can raise an OSError or another
            # non-driver error here, and the other connections must still close.
            try:
                conn.close()
            except Exception as exc:
                # Logging the original exception would reattach the SDK config dump.
                safe = infra_error(str(self.platform), exc)
                log.warning(
                    "closing the %s connection for %s failed: %s",
                    self.platform,
                    key.principal.name,
                    error_text(exc),
                    exc_info=safe.with_traceback(exc.__traceback__),
                )


class SessionRenewalStop(Exception):  # noqa: N818 - a stop, not a failure to handle
    """Snowflake asked this session to renew (code 390112).

    The driver would renew and then send the statement again with its transport
    retries on, so one statement could run and bill twice. The run stops instead.
    It is neither an InfraError nor a driver error, so SnowflakeBackend with
    no_retry drops the session and ends the run.
    """


def snowflake_connect(
    credentials: SnowflakeCredentials,
    endpoint: SnowflakeEndpoint,
    timeout_s: int,
    *,
    stop_on_renewal: bool = False,
    login_timeout: int | None = None,
) -> DbApiConnection:
    """One snowflake-connector-python connection with key pair auth.

    The user and key path come from the environment through credentials.sign_in.
    The role is always set, so the session never runs as the user's default role.
    The key is unencrypted, so the driver reads the file with no passphrase.
    With stop_on_renewal, which is for the demo reader alone, a 390112 renewal
    request on this connection ends the run (_stop_on_renewal). Every other
    caller keeps the driver's own renewal. login_timeout, when set, bounds the
    sign-in in seconds; None leaves the driver's default.
    """

    sign_in = credentials.sign_in()
    if not sign_in.private_key_path.is_file():
        raise ConfigError(
            f"the Snowflake private key file that "
            f"{credentials.private_key_path_key} names is not a file"
        )
    extra: dict[str, int] = {}
    if login_timeout is not None:
        extra["login_timeout"] = login_timeout
    conn = snowflake.connector.connect(
        account=endpoint.account,
        user=sign_in.user,
        private_key_file=str(sign_in.private_key_path),
        role=sign_in.role,
        warehouse=endpoint.warehouse,
        database=endpoint.database,
        # The server binds each ? marker. The default style would write the
        # values into the text on the client.
        paramstyle="qmark",
        session_parameters={"STATEMENT_TIMEOUT_IN_SECONDS": timeout_s},
        **extra,
    )
    if stop_on_renewal:
        _stop_on_renewal(conn)
    return conn


def _stop_on_renewal(conn: SnowflakeConnection) -> None:
    """Make a 390112 renewal request raise SessionRenewalStop on this connection.

    The driver renews in _post_request and in _get_request while it polls. Both
    catch only ReauthenticationRequest, so the stop leaves the driver at once. Only
    this connection's REST client changes, never the driver class.
    """
    rest = conn.rest
    if rest is None:
        conn.close()
        raise InfraError("the Snowflake connection opened without its REST client")

    def stop() -> NoReturn:
        raise SessionRenewalStop(
            "Snowflake asked to renew the session (390112). A renewal would send "
            "the statement again, so the run stops"
        )

    rest._renew_session = stop  # type: ignore[method-assign]


def positional(sql: str, parameters: Mapping[str, object]) -> tuple[str, list[object]]:
    """Each declared ``:name`` marker as ``?``, and the values in marker order.

    Only the declared names are read, so a ``::`` cast is left as it is. The
    connector has no named style that the server binds, only qmark and numeric.
    """
    declared = "|".join(map(re.escape, parameters))
    values: list[object] = []

    def mark(found: re.Match[str]) -> str:
        values.append(parameters[found[1]])
        return "?"

    text = re.sub(rf"(?<![:\w]):({declared})\b", mark, sql)
    if unused := [n for n in parameters if not re.search(rf":{re.escape(n)}\b", sql)]:
        raise ValueError(f"the statement has no marker for {', '.join(unused)}")
    return text, values


def snowflake_value(value: object) -> object:
    """A Decimal as a float, so the model sees a number. Snowflake returns many
    computed numbers, such as averages, as Decimal. Every other value is returned
    exactly as it is."""
    return float(value) if isinstance(value, Decimal) else value


@dataclass
class SnowflakeBackend(DbApiBackend):
    """DbApiBackend for Snowflake. It binds parameters on the server, and it
    turns each Decimal cell into a float.

    With no_retry the driver's transport retries are off for the first POST of
    each statement. It then reads a lost reply as an empty response and fails
    outside its own error types. A 390112 renewal request would re-send the
    statement with retries on, so the demo connects with stop_on_renewal and
    snowflake_connect turns it into a SessionRenewalStop. Any such failure
    drops the session and ends the run.
    """

    # Bound to this connection pool at construction, never switched per query.
    layer_reader: bool = False
    no_retry: bool = False

    def _options(self) -> Mapping[str, object]:
        return {"_no_retry": True} if self.no_retry else {}

    def _bound(
        self, sql: str, parameters: Mapping[str, object] | None
    ) -> tuple[str, Sequence[object] | None]:
        return positional(sql, parameters) if parameters else (sql, None)

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        try:
            result = super().execute(
                sql, principal, max_rows, timeout_s, parameters=parameters
            )
        except (SqlExecutionError, InfraError):
            raise
        except Exception as exc:
            if not self.no_retry:
                raise
            self._drop(principal)
            raise infra_error("Snowflake reply lost or unreadable", exc) from exc
        result.rows = [[snowflake_value(cell) for cell in row] for row in result.rows]
        return result


def _use_layer_reader(conn: DbApiConnection) -> None:
    """Turn the layer reader on for this session, or close it and end the run."""

    try:
        with contextlib.closing(conn.cursor()) as cursor:
            cursor.execute(USE_LAYER_READER)
    except sf.Error as exc:
        conn.close()
        raise infra_error(USE_LAYER_READER, exc) from exc


def snowflake_backend(
    endpoint: SnowflakeEndpoint, *, layer_reader: bool = False
) -> SnowflakeBackend:
    """Snowflake virtual warehouse via snowflake-connector-python and key pair auth.

    Each principal signs in with its role's user and key path from the environment.
    A timeout is found by the server's error code, never by message text.

    With layer_reader, which is for arm S alone, each new session turns the layer
    reader on as a secondary role. The primary role stays the principal's, so the
    row access policy sees the same CURRENT_ROLE(). UNTESTED: no Snowflake access.
    """

    def connect(principal: Principal, timeout_s: int) -> DbApiConnection:
        if (credentials := principal.snowflake) is None:
            raise ConfigError(f"principal {principal.name} has no Snowflake sign-in")
        conn = snowflake_connect(credentials, endpoint, timeout_s)
        if layer_reader:
            _use_layer_reader(conn)
        return conn

    return SnowflakeBackend(
        platform=Platform.SNOWFLAKE,
        layer_reader=layer_reader,
        connect=connect,
        driver_errors=(sf.Error,),
        connection_errors=(sf.InterfaceError, sf.OperationalError),
        timeout_markers=(),
    )


@contextlib.contextmanager
def closing_backends(backends: dict[Platform, Any]) -> Iterator[dict[Platform, Any]]:
    """Close every backend that has a close method on exit.

    A backend that fails to close is logged and skipped. The others still close, and
    an error raised inside the block is not replaced by the close error, so the run
    keeps its own message and exit code.
    """
    try:
        yield backends
    finally:
        for platform, backend in backends.items():
            close = getattr(backend, "close", None)
            if not callable(close):
                continue
            # The cleanup boundary: a backend can be any driver, so any close
            # failure is logged here rather than raised.
            try:
                close()
            except Exception:
                log.warning("closing the %s backend failed", platform, exc_info=True)
