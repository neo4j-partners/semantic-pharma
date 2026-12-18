"""Blind positional extraction. Only neutral items and the answer enter the graph."""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain.agents.structured_output import (
    MultipleStructuredOutputsError,
    ProviderStrategy,
    StructuredOutputValidationError,
    ToolStrategy,
)
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, ConfigDict, Field, create_model

from pharma_eval.experiment import Item, Kind, Value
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


@dataclass(frozen=True)
class Schema:
    model: type[BaseModel]
    document: dict[str, object]
    digest: str
    version: str = "v1"


class Event(_Strict):
    outcome: Literal["infra", "invalid", "unquoted", "validated"]
    reply: str | None = None
    failed: tuple[int, ...] = ()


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

    def verify(
        self,
        items: tuple[Item, ...],
        *,
        catalogs: tuple[str, ...] = (),
        scrub_path: Path = SCRUB_PATH,
    ) -> None:
        schema = export_schema(items)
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
        passes = infra = 0
        terminal = None
        values: tuple[Value | None, ...] = ()
        for event in self.events:
            if terminal:
                raise ValueError("Unexpected extra call")
            if event.outcome == "infra":
                infra += 1
                if infra == 3:
                    terminal = "outstanding"
                continue
            passes += 1
            infra = 0
            if event.outcome != "invalid":
                expected, values = _read(
                    schema.model.model_validate_json(event.reply or ""),
                    items,
                    self.answer,
                )
                if expected != event:
                    raise ValueError("Invalid quote evidence")
                if not expected.failed:
                    terminal = "eligible"
            if passes == 2 and not terminal:
                terminal = "unread"
        if terminal != self.status or json.dumps(values) != json.dumps(self.values):
            raise ValueError("Inconsistent extraction evidence")

    @property
    def calls(self) -> int:
        return len(self.events)


def export_schema(items: tuple[Item, ...]) -> Schema:
    if any(type(item) is not Item for item in items):
        raise TypeError("Only neutral Item inputs are allowed")
    if not items:
        raise ValueError("At least one item required")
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
    model = create_model("Reply", __base__=_Strict, **fields)
    name = "numeric" if len(items) == 1 and items[0].type == "number" else "positional"
    document = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"urn:pharma:blind:{name}:v1",
        **model.model_json_schema(),
    }
    data = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return Schema(model, document, hashlib.sha256(data.encode()).hexdigest())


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
    for i, item in enumerate(items, 1):
        field: Fact | _Scalar | _List | _Boolean = getattr(reply, f"f{i}")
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
    model: BaseChatModel, strategy: Strategy, schema: Schema
) -> ProviderStrategy[BaseModel] | ToolStrategy[BaseModel]:
    profile = model.profile or {}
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


def extract(  # noqa: PLR0913
    model: BaseChatModel,
    answer: str,
    items: tuple[Item, ...],
    *,
    strategy: Strategy,
    revision: str,
    retry_on: tuple[type[Exception], ...] = _TRANSIENT,
    scrub_path: Path = SCRUB_PATH,
    catalogs: tuple[str, ...] = (),
) -> Extraction:
    """Pass a supported strategy and a chat model with SDK retries disabled."""
    schema = export_schema(items)
    rules = _rules(scrub_path, catalogs)
    answer = _redact(answer, rules)
    if strategy not in ("native", "tool") or not revision.strip() or not retry_on:
        raise ValueError("Unsupported strategy, revision or retry configuration")
    agent = create_agent(
        model,
        system_prompt=EXTRACTOR_SYSTEM,
        response_format=_format(model, strategy, schema),
        middleware=[ModelCallLimitMiddleware(run_limit=1, exit_behavior="end")],
    )
    events: list[Event] = []
    prompt = _prompt(items, answer, rules)

    class Failures(BaseCallbackHandler):
        def on_llm_error(self, error: BaseException, **kwargs: object) -> None:
            if isinstance(error, retry_on):
                events.append(Event(outcome="infra"))

    invoke = agent.with_retry(
        retry_if_exception_type=retry_on,
        wait_exponential_jitter=False,
        stop_after_attempt=3,
    )
    values: tuple[Value | None, ...] = ()
    status: Literal["eligible", "unread", "outstanding"] = "unread"
    for _ in range(2):
        try:
            state = invoke.invoke(
                {"messages": [{"role": "user", "content": prompt}]},
                config={"callbacks": [Failures()]},
            )
        except (StructuredOutputValidationError, MultipleStructuredOutputsError) as exc:
            events.append(
                Event(
                    outcome="invalid",
                    reply=exc.ai_message.model_dump_json(
                        include={"content", "tool_calls"}
                    ),
                )
            )
            continue
        except retry_on:
            status = "outstanding"
            break
        reply = state.get("structured_response")
        if not isinstance(reply, schema.model):
            events.append(Event(outcome="invalid"))
            continue
        event, values = _read(reply, items, answer)
        events.append(event)
        if not event.failed:
            status = "eligible"
            break
    return Extraction(
        input_digest=_input_digest(prompt),
        answer=answer,
        schema_digest=schema.digest,
        schema_version=schema.version,
        revision=revision,
        strategy=strategy,
        events=tuple(events),
        status=status,
        values=values,
    )
