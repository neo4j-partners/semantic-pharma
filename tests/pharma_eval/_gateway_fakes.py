"""Fake Gateway transport, credentials, and replies."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2

from pharma_eval.agent.config import HarnessConfig, load_harness_config
from pharma_eval.agent.llm import AnthropicMessagesClient, DatabricksTokenAuth, Gateway

HOST = "adb-1.azuredatabricks.net"
PROFILE = "operator"
TOKEN = "dapi-databricks-token"
ANTHROPIC_KEY = "sk-ant-must-never-be-sent"
ENDPOINT = "system.ai.claude-opus-5-5"
DONE = {"text": "OK"}

Handler = Callable[[httpx2.Request], httpx2.Response]

# What the Databricks SDK raises when `databricks auth token` fails. The CLI's own
# message follows the prefix.
CLI_OFFLINE = OSError(
    "cannot get access token: Error: Post "
    '"https://adb-1.azuredatabricks.net/oidc/v1/token": dial tcp: lookup '
    "adb-1.azuredatabricks.net: no such host"
)
CLI_LOGGED_OUT = OSError(
    "cannot get access token: Error: refresh token is invalid. Run `databricks "
    "auth login --profile operator` again"
)


class FakeConfig:
    """Stands in for databricks.sdk.core.Config. Counts each token it hands out."""

    def __init__(self, fail_with: Exception | None = None) -> None:
        self.fail_with = fail_with
        self.calls = 0

    def authenticate(self) -> dict[str, str]:
        self.calls += 1
        if self.fail_with is not None:
            raise self.fail_with
        return {"Authorization": f"Bearer {TOKEN}-{self.calls}"}


def _sse(usage: dict[str, Any] | None = None, text: str = "OK") -> bytes:
    """A streamed Messages API reply with one text block."""
    if usage is None:
        usage = {
            "input_tokens": 10,
            "output_tokens": 1,
            "cache_read_input_tokens": 4,
            "cache_creation_input_tokens": 2,
        }
    message: dict[str, Any] = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": ENDPOINT,
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": usage,
    }
    events = [
        ("message_start", {"type": "message_start", "message": message}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 3},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "".join(
        f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events
    ).encode()


def _ok(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, content=_sse()
    )


class _CutStream(httpx2.SyncByteStream):
    """The first event of a reply, then a transport error."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __iter__(self) -> Iterator[bytes]:
        yield _sse().split(b"\n\n")[0] + b"\n\n"
        raise self.error


def _cut_stream(error: Exception) -> Handler:
    """A 200 reply whose stream fails after its first event."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        stream = _CutStream(error)
        headers = {"content-type": "text/event-stream"}
        return httpx2.Response(200, headers=headers, stream=stream)

    return handler


def _error_event(kind: str) -> Handler:
    """A 200 reply whose stream carries one error event of the given type."""
    body = {"type": "error", "error": {"type": kind, "message": "x"}}

    def handler(request: httpx2.Request) -> httpx2.Response:
        content = f"event: error\ndata: {json.dumps(body)}\n\n".encode()
        headers = {"content-type": "text/event-stream"}
        return httpx2.Response(200, headers=headers, content=content)

    return handler


def _status(code: int, message: str = "no") -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            code,
            headers={"retry-after-ms": "1"},
            json={"type": "error", "error": {"type": "error", "message": message}},
        )

    return handler


def _client(
    handler: Handler,
    config: FakeConfig | None = None,
    *,
    max_retries: int = 0,
    sent: list[httpx2.Request] | None = None,
) -> AnthropicMessagesClient:
    def recording(request: httpx2.Request) -> httpx2.Response:
        if sent is not None:
            sent.append(request)
        return handler(request)

    gateway = Gateway(host=HOST, profile=PROFILE)
    auth = DatabricksTokenAuth(config or FakeConfig(), PROFILE)
    sdk = gateway.sdk_client(
        auth, max_retries=max_retries, transport=httpx2.MockTransport(recording)
    )
    return AnthropicMessagesClient(
        model=ENDPOINT, max_tokens=1024, effort="high", client=sdk
    )


def _ask(llm: AnthropicMessagesClient, **kwargs: Any) -> Any:
    return llm.create(
        system="sys", messages=[{"role": "user", "content": "hi"}], **kwargs
    )


def _harness(root: Path) -> HarnessConfig:
    return load_harness_config(root / "eval/config/harness.yaml")
