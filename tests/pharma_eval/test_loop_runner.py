from __future__ import annotations

import json
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent import config as agent_config
from pharma_eval.agent import runner as runner_module
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries, print_record, read_layer_snapshot
from pharma_eval.agent.cli import main as eval_main
from pharma_eval.agent.config import HarnessConfig, Prices
from pharma_eval.agent.cost import Usage, cost_usd
from pharma_eval.agent.fakes import (
    FakeClock,
    FakeSqlBackend,
    ScriptedLLM,
    dry_run_catalog,
    text_response,
    tool_response,
    tool_use,
)
from pharma_eval.agent.llm import LLMContextTooLongError, LLMError, LLMResponse
from pharma_eval.agent.loop import MODEL_CONTEXT_WINDOW_EXCEEDED, AgentRun, run_agent
from pharma_eval.agent.prompts import (
    FINAL_ANSWER,
    KNOWLEDGE_HEADER,
    knowledge_text,
    system_prompt,
    user_message,
)
from pharma_eval.agent.registry import ToolContext, ToolRegistry, ToolSpec
from pharma_eval.agent.runner import Runner, RunSpec
from pharma_eval.questions import load_questions
from pharma_eval.records import (
    B2_ARMS,
    CONTEXT_TOO_LONG,
    Arm,
    RunRecord,
    ToolUse,
    read_runs,
)
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import load_principals
from pharma_semantic.shared.tool_contract import Platform, ToolResult
from pharma_settings.roles import Role


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    BaseTools(dry_run_catalog(), FakeSqlBackend(Platform.DATABRICKS)).register(registry)
    return registry


def test_cost_matches_price_sheet() -> None:
    usage = Usage(1_000_000, 1_000_000, 1_000_000, 1_000_000)
    assert cost_usd(usage, Prices()) == pytest.approx(4 + 20 + 0.2 + 5)
    total = Usage()
    total.add(Usage(1, 2, 3, 4))
    total.add(Usage(1, 2, 3, 4))
    assert total.as_dict()["output"] == 4


def test_loop_runs_tools_and_returns_answer(ctx: ToolContext) -> None:
    sql, tables = tool_use("run_sql", {"sql": "SELECT 1"}), tool_use("list_tables", {})
    llm = ScriptedLLM([tool_response(sql, tables), text_response("The answer is 1.")])
    run = run_agent(llm=llm, registry=_registry(), system="sys", user="q", ctx=ctx)
    assert run.answer == "The answer is 1." and run.usage.output_tokens == 400
    assert (run.stop_reason, run.model_turns) == ("end_turn", 2)
    assert [c.name for c in run.tool_calls] == ["run_sql", "list_tables"]
    results = llm.requests[1]["messages"][-1]["content"]
    assert [r["type"] for r in results] == ["tool_result", "tool_result"]
    assert llm.requests[0]["tools"]


def test_loop_stops_at_turn_cap(ctx: ToolContext) -> None:
    use = {"sql": "SELECT 1"}
    llm = ScriptedLLM([tool_response(tool_use("run_sql", use)) for _ in range(5)])
    run = run_agent(
        llm=llm, registry=_registry(), system="sys", user="q", ctx=ctx, max_turns=3
    )
    assert (run.stop_reason, run.model_turns, len(llm.requests)) == ("max_turns", 3, 3)


def _arm_prompts(root: Path) -> list[tuple[str, str]]:
    arms = agent_config.load_arms_config(root / "eval/config/arms.yaml")
    base = BaseTools(dry_run_catalog(), FakeSqlBackend(Platform.DATABRICKS))
    out, genie = [], lambda *_: ToolResult(None)
    shared: list[Arm] = [  # G swaps (M3); S runs on Snowflake only
        a for a in arms if a not in (Arm.GENIE, Arm.SNOWFLAKE)
    ]
    for arm, reg in _registries(arms, shared, base, genie).items():
        tools = "".join(f"\n- {s.name}: {s.description}" for s in reg.specs.values())
        prompt = system_prompt(arms[arm].prompt, "2031-01-15")
        out.append(
            (prompt.replace(KNOWLEDGE_HEADER + knowledge_text("2031-01-15"), ""), tools)
        )
    return out


def test_every_arm_prompt_has_one_shape_with_date_and_role(root: Path) -> None:
    prompts = _arm_prompts(root)
    assert all(f"\nTools:{tools}\n\n" in prompt for prompt, tools in prompts)
    [shell] = {prompt.replace(tools, "", 1) for prompt, tools in prompts}
    assert shell.endswith(FINAL_ANSWER) and shell.count("Finish with") == 1
    assert all(t in shell for t in ("2031-01-15", "pharma_demo", "supply_demo.dbo"))
    assert "decline it and offer the compliant alternative" in shell
    assert not any("T-SQL" in p or "no cross-database join" in p for p, _ in prompts)
    message = user_message(Role.FIELD_SALES, "What is X?")
    assert "FIELD_SALES" in message and "What is X?" in message


def test_no_tool_paragraph_holds_a_hint_word(root: Path) -> None:
    words = " ".join(tools for _, tools in _arm_prompts(root)).lower().split()
    hints = {"start", "first", "prefer", "only", "before", "carefully"}
    assert not hints & {w.strip(".,:;()") for w in words}


class FailingLLM:
    def create(self, **kwargs: object) -> LLMResponse:
        raise LLMError("overloaded")


def _runner(root: Path, tmp_path: Path, llm: object) -> Runner:
    return Runner(
        results_dir=tmp_path,
        harness=HarnessConfig(),
        arm_prompts={Arm.WAREHOUSE: "warehouse", Arm.DATABRICKS: "databricks"},
        registries={Arm.WAREHOUSE: _registry(), Arm.DATABRICKS: _registry()},
        principals=load_principals(root / "eval/config/principals.yaml"),
        llm=llm,  # type: ignore[arg-type]
        as_of="2026-10-01",
        manifest_hash="abc",
    )


def test_runner_writes_record_and_transcript(root: Path, tmp_path: Path) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    sql = tool_response(tool_use("run_sql", {"sql": "SELECT 1"}))
    runner = _runner(root, tmp_path, ScriptedLLM([sql, text_response("Done.")]))
    record = runner.run_one(RunSpec("B1", Arm.WAREHOUSE, question, 1))
    assert (record.run_id, record.sql_queries) == ("B1_W_Q1_r1", 1)
    [stmt], principal = record.executed_sql, runner.principals[question.role]
    assert (stmt.sql, stmt.principal) == ("SELECT 1", principal.name)
    assert stmt.tool == "run_sql" and stmt.agent_written and record.cost_usd > 0
    assert read_runs(runner.runs_path)[0].run_id == record.run_id
    transcript = json.loads((tmp_path / record.transcript_path).read_text())
    assert transcript["agent"] == "W" and (tmp_path / record.raw_path).exists()
    assert transcript["tool_calls"][0]["envelope"]["meta"]["sql"]


LAYER = "sha256:" + "ab" * 32


def _deployed(layer: Path, deployed: str | None = LAYER) -> Path:
    """A compiled layer of hash LAYER, and the record a deploy of ``deployed``
    wrote. Returns the governance file path the run reads the layer from."""
    (layer / "snapshot.json").write_text(json.dumps({"layer_snapshot": LAYER, "x": 1}))
    if deployed is not None:
        (layer / "deployed.json").write_text(json.dumps({"layer_snapshot": deployed}))
    return layer / "sql/a.sql"


def test_arm_d_records_carry_the_layer_snapshot(root: Path, tmp_path: Path) -> None:
    runner = _runner(root, tmp_path, ScriptedLLM([text_response("")] * 2))
    runner.layer_snapshot = read_layer_snapshot(list(Arm), _deployed(tmp_path))
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    specs = [RunSpec("B1", arm, question, 1) for arm in (Arm.DATABRICKS, Arm.WAREHOUSE)]
    assert [r.layer_snapshot for r in runner.run_all(specs)] == [LAYER, "none"]


@pytest.mark.parametrize(
    ("deployed", "why"),
    [
        (None, "No deploy has recorded"),
        ("sha256:" + "cd" * 32, "The deployed layer is sha256:cdcd"),
    ],
)
def test_arm_d_refuses_a_layer_no_deploy_recorded(
    tmp_path: Path, deployed: str | None, why: str
) -> None:
    governance = _deployed(tmp_path, deployed)
    assert read_layer_snapshot([Arm.WAREHOUSE], governance) == "none"
    with pytest.raises(ConfigError, match=why) as caught:
        read_layer_snapshot([Arm.DATABRICKS], governance)
    [message] = str(caught.value).splitlines()
    assert str(tmp_path / "deployed.json") in message


def test_a_bad_deploy_record_stops_arm_d_setup(tmp_path: Path) -> None:
    governance = _deployed(tmp_path, "secret")
    with pytest.raises(ConfigError, match="should match pattern") as caught:
        read_layer_snapshot([Arm.DATABRICKS], governance)
    [message] = str(caught.value).splitlines()
    assert "deployed.json" in message and "secret" not in message


BAD_SNAPSHOTS = {None: "No such file", "{secret": "Invalid JSON"}
BAD_SNAPSHOTS |= {'{"parts": "secret"}': "Field required"}
BAD_SNAPSHOTS |= {'{"layer_snapshot": "secret"}': "should match pattern"}


@pytest.mark.parametrize("text", BAD_SNAPSHOTS)
def test_a_bad_snapshot_stops_arm_d_setup(tmp_path: Path, text: str | None) -> None:
    if text is not None:
        (tmp_path / "snapshot.json").write_text(text)
    assert read_layer_snapshot([Arm.WAREHOUSE], tmp_path / "sql/a.sql") == "none"
    with pytest.raises(ConfigError, match=BAD_SNAPSHOTS[text]) as caught:
        read_layer_snapshot([Arm.DATABRICKS], tmp_path / "sql/a.sql")
    [message] = str(caught.value).splitlines()
    assert str(tmp_path / "snapshot.json") in message and "secret" not in message


def test_runner_records_tokens_and_genie_latency(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each genie_ask and slow call takes 1.25 s on the loop's clock, run_sql none."""
    clock = FakeClock()

    def genie(_input: dict[str, Any], _ctx: ToolContext) -> ToolResult:
        clock.sleep(1.25)
        return ToolResult(result="rows")

    monkeypatch.setattr(runner_module, "run_agent", partial(run_agent, clock=clock))
    ask, sql = tool_use("genie_ask", {}), tool_use("run_sql", {"sql": "SELECT 1"})
    second = tool_response(ask, tool_use("slow", {}))
    llm = ScriptedLLM([tool_response(ask, sql), second, text_response("")])
    runner = _runner(root, tmp_path, llm)
    for name in ("genie_ask", "slow"):
        runner.registries[Arm.WAREHOUSE].register(ToolSpec(name, "", {}, genie))
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    record = runner.run_one(RunSpec("B1", Arm.WAREHOUSE, question, 1))
    [read] = read_runs(runner.runs_path)
    got = (read.cached_input_tokens, read.uncached_input_tokens, read.genie_latency_s)
    assert got == (3 * 1000, 3 * (10 + 500), 2.5) and read == record
    uses = [*map(ToolUse, ["genie_ask", "run_sql", "genie_ask", "slow"], [1, 1, 2, 2])]
    assert (list(read.tool_uses), [s.turn for s in read.executed_sql]) == (uses, [1])


def test_runner_flags_the_tool_call_that_failed(root: Path, tmp_path: Path) -> None:
    sql, unknown = tool_use("run_sql", {"sql": "SELECT 1"}), tool_use("no_such", {})
    llm = ScriptedLLM([tool_response(sql, unknown), text_response("Done.")])
    runner = _runner(root, tmp_path, llm)
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    runner.run_one(RunSpec("B1", Arm.WAREHOUSE, question, 1))
    [read] = read_runs(runner.runs_path)
    assert read.tool_uses == (ToolUse("run_sql", 1), ToolUse("no_such", 1, True))


def test_a_record_written_before_is_error_reads_it_as_false(
    root: Path, tmp_path: Path
) -> None:
    runner = _runner(root, tmp_path, ScriptedLLM([text_response("Made up.")]))
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    record = runner.run_one(RunSpec("B1", Arm.WAREHOUSE, question, 1))
    old = json.loads(record.to_json())
    old["tool_uses"] = [{"tool": "run_sql", "turn": 1}, {"tool": "fake", "turn": 2}]
    path = tmp_path / "old" / "runs.jsonl"
    path.parent.mkdir()
    path.write_text(json.dumps(old) + "\n")
    [read] = read_runs(path)
    assert [(u.tool, u.is_error) for u in read.tool_uses] == [
        ("run_sql", False),
        ("fake", False),
    ]


class OutgrowsTheWindowLLM:
    """Answers the first call of each run with a tool call, then says the
    conversation is too long."""

    def __init__(self) -> None:
        self.calls = 0

    def create(self, **kwargs: object) -> LLMResponse:
        self.calls += 1
        if self.calls % 2:
            return tool_response(tool_use("run_sql", {"sql": "SELECT 1"}))
        raise LLMContextTooLongError(
            "Error code: 400 - prompt is too long: 1000001 tokens > 1000000 maximum"
        )


def test_loop_ends_a_conversation_over_the_context_window(ctx: ToolContext) -> None:
    llm = OutgrowsTheWindowLLM()
    run = run_agent(llm=llm, registry=_registry(), system="sys", user="q", ctx=ctx)
    assert run.stop_reason == CONTEXT_TOO_LONG and run.usage.output_tokens > 0
    assert (run.model_turns, [c.name for c in run.tool_calls]) == (1, ["run_sql"])
    assert run.events[-1]["type"] == "model_error"
    assert "prompt is too long" in run.events[-1]["error"]


def test_loop_ends_a_run_when_the_model_fills_the_context_window(
    ctx: ToolContext,
) -> None:
    use = tool_use("run_sql", {"sql": "SELECT 1"})
    cut_off = tool_response(use, text="Partial answer")
    cut_off.stop_reason = MODEL_CONTEXT_WINDOW_EXCEEDED
    llm = ScriptedLLM([tool_response(use), cut_off, text_response("never asked")])
    run = run_agent(llm=llm, registry=_registry(), system="sys", user="q", ctx=ctx)
    assert (run.stop_reason, run.model_turns) == (CONTEXT_TOO_LONG, 2)
    assert (len(run.tool_calls), len(llm.requests)) == (1, 2)
    assert run.events[-1]["stop_reason"] == MODEL_CONTEXT_WINDOW_EXCEEDED


def test_runner_goes_on_after_a_run_over_the_context_window(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    qs = load_questions(root / "eval/questions/questions.yaml")
    schedule = [RunSpec("B1", Arm.WAREHOUSE, qs.by_id(q), 1) for q in ("Q1", "Q2")]
    runner = _runner(root, tmp_path, OutgrowsTheWindowLLM())
    records = runner.run_all(schedule)
    assert [r.run_id for r in records] == ["B1_W_Q1_r1", "B1_W_Q2_r1"]
    for record in records:
        assert (record.infra_error, record.stop_reason) == (None, CONTEXT_TOO_LONG)
        assert record.context_too_long and record.cost_usd > 0
        assert record.sql_queries == 1
    assert read_runs(runner.runs_path) == records
    assert runner.run_all(schedule) == []
    raw = (tmp_path / records[0].raw_path).read_text().splitlines()
    assert json.loads(raw[-1])["stop_reason"] == CONTEXT_TOO_LONG
    print_record(records[0])  # The progress line names why the run ended.
    assert capsys.readouterr().out.rstrip().endswith(f" {CONTEXT_TOO_LONG}")


class FailsOnTheSecondCallLLM:
    """Answers the first call with a SQL tool call, then fails like a dropped
    stream."""

    def __init__(self) -> None:
        self.calls = 0

    def create(self, **kwargs: object) -> LLMResponse:
        self.calls += 1
        if self.calls == 1:
            return tool_response(tool_use("run_sql", {"sql": "SELECT 1"}))
        raise LLMError("ReadTimeout: read timed out")


def test_a_run_that_fails_keeps_what_the_loop_did_before(ctx: ToolContext) -> None:
    run = AgentRun()
    with pytest.raises(LLMError):
        run_agent(
            llm=FailsOnTheSecondCallLLM(),
            registry=_registry(),
            system="sys",
            user="q",
            ctx=ctx,
            run=run,
        )
    assert [m["role"] for m in run.messages] == ["user", "assistant", "user"]
    assert (run.model_turns, [c.name for c in run.tool_calls]) == (1, ["run_sql"])
    assert run.usage.output_tokens > 0
    assert [e["type"] for e in run.events] == ["model", "tool"]


def test_an_attempt_that_fails_keeps_its_sql_and_transcript(
    root: Path, tmp_path: Path
) -> None:
    runner = _runner(root, tmp_path, FailsOnTheSecondCallLLM())
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    record = runner.run_one(RunSpec("B1", Arm.WAREHOUSE, question, 1))
    assert record.infra_error == "LLMError: ReadTimeout: read timed out"
    assert (record.stop_reason, record.model_turns) == ("infra_error", 1)
    assert (record.tool_calls, record.sql_queries) == (1, 1)
    assert [s.sql for s in record.executed_sql] == ["SELECT 1"]
    assert record.cost_usd > 0
    transcript = json.loads((tmp_path / record.transcript_path).read_text())
    assert [m["role"] for m in transcript["messages"]] == ["user", "assistant", "user"]
    assert [c["name"] for c in transcript["tool_calls"]] == ["run_sql"]
    raw = (tmp_path / record.raw_path).read_text().splitlines()
    assert [json.loads(line)["type"] for line in raw] == [
        "start",
        "model",
        "tool",
        "end",
    ]


def test_dry_run_cli(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(root)
    assert eval_main(["dry-run", "--results-dir", str(tmp_path)]) == 0
    records = read_runs(tmp_path / "runs.jsonl")
    assert {r.arm for r in records} == set(B2_ARMS)
    assert all((r.infra_error, r.layer_snapshot) == (None, "none") for r in records)
    [d] = [r for r in records if r.arm is Arm.DATABRICKS]
    system = json.loads((tmp_path / d.transcript_path).read_text())["system"]
    assert "\n- genie_ask: " not in system  # arms-wire rule 1: D has no genie_ask


INPUTS: tuple[str, ...] = ("manifest_hash", "model", "model_endpoint", "effort")
INPUTS += ("max_turns", "max_tokens", "thinking_display", "catalog_settings")


@pytest.mark.parametrize("setting", INPUTS)
def test_rerun_refuses_changed_batch_inputs(
    setting: str, root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    spec = RunSpec("B1", Arm.WAREHOUSE, question, 1)
    previous = _runner(root, tmp_path, FailingLLM()).run_one(spec)
    assert previous.infra_error
    retry = _runner(root, tmp_path, llm := ScriptedLLM([text_response("unexpected")]))
    match setting:
        case "manifest_hash":
            retry.manifest_hash = "another-manifest"
        case "model_endpoint":
            llm_settings = replace(retry.harness.llm, endpoint="another-endpoint")
            retry.harness = replace(retry.harness, llm=llm_settings)
        case "catalog_settings":
            monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "another_data")
        case _:
            value: Any = 1 if setting.startswith("max_") else "different"
            retry.harness = replace(retry.harness, **{setting: value})
    with pytest.raises(ConfigError, match=setting):
        retry.run_all([spec])
    assert (llm.requests, read_runs(retry.runs_path)) == ([], [previous])


TRANSCRIPT_INPUTS = (
    "catalog_settings",
    "effort",
    "model_endpoint",
    "max_turns",
    "max_tokens",
    "thinking_display",
)


def _failed_first_run(root: Path, tmp_path: Path) -> tuple[RunSpec, RunRecord]:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    spec = RunSpec("B1", Arm.WAREHOUSE, question, 1)
    failed = _runner(root, tmp_path, FailingLLM()).run_one(spec)
    assert failed.infra_error
    return spec, failed


def _refused_resume(
    root: Path, tmp_path: Path, spec: RunSpec, failed: RunRecord, match: str
) -> None:
    llm = ScriptedLLM([text_response("unexpected")])
    retry = _runner(root, tmp_path, llm)
    with pytest.raises(ConfigError, match=match):
        retry.run_all([spec])
    assert (llm.requests, read_runs(retry.runs_path)) == ([], [failed])


@pytest.mark.parametrize("key", TRANSCRIPT_INPUTS)
def test_rerun_refuses_a_transcript_missing_an_input(
    key: str, root: Path, tmp_path: Path
) -> None:
    spec, failed = _failed_first_run(root, tmp_path)
    path = tmp_path / failed.transcript_path
    header = json.loads(path.read_text())
    del header[key]
    path.write_text(json.dumps(header))
    _refused_resume(root, tmp_path, spec, failed, key)


def test_rerun_refuses_a_transcript_input_of_the_wrong_type(
    root: Path, tmp_path: Path
) -> None:
    spec, failed = _failed_first_run(root, tmp_path)
    path = tmp_path / failed.transcript_path
    header = json.loads(path.read_text())
    header["max_turns"] = str(header["max_turns"])
    path.write_text(json.dumps(header))
    _refused_resume(root, tmp_path, spec, failed, "max_turns")


def test_rerun_refuses_when_the_transcript_is_missing(
    root: Path, tmp_path: Path
) -> None:
    spec, failed = _failed_first_run(root, tmp_path)
    (tmp_path / failed.transcript_path).unlink()
    _refused_resume(root, tmp_path, spec, failed, f"{failed.run_id}.*no readable")


@pytest.mark.parametrize("text", ["{not json", "[]", ""])
def test_rerun_refuses_a_transcript_that_is_not_a_json_object(
    text: str, root: Path, tmp_path: Path
) -> None:
    spec, failed = _failed_first_run(root, tmp_path)
    (tmp_path / failed.transcript_path).write_text(text)
    _refused_resume(root, tmp_path, spec, failed, f"{failed.run_id}.*not a JSON object")


def _arm_runner(
    root: Path, tmp_path: Path, llm: object, arm: Arm, **layer: str
) -> Runner:
    """A runner for one arm. layer sets the snapshot fields the arm records."""
    runner = _runner(root, tmp_path, llm)
    runner.arm_prompts = {arm: ARM_PROMPTS[arm]}
    runner.registries = {arm: _registry()}
    for name, value in layer.items():
        setattr(runner, name, value)
    return runner


ARM_PROMPTS = {
    Arm.DATABRICKS: "databricks",
    Arm.NEO4J: "neo4j",
    Arm.KNOWLEDGE: "knowledge",
}
LAYER_ARMS = [
    pytest.param(Arm.DATABRICKS, "layer_snapshot", id="D"),
    pytest.param(Arm.NEO4J, "graph_snapshot", id="N"),
]


@pytest.mark.parametrize(("arm", "field"), LAYER_ARMS)
def test_an_arm_records_its_layer_version(
    arm: Arm, field: str, root: Path, tmp_path: Path
) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    runner = _arm_runner(root, tmp_path, FailingLLM(), arm, **{field: "sha256:aa"})
    assert runner.run_one(RunSpec("B1", arm, question, 1)).layer_snapshot == "sha256:aa"


@pytest.mark.parametrize(("arm", "field"), LAYER_ARMS)
def test_rerun_refuses_a_changed_layer_version(
    arm: Arm, field: str, root: Path, tmp_path: Path
) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    spec = RunSpec("B1", arm, question, 1)
    first = _arm_runner(root, tmp_path, FailingLLM(), arm, **{field: "sha256:aa"})
    failed = first.run_one(spec)
    llm = ScriptedLLM([text_response("unexpected")])
    other = _arm_runner(root, tmp_path, llm, arm, **{field: "sha256:bb"})
    with pytest.raises(ConfigError, match="layer_snapshot"):
        other.run_all([spec])
    assert (llm.requests, read_runs(other.runs_path)) == ([], [failed])
    same = _arm_runner(
        root, tmp_path, ScriptedLLM([text_response("ok")]), arm, **{field: "sha256:aa"}
    )
    [record] = same.run_all([spec])
    assert record.final_answer == "ok"


def test_rerun_refuses_an_arm_n_batch_started_before_the_graph_was_recorded(
    root: Path, tmp_path: Path
) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    spec = RunSpec("B1", Arm.NEO4J, question, 1)
    first = _arm_runner(root, tmp_path, FailingLLM(), Arm.NEO4J)  # records "none"
    first.run_one(spec)
    other = _arm_runner(
        root, tmp_path, FailingLLM(), Arm.NEO4J, graph_snapshot="sha256:aa"
    )
    with pytest.raises(ConfigError, match="layer_snapshot"):
        other.run_all([spec])


def test_rerun_refuses_a_changed_knowledge_text(root: Path, tmp_path: Path) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    spec = RunSpec("B1", Arm.KNOWLEDGE, question, 1)
    first = _arm_runner(root, tmp_path, FailingLLM(), Arm.KNOWLEDGE)
    first.run_one(spec)
    other = _arm_runner(root, tmp_path, FailingLLM(), Arm.KNOWLEDGE)
    other.as_of = "2026-09-01"
    with pytest.raises(ConfigError, match="layer_snapshot"):
        other.run_all([spec])


def test_a_layer_version_of_an_arm_that_is_not_running_is_not_compared(
    root: Path, tmp_path: Path
) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    first = _arm_runner(
        root, tmp_path, FailingLLM(), Arm.NEO4J, graph_snapshot="sha256:aa"
    )
    first.run_one(RunSpec("B1", Arm.NEO4J, question, 1))
    warehouse = _runner(root, tmp_path, ScriptedLLM([text_response("ok")]))
    [record] = warehouse.run_all([RunSpec("B1", Arm.WAREHOUSE, question, 1)])
    assert record.final_answer == "ok"


def test_rerun_accepts_a_transcript_whose_inputs_all_match(
    root: Path, tmp_path: Path
) -> None:
    spec, failed = _failed_first_run(root, tmp_path)
    retry = _runner(root, tmp_path, ScriptedLLM([text_response("recovered")]))
    [record] = retry.run_all([spec])
    assert record.final_answer == "recovered"
    assert record.transcript_path != failed.transcript_path
    assert read_runs(retry.runs_path) == [failed, record]
    transcript = json.loads((tmp_path / record.transcript_path).read_text())
    for key in TRANSCRIPT_INPUTS:
        assert key in transcript
    assert transcript["model_endpoint"] == retry.harness.llm.endpoint
    assert transcript["max_turns"] == retry.harness.max_turns
