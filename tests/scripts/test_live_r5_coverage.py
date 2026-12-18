"""R5's direct coverage step, r5_coverage.py, on fake executors: each W, K, D
and N tool that the earlier direct steps did not reach gets one call. The fakes
return made-up rows and no test makes a live call."""

import importlib
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pharma_eval.records import Arm
from pharma_semantic.shared.tool_contract import ToolResult
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
W, K, D, N, G = (
    Arm.WAREHOUSE,
    Arm.KNOWLEDGE,
    Arm.DATABRICKS,
    Arm.NEO4J,
    Arm.GENIE,
)
ROLE = Role.SUPPLY_PLANNER
TABLE = "fake_catalog.fake_schema.fake_table_4242"
FILLED: dict[str, Any] = {
    "list_tables": [{"table_name": TABLE, "row_count": 1, "comment": "made up"}],
    "describe_table": {"table": TABLE, "columns": [{"column_name": "made_up"}]},
    "run_sql": {"columns": ["n"], "rows": [[1]], "row_count": 1},
    "describe_object": {"object": TABLE, "found": True},
    "join_path": {"chained": False, "paths": [{"name": "made_up"}]},
    "check_policy": {"decision": "allow", "violations": []},
}
EMPTY: dict[str, Any] = {
    "list_tables": [],
    "describe_table": {"table": TABLE, "columns": []},
    "run_sql": {"columns": ["n"], "rows": [], "row_count": 0},
    "describe_object": {"object": TABLE, "found": False},
    "join_path": {"chained": False, "paths": []},
}


@pytest.fixture
def r5(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(ROOT / "scripts" / "live"))
    for name in ("r5", "r5_coverage"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield importlib.import_module("r5")


@pytest.fixture
def coverage(r5: ModuleType) -> ModuleType:
    module: ModuleType = r5._modules()["r5_coverage"]
    return module


@dataclass
class Fake:
    """Each tool answers from FILLED; ``answers`` overrides a tool by its name
    without the uc_ prefix. Every input it sees lands in ``seen``."""

    answers: Mapping[str, ToolResult | Exception]
    seen: list[dict[str, Any]]

    def executor(self, arm: Arm) -> Callable[[str, dict[str, Any], Role], ToolResult]:
        def run(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
            assert role == ROLE
            self.seen.append(tool_input)
            base = tool.removeprefix("uc_")
            answer = self.answers.get(base)
            if isinstance(answer, Exception):
                raise answer
            if answer is not None:
                return answer
            return ToolResult(FILLED.get(base, {"made_up": arm.value}))

        return run


def _tools(r5: ModuleType) -> dict[Arm, tuple[str, ...]]:
    tools: dict[Arm, tuple[str, ...]] = r5.arm_tools(
        r5.load_arms_config(r5.CONFIG / "arms.yaml")
    )
    return tools


def _unbuilt(r5: ModuleType) -> set[tuple[Arm, str]]:
    """The D and N tools the other direct steps reach, which have no builder."""
    tools = _tools(r5)
    return {
        (arm, tool)
        for arm in (D, N)
        for tool in tools[arm]
        if tool.removeprefix("uc_") not in FILLED
    }


def _run(
    r5: ModuleType,
    fake: Fake,
    reached: set[tuple[Arm, str]] | None = None,
    tools: Mapping[Arm, tuple[str, ...]] | None = None,
    log: Any = None,  # noqa: ANN401 - r5.CallLog loads at run time
) -> dict[tuple[Arm, str], tuple[bool, str]]:
    """The step on ``fake`` through r5's recording executor, by arm and tool."""
    log = r5.CallLog() if log is None else log
    run = {a: r5._recorded(a, fake.executor(a), log, "SELECT 1") for a in (W, K, D, N)}
    reached = _unbuilt(r5) if reached is None else reached
    coverage = r5._modules()["r5_coverage"]
    found = coverage.run_coverage(run, tools or _tools(r5), reached, ROLE)
    return {(c.arm, c.tool): (c.ok, c.reason) for c in found}


def _no_rows(base: str) -> dict[str, ToolResult | Exception]:
    return {base: ToolResult(EMPTY[base])}


def test_the_step_calls_every_unreached_tool_and_skips_g(
    r5: ModuleType,
) -> None:
    tools = _tools(r5)
    reached = {(D, "uc_query_metric"), (N, "query_metric"), (W, "run_sql")}
    got = _run(r5, Fake({}, []), reached)
    want = {
        (arm, tool)
        for arm in (W, K, D, N)
        for tool in tools[arm]
        if (arm, tool) not in reached
    }
    assert set(got) == want
    assert not any(arm == G for arm, _ in got)


def test_a_new_tool_joins_the_step_with_no_edit(
    r5: ModuleType,
) -> None:
    tools = {**_tools(r5), N: (*_tools(r5)[N], "made_up_new_tool")}
    got = _run(r5, Fake({}, []), tools=tools)
    assert got[(N, "made_up_new_tool")] == (False, "no input builder")


def test_every_built_tool_passes_on_filled_results(
    r5: ModuleType,
) -> None:
    got = _run(r5, Fake({}, []))
    assert len(got) == 4 * 3 + 2 * 3
    assert all(result == (True, "") for result in got.values()), got


def test_a_dev_pass_with_no_arm_calls_passes_on_direct_coverage(
    r5: ModuleType,
) -> None:
    log = r5.CallLog()
    # The other direct steps' calls, for the tools the step has no builder for.
    log.calls.extend((arm, tool, True) for arm, tool in sorted(_unbuilt(r5)))
    got = _run(r5, Fake({}, []), log=log)
    assert all(ok for ok, _ in got.values()), got

    @dataclass(frozen=True)
    class GenieOnly:
        calls: Mapping[tuple[Arm, str], int]
        errors: Mapping[tuple[Arm, str], int]
        finished: Mapping[Arm, int]
        failed: Mapping[Arm, int]

    summary = GenieOnly({(G, "genie_ask"): 1}, {}, {G: 1}, {})
    checks = r5._counted(summary, {G: 1}, _tools(r5), log)
    assert [c for c in checks if not c.ok] == []


@pytest.mark.parametrize("base", ["run_sql", "join_path", "check_policy"])
def test_a_tool_error_fails_only_that_tool(r5: ModuleType, base: str) -> None:
    error = ToolResult(None, error=f"made-up refusal quoting {TABLE}")
    got = _run(r5, Fake({base: error}, []))
    failed = {key: why for key, (ok, why) in got.items() if not ok}
    assert failed
    assert failed == {key: "tool error" for key in got if key[1].endswith(base)}


def test_an_executor_that_raises_fails_by_the_error_type(
    r5: ModuleType,
) -> None:
    got = _run(r5, Fake({"describe_table": TimeoutError(TABLE)}, []))
    for arm in (W, K, D, N):
        assert got[(arm, "describe_table")] == (False, "TimeoutError")
    assert sum(not ok for ok, _ in got.values()) == 4


@pytest.mark.parametrize(
    "base", ["describe_table", "run_sql", "describe_object", "join_path"]
)
def test_an_empty_result_fails_a_tool_that_must_return_rows(
    r5: ModuleType, base: str
) -> None:
    got = _run(r5, Fake(_no_rows(base), []))
    failed = {key: why for key, (ok, why) in got.items() if not ok}
    assert failed
    assert failed == {key: "empty result" for key in got if key[1].endswith(base)}


def test_no_table_from_list_tables_fails_the_tools_that_need_one(
    r5: ModuleType,
) -> None:
    got = _run(r5, Fake(_no_rows("list_tables"), []))
    assert got[(W, "list_tables")] == (False, "empty result")
    assert got[(W, "describe_table")] == (False, "no table from list_tables")
    assert got[(D, "uc_check_policy")] == (False, "no table from list_tables")
    assert got[(D, "uc_join_path")] == (True, "")


def test_list_tables_runs_once_per_arm_and_run_sql_is_never_the_control(
    r5: ModuleType,
) -> None:
    fake = Fake({}, [])
    log = r5.CallLog()
    _run(r5, fake, log=log)
    listed = [arm for arm, tool, _ in log.calls if tool == "list_tables"]
    assert sorted(listed) == sorted([W, K, D, N])
    statements = [i["sql"] for i in fake.seen if "sql" in i]
    assert len(statements) == 4
    assert r5._modules()["r5_probes"].POSITIVE_CONTROL not in statements
    assert {(arm, "run_sql", True) for arm in (W, K, D, N)} <= set(log.calls)


def test_no_input_value_reaches_the_printed_lines(
    r5: ModuleType,
    coverage: ModuleType,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = Fake({"join_path": ToolResult(None, error="made-up")}, [])
    run = {a: fake.executor(a) for a in (W, K, D, N)}

    def step() -> list[Any]:
        found = coverage.run_coverage(run, _tools(r5), _unbuilt(r5), ROLE)
        return [r5.Check("coverage-direct", c.name, c.ok, c.reason) for c in found]

    r5._run_step("coverage-direct", step)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 18
    assert all(line.startswith("coverage-direct ") for line in lines)
    values = {
        v
        for tool_input in fake.seen
        for raw in tool_input.values()
        for v in (raw if isinstance(raw, list) else [raw])
    }
    assert len(values) >= 5
    assert not [v for v in values if any(str(v) in line for line in lines)]
