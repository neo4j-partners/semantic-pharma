"""Native ChatOpenAI binding for a frozen Databricks AI Gateway route."""

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Self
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
from langchain.agents.structured_output import (
    OutputToolBinding,
    ProviderStrategy,
    ToolStrategy,
)
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_openai import ChatOpenAI
from langgraph.typing import ContextT
from pydantic import BaseModel, ConfigDict, PositiveFloat, PositiveInt, model_validator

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
    forced_tool_choice: bool = False
    native_structured_output: bool = False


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


def _validate_settings(settings: GatewayModelSettings) -> str:
    origin = _https_origin(settings.base_url, (_PATH,))
    if not _MODEL.fullmatch(settings.model):
        raise ValueError("An explicit Gateway model name is required")
    if (
        type(settings.max_output_tokens) is not int
        or settings.max_output_tokens <= 0
        or not math.isfinite(settings.timeout_s)
        or settings.timeout_s <= 0
    ):
        raise ValueError("Positive Gateway output and timeout limits are required")
    if (
        type(settings.forced_tool_choice) is not bool
        or type(settings.native_structured_output) is not bool
    ):
        raise ValueError("Expected explicit Gateway strategy capabilities")
    if settings.model.casefold().endswith("claude-opus-5-5") and (
        settings.native_structured_output or settings.reasoning_effort is not None
    ):
        raise ValueError("Unsupported Chat Completions setting for Opus 5.5")
    return origin


def gateway_model_digest(settings: GatewayModelSettings, *, revision: str) -> str:
    """Pin model, route, revision, transport limits and declared capabilities."""
    _validate_settings(settings)
    if not revision.strip():
        raise ValueError("Expected Gateway model revision")
    payload = json.dumps([asdict(settings), revision], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def gateway_extractor_digest(  # noqa: PLR0913
    settings: GatewayModelSettings,
    *,
    revision: str,
    schema_digest: str,
    schema_version: str,
    strategy: Literal["native", "tool"],
    single_pass: bool,
) -> str:
    """Freeze a qualified extractor separately from the answering model."""
    _validate_settings(settings)
    if not revision.strip() or not re.fullmatch("[a-f0-9]{64}", schema_digest):
        raise ValueError("Expected Gateway model revision and schema digest")
    if single_pass is not True or not (
        (strategy == "tool" and settings.forced_tool_choice and schema_version == "v2")
        or (
            strategy == "native"
            and settings.native_structured_output
            and schema_version == "v1"
        )
    ):
        raise ValueError("Incompatible Gateway pilot extraction strategy")
    payload = [
        asdict(settings),
        revision,
        schema_digest,
        schema_version,
        strategy,
        single_pass,
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class GatewayRoute(BaseModel):
    """One answering route, read from configuration, used on both legs.

    Only the workspace host, the model, its served revision and the two
    request limits are configurable. Reasoning effort stays unset and native
    structured answering stays off, so they are not fields.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    workspace_host: str
    model: str
    served_revision: str
    max_output_tokens: PositiveInt
    timeout_s: PositiveFloat

    @model_validator(mode="after")
    def _route(self) -> Self:
        if not self.served_revision.strip():
            raise ValueError("Expected Gateway model revision")
        _https_origin(f"https://{self.workspace_host}", ("",))
        _validate_settings(self.settings())
        return self

    def settings(self) -> GatewayModelSettings:
        return GatewayModelSettings(
            base_url=f"https://{self.workspace_host}{_PATH}",
            model=self.model,
            max_output_tokens=self.max_output_tokens,
            timeout_s=self.timeout_s,
        )

    def digest(self) -> str:
        return gateway_model_digest(self.settings(), revision=self.served_revision)


def load_gateway_route(path: Path) -> GatewayRoute:
    """The answering route in a JSON file. A missing or invalid file raises."""
    return GatewayRoute.model_validate_json(path.read_bytes())


def gateway_http_client(timeout_s: float) -> httpx.Client:
    """A caller-owned client for bind_gateway_model: no redirects, no transport
    retries and no proxy or certificate settings from the environment."""
    return httpx.Client(
        transport=httpx.HTTPTransport(retries=0),
        follow_redirects=False,
        timeout=timeout_s,
        trust_env=False,
    )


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
    origin = _validate_settings(settings)
    if origin != _https_origin(auth.host or "", ("", "/")):
        raise ValueError("Databricks Gateway route must match the CLI workspace")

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
        profile={
            "tool_choice": settings.forced_tool_choice,
            "structured_output": settings.native_structured_output,
        },
        metadata={"tool_schema_unions": False},
        http_client=http_client,
    )


def _check_schema(schema: Mapping[str, Any]) -> int:
    """Check converted function schemas. Count fields across nested objects."""
    if schema.keys() & {"anyOf", "allOf", "oneOf", "$ref", "$defs"}:
        raise ValueError("Unsupported Gateway tool schema composition")
    properties = schema.get("properties", {})
    count = len(properties) + sum(_check_schema(prop) for prop in properties.values())
    if "items" in schema:
        count += _check_schema(schema["items"])
    if count > 16:
        raise ValueError("Gateway tool schema exceeds 16 fields")
    return count


def _check_request(request: ModelRequest[ContextT]) -> None:
    """Reject incompatible requests before resolve can reserve a paid call."""
    profile = request.model.profile or {}
    tools = list(request.tools)
    strategy = request.response_format
    if isinstance(strategy, ToolStrategy):
        if (
            profile.get("tool_choice") is not True
            or strategy.handle_errors is not False
        ):
            raise ValueError("Gateway requires forced tool choice without repairs")
        tools.extend(
            OutputToolBinding.from_schema_spec(spec).tool
            for spec in strategy.schema_specs
        )
    elif strategy is not None and (
        not isinstance(strategy, ProviderStrategy)
        or profile.get("structured_output") is not True
    ):
        raise ValueError("Unqualified native Gateway structured output")
    for tool in tools:
        _check_schema(convert_to_openai_tool(tool)["function"]["parameters"])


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
        _check_request(request)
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
