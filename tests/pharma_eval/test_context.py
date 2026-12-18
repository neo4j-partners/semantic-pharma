from __future__ import annotations

import json
import shutil
from collections import Counter
from dataclasses import astuple, replace
from pathlib import Path

import pytest

from pharma_eval.records import Arm, read_runs
from pharma_eval.scoring import context, report, scoring_files
from pharma_eval.scoring.context import RunContext, RunCost, TokenUsage
from pharma_eval.scoring.scores import UNREAD_VERDICT
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse_names import COMMITTED_DATABASE as DB
from pharma_semantic.shared.tool_contract import UC_DESCRIBE_TOOLS, Platform

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/scoring/context"
W, D, N, W2 = "t_W_QX1_r1", "t_D_QX1_r1", "t_N_QX1_r1", "t_W_QX1_r2"
W_END = TokenUsage(input=1700, output=6000, cache_read=44000, cache_write=25600)
D_END = TokenUsage(input=2400, output=4000, cache_read=66000, cache_write=38000)
D_CHARS = {"genie_ask": 1500, "describe_table": 700, "run_sql": 2500}
FAILED = ((2, "run_sql"),)  # (step, tool) of the one failed call in W and in D
CONTEXTS = {W: RunContext(W, 25800, {"run_sql": 2000}, W_END, FAILED)}
CONTEXTS[D] = RunContext(D, 39100, D_CHARS, D_END, FAILED)
FOUR = "'output': 0, 'cache_read': 0, 'cache_write': 0"
BAD = [{"input": 1}, "[1, 2]", "{'input': ", "{'input': 'x', " + FOUR + "}", 5, None]
BAD += ["{'input': 1.5, " + FOUR + "}", "{[1]: 2}"]
ROWS = [
    {"run_id": i, "agent": i[2], "question": "QX1", "replicate": i[-1], "strict": s}
    for i, s in ((W, "1"), (W2, "0"), (D, "1"), (N, "1"))
]
PER_ARM = [
    "| W | 2 | 25800.000 | 0.000 | 2000.000 | 0.128 | 0.009 | 0.120 | 0.264 |",
    "| D | 1 | 39100.000 | 2200.000 | 2500.000 | 0.095 | 0.007 | 0.040 | 0.146 |",
    "| N | 1 | 13000.000 | 0.000 | 0.000 | 0.050 | 0.000 | 0.100 | 0.162 |",
]


def _read(run_id: str, d: Path = FIXTURES) -> RunContext:
    return context.read_context(d / f"raw/{run_id}.jsonl", run_id)


@pytest.mark.parametrize("bad", BAD, ids=str)
def test_read_context(tmp_path: Path, bad: object) -> None:
    """The dict log and the repr log read to their RunContext. Other usage raises."""
    assert {i: _read(i) for i in CONTEXTS} == CONTEXTS
    (tmp_path / "raw").mkdir()
    end = {"type": "end", "usage": bad}
    (tmp_path / "raw/t_X_QX1_r1.jsonl").write_text(json.dumps(end) + "\n")
    with pytest.raises(ConfigError, match="run t_X_QX1_r1 has a bad usage"):
        _read("t_X_QX1_r1", tmp_path)


@pytest.mark.parametrize(
    ("run_id", "peak", "meta", "data"),
    [(N, 13000, 0, 0), (W, 25800, 0, 2000), (D, 39100, 2200, 2500)],
    ids=["no tools", "only run_sql", "both kinds"],
)
def test_peak_context_and_chars(run_id: str, peak: int, meta: int, data: int) -> None:
    c = _read(run_id)
    assert (c.peak_context, c.metadata_chars, c.data_chars) == (peak, meta, data)


def test_cost_uses_the_runs_own_model_price(root: Path) -> None:
    """The Sonnet run's record priced it at Opus rates. Its cost is at Sonnet's."""
    prices = context.price_tables(root / "eval/config")
    got = context.run_cost(_read(D).usage, "claude-sonnet-5-5", prices)
    m = 1_000_000
    want = RunCost(2400 * 2.0 / m, 38000 * 2.5 / m, 66000 * 0.1 / m, 4000 * 10.0 / m)
    assert astuple(got) == pytest.approx(astuple(want))
    assert got.total == pytest.approx(0.1464)
    record = next(r for r in scoring_files.runs(FIXTURES) if r.run_id == D)
    assert record.cost_usd == 0.2928  # 2400 * 4 + 4000 * 20 + 66000 * 0.2 + 38000 * 5
    with pytest.raises(ConfigError, match="model claude-x has no price table"):
        context.run_cost(_read(D).usage, "claude-x", prices)


def test_a_long_tier_prices_each_model_event_on_its_card(root: Path) -> None:
    c, prices = _read("t_H_QX1_r1"), context.price_tables(root / "eval/config")
    got = context.run_cost(c.usage, "claude-haiku-5-5", prices, c.calls)
    assert astuple(got) == pytest.approx((0.0027, 0.006875, 0.0053, 0.003))
    got = context.run_cost(c.usage, "claude-sonnet-5-5", prices, c.calls[:1])
    assert astuple(got) == pytest.approx((0.014, 0.0375, 0.017, 0.02))
    with pytest.raises(ConfigError, match="has a long tier but no model events"):
        context.run_cost(c.usage, "claude-haiku-5-5", prices)


@pytest.mark.parametrize(
    ("arm", "per_1k", "per_dollar"),
    [
        ("W", 0.5 / 77.3, 0.5 / 0.2636),
        ("D", 1 / 110.4, 1 / 0.1464),
        ("N", 1 / 18.0, 1 / 0.162),
    ],
)
def test_accuracy_per_tokens_and_dollar(
    root: Path, arm: str, per_1k: float, per_dollar: float
) -> None:
    """Mean strict over mean billed tokens / 1000, and over mean cost. W has two runs
    of 77300 tokens at $0.2636 with strict 1 and 0."""
    prices = context.price_tables(root / "eval/config")
    text = "\n".join(report.table_25(FIXTURES, ROWS, prices))
    assert f"| {arm} | {per_1k:.4f} | {per_dollar:.4f} |" in text


@pytest.mark.parametrize(
    ("run_id", "want"),
    [(W, (1, 0, 0)), (D, (0, 1, 0)), (N, (0, 0, 0)), (W2, (0, 0, 1))],
    ids=["platform SQL error", "guard refusal", "neither", "second attempt"],
)
def test_wasted_work(run_id: str, want: tuple[int, int, int]) -> None:
    """Failed agent SQL, failed calls with no statement at their step and tool, and
    the attempts after the first."""
    record = next(r for r in scoring_files.runs(FIXTURES) if r.run_id == run_id)
    tried = Counter(r.run_id for r in read_runs(FIXTURES / "runs.jsonl"))[run_id]
    assert astuple(context.waste(record, _read(run_id), tried)) == want


@pytest.mark.parametrize(
    "want",
    ["| D | 1 | 0.050 |", "| W | 0 | not measured |"],
    ids=["compute_usd set", "all None"],
)
def test_platform_cost(root: Path, want: str) -> None:
    """Per arm, the runs with compute_usd and their mean, then the unmeasured line."""
    prices = context.price_tables(root / "eval/config")
    lines = report.table_25(FIXTURES, ROWS, prices)
    assert want in lines
    assert report.UNMEASURED in lines


TWO_PARTS: dict[str, object]
TWO_PARTS = {"input": {"object": "core.product", "table": "core.product"}}
NAMED = {"table": "core.product"}  # get_context's table, describe_table's resolved name
TWO_PARTS |= {"envelope": {"result": {"tables": [NAMED]} | NAMED}}
CONTEXT_TOOLS = ("get_context", "uc_describe", "describe_table")
BAD_NAMES = [TWO_PARTS | {"name": tool} for tool in CONTEXT_TOOLS]


@pytest.mark.parametrize(
    ("run_id", "want"),
    [(N, 2 / 4), (D, 1 / 3), (W, None), (W2, 0.0)],
    ids=["N reads some", "D metric view source", "W no describe_table", "reads none"],
)
def test_metadata_precision(tmp_path: Path, run_id: str, want: float | None) -> None:
    """The share of a run's casefolded context tables that its agent SQL read. A
    context name with fewer than three parts raises and names the run."""
    record = next(r for r in scoring_files.runs(FIXTURES) if r.run_id == run_id)
    assert context.precision(FIXTURES, record) == want
    (tmp_path / "transcripts").mkdir()
    bad = json.dumps({"tool_calls": BAD_NAMES})
    (tmp_path / record.transcript_path).write_text(bad)
    with pytest.raises(ConfigError, match=f"run {run_id} has a context table"):
        context.precision(tmp_path, record)


@pytest.mark.parametrize("tool", UC_DESCRIBE_TOOLS)
def test_d_precision_reads_both_p2_names(tmp_path: Path, tool: str) -> None:
    """arms-wire rule 11: D's context tables come from P2's 3.8 name and from the
    name B2 records hold. A two-part name raises only if the call is read."""
    record = next(r for r in scoring_files.runs(FIXTURES) if r.run_id == D)
    (tmp_path / "transcripts").mkdir()
    calls = json.dumps({"tool_calls": [TWO_PARTS | {"name": tool}]})
    (tmp_path / record.transcript_path).write_text(calls)
    with pytest.raises(ConfigError, match=f"run {D} has a context table"):
        context.precision(tmp_path, record)


GIVEN = ["pharma_demo.core.product", "core.product", "product", "`core`.`product`"]


@pytest.mark.parametrize("given", GIVEN)
def test_w_precision_reads_the_resolved_name(tmp_path: Path, given: str) -> None:
    runs = {r.run_id: r for r in scoring_files.runs(FIXTURES)}
    record = replace(runs[W], executed_sql=runs[N].executed_sql)
    result = {"result": {"table": "pharma_demo.core.product"}}
    call = {"name": "describe_table", "input": {"table": given}, "envelope": result}
    (tmp_path / "transcripts").mkdir()
    (tmp_path / record.transcript_path).write_text(json.dumps({"tool_calls": [call]}))
    assert context.precision(tmp_path, record) == 1.0


SHOWN = (
    ("pharma_demo.core.product", f"{DB}.CORE.PRODUCT"),
    ("pharma_semantic.metrics.paid_rate", f"{DB}.PHARMA_SEMANTIC.PAID_RATE"),
    (
        "pharma_semantic.tools.shortest_bom_path",
        f"{DB}.PHARMA_SEMANTIC.SHORTEST_BOM_PATH",
    ),
)
FROM = "SELECT * FROM {}"


def _describe(tool: str, given: str, shown: str, found: bool) -> dict[str, object]:
    result = {"object": shown, "found": found}
    envelope = {"result": result, "error": None}
    return {"name": tool, "input": {"object": given}, "envelope": envelope}


def test_s_precision_scores_as_d_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Step 8.4: arm S's context tables are the objects sf_describe_object found,
    under their logical names. A describe that found nothing is a miss in both arms."""
    monkeypatch.setenv("SNOWFLAKE_DATABASE", DB)
    runs = {r.run_id: r for r in scoring_files.runs(FIXTURES)}
    base = runs[D].executed_sql[0]
    calls = {
        Arm.DATABRICKS: [_describe("uc_describe", uc, uc, True) for uc, _ in SHOWN],
        Arm.SNOWFLAKE: [
            _describe("sf_describe_object", shown.lower(), shown, True)
            for _, shown in SHOWN
        ],
    }
    # Arm D counts the name it was given. S takes a name of any form, here two parts.
    for arm, tool, name in (
        (Arm.DATABRICKS, "uc_describe", "no.such.object"),
        (Arm.SNOWFLAKE, "sf_describe_object", "no.object"),
    ):
        calls[arm].append(_describe(tool, name, name, False))
    read = {
        Arm.DATABRICKS: (FROM.format(SHOWN[0][0]), Platform.DATABRICKS),
        Arm.SNOWFLAKE: (FROM.format(SHOWN[0][1]), Platform.SNOWFLAKE),
    }
    (tmp_path / "transcripts").mkdir()
    got = {}
    for arm, (sql, platform) in read.items():
        statement = replace(base, sql=sql, platform=platform, source="agent")
        record = replace(runs[D], arm=arm, executed_sql=[statement])
        transcript = json.dumps({"tool_calls": calls[arm]})
        (tmp_path / record.transcript_path).write_text(transcript)
        got[arm] = context.precision(tmp_path, record)
    want = got[Arm.DATABRICKS]
    assert want is not None
    assert 0 < want < 1
    assert got[Arm.SNOWFLAKE] == want


@pytest.mark.parametrize(
    ("given", "want"),
    [("product", 0.5), ("core.product", 0.5), (SHOWN[0][0], 1.0)],
    ids=["one part", "two parts", "three parts, counted as given"],
)
def test_d_describe_that_found_nothing_under_a_short_name_is_a_miss(
    tmp_path: Path, given: str, want: float
) -> None:
    """A name of fewer than three parts that uc_describe_object did not find is a
    miss. A longer one is counted as given, so SQL that reads it is a hit."""
    record = next(r for r in scoring_files.runs(FIXTURES) if r.run_id == D)
    table = SHOWN[0][0]
    sql = replace(record.executed_sql[0], sql=FROM.format(table), source="agent")
    record = replace(record, executed_sql=[sql])
    calls = [
        _describe("uc_describe_object", table, table, True),
        _describe("uc_describe_object", given, given, False),
    ]
    (tmp_path / "transcripts").mkdir()
    (tmp_path / record.transcript_path).write_text(json.dumps({"tool_calls": calls}))
    assert context.precision(tmp_path, record) == want


def test_table_25_lists_arm_s_when_the_run_set_has_it(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An S run adds an S row to each per-arm part. Without one, no line has S."""
    monkeypatch.setenv("SNOWFLAKE_DATABASE", DB)
    prices = context.price_tables(root / "eval/config")
    without = report.table_25(FIXTURES, ROWS, prices)
    assert [line for line in without if line.startswith("| S |")] == []
    shutil.copytree(FIXTURES, d := tmp_path / "d")
    s = "t_S_QX1_r1"
    lines = (d / "runs.jsonl").read_text().splitlines()
    record = json.loads(next(x for x in lines if f'"{D}"' in x))
    record |= {"run_id": s, "arm": "S", "raw_path": f"raw/{s}.jsonl"}
    record["transcript_path"] = f"transcripts/{s}.json"
    sql = FROM.format(f"{DB}.CORE.PRODUCT")
    record["executed_sql"][0] |= {"platform": "snowflake", "sql": sql}
    (d / "runs.jsonl").write_text("\n".join([*lines, json.dumps(record)]) + "\n")
    shutil.copy(d / f"raw/{D}.jsonl", d / record["raw_path"])
    shown = f"{DB}.CORE.PRODUCT"
    calls = [_describe("sf_describe_object", shown, shown, True)]
    (d / record["transcript_path"]).write_text(json.dumps({"tool_calls": calls}))
    row = {"run_id": s, "agent": "S", "question": "QX1", "replicate": "1"}
    text = report.table_25(d, [*ROWS, row | {"strict": "1"}], prices)
    s_rows = [line for line in text if line.startswith("| S |")]
    assert s_rows[0] == PER_ARM[1].replace("| D |", "| S |")
    assert "| S | genie_ask | 1500.000 |" in s_rows
    assert s_rows[-1] == "| S | 1 | 1.000 | 0 |"
    # Per arm, by tool, ratios, waste, agreement, platform cost and precision.
    assert len(s_rows) == 6 + len(D_CHARS)
    assert [line for line in text if not line.startswith("| S |")] == without


def _row(question: str, replicate: str, strict: str) -> dict[str, str]:
    return {"question": question, "replicate": replicate, "strict": strict}


@pytest.mark.parametrize(
    ("rows", "want"),
    [
        ([_row("Q1", "1", "1"), _row("Q1", "2", "1")], ("1.000", 1)),
        ([_row("Q1", "1", "1"), _row("Q1", "2", "0")], ("0.000", 1)),
        (
            [_row("Q1", "1", "0"), _row("Q1", "2", "0"), _row("Q2", "1", "1")],
            ("1.000", 1),
        ),
        ([_row("Q2", "1", "1")], ("n/a", 0)),
    ],
    ids=["agree", "disagree", "only r1", "no pairs"],
)
def test_consistency(rows: list[dict[str, str]], want: tuple[str, int]) -> None:
    assert report.consistency(rows) == want


def test_table_25(root: Path, tmp_path: Path) -> None:
    """Per arm, a by-tool cell, the paired cost gaps and a cell of each later part,
    in order, then the rows that raise."""
    prices, rows = context.price_tables(root / "eval/config"), ROWS
    text = "\n".join(report.table_25(FIXTURES, rows, prices))
    assert report.COST_NOTE in text
    assert [row for row in PER_ARM if row not in text] == []
    assert "| D | genie_ask | 1500.000 |" in text
    gaps = {"D - W": 0.1464 - 0.2636, "N - W": 0.162 - 0.2636, "D - N": 0.1464 - 0.162}
    for name, gap in gaps.items():
        assert f"| {name} | {gap:.3f} [{gap:.3f}, {gap:.3f}] |" in text
    parts = ["| N | 0.0556 | 6.1728 |", "| W | 0.500 | 0.000 | 0.500 |"]
    parts += ["| D | n/a | 0 |"]
    parts += ["| W | 1 | 0.000 | 1 |", "| N | 1 | 0.500 | 0 |"]
    found = [text.find(p) for p in parts]
    assert -1 not in found and found == sorted(found)
    with pytest.raises(ConfigError, match="run t_X_QX1_r1 has no record"):
        report.table_25(FIXTURES, [*rows, rows[0] | {"run_id": "t_X_QX1_r1"}], prices)
    shutil.copytree(FIXTURES, d := tmp_path / "d")
    (d / f"raw/{N}.jsonl").unlink()
    with pytest.raises(ConfigError, match=f"run {N} has no raw log"):
        report.table_25(d, rows, prices)


def test_table_25_leaves_an_unread_run_out(root: Path) -> None:
    """An unread run beside a scored run of its arm and section reads as if it were
    not in the run set. It needs no run record or raw log."""
    prices = context.price_tables(root / "eval/config")
    unread = {"run_id": "t_W_QX1_r9", "strict": "", "verdict": UNREAD_VERDICT}
    rows = [*ROWS, ROWS[0] | unread]
    assert report.table_25(FIXTURES, rows, prices) == report.table_25(
        FIXTURES, ROWS, prices
    )
