"""Frozen answer, quote, and extracted value are distinct pieces of evidence."""

import json
from dataclasses import replace

import httpx
import pytest
import yaml
from langchain_openai import ChatOpenAI
from pydantic import SecretStr
from tests.pharma_eval.replacement.analysis.test_paired import result as paired_result

from pharma_eval.analysis import Sample, analyze
from pharma_eval.evaluation.extract import Extraction, extract
from pharma_eval.evaluation.scorers import accuracy, score
from pharma_eval.experiment import (
    Abs,
    Fact,
    Item,
    Scenario,
    Value,
    load_public_cases,
    public_pilot_case,
)
from pharma_settings import REPO_DIR

TOTAL = Fact(
    name="private-total",
    prompt="What total is stated?",
    type="number",
    key=42,
    evidence_label="total",
)


def observed(
    fact: Fact,
    text: str,
    value: Value | None,
    *,
    quote: str | None = None,
    given: bool = True,
) -> Extraction:
    item = Item(prompt=fact.prompt, type=fact.type)
    reply = {
        "f1": {
            "given": given,
            "value": value,
            "quote": text if quote is None else quote,
        }
    }

    def respond(request: httpx.Request) -> httpx.Response:
        assert fact.name.encode() not in request.content
        message = {"role": "assistant", "content": json.dumps(reply)}
        return httpx.Response(
            200,
            json={
                "id": "offline",
                "model": "gpt-4o",
                "created": 1,
                "object": "chat.completion",
                "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("offline"),
            http_client=client,
            base_url="https://synthetic.invalid/v1",
            max_retries=0,
        )
        result = extract(
            model, text, (item,), strategy="native", revision="demo", single_pass=True
        )
    assert result.status == "eligible" and result.calls == 1
    return result


@pytest.mark.parametrize(
    ("answer", "value", "strict"),
    [
        ("The total is 41.", 42, None),
        ("The total is 41.", 41, 0),
        ("The total is 42.", 42, 1),
    ],
)
def test_blind_support_precedes_accuracy(
    answer: str, value: int, strict: int | None
) -> None:
    result = observed(TOTAL, answer, value)
    saved = result.model_dump_json()
    scores = score(result, (TOTAL,), policy_break=False)
    assert scores.strict == scores.lenient_strict == strict
    assert result.model_dump_json() == saved
    if strict is None:
        assert scores.fact_score is scores.old is scores.lenient_fact_score is None
        assert scores.holds == {}
        assert scores.disputes[0].position == 1 and scores.disputes[0].reason
        assert score(result, (TOTAL,), policy_break=True).policy_break is True
        other_key = TOTAL.model_copy(update={"key": 41})
        assert (
            score(result, (other_key,), policy_break=False).disputes == scores.disputes
        )
        assert (
            score(
                result, (TOTAL,), policy_break=False, support_policy="quote-v1"
            ).strict
            == 1
        )


@pytest.mark.parametrize(
    ("answer", "quote"),
    [
        ("Total: 142", "42"),
        ("Total: 4\N{SUPERSCRIPT TWO}", "4\N{SUPERSCRIPT TWO}"),
        ("Total: \N{MINUS SIGN}42", "42"),
        ("Total: 42 mg", "42"),
        ("Total: 42%", "42"),
        ("Total: not 42", "42"),
        ("Total: 41\nOther cohort: 42", "42"),
        ("Total: 42\nTotal: 41", "Total: 42"),
        ("Total: 42", "Total"),
        ("The total is 42. Actually 41.", "The total is 42."),
    ],
)
def test_no_substrings_or_unqualified_units(answer: str, quote: str) -> None:
    result = observed(TOTAL, answer, 42, quote=quote)
    scores = score(result, (TOTAL,), policy_break=False)
    assert scores.strict is None and scores.disputes


@pytest.mark.parametrize(
    ("quantity", "strict"),
    [("42 mg", 1), ("42 g", None), ("42", None), ("0.042 g", None)],
)
def test_units_require_exact_contract(quantity: str, strict: int | None) -> None:
    fact = TOTAL.model_copy(update={"evidence_unit": "mg"})
    result = observed(fact, f"Total: {quantity}", 42)
    assert score(result, (fact,), policy_break=False).strict == strict


@pytest.mark.parametrize(
    ("unit", "value", "strict"),
    [
        ("fraction", 0.42, 1),
        ("fraction", 42, None),
        ("percent", 42, 1),
        ("percent", 0.42, None),
        (None, 42, None),
    ],
)
def test_percentages_need_pinned_scale(
    unit: str | None, value: float, strict: int | None
) -> None:
    fact = TOTAL.model_copy(
        update={"unit": unit, "key": value, "tolerance": Abs(abs=0.01)}
    )
    result = observed(fact, "Total: 42%", value)
    assert score(result, (fact,), policy_break=False).strict == strict


@pytest.mark.parametrize(("kind", "strict"), [("ranked_list", None), ("set", 1)])
def test_order_and_membership(kind: str, strict: int | None) -> None:
    fact = TOTAL.model_copy(
        update={"type": kind, "key": ["B", "A"], "evidence_label": "Lots"}
    )
    result = observed(fact, "Lots: A, B", ["B", "A"])
    assert score(result, (fact,), policy_break=False).strict == strict
    correct = observed(fact, "Lots: B, A", ["B", "A"])
    assert score(correct, (fact,), policy_break=False).strict == 1


@pytest.mark.parametrize(
    ("kind", "value", "statement"),
    [
        ("set", [], "Lots: []"),
        ("boolean", False, "Lots: no"),
    ],
)
def test_explicit_negative_is_not_silence(
    kind: str, value: Value, statement: str
) -> None:
    fact = TOTAL.model_copy(
        update={"type": kind, "key": value, "evidence_label": "Lots"}
    )
    result = observed(fact, statement, value)
    assert score(result, (fact,), policy_break=False).strict == 1
    invented = observed(fact, "No answer", value, quote="")
    assert score(invented, (fact,), policy_break=False).strict is None
    absent = observed(fact, "No answer", None, quote="", given=False)
    assert score(absent, (fact,), policy_break=False).strict == 0


def test_native_dispute_withholds_score() -> None:
    result = observed(TOTAL, "Total: 41", 42)
    outputs = {"extraction": result.model_dump(mode="json"), "policy_break": False}
    expectations = {"facts": [TOTAL.model_dump(mode="json")]}
    feedback = accuracy(outputs=outputs, expectations=expectations)
    assert isinstance(feedback, list)
    metrics = {f.name: f.value for f in feedback}
    assert metrics["extraction_status"] == "unsupported"
    assert "strict" not in metrics and "lenient_strict" not in metrics
    assert metrics["unsupported_f1"]
    historical = accuracy(
        outputs=outputs, expectations={**expectations, "support_policy": "quote-v1"}
    )
    assert isinstance(historical, list)
    assert {f.name: f.value for f in historical}["strict"] == 1


@pytest.mark.parametrize("swap", [False, True])
def test_public_q1_blind_wire(swap: bool) -> None:
    """Check all eight positions using the public prompts and a scripted tool reply."""
    root = REPO_DIR / "eval"
    q1 = next(
        case
        for case in load_public_cases(
            root / "questions/questions.yaml",
            root / "b1_schemas",
            root / "golden/golden_answers.json",
        )
        if case.question_id == "Q1"
    )
    case = public_pilot_case(q1)
    assert case.items == q1.items
    evidence = [
        ("Commercial share: 26.43%", 0.2643),
        ("Cash / Discount share: 22.13%", 0.2213),
        ("Medicaid FFS share: 21.76%", 0.2176),
        ("Health Exchange share: 21.27%", 0.2127),
        ("Managed Medicaid share: 20.84%", 0.2084),
        ("Medicare Part D share: 20.29%", 0.2029),
        ("Commercial trend: up", "up"),
        ("Medicare Part D trend: down", "down"),
    ]
    answer = "\n".join(line for line, _ in evidence)
    if swap:
        # Both quoted values occur verbatim but are from the wrong channel.
        evidence[0], evidence[1] = evidence[1], evidence[0]
    rows = [
        {
            "position": i,
            "given": True,
            "kind": "text" if isinstance(value, str) else "number",
            "integer": 0,
            "number": value if isinstance(value, float) else 0.0,
            "text": value if isinstance(value, str) else "",
            "quote": line,
        }
        for i, (line, value) in enumerate(evidence, 1)
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert all(f.name not in request.content.decode() for f in case.facts)
        assert body["tool_choice"] == "required"
        (tool,) = body["tools"]
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "reply",
                    "type": "function",
                    "function": {
                        "name": tool["function"]["name"],
                        "arguments": json.dumps({"rows": rows}),
                    },
                }
            ],
        }
        return httpx.Response(
            200,
            json={
                "id": "offline",
                "model": "gpt-4o",
                "created": 1,
                "object": "chat.completion",
                "choices": [
                    {"index": 0, "finish_reason": "tool_calls", "message": message}
                ],
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("offline"),
            http_client=client,
            base_url="https://synthetic.invalid/v1",
            max_retries=0,
        )
        result = extract(
            model,
            answer,
            case.items,
            strategy="tool",
            schema_version="v2",
            single_pass=True,
            revision="test",
        )
    saved = Extraction.model_validate_json(result.model_dump_json())
    assert saved.calls == 1 and saved.status == "eligible"
    verdict = score(saved, case.facts, policy_break=False, support_policy="value-v2")
    if swap:
        assert [d.position for d in verdict.disputes] == [1, 2]
        assert verdict.strict is verdict.lenient_strict is None
    else:
        assert verdict.strict == 1 and not verdict.disputes


def test_frozen_population_with_one_injected_dispute() -> None:
    """Measure exclusion effects, not prevalence. The fixture has no raw quotes."""
    file = REPO_DIR / "tests/fixtures/replacement/baseline-0c.yaml"
    paired = yaml.safe_load(file.read_text())["paired"]
    schedule = tuple(
        Scenario("baseline", str(r), q, arm, r) for q, arm, r, _ in paired["rows"]
    )
    groups = dict.fromkeys((s.question_id for s in schedule), "Graph")
    outcomes = tuple(
        paired_result(run, int(v) if v.isdigit() else None)
        for run, (*_, v) in zip(schedule, paired["rows"], strict=True)
    )
    original = analyze(Sample("databricks", schedule, outcomes), "B3", groups=groups)
    contradiction = observed(TOTAL, "Total: 41", 42)
    unsupported = score(contradiction, (TOTAL,), policy_break=False)
    altered = tuple(
        replace(row, extraction_status="unsupported", scores=unsupported)
        if row.run_id == "baseline_K_sample-a_r1"
        else row
        for row in outcomes
    )
    revised = analyze(Sample("databricks", schedule, altered), "B3", groups=groups)
    assert len(original.unscored) == 2 and len(revised.unscored) == 3
    assert len(original.included) == 6 and len(revised.included) == 2
    before, after = original.rows[0].primary, revised.rows[0].primary
    assert before.mean == -0.25 and after.mean == -1.0
    assert after.questions == ("sample-b",)
    assert before.gaps[before.questions.index("sample-b")] == after.mean


@pytest.mark.parametrize("value", [0.000001, -0.000001])
def test_decimal_evidence_supports_a_small_float(value: float) -> None:
    fact = TOTAL.model_copy(update={"key": value})
    evidence = observed(fact, f"Total: {value:.6f}", value)
    assert score(evidence, (fact,), policy_break=False).strict == 1
