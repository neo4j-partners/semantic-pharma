"""The answering route is configuration, and one route serves both legs [DEMO.2].

Acceptance rules (Q40):

- The workspace host, model, served revision and both request limits come
  from a file. Reasoning effort and native structured answering cannot be set.
- The route's digest pins the served revision, so a revision change shows.
- A route whose host is not the CLI profile's workspace sends nothing.
- The demo's client follows no redirects and takes no proxy from the
  environment.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from databricks.sdk.config import Config
from pydantic import ValidationError

from pharma_eval.gateway import (
    GatewayModelSettings,
    GatewayRoute,
    bind_gateway_model,
    gateway_http_client,
    load_gateway_route,
)

ROUTE = {
    "workspace_host": "adb-1234567890123456.7.azuredatabricks.net",
    "model": "system.ai.synthetic-model",
    "served_revision": "synthetic-rev-1",
    "max_output_tokens": 2048,
    "timeout_s": 120.0,
}


def write(tmp_path: Path, route: dict[str, object]) -> Path:
    path = tmp_path / "route.json"
    path.write_text(json.dumps(route))
    return path


def test_the_route_file_gives_the_model_settings(tmp_path: Path) -> None:
    route = load_gateway_route(write(tmp_path, ROUTE))
    assert route.settings() == GatewayModelSettings(
        base_url=f"https://{ROUTE['workspace_host']}/ai-gateway/mlflow/v1",
        model="system.ai.synthetic-model",
        max_output_tokens=2048,
        timeout_s=120.0,
        reasoning_effort=None,
        forced_tool_choice=False,
        native_structured_output=False,
    )


def test_both_legs_share_one_digest_that_pins_the_revision(tmp_path: Path) -> None:
    databricks_leg = load_gateway_route(write(tmp_path, ROUTE))
    snowflake_leg = GatewayRoute.model_validate(ROUTE)
    assert databricks_leg.digest() == snowflake_leg.digest()
    moved = GatewayRoute.model_validate({**ROUTE, "served_revision": "rev-2"})
    assert moved.digest() != databricks_leg.digest()


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"reasoning_effort": "high"}, id="reasoning"),
        pytest.param({"native_structured_output": True}, id="native"),
        pytest.param({"base_url": "https://elsewhere.invalid"}, id="base-url"),
        pytest.param({"workspace_host": "https://adb.example"}, id="scheme"),
        pytest.param({"workspace_host": "adb.example/x"}, id="path"),
        pytest.param({"workspace_host": "adb.example:8443"}, id="port"),
        pytest.param({"model": ""}, id="no-model"),
        pytest.param({"model": "a model"}, id="model-text"),
        pytest.param({"served_revision": " "}, id="no-revision"),
        pytest.param({"max_output_tokens": 0}, id="tokens"),
        pytest.param({"max_output_tokens": "2048"}, id="tokens-text"),
        pytest.param({"timeout_s": 0}, id="timeout"),
    ],
)
def test_a_route_outside_the_rules_is_refused(
    tmp_path: Path, change: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        load_gateway_route(write(tmp_path, {**ROUTE, **change}))


def test_a_missing_route_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_gateway_route(tmp_path / "absent.json")


def test_a_route_on_another_workspace_sends_nothing() -> None:
    sent: list[httpx.Request] = []

    def send(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(500)

    credentials = Mock(
        spec=Config,
        host="https://adb-other.azuredatabricks.net",
        auth_type="databricks-cli",
        profile="synthetic",
    )
    route = GatewayRoute.model_validate(ROUTE)
    with (
        httpx.Client(transport=httpx.MockTransport(send), trust_env=False) as client,
        pytest.raises(ValueError, match="workspace"),
    ):
        bind_gateway_model(route.settings(), auth=credentials, http_client=client)
    assert sent == []
    credentials.oauth_token.assert_not_called()


def test_the_demo_client_follows_no_redirects() -> None:
    with gateway_http_client(120.0) as client:
        assert client.follow_redirects is False
        assert client.trust_env is False
        assert client.timeout == httpx.Timeout(120.0)
