import json
from collections.abc import Sequence
from datetime import date

import httpx
import pytest
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import SecretStr
from tests.pharma_eval.replacement.execution.test_portable_output import (
    answer,
    simulated,
)

from pharma_eval.evaluation import extract as extractor
from pharma_eval.evaluation.extract import Extraction, export_schema, extract
from pharma_eval.evaluation.scorers import (
    Aliases,
    accuracy,
    fact_holds,
    lenient_holds,
    score,
)
from pharma_eval.experiment import Abs, Fact, Item, KeyValue, Rel

TOTAL = (Item(prompt="What total is stated?", type="number"),)


def test_schema() -> None:
    assert (
        export_schema(TOTAL).digest
        == "6f332bc70ce68d9079862c548c5e0a7eca09ec7504ecd0885958beef4a53224c"
    )


KEY = (Fact(**TOTAL[0].model_dump(), name="total", key=42, evidence_label="total"),)


@pytest.mark.parametrize(
    ("script", "status", "expected"),
    [
        ("good", "eligible", 1),
        ("wrong", "eligible", 0),
        ("absent absent", "unread", None),
        ("extra extra", "unread", None),
        ("missing missing", "unread", None),
        ("string string", "unread", None),
        ("multiple multiple", "unread", None),
        ("quote quote", "unread", None),
        ("quote good", "eligible", 1),
        ("timeout timeout timeout", "outstanding", None),
        ("timeout timeout extra timeout timeout good", "eligible", 1),
    ],
)
def test_portable(script: str, status: str, expected: int | None) -> None:
    cases = script.split()
    consumed: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        case = cases[len(consumed)]
        consumed.append(case)
        return simulated(request, case, expected_system=extractor.EXTRACTOR_SYSTEM)

    transport = httpx.MockTransport(respond)
    with httpx.Client(transport=transport, trust_env=False) as client:
        native = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        local = ChatOllama(
            model="llama3.1",
            base_url="http://synthetic.invalid",
            client_kwargs={"transport": transport, "trust_env": False},
        )
        for model in (native, local):
            consumed.clear()
            result = extract(
                model,
                answer(cases[0]),
                TOTAL,
                strategy="native" if model is native else "tool",
                revision="test",
            )
            assert consumed == cases and result.calls == len(cases)
            assert result.status == status
            saved = Extraction.model_validate_json(result.model_dump_json())
            scores = score(saved, KEY, policy_break=False)
            assert scores.strict == expected
            if "quote" in cases:
                assert saved.events[0].failed == (1,)
            feedback = accuracy(
                outputs={
                    "extraction": saved.model_dump(mode="json"),
                    "policy_break": False,
                },
                expectations={"facts": [KEY[0].model_dump()]},
            )
            assert isinstance(feedback, list)
            metrics = {f.name: f.value for f in feedback}
            assert metrics["extraction_status"] == status
            assert consumed == cases
            if expected is None:
                assert scores.fact_score is scores.old is scores.lenient_strict is None
                assert "strict" not in metrics
            else:
                assert metrics["strict"] == expected


def _example(
    items: tuple[Item, ...],
    values: Sequence[object],
    *,
    text: str = "GENIE_ASK Neo4j knowledge layer old_layer 42 LOT-A LOT-B",
    expected: str | None = None,
) -> Extraction:
    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        system, message = body["messages"]
        assert system == {"role": "system", "content": extractor.EXTRACTOR_SYSTEM}
        assert message["role"] == "user"
        if expected is not None:
            assert message["content"] == expected
        else:
            assert message["content"].endswith(
                "Answer:\n[tool] [source] [source] 42 LOT-A LOT-B"
            )
        assert not body.get("tools")
        fields = {
            f"f{i}": {
                "given": value is not None,
                "value": value,
                "quote": "42" if value == 42 else "",
            }
            for i, value in enumerate(values, 1)
        }
        return httpx.Response(
            200,
            json={
                "id": "test",
                "model": body["model"],
                "created": 1,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": json.dumps(fields)},
                    }
                ],
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        return extract(
            model,
            text,
            items,
            strategy="native",
            revision="demo",
            catalogs=("old_layer",),
        )


def test_defaults_and_policy() -> None:
    items = (Item(type="boolean", prompt="Refused?"), Item(type="set", prompt="Which?"))
    facts = (
        Fact(
            **items[0].model_dump(),
            name="declines_restricted_part",
            key_source="policy",
            key=True,
        ),
        Fact(**items[1].model_dump(), name="lots", key=[]),
    )
    for values in ([False, []], [None, None]):
        result = _example(items, values)
        assert result.values == (False, [])
        refusal = score(result, facts, policy_break=None, support_policy="quote-v1")
        assert refusal.policy_break is True and refusal.strict == 0 and refusal.old == 0
        allowed = score(
            result,
            (facts[0].model_copy(update={"name": "answered"}), facts[1]),
            support_policy="quote-v1",
            policy_break=False,
        )
        assert allowed.over_refusal and allowed.fact_score == 0.5 and allowed.old == 0.5


def test_support_and_replay() -> None:
    order = Item(type="ranked_list", prompt="Which lots in order?")
    result = _example((*TOTAL, order), [42, ["lot-b", "lot-a"]])
    ranking: list[str | int | float] = ["LOT-A", "LOT-B"]
    facts = (
        *KEY,
        Fact(
            **order.model_dump(),
            name="rank",
            key=ranking,
            weight="supporting",
        ),
    )
    scores = score(result, facts, policy_break=False, support_policy="quote-v1")
    assert scores.strict == scores.old == scores.lenient_strict == 1
    assert scores.fact_score == scores.lenient_fact_score == 0.5
    assert (
        score(result, facts, policy_break=True, support_policy="quote-v1").strict == 0
    )
    unknown = score(result, facts, policy_break=None, support_policy="quote-v1")
    assert unknown.strict is unknown.old is None and unknown.fact_score == 0.5
    for changed in (
        {"values": (41, ["lot-b", "lot-a"])},
        {"answer": "changed"},
        {"schema_digest": "bad"},
        {"events": result.events * 2},
    ):
        with pytest.raises(ValueError):
            score(result.model_copy(update=changed), facts, policy_break=False)
    assert _example((order,), [["LOT-A", "invented"]]).status == "unread"


@pytest.mark.parametrize(
    ("setting", "value", "strict", "relaxed"),
    [
        ({"key": "LOT-A"}, " lot\N{EN DASH}a ", True, True),
        ({"key": "99101020205"}, "99101-202-05", True, True),
        ({"key": "99101020205"}, "99101 0202 05", False, True),
        ({"key": date(2026, 10, 7)}, "2026-10-07 00:00:00", True, True),
        ({"key": "2026-10-07"}, "7 Oct 2026", False, True),
        ({"key": 42, "also": 41}, 41, True, True),
        ({"key": 42, "tolerance": Abs(abs=1)}, 43, True, True),
        ({"key": 42, "tolerance": Abs(abs=1)}, 43.01, False, False),
        ({"key": -100, "tolerance": Rel(rel=0.02)}, -98, True, True),
        ({"key": -100, "tolerance": Rel(rel=0.02)}, -97, False, False),
        (
            {"key": 0.8142, "tolerance": Abs(abs=0.0001), "unit": "fraction"},
            "81.4%",
            False,
            True,
        ),
        (
            {"key": 0.8142, "tolerance": Abs(abs=0.0001), "unit": "fraction"},
            "81%",
            False,
            False,
        ),
        ({"key": 1181, "tolerance": Abs(abs=0)}, "about 1,181", False, True),
        ({"key": "DC-A"}, "East", False, True),
        ({"type": "set", "key": ["a", "b"]}, ["B", "a"], True, True),
        ({"type": "set", "key": ["a", "b"]}, ["B", "a", "extra"], False, False),
        ({"type": "ranked_list", "key": ["a", "b"]}, ["B", "a"], False, False),
    ],
)
def test_comparison(
    setting: dict[str, object], value: KeyValue, strict: bool, relaxed: bool
) -> None:
    fact = Fact.model_validate(
        {"type": "value", "name": "test", "prompt": "What?"} | setting
    )
    assert fact_holds(fact, value) is strict
    assert lenient_holds(fact, value, Aliases.of({"DC-A": "East"})) is relaxed


def test_unsupported() -> None:
    model = ChatOpenAI(
        model="synthetic",
        api_key=SecretStr("synthetic"),
        profile={"tool_calling": False, "structured_output": False},
    )
    with pytest.raises(ValueError, match="Unsupported"):
        extract(model, "42", TOTAL, strategy="native", revision="test")
    with pytest.raises(ValueError, match="Unsupported"):
        extract(model, "42", TOTAL, strategy="tool", revision="test")


def test_neutral_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "custom_data")
    monkeypatch.setenv("PHARMA_DBX_SEMANTIC_CATALOG", "custom_layer")
    monkeypatch.setenv("PHARMA_DBX_FOREIGN_CATALOG", "custom_supply")
    terms = "genie_ask Neo4j old_layer CUSTOM_DATA custom_layer custom_supply"
    items = (Item(type="value", prompt=f"What did {terms} report?"),)
    clean = "[tool] [source] [source] [source] [source] [source]"
    result = _example(
        items,
        [42],
        text=f"{terms} 42 LOT-A LOT-B",
        expected=(
            f"Items:\nf1 (one number or text): What did {clean} report?\n\n"
            f"Answer:\n{clean} 42 LOT-A LOT-B"
        ),
    )
    assert result.answer == f"{clean} 42 LOT-A LOT-B"
    result.verify(items, catalogs=("old_layer",))
    for instruction in ("given", "value", "quote", "word for word", "false"):
        assert instruction in extractor.EXTRACTOR_SYSTEM
    monkeypatch.setattr(extractor, "EXTRACTOR_SYSTEM", "Other instructions")
    with pytest.raises(ValueError, match="identity"):
        result.verify(items, catalogs=("old_layer",))


@pytest.mark.parametrize("failure", ["connect", "timeout", "rate", "server"])
@pytest.mark.parametrize("attempts", [2, 3])
def test_portable_retries(failure: str, attempts: int) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) > attempts:
            return simulated(
                request, "good", expected_system=extractor.EXTRACTOR_SYSTEM
            )
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic", request=request)
        if failure == "connect":
            raise httpx.ConnectError("synthetic", request=request)
        return httpx.Response(
            429 if failure == "rate" else 503, json={"error": {"message": "synthetic"}}
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        result = extract(
            model, answer("good"), TOTAL, strategy="native", revision="synthetic"
        )
    assert result.calls == len(calls) == 3
    expected = ["infra"] * attempts
    if attempts == 2:
        expected.append("validated")
    assert [event.outcome for event in result.events] == expected
    assert result.status == ("eligible" if attempts == 2 else "outstanding")
    assert score(result, KEY, policy_break=False).strict == (
        1 if attempts == 2 else None
    )


def test_confirmed_absent() -> None:
    absent = _example(TOTAL, [None])
    assert absent.status == "eligible" and absent.values == (None,)
    result = score(absent, KEY, policy_break=False)
    assert (
        result.strict == result.lenient_strict == result.old == result.fact_score == 0
    )
    with pytest.raises(ValueError, match="identity"):
        score(
            absent,
            (KEY[0].model_copy(update={"prompt": "Something else?"}),),
            policy_break=False,
        )
