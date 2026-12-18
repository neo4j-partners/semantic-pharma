"""Tool guardrails and optional backends in the evaluation harness."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent import arm_adapters
from pharma_eval.agent.config import HarnessConfig
from pharma_eval.agent.fakes import FakeSqlBackend, ScriptedLLM, tool_response, tool_use
from pharma_eval.agent.registry import ToolContext, ToolRegistry, ToolSpec
from pharma_eval.agent.runner import Runner, RunSpec
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal, load_principals
from pharma_eval.warehouse.sql import SqlExecutionError
from pharma_semantic.databricks import tools as dbx_tools
from pharma_semantic.shared.knowledge import unknown_role_error
from pharma_semantic.shared.tool_contract import Platform, ToolResult

from ._harness_fakes import SECRET


def test_guarded_executor_refuses_writes(principal: Principal) -> None:
    backend = FakeSqlBackend(platform=Platform.DATABRICKS)
    guarded = arm_adapters.GuardedExecutor(backend)
    with pytest.raises(SqlExecutionError):
        guarded.execute("DROP TABLE pharma_demo.core.account", principal, 10, 60)
    assert backend.calls == []
    guarded.execute("SELECT 1", principal, 10, 60)
    assert backend.calls == [(principal.name, "SELECT 1")]


# The exact error uc_check_policy gave on 2026-11-24 for an unknown role.
LIVE_ROLE_ERROR = (
    "[USER_RAISED_EXCEPTION] unknown role NOT_A_ROLE; known roles: "
    "COMMERCIAL_ANALYST, COMP_ANALYST, FIELD_SALES, MARKET_ACCESS, SUPPLY_PLANNER "
    "SQLSTATE: P0001"
)


def test_guarded_executor_unwraps_a_uc_function_error(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dbx_tools, "_configured", None)
    arm_adapters.configure_arm_d(
        FakeSqlBackend(platform=Platform.DATABRICKS, fail_with=LIVE_ROLE_ERROR)
    )
    out = dbx_tools.tool_handler("uc_check_policy")(
        {"tables": [], "role": "NOT_A_ROLE", "purpose": "rank reps by bonus"}, ctx
    )
    roles = "SUPPLY_PLANNER COMMERCIAL_ANALYST FIELD_SALES MARKET_ACCESS COMP_ANALYST"
    plain = unknown_role_error("NOT_A_ROLE", roles.split())
    assert out.error == plain
    assert [s.error for s in out.meta.sql] == [plain]


@pytest.mark.parametrize(
    "message",
    [
        "[TABLE_OR_VIEW_NOT_FOUND] The table cannot be found. SQLSTATE: 42P01",
        "[USER_RAISED_EXCEPTION] unknown role X SQLSTATE: 42000",
        "near [USER_RAISED_EXCEPTION] x SQLSTATE: P0001 in the query",
    ],
)
def test_guarded_executor_keeps_any_other_error(
    principal: Principal, message: str
) -> None:
    backend = FakeSqlBackend(platform=Platform.DATABRICKS, fail_with=message)
    with pytest.raises(SqlExecutionError) as exc:
        arm_adapters.GuardedExecutor(backend).execute("SELECT 1", principal, 10, 60)
    assert str(exc.value) == message


def test_neo_tool_without_a_graph(ctx: ToolContext) -> None:
    arm_adapters.configure_neo(None)
    out = arm_adapters.neo_tool("get_context")({"question": "q", "role": "R"}, ctx)
    assert out.result is None
    assert "no Neo4j graph" in str(out.error)


def test_neo4j_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        "NEO4J_URI": "neo4j+s://x.databases.neo4j.io",
        "NEO4J_USERNAME": "neo4j",
        "NEO4J_PASSWORD": SECRET,
    }
    settings = arm_adapters.neo4j_settings(env)
    assert settings.uri == "neo4j+s://x.databases.neo4j.io"
    assert SECRET not in repr(settings)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert arm_adapters.neo4j_settings() == settings
    with pytest.raises(ConfigError, match="NEO4J_PASSWORD") as exc:
        arm_adapters.neo4j_settings({"NEO4J_URI": "bolt://x", "NEO4J_USERNAME": "u"})
    assert ".env.sample" in str(exc.value)


def test_runner_safety_net_records_unmapped_errors(root: Path, tmp_path: Path) -> None:
    def broken(tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raise KeyError("driver bug")

    registry = ToolRegistry()
    registry.register(ToolSpec("probe", "probe", {"type": "object"}, broken))

    runner = Runner(
        results_dir=tmp_path,
        harness=HarnessConfig(infra_retries=0),
        arm_prompts={Arm.WAREHOUSE: "warehouse"},
        registries={Arm.WAREHOUSE: registry},
        principals=load_principals(root / "eval/config/principals.yaml"),
        llm=ScriptedLLM([tool_response(tool_use("probe", {}))]),
        as_of="2026-10-01",
    )
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    [record] = runner.run_all([RunSpec("B1", Arm.WAREHOUSE, question, 1)])
    assert record.infra_error == "KeyError: 'driver bug'"
