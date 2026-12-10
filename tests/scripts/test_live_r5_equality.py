"""Behavior of scripts/live/r5_equality.py with fake D and N executors and no
live call [contract M2, 3.3]."""

import importlib
import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pharma_eval.records import Role
from pharma_semantic.shared.tool_contract import TOOL_PAIRS, ToolResult

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/live/r5_equality.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("r5_equality", _SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


eq = _load()
r5 = importlib.import_module("scripts.b2.r5_calls")

METRIC = "trx_share_by_market"
QUARTER = {"column": "quarter", "op": "=", "value": "2026Q1"}
BRAND = {"column": "brand", "op": "=", "value": "b1"}


# The script loads by its path, so its classes type as Any.
def _p3(*filters: dict[str, str]) -> Any:  # noqa: ANN401
    tools = TOOL_PAIRS["P3"]
    tool_input = {"metric": METRIC, "filters": list(filters)}
    return eq.R5Call(f"P3 {len(filters)}", "P3", tools.d_tool, tools.n_tool, tool_input)


def _p5() -> Any:  # noqa: ANN401
    tools = TOOL_PAIRS["P5"]
    tool_input = {"supplier_id": "s1", "material_id": "m1"}
    return eq.R5Call("P5 trace", "P5", tools.d_tool, tools.n_tool, tool_input)


def _rows(*rows: dict[str, Any]) -> ToolResult:
    columns = list(rows[0]) if rows else ["v"]
    return ToolResult(result={"columns": columns, "rows": list(rows)})


def _fixed(result: ToolResult) -> Any:  # noqa: ANN401
    return lambda tool, tool_input, role: result


def _run(d: ToolResult, n: ToolResult) -> Any:  # noqa: ANN401
    [out] = eq.run_equality([_p3(QUARTER)], _fixed(d), _fixed(n), [Role.FIELD_SALES])
    return out


CAP = [{"v": i} for i in range(201)]
ROWS = {
    "equal rows": ([{"a": 1, "b": "x"}], [{"a": 1, "b": "x"}], True, "same rows"),
    "other order": (
        [{"a": 2, "b": "y"}, {"a": 1, "b": "x"}],
        [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}],
        True,
        "same rows",
    ),
    "decimal in tolerance": (
        [{"r": Decimal("0.3333333333333")}],
        [{"r": Decimal("0.3333333333334")}],
        True,
        "same rows",
    ),
    "decimal out of tolerance": (
        [{"r": Decimal("0.333333")}],
        [{"r": Decimal("0.333334")}],
        False,
        "column r differs",
    ),
    "int against decimal": ([{"n": 7}], [{"n": Decimal(7)}], True, "same rows"),
    "ints exact": ([{"n": 10**18}], [{"n": 10**18 + 1}], False, "column n differs"),
    "date exact": (
        [{"d": date(2026, 1, 1)}],
        [{"d": "2026-01-01"}],
        False,
        "column d differs",
    ),
    "none rows": (
        [{"a": None, "b": "x"}, {"a": 1, "b": None}],
        [{"a": 1, "b": None}, {"a": None, "b": "x"}],
        True,
        "same rows",
    ),
    "none against value": ([{"a": None}], [{"a": 0}], False, "column a differs"),
    "cap cuts both sides": (CAP, CAP[:200], True, "same rows"),
    "cap keeps the first sorted rows": (
        CAP,
        [{"v": i} for i in range(1, 201)],
        False,
        "column v differs",
    ),
    "short side": ([{"a": 1}, {"a": 2}], [{"a": 1}], False, "row counts differ"),
    "other columns": ([{"a": 1}], [{"b": 1}], False, "columns differ: a, b"),
}


@pytest.mark.parametrize(("d", "n", "equal", "reason"), ROWS.values(), ids=ROWS)
def test_the_row_rule(
    d: list[dict[str, Any]], n: list[dict[str, Any]], equal: bool, reason: str
) -> None:
    out = _run(_rows(*d), _rows(*n))
    assert (out.equal, out.reason) == (equal, reason)


D_ERR = "D-SECRET permission denied on brand_nm=b1"
N_ERR = "N-SECRET [INSUFFICIENT_PERMISSIONS] b1"
REFUSALS = {
    "both, other texts": (D_ERR, N_ERR, True, "both refused"),
    "D only": (D_ERR, None, False, "only D refused"),
    "N only": (None, N_ERR, False, "only N refused"),
}


@pytest.mark.parametrize(("d", "n", "equal", "reason"), REFUSALS.values(), ids=REFUSALS)
def test_a_refusal(d: str | None, n: str | None, equal: bool, reason: str) -> None:
    ok = _rows({"a": 1})
    out = _run(
        ToolResult(None, error=d) if d else ok, ToolResult(None, error=n) if n else ok
    )
    assert (out.equal, out.reason) == (equal, reason)
    assert "SECRET" not in out.reason
    assert "b1" not in out.reason


def test_each_call_runs_under_each_role_with_p3_taking_the_role() -> None:
    seen: list[tuple[str, str, dict[str, Any], Role]] = []

    def side(name: str) -> Any:  # noqa: ANN401
        def run(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
            seen.append((name, tool, tool_input, role))
            return _rows({"a": 1})

        return run

    calls = [_p3(QUARTER), _p5()]
    roles = [Role.FIELD_SALES, Role.SUPPLY_PLANNER]
    out = eq.run_equality(calls, side("D"), side("N"), roles)
    assert [(o.call_id, o.principal, o.equal) for o in out] == [
        ("P3 1", "FIELD_SALES", True),
        ("P3 1", "SUPPLY_PLANNER", True),
        ("P5 trace", "FIELD_SALES", True),
        ("P5 trace", "SUPPLY_PLANNER", True),
    ]
    p3 = {"metric": METRIC, "filters": [QUARTER]}
    p5 = {"supplier_id": "s1", "material_id": "m1"}
    assert seen == [
        ("D", "uc_query_metric", p3 | {"role": "FIELD_SALES"}, Role.FIELD_SALES),
        ("N", "query_metric", p3 | {"role": "FIELD_SALES"}, Role.FIELD_SALES),
        ("D", "uc_query_metric", p3 | {"role": "SUPPLY_PLANNER"}, Role.SUPPLY_PLANNER),
        ("N", "query_metric", p3 | {"role": "SUPPLY_PLANNER"}, Role.SUPPLY_PLANNER),
        ("D", "uc_trace_supply_exposure", p5, Role.FIELD_SALES),
        ("N", "trace_supply_exposure", p5, Role.FIELD_SALES),
        ("D", "uc_trace_supply_exposure", p5, Role.SUPPLY_PLANNER),
        ("N", "trace_supply_exposure", p5, Role.SUPPLY_PLANNER),
    ]
    assert calls[0].input == {"metric": METRIC, "filters": [QUARTER]}


def test_read_calls_reads_what_write_wrote(tmp_path: Path) -> None:
    calls = [
        r5.R5Call(c.id, c.pair, c.d_tool, c.n_tool, c.input)
        for c in (_p3(QUARTER), _p5())
    ]
    out = tmp_path / "r5.yaml"
    r5.write(calls, out)
    assert eq.read_calls(out) == calls


@pytest.mark.parametrize(
    "calls", [[_p3(BRAND), _p5()], [_p3()], []], ids=["raw", "none", "empty"]
)
def test_no_computed_dimension_filter_raises(calls: list[Any]) -> None:
    never = _fixed(_rows({"a": 1}))
    with pytest.raises(ValueError) as raised:
        eq.run_equality(calls, never, never, [Role.FIELD_SALES])
    assert str(raised.value) == "no P3 call filters on a computed dimension"
