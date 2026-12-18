"""FB-01: the R5 smoke plan and the tool-error summary of its run records. Each
record is built from the record models with made-up questions and answers."""

import importlib
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

from pharma_eval.agent.plan import load_plan
from pharma_eval.records import Arm, ExecutedStatement, RunRecord, ToolUse, append_run
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
ANSWER = "Made-up answer: 42 units of FAKE-PRODUCT"
SQL = "SELECT secret_column FROM fake.table"


@pytest.fixture
def r5(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(ROOT / "scripts" / "live"))
    return importlib.import_module("r5_errors")


def _record(arm: Arm, *uses: ToolUse, answer: str = ANSWER) -> RunRecord:
    return RunRecord(
        run_id=f"smoke_{arm}_FAKE01_r1",
        batch="smoke",
        arm=arm,
        question_id="FAKE01",
        category="made-up",
        role=Role.FIELD_SALES,
        replicate=1,
        holdout=False,
        model="fake-model",
        manifest_hash="fake",
        layer_snapshot="none",
        started_at="2026-12-10T00:00:00Z",
        latency_s=1.0,
        model_turns=2,
        tool_calls=len(uses),
        sql_queries=0,
        sql_errors=0,
        genie_calls=0,
        genie_sql_statements=0,
        cost_usd=0.01,
        compute_usd=None,
        final_answer=answer,
        transcript_path="transcripts/fake.json",
        raw_path="raw/fake.jsonl",
        stop_reason="end_turn",
        tool_uses=uses,
    )


def _write(tmp_path: Path, *records: RunRecord) -> Path:
    path = tmp_path / "runs.jsonl"
    for record in records:
        append_run(path, record)
    return path


def test_smoke_plan_runs_one_r5_phase_on_all_five_arms() -> None:
    smoke = load_plan(ROOT / "eval/plans/b3-smoke.yaml")
    dry = load_plan(ROOT / "eval/plans/b3-dry.yaml")
    assert smoke.manifest == Path("runs-local/b3/smoke-manifest.json")
    shared = ("harness", "questions", "holdout_dir", "holdout_questions")
    assert all(getattr(smoke, key) == getattr(dry, key) for key in shared)
    [phase], [dry_phase] = smoke.phases, dry.phases
    assert (phase.name, phase.sections, phase.arms) == ("b3-smoke", ["r5"], [*"WKDNG"])
    assert (phase.seed, phase.workers, phase.cap_usd) == (647153806, 3, 5)
    # Only bools reach a failure message: the lists hold pool ids. The smoke
    # pass keeps the dry run's questions and adds enough to fill every worker.
    distinct = len(set(phase.questions)) == len(phase.questions)
    fills_workers = len(phase.questions) > phase.workers
    keeps_dry = set(dry_phase.questions) <= set(phase.questions)
    assert distinct
    assert fills_workers
    assert keeps_dry


def test_summary_counts_calls_errors_and_failed_runs(
    r5: ModuleType, tmp_path: Path
) -> None:
    ok, bad = ToolUse("run_sql", 1), ToolUse("run_sql", 2, is_error=True)
    path = _write(
        tmp_path,
        _record(Arm.NEO4J, ToolUse("neo_query", 1)),
        _record(Arm.WAREHOUSE, ok, bad, ToolUse("list_tables", 1)),
        _record(Arm.WAREHOUSE, ok),
        _record(Arm.GENIE, ToolUse("genie_ask", 1), answer=" "),
        replace(_record(Arm.DATABRICKS), infra_error="fake outage"),
        replace(_record(Arm.DATABRICKS), stop_reason="context_too_long"),
        replace(_record(Arm.KNOWLEDGE, ok), stop_reason="max_turns"),
    )
    summary = r5.summarize(path)
    assert summary.lines == (
        "W list_tables calls=1 errors=0",
        "W run_sql calls=3 errors=1",
        "N neo_query calls=1 errors=0",
        "K run_sql calls=1 errors=0",
        "G genie_ask calls=1 errors=0",
        "W runs=2 failed=0",
        "D runs=2 failed=2",
        "N runs=1 failed=0",
        "K runs=1 failed=1",
        "G runs=1 failed=1",
        "tool errors: W run_sql, D failed runs, K failed runs, G failed runs",
    )
    assert not summary.ok
    assert summary.finished == {
        Arm.WAREHOUSE: 2,
        Arm.DATABRICKS: 1,
        Arm.NEO4J: 1,
        Arm.KNOWLEDGE: 1,
        Arm.GENIE: 1,
    }
    # Every count line is the typed counts, written out.
    tools = [
        f"{a} {t} calls={n} errors={summary.errors[a, t]}"
        for (a, t), n in summary.calls.items()
    ]
    arms = [f"{a} runs={n} failed={summary.failed[a]}" for a, n in summary.runs.items()]
    assert sorted(summary.lines[:-1]) == sorted(tools + arms)
    assert summary.errors[Arm.WAREHOUSE, "run_sql"] == 1
    assert summary.failed[Arm.DATABRICKS] == 2


def test_summary_prints_no_answer_text_sql_or_question_id(
    r5: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    record = _record(Arm.DATABRICKS, ToolUse("run_sql", 1, is_error=True))
    stamp, platform = record.started_at, Platform.DATABRICKS
    statement = ExecutedStatement(platform, SQL, "fake", stamp, "agent", tool="run_sql")
    record = replace(record, final_answer=f"{ANSWER}\n{SQL}", executed_sql=[statement])
    path = _write(tmp_path, record)
    assert ANSWER in path.read_text() and SQL in path.read_text()
    monkeypatch.setattr(r5, "RUNS", path)
    with pytest.raises(SystemExit):
        r5.main()
    out = capsys.readouterr().out
    assert "D run_sql calls=1 errors=1" in out
    assert not any(text in out for text in (ANSWER, SQL, "FAKE01", "fake-model"))


CASES = {
    "clean": ([_record(Arm.WAREHOUSE, ToolUse("run_sql", 1))], 0),
    "tool error": ([_record(Arm.WAREHOUSE, ToolUse("run_sql", 1, True))], 1),
    "failed run": ([_record(Arm.WAREHOUSE, answer="")], 1),
    "missing file": (None, 2),
    "bad record": ('{"arm": "W"}\n', 2),
    "bad json": ("{not json\n", 2),
}


@pytest.mark.parametrize("case", CASES)
def test_main_exits_by_the_summary(
    r5: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: str,
) -> None:
    content, code = CASES[case]
    path = tmp_path / "runs.jsonl"
    if isinstance(content, str):
        path.write_text(content)
    elif content is not None:
        _write(tmp_path, *content)
    monkeypatch.setattr(r5, "RUNS", path)
    with pytest.raises(SystemExit) as caught:
        r5.main()
    assert caught.value.code == code
    last = capsys.readouterr().out.splitlines()[-1]
    expected = {0: "no tool errors", 1: "tool errors: W", 2: "r5_errors: cannot read"}
    assert last.startswith(expected[code])
