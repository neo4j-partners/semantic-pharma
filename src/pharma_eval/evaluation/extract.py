"""Blind positional extraction. Only neutral items and the answer enter the graph."""

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Self

import httpx
import yaml
from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ModelCallLimitMiddleware,
)
from langchain.agents.structured_output import (
    MultipleStructuredOutputsError,
    ProviderStrategy,
    StructuredOutputValidationError,
    ToolStrategy,
)
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import (
    ContextOverflowError,
    ModelAPIError,
    ModelConnectionError,
    ModelRateLimitError,
    ModelRefusalError,
    ModelTimeoutError,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from pharma_eval.experiment import Item, Kind, Value
from pharma_eval.tool_context import TerminalStatus, terminal_stop
from pharma_settings.resources import ResourceNames

SCRUB_PATH = Path(__file__).with_name("scrub.yaml")
if not SCRUB_PATH.is_file():
    SCRUB_PATH = Path(__file__).resolve().parents[3] / "eval/grader/scrub.yaml"

Strategy = Literal["native", "tool"]
EXTRACTOR_SYSTEM = (
    "Read one answer and report what it states for each numbered item. "
    "Set given to true only if the answer states the item. "
    "Copy the value as stated and quote the supporting words word for word. "
    "For an unstated yes or no item, report false. "
    "Return only the requested structured result."
)
_TRANSIENT = (
    TimeoutError,
    ConnectionError,
    # Some integrations still propagate the transport's errors directly.
    httpx.NetworkError,
    httpx.TimeoutException,
    ModelConnectionError,
    ModelTimeoutError,
    ModelRateLimitError,
    ModelAPIError,
)


class _Strict(BaseModel):
    model_config = ConfigDict(
        strict=True, frozen=True, extra="forbid", allow_inf_nan=False
    )


class Fact(_Strict):
    given: bool
    value: int | float | None
    quote: str


class _Scalar(_Strict):
    given: bool
    value: int | float | str | None
    quote: str


class _Boolean(_Strict):
    given: bool
    value: bool | None
    quote: str


class _List(_Strict):
    given: bool
    value: list[str | int | float] | None
    quote: str


class _ScalarRow(_Strict):
    """An explicit type keeps integer, decimal, text and missing values distinct."""

    position: int
    given: bool
    kind: Literal["integer", "number", "text", "null"]
    integer: int
    number: float
    text: str
    quote: str

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (
            self.given != (self.kind != "null")
            or (self.kind != "integer" and self.integer != 0)
            or (self.kind != "number" and self.number != 0.0)
            or (self.kind != "text" and self.text != "")
        ):
            raise ValueError("Contradictory scalar slots")
        return self

    def field(self) -> _Scalar:
        value = None if self.kind == "null" else getattr(self, self.kind)
        return _Scalar(given=self.given, value=value, quote=self.quote)


class _Rows(_Strict):
    rows: list[_ScalarRow]


def _row_model(count: int) -> type[_Rows]:
    class ReplyRows(_Rows):
        rows: list[_ScalarRow] = Field(
            description=(
                f"One row per item in order, positions 1 through {count}. "
                "Fill only the slot matching kind. Use zero for unused numbers "
                "and empty text for unused text. For missing items use kind null "
                "and given false."
            )
        )

        @model_validator(mode="after")
        def positional(self) -> Self:
            if [row.position for row in self.rows] != list(range(1, count + 1)):
                raise ValueError("Expected every item exactly once in order")
            return self

    return ReplyRows


def reply_fields(
    reply: BaseModel, items: tuple[Item, ...]
) -> tuple[Fact | _Scalar | _Boolean | _List, ...]:
    """Read already validated positional fields without changing stored evidence."""
    if isinstance(reply, _Rows):
        return tuple(row.field() for row in reply.rows)
    return tuple(getattr(reply, f"f{i}") for i in range(1, len(items) + 1))


@dataclass(frozen=True)
class Schema:
    model: type[BaseModel]
    document: dict[str, object]
    digest: str
    version: str = "v1"


class Event(_Strict):
    outcome: TerminalStatus | Literal["infra", "invalid", "unquoted", "validated"]
    reply: str | None = None
    failed: tuple[int, ...] = ()

    @property
    def terminal_status(self) -> Literal["unread", "eligible"] | None:
        if self.outcome == "validated":
            return "eligible"
        if self.outcome not in ("refusal", "cutoff", "context_overflow"):
            return None
        if self.reply is not None or self.failed:
            raise ValueError("Unexpected payload for terminal event")
        return "unread"


def _limits(single_pass: bool) -> tuple[int, int]:
    """Return extraction passes and transport attempts per pass for run and replay."""
    if type(single_pass) is not bool:
        raise TypeError("Expected a boolean single_pass setting")
    return (1, 1) if single_pass else (2, 3)


class Extraction(_Strict):
    answer: str
    input_digest: str
    schema_digest: str
    schema_version: str
    revision: str = Field(min_length=1)
    strategy: Strategy
    events: tuple[Event, ...] = Field(min_length=1, max_length=6)
    status: Literal["eligible", "unread", "outstanding"]
    values: tuple[Value | None, ...]
    # Preserve the serialized form of historical benchmark evidence.
    single_pass: bool = Field(default=False, exclude_if=lambda flag: not flag)

    def verify(
        self,
        items: tuple[Item, ...],
        *,
        catalogs: tuple[str, ...] = (),
        scrub_path: Path = SCRUB_PATH,
    ) -> None:
        schema = export_schema(items, version=self.schema_version)
        _validate_version(self.schema_version, self.strategy, self.single_pass)
        digest = _input_digest(
            _prompt(items, self.answer, _rules(scrub_path, catalogs))
        )
        if (digest, schema.digest, schema.version) != (
            self.input_digest,
            self.schema_digest,
            self.schema_version,
        ):
            raise ValueError("Extraction identity mismatch")
        self._verify_events(schema, items)

    def _verify_events(self, schema: Schema, items: tuple[Item, ...]) -> None:
        max_passes, max_tries = _limits(self.single_pass)
        passes = infra = 0
        terminal = None
        values: tuple[Value | None, ...] = ()
        for event in self.events:
            if terminal:
                raise ValueError("Unexpected extra call")
            if event.outcome == "infra":
                infra += 1
                if infra == max_tries:
                    terminal = "outstanding"
                continue
            passes += 1
            infra = 0
            if event.outcome in ("validated", "unquoted"):
                expected, values = _read(
                    schema.model.model_validate_json(event.reply or ""),
                    items,
                    self.answer,
                )
                if expected != event:
                    raise ValueError("Invalid quote evidence")
            terminal = event.terminal_status
            if passes == max_passes and not terminal:
                terminal = "unread"
        if terminal != self.status or json.dumps(values) != json.dumps(self.values):
            raise ValueError("Inconsistent extraction evidence")

    @property
    def calls(self) -> int:
        return len(self.events)


def _validate_version(version: str, strategy: Strategy, single_pass: bool) -> None:
    if version == "v2" and (strategy != "tool" or not single_pass):
        raise ValueError("Scalar v2 requires single-pass tool extraction")


def export_schema(items: tuple[Item, ...], *, version: str = "v1") -> Schema:
    if any(type(item) is not Item for item in items):
        raise TypeError("Only neutral Item inputs are allowed")
    if not items:
        raise ValueError("At least one item required")
    if version == "v2":
        if any(item.type != "value" for item in items):
            raise ValueError("Scalar v2 supports value items only")
        model: type[BaseModel] = _row_model(len(items))
        name = "scalar-rows"
    elif version == "v1":
        model = _positional_model(items)
        name = (
            "numeric" if len(items) == 1 and items[0].type == "number" else "positional"
        )
    else:
        raise ValueError("Unknown extraction schema version")
    document = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"urn:pharma:blind:{name}:{version}",
        **model.model_json_schema(),
    }
    data = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return Schema(model, document, hashlib.sha256(data.encode()).hexdigest(), version)


def _positional_model(items: tuple[Item, ...]) -> type[BaseModel]:
    types: dict[str, type[BaseModel]] = {
        "number": Fact,
        "value": _Scalar,
        "boolean": _Boolean,
        "set": _List,
        "ranked_list": _List,
    }
    fields: dict[str, Any] = {
        f"f{i}": (types[item.type], ...) for i, item in enumerate(items, 1)
    }
    return create_model("Reply", __base__=_Strict, **fields)


class _Scrub(_Strict):
    tools: list[str] = Field(min_length=1)
    terms: list[str] = Field(min_length=1)


def _rules(path: Path, catalogs: tuple[str, ...]) -> list[tuple[str, str]]:
    rules = _Scrub.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    names = ResourceNames.from_env().catalog_settings()
    replacements = [(t, "[tool]") for t in rules.tools]
    replacements.extend(
        (t, "[source]") for t in (*rules.terms, *names.values(), *catalogs)
    )
    if any(not term.strip() for term, _ in replacements):
        raise ValueError("Empty scrub term")
    return sorted(replacements, key=lambda pair: len(pair[0]), reverse=True)


def _redact(text: str, rules: list[tuple[str, str]]) -> str:
    for term, token in rules:
        text = re.sub(
            rf"(?<!\w){re.escape(term)}(?!\w)", token, text, flags=re.IGNORECASE
        )
    return text


def scrub(answer: str, path: Path = SCRUB_PATH, catalogs: tuple[str, ...] = ()) -> str:
    return _redact(answer, _rules(path, catalogs))


def fold(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(
        "-" if c == "\N{MINUS SIGN}" or unicodedata.category(c) == "Pd" else c
        for c in normalized
    )


def _input_digest(prompt: str) -> str:
    return hashlib.sha256(json.dumps([EXTRACTOR_SYSTEM, prompt]).encode()).hexdigest()


def _prompt(items: tuple[Item, ...], answer: str, rules: list[tuple[str, str]]) -> str:
    hints = {
        "number": "number",
        "value": "one number or text",
        "boolean": "true or false",
        "set": "a list in any order",
        "ranked_list": "a list in rank order",
    }
    lines = [
        f"f{i} ({hints[item.type]}): {_redact(item.prompt, rules)}"
        for i, item in enumerate(items, 1)
    ]
    return "Items:\n" + "\n".join(lines) + f"\n\nAnswer:\n{answer}"


def _quoted(value: Value, kind: Kind, quote: str, answer: str) -> bool:
    if value is False or (kind == "set" and value == []):
        return True
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        text = " ".join(fold(answer).casefold().split())
        return bool(value) and all(
            " ".join(fold(str(v)).casefold().split()) in text for v in value
        )
    words = " ".join(quote.split())
    return bool(words) and words in " ".join(answer.split())


def _read(
    reply: BaseModel, items: tuple[Item, ...], answer: str
) -> tuple[Event, tuple[Value | None, ...]]:
    values: list[Value | None] = []
    failed = []
    for i, (item, field) in enumerate(
        zip(items, reply_fields(reply, items), strict=True), 1
    ):
        value = field.value
        if not field.given or value is None:
            value = (
                False if item.type == "boolean" else [] if item.type == "set" else None
            )
        elif not _quoted(value, item.type, field.quote, answer):
            failed.append(i)
        values.append(value)
    event = Event(
        outcome="unquoted" if failed else "validated",
        reply=reply.model_dump_json(),
        failed=tuple(failed),
    )
    return event, () if failed else tuple(values)


def _format(
    model: BaseChatModel, strategy: Strategy, schema: Schema, *, single_pass: bool
) -> ProviderStrategy[BaseModel] | ToolStrategy[BaseModel]:
    if single_pass and getattr(model, "max_retries", 0) != 0:
        raise ValueError("Single-pass extraction requires disabled SDK retries")
    profile = model.profile or {}
    if strategy == "tool" and profile.get("tool_choice") is False:
        raise ValueError("Forced tool choice is unsupported")
    if (
        strategy == "tool"
        and schema.version == "v1"
        and (model.metadata or {}).get("tool_schema_unions") is False
    ):
        # Every v1 position includes a nullable union, even a single number.
        raise ValueError("Tool schema unions are unsupported")
    supported = (
        profile.get("structured_output")
        if strategy == "native"
        else profile.get("tool_calling")
    )
    if supported is False or type(model).bind_tools is BaseChatModel.bind_tools:
        raise ValueError("Unsupported structured output strategy")
    return (
        ProviderStrategy(schema.model)
        if strategy == "native"
        else ToolStrategy(schema.model, handle_errors=False)
    )


@dataclass(frozen=True, eq=False)
class _Failures(BaseCallbackHandler):
    retry_on: tuple[type[Exception], ...]
    events: list[Event]

    def on_llm_error(self, error: BaseException, **kwargs: object) -> None:
        if isinstance(error, self.retry_on):
            self.events.append(Event(outcome="infra"))


def _result(
    messages: Sequence[BaseMessage],
    reply: object,
    schema: Schema,
    items: tuple[Item, ...],
    answer: str,
) -> tuple[Event, tuple[Value | None, ...]]:
    message = next((m for m in messages if isinstance(m, AIMessage)), None)
    if message is None:
        raise ValueError("Missing extractor model message")
    if stop := terminal_stop(message):
        return Event(outcome=stop[0]), ()
    if not isinstance(reply, schema.model):
        return Event(outcome="invalid"), ()
    return _read(reply, items, answer)


def _rejected(
    error: ModelRefusalError
    | ContextOverflowError
    | StructuredOutputValidationError
    | MultipleStructuredOutputsError,
) -> Event:
    if isinstance(error, ModelRefusalError):
        return Event(outcome="refusal")
    if isinstance(error, ContextOverflowError):
        return Event(outcome="context_overflow")
    if stop := terminal_stop(error.ai_message):
        return Event(outcome=stop[0])
    return Event(
        outcome="invalid",
        reply=error.ai_message.model_dump_json(include={"content", "tool_calls"}),
    )


def extract(  # noqa: PLR0913
    model: BaseChatModel,
    answer: str,
    items: tuple[Item, ...],
    *,
    strategy: Strategy,
    revision: str,
    schema_version: str = "v1",
    single_pass: bool = False,
    model_middleware: AgentMiddleware[AgentState[Any], None] | None = None,
    retry_on: tuple[type[Exception], ...] = _TRANSIENT,
    scrub_path: Path = SCRUB_PATH,
    catalogs: tuple[str, ...] = (),
) -> Extraction:
    """Use a model with SDK retries disabled. A single pass permits one request.

    Unknown SDK errors propagate for reconciliation. A refused or truncated
    model message cannot establish an answer, even if its fields validate.
    """
    max_passes, max_tries = _limits(single_pass)
    _validate_version(schema_version, strategy, single_pass)
    schema = export_schema(items, version=schema_version)
    rules = _rules(scrub_path, catalogs)
    answer = _redact(answer, rules)
    if strategy not in ("native", "tool") or not revision.strip() or not retry_on:
        raise ValueError("Unsupported strategy, revision or retry configuration")
    middleware: list[AgentMiddleware[Any, None]] = [
        ModelCallLimitMiddleware(run_limit=1, exit_behavior="end")
    ]
    if model_middleware is not None:
        middleware.append(model_middleware)
    agent = create_agent(
        model,
        system_prompt=EXTRACTOR_SYSTEM,
        response_format=_format(model, strategy, schema, single_pass=single_pass),
        middleware=middleware,
    )
    events: list[Event] = []
    prompt = _prompt(items, answer, rules)

    invoke = agent.with_retry(
        retry_if_exception_type=retry_on,
        wait_exponential_jitter=False,
        stop_after_attempt=max_tries,
    )
    values: tuple[Value | None, ...] = ()
    status: Literal["eligible", "unread", "outstanding"] = "unread"
    for _ in range(max_passes):
        try:
            state = invoke.invoke(
                {"messages": [{"role": "user", "content": prompt}]},
                config={"callbacks": [_Failures(retry_on, events)]},
            )
        except (
            ModelRefusalError,
            ContextOverflowError,
            StructuredOutputValidationError,
            MultipleStructuredOutputsError,
        ) as exc:
            event = _rejected(exc)
        except retry_on:
            status = "outstanding"
            break
        except Exception as exc:
            # Some integrations surface a raw 429 instead of ModelRateLimitError.
            if not single_pass or getattr(exc, "status_code", None) != 429:
                raise
            events.append(Event(outcome="infra"))
            status = "outstanding"
            break
        else:
            event, values = _result(
                state["messages"],
                state.get("structured_response"),
                schema,
                items,
                answer,
            )
        events.append(event)
        if done := event.terminal_status:
            status = done
            break
    return Extraction(
        input_digest=_input_digest(prompt),
        answer=answer,
        schema_digest=schema.digest,
        schema_version=schema.version,
        revision=revision,
        strategy=strategy,
        single_pass=single_pass,
        events=tuple(events),
        status=status,
        values=values,
    )
