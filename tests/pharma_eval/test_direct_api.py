"""The anthropic route: the route setting, the direct client and the offline fence.

No live recording is allowed here, so the replayed stream is the gateway reply in
_gateway_fakes._sse, which has the same wire format, with the API's model name.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx2
import pytest

from pharma_eval.agent.cli_check import model_client
from pharma_eval.agent.config import (
    HarnessConfig,
    LLMRoute,
    LLMSettings,
    load_harness_config,
)
from pharma_eval.agent.llm import AnthropicMessagesClient, Gateway, LLMRequestError
from pharma_eval.warehouse.config import ConfigError

from ._gateway_fakes import ENDPOINT, HOST, PROFILE, _ask

STREAM = Path(__file__).parents[1] / "fixtures/agent/direct_api/messages_stream.sse"
SONNET = "claude-sonnet-5-5"
KEY = "sk-ant-test-placeholder"
DECOY = "decoy-bearer"
# The SDK's other credential sources, as Anthropic.__init__'s docstring names them.
OTHER_CREDENTIALS_ENV = (
    "ANTHROPIC_PROFILE",
    "ANTHROPIC_IDENTITY_TOKEN",
    "ANTHROPIC_IDENTITY_TOKEN_FILE",
    "ANTHROPIC_FEDERATION_RULE_ID",
    "ANTHROPIC_ORGANIZATION_ID",
)


@pytest.fixture(autouse=True)
def _placeholder_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A fixed placeholder key, decoy shell values the client must not take, and no
    other credential source: no profile or federation setting, and an empty config
    dir, so no test reads a real credential file."""
    for name in OTHER_CREDENTIALS_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://decoy.invalid")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", DECOY)
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "x-coding-agent-mode: true")


def _replay(sent: list[httpx2.Request]) -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        headers = {"content-type": "text/event-stream"}
        return httpx2.Response(200, headers=headers, content=STREAM.read_bytes())

    return httpx2.MockTransport(handler)


@pytest.mark.parametrize(
    ("llm_block", "route"),
    [
        ("{endpoint: e}", LLMRoute.GATEWAY),
        ("{route: gateway}", LLMRoute.GATEWAY),
        ("{route: anthropic}", LLMRoute.ANTHROPIC),
        ("{route: direct}", None),
    ],
)
def test_the_route_setting_loads_or_refuses(
    tmp_path: Path, llm_block: str, route: LLMRoute | None
) -> None:
    path = tmp_path / "harness.yaml"
    path.write_text(f"llm: {llm_block}\n")
    if route is None:
        with pytest.raises(ConfigError, match="direct"):
            load_harness_config(path)
    else:
        assert load_harness_config(path).llm.route is route


def test_the_direct_client_sends_to_anthropic_without_shell_settings_or_tags() -> None:
    sent: list[httpx2.Request] = []
    llm = AnthropicMessagesClient.for_anthropic(
        model=SONNET, max_tokens=1024, effort="high", transport=_replay(sent)
    )
    response = _ask(llm, tags={"run_id": "B1_W_Q1_r1"})
    [request] = sent
    assert request.url.host == "api.anthropic.com"
    assert "x-coding-agent-mode" not in request.headers
    assert DECOY not in str(request.headers), dict(request.headers)
    assert not [name for name in request.headers if "databricks" in name.lower()]
    assert (response.model, response.stop_reason) == (SONNET, "end_turn")
    assert response.content == [{"type": "text", "text": "OK"}]


@pytest.mark.parametrize(
    ("route", "args", "model", "key"),
    [
        (LLMRoute.GATEWAY, (Gateway(HOST, PROFILE),), ENDPOINT, KEY),
        (LLMRoute.ANTHROPIC, (), SONNET, KEY),
        (LLMRoute.ANTHROPIC, (), SONNET, None),
    ],
)
def test_the_runner_and_preflight_build_the_client_the_route_names(
    monkeypatch: pytest.MonkeyPatch,
    route: LLMRoute,
    args: tuple[Gateway, ...],
    model: str,
    key: str | None,
) -> None:
    """for_<route> builds the client. With no key, it stops at build time with the
    SDK's own error and sends nothing, so the runner and the preflight stop before
    any run."""
    monkeypatch.setenv("DATABRICKS_HOST", HOST)
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", PROFILE)
    if key is None:
        monkeypatch.delenv("ANTHROPIC_API_KEY")
    calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []
    sent: list[httpx2.Request] = []
    direct = AnthropicMessagesClient.for_anthropic

    def recorder(name: str) -> Callable[..., AnthropicMessagesClient]:
        def build(*args: object, **kwargs: object) -> AnthropicMessagesClient:
            calls.append((name, args, kwargs))
            sends = str(kwargs["model"])
            return direct(model=sends, max_tokens=1, effort="", transport=_replay(sent))

        return build

    for name in ("for_gateway", "for_anthropic"):
        monkeypatch.setattr(AnthropicMessagesClient, name, recorder(name))
    harness = HarnessConfig(model=SONNET, llm=LLMSettings(ENDPOINT, route))
    if key is None:
        with pytest.raises(LLMRequestError, match="Anthropic SDK cannot sign in"):
            model_client(harness, max_tokens=2048)
    else:
        _ask(model_client(harness, max_tokens=2048))
    settings = {"max_tokens": 2048, "effort": "high", "thinking_display": "summarized"}
    assert calls == [(f"for_{route}", args, {"model": model, **settings})]
    sent_models = [json.loads(request.content)["model"] for request in sent]
    assert sent_models == ([] if key is None else [model])


def test_the_offline_fence_stops_the_direct_client() -> None:
    llm = AnthropicMessagesClient.for_anthropic(
        model=SONNET, max_tokens=1024, effort="high"
    )
    with pytest.raises(BaseException) as caught:
        _ask(llm)
    guard = (type(caught.value).__name__, str(caught.value))
    assert guard == ("LiveClientInTests", "live HTTP in tests")
