"""FB-11b: r5.py's steps on the five real R5 modules, imported the way r5.py
imports them, with fake executors, direct SQL, Genie read and dev-pass
subprocess. The fakes return made-up rows and no test makes a live call."""

import importlib
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from databricks.sdk.service.dashboards import GenieSpace

from pharma_eval.records import Arm
from pharma_semantic.shared.tool_contract import (
    TOOL_PAIRS,
    Platform,
    SqlStatement,
    ToolMeta,
    ToolResult,
)
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
HASH = "d428dfd1" + "0" * 56
KEY = "FAKE-KEY-1"
ROLES = [Role.FIELD_SALES, Role.SUPPLY_PLANNER]
SPACE = GenieSpace("01f1fake0space0id", "fake", serialized_space=json.dumps({}))
REFUSED = ToolResult(result=None, error="fake refusal")
MADE_UP = ToolResult(result={"columns": ["v"], "rows": [{"v": "made-up 1"}]})
W, K, D, N = Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.DATABRICKS, Arm.NEO4J
QUARTER = {"column": "quarter", "op": "=", "value": "2026Q1"}
P3 = TOOL_PAIRS["P3"]
P3_INPUT = {"metric": "trx_share_by_market", "filters": [QUARTER]}
# The shapes the coverage step reads, by tool name without the uc_ prefix.
SHAPED: dict[str, Any] = {
    "list_tables": [{"table_name": "fake_catalog.fake_schema.fake_table"}],
    "describe_object": {"found": True},
    "join_path": {"paths": [{"name": "made-up"}]},
}


@pytest.fixture
def r5(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    """r5.py with its five modules fresh from scripts/live, the hash of the fake
    space pinned and the dev pass's subprocess, records and plan faked."""
    monkeypatch.syspath_prepend(str(ROOT / "scripts" / "live"))
    names = ("r5", "r5_probes", "r5_equality", "r5_equality_p1_p7", "r5_coverage")
    for name in (*names, "r5_errors"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("r5")
    probes = module._modules()["r5_probes"]
    # No 64-hex preimage of the pinned prefix exists here, so the hash is faked.
    monkeypatch.setattr(probes.genie_baseline, "space_sha256", lambda space: HASH)
    runs = tmp_path / "runs.jsonl"
    runs.write_text("", encoding="utf-8")
    monkeypatch.setattr(module, "SMOKE_RUNS", runs)
    monkeypatch.setattr(module, "DEV_PASS_LOG", tmp_path / "r5-dev-pass.log")
    monkeypatch.setattr(module, "READBACK", tmp_path / "b3" / "r5-genie-readback.json")
    monkeypatch.setattr(module, "planned_counts", lambda plan: {})

    def run(argv: list[str], **kwargs: Any) -> Any:  # noqa: ANN401
        assert (kwargs["stdin"], kwargs["timeout"]) == (module.subprocess.DEVNULL, 3600)
        return module.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(module.subprocess, "run", run)
    return module


def _reference(key: str | None, stamped: bool) -> ToolResult:
    keys = [k for k in (KEY, "FAKE-KEY-2") if key is None or k == key]
    rows = [{"set_name": "s", "key_value": k, "row_json": "{}"} for k in keys]
    sql = [SqlStatement(Platform.DATABRICKS, "SELECT 'fake'")] if stamped else []
    columns = ["set_name", "key_value", "row_json"]
    return ToolResult({"columns": columns, "rows": rows}, ToolMeta(sql=sql))


def _executor(arm: Arm) -> Any:  # noqa: ANN401
    """Every tool answers with made-up rows in its shape, but run_sql refuses
    all but the positive control."""

    def run(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        if tool == "run_sql":
            return MADE_UP if tool_input["sql"] == "SELECT 1" else REFUSED
        if "reference" in tool:
            return _reference(tool_input.get("key"), stamped=arm == N)
        if (shaped := SHAPED.get(tool.removeprefix("uc_"))) is not None:
            return ToolResult(shaped)
        return MADE_UP

    return run


def test_the_steps_run_the_real_modules_and_count_coverage(r5: ModuleType) -> None:
    # r5.py puts the repository root on sys.path for scripts.questions, so its
    # driver-file types come through it.
    call = r5.R5Call("P3 1", "P3", P3.d_tool, P3.n_tool, P3_INPUT)
    values = r5.R5Values(
        manifest_hash="1" * 64,
        filters={},
        certified={"P5": {"supplier_id": "FAKE-SUPPLIER-17"}},
    )
    expected = r5.R5Expected(
        genie_space_sha256=HASH, short_name_principal=Role.FIELD_SALES
    )
    clients = r5.Clients(
        {arm: _executor(arm) for arm in (W, K, N, D)},
        lambda sql, params, role: _reference(params["key"], stamped=False),
        lambda: SPACE,
        ROLES,
        DEFAULT_NAMES,
    )
    steps = r5.steps(r5.Setup(values, expected, (call,)), clients)

    probes = steps.probes()
    assert [(c.name, c.ok) for c in probes] == [
        ("short-name W", True),
        ("short-name K", True),
        ("short-name N", True),
        ("short-name D", True),
        ("null material_id", True),
        ("genie read-back", True),
    ]
    equality = steps.equality()
    assert [(c.name, c.ok) for c in equality] == [
        ("P3 1 FIELD_SALES", True),
        ("P3 1 SUPPLY_PLANNER", True),
    ]
    p1_p7 = steps.p1_p7()
    assert all(c.ok for c in p1_p7), [c for c in p1_p7 if not c.ok]
    keyed = [c.name for c in p1_p7 if c.name.endswith(" keyed")]
    unkeyed = [c.name for c in p1_p7 if c.name.startswith("P7 ")]
    assert len(keyed) * 2 == len(unkeyed) > 0
    assert not any(KEY in c.name + c.reason for c in p1_p7)

    coverage = steps.coverage()
    failed = {c.name: c.reason for c in coverage if not c.ok}
    # The fake refuses every statement but the control, and this test's one
    # equality call reaches no certified query on D and no BOM path on N.
    refused = {f"{arm} run_sql": "tool error" for arm in (W, K, N, D)}
    unbuilt = (
        "D uc_trace_supply_exposure",
        "D uc_shortest_bom_path",
        "N shortest_bom_path",
    )
    assert failed == refused | dict.fromkeys(unbuilt, "no input builder")
    passed = {c.name for c in coverage if c.ok}
    assert {"W list_tables", "K describe_table", "D uc_join_path"} <= passed
    assert {"N describe_object", "N check_policy", "D uc_check_policy"} <= passed

    dev = steps.dev_pass()
    assert (dev[0].name, dev[0].ok) == ("run", True)
    uncovered = {c.name for c in dev if c.name.startswith("coverage ")}
    # Only the control succeeded on run_sql, so no arm's run_sql is covered.
    assert {f"coverage {arm} run_sql" for arm in (W, K, N, D)} <= uncovered
    reached = {
        (N, "trace_supply_exposure"),
        (D, P3.d_tool),
        (N, P3.n_tool),
        (D, "uc_get_context"),
        (N, "get_context"),
        (D, "uc_get_reference"),
        (N, "get_reference"),
    }
    tools = r5.arm_tools(r5.load_arms_config(r5.CONFIG / "arms.yaml"))
    assert all(tool in tools[arm] for arm, tool in reached)
    assert not {f"coverage {arm} {tool}" for arm, tool in reached} & uncovered
    assert "coverage G genie_ask" in uncovered
