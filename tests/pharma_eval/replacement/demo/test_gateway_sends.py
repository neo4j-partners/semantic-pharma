"""A demo answering request reaches the Gateway at most once [DEMO.2].

Simulated transport only. Acceptance rules:

- A redirect is not followed. The model sees one request and an error, and
  the redirect target is never contacted.
- An error reply, a rate limit that invites a retry, a lost connection or a
  read timeout each end the call after one request. The client never resends.
- A failed preflight sends nothing: a token that cannot be read or is blank,
  a client that follows redirects (at binding or turned on later), a
  credential that is not a named CLI profile, or a request whose tool schema
  the Gateway cannot take. The correlation resolver is not called either, so
  no paid call is reserved.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from databricks.sdk.config import Config
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIStatusError, APITimeoutError

from pharma_eval.gateway import (
    GatewayCall,
    GatewayRoute,
    bind_gateway_model,
    gateway_correlation,
)

HOST = "adb-1234567890123456.7.azuredatabricks.net"
ACCESS = "synthetic-access"
ROUTE = GatewayRoute(
    workspace_host=HOST,
    model="system.ai.synthetic-model",
    served_revision="synthetic-rev-1",
    max_output_tokens=256,
    timeout_s=30.0,
)
CALL = GatewayCall(
    run_id="run-1",
    attempt_id="attempt-1",
    arm="W",
    operation="agent",
    logical_call_id="call-1",
)

Reply = Callable[[httpx.Request], httpx.Response]


class Transport:
    """Records every request and answers each one with the given reply."""

    def __init__(self, reply: Reply) -> None:
        self.reply = reply
        self.sent: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        return self.reply(request)

    def client(self, *, follow_redirects: bool = False) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(self),
            follow_redirects=follow_redirects,
            trust_env=False,
        )


def credentials(token: object = ACCESS, **overrides: object) -> Mock:
    auth = Mock(
        spec=Config,
        host=f"https://{HOST}",
        auth_type="databricks-cli",
        profile="synthetic",
    )
    for name, value in overrides.items():
        setattr(auth, name, value)
    if isinstance(token, BaseException):
        auth.oauth_token.side_effect = token
    else:
        auth.oauth_token.return_value = SimpleNamespace(access_token=token)
    return auth


def bound(transport: Transport, auth: Mock | None = None) -> ChatOpenAI:
    return bind_gateway_model(
        ROUTE.settings(),
        auth=credentials() if auth is None else auth,
        http_client=transport.client(),
    )


def _redirect(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        307, headers={"location": "https://elsewhere.invalid/ai-gateway/mlflow/v1"}
    )


def _server_error(request: httpx.Request) -> httpx.Response:
    return httpx.Response(500, json={"error": {"message": "synthetic"}})


def _retry_invited(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        429,
        headers={"retry-after": "0", "x-should-retry": "true"},
        json={"error": {"message": "slow down"}},
    )


def _unavailable(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, headers={"retry-after-ms": "1"})


def _lost(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection reset", request=request)


def _slow(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("no reply", request=request)


def test_a_redirect_is_not_followed() -> None:
    transport = Transport(_redirect)
    with pytest.raises(APIStatusError):
        bound(transport).invoke("Q1")
    assert [request.url.host for request in transport.sent] == [HOST]


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        pytest.param(_server_error, APIStatusError, id="server-error"),
        pytest.param(_retry_invited, APIStatusError, id="rate-limit"),
        pytest.param(_unavailable, APIStatusError, id="unavailable"),
        pytest.param(_lost, APIConnectionError, id="lost-connection"),
        pytest.param(_slow, APITimeoutError, id="read-timeout"),
    ],
)
def test_a_failed_request_is_sent_once(reply: Reply, error: type[Exception]) -> None:
    transport = Transport(reply)
    with pytest.raises(error):
        bound(transport).invoke("Q1")
    assert len(transport.sent) == 1


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(OSError("cannot get access token"), id="cli-offline"),
        pytest.param(ValueError("bad config"), id="bad-config"),
        pytest.param("", id="blank"),
        pytest.param("two words", id="whitespace"),
    ],
)
def test_a_token_that_cannot_be_read_sends_nothing(token: object) -> None:
    transport = Transport(_server_error)
    with pytest.raises(RuntimeError, match="authentication failed"):
        bound(transport, credentials(token)).invoke("Q1")
    assert transport.sent == []


@pytest.mark.parametrize(
    "auth",
    [
        pytest.param({"auth_type": "pat"}, id="not-cli"),
        pytest.param({"profile": " "}, id="no-profile"),
    ],
)
def test_a_credential_that_is_not_a_named_profile_is_refused(
    auth: dict[str, object],
) -> None:
    transport = Transport(_server_error)
    with pytest.raises(ValueError, match="profile"):
        bound(transport, credentials(**auth))
    assert transport.sent == []


def test_a_client_that_follows_redirects_is_refused_at_binding() -> None:
    transport = Transport(_redirect)
    with pytest.raises(ValueError, match="redirects"):
        bind_gateway_model(
            ROUTE.settings(),
            auth=credentials(),
            http_client=transport.client(follow_redirects=True),
        )
    assert transport.sent == []


def test_redirects_turned_on_after_binding_send_nothing() -> None:
    transport = Transport(_redirect)
    client = transport.client()
    model = bind_gateway_model(ROUTE.settings(), auth=credentials(), http_client=client)
    client.follow_redirects = True
    with pytest.raises(ValueError, match="redirects"):
        model.invoke("Q1")
    assert transport.sent == []


@tool
def run_sql(sql: str, note: str | None = None) -> str:
    """Run one read-only statement."""
    return sql


def test_a_tool_the_gateway_cannot_take_sends_nothing_and_reserves_nothing() -> None:
    transport = Transport(_server_error)
    resolve = Mock(return_value=CALL)
    agent = create_agent(
        bound(transport), tools=[run_sql], middleware=[gateway_correlation(resolve)]
    )
    with pytest.raises(ValueError, match="schema composition"):
        agent.invoke({"messages": [HumanMessage("Q1")]})
    assert transport.sent == []
    resolve.assert_not_called()


def test_an_invalid_correlation_sends_nothing() -> None:
    transport = Transport(_server_error)
    bad = GatewayCall(
        run_id="run 1",
        attempt_id="attempt-1",
        arm="W",
        operation="agent",
        logical_call_id="call-1",
    )
    agent = create_agent(
        bound(transport), tools=[], middleware=[gateway_correlation(lambda _: bad)]
    )
    with pytest.raises(ValueError, match="correlation"):
        agent.invoke({"messages": [HumanMessage("Q1")]})
    assert transport.sent == []
