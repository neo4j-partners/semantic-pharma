"""The Snowflake SQL backend over a fake driver [snowflake.md step 2.4]."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import snowflake.connector
from snowflake.connector import errors as sf
from snowflake.connector.network import (
    QUERY_IN_PROGRESS_ASYNC_CODE,
    SESSION_EXPIRED_GS_CODE,
    SnowflakeRestful,
)

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import pin_session_role
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeCredentials,
    SnowflakeEndpoint,
)
from pharma_eval.warehouse.sql import (
    DbApiBackend,
    SessionRenewalStop,
    SnowflakeBackend,
    SqlExecutionError,
    snowflake_backend,
    snowflake_connect,
)
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

USER_KEY = "PHARMA_SF_FIELD_SALES_USER"
KEY_PATH_KEY = "PHARMA_SF_FIELD_SALES_PRIVATE_KEY_PATH"
CREDENTIALS = SnowflakeCredentials(
    user=USER_KEY, private_key_path=KEY_PATH_KEY, role="FIELD_SALES"
)
ENDPOINT = SnowflakeEndpoint(
    account="acme-xy12345", warehouse="PHARMA_WH", database="PHARMA"
)
SF_PRINCIPAL = Principal(
    role=Role.FIELD_SALES, name="sf-field-sales", snowflake=CREDENTIALS
)
KEY_TEXT = "not-a-real-key\n"


@dataclass
class FakeCursor:
    rows: list[tuple[Any, ...]]
    error: BaseException | None
    executed: list[tuple[str, tuple[object, ...]]]
    description: list[tuple[str]] = field(default_factory=lambda: [("n",)])

    def execute(self, operation: str, *args: object) -> None:
        self.executed.append((operation, args))
        if self.error is not None:
            raise self.error

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return self.rows[:size]

    def close(self) -> None:
        return None


@dataclass
class FakeConnection:
    rows: list[tuple[Any, ...]]
    error: BaseException | None = None
    closed: bool = False
    executed: list[tuple[str, tuple[object, ...]]] = field(default_factory=list)

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.rows, self.error, self.executed)

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeDriver:
    """Stands in for snowflake.connector.connect and records each call."""

    rows: list[tuple[Any, ...]] = field(default_factory=list)
    statement_error: BaseException | None = None
    connect_error: BaseException | None = None
    calls: list[dict[str, object]] = field(default_factory=list)
    made: list[FakeConnection] = field(default_factory=list)

    def __call__(self, **kwargs: object) -> FakeConnection:
        self.calls.append(kwargs)
        if self.connect_error is not None:
            raise self.connect_error
        conn = FakeConnection(self.rows, self.statement_error)
        self.made.append(conn)
        return conn


def write_sign_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A key file and the role's sign-in names set to it."""
    path = tmp_path / "field_sales.p8"
    path.write_text(KEY_TEXT)
    monkeypatch.setenv(USER_KEY, "PHARMA_SVC")
    monkeypatch.setenv(KEY_PATH_KEY, str(path))
    return path


@pytest.fixture
def key_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return write_sign_in(tmp_path, monkeypatch)


@pytest.fixture
def sf_principal() -> Principal:
    return SF_PRINCIPAL


def fake_driver(monkeypatch: pytest.MonkeyPatch, driver: FakeDriver) -> FakeDriver:
    monkeypatch.setattr(snowflake.connector, "connect", driver)
    return driver


def test_connect_sets_the_role_endpoint_key_and_timeout(
    key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver())
    snowflake_connect(CREDENTIALS, ENDPOINT, 45)
    assert driver.calls == [
        {
            "account": "acme-xy12345",
            "user": "PHARMA_SVC",
            "private_key_file": str(key_file),
            "role": "FIELD_SALES",
            "warehouse": "PHARMA_WH",
            "database": "PHARMA",
            "paramstyle": "qmark",
            "session_parameters": {"STATEMENT_TIMEOUT_IN_SECONDS": 45},
        }
    ]


def test_connect_passes_a_login_timeout_when_one_is_set(
    key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver())
    snowflake_connect(CREDENTIALS, ENDPOINT, 45, login_timeout=30)
    assert [call.get("login_timeout") for call in driver.calls] == [30]


def test_connect_leaves_the_login_timeout_unset_by_default(
    key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver())
    snowflake_connect(CREDENTIALS, ENDPOINT, 45)
    assert [("login_timeout" in call) for call in driver.calls] == [False]


def test_a_missing_key_file_names_its_env_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver())
    monkeypatch.setenv(USER_KEY, "PHARMA_SVC")
    monkeypatch.setenv(KEY_PATH_KEY, str(tmp_path / "gone.p8"))
    with pytest.raises(ConfigError, match=KEY_PATH_KEY):
        snowflake_connect(CREDENTIALS, ENDPOINT, 45)
    assert driver.calls == []


def test_a_key_path_that_is_not_a_file_never_shows_its_contents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_driver(monkeypatch, FakeDriver())
    (tmp_path / "dir.p8").mkdir()
    (tmp_path / "dir.p8" / "inner").write_text(KEY_TEXT)
    monkeypatch.setenv(USER_KEY, "PHARMA_SVC")
    monkeypatch.setenv(KEY_PATH_KEY, str(tmp_path / "dir.p8"))
    with pytest.raises(ConfigError, match=KEY_PATH_KEY) as raised:
        snowflake_connect(CREDENTIALS, ENDPOINT, 45)
    assert "not-a-real-key" not in str(raised.value)


def test_unset_sign_in_names_every_key(monkeypatch: pytest.MonkeyPatch) -> None:
    driver = fake_driver(monkeypatch, FakeDriver())
    monkeypatch.delenv(USER_KEY, raising=False)
    monkeypatch.delenv(KEY_PATH_KEY, raising=False)
    with pytest.raises(ConfigError, match=f"{USER_KEY}, {KEY_PATH_KEY}"):
        snowflake_connect(CREDENTIALS, ENDPOINT, 45)
    assert driver.calls == []


@pytest.mark.usefixtures("key_file")
def test_rows_stop_at_the_row_limit(
    sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver(rows=[(i,) for i in range(5)]))
    backend = snowflake_backend(ENDPOINT)
    assert backend.platform is Platform.SNOWFLAKE
    cut = backend.execute("SELECT n FROM t", sf_principal, 3, 60)
    assert (cut.columns, cut.rows, cut.truncated) == (["n"], [[0], [1], [2]], True)
    whole = backend.execute("SELECT n FROM t", sf_principal, 5, 60)
    assert (whole.rows, whole.truncated) == ([[i] for i in range(5)], False)
    # One connection per principal and thread, opened with the call's timeout.
    assert len(driver.calls) == 1
    assert driver.calls[0]["session_parameters"] == {"STATEMENT_TIMEOUT_IN_SECONDS": 60}
    assert driver.made[0].executed == [("SELECT n FROM t", ())] * 2


@pytest.mark.usefixtures("key_file")
def test_a_snowflake_decimal_reaches_the_model_as_a_number(
    sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [(Decimal("12.5"), "x", 3, None)]
    fake_driver(monkeypatch, FakeDriver(rows=rows))
    out = snowflake_backend(ENDPOINT).execute("SELECT AVG(x)", sf_principal, 10, 60)
    assert out.rows == [[12.5, "x", 3, None]]
    assert isinstance(out.rows[0][0], float)
    # The run loop writes unknown types with default=str.
    assert json.dumps(out.rows, default=str) == '[[12.5, "x", 3, null]]'


def test_a_databricks_decimal_is_unchanged(principal: Principal) -> None:
    conn = FakeConnection(rows=[(Decimal("12.5"),)])
    backend = DbApiBackend(
        platform=Platform.DATABRICKS,
        connect=lambda p, t: conn,
        driver_errors=(Exception,),
    )
    out = backend.execute("SELECT AVG(x)", principal, 10, 60)
    assert out.rows == [[Decimal("12.5")]]
    assert json.dumps(out.rows, default=str) == '[["12.5"]]'


@pytest.mark.usefixtures("key_file")
def test_values_are_bound_by_the_server(
    sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver())
    backend = snowflake_backend(ENDPOINT)
    evil = "a\\' :b ?"
    backend.execute(
        "SELECT PARSE_JSON(:a)::ARRAY, :b, :a, :c",
        sf_principal,
        10,
        60,
        parameters={"a": evil, "b": '"; --', "c": None},
    )
    assert driver.calls[0]["paramstyle"] == "qmark"
    [conn] = driver.made
    assert conn.executed == [
        ("SELECT PARSE_JSON(?)::ARRAY, ?, ?, ?", ([evil, '"; --', evil, None],))
    ]


@pytest.mark.usefixtures("key_file")
def test_a_parameter_without_a_marker_is_an_error(
    sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver())
    backend = snowflake_backend(ENDPOINT)
    with pytest.raises(ValueError, match="no marker for x"):
        backend.execute("SELECT 1", sf_principal, 10, 60, parameters={"x": 1})
    assert driver.made == [] or driver.made[0].executed == []


def test_a_principal_without_snowflake_sign_in_cannot_connect(
    principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_driver(monkeypatch, FakeDriver())
    with pytest.raises(SqlExecutionError, match="no Snowflake sign-in"):
        snowflake_backend(ENDPOINT).execute("SELECT 1", principal, 10, 60)


# ------------------------------------------------------- arm S, the layer reader

USE_LAYER_READER = "USE SECONDARY ROLES PHARMA_LAYER_READER"


def _statements(conn: FakeConnection) -> list[str]:
    return [sql for sql, _ in conn.executed]


def test_a_layer_session_turns_the_layer_reader_on_after_each_sign_in(
    key_file: Path, monkeypatch: pytest.MonkeyPatch, sf_principal: Principal
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver(rows=[(1,)]))
    backend = snowflake_backend(ENDPOINT, layer_reader=True)
    backend.execute("SELECT 1", sf_principal, 1, 5)
    backend.execute("SELECT 2", sf_principal, 1, 5)
    [first] = driver.made
    assert _statements(first) == [USE_LAYER_READER, "SELECT 1", "SELECT 2"]
    assert driver.calls[0]["role"] == "FIELD_SALES"
    # A broken connection is dropped, and the next sign-in turns the role on again.
    first.error = snowflake.connector.errors.OperationalError("connection lost")
    with pytest.raises(InfraError):
        backend.execute("SELECT 3", sf_principal, 1, 5)
    backend.execute("SELECT 4", sf_principal, 1, 5)
    [_, second] = driver.made
    assert _statements(second) == [USE_LAYER_READER, "SELECT 4"]


def test_a_refused_layer_reader_closes_the_session_and_ends_the_run(
    key_file: Path, monkeypatch: pytest.MonkeyPatch, sf_principal: Principal
) -> None:
    refused = snowflake.connector.errors.ProgrammingError("role not granted")
    driver = fake_driver(monkeypatch, FakeDriver(statement_error=refused))
    backend = snowflake_backend(ENDPOINT, layer_reader=True)
    for _ in range(2):
        with pytest.raises(InfraError, match=r"USE SECONDARY ROLES.*not granted"):
            backend.execute("SELECT 1", sf_principal, 1, 5)
    # Nothing runs on the session, and it is not kept for the next statement.
    assert [_statements(c) for c in driver.made] == [[USE_LAYER_READER]] * 2
    assert all(c.closed for c in driver.made)


def test_a_plain_session_turns_no_role_on(
    key_file: Path, monkeypatch: pytest.MonkeyPatch, sf_principal: Principal
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver(rows=[(1,)]))
    snowflake_backend(ENDPOINT).execute("SELECT 1", sf_principal, 1, 5)
    assert _statements(driver.made[0]) == ["SELECT 1"]


# 390112: the server asks for a session renewal. The driver renews and re-sends the
# statement with transport retries on, so one statement could run and bill twice.


def driver_rest(
    replies: list[dict[str, Any]],
) -> tuple[SnowflakeRestful, list[str]]:
    """The connector's own SnowflakeRestful, with fetch answering replies in order.

    __init__ is skipped because it sets process-wide OCSP settings. Each fetch
    records its method, so a test counts the POSTs and GETs the driver sent.
    """
    rest: Any = object.__new__(SnowflakeRestful)
    rest._host, rest._port, rest._protocol = "acme.example", 443, "https"
    rest._inject_client_pause = 0
    rest._connection = SimpleNamespace(
        service_name=None, _probe_connection=False, _authenticator="SNOWFLAKE_JWT"
    )
    rest._token, rest._master_token = "session-token", "master-token"
    sent: list[str] = []
    answers = iter(replies)

    def fetch(method: str, *args: object, **kwargs: object) -> dict[str, Any]:
        sent.append(method)
        return next(answers)

    rest.fetch = fetch
    return rest, sent


@dataclass
class RestCursor:
    """Sends each statement through the connection's rest, as cmd_query does."""

    rest: Any
    description: list[tuple[str]] = field(default_factory=lambda: [("n",)])

    def execute(self, operation: str, *args: object, **options: bool) -> None:
        self.rest.request(
            "/queries/v1/query-request",
            {"sqlText": operation},
            _no_retry=options.get("_no_retry", False),
        )

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return []

    def close(self) -> None:
        return None


@dataclass
class RestConnection:
    rest: Any
    closed: bool = False

    def cursor(self) -> RestCursor:
        return RestCursor(self.rest)

    def close(self) -> None:
        self.closed = True


def no_retry_backend() -> SnowflakeBackend:
    """The demo's reader backend: one session, no_retry, over snowflake_connect."""
    return SnowflakeBackend(
        platform=Platform.SNOWFLAKE,
        connect=lambda principal, timeout_s: snowflake_connect(
            CREDENTIALS, ENDPOINT, timeout_s, stop_on_renewal=True
        ),
        driver_errors=(sf.Error,),
        connection_errors=(sf.InterfaceError, sf.OperationalError),
        timeout_markers=(),
        per_thread=False,
        no_retry=True,
    )


def run_once(
    monkeypatch: pytest.MonkeyPatch, sf_principal: Principal, rest: SnowflakeRestful
) -> RestConnection:
    conn = RestConnection(rest)
    monkeypatch.setattr(snowflake.connector, "connect", lambda **_: conn)
    backend = no_retry_backend()
    with pytest.raises(InfraError, match="Snowflake reply lost") as raised:
        backend.execute("SELECT 1", sf_principal, 1, 5)
    assert isinstance(raised.value.__cause__, SessionRenewalStop)
    assert conn.closed
    assert not backend._connections
    return conn


def test_a_renewal_request_on_the_post_sends_the_statement_once(
    key_file: Path, monkeypatch: pytest.MonkeyPatch, sf_principal: Principal
) -> None:
    rest, sent = driver_rest([{"code": SESSION_EXPIRED_GS_CODE}])
    run_once(monkeypatch, sf_principal, rest)
    assert sent == ["post"]


def test_a_renewal_request_while_polling_sends_the_statement_once(
    key_file: Path, monkeypatch: pytest.MonkeyPatch, sf_principal: Principal
) -> None:
    in_progress = {
        "code": QUERY_IN_PROGRESS_ASYNC_CODE,
        "data": {"getResultUrl": "/queries/q-1/result"},
    }
    rest, sent = driver_rest([in_progress, {"code": SESSION_EXPIRED_GS_CODE}])
    run_once(monkeypatch, sf_principal, rest)
    assert sent == ["post", "get"]


def test_the_driver_still_renews_through_renew_session() -> None:
    # The hook replaces this method. If a driver release renames it, the hook
    # would set an attribute nothing calls, and a 390112 would re-send again.
    assert callable(getattr(SnowflakeRestful, "_renew_session", None))


def test_a_connection_without_its_rest_client_is_closed_and_ends_the_run(
    key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = RestConnection(rest=None)
    monkeypatch.setattr(snowflake.connector, "connect", lambda **_: conn)
    with pytest.raises(InfraError, match="without its REST client"):
        snowflake_connect(CREDENTIALS, ENDPOINT, 45, stop_on_renewal=True)
    assert conn.closed


def test_the_shared_backend_keeps_the_drivers_own_renewal(
    key_file: Path, monkeypatch: pytest.MonkeyPatch, sf_principal: Principal
) -> None:
    # Only the demo reader stops on 390112. The agent, scoring and preflight
    # paths connect without stop_on_renewal and renew as the driver does.
    renewed: list[SnowflakeRestful] = []

    def renew(self: SnowflakeRestful) -> dict[str, bool]:
        renewed.append(self)
        return {"success": False}

    monkeypatch.setattr(SnowflakeRestful, "_renew_session", renew)
    rest, sent = driver_rest([{"code": SESSION_EXPIRED_GS_CODE}])
    conn = RestConnection(rest)
    monkeypatch.setattr(snowflake.connector, "connect", lambda **_: conn)
    snowflake_backend(ENDPOINT).execute("SELECT 1", sf_principal, 1, 5)
    assert renewed == [rest]
    assert sent == ["post"]


def test_a_renewal_request_while_pinning_the_role_closes_and_ends_the_run(
    key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rest, sent = driver_rest([{"code": SESSION_EXPIRED_GS_CODE}])
    conn = RestConnection(rest)
    monkeypatch.setattr(snowflake.connector, "connect", lambda **_: conn)
    snowflake_connect(CREDENTIALS, ENDPOINT, 45, stop_on_renewal=True)
    with pytest.raises(InfraError, match="Snowflake role check") as raised:
        pin_session_role(conn, "FIELD_SALES")
    assert "SessionRenewalStop errno None" in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert conn.closed
    assert sent == ["post"]
