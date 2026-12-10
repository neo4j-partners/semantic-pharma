"""P3, ``uc_query_metric``: contract pair P3 with revisions 3.3 and 3.4.

D runs ``MEASURE()`` over the metric view, grouped by the asked dimensions. The
metric and its dimensions come from lane A's shared metric specs, and only a
ratified metric's declared dimensions may be grouped or filtered. Each filter
value goes to the executor as a STRING named parameter, never into the SQL text.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from pharma_semantic.databricks.tools import DatabricksTools
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.tool_contract import ROW_LIMIT, Platform, ToolResult

from .test_tools import Ctx, FakeError, FakeExecutor, Principal, Rows

SQL = """SELECT `supplier`, MEASURE(`late_ship_rate`) AS `late_ship_rate`
FROM bench_semantic.metrics.late_ship_rate
WHERE `order_month` >= :f0
GROUP BY `supplier`
ORDER BY `supplier`"""


@pytest.fixture(autouse=True)
def _semantic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMA_DBX_SEMANTIC_CATALOG", "bench_semantic")


def call(
    tool_input: dict[str, Any], executor: FakeExecutor, ctx: Ctx | None = None
) -> ToolResult:
    return DatabricksTools(executor, (FakeError,)).uc_query_metric(
        tool_input, ctx or Ctx()
    )


def args(**extra: object) -> dict[str, Any]:
    return {"metric": "late_ship_rate", "role": "supply_planner"} | extra


def test_a_metric_view_query_measures_the_asked_dimensions() -> None:
    """Contract P3 and revision 3.4 [seq SHOULD]: the filter hits the metric
    view's dimension, so an expression dimension filters on its expression."""
    executor = FakeExecutor(Rows(["supplier", "late_ship_rate"], [["S1", 0.5]]))
    month = {"column": "order_month", "op": ">=", "value": "2025-01-01"}
    out = call(args(dimensions=["supplier"], filters=[month]), executor)
    assert out.error is None
    assert executor.calls == [(SQL, Ctx().principal, ROW_LIMIT, 60)]
    assert executor.parameters == [{"f0": "2025-01-01"}]
    assert out.result == {
        "metric": "late_ship_rate",
        "sql": SQL,
        "columns": ["supplier", "late_ship_rate"],
        "rows": [{"supplier": "S1", "late_ship_rate": 0.5}],
        "row_count": 1,
        "truncated": False,
    }
    assert out.meta.platform is Platform.DATABRICKS
    assert [s.sql for s in out.meta.sql] == [SQL]


def test_no_dimension_gives_one_measure_column() -> None:
    """Revision 3.3 [seq S2]: with no dimension, one row and one column."""
    executor = FakeExecutor()
    assert call(args(), executor).error is None
    assert executor.calls[0][0] == (
        "SELECT MEASURE(`late_ship_rate`) AS `late_ship_rate`\n"
        "FROM bench_semantic.metrics.late_ship_rate"
    )
    assert executor.parameters == [{}]


def test_columns_are_the_given_dimensions_once_then_the_metric() -> None:
    """Revision 3.3 [seq S2]: the dimensions in the order given, repeats
    dropped, then one value column named after the metric."""
    executor = FakeExecutor()
    call(args(dimensions=["order_month", "supplier", "order_month"]), executor)
    sql = executor.calls[0][0].split("\n")
    assert sql[0] == (
        "SELECT `order_month`, `supplier`, "
        "MEASURE(`late_ship_rate`) AS `late_ship_rate`"
    )
    assert sql[2:] == [
        "GROUP BY `order_month`, `supplier`",
        "ORDER BY `order_month`, `supplier`",
    ]


def test_the_role_argument_never_changes_the_run() -> None:
    """Revision 3.3 [seq S1]: P3 runs as the run's principal. A role argument
    other than the run's role changes neither the SQL nor the principal."""
    ctx = Ctx(Principal("sp-supply-planner"))
    runs = []
    for role in ("SUPPLY_PLANNER", "field_sales", "Comp_Analyst"):
        executor = FakeExecutor()
        out = call(args(role=role, dimensions=["supplier"]), executor, ctx)
        assert out.error is None
        runs.append((executor.calls, executor.parameters, out.result))
    assert runs[0] == runs[1] == runs[2]
    assert runs[0][0][0][1] is ctx.principal


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (7, "7"),
        (1e16, "1e+16"),
        (0.5, "0.5"),
        ("x' OR 1=1 --", "x' OR 1=1 --"),
        ("a\\'b", "a\\'b"),
        (":f1", ":f1"),
    ],
)
def test_each_value_is_a_string_parameter(value: object, text: str) -> None:
    """Revision 3.4, "P3 value text": a string goes as it is and a number as
    ``json.dumps`` gives it. No value enters the SQL text."""
    executor = FakeExecutor()
    filters = [{"column": "supplier", "op": "!=", "value": value}]
    assert call(args(filters=filters), executor).error is None
    assert executor.parameters == [{"f0": text}]
    assert executor.calls[0][0].endswith("WHERE `supplier` != :f0")


@pytest.mark.parametrize(
    "extra",
    [
        {"dimensions": ["plant"]},
        {"dimensions": ["Supplier"]},
        {"filters": [{"column": "plant", "op": "=", "value": "P1"}]},
        {"filters": [{"column": "", "op": "=", "value": "P1"}]},
        {"filters": [{"column": "supplier", "op": "LIKE", "value": "S%"}]},
        {"filters": [{"column": "supplier", "op": "IN", "value": "S1"}]},
        {"filters": [{"column": "supplier", "op": "=", "value": True}]},
        {"filters": [{"column": "supplier", "op": "="}]},
        {"filters": [{"column": "supplier", "op": "=", "value": None}]},
        {"dimensions": "supplier"},
        {"limit": 5},
        {"role": None},
    ],
)
def test_an_undeclared_or_bad_input_runs_no_sql(extra: dict[str, Any]) -> None:
    """Contract P3, revisions 3.3 and 3.4: an undeclared dimension or filter
    column, a column of another case, an unknown op, a boolean value or an
    empty column is an error envelope and runs no SQL."""
    executor = FakeExecutor()
    out = call(args(**extra), executor)
    assert out.result is None and out.error
    assert executor.calls == []


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
def test_a_non_finite_value_runs_no_sql(value: float) -> None:
    """Lane B round 2 review N1: inf and NaN are no filter value."""
    executor = FakeExecutor()
    filters = [{"column": "supplier", "op": "=", "value": value}]
    out = call(args(filters=filters), executor)
    assert out.result is None and out.error and "value" in out.error
    assert executor.calls == []


def test_an_undeclared_dimension_names_the_declared_ones() -> None:
    out = call(args(dimensions=["plant"]), FakeExecutor())
    declared = load_metric_specs("2026-09-30")["late_ship_rate"].filter_columns
    assert out.error == (
        f"late_ship_rate does not declare plant; its dimensions are: "
        f"{', '.join(declared)}"
    )


@pytest.mark.parametrize("metric", ["paid_rate_rep_v1", "Late_Ship_Rate", "nope", ""])
def test_a_metric_that_is_not_ratified_runs_no_sql(metric: str) -> None:
    """Revision 3: only a ratified metric is served, and revision 3.4: its
    name matches with case."""
    executor = FakeExecutor()
    out = call(args(metric=metric), executor)
    assert out.result is None and out.error and executor.calls == []


def test_an_unknown_role_runs_no_sql() -> None:
    """Revision 3.3: the role must be known, matched as check_policy matches it."""
    executor = FakeExecutor()
    out = call(args(role="INTERN"), executor)
    assert out.error is not None and out.error.startswith("unknown role INTERN; ")
    assert executor.calls == []


def test_a_warehouse_error_is_an_error_envelope() -> None:
    out = call(args(), FakeExecutor(fail="boom"))
    assert out.result is None and out.error == "boom"
    assert [s.error for s in out.meta.sql] == ["boom"]


def test_each_ratified_spec_s_dimensions_are_its_metric_view_s(
    compiled: Path,
) -> None:
    """D filters and groups on the metric view's dimensions, which are the
    shared spec's, so a declared dimension always names a view column."""
    specs = load_metric_specs("2026-09-30")
    ratified = {n: s for n, s in specs.items() if s.status == "ratified"}
    assert ratified
    for name, spec in ratified.items():
        view = yaml.safe_load((compiled / "metric_views" / f"{name}.yaml").read_text())
        assert [f["name"] for f in view["fields"]] == list(spec.filter_columns)
        executor = FakeExecutor()
        out = call(args(metric=name, dimensions=list(spec.filter_columns)), executor)
        assert out.error is None, name
