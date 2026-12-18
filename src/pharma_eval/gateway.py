"""Native ChatOpenAI binding for a frozen Databricks AI Gateway route."""

import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from databricks.sdk.config import Config
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ModelRequest,
    ModelResponse,
    wrap_model_call,
)
from langchain_openai import ChatOpenAI
from langgraph.typing import ContextT

from pharma_eval.tool_context import Arm

_PATH = "/ai-gateway/mlflow/v1"
_TAGS_HEADER = "Databricks-Ai-Gateway-Request-Tags"
_RESERVED_HEADERS = {"authorization", _TAGS_HEADER.lower()}
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")


@dataclass(frozen=True)
class GatewayModelSettings:
    """Explicit model and per-request limits from the calling experiment."""

    base_url: str
    model: str
    max_output_tokens: int
    timeout_s: float
    reasoning_effort: str | None = None


@dataclass(frozen=True)
class GatewayCall:
    """Correlation supplied by the trusted caller before model dispatch."""

    run_id: str
    attempt_id: str
    arm: Arm
    operation: Literal["agent", "extraction"]
    logical_call_id: str


def _https_origin(url: str, paths: tuple[str, ...]) -> str:
    if not url or url != url.strip() or any(c in url for c in "?#\t\r\n"):
        raise ValueError("Invalid Databricks Gateway route or workspace")
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme == "https"
            and parsed.hostname
            and parsed.username is None
            and parsed.port in (None, 443)
            and parsed.path in paths
            and parsed.netloc.lower() in (parsed.hostname, f"{parsed.hostname}:443")
        ):
            return parsed.hostname
    except ValueError:
        pass
    raise ValueError("Invalid Databricks Gateway route or workspace")


def _check_http_client(http_client: httpx.Client) -> None:
    if not isinstance(http_client, httpx.Client):
        raise TypeError("A caller-owned sync http_client is required")
    if http_client.follow_redirects is not False:
        raise ValueError("Databricks Gateway http_client must disable redirects")


def bind_gateway_model(
    settings: GatewayModelSettings,
    *,
    auth: Config,
    http_client: httpx.Client,
) -> ChatOpenAI:
    """Bind the native model for synchronous use with a caller-owned client.

    Keep redirects disabled and use a transport that does not retry requests.
    """
    _check_http_client(http_client)
    if auth.auth_type != "databricks-cli" or not (auth.profile or "").strip():
        raise ValueError("A named Databricks CLI profile is required")
    origin = _https_origin(settings.base_url, (_PATH,))
    if origin != _https_origin(auth.host or "", ("", "/")):
        raise ValueError("Databricks Gateway route must match the CLI workspace")
    if not _MODEL.fullmatch(settings.model):
        raise ValueError("An explicit Gateway model name is required")
    if (
        type(settings.max_output_tokens) is not int
        or settings.max_output_tokens <= 0
        or not math.isfinite(settings.timeout_s)
        or settings.timeout_s <= 0
    ):
        raise ValueError("Positive Gateway output and timeout limits are required")

    def token() -> str:
        _check_http_client(http_client)
        try:
            value = auth.oauth_token().access_token
        except (ValueError, OSError, RuntimeError):
            raise RuntimeError("Databricks Gateway authentication failed") from None
        if not value or any(character.isspace() for character in value):
            raise RuntimeError("Databricks Gateway authentication failed")
        return value

    return ChatOpenAI(
        model=settings.model,
        base_url=settings.base_url,
        api_key=token,
        max_retries=0,
        timeout=settings.timeout_s,
        max_completion_tokens=settings.max_output_tokens,
        use_responses_api=False,
        reasoning_effort=settings.reasoning_effort,
        http_client=http_client,
    )


def gateway_correlation(
    resolve: Callable[[ModelRequest[ContextT]], GatewayCall],
) -> AgentMiddleware[AgentState[Any], ContextT]:
    """Attach admitted call identifiers using native per-call request settings."""

    @wrap_model_call
    def tag(
        request: ModelRequest[ContextT],
        handler: Callable[[ModelRequest[ContextT]], ModelResponse],
    ) -> ModelResponse:
        """Set the reserved header from the trusted invocation context."""
        call = resolve(request)
        if (
            not isinstance(call, GatewayCall)
            or not all(
                isinstance(value, str) and _ID.fullmatch(value)
                for value in (call.run_id, call.attempt_id, call.logical_call_id)
            )
            or call.arm not in ("W", "K", "D", "N", "G", "S")
            or call.operation not in ("agent", "extraction")
        ):
            raise ValueError("Invalid Gateway correlation")
        headers = request.model_settings.get("extra_headers", {})
        if not isinstance(headers, Mapping) or any(
            name.lower() in _RESERVED_HEADERS for name in headers
        ):
            raise ValueError("Invalid Gateway request headers")
        return handler(
            request.override(
                model_settings={
                    **request.model_settings,
                    "extra_headers": {
                        **headers,
                        _TAGS_HEADER: json.dumps(asdict(call), separators=(",", ":")),
                    },
                }
            )
        )

    return tag
