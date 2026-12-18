from dataclasses import replace
from pathlib import Path

import pytest

from pharma_eval.agent.config import Prices, load_harness_config
from pharma_eval.agent.cost import Usage, call_cost
from pharma_eval.agent.fakes import ScriptedLLM, text_response, tool_response, tool_use
from pharma_eval.agent.registry import ToolRegistry
from pharma_eval.agent.runner import Runner, RunSpec
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import load_principals

CONFIG = Path(__file__).resolve().parents[2] / "eval/config"
HAIKU = load_harness_config(CONFIG / "haiku/harness.yaml")
SONNET = load_harness_config(CONFIG / "sonnet/harness.yaml")
SPLIT = (60_000, 30_000)  # cache read and cache write tokens of the prompt


def test_only_the_haiku_file_has_a_long_card() -> None:
    assert HAIKU.prices == Prices(0.1, 0.5, 0.01, 0.125, Prices(0.5, 2.5, 0.05, 0.625))
    opus = load_harness_config(CONFIG / "harness.yaml")
    assert (opus.prices.long_context, SONNET.prices.long_context) == (None, None)


def test_the_gateway_bills_opus_above_the_list_price() -> None:
    """Only the Opus file names the multiplier the caps use. Sonnet and Haiku read
    1.0 until their own billed multiplier is measured."""
    opus = load_harness_config(CONFIG / "harness.yaml")
    assert (opus.billed_multiplier, SONNET.billed_multiplier) == (1.651, 1.0)
    assert HAIKU.billed_multiplier == 1.0


@pytest.mark.parametrize("value", ["0", "-1.5", "nan", "inf", "many"])
def test_a_bad_billed_multiplier_is_a_config_error(tmp_path: Path, value: str) -> None:
    path = tmp_path / "harness.yaml"
    path.write_text(f"billed_multiplier: {value}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="billed_multiplier"):
        load_harness_config(path)


@pytest.mark.parametrize(
    ("usage", "prices", "want"),
    [
        (Usage(99_999, 1000), HAIKU.prices, 0.0105),
        (Usage(100_000, 1000), HAIKU.prices, 0.0105),
        (Usage(100_001, 1000), HAIKU.prices, 0.0525005),
        (Usage(9_999, 1000, *SPLIT), HAIKU.prices, 0.0058499),
        (Usage(10_000, 1000, *SPLIT), HAIKU.prices, 0.00585),
        (Usage(10_001, 1000, *SPLIT), HAIKU.prices, 0.0292505),
        (Usage(100_001, 1000), SONNET.prices, 0.210002),
    ],
)
def test_one_call_on_its_card(usage: Usage, prices: Prices, want: float) -> None:
    assert call_cost(usage, prices) == pytest.approx(want, abs=1e-6)


@pytest.mark.parametrize(
    ("inputs", "want"),
    [([120_000, 50_000], 0.065), ([60_000, 60_000], 0.012)],
    ids=["one call above the line", "only the sum above the line"],
)
def test_a_run_sums_its_calls(tmp_path: Path, inputs: list[int], want: float) -> None:
    a, b = (replace(tool_response(tool_use("x", {})), usage=Usage(n)) for n in inputs)
    llm = ScriptedLLM([a, replace(text_response(""), usage=b.usage), a, b])
    who = load_principals(CONFIG / "principals.yaml")
    arm = {Arm.WAREHOUSE: "warehouse"}, {Arm.WAREHOUSE: ToolRegistry()}
    runner = Runner(tmp_path, HAIKU, *arm, who, llm, "2026-10-01")
    qs = load_questions(CONFIG.parent / "questions/questions.yaml")
    runs = [RunSpec("B1", Arm.WAREHOUSE, qs.by_id(q), 1) for q in ("Q1", "Q2")]
    ends = [(r.infra_error is None, r.cost_usd) for r in map(runner.run_one, runs)]
    assert ends == [(True, want), (False, want)]
    assert round(call_cost(Usage(sum(inputs)), HAIKU.prices), 4) != want
