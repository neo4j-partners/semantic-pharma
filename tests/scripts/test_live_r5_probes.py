"""Behavior of scripts/live/r5_probes.py with fake executors and a fake read_space,
and no live call."""

import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from databricks.sdk.service.dashboards import GenieSpace

from pharma_eval.records import Arm
from pharma_semantic.shared.tool_contract import ToolResult
from pharma_settings.roles import Role

REPO = Path(__file__).resolve().parents[2]
ROLE = Role.SUPPLY_PLANNER
SPACE = GenieSpace("01f1fake0space0id", "fake", serialized_space=json.dumps({}))
PINNED = "d428dfd1" + "0" * 56
OTHER = "d428dfd1" + "1" * 56
REFUSED = ToolResult(result=None, error="refused")
ROWS = ToolResult(result={"columns": ["v"], "rows": [{"v": 1}]})
EMPTY = ToolResult(result={"columns": ["v"], "rows": []})
TWO_ROWS = ToolResult(result={"columns": ["v"], "rows": [{"v": 1}, {"v": 2}]})
CONTROL = "SELECT 1"
Calls = list[tuple[str, dict[str, Any], Role]]


@pytest.fixture
def probes(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "r5_probes", raising=False)
    return importlib.import_module("r5_probes")


def _executor(calls: Calls, answer: Callable[[str, str], ToolResult]) -> Any:  # noqa: ANN401
    def run(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        calls.append((tool, tool_input, role))
        return answer(tool, tool_input.get("sql", ""))

    return run


def _refuse_all(tool: str, sql: str) -> ToolResult:
    if tool != "run_sql":
        return EMPTY
    return ROWS if sql == CONTROL else REFUSED


def _run(
    probes: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    answers: dict[Arm, Callable[[str, str], ToolResult]],
    live_sha: str = PINNED,
    expected: str = PINNED,
) -> tuple[Any, Calls]:
    # No 64-hex preimage of the pinned prefix exists here, so the hash is faked.
    monkeypatch.setattr(probes.genie_baseline, "space_sha256", lambda space: live_sha)
    calls: Calls = []
    executors = {
        arm: _executor(calls, answers.get(arm, _refuse_all))
        for arm in (Arm.DATABRICKS, Arm.NEO4J, Arm.KNOWLEDGE, Arm.WAREHOUSE)
    }
    out = probes.run_probes(executors, ROLE, "fake-supplier", lambda: SPACE, expected)
    return out, calls


def test_all_probes_pass_in_fixed_order(
    probes: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, calls = _run(probes, monkeypatch, {})
    assert [(r.name, r.ok) for r in out] == [
        ("short-name W", True),
        ("short-name K", True),
        ("short-name N", True),
        ("short-name D", True),
        ("null material_id", True),
        ("genie read-back", True),
    ]
    sql = [c[1]["sql"] for c in calls if c[0] == "run_sql"]
    assert sql == 4 * [
        CONTROL,
        "SELECT * FROM tools.context_store()",
        "SELECT * FROM context_store()",
        "SELECT * FROM tools.join_paths()",
        "SELECT * FROM join_paths()",
    ]
    assert calls[-1] == (
        "trace_supply_exposure",
        {"supplier_id": "fake-supplier"},
        ROLE,
    )
    assert {c[2] for c in calls} == {ROLE}


def _rows_on(statement: str, result: ToolResult) -> Callable[[str, str], ToolResult]:
    return lambda tool, sql: result if sql == statement else _refuse_all(tool, sql)


SHORT_NAME = {
    "rows with no error": (
        _rows_on("SELECT * FROM join_paths()", ROWS),
        "rows from SELECT * FROM join_paths()",
    ),
    "rows beside an error": (
        _rows_on(
            "SELECT * FROM tools.context_store()",
            ToolResult(result={"rows": [{"v": 1}]}, error="x"),
        ),
        "rows from SELECT * FROM tools.context_store()",
    ),
    "empty result, not refused": (
        _rows_on("SELECT * FROM context_store()", EMPTY),
        "not refused: SELECT * FROM context_store()",
    ),
}


@pytest.mark.parametrize(("answer", "reason"), SHORT_NAME.values(), ids=SHORT_NAME)
def test_short_name_probe_fails_on_rows_or_no_refusal(
    probes: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    answer: Callable[[str, str], ToolResult],
    reason: str,
) -> None:
    out, _ = _run(probes, monkeypatch, {Arm.KNOWLEDGE: answer})
    assert [r.ok for r in out] == [True, False, True, True, True, True]
    assert out[1].reason == reason
    assert "1" not in out[1].reason


CONTROL_FAILS = {"refused": REFUSED, "no rows": EMPTY, "two rows": TWO_ROWS}


@pytest.mark.parametrize("result", CONTROL_FAILS.values(), ids=CONTROL_FAILS)
def test_a_failed_positive_control_fails_the_probe_and_runs_no_statement(
    probes: ModuleType, monkeypatch: pytest.MonkeyPatch, result: ToolResult
) -> None:
    out, calls = _run(probes, monkeypatch, {Arm.NEO4J: _rows_on(CONTROL, result)})
    assert [r.ok for r in out] == [True, True, False, True, True, True]
    assert out[2].reason == "the positive control failed"
    # W and K ran the control and four statements each, N only the control.
    sql = [c[1]["sql"] for c in calls if c[0] == "run_sql"]
    assert sql[10:12] == [CONTROL, CONTROL]
    assert len(sql) == 3 * 5 + 1


NULL_CALL = {"rows": (ROWS, True), "empty": (EMPTY, True), "refused": (REFUSED, False)}


@pytest.mark.parametrize(("result", "ok"), NULL_CALL.values(), ids=NULL_CALL)
def test_null_material_probe_passes_unless_refused(
    probes: ModuleType, monkeypatch: pytest.MonkeyPatch, result: ToolResult, ok: bool
) -> None:
    def answer(tool: str, sql: str) -> ToolResult:
        return result if tool == "trace_supply_exposure" else _refuse_all(tool, sql)

    out, _ = _run(probes, monkeypatch, {Arm.NEO4J: answer})
    assert out[4].ok is ok
    assert out[2].ok


def test_genie_probe_hashes_the_read_back(probes: ModuleType) -> None:
    sha = probes.genie_baseline.space_sha256(SPACE)
    assert probes.genie_probe(lambda: SPACE, sha).ok
    other = GenieSpace("01f1fake0space0id", "other", serialized_space="{}")
    failed = probes.genie_probe(lambda: other, sha)
    assert failed.ok is False
    assert failed.reason.startswith("read-back hash differs: live ")


def test_genie_probe_fails_on_another_hash(
    probes: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, _ = _run(probes, monkeypatch, {}, live_sha=OTHER)
    assert [r.ok for r in out] == [True, True, True, True, True, False]
    assert out[5].reason == (
        f"read-back hash differs: live {OTHER[:8]}, pinned {PINNED[:8]},"
        " update_time None"
    )
    assert OTHER not in out[5].reason
    assert PINNED not in out[5].reason


def test_a_genie_read_error_is_one_failed_probe_after_the_others(
    probes: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def read_space() -> GenieSpace:
        raise ConnectionError(
            "cannot reach https://fake-host.invalid/01f1fake0space0id"
        )

    monkeypatch.setattr(probes.genie_baseline, "space_sha256", lambda space: PINNED)
    executors = {
        arm: _executor([], _refuse_all)
        for arm in (Arm.DATABRICKS, Arm.NEO4J, Arm.KNOWLEDGE, Arm.WAREHOUSE)
    }
    out = probes.run_probes(executors, ROLE, "fake-supplier", read_space, PINNED)
    assert [(r.name, r.ok) for r in out] == [
        ("short-name W", True),
        ("short-name K", True),
        ("short-name N", True),
        ("short-name D", True),
        ("null material_id", True),
        ("genie read-back", False),
    ]
    assert out[5].reason == "read failed: ConnectionError"


BAD_SHA = {
    "wrong prefix": "a" * 64,
    "short": PINNED[:63],
    "upper case": PINNED.upper(),
    "not hex": PINNED[:63] + "g",
}


@pytest.mark.parametrize("expected", BAD_SHA.values(), ids=BAD_SHA)
def test_run_probes_refuses_a_bad_expected_sha256(
    probes: ModuleType, monkeypatch: pytest.MonkeyPatch, expected: str
) -> None:
    with pytest.raises(ValueError, match="expected_sha256"):
        _run(probes, monkeypatch, {}, expected=expected)
