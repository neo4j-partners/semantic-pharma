from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.fakes import FAKE_USAGE, text_response
from pharma_eval.agent.llm import LLMError, LLMRequestError, LLMResponse
from pharma_eval.records import Arm
from pharma_eval.scoring.answer_schema import AnswerSchema, KeyValue
from pharma_eval.scoring.extract import (
    EXTRACTOR_TAGS,
    Extraction,
    ExtractionError,
    Extractor,
    Scrubber,
)
from pharma_eval.warehouse.config import ConfigError
from pharma_settings.resources import ResourceNames

ANSWER = "Plant Zeta shipped 4,217 units.\nThe   top lots were Q-ALPHA then Q-BETA."
SCRUBBER = Scrubber(tools=("genie_ask",), terms=())


@dataclass
class _LLM:
    steps: list[str | Exception]
    requests: list[dict[str, Any]] = field(default_factory=list)
    model: str = "claude-opus-5-5"

    def create(self, **request: object) -> LLMResponse:
        self.requests.append(request)
        step = self.steps[len(self.requests) - 1]
        if isinstance(step, Exception):
            raise step
        return text_response(step)


def _fact(
    name: str, kind: str, key: KeyValue, prompt: str = "Which?", **more: object
) -> dict[str, object]:
    fact = {"name": name, "type": kind, "tolerance": "exact", "key": key}
    return fact | {"weight": "main", "key_source": "sql", "prompt": prompt} | more


def _extract(llm: _LLM, *facts: dict[str, object], answer: str = ANSWER) -> Extraction:
    data = {"answer_schema": facts, "forbidden_tables": []}
    schema = AnswerSchema.model_validate(data)
    return Extractor(llm, SCRUBBER).extract(answer, schema)


def _reply(*items: tuple[bool, object, str]) -> str:
    keys = ("given", "value", "quote")
    rows = {f"f{i}": dict(zip(keys, it, strict=True)) for i, it in enumerate(items, 1)}
    return json.dumps(rows)


@pytest.mark.parametrize(
    ("env", "recorded", "text", "scrubbed"),
    [
        ("", None, "genie_ask, run_sql, Neo4j", "[tool], run_sql, [source]"),
        ("renamed_layer", None, "renamed_layer.metrics", "[source].metrics"),
        ("", "old_layer", "old_layer.x pharma_semantic.y", "[source].x [source].y"),
    ],
    ids=["scrub.yaml", "renamed only in env", "recorded with the answer"],
)
def test_scrubber_hides_arm_identity(  # noqa: PLR0913, PLR0917
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: str,
    recorded: str | None,
    text: str,
    scrubbed: str,
) -> None:
    """An empty env value keeps the default catalog."""
    monkeypatch.setenv("PHARMA_DBX_SEMANTIC_CATALOG", env)
    scrubber = Scrubber.load(root / "eval/grader/scrub.yaml")
    if recorded is not None:
        scrubber = scrubber.for_resources(ResourceNames(semantic_catalog=recorded))
    assert scrubber.scrub(text) == scrubbed


@pytest.mark.parametrize("arm", list(Arm))
def test_scrub_yaml_lists_every_arm_tool(root: Path, arm: Arm) -> None:
    tools = load_arms_config(root / "eval/config/arms.yaml")[arm].tools
    scrubbed = Scrubber.load(root / "eval/grader/scrub.yaml").tools
    assert [t.name for t in tools if t.name not in scrubbed] == []


@pytest.mark.parametrize(
    "text",
    [
        "tools: [genie_ask]\n",
        "tools: [genie_ask]\nterm: [Neo4j]\n",
        "",
        "terms: x\n",
        "tools: [genie_ask]\nterms: [Neo4j]\nterm: [Aura]\n",
        "tools: [genie_ask\nterms: [Neo4j]\n",
    ],
    ids=[
        "no terms",
        "misspelled key",
        "empty file",
        "not a list",
        "extra key",
        "bad yaml",
    ],
)
def test_a_scrub_file_that_would_scrub_less_is_refused(
    tmp_path: Path, text: str
) -> None:
    """A missing or misspelled key used to read as an empty list, so the extractor
    saw that list's names."""
    path = tmp_path / "scrub.yaml"
    path.write_text("tools: [genie_ask]\nterms: [Neo4j]\n", encoding="utf-8")
    assert Scrubber.load(path).scrub("genie_ask on Neo4j") == "[tool] on [source]"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=r"scrub\.yaml"):
        Scrubber.load(path)


ZZ_UNITS: dict[str, Any] = {"tolerance": {"rel": 0.137}, "sql": "queries/zz_marker.sql"}
HELD = {"prompt": "Which lots were held?", "weight": "supporting", "key_source": "spec"}
LATE = {"prompt": "Was the order late?", "key_source": "policy"}
LOTS = [_fact("lot_set", "set", ["LOT-ZZ1", "LOT-ZZ2"], **HELD)]
LOTS += [_fact("top_lots", "ranked_list", ["LOT-ZZ3"], "Which lots lead, in order?")]
LOTS += [_fact("is_late", "boolean", True, policy_cite="POLICY-ZZ-9", **LATE)]
BLIND = [[_fact("units_shipped", "value", 4217, "How many units shipped?", **ZZ_UNITS)]]
BLIND += [LOTS]
UNITS, PLANT = _fact("units", "value", 4217), _fact("plant", "value", "Plant Zeta")


@pytest.mark.parametrize("facts", BLIND)
def test_one_blind_call_gives_each_fact_by_position(
    facts: list[dict[str, Any]],
) -> None:
    llm = _LLM([_reply(*[(False, None, "")] * len(facts))])
    _extract(llm, *facts, answer="Sent by genie_ask: no figures.")
    [request] = llm.requests
    assert request["tags"] == EXTRACTOR_TAGS == {"role": "extractor"}
    assert request["output_format"]["type"] == "json_schema"
    positions = {f"f{i}" for i in range(1, len(facts) + 1)}
    assert set(request["output_format"]["schema"]["properties"]) == positions
    sent = json.dumps(request, default=str)
    assert "[tool]" in sent and "genie_ask" not in sent
    for fact in facts:
        assert fact["prompt"] in sent
        key, tolerance = fact["key"], fact["tolerance"]
        hidden = [fact["name"], fact["weight"], fact["key_source"]]
        hidden += [str(k) for k in (key if isinstance(key, list) else [key])]
        if isinstance(tolerance, dict):
            hidden += [str(v) for v in tolerance.values()]
        hidden += [str(fact[f]) for f in ("sql", "policy_cite") if f in fact]
        for text in hidden:
            assert text == "True" or text not in sent, text


def test_a_typed_reply_maps_positions_back_to_names() -> None:
    reply = _reply((True, 4217, "4,217 units"), (True, "Plant Zeta", "Plant Zeta"))
    extraction = _extract(_LLM([reply]), UNITS, PLANT)
    values: dict[str, int | str] = {"units": 4217, "plant": "Plant Zeta"}
    assert extraction == Extraction(values, failed=(), calls=1, usage=FAKE_USAGE)


DEFAULTS: list[tuple[str, KeyValue, KeyValue | None]] = [("value", 4217, None)]
DEFAULTS += [("ranked_list", ["Q-ALPHA"], None), ("boolean", True, False)]
DEFAULTS += [("set", ["Q-ALPHA"], [])]


@pytest.mark.parametrize(("kind", "key", "default"), DEFAULTS)
def test_a_fact_not_given_takes_its_type_default(
    kind: str, key: KeyValue, default: KeyValue | None
) -> None:
    got = _extract(_LLM([_reply((False, key, "Q-ALPHA"))]), _fact("x", kind, key))
    assert (got.values, got.failed, got.calls) == ({"x": default}, (), 1)


ZETA = "value", "Plant Zeta"
QUOTES: list[tuple[str, KeyValue, str, bool]] = [(*ZETA, "Plant Zeta shipped", True)]
QUOTES += [(*ZETA, "Plant Zeta sent", False), (*ZETA, "plant zeta shipped", False)]
QUOTES += [("ranked_list", ["Q-ALPHA", "Q-BETA"], "units. The top lots", True)]
QUOTES += [(*ZETA, "", False), ("boolean", False, "", True), ("set", [], "", True)]
QUOTES += [("ranked_list", [], "", False), ("set", [4217, "Q-BETA"], "4,217", True)]
# A text list passes when each member, folded, is on any line of the answer.
QUOTES += [("set", ["Q-BETA", "Q\N{EN DASH}ALPHA"], "Q-BETA, Q-ALPHA", True)]
QUOTES += [("ranked_list", ["Plant Zeta", "Q-ALPHA"], "Zeta; Q-ALPHA", True)]
QUOTES += [("ranked_list", ["Q-ALPHA", "Q-GAMMA"], "Q-ALPHA", False)]
QUOTES += [("set", ["plant zeta", "q-alpha"], "", True)]


@pytest.mark.parametrize(("kind", "value", "quote", "holds"), QUOTES)
def test_each_given_value_needs_its_quote_word_for_word(
    kind: str, value: KeyValue, quote: str, holds: bool
) -> None:
    llm = _LLM([_reply((True, value, quote))] * 2)
    extraction = _extract(llm, _fact("x", kind, value))
    assert extraction.values == {"x": value if holds else None}
    assert extraction.failed == (() if holds else ("x",))
    assert len(llm.requests) == extraction.calls == (1 if holds else 2)


GOOD = _reply((True, 4217, "4,217"))
OUTAGE = LLMError("APIConnectionError: connection reset")


@pytest.mark.parametrize(
    ("steps", "error", "calls"),
    [
        ([OUTAGE, GOOD], None, 2),
        ([OUTAGE, OUTAGE, GOOD], None, 3),
        ([OUTAGE, OUTAGE, OUTAGE, GOOD], ExtractionError, 3),
        ([LLMRequestError("PermissionDeniedError: 403"), GOOD], LLMRequestError, 1),
    ],
)
def test_an_infra_error_is_retried_twice_then_left_unscored(
    steps: list[str | Exception], error: type[Exception] | None, calls: int
) -> None:
    llm = _LLM(steps)
    if error is None:
        extraction = _extract(llm, UNITS)
        assert (extraction.values, extraction.calls) == ({"units": 4217}, calls)
        assert extraction.usage == FAKE_USAGE
    else:
        with pytest.raises(error, match=r"unscored|403"):
            _extract(llm, UNITS)
    assert len(llm.requests) == calls


BOTH = _reply((True, 4217, "4,217"), (True, "Plant Zeta", "Plant Zeta"))
OFF = _reply((True, 4217, "4,217"), (True, "Plant Zeta", "Plant Eta"))
UNFIT = json.dumps({"f1": {"given": "yes", "value": 4217, "quote": "4,217"}})
BOTH_VALUES = {"units": 4217, "plant": "Plant Zeta"}


@pytest.mark.parametrize(
    ("steps", "values", "failed", "calls"),
    [
        ([OFF, BOTH], BOTH_VALUES, (), 2),
        ([OFF, OFF], {"units": 4217, "plant": None}, ("plant",), 2),
        (["not json", BOTH], BOTH_VALUES, (), 2),
        (["not json", UNFIT], {"units": None, "plant": None}, ("units", "plant"), 2),
        ([OFF, OUTAGE, BOTH], BOTH_VALUES, (), 3),
    ],
)
def test_a_bad_quote_or_reply_runs_the_extraction_once_more(
    steps: list[str | Exception],
    values: dict[str, KeyValue | None],
    failed: tuple[str, ...],
    calls: int,
) -> None:
    extraction = _extract(llm := _LLM(steps), UNITS, PLANT)
    assert (extraction.values, extraction.failed) == (values, failed)
    assert len(llm.requests) == extraction.calls == calls
    replies = sum(not isinstance(s, Exception) for s in steps)
    assert extraction.usage.input_tokens == replies * FAKE_USAGE.input_tokens
