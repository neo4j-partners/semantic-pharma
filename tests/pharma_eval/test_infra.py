"""Infrastructure failure classification through the platform adapters."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from databricks.sdk import errors as sdk_errors
from databricks.sdk.config import Config as SdkConfig
from databricks.sql import exc as dbsql
from neo4j.exceptions import ConfigurationError, ServiceUnavailable, SessionExpired

from pharma_eval.agent import arm_adapters
from pharma_eval.agent.genie import GenieAdapter, SdkGenieClient
from pharma_eval.agent.registry import ToolContext, ToolError
from pharma_eval.warehouse.errors import (
    InfraError,
    _http_status,
    error_text,
    infra_error,
    is_infra_failure,
)
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlExecutionError, SqlTimeoutError
from pharma_semantic.shared.tool_contract import ToolResult

from ._infra_fakes import Connector, _databricks, _raised_from

GENIE_INPUT = {"question": "q", "role": "FIELD_SALES"}

INFRA = [
    pytest.param(dbsql.RequestError("retries ran out"), id="dbsql-request"),
    pytest.param(dbsql.InterfaceError("session closed"), id="dbsql-interface"),
    pytest.param(ServiceUnavailable("no route"), id="neo4j-unavailable"),
    pytest.param(SessionExpired("lost"), id="neo4j-session"),
    pytest.param(sdk_errors.TemporarilyUnavailable("503"), id="sdk-503"),
    pytest.param(sdk_errors.InternalError("500"), id="sdk-500"),
    pytest.param(sdk_errors.TooManyRequests("429"), id="sdk-429"),
    pytest.param(sdk_errors.ResourceExhausted("429 subclass"), id="sdk-429-sub"),
    pytest.param(ConnectionResetError("reset"), id="connection-reset"),
    pytest.param(
        _raised_from(TimeoutError("retries timed out"), sdk_errors.DeadlineExceeded()),
        id="sdk-retry-timeout",
    ),
    pytest.param(
        _raised_from(
            RuntimeError("Exceeded max retry attempts"),
            sdk_errors.TooManyRequests("429"),
        ),
        id="sdk-retries-exhausted",
    ),
]

MODEL_MISTAKES = [
    pytest.param(dbsql.ServerOperationError("TABLE_OR_VIEW_NOT_FOUND"), id="dbsql"),
    pytest.param(dbsql.ProgrammingError("syntax error"), id="dbsql-programming"),
    pytest.param(sdk_errors.PermissionDenied("403"), id="sdk-403"),
    pytest.param(sdk_errors.NotFound("404"), id="sdk-404"),
    pytest.param(sdk_errors.BadRequest("400"), id="sdk-400"),
    pytest.param(ConfigurationError("bad config"), id="neo4j-config"),
    pytest.param(SqlExecutionError("only SELECT"), id="guard"),
    pytest.param(ValueError("bad input"), id="input"),
    pytest.param(
        _raised_from(RuntimeError("wrapped"), sdk_errors.PermissionDenied("403")),
        id="wrapped-403",
    ),
]


@pytest.mark.parametrize("exc", INFRA)
def test_platform_failures_are_infra(exc: Exception) -> None:
    assert is_infra_failure(exc)


@pytest.mark.parametrize("exc", MODEL_MISTAKES)
def test_model_mistakes_are_not_infra(exc: Exception) -> None:
    assert not is_infra_failure(exc)


@pytest.mark.parametrize(
    ("exc", "status"),
    [
        pytest.param(sdk_errors.NotFound("404"), 404, id="not-found"),
        pytest.param(sdk_errors.ResourceExhausted("429"), 429, id="finer-class"),
        pytest.param(ValueError("not from the SDK"), None, id="not-sdk"),
    ],
)
def test_sdk_errors_map_to_their_http_status(
    exc: Exception, status: int | None
) -> None:
    assert _http_status(exc) == status


def test_a_missing_sdk_name_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sdk_errors, "STATUS_CODE_MAPPING")
    with pytest.raises(ImportError):
        _http_status(sdk_errors.NotFound("404"))


# What the Databricks SDK raises when `databricks auth token` fails: the prefix, then
# the Go CLI's own message.
CLI = "cannot get access token: Error: "
TOKEN_URL = 'Post "https://adb-1.azuredatabricks.net/oidc/v1/token"'

CLI_NETWORK_FAILURES = [
    pytest.param(f"{TOKEN_URL}: dial tcp: lookup adb-1: no such host", id="dns"),
    pytest.param(f"{TOKEN_URL}: EOF", id="eof"),
    pytest.param(f"{TOKEN_URL}: unexpected EOF", id="unexpected-eof"),
    pytest.param(
        f"{TOKEN_URL}: write tcp 10.0.0.2:51234->20.1.2.3:443: write: broken pipe",
        id="broken-pipe",
    ),
    pytest.param(f"{TOKEN_URL}: http2: client connection lost", id="http2-lost"),
    pytest.param(
        "oauth2: cannot fetch token: 503 Service Unavailable\nResponse: upstream "
        "connect error",
        id="sign-in-server-503",
    ),
    pytest.param(
        "oauth2: cannot fetch token: 500 Internal Server Error\nResponse: {}",
        id="sign-in-server-500",
    ),
]

CLI_SIGN_IN_FAILURES = [
    pytest.param(
        "refresh token is invalid. Run `databricks auth login --profile operator`",
        id="expired-login",
    ),
    pytest.param(
        'oauth2: cannot fetch token: 400 Bad Request\nResponse: {"error":'
        '"invalid_grant"}',
        id="sign-in-server-400",
    ),
    pytest.param("profile operator not found in ~/.databrickscfg", id="no-profile"),
    pytest.param(
        "refresh token is invalid. Run `databricks auth login --profile: eof-prod`",
        id="profile-eof-prod",
    ),
    pytest.param('no login cache for "operator": eof-prod', id="quoted-eof-prod"),
]


@pytest.mark.parametrize("message", CLI_NETWORK_FAILURES)
def test_a_cli_token_refresh_that_lost_the_network_is_infra(message: str) -> None:
    assert is_infra_failure(OSError(CLI + message))


@pytest.mark.parametrize("message", CLI_SIGN_IN_FAILURES)
def test_a_cli_sign_in_failure_is_not_infra(message: str) -> None:
    assert not is_infra_failure(OSError(CLI + message))


def test_network_text_outside_a_cli_token_error_is_not_infra() -> None:
    assert not is_infra_failure(OSError("could not read the file: unexpected EOF"))
    assert not is_infra_failure(ValueError(CLI + f"{TOKEN_URL}: EOF"))


def test_databricks_network_error_is_infra_and_drops_the_connection(
    principal: Principal,
) -> None:
    connector = Connector(statement_error=dbsql.RequestError("connection reset"))
    backend = _databricks(connector)
    with pytest.raises(InfraError, match="databricks: RequestError: connection reset"):
        backend.execute("SELECT 1", principal, 10, 60)
    assert connector.made[0].closed
    assert backend._connections == {}


def test_databricks_sql_errors_stay_statement_errors(principal: Principal) -> None:
    bad_table = _databricks(
        Connector(statement_error=dbsql.ServerOperationError("TABLE_OR_VIEW_NOT_FOUND"))
    )
    with pytest.raises(SqlExecutionError, match="TABLE_OR_VIEW_NOT_FOUND"):
        bad_table.execute("SELECT * FROM nope", principal, 10, 60)
    slow = _databricks(
        Connector(statement_error=dbsql.ServerOperationError("Query timed out"))
    )
    with pytest.raises(SqlTimeoutError):
        slow.execute("SELECT 1", principal, 10, 60)


def test_databricks_connect_failures(principal: Principal) -> None:
    unreachable = _databricks(Connector(connect_error=dbsql.RequestError("no route")))
    with pytest.raises(InfraError, match="databricks connect"):
        unreachable.execute("SELECT 1", principal, 10, 60)
    throttled = _databricks(
        Connector(connect_error=sdk_errors.TooManyRequests("slow down"))
    )
    with pytest.raises(InfraError, match="TooManyRequests"):
        throttled.execute("SELECT 1", principal, 10, 60)
    denied = _databricks(Connector(connect_error=sdk_errors.PermissionDenied("403")))
    with pytest.raises(SqlExecutionError, match="could not connect"):
        denied.execute("SELECT 1", principal, 10, 60)


class RaisingGenieApi:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def start_conversation(self, **kwargs: Any) -> Any:
        raise self.error


def _genie(error: Exception) -> GenieAdapter:
    client = SdkGenieClient(SimpleNamespace(genie=RaisingGenieApi(error)))
    return GenieAdapter("space", lambda p: client)


def test_genie_platform_failures_are_infra(ctx: ToolContext) -> None:
    with pytest.raises(InfraError, match="genie: TemporarilyUnavailable"):
        _genie(sdk_errors.TemporarilyUnavailable("503")).handler(GENIE_INPUT, ctx)
    exhausted = _raised_from(
        TimeoutError("retries timed out"), sdk_errors.TooManyRequests("429")
    )
    with pytest.raises(InfraError, match="genie: TimeoutError"):
        _genie(exhausted).handler(GENIE_INPUT, ctx)


def test_genie_request_errors_stay_tool_errors(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="Genie request failed"):
        _genie(sdk_errors.PermissionDenied("403")).handler(GENIE_INPUT, ctx)


class _SdkConfig:
    """Just enough of a databricks.sdk Config for its own debug formatting.

    A real Config with OAuth looks up the sign-in server over the network.
    """

    def __init__(self, **values: str) -> None:
        self.__dict__["values"] = values
        self.__dict__["debug_string"] = lambda: SdkConfig.debug_string(
            self  # type: ignore[arg-type]
        )

    def __getattr__(self, name: str) -> Any:
        return self.__dict__["values"].get(name)


def _with_sdk_debug_info(message: str) -> str:
    config = _SdkConfig(
        host="https://adb-1.2.azuredatabricks.net",
        client_id="sp-client-id",
        client_secret="sp-secret",
        profile="operator-profile",
        auth_type="oauth-m2m",
        warehouse_id="wh-1",
    )
    return SdkConfig.wrap_debug_info(config, message)  # type: ignore[arg-type]


SPACE_DENIED = (
    "Unable to get space [s1]. Caused by User u1 does not have read permission."
)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (SPACE_DENIED, SPACE_DENIED),
        ("request failed", "request failed."),
        ("Invalid access token.", "Invalid access token."),
    ],
)
def test_error_text_drops_the_sdk_config_dump(message: str, expected: str) -> None:
    sent = _with_sdk_debug_info(message)
    assert "Config: " in sent
    assert error_text(sdk_errors.PermissionDenied(sent)) == expected


def test_error_text_drops_an_env_only_dump() -> None:
    sent = "request failed. Env: DATABRICKS_HOST, DATABRICKS_CONFIG_PROFILE"
    assert error_text(sdk_errors.Unauthenticated(sent)) == "request failed."


def test_error_text_keeps_a_message_without_a_dump() -> None:
    assert error_text(ValueError("bad value: 3")) == "bad value: 3"


def test_genie_errors_hide_the_sdk_config_dump(ctx: ToolContext) -> None:
    denied = sdk_errors.PermissionDenied(_with_sdk_debug_info(SPACE_DENIED))
    with pytest.raises(ToolError) as caught:
        _genie(denied).handler(GENIE_INPUT, ctx)
    text = str(caught.value)
    assert SPACE_DENIED in text
    for leaked in ("Config:", "sp-client-id", "operator-profile", "adb-1.2"):
        assert leaked not in text


def test_infra_error_text_hides_the_sdk_config_dump() -> None:
    raised = OSError(
        _with_sdk_debug_info("cannot get access token: dial tcp: i/o timeout")
    )
    text = str(infra_error("genie connect", raised))
    assert (
        text
        == "genie connect: OSError: cannot get access token: dial tcp: i/o timeout."
    )


def test_sql_connect_errors_hide_the_sdk_config_dump(principal: Principal) -> None:
    denied = sdk_errors.PermissionDenied(_with_sdk_debug_info("Invalid access token."))
    backend = _databricks(Connector(connect_error=denied))
    with pytest.raises(SqlExecutionError) as caught:
        backend.execute("SELECT 1", principal, 10, 60)
    text = str(caught.value)
    assert text == f"could not connect as {principal.name}: Invalid access token."


def test_sql_statement_errors_hide_the_sdk_config_dump(principal: Principal) -> None:
    raised = dbsql.ServerOperationError(_with_sdk_debug_info("TABLE_OR_VIEW_NOT_FOUND"))
    backend = _databricks(Connector(statement_error=raised))
    with pytest.raises(SqlExecutionError) as caught:
        backend.execute("SELECT * FROM nope", principal, 10, 60)
    assert str(caught.value) == "TABLE_OR_VIEW_NOT_FOUND."


def test_neo4j_lost_connection_is_infra(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(tool_input: dict[str, Any], _: ToolContext) -> ToolResult:
        raise ServiceUnavailable("no route to Aura")

    def misconfigured(tool_input: dict[str, Any], _: ToolContext) -> ToolResult:
        raise ConfigurationError("bad option")

    monkeypatch.setattr(
        arm_adapters,
        "_neo_tools",
        {"list_tables": unavailable, "get_context": misconfigured},
    )
    with pytest.raises(InfraError, match="neo4j: ServiceUnavailable"):
        arm_adapters.neo_tool("list_tables")({}, ctx)
    with pytest.raises(ToolError, match="driver error"):
        arm_adapters.neo_tool("get_context")({}, ctx)
