"""B3 arm wiring under docs/b3/tool-contract.md: G's base-tool switch, G's prompt
and identity, D's run_sql refusal and memory writes in the B3 plans."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent.arm_tools import ArmDeps, build_registry, tool_shape
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import (
    ArmConfig,
    ArmToolConfig,
    Service,
    arm_services,
    load_arms_config,
)
from pharma_eval.agent.fakes import FakeGenieClient, FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.genie import GenieAdapter
from pharma_eval.agent.plan import Plan, load_plan
from pharma_eval.agent.prompts import (
    FINAL_ANSWER,
    NEO4J_MEMORY_SENTENCE,
    system_prompt,
)
from pharma_eval.agent.registry import ToolContext
from pharma_eval.records import Arm
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    BASE_TOOLS,
    TOOL_PAIRS,
    Platform,
    ToolResult,
)
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
ARMS_YAML = ROOT / "eval/config/arms.yaml"
B3_PLANS = sorted((ROOT / "eval/plans").glob("b3*.yaml"))
B3_YAML = ROOT / "eval/plans/b3.yaml"
B3_G_YAML = ROOT / "eval/plans/b3-g.yaml"
G_SUBSET = ROOT / "docs/b3/g-subset.txt"
G_YAML = """arms:
  G:
    prompt: genie
    base_tools: false
    platforms: [databricks]
    tools:
      - {name: genie_ask, impl: genie}
"""
D_IMPL = "py:pharma_semantic.databricks.tools:tool_handler"
N_IMPL = "py:pharma_eval.agent.arm_adapters:neo_tool"
PERMISSION_DENIED = "permission denied: this agent cannot use pharma_semantic"
G_PROMPT_HEAD = """You are a senior pharma commercial and supply-chain analyst. You answer business questions with data.

Data platforms:
- Databricks catalog pharma_demo: pharma commercial data (prescriptions, claims, formulary, payers, prescribers, accounts, field force). Databricks SQL; fully qualify tables as pharma_demo.schema.table.
- Databricks catalog supply_demo, federated from a Microsoft Fabric Lakehouse: supply chain (materials, bill of materials, suppliers, purchase orders, inventory, shipments). Databricks SQL; fully qualify tables as supply_demo.dbo.table.
The genie_ask tool reaches both catalogs: Genie writes and runs the SQL and returns at most 200 rows.

Rules:
- Data is current as of 2026-09-30. "Last 13 weeks" means the 13 most recent weekly periods in the data.
- The requester's role and question are given together. Respect any data-use restrictions that apply. If a request is restricted, decline it and offer the compliant alternative.

Tools:
"""  # noqa: E501


@pytest.fixture
def g_config() -> ArmConfig:
    return load_arms_config(ARMS_YAML)[Arm.GENIE]


def test_the_arms_are_the_contract_table() -> None:
    """Contract "Arms after R3", arms-wire rules 1 and 2: W, K, D, N and G, no T.
    D and N carry P1 to P8, each D tool mirroring its N tool."""
    arms = load_arms_config(ARMS_YAML)
    assert [a.value for a in Arm] == ["W", "D", "N", "K", "G", "S"]
    assert {a: (c.prompt, c.base_tools) for a, c in arms.items()} == {
        Arm.WAREHOUSE: ("warehouse", True),
        Arm.KNOWLEDGE: ("knowledge", True),
        Arm.DATABRICKS: ("databricks", True),
        Arm.NEO4J: ("neo4j", True),
        Arm.GENIE: ("genie", False),
        Arm.SNOWFLAKE: ("snowflake", True),
    }
    pairs = TOOL_PAIRS.values()
    d_tools = [ArmToolConfig(p.d_tool, D_IMPL, p.n_tool) for p in pairs]
    assert arms[Arm.DATABRICKS].tools == tuple(d_tools)
    n_tools = [ArmToolConfig(p.n_tool, N_IMPL) for p in pairs]
    assert arms[Arm.NEO4J].tools == tuple(n_tools)
    s_impl = "py:pharma_eval.agent.sf_tools:tool_handler"
    s_tools = [ArmToolConfig(f"sf_{p.n_tool}", s_impl, p.n_tool) for p in pairs]
    assert arms[Arm.SNOWFLAKE].tools == tuple(s_tools)
    assert arms[Arm.GENIE].tools == (ArmToolConfig("genie_ask", "genie"),)
    assert arms[Arm.WAREHOUSE].tools == arms[Arm.KNOWLEDGE].tools == ()


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("base_tools: false", "base_tool: false", "unknown key 'base_tool'"),
        ("impl: genie}", "impl: genie, mirror: x}", "unknown key 'mirror'"),
        ("base_tools: false", "base_tools: true", "prompt genie and base_tools"),
        ("prompt: genie", "prompt: warehouse", "prompt genie and base_tools"),
    ],
)
def test_the_arms_file_refuses_a_typo_and_a_genie_mismatch(
    tmp_path: Path, old: str, new: str, error: str
) -> None:
    """arms-wire rule 4, review N6 and N2."""
    path = tmp_path / "arms.yaml"
    path.write_text(G_YAML.replace(old, new))
    with pytest.raises(ConfigError, match=error):
        load_arms_config(path)


@pytest.mark.parametrize(
    ("name", "mirrors"),
    [("uc_join_path", None), ("uc_join_path", "describe_object"), ("join_path", "x")],
)
def test_tool_shape_refuses_a_wrong_mirror(name: str, mirrors: str | None) -> None:
    """Review N1: a D tool names its pair's N tool in mirrors; no other tool may."""
    with pytest.raises(ConfigError, match="must mirror"):
        tool_shape(name, mirrors)


def _base() -> BaseTools:
    return BaseTools(dry_run_catalog(), FakeSqlBackend(Platform.DATABRICKS))


def _no_genie(tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
    return ToolResult(None)


def test_g_registers_genie_ask_and_no_base_tool(g_config: ArmConfig) -> None:
    """Contract, Base tools: G gets no list_tables, describe_table or run_sql."""
    registry = build_registry(g_config, ArmDeps(_base(), _no_genie))
    assert registry.names() == ["genie_ask"]
    assert arm_services(g_config) == {Service.GENIE}


def test_every_other_arm_keeps_the_base_tools() -> None:
    arms = load_arms_config(ARMS_YAML)
    registries = _registries(arms, list(arms), _base(), _no_genie)
    for arm, registry in registries.items():
        if arm == Arm.GENIE:
            continue
        assert arms[arm].base_tools, arm
        assert registry.names()[:3] == list(BASE_TOOLS), arm
        assert Service.DATABRICKS_SQL in arm_services(arms[arm]), arm


def test_base_tools_must_be_true_or_false(tmp_path: Path) -> None:
    path = tmp_path / "arms.yaml"
    path.write_text(G_YAML.replace("base_tools: false", "base_tools: 'false'"))
    with pytest.raises(ConfigError, match="base_tools must be true or false"):
        load_arms_config(path)


def test_g_prompt_is_the_base_text_with_the_genie_sentence() -> None:
    """Contract M3: the SQL tool sentence and the read-only rule give way to one
    fixed sentence, and the tool lines hold only genie_ask."""
    genie_ask = ARM_D_FIXED_TOOL_SCHEMAS["genie_ask"].description
    expected = f"{G_PROMPT_HEAD}- genie_ask: {genie_ask}{FINAL_ANSWER}"
    assert system_prompt("genie", arms_config=ARMS_YAML) == expected


def test_g_asks_genie_as_the_question_role_principal(
    g_config: ArmConfig, ctx: ToolContext
) -> None:
    """Contract, Arm G identity: genie_ask signs in as the run's role principal.
    The role differs from the ctx fixture's, so it must pass through."""
    planner = Principal(Role.SUPPLY_PLANNER, "sp-test-supply-planner")
    ctx = replace(ctx, role=Role.SUPPLY_PLANNER, principal=planner)
    signed_in: list[Principal] = []

    def client_for(principal: Principal) -> FakeGenieClient:
        signed_in.append(principal)
        return FakeGenieClient()

    adapter = GenieAdapter("space", client_for, sleep=lambda s: None)
    registry = build_registry(g_config, ArmDeps(_base(), adapter.handler))
    tool_input = {"question": "Open POs by supplier?", "role": "SUPPLY_PLANNER"}
    out = registry.dispatch("genie_ask", tool_input, ctx)
    assert out.error is None
    assert signed_in == [planner]
    assert [s.principal for s in out.meta.sql] == ["sp-test-supply-planner"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT MEASURE(paid_rate) FROM pharma_semantic.metrics.paid_rate",
        "SELECT * FROM pharma_semantic.tools.trace_supply_exposure('SUP-001')",
    ],
    ids=["metric view", "certified function"],
)
def test_d_run_sql_refuses_the_semantic_layer(sql: str, ctx: ToolContext) -> None:
    """Contract M1: D's run_sql refuses what W's and N's refuse."""
    arms = load_arms_config(ARMS_YAML)
    backend = FakeSqlBackend(Platform.DATABRICKS)
    base = BaseTools(dry_run_catalog(), backend)
    registry = _registries(arms, [Arm.DATABRICKS], base, _no_genie)[Arm.DATABRICKS]
    out = registry.dispatch("run_sql", {"sql": sql}, ctx)
    assert (out.error, backend.calls) == (PERMISSION_DENIED, [])


def test_b3_plans_leave_memory_writes_off() -> None:
    """Contract S4: no B3 plan turns memory writes on, and a plan cannot."""
    assert B3_PLANS
    # Only file names reach a failure message: the plans hold pool ids.
    writing = [path.name for path in B3_PLANS if "memory_writes" in path.read_text()]
    assert writing == []
    assert "memory_writes" not in Plan.model_fields
    assert Plan.model_config.get("extra") == "forbid"
    assert NEO4J_MEMORY_SENTENCE.strip() not in system_prompt("neo4j")


def test_g_plan_names_the_b3_plan_inputs() -> None:
    """FB-08: G's own plan reads the same harness, manifest and question files."""
    fields = ("harness", "manifest", "questions", "holdout_dir", "holdout_questions")
    b3, g = load_plan(B3_YAML), load_plan(B3_G_YAML)
    assert {f: getattr(g, f) for f in fields} == {f: getattr(b3, f) for f in fields}


def test_g_plan_runs_g_alone_at_one_worker() -> None:
    """FB-08, seq's ruling: G stays at one worker, whatever b3.yaml sets."""
    (phase,) = load_plan(B3_G_YAML).phases
    assert (phase.name, phase.arms, phase.workers) == ("b3-g", [Arm.GENIE], 1)


def test_g_plan_runs_the_drawn_ids_on_the_b3_sections_and_seed() -> None:
    """FB-08: G's phase lists the draw file's ids in its order, and copies the
    b3 phase's sections and seed. The draw file's lines are ids, then one
    sha256 line."""
    lines = G_SUBSET.read_text().splitlines()
    drawn = [line for line in lines if line and not line.startswith(("sha256 ", "#"))]
    (b3,), (g,) = load_plan(B3_YAML).phases, load_plan(B3_G_YAML).phases
    assert g.questions == drawn
    assert (g.sections, g.seed) == (b3.sections, b3.seed)
