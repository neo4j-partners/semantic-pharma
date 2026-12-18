"""Exercise the native Gateway binding with a fake SDK login and HTTP transport."""

import json
import traceback
from dataclasses import replace
from unittest.mock import Mock

import httpx
import pytest
from databricks.sdk.config import Config
from databricks.sdk.oauth import Token
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest
from langchain.agents.structured_output import ToolStrategy
from langchain_openai import ChatOpenAI
from openai import APIStatusError
from pydantic import BaseModel

from pharma_eval.gateway import (
    GatewayCall,
    GatewayModelSettings,
    bind_gateway_model,
    gateway_correlation,
)

HOST = "https://workspace.invalid"
TOKENS = ("synthetic-first", "synthetic-second")
BEARER = "Bearer"
SETTINGS = GatewayModelSettings(
    base_url=HOST + "/ai-gateway/mlflow/v1",
    model="system.ai.synthetic-model",
    max_output_tokens=512,
    timeout_s=12.0,
    reasoning_effort="medium",
    forced_tool_choice=True,
)
CALL = GatewayCall(
    run_id="run-1",
    attempt_id="attempt-1",
    arm="W",
    operation="agent",
    logical_call_id="call-1",
)


class Reply(BaseModel, strict=True, extra="forbid"):
    total: int


def auth() -> Mock:
    credentials = Mock(
        spec=Config, host=HOST, auth_type="databricks-cli", profile="synthetic"
    )
    credentials.oauth_token.side_effect = [
        Token(access_token=value, token_type=BEARER) for value in TOKENS
    ]
    return credentials


def trusted(request: ModelRequest[GatewayCall]) -> GatewayCall:
    return request.runtime.context


def response(message: dict[str, object], finish_reason: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "synthetic-response",
            "model": SETTINGS.model,
            "object": "chat.completion",
            "created": 0,
            "choices": [
                {"index": 0, "finish_reason": finish_reason, "message": message}
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        },
    )


def test_native_model_auth_and_correlation_with_strict_extraction() -> None:
    credentials = auth()
    calls: list[dict[str, object]] = []
    extraction = replace(CALL, operation="extraction", logical_call_id="extract-1")

    def transport(request: httpx.Request) -> httpx.Response:
        index = len(calls)
        assert str(request.url) == SETTINGS.base_url + "/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {TOKENS[index]}"
        body = json.loads(request.content)
        tags = json.loads(request.headers["Databricks-Ai-Gateway-Request-Tags"])
        expected = (CALL, extraction)[index]
        assert tags == {
            "run_id": expected.run_id,
            "attempt_id": expected.attempt_id,
            "arm": expected.arm,
            "operation": expected.operation,
            "logical_call_id": expected.logical_call_id,
        }
        assert body["model"] == SETTINGS.model
        assert body["max_completion_tokens"] == 512
        assert body["reasoning_effort"] == "medium"
        assert "response_format" not in body
        assert "synthetic-first" not in request.content.decode()
        assert "synthetic-second" not in request.content.decode()
        calls.append(body)
        if index == 0:
            return response(
                {"role": "assistant", "content": "The total is 42."}, "stop"
            )
        assert body["tool_choice"] == "required"
        name = body["tools"][0]["function"]["name"]
        return response(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "reply",
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": '{"total":42}',
                        },
                    }
                ],
            },
            "tool_calls",
        )

    with httpx.Client(
        transport=httpx.MockTransport(transport), trust_env=False
    ) as client:
        model = bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
        assert type(model) is ChatOpenAI
        credentials.oauth_token.assert_not_called()
        agent = create_agent(
            model, context_schema=GatewayCall, middleware=[gateway_correlation(trusted)]
        )
        assertion = agent.invoke(
            {"messages": [{"role": "user", "content": "What is the total?"}]},
            context=CALL,
        )
        assert assertion["messages"][-1].content == "The total is 42."
        extractor = create_agent(
            model,
            context_schema=GatewayCall,
            response_format=ToolStrategy(Reply, handle_errors=False),
            middleware=[gateway_correlation(trusted)],
        )
        output = extractor.invoke(
            {"messages": [{"role": "user", "content": "The total is 42."}]},
            context=extraction,
        )
    assert output["structured_response"] == Reply(total=42)
    assert len(calls) == credentials.oauth_token.call_count == 2
    for value in (repr(model), repr(assertion), repr(output)):
        assert "synthetic-first" not in value and "synthetic-second" not in value


@pytest.mark.parametrize("status", [401, 429, 503])
def test_wire_error_does_not_retry(status: int) -> None:
    credentials = auth()
    attempts = 0

    def transport(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(status, json={"error": {"message": "Synthetic failure"}})

    with httpx.Client(
        transport=httpx.MockTransport(transport), trust_env=False
    ) as client:
        model = bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
        agent = create_agent(
            model, context_schema=GatewayCall, middleware=[gateway_correlation(trusted)]
        )
        with pytest.raises(APIStatusError) as failure:
            agent.invoke(
                {"messages": [{"role": "user", "content": "synthetic"}]}, context=CALL
            )
        assert failure.value.status_code == status
    assert attempts == credentials.oauth_token.call_count == 1


@pytest.mark.parametrize("status", [307, 308])
@pytest.mark.parametrize("prior_success", [False, True])
def test_redirect_stops_at_the_original_post(status: int, prior_success: bool) -> None:
    credentials = auth()
    requests: list[tuple[str, str]] = []
    route = SETTINGS.base_url + "/chat/completions"

    def transport(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url)))
        if prior_success and len(requests) == 1:
            return response({"role": "assistant", "content": "synthetic"}, "stop")
        if str(request.url) != route:
            pytest.fail("Gateway client followed a redirect")
        return httpx.Response(status, headers={"Location": f"{HOST}/different"})

    with httpx.Client(
        transport=httpx.MockTransport(transport),
        follow_redirects=False,
        trust_env=False,
    ) as client:
        model = bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
        if prior_success:
            model.invoke("first request")
        with pytest.raises(APIStatusError) as failure:
            model.invoke("redirected request")
        assert failure.value.status_code == status
        assert not client.is_closed
    assert requests == [("POST", route)] * (1 + prior_success)
    assert credentials.oauth_token.call_count == len(requests)


@pytest.mark.parametrize("status", [307, 308])
def test_rejects_redirect_following_client_before_auth_or_send(status: int) -> None:
    credentials = auth()
    send = Mock(return_value=httpx.Response(status, headers={"Location": "/second"}))
    with httpx.Client(
        transport=httpx.MockTransport(send), follow_redirects=True, trust_env=False
    ) as client:
        with pytest.raises(ValueError, match="redirect"):
            bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
        assert not client.is_closed
    send.assert_not_called()
    credentials.oauth_token.assert_not_called()


def test_requires_caller_owned_http_client() -> None:
    credentials = auth()
    with pytest.raises(TypeError, match="http_client"):
        bind_gateway_model(SETTINGS, auth=credentials)  # type: ignore[call-arg]
    credentials.oauth_token.assert_not_called()


def test_rejects_redirects_enabled_after_binding_before_next_send() -> None:
    credentials = auth()
    send = Mock(
        side_effect=[
            response({"role": "assistant", "content": "synthetic"}, "stop"),
            httpx.Response(307, headers={"Location": "/second"}),
        ]
    )
    with httpx.Client(
        transport=httpx.MockTransport(send), follow_redirects=False, trust_env=False
    ) as client:
        model = bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
        model.invoke("first request")
        client.follow_redirects = True
        with pytest.raises(ValueError, match="redirect"):
            model.invoke("next request")
    send.assert_called_once()
    credentials.oauth_token.assert_called_once()


@pytest.mark.parametrize(
    "settings",
    [
        replace(SETTINGS, base_url=HOST + "/serving-endpoints"),
        replace(SETTINGS, base_url=HOST + "/ai-gateway/mlflow/v1?other=1"),
        replace(
            SETTINGS, base_url="https://name@workspace.invalid/ai-gateway/mlflow/v1"
        ),
        replace(
            SETTINGS, base_url="https://workspace.invalid:444/ai-gateway/mlflow/v1"
        ),
        replace(SETTINGS, base_url="http://workspace.invalid/ai-gateway/mlflow/v1"),
        replace(SETTINGS, base_url="https://other.invalid/ai-gateway/mlflow/v1"),
        replace(SETTINGS, model=" "),
        replace(SETTINGS, max_output_tokens=0),
        replace(SETTINGS, timeout_s=float("inf")),
    ],
)
def test_rejects_invalid_route_or_model(settings: GatewayModelSettings) -> None:
    credentials = auth()
    with (
        httpx.Client(trust_env=False) as client,
        pytest.raises(ValueError),
    ):
        bind_gateway_model(settings, auth=credentials, http_client=client)
    credentials.oauth_token.assert_not_called()


@pytest.mark.parametrize(
    ("attribute", "value"), [("profile", ""), ("auth_type", "pat")]
)
def test_requires_explicit_cli_profile(attribute: str, value: str) -> None:
    credentials = auth()
    setattr(credentials, attribute, value)
    with (
        httpx.Client(trust_env=False) as client,
        pytest.raises(ValueError, match="Databricks CLI profile"),
    ):
        bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
    credentials.oauth_token.assert_not_called()


def test_invalid_correlation_fails_before_transport_or_token_lookup() -> None:
    credentials = auth()
    send = Mock(side_effect=AssertionError("transport must not run"))
    with httpx.Client(transport=httpx.MockTransport(send), trust_env=False) as client:
        model = bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
        agent = create_agent(
            model, context_schema=GatewayCall, middleware=[gateway_correlation(trusted)]
        )
        with pytest.raises(ValueError, match="Gateway correlation"):
            agent.invoke(
                {"messages": [{"role": "user", "content": "synthetic"}]},
                context=replace(CALL, logical_call_id="email@example.invalid"),
            )
    send.assert_not_called()
    credentials.oauth_token.assert_not_called()


def test_sdk_error_is_sanitized_before_transport() -> None:
    credentials = auth()
    credentials.oauth_token.side_effect = ValueError("private-sdk-debug-detail")
    send = Mock(side_effect=AssertionError("transport must not run"))
    with httpx.Client(transport=httpx.MockTransport(send), trust_env=False) as client:
        model = bind_gateway_model(SETTINGS, auth=credentials, http_client=client)
        with pytest.raises(
            RuntimeError, match="Databricks Gateway authentication failed"
        ) as caught:
            model.invoke("synthetic")
    assert "private-sdk-debug-detail" not in "".join(
        traceback.format_exception(caught.value)
    )
    send.assert_not_called()
    credentials.oauth_token.assert_called_once()
