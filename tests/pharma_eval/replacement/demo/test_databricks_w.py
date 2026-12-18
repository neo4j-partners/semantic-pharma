"""The Azure Databricks demo W path sends each statement once [DEMO.2].

Simulated connections only. The retry policy under test is the installed
driver's own, built offline from the options the demo passes. Acceptance rules:

- The target is the configured warehouse. The shared warehouse
  1ad956697a680c71, a path that is not a SQL warehouse and a path for another
  warehouse are refused before sign-in.
- After sign-in the driver cannot resend a request: not after a lost reply, a
  dropped connection, a redirect or a 429 or 503 answer.
- A session on any client other than the pinned Thrift client is closed and
  ends the run.
- Before any SQL connection opens, the SDK reads who signed in (SCIM Me, a
  REST read with no warehouse compute). A service principal's userName is its
  application id, and it must equal the reader application id the run
  configures. A mismatch, an answer with no application id or any failure of
  the read (an SDK error, a rejected OAuth secret, exhausted retries) ends the
  run with a typed error and no SQL connection. The read is tried once, with
  no SDK retry, and its HTTP timeout is the statement timeout. A missing or
  malformed reader id is refused when the backend is built.
- The session opened ahead of the run is the one the task statement uses,
  even when the statement runs on another thread.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import databricks.sql
import pytest
from databricks.sdk.errors import DatabricksError
from databricks.sdk.retries import retried
from databricks.sdk.service import iam
from databricks.sql.auth.authenticators import AuthProvider
from databricks.sql.auth.retry import CommandType, DatabricksRetryPolicy
from databricks.sql.backend.thrift_backend import ThriftDatabricksClient
from databricks.sql.common.unified_http_client import UnifiedHttpClient
from databricks.sql.types import SSLOptions
from urllib3 import HTTPResponse, HTTPSConnectionPool
from urllib3.connection import HTTPSConnection
from urllib3.exceptions import (
    MaxRetryError,
    NewConnectionError,
    ProtocolError,
    ReadTimeoutError,
)

from pharma_eval.warehouse import demo
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import SHARED_WAREHOUSE, databricks_demo_backend
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import DatabricksCredentials, Principal
from pharma_settings.roles import Role

HOST = "adb-1234567890123456.7.azuredatabricks.net"
WAREHOUSE = "0123456789abcdef"
PATH = f"/sql/1.0/warehouses/{WAREHOUSE}"
READER = "11111111-2222-3333-4444-555555555555"
BROAD = "99999999-8888-7777-6666-555555555555"
TARGET = {
    "host": HOST,
    "http_path": PATH,
    "warehouse_id": WAREHOUSE,
    "catalog": "pharma_demo",
    "reader_application_id": READER,
}
MARKET = Principal(
    Role.MARKET_ACCESS,
    "market-access-demo",
    databricks=Mock(spec=DatabricksCredentials),
)
TASK = "SELECT chnl_nm FROM pharma_demo.ref.chnl"


@dataclass
class Cursor:
    description: list[tuple[str]] = field(default_factory=lambda: [("chnl_nm",)])
    query_id: str = "01ef-task"
    closed: bool = False

    def execute(self, sql: str, *args: object) -> None:
        return None

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return [("Commercial",)]

    def close(self) -> None:
        self.closed = True


@dataclass
class Connection:
    session: SimpleNamespace
    closed: bool = False

    def cursor(self) -> Cursor:
        return Cursor()

    def close(self) -> None:
        self.closed = True


def thrift_client(http_path: str, **options: Any) -> ThriftDatabricksClient:  # noqa: ANN401
    """The driver's real Thrift client, built offline. Nothing connects."""
    return ThriftDatabricksClient(
        HOST,
        443,
        http_path,
        [],
        AuthProvider(),
        SSLOptions(),
        http_client=Mock(spec=UnifiedHttpClient),
        **options,
    )


def lost_reply() -> ReadTimeoutError:
    return ReadTimeoutError(HTTPSConnectionPool(HOST), "/sql", "read timed out")


@dataclass
class Driver:
    """databricks.sql.connect with the real Thrift client built offline."""

    client: str = "thrift"
    calls: list[dict[str, Any]] = field(default_factory=list)
    made: list[Connection] = field(default_factory=list)

    def __call__(self, **kwargs: object) -> Connection:
        self.calls.append(kwargs)
        options: dict[str, Any] = {k: v for k, v in kwargs.items() if k.startswith("_")}
        backend: object = thrift_client(str(kwargs["http_path"]), **options)
        if self.client != "thrift":
            backend = SimpleNamespace(retry_policy=None)
        conn = Connection(SimpleNamespace(backend=backend))
        self.made.append(conn)
        return conn


def scim_me(user_name: str | None) -> iam.User:
    """The SCIM Me answer for a service principal, parsed by the SDK."""
    body: dict[str, Any] = {
        "id": "4815162342",
        "displayName": "pharma-sp-q1-market-access",
        "active": True,
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
    }
    if user_name is not None:
        body["userName"] = user_name
    return iam.User.from_dict(body)


@dataclass
class Workspace:
    """databricks.sdk.WorkspaceClient, answering current_user.me()."""

    answer: iam.User | Exception = field(default_factory=lambda: scim_me(READER))
    configs: list[Any] = field(default_factory=list)
    events: list[str] = field(default_factory=list)

    def __call__(self, *, config: object) -> SimpleNamespace:
        self.configs.append(config)
        return SimpleNamespace(current_user=SimpleNamespace(me=self.me))

    def me(self) -> iam.User:
        self.events.append("me")
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def workspace(monkeypatch: pytest.MonkeyPatch) -> Workspace:
    fake = Workspace()
    monkeypatch.setattr(demo, "WorkspaceClient", fake)
    return fake


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch, workspace: Workspace) -> Driver:
    fake = Driver()

    def connect(**kwargs: object) -> Connection:
        workspace.events.append("sql")
        return fake(**kwargs)

    monkeypatch.setattr(databricks.sql, "connect", connect)
    return fake


def test_the_session_is_pinned_to_the_catalog_timeout_and_single_attempt(
    driver: Driver,
) -> None:
    backend = databricks_demo_backend(**TARGET)
    result = backend.execute(TASK, MARKET, 10, 45)
    assert result.rows == [["Commercial"]]
    [call] = driver.calls
    assert call["server_hostname"] == HOST
    assert call["http_path"] == f"/sql/1.0/warehouses/{WAREHOUSE}"
    assert call["catalog"] == "pharma_demo"
    assert call["session_configuration"] == {"STATEMENT_TIMEOUT": "45"}
    assert call["_retry_stop_after_attempts_count"] == 1
    assert call["_retry_dangerous_codes"] == []
    assert call["_respect_server_retry_after_header"] is True
    assert call["enable_telemetry"] is False


def _resend(
    policy: DatabricksRetryPolicy,
    *,
    error: Exception | None = None,
    response: HTTPResponse | None = None,
) -> None:
    policy.command_type = CommandType.EXECUTE_STATEMENT
    policy.start_retry_timer()
    policy.increment(method="POST", url="/sql", error=error, response=response)


@pytest.mark.parametrize(
    "cause",
    [
        pytest.param({"error": lost_reply()}, id="lost-reply"),
        pytest.param({"error": ProtocolError("reset")}, id="dropped"),
        pytest.param(
            {"error": NewConnectionError(HTTPSConnection(HOST), "refused")},
            id="connect",
        ),
        pytest.param(
            {
                "response": HTTPResponse(
                    status=307, headers={"location": "https://other.invalid/sql"}
                )
            },
            id="redirect",
        ),
        pytest.param(
            {"response": HTTPResponse(status=503, headers={"Retry-After": "1"})},
            id="503",
        ),
        pytest.param(
            {"response": HTTPResponse(status=429, headers={"Retry-After": "1"})},
            id="429",
        ),
    ],
)
def test_the_driver_cannot_resend_a_statement(
    driver: Driver, cause: dict[str, Any]
) -> None:
    databricks_demo_backend(**TARGET).open(MARKET, 45)
    [conn] = driver.made
    policy = conn.session.backend.retry_policy
    assert conn.session.backend._transport.retry_policy is policy
    with pytest.raises(MaxRetryError):
        _resend(policy, **cause)


def test_the_driver_default_would_resend_after_a_lost_reply() -> None:
    # The reason for the pin: at its lowest setting the policy allows one resend.
    client = thrift_client(PATH, _retry_stop_after_attempts_count=1)
    _resend(client.retry_policy, error=lost_reply())


def test_another_client_is_closed_and_ends_the_run(driver: Driver) -> None:
    driver.client = "sea"
    backend = databricks_demo_backend(**TARGET)
    with pytest.raises(InfraError, match="retry"):
        backend.execute(TASK, MARKET, 10, 45)
    assert driver.made[0].closed


@pytest.mark.parametrize(
    ("http_path", "warehouse_id"),
    [
        pytest.param(
            f"/sql/1.0/warehouses/{SHARED_WAREHOUSE}", SHARED_WAREHOUSE, id="shared"
        ),
        pytest.param(PATH, "fedcba9876543210", id="other"),
        pytest.param("/sql/protocolv1/o/1/0123-abc", WAREHOUSE, id="cluster"),
        pytest.param(f"/sql/1.0/warehouses/{WAREHOUSE}/x", WAREHOUSE, id="suffix"),
    ],
)
def test_a_wrong_target_is_refused_before_sign_in(
    driver: Driver, http_path: str, warehouse_id: str
) -> None:
    with pytest.raises(ConfigError):
        databricks_demo_backend(
            **{**TARGET, "http_path": http_path, "warehouse_id": warehouse_id}
        )
    assert driver.calls == []


def test_the_catalog_must_be_an_identifier(driver: Driver) -> None:
    with pytest.raises(ConfigError, match="catalog"):
        databricks_demo_backend(**{**TARGET, "catalog": "pharma_demo.core"})


def test_the_reader_is_confirmed_before_the_sql_session_opens(
    driver: Driver, workspace: Workspace
) -> None:
    backend = databricks_demo_backend(**TARGET)
    assert backend.execute(TASK, MARKET, 10, 45).rows == [["Commercial"]]
    assert workspace.events == ["me", "sql"]
    assert workspace.configs == [MARKET.databricks.sdk_config.return_value]  # type: ignore[union-attr]


def test_the_reader_id_is_compared_as_an_application_id(
    driver: Driver, workspace: Workspace
) -> None:
    databricks_demo_backend(**{**TARGET, "reader_application_id": READER.upper()}).open(
        MARKET, 45
    )
    assert workspace.events == ["me", "sql"]


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(scim_me(BROAD), id="broad-principal"),
        pytest.param(scim_me("someone@example.com"), id="a-user"),
        pytest.param(scim_me(None), id="no-user-name"),
        pytest.param(DatabricksError("token rejected"), id="sdk-error"),
        pytest.param(
            ValueError("invalid_client: AADSTS7000215 invalid secret"),
            id="oauth-secret",
        ),
        pytest.param(TimeoutError("Timed out after 0:05:00"), id="sdk-retries"),
        pytest.param(RuntimeError("max attempts"), id="sdk-attempts"),
    ],
)
def test_any_other_sign_in_ends_the_run_before_sql(
    driver: Driver, workspace: Workspace, answer: iam.User | Exception
) -> None:
    workspace.answer = answer
    backend = databricks_demo_backend(**TARGET)
    with pytest.raises(InfraError, match="signed in"):
        backend.execute(TASK, MARKET, 10, 45)
    assert workspace.events == ["me"]
    assert driver.calls == []


@pytest.mark.parametrize(
    "reader", ["", "   ", "pharma-sp-q1-market-access", READER[:-1]]
)
def test_a_missing_or_malformed_reader_id_is_refused_when_built(
    driver: Driver, workspace: Workspace, reader: str
) -> None:
    with pytest.raises(ConfigError, match="reader application id"):
        databricks_demo_backend(**{**TARGET, "reader_application_id": reader})
    assert workspace.events == []
    assert driver.calls == []


def test_the_read_is_tried_once_within_the_statement_timeout(
    driver: Driver, workspace: Workspace
) -> None:
    databricks_demo_backend(**TARGET).open(MARKET, 45)
    [config] = workspace.configs
    assert config.http_timeout_seconds == 45
    clock = MARKET.databricks.sdk_config.call_args.kwargs["clock"]  # type: ignore[union-attr]
    tries: list[int] = []

    def request() -> None:
        tries.append(1)
        raise ConnectionError("connection reset")

    # The SDK client wraps every request in this loop with the config's clock.
    loop = retried(
        is_retryable=lambda _: "retryable", timeout=timedelta(seconds=300), clock=clock
    )
    with pytest.raises(TimeoutError):
        loop(request)()
    assert tries == [1]


def test_the_databricks_demo_pins_no_session_role(
    driver: Driver, workspace: Workspace
) -> None:
    assert databricks_demo_backend(**TARGET).session_role is None


def test_the_session_opened_ahead_serves_the_task_on_another_thread(
    driver: Driver, workspace: Workspace
) -> None:
    backend = databricks_demo_backend(**TARGET)
    backend.open(MARKET, 45)
    rows: list[list[list[Any]]] = []
    worker = threading.Thread(
        target=lambda: rows.append(backend.execute(TASK, MARKET, 10, 45).rows)
    )
    worker.start()
    worker.join()
    assert rows == [[["Commercial"]]]
    assert workspace.events == ["me", "sql"]
    assert len(driver.calls) == 1
