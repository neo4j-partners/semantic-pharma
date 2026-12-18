"""0D. Blind numeric extraction over two simulated HTTP transports."""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

import httpx
import pytest
from jsonschema import Draft202012Validator
from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain.agents.structured_output import (
    MultipleStructuredOutputsError,
    StructuredOutputValidationError,
    ToolStrategy,
)
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from openai import APITimeoutError
from pydantic import BaseModel, ConfigDict, SecretStr


@pytest.mark.parametrize(
    ("script", "events", "status", "score"),
    [
        ("good", "validated", "eligible", 1),
        ("wrong", "validated", "eligible", 0),
        ("absent absent", "invalid invalid", "unread", None),
        ("extra extra", "invalid invalid", "unread", None),
        ("missing missing", "invalid invalid", "unread", None),
        ("string string", "invalid invalid", "unread", None),
        ("multiple multiple", "invalid invalid", "unread", None),
        ("quote quote", "unquoted unquoted", "unread", None),
        ("quote good", "unquoted validated", "eligible", 1),
        ("timeout timeout timeout", "infra infra infra", "outstanding", None),
        (
            "timeout timeout extra timeout timeout good",
            "infra infra invalid infra infra validated",
            "eligible",
            1,
        ),
    ],
    ids=[
        "numeric",
        "wrong",
        "absent",
        "extra",
        "missing",
        "string",
        "multiple",
        "quote",
        "recovered",
        "exhausted",
        "six",
    ],
)
def test_portable_output(
    script: str, events: str, status: str, score: int | None
) -> None:
    native = trial("openai", script.split())
    fallback = trial("ollama", script.split())
    assert native == fallback
    assert native.digest == (
        "6f332bc70ce68d9079862c548c5e0a7eca09ec7504ecd0885958beef4a53224c"
    )
    assert native.events == tuple(events.split())
    assert (native.status, native.score) == (status, score)
    if status == "eligible":
        assert native.reply == Reply(
            f1=Fact(
                given=True, value=41 if script == "wrong" else 42, quote=answer(script)
            )
        )
    else:
        assert native.reply is None


def test_unsupported() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        strategy(native=False, tools=False)


class Fact(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    given: bool
    value: int | float | None
    quote: str


class Reply(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    f1: Fact


def answer(case: str) -> str:
    return "The total is 41." if case == "wrong" else "The total is 42."


PROMPT = "Items:\nf1 (number): What total is stated?\n\nAnswer:\n{}"
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:pharma:blind:numeric:v1",
    **Reply.model_json_schema(),
}
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA)


@dataclass(frozen=True)
class Result:
    digest: str
    events: tuple[str, ...]
    status: str
    reply: Reply | None = None
    score: int | None = None


def strategy(*, native: bool, tools: bool) -> type[Reply] | ToolStrategy[Reply]:
    if native:
        return Reply
    if tools:
        return ToolStrategy(Reply, handle_errors=False)
    raise ValueError("unsupported structured output")


def simulated(
    request: httpx.Request, case: str, *, expected_system: str | None = None
) -> httpx.Response:
    body = json.loads(request.content)
    expected = [("user", PROMPT.format(answer(case)))]
    if expected_system is not None:
        expected.insert(0, ("system", expected_system))
    assert [(m["role"], m["content"]) for m in body["messages"]] == expected
    native = request.url.path == "/v1/chat/completions"
    if native:
        assert body["response_format"]["type"] == "json_schema"
        assert not body.get("tools")
    else:
        assert request.url.path == "/api/chat"
        assert [t["function"]["name"] for t in body["tools"]] == ["Reply"]
    if case == "timeout":
        raise httpx.ReadTimeout("synthetic", request=request)

    fact = {
        "given": True,
        "value": "42" if case == "string" else 42,
        "quote": "Invented" if case == "quote" else answer(case),
    }
    if case == "wrong":
        fact["value"] = 41
    if case == "extra":
        fact["unexpected"] = True
    payload = {} if case == "missing" else {"f1": fact}
    count = 2 if case == "multiple" else 1
    if case == "absent":
        count = 0
    if native:
        message = {"role": "assistant", "content": json.dumps(payload) * count}
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1,
                "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            },
        )
    calls = [
        {"function": {"name": "Reply", "arguments": payload}} for _ in range(count)
    ]
    return httpx.Response(
        200,
        json={
            "model": body["model"],
            "done": True,
            "message": {"role": "assistant", "content": "", "tool_calls": calls},
        },
    )


def trial(provider: Literal["openai", "ollama"], script: list[str]) -> Result:
    events: list[str] = []
    consumed: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        case = script[len(consumed)]
        consumed.append(case)
        if case == "timeout":
            events.append("infra")
        return simulated(request, case)

    transport = httpx.MockTransport(respond)
    native = provider == "openai"
    with httpx.Client(transport=transport, trust_env=False) as client:
        model = (
            ChatOpenAI(
                model="gpt-4o",
                api_key=SecretStr("synthetic"),
                base_url="https://synthetic.invalid/v1",
                http_client=client,
                max_retries=0,
            )
            if native
            else ChatOllama(
                model="llama3.1",
                base_url="http://synthetic.invalid",
                client_kwargs={"transport": transport, "trust_env": False},
            )
        )
        response_format = strategy(native=native, tools=True)
        schema = (
            response_format.schema
            if isinstance(response_format, ToolStrategy)
            else response_format
        )
        assert schema is Reply
        exported = {**SCHEMA, **schema.model_json_schema()}
        agent = create_agent(
            model,
            response_format=response_format,
            middleware=[ModelCallLimitMiddleware(run_limit=1, exit_behavior="end")],
        )
        invoke = agent.with_retry(
            retry_if_exception_type=(APITimeoutError, httpx.ReadTimeout),
            wait_exponential_jitter=False,
            stop_after_attempt=3,
        )
        digest = hashlib.sha256(
            json.dumps(exported, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        source = answer(script[0])
        for _ in range(2):
            try:
                state = invoke.invoke(
                    {"messages": [{"role": "user", "content": PROMPT.format(source)}]}
                )
            except (APITimeoutError, httpx.ReadTimeout):
                result = Result(digest, tuple(events), "outstanding")
                break
            except (StructuredOutputValidationError, MultipleStructuredOutputsError):
                events.append("invalid")
                continue
            reply = state.get("structured_response")
            if not isinstance(reply, Reply):
                events.append("invalid")
                continue
            VALIDATOR.validate(reply.model_dump(mode="json"))
            quote = " ".join(reply.f1.quote.split())
            if reply.f1.given and (not quote or quote not in " ".join(source.split())):
                events.append("unquoted")
                continue
            events.append("validated")
            result = Result(
                digest,
                tuple(events),
                "eligible",
                reply,
                int(reply.f1.given and reply.f1.value == 42),
            )
            break
        else:
            result = Result(digest, tuple(events), "unread")
        assert consumed == script
        return result
