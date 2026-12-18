"""Rehearse the public warehouse prompt and blind Q1 tool on a fake Gateway."""

import json
from dataclasses import replace
from datetime import date
from unittest.mock import Mock

import httpx
import pytest
from langchain.agents.middleware import ModelRequest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError
from tests.pharma_eval.replacement.gateway.test_gateway import (
    CALL,
    SETTINGS,
    auth,
    response,
)

from pharma_eval.arms import compose_arm
from pharma_eval.evaluation.extract import (
    Extraction,
    export_schema,
    extract,
    reply_fields,
)
from pharma_eval.experiment import (
    BenchmarkCase,
    Item,
    load_public_cases,
    public_pilot_case,
)
from pharma_eval.gateway import (
    GatewayCall,
    bind_gateway_model,
    gateway_correlation,
    gateway_extractor_digest,
)
from pharma_eval.graph import build_agent, invoke_candidate
from pharma_eval.tool_context import AttemptContext
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_semantic.shared.tool_contract import BASE_TOOLS, Platform
from pharma_settings import REPO_DIR

EXTRACTOR = replace(
    SETTINGS,
    model="synthetic-extractor",
    forced_tool_choice=True,
    max_output_tokens=1000,
    reasoning_effort=None,
)
ANSWER = "0 0.0 0 up down"


@pytest.fixture(scope="module")
def q1() -> BenchmarkCase:
    root = REPO_DIR / "eval"
    return next(
        public_pilot_case(case)
        for case in load_public_cases(
            root / "questions/questions.yaml",
            root / "b1_schemas",
            root / "golden/golden_answers.json",
        )
        if case.question_id == "Q1"
    )


def rows() -> list[dict[str, object]]:
    return [
        {
            "position": i,
            "kind": kind,
            "given": kind != "null",
            "integer": 0,
            "number": 0.0,
            "text": text,
            "quote": quote,
        }
        for i, (kind, text, quote) in enumerate(
            [
                ("integer", "", "0"),
                ("number", "", "0.0"),
                ("text", "0", "0"),
                ("null", "", ""),
                ("null", "", ""),
                ("null", "", ""),
                ("text", "up", "up"),
                ("text", "down", "down"),
            ],
            1,
        )
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"given": False},
        {"position": 2},
        {"position": True},
        {"integer": "41"},
        {"text": "unused"},
        {"number": 5.0},
        {"kind": "null"},
        {"extra": 0},
    ],
)
def test_reject_invalid_rows(q1: BenchmarkCase, change: dict[str, object]) -> None:
    data = rows()
    data[0].update(change)
    schema = export_schema(q1.items, version="v2")
    with pytest.raises(ValidationError):
        schema.model.model_validate({"rows": data})


def test_v2_scalar_items_only(q1: BenchmarkCase) -> None:
    schema = export_schema(q1.items, version="v2")
    for invalid in (rows()[:-1], [*rows(), rows()[0]]):
        with pytest.raises(ValidationError):
            schema.model.model_validate({"rows": invalid})
    with pytest.raises(ValueError):
        export_schema((Item(type="boolean", prompt="Whether?"),), version="v2")
    with pytest.raises(ValueError):
        export_schema(q1.items, version="unrecognized")


@pytest.mark.parametrize("reason", ["native", "unqualified", "anyOf", "repair"])
def test_no_incompatible_extraction_admission(q1: BenchmarkCase, reason: str) -> None:
    credentials = auth()
    send = Mock(side_effect=AssertionError("No POST"))
    reserve = Mock(side_effect=AssertionError("No admission"))
    settings = EXTRACTOR
    if reason == "native":
        settings = replace(
            EXTRACTOR, model="system.ai.claude-opus-5-5", native_structured_output=True
        )
    if reason == "unqualified":
        settings = replace(EXTRACTOR, forced_tool_choice=False)
    with (
        httpx.Client(transport=httpx.MockTransport(send), trust_env=False) as client,
        pytest.raises(ValueError),
    ):
        model = bind_gateway_model(settings, auth=credentials, http_client=client)
        extract(
            model,
            ANSWER,
            q1.items,
            strategy="native" if reason == "native" else "tool",
            schema_version="v1" if reason == "anyOf" else "v2",
            single_pass=reason != "repair",
            revision="v",
            model_middleware=gateway_correlation(reserve),
        )
    reserve.assert_not_called()
    send.assert_not_called()
    credentials.oauth_token.assert_not_called()


def test_exact_q1_wire(q1: BenchmarkCase) -> None:
    assert len(q1.items) == 8
    schema = export_schema(q1.items, version="v2")
    revision = gateway_extractor_digest(
        EXTRACTOR,
        revision="synthetic-1",
        schema_digest=schema.digest,
        schema_version=schema.version,
        strategy="tool",
        single_pass=True,
    )
    principal = Principal(q1.public.role, "synthetic")
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS, layer_reader=False)
    inputs = compose_arm(
        "W",
        backend=backend,
        principal=principal,
        catalog=TableCatalog(tables=()),
        as_of=date(2026, 9, 30),
    )
    context = AttemptContext(
        CALL.run_id,
        principal.role.value,
        q1.public.purposes,
        backend.platform.value,
        principal.name,
        CALL.attempt_id,
        "W",
        "Q1",
    )
    sent = []
    credentials = auth()

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body["model"])
        assert "response_format" not in body
        if len(sent) == 1:
            assert (
                tuple(tool["function"]["name"] for tool in body["tools"]) == BASE_TOOLS
            )
            assert body["max_completion_tokens"] == SETTINGS.max_output_tokens
            assert body["reasoning_effort"] == SETTINGS.reasoning_effort
            assert body["messages"][-1]["content"] == q1.public.question
            return response({"role": "assistant", "content": ANSWER}, "stop")
        assert body["max_completion_tokens"] == EXTRACTOR.max_output_tokens
        assert "reasoning_effort" not in body
        assert body["tool_choice"] == "required"
        (tool,) = body["tools"]
        assert not any(
            token in json.dumps(tool) for token in ("anyOf", "$ref", "$defs", "oneOf")
        )
        fields = tool["function"]["parameters"]["properties"]["rows"]["items"][
            "properties"
        ]
        assert set(fields) == set(rows()[0])
        assert all(f.name not in request.content.decode() for f in q1.facts)
        return response(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "type": "function",
                        "id": "reply",
                        "function": {
                            "name": tool["function"]["name"],
                            "arguments": json.dumps({"rows": rows()}),
                        },
                    }
                ],
            },
            "tool_calls",
        )

    def answering(_: ModelRequest[AttemptContext]) -> GatewayCall:
        return CALL

    def blind(_: ModelRequest[None]) -> GatewayCall:
        return replace(CALL, operation="extraction", logical_call_id="extract")

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        graph = build_agent(
            bind_gateway_model(SETTINGS, auth=credentials, http_client=client),
            inputs=inputs,
            checkpointer=InMemorySaver(),
            thread_limit=2,
            single_tool=True,
            model_middleware=gateway_correlation(answering),
            middleware_digest="a" * 64,
        )
        output = invoke_candidate(graph, question=q1.public.question, context=context)
        answer = output["messages"][-1].text
        result = extract(
            bind_gateway_model(EXTRACTOR, auth=credentials, http_client=client),
            answer,
            q1.items,
            strategy="tool",
            schema_version="v2",
            revision=revision,
            single_pass=True,
            model_middleware=gateway_correlation(blind),
        )
    assert sent == [SETTINGS.model, EXTRACTOR.model]
    saved = Extraction.model_validate_json(result.model_dump_json())
    saved.verify(q1.items)
    assert saved.status == "eligible" and saved.calls == 1
    assert json.dumps(saved.values) == json.dumps(
        [0, 0.0, "0", None, None, None, "up", "down"]
    )
    reply = schema.model.model_validate_json(saved.events[0].reply or "")
    assert [f.quote for f in reply_fields(reply, q1.items)] == [
        r["quote"] for r in rows()
    ]


def test_no_unsupported_union_without_middleware(q1: BenchmarkCase) -> None:
    credentials = auth()
    send = Mock(side_effect=AssertionError("Unexpected admission"))
    with httpx.Client(transport=httpx.MockTransport(send), trust_env=False) as client:
        model = bind_gateway_model(EXTRACTOR, auth=credentials, http_client=client)
        with pytest.raises(ValueError, match="union"):
            extract(model, ANSWER, q1.items, strategy="tool", revision="v1")
    credentials.oauth_token.assert_not_called()
    send.assert_not_called()


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("invalid", "unread"),
        ("duplicate", "unread"),
        ("refusal", "unread"),
        ("timeout", "outstanding"),
    ],
)
def test_single_request_on_failure(q1: BenchmarkCase, case: str, status: str) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if case == "timeout":
            raise httpx.ReadTimeout("synthetic")
        if case == "refusal":
            return response(
                {"role": "assistant", "content": "No.", "refusal": "No."}, "stop"
            )
        data = rows()
        if case == "invalid":
            data[0]["text"] = "inactive"
        call = {
            "type": "function",
            "id": "reply",
            "function": {
                "name": json.loads(request.content)["tools"][0]["function"]["name"],
                "arguments": json.dumps({"rows": data}),
            },
        }
        calls = [call, {**call, "id": "other"}] if case == "duplicate" else [call]
        return response(
            {"role": "assistant", "content": None, "tool_calls": calls}, "tool_calls"
        )

    credentials = auth()
    send = Mock(side_effect=respond)
    reserve = Mock(return_value=replace(CALL, operation="extraction"))
    with httpx.Client(transport=httpx.MockTransport(send), trust_env=False) as client:
        result = extract(
            bind_gateway_model(EXTRACTOR, auth=credentials, http_client=client),
            ANSWER,
            q1.items,
            strategy="tool",
            schema_version="v2",
            revision="v",
            single_pass=True,
            model_middleware=gateway_correlation(reserve),
        )
    reserve.assert_called_once()
    credentials.oauth_token.assert_called_once()
    send.assert_called_once()
    result.verify(q1.items)
    assert result.status == status and result.calls == 1


def test_pin_binds_separate_model_revision_and_limits(q1: BenchmarkCase) -> None:
    schema = export_schema(q1.items, version="v2")

    def pin(name: str, limit: int, version: str = "v2") -> str:
        return gateway_extractor_digest(
            replace(EXTRACTOR, max_output_tokens=limit),
            revision=name,
            schema_digest=schema.digest,
            schema_version=version,
            strategy="tool",
            single_pass=True,
        )

    assert len({pin("a", 1000), pin("b", 1000), pin("a", 999)}) == 3
    with pytest.raises(ValueError, match="Incompatible"):
        pin("a", 1000, "v1")
