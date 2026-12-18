"""The model client seam.

The agent loop and the grader call Claude only through LLMClient.

AnthropicMessagesClient calls the Anthropic Messages API. for_gateway goes through
the Databricks AI Gateway at https://<workspace host>/ai-gateway/anthropic with no
Anthropic API key. Each HTTP attempt carries a fresh Databricks token from the
operator's profile, DATABRICKS_CONFIG_PROFILE. for_anthropic calls the Anthropic API
itself, and the SDK reads its key from the environment. The role principals stay
data-only. The client ignores ANTHROPIC_CUSTOM_HEADERS, so a run sends the same
request whatever shell starts it.

Errors split two ways:

- LLMError: a 429, a 5xx, a timeout or a dropped connection that is still there
  after the SDK's own retries, or a stream that fails after it started. The
  runner records it as an infra error and tries the run again.
- LLMRequestError: any other 4xx, or a Databricks sign-in that fails for a reason
  other than the network. Every later call would fail the same way, so the batch
  stops.
- LLMContextTooLongError, a kind of LLMRequestError: a 400 or 413 whose text says
  the prompt is too long. Only this conversation is too big, so the agent loop ends
  the run there. Anywhere else, such as in the grader, it stops like any other
  refusal. A 413 without that text may be a body-size limit in the gateway or a
  proxy, which every run would hit, so it stays a plain LLMRequestError.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Generator, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx2

from pharma_eval.agent.cost import Usage
from pharma_eval.agent.gateway import AI_GATEWAY_PATH as AI_GATEWAY_PATH
from pharma_eval.agent.gateway import SDK_HEADERS_ENV, env_hidden
from pharma_eval.agent.gateway import DatabricksTokenAuth as DatabricksTokenAuth
from pharma_eval.agent.gateway import Gateway as Gateway
from pharma_eval.agent.gateway import GatewayAuthError as GatewayAuthError
from pharma_eval.agent.gateway import _bare_host as _bare_host
from pharma_eval.warehouse.errors import is_infra_failure

REQUEST_TAGS_HEADER = "Databricks-Ai-Gateway-Request-Tags"

# The 4xx statuses the SDK retries itself. Every other 4xx means the request or the
# sign-in is wrong, and a retry cannot help.
RETRIED_CLIENT_STATUSES = frozenset({408, 409, 429})
CLIENT_ERROR = range(400, 500)
PAYLOAD_TOO_LARGE = 413
# An error event inside a stream arrives on a 200 reply, so the SDK's status is 200.
# The event's own type names the status the API documents for it.
STREAM_ERROR_STATUS = {
    "rate_limit_error": 429,
    "overloaded_error": 529,
    "api_error": 500,
}
# The statuses that can mean the input is over the model's context window. Only
# the Messages API's text tells that apart from another bad request.
CONTEXT_TOO_LONG_STATUSES = frozenset({400, PAYLOAD_TOO_LARGE})
PROMPT_TOO_LONG = "prompt is too long"
CACHE_USAGE_FIELDS = ("cache_read_input_tokens", "cache_creation_input_tokens")

# The environment the SDK would read for its headers, host and bearer token. The
# direct client hides them while it builds, and reads only its key.
DIRECT_HIDDEN_ENV = (SDK_HEADERS_ENV, "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN")

REDACTED = "<redacted>"
SECRET_HEADERS = frozenset({"authorization", "proxy-authorization", "x-api-key"})

log = logging.getLogger(__name__)


class LLMError(Exception):
    """The API call failed after the SDK's retries. The runner records it as infra.
    status is the HTTP status, or None when no response came."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class LLMRequestError(Exception):
    """The gateway refused the request, or Databricks sign-in failed. Retrying the
    same request cannot help, so the batch stops."""


class LLMContextTooLongError(LLMRequestError):
    """The conversation no longer fits the model's context window. Only this run
    is affected, so the agent loop ends it as a failed run."""


@dataclass
class LLMResponse:
    """One assistant message, with content blocks as plain dicts."""

    content: list[dict[str, Any]]
    stop_reason: str | None
    usage: Usage = field(default_factory=Usage)
    model: str = ""


class LLMClient(Protocol):
    def create(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        output_format: dict[str, Any] | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> LLMResponse: ...


def usage_from_api(usage: Any) -> Usage:
    return Usage(
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", None) or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", None)
        or 0,
    )


def missing_cache_fields(usage: Any) -> list[str]:
    """The cache usage fields a response's usage block does not report."""
    return [name for name in CACHE_USAGE_FIELDS if getattr(usage, name, None) is None]


def request_tags_header(tags: Mapping[str, str]) -> dict[str, str]:
    """The AI Gateway request-tags header: one JSON object of string tags."""
    return {REQUEST_TAGS_HEADER: json.dumps(dict(tags), sort_keys=True)}


def redact_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """The headers with every credential value replaced."""
    return {
        name: REDACTED if name.lower() in SECRET_HEADERS else value
        for name, value in headers.items()
    }


class _PreviewAuth(httpx2.Auth):
    """Stands in for DatabricksTokenAuth in a dry run. It never gets a token."""

    def auth_flow(
        self, request: httpx2.Request
    ) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = REDACTED
        yield request


class _RequestCapturedError(Exception):
    """Carries a request out of the dry-run transport, which never sends it."""

    def __init__(self, request: httpx2.Request) -> None:
        super().__init__("dry run: request not sent")
        self.request = request


def _capture(request: httpx2.Request) -> httpx2.Response:
    raise _RequestCapturedError(request)


def _direct_sdk(transport: httpx2.BaseTransport | None, max_retries: int) -> Any:
    """An anthropic.Anthropic client for the SDK's own host and key. The shell's
    headers, host and bearer token are hidden while it builds, so none reach it."""
    import anthropic

    with ExitStack() as hidden:
        for name in DIRECT_HIDDEN_ENV:
            hidden.enter_context(env_hidden(name))
        http = anthropic.DefaultHttpxClient
        client = http() if transport is None else http(transport=transport)
        return anthropic.Anthropic(http_client=client, max_retries=max_retries)


@dataclass(frozen=True)
class RequestPreview:
    """A request the client would send, with its credentials redacted."""

    method: str
    url: str
    headers: dict[str, str]
    body: dict[str, Any]


def _auth_failure(exc: BaseException) -> GatewayAuthError | None:
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, GatewayAuthError):
            return current
        current = current.__cause__
    return None


def _stream_event_status(body: object) -> int | None:
    """The HTTP status of a stream error event's type, or None for any other type."""
    if not isinstance(body, Mapping) or not isinstance(
        error := body.get("error"), Mapping
    ):
        return None
    return STREAM_ERROR_STATUS.get(str(error.get("type")))


class AnthropicMessagesClient:
    """Streams one Messages API call and returns the final message.

    Settings match the original runs: adaptive thinking with summarized display,
    effort from the harness config, and top-level prompt caching. There is no forced
    tool choice and no prefill. The SDK retries 408, 409, 429, 5xx and connection
    errors itself.

    model is the name the request sends: on the gateway, harness.yaml llm.endpoint,
    and on the Anthropic API, harness.yaml model. The results record harness.yaml
    model on both. Only the gateway gets the request-tags header.
    """

    def __init__(
        self,
        model: str,
        max_tokens: int,
        effort: str,
        *,
        client: Any,
        thinking_display: str = "summarized",
        send_tags: bool = True,
    ) -> None:
        self._client = client
        self.model = model
        self.max_tokens = max_tokens
        self.effort = effort
        self.thinking_display = thinking_display
        self.send_tags = send_tags
        self._warned_missing: set[str] = set()

    @classmethod
    def for_gateway(
        cls,
        gateway: Gateway,
        *,
        model: str,
        max_tokens: int,
        effort: str,
        thinking_display: str = "summarized",
        max_retries: int = 5,
        check_sign_in: bool = True,
        transport: httpx2.BaseTransport | None = None,
    ) -> AnthropicMessagesClient:
        """A client for the gateway, signed in as the gateway's profile.

        With check_sign_in, it gets one token first, so a bad profile stops the
        batch before the first run. transport, when given, carries every request.
        """
        auth = gateway.auth()
        if check_sign_in:
            gateway.check_sign_in(auth)
        return cls(
            model=model,
            max_tokens=max_tokens,
            effort=effort,
            thinking_display=thinking_display,
            client=gateway.sdk_client(
                auth, max_retries=max_retries, transport=transport
            ),
        )

    @classmethod
    def for_anthropic(
        cls,
        *,
        model: str,
        max_tokens: int,
        effort: str,
        thinking_display: str = "summarized",
        transport: httpx2.BaseTransport | None = None,
    ) -> AnthropicMessagesClient:
        """A client for the Anthropic API at the SDK's own host, with the gateway's 5
        retries.

        The SDK reads its key from the environment itself. It builds one request
        that never leaves the process first, so a missing key raises
        LLMRequestError here with the SDK's own error: CredentialsError when its
        config dir names no usable profile, else TypeError. The requests carry no
        Databricks tags. transport, when given, carries every request.
        """
        import anthropic

        def build(
            sdk_transport: httpx2.BaseTransport | None, retries: int
        ) -> AnthropicMessagesClient:
            return cls(
                model=model,
                max_tokens=max_tokens,
                effort=effort,
                thinking_display=thinking_display,
                client=_direct_sdk(sdk_transport, retries),
                send_tags=False,
            )

        try:
            build(httpx2.MockTransport(_capture), 0).preview(system="", messages=[])
        except (TypeError, anthropic.CredentialsError) as exc:
            raise LLMRequestError(f"the Anthropic SDK cannot sign in: {exc}") from exc
        return build(transport, 5)

    def request_kwargs(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        output_format: dict[str, Any] | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """The keyword arguments create passes to messages.stream."""
        output_config: dict[str, Any] = {"effort": self.effort}
        if output_format is not None:
            output_config["format"] = output_format
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "thinking": {"type": "adaptive", "display": self.thinking_display},
            "output_config": output_config,
            "cache_control": {"type": "ephemeral"},
        }
        if tools:
            kwargs["tools"] = tools
        if tags and self.send_tags:
            kwargs["extra_headers"] = request_tags_header(tags)
        return kwargs

    def create(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        output_format: dict[str, Any] | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> LLMResponse:
        import anthropic

        kwargs = self.request_kwargs(
            system=system,
            messages=messages,
            tools=tools,
            output_format=output_format,
            tags=tags,
        )
        try:
            with self._client.messages.stream(**kwargs) as stream:
                message = stream.get_final_message()
        except anthropic.APIStatusError as exc:
            raise self._status_error(exc) from exc
        except (anthropic.APIError, httpx2.TransportError) as exc:
            # The SDK wraps a failure of the request. One that comes while it reads
            # the stream reaches here as the transport's own error.
            raise self._transport_error(exc) from exc
        self._warn_missing_cache_usage(message.usage)
        return LLMResponse(
            content=[
                block.model_dump(mode="json", exclude_none=True)
                for block in message.content
            ],
            stop_reason=message.stop_reason,
            usage=usage_from_api(message.usage),
            model=message.model,
        )

    def _status_error(self, exc: Any) -> Exception:
        status = exc.status_code
        if status == httpx2.codes.OK:
            status = _stream_event_status(exc.body)
        text = f"{type(exc).__name__}: {exc}"
        if status in CONTEXT_TOO_LONG_STATUSES and PROMPT_TOO_LONG in text.lower():
            return LLMContextTooLongError(text)
        if status in CLIENT_ERROR and status not in RETRIED_CLIENT_STATUSES:
            return LLMRequestError(f"{text}{self._hint(status)}")
        return LLMError(text, status=status)

    def _transport_error(self, exc: BaseException) -> Exception:
        auth = _auth_failure(exc)
        if auth is not None and not is_infra_failure(auth.__cause__ or auth):
            return LLMRequestError(str(auth))
        return LLMError(f"{type(exc).__name__}: {exc}")

    def _hint(self, status: int) -> str:
        match status:
            case 401:
                return ". Databricks rejected the token; sign in again."
            case 403:
                return f". The signed-in identity may not query {self.model}."
            case 404:
                return (
                    f". The gateway has no model {self.model}. Check harness.yaml "
                    "llm.endpoint, and that AI Gateway is on in the account previews."
                )
            case 413:
                return (
                    ". The gateway or a proxy in front of it refused the request "
                    "body as too large."
                )
            case _:
                return ""

    def _warn_missing_cache_usage(self, usage: Any) -> None:
        """Log once per field that the gateway left out, so cost_usd may be low."""
        missing = [
            name
            for name in missing_cache_fields(usage)
            if name not in self._warned_missing
        ]
        if not missing:
            return
        self._warned_missing.update(missing)
        log.warning(
            "the response from %s has no %s in its usage, so cost_usd counts those "
            "tokens as 0. Check the cost in the Databricks usage tables.",
            self.model,
            " or ".join(missing),
        )

    def preview(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tags: Mapping[str, str] | None = None,
    ) -> RequestPreview:
        """The request create would send, built by the SDK but never sent."""
        import anthropic

        kwargs = self.request_kwargs(system=system, messages=messages, tags=tags)
        try:
            with self._client.messages.stream(**kwargs) as stream:
                stream.get_final_message()
        except anthropic.APIConnectionError as exc:
            captured = exc.__cause__
            if not isinstance(captured, _RequestCapturedError):
                raise
            request = captured.request
            return RequestPreview(
                method=request.method,
                url=str(request.url),
                headers=redact_headers(dict(request.headers)),
                body=json.loads(request.content),
            )
        raise RuntimeError("the dry-run transport sent a request")

    @classmethod
    def for_preview(
        cls,
        gateway: Gateway,
        *,
        model: str,
        max_tokens: int,
        effort: str,
        thinking_display: str = "summarized",
    ) -> AnthropicMessagesClient:
        """A client whose requests stop before they leave the process. It never
        signs in."""
        client = gateway.sdk_client(
            _PreviewAuth(), max_retries=0, transport=httpx2.MockTransport(_capture)
        )
        return cls(
            model=model,
            max_tokens=max_tokens,
            effort=effort,
            thinking_display=thinking_display,
            client=client,
        )
