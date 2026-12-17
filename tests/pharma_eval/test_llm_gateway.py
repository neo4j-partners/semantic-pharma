"""Messages API wire behavior and failure handling."""

from __future__ import annotations

import json
import logging
import os

import httpx2
import pytest
import requests

from pharma_eval.agent.infra import is_rate_limit
from pharma_eval.agent.llm import (
    AI_GATEWAY_PATH,
    REQUEST_TAGS_HEADER,
    LLMContextTooLongError,
    LLMError,
    LLMRequestError,
)

from ._gateway_fakes import (
    ANTHROPIC_KEY,
    CLI_LOGGED_OUT,
    CLI_OFFLINE,
    ENDPOINT,
    HOST,
    PROFILE,
    TOKEN,
    FakeConfig,
    _ask,
    _client,
    _cut_stream,
    _error_event,
    _ok,
    _sse,
    _status,
)


def test_requests_go_to_the_gateway_with_a_databricks_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)
    sent: list[httpx2.Request] = []
    response = _ask(_client(_ok, sent=sent), tags={"run_id": "B1_W_Q1_r1"})
    [request] = sent
    assert str(request.url) == f"https://{HOST}{AI_GATEWAY_PATH}/v1/messages"
    assert request.headers["authorization"] == f"Bearer {TOKEN}-1"
    assert ANTHROPIC_KEY not in str(request.headers)
    assert json.loads(request.headers[REQUEST_TAGS_HEADER]) == {"run_id": "B1_W_Q1_r1"}
    body = json.loads(request.content)
    assert body["model"] == ENDPOINT
    assert body["stream"] is True
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert body["output_config"] == {"effort": "high"}
    assert body["cache_control"] == {"type": "ephemeral"}
    assert response.content == [{"type": "text", "text": "OK"}]
    assert response.stop_reason == "end_turn"
    assert response.usage.as_dict() == {
        "input": 10,
        "output": 3,
        "cache_read": 4,
        "cache_write": 2,
    }


def test_shell_headers_never_reach_the_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    """ANTHROPIC_CUSTOM_HEADERS stays set while the client is built and while the
    request goes out, and none of its headers are sent."""
    shell_headers = "User-Agent: shell-agent/1.0\nx-coding-agent-mode: true"
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", shell_headers)
    sent: list[httpx2.Request] = []
    _ask(_client(_ok, sent=sent))
    assert "x-coding-agent-mode" not in sent[0].headers
    assert sent[0].headers["user-agent"].startswith("Anthropic/Python")
    assert os.environ["ANTHROPIC_CUSTOM_HEADERS"] == shell_headers


def test_untagged_requests_send_no_tags_header() -> None:
    sent: list[httpx2.Request] = []
    _ask(_client(_ok, sent=sent))
    assert REQUEST_TAGS_HEADER not in sent[0].headers


def test_every_attempt_gets_its_own_token() -> None:
    replies = iter([_status(529), _ok])
    config = FakeConfig()
    sent: list[httpx2.Request] = []
    _ask(_client(lambda r: next(replies)(r), config, max_retries=1, sent=sent))
    assert config.calls == 2
    assert [r.headers["authorization"] for r in sent] == [
        f"Bearer {TOKEN}-1",
        f"Bearer {TOKEN}-2",
    ]


@pytest.mark.parametrize("code", [400, 401, 403, 404, 413, 422])
def test_a_refused_request_stops_the_batch(code: int) -> None:
    with pytest.raises(LLMRequestError) as exc:
        _ask(_client(_status(code)))
    assert str(code) in str(exc.value)
    assert not isinstance(exc.value, LLMContextTooLongError)


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (400, "prompt is too long: 1000001 tokens > 1000000 maximum"),
        (400, "Prompt is too long"),
        (413, "prompt is too long: 1000001 tokens > 1000000 maximum"),
    ],
)
def test_a_conversation_over_the_context_window_is_its_own_error(
    code: int, message: str
) -> None:
    sent: list[httpx2.Request] = []
    with pytest.raises(LLMContextTooLongError) as exc:
        _ask(_client(_status(code, message), max_retries=2, sent=sent))
    assert str(code) in str(exc.value)
    assert len(sent) == 1


def test_the_gateway_wrapped_context_window_error_is_its_own_error() -> None:
    # The body the AI Gateway returned on 2026-11-24 for a 3M-token prompt to
    # system.ai.claude-opus-5-5: the Anthropic message inside a Databricks error.
    body = {
        "error_code": "BAD_REQUEST",
        "message": '{"message":"prompt is too long: 3000065 tokens > 1000000 maximum"}',
    }

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json=body)

    with pytest.raises(LLMContextTooLongError, match="prompt is too long"):
        _ask(_client(handler))


def test_a_413_without_the_prompt_text_names_a_size_limit() -> None:
    message = "Request exceeds the maximum allowed number of bytes."
    with pytest.raises(LLMRequestError, match="too large") as exc:
        _ask(_client(_status(413, message)))
    assert not isinstance(exc.value, LLMContextTooLongError)


def test_a_missing_endpoint_names_the_setting() -> None:
    with pytest.raises(LLMRequestError, match=r"llm\.endpoint"):
        _ask(_client(_status(404)))


@pytest.mark.parametrize("code", [408, 409, 429, 500, 503, 529])
def test_a_platform_failure_is_infra(code: int) -> None:
    with pytest.raises(LLMError):
        _ask(_client(_status(code)))


def test_a_profile_that_cannot_sign_in_stops_the_batch() -> None:
    config = FakeConfig(fail_with=ValueError("no profile named operator"))
    with pytest.raises(LLMRequestError, match=f"profile {PROFILE}"):
        _ask(_client(_ok, config))


def test_a_sign_in_that_loses_the_network_is_infra() -> None:
    config = FakeConfig(fail_with=requests.ConnectionError("reset by peer"))
    with pytest.raises(LLMError):
        _ask(_client(_ok, config))


def test_a_cli_token_refresh_without_network_is_infra() -> None:
    with pytest.raises(LLMError):
        _ask(_client(_ok, FakeConfig(fail_with=CLI_OFFLINE)))


def test_a_cli_login_that_expired_stops_the_batch() -> None:
    with pytest.raises(LLMRequestError, match="refresh token is invalid"):
        _ask(_client(_ok, FakeConfig(fail_with=CLI_LOGGED_OUT)))


def test_a_lost_connection_is_infra() -> None:
    def drop(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    with pytest.raises(LLMError):
        _ask(_client(drop))


@pytest.mark.parametrize(
    "error",
    [httpx2.ReadTimeout("read timed out"), httpx2.RemoteProtocolError("peer closed")],
)
def test_a_stream_that_fails_midway_is_infra(error: Exception) -> None:
    with pytest.raises(LLMError) as exc:
        _ask(_client(_cut_stream(error)))
    assert exc.value.__cause__ is error and exc.value.status is None


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("rate_limit_error", 429),
        ("overloaded_error", 529),
        ("api_error", 500),
        ("a_type_not_in_the_api_docs", None),
    ],
)
def test_a_stream_error_event_carries_the_status_its_type_names(
    kind: str, status: int | None
) -> None:
    with pytest.raises(LLMError) as exc:
        _ask(_client(_error_event(kind)))
    assert exc.value.status == status
    assert is_rate_limit(exc.value) is (status == 429)


def test_missing_cache_usage_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    def no_cache_fields(request: httpx2.Request) -> httpx2.Response:
        usage = {"input_tokens": 10, "output_tokens": 1}
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=_sse(usage)
        )

    llm = _client(no_cache_fields)
    with caplog.at_level(logging.WARNING, logger="pharma_eval.agent.llm"):
        first = _ask(llm)
        _ask(llm)
    assert first.usage.cache_read_input_tokens == 0
    warnings = [r for r in caplog.records if "cost_usd" in r.getMessage()]
    assert len(warnings) == 1
    assert "cache_read_input_tokens" in warnings[0].getMessage()


def test_full_cache_usage_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="pharma_eval.agent.llm"):
        _ask(_client(_ok))
    assert not caplog.records
