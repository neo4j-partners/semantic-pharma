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
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import databricks.sql
import pytest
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

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import SHARED_WAREHOUSE, databricks_demo_backend
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import DatabricksCredentials, Principal
from pharma_settings.roles import Role

HOST = "adb-1234567890123456.7.azuredatabricks.net"
WAREHOUSE = "0123456789abcdef"
PATH = f"/sql/1.0/warehouses/{WAREHOUSE}"
TARGET = {
    "host": HOST,
    "http_path": PATH,
    "warehouse_id": WAREHOUSE,
    "catalog": "pharma_demo",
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


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch) -> Driver:
    fake = Driver()
    monkeypatch.setattr(databricks.sql, "connect", fake)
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
