"""Infrastructure failure handling and connection cleanup in evaluation runs."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest
from databricks.sql import exc as dbsql

from pharma_eval.agent.config import HarnessConfig, load_harness_config
from pharma_eval.agent.fakes import ScriptedLLM, text_response, tool_response, tool_use
from pharma_eval.agent.registry import ToolContext, ToolError, ToolRegistry, ToolSpec
from pharma_eval.agent.runner import Runner, RunSpec
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm, read_runs
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal, load_principals
from pharma_eval.warehouse.sql import closing_backends
from pharma_semantic.shared.tool_contract import Platform, ToolResult

from ._infra_fakes import Connector, _databricks


def test_registry_reports_tool_errors_and_passes_infra_through(
    ctx: ToolContext,
) -> None:
    def tool(tool_input: dict[str, Any], c: ToolContext) -> ToolResult:
        if tool_input["kind"] == "infra":
            raise InfraError("databricks: RequestError: reset")
        raise ToolError("bad SQL")

    registry = ToolRegistry()
    schema = {"type": "object", "properties": {"kind": {"type": "string"}}}
    registry.register(ToolSpec("probe", "probe", schema, tool))
    assert registry.dispatch("probe", {"kind": "model"}, ctx).error == "bad SQL"
    with pytest.raises(InfraError):
        registry.dispatch("probe", {"kind": "infra"}, ctx)


@dataclass
class FlakyTool:
    """Raises InfraError for the first `failures` calls, then answers."""

    failures: int
    calls: int = 0

    def __call__(self, tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.calls += 1
        if self.calls <= self.failures:
            raise InfraError("databricks: RequestError: connection reset")
        return ToolResult(result={"n": 1})


def _flaky_runner(
    root: Path, tmp_path: Path, tool: FlakyTool, llm: ScriptedLLM, retries: int
) -> Runner:
    registry = ToolRegistry()
    registry.register(ToolSpec("probe", "probe", {"type": "object"}, tool))
    return Runner(
        results_dir=tmp_path,
        harness=HarnessConfig(infra_retries=retries),
        arm_prompts={Arm.WAREHOUSE: "warehouse"},
        registries={Arm.WAREHOUSE: registry},
        principals=load_principals(root / "eval/config/principals.yaml"),
        llm=llm,
        as_of="2026-10-01",
    )


def _spec(root: Path) -> RunSpec:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    return RunSpec("B1", Arm.WAREHOUSE, question, 2)


def test_runner_retries_infra_failures_and_records_each_attempt(
    root: Path, tmp_path: Path
) -> None:
    tool = FlakyTool(failures=1)
    probes = [tool_response(tool_use("probe", {}))] * 2
    llm = ScriptedLLM([*probes, text_response("Done.")])
    runner = _flaky_runner(root, tmp_path, tool, llm, retries=2)
    seen: list[str | None] = []
    records = runner.run_all([_spec(root)], on_record=lambda r: seen.append(r.run_id))
    assert [r.run_id for r in records] == ["B1_W_Q1_r2", "B1_W_Q1_r2"]
    assert seen == ["B1_W_Q1_r2", "B1_W_Q1_r2"]
    first, second = records
    assert first.infra_error == "InfraError: databricks: RequestError: connection reset"
    assert second.infra_error is None
    assert second.replicate == first.replicate == 2
    assert first.transcript_path == "transcripts/B1_W_Q1_r2.json"
    assert second.transcript_path == "transcripts/B1_W_Q1_r2.attempt2.json"
    assert second.raw_path == "raw/B1_W_Q1_r2.attempt2.jsonl"
    texts = [(tmp_path / r.transcript_path).read_text() for r in records]
    assert [json.loads(t)["attempt"] for t in texts] == [1, 2]
    assert len(read_runs(runner.runs_path)) == 2


def test_runner_stops_after_the_retry_budget(root: Path, tmp_path: Path) -> None:
    tool = FlakyTool(failures=10)
    llm = ScriptedLLM([tool_response(tool_use("probe", {}))] * 3)
    runner = _flaky_runner(root, tmp_path, tool, llm, retries=1)
    records = runner.run_all([_spec(root)])
    assert len(records) == 2
    assert all(r.infra_error for r in records)
    # A restart numbers the next attempts after the ones already on disk.
    rerun = runner.run_all([_spec(root)])
    assert [r.transcript_path for r in rerun] == [
        "transcripts/B1_W_Q1_r2.attempt3.json",
        "transcripts/B1_W_Q1_r2.attempt4.json",
    ]


def test_tool_errors_are_not_retried(root: Path, tmp_path: Path) -> None:
    def bad_sql(tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raise ToolError("TABLE_OR_VIEW_NOT_FOUND")

    registry = ToolRegistry()
    registry.register(ToolSpec("probe", "probe", {"type": "object"}, bad_sql))
    llm = ScriptedLLM([tool_response(tool_use("probe", {})), text_response("Sorry.")])
    runner = _flaky_runner(root, tmp_path, FlakyTool(0), llm, retries=2)
    runner.registries[Arm.WAREHOUSE] = registry
    [record] = runner.run_all([_spec(root)])
    assert record.infra_error is None
    assert record.final_answer == "Sorry."


def test_infra_retries_config(root: Path, tmp_path: Path) -> None:
    assert load_harness_config(root / "eval/config/harness.yaml").infra_retries == 2
    path = tmp_path / "harness.yaml"
    path.write_text("infra_retries: -1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="infra_retries"):
        load_harness_config(path)


# ------------------------------------------------------------ closing


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(dbsql.OperationalError("socket closed"), id="driver-error"),
        pytest.param(OSError("socket closed"), id="non-driver-error"),
    ],
)
def test_a_connection_that_fails_to_close_does_not_stop_the_others(
    principal: Principal, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    connector = Connector()
    backend = _databricks(connector)
    other = replace(principal, name="sp-test-other")
    for who in (principal, other):
        backend.execute("SELECT 1", who, 1, 30)
    first, second = connector.made
    # The backend closes the newest connection first, so that one fails.
    second.close_error = error
    with caplog.at_level(logging.WARNING, logger="pharma_eval.warehouse.sql"):
        backend.close()
    assert first.closed
    assert f"connection for {other.name} failed: socket closed" in caplog.text
    # Nothing is left cached, so a later close does not try the broken one again.
    backend.close()


@dataclass
class _Closer:
    error: BaseException | None = None
    closed: bool = False

    def close(self) -> None:
        if self.error is not None:
            raise self.error
        self.closed = True


def test_a_backend_that_fails_to_close_keeps_the_real_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = _Closer(OSError("network is unreachable"))
    fabric = _Closer()
    backends = {Platform.DATABRICKS: broken, Platform.FABRIC: fabric}
    with (
        caplog.at_level(logging.WARNING, logger="pharma_eval.warehouse.sql"),
        pytest.raises(ConfigError, match="the real error"),
        closing_backends(backends),
    ):
        raise ConfigError("the real error")
    assert fabric.closed
    assert "closing the databricks backend failed" in caplog.text


def test_a_backend_that_fails_to_close_after_a_clean_run_is_only_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fabric = _Closer()
    backends = {Platform.DATABRICKS: _Closer(OSError("reset")), Platform.FABRIC: fabric}
    with (
        caplog.at_level(logging.WARNING, logger="pharma_eval.warehouse.sql"),
        closing_backends(backends),
    ):
        pass
    assert fabric.closed
    assert "closing the databricks backend failed" in caplog.text
