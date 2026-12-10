"""Arm N query_metric: contract pair P3.

The tool builds plain warehouse SQL from lane A's shared metric spec, read from
the ratified Metric node, and runs it with the warehouse runner. Only declared
dimensions may be grouped or filtered, and each filter value goes to the runner
as a named parameter, never into the SQL text.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from pharma_semantic.databricks.tools import metric_input
from pharma_semantic.neo4j.build import BuildInputs
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.tool_contract import Platform, ToolResult

from ..conftest import FakeGraph
from .test_certified_tools import Ctx, FakeRunner, Rows, RunnerError

SPEC: dict[str, Any] = {
    "name": "late_ship_rate",
    "source": "SELECT * FROM ${PHARMA_DBX_FOREIGN_CATALOG}.dbo.purch_ord",
    "measure": "AVG(late)",
    "filter": "status = 'CLOSED'",
    "dimensions": ["supplier", "order_month"],
    "dimension_exprs": ["supplier_nm", "DATE_TRUNC('MONTH', order_dt)"],
}
ROLE = {"role": "SUPPLY_PLANNER"}
SQL = """SELECT supplier_nm AS `supplier`, AVG(late) AS `late_ship_rate`
FROM (
SELECT * FROM bench_supply.dbo.purch_ord
) AS src
WHERE (status = 'CLOSED') AND DATE_TRUNC('MONTH', order_dt) >= :f0
GROUP BY supplier_nm
ORDER BY `supplier`"""


@pytest.fixture(autouse=True)
def _foreign(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMA_DBX_FOREIGN_CATALOG", "bench_supply")


def call(
    args: dict[str, Any], runner: FakeRunner, spec: dict[str, Any] = SPEC
) -> tuple[ToolResult, FakeGraph]:
    graph = FakeGraph(
        {
            "metric_spec": lambda p: [spec] if p["metricName"] == spec["name"] else [],
            "policy_roles": [ROLE],
        }
    )
    tools = NeoTools(graph, warehouse=Warehouse(runner, (RunnerError,)))
    return tools.warehouse_registry()["query_metric"](args, Ctx()), graph


def args(**extra: object) -> dict[str, Any]:
    return {"metric": "late_ship_rate", "role": "supply_planner"} | extra


def test_the_spec_becomes_grouped_sql_with_named_filter_values() -> None:
    runner = FakeRunner(Rows(["supplier", "late_ship_rate"], [["S1", 0.5]]))
    month = {"column": "order_month", "op": ">=", "value": "2025-01-01"}
    out, graph = call(args(dimensions=["supplier"], filters=[month]), runner)
    assert out.error is None
    assert [c[0] for c in runner.calls] == [SQL]
    assert runner.parameters == [{"f0": "2025-01-01"}]
    assert graph.calls[-1] == (
        "metric_spec",
        {"metricName": "late_ship_rate", "ratified": "ratified"},
    )
    assert out.result == {
        "metric": "late_ship_rate",
        "sql": SQL,
        "columns": ["supplier", "late_ship_rate"],
        "rows": [{"supplier": "S1", "late_ship_rate": 0.5}],
        "row_count": 1,
        "truncated": False,
    }
    assert out.meta.platform is Platform.DATABRICKS


def test_no_dimension_and_no_filter_gives_one_total() -> None:
    runner = FakeRunner()
    out, _ = call(args(), runner, SPEC | {"filter": None})
    want = SQL.split("\nWHERE", 1)[0].replace("supplier_nm AS `supplier`, ", "")
    assert [c[0] for c in runner.calls] == [want]
    assert runner.parameters == [{}]
    assert out.error is None


def test_columns_are_the_given_dimensions_once_then_the_metric() -> None:
    """Revision 3.3 [seq S2]: the dimensions in the order given, repeats
    dropped, then one value column named after the metric."""
    runner = FakeRunner()
    dims = ["order_month", "supplier", "order_month"]
    call(args(dimensions=dims), runner, SPEC | {"filter": None})
    select = runner.calls[0][0].split("\n", 1)[0]
    assert select == (
        "SELECT DATE_TRUNC('MONTH', order_dt) AS `order_month`, "
        "supplier_nm AS `supplier`, AVG(late) AS `late_ship_rate`"
    )
    assert runner.calls[0][0].endswith("ORDER BY `order_month`, `supplier`")


def test_the_role_argument_never_changes_the_run() -> None:
    """Revision 3.3 [seq S1]: P3 runs as the run's principal. A role argument
    other than the run's role changes neither the SQL nor the principal."""
    runs = []
    for role in ("SUPPLY_PLANNER", "field_sales"):
        runner = FakeRunner()
        graph = FakeGraph(
            {
                "metric_spec": [SPEC],
                "policy_roles": [ROLE, {"role": "FIELD_SALES"}],
            }
        )
        tools = NeoTools(graph, warehouse=Warehouse(runner, (RunnerError,)))
        out = tools.warehouse_registry()["query_metric"](args(role=role), Ctx())
        assert out.error is None
        runs.append((runner.calls, runner.parameters, out.result))
    assert runs[0] == runs[1]
    assert runs[0][0][0][1] == Ctx().principal


def test_a_value_never_enters_the_sql_text() -> None:
    """Revision 3.1's binding principle: a quote, a backslash or a marker-like
    value reaches the runner only as a parameter."""
    values = ["x' OR 1=1 --", "a\\'b", ":f0"]
    filters = [{"column": "supplier", "op": "=", "value": v} for v in values]
    runner = FakeRunner()
    out, _ = call(args(filters=filters), runner)
    sql = runner.calls[0][0]
    assert out.error is None and all(v not in sql.split("WHERE")[1] for v in values[:2])
    assert sql.endswith("supplier_nm = :f0 AND supplier_nm = :f1 AND supplier_nm = :f2")
    assert runner.parameters == [{"f0": values[0], "f1": values[1], "f2": values[2]}]


@pytest.mark.parametrize("value", [7, -3, 10**20, 1.5, 1e16, -0.0])
def test_a_number_value_goes_as_its_json_text(value: float) -> None:
    """Revision 3.4: every value binds as a STRING parameter, and a number's
    text is ``json.dumps``, so both sides send the same text."""
    runner = FakeRunner()
    out, _ = call(
        args(filters=[{"column": "supplier", "op": "!=", "value": value}]), runner
    )
    assert out.error is None
    assert runner.parameters == [{"f0": json.dumps(value)}]


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_a_non_finite_value_runs_no_sql(value: float) -> None:
    """neo-layer-5 rule 3 (lane B round 2 review N1): P3 rejects inf and NaN
    with ``allow_inf_nan=False``, so neither reaches the warehouse."""
    runner = FakeRunner()
    filters = [{"column": "supplier", "op": "=", "value": value}]
    out, _ = call(args(filters=filters), runner)
    assert out.result is None and runner.calls == []
    finite = "input 'filters.0.value.float': Input should be a finite number"
    assert str(out.error).endswith(finite)


def test_an_empty_filter_column_runs_no_sql_and_says_so() -> None:
    """neo-layer-5 rule 4 (lane B round 2 review N2): the filter column has
    ``min_length=1``, so an empty one gets D's error text."""
    runner = FakeRunner()
    filters = [{"column": "", "op": "=", "value": "S1"}]
    out, _ = call(args(filters=filters), runner)
    assert runner.calls == []
    with pytest.raises(ValueError) as d:
        metric_input(args(filters=filters))
    empty = "input 'filters.0.column': String should have at least 1 character"
    assert out.error == str(d.value) == empty


def test_a_dimension_named_twice_groups_once() -> None:
    """Round 2 review NIT 1, revision 3.3: a repeat counts once."""
    runner = FakeRunner()
    call(args(dimensions=["supplier", "supplier"]), runner, SPEC | {"filter": None})
    sql = runner.calls[0][0]
    assert sql.split("\n", 1)[0] == (
        "SELECT supplier_nm AS `supplier`, AVG(late) AS `late_ship_rate`"
    )
    assert sql.endswith("\nGROUP BY supplier_nm\nORDER BY `supplier`")


@pytest.mark.parametrize(
    "extra",
    [
        {"metric": "LATE_SHIP_RATE"},
        {"dimensions": ["Supplier"]},
        {"filters": [{"column": "SUPPLIER", "op": "=", "value": "S1"}]},
    ],
)
def test_metric_and_dimension_names_match_with_case(extra: dict[str, Any]) -> None:
    """Revision 3.4: P3 names match with case, so a case-only difference is an
    error and runs no SQL. The metric name reaches the graph as given."""
    runner = FakeRunner()
    out, graph = call(args(**extra), runner)
    assert out.result is None and out.error and runner.calls == []
    assert graph.calls[-1][1]["metricName"] == args(**extra)["metric"]


@pytest.mark.parametrize(
    "extra",
    [
        {"dimensions": ["plant"]},
        {"filters": [{"column": "plant", "op": "=", "value": "P1"}]},
        {"filters": [{"column": "supplier", "op": "LIKE", "value": "S%"}]},
        {"filters": [{"column": "supplier", "op": "=", "value": True}]},
        {"filters": [{"column": "supplier", "op": "="}]},
        {"dimensions": "supplier"},
        {"limit": 5},
    ],
)
def test_an_undeclared_or_bad_input_runs_no_sql(extra: dict[str, Any]) -> None:
    """Contract P3: a dimension or filter column the metric does not declare
    gives an error envelope and runs no SQL."""
    runner = FakeRunner()
    out, _ = call(args(**extra), runner)
    assert out.result is None and out.error
    assert runner.calls == []


def test_an_undeclared_dimension_names_the_declared_ones() -> None:
    out, _ = call(args(dimensions=["plant"]), FakeRunner())
    assert out.error == (
        "late_ship_rate does not declare plant; its dimensions are: "
        "supplier, order_month"
    )


@pytest.mark.parametrize("metric", ["paid_rate_rep_v1", "nope", ""])
def test_a_metric_that_is_not_ratified_runs_no_sql(metric: str) -> None:
    """Revision 3: the P3 enum holds ratified metrics only, and the statement
    reads ratified Metric nodes only."""
    runner = FakeRunner()
    out, _ = call(args(metric=metric), runner)
    assert out.result is None and out.error and runner.calls == []


def test_an_unknown_role_runs_no_sql() -> None:
    runner = FakeRunner()
    out, _ = call(args(role="INTERN"), runner)
    assert out.error and "INTERN" in out.error and runner.calls == []


def test_a_warehouse_error_is_an_error_envelope() -> None:
    out, _ = call(args(), FakeRunner(RunnerError("boom")))
    assert out.result is None and out.error == "boom"
    assert [s.error for s in out.meta.sql] == ["boom"]


def test_a_non_p7_call_stamps_no_shown_text() -> None:
    """neo-layer-9 rule 31 [SHOULD R2-1]: only P7 stamps ``shown``. A metric
    call's stamp keeps ``shown`` None, so the model sees the SQL that ran:
    ``model_view`` is ``to_dict`` less the ``shown`` key it always drops."""
    runner = FakeRunner(Rows(["late_ship_rate"], [[0.5]]))
    out, _ = call(args(), runner)
    assert out.error is None
    audit = out.to_dict()
    [stamp] = audit["meta"]["sql"]
    assert (stamp.pop("sql"), stamp.pop("shown")) == (runner.calls[0][0], None)
    stamp["sql"] = runner.calls[0][0]
    assert out.model_view() == audit


def test_without_a_warehouse_it_is_an_error() -> None:
    tools = NeoTools(FakeGraph())
    out = tools.warehouse_registry()["query_metric"](args(), Ctx())
    assert out.error == "query_metric: no warehouse runner is configured"


def test_the_metric_nodes_hold_the_shared_spec(
    plan: LoadPlan, inputs: BuildInputs
) -> None:
    """Contract P3 offline: N's SQL comes from the same shared spec as D's
    metric views, with the run's as-of date filled in."""
    nodes = {r["key"]: r["props"] for r in plan.node_rows("Metric")}
    specs = load_metric_specs(inputs.manifest.as_of, inputs.kb.root)
    assert specs
    for name, spec in specs.items():
        assert nodes[name]["source"] == spec.source
        assert nodes[name]["measure"] == spec.measure
        assert nodes[name]["filter"] == spec.filter
        assert nodes[name]["dimensions"] == [d.name for d in spec.dimensions]
        assert nodes[name]["dimensionExprs"] == [d.expr for d in spec.dimensions]
    assert "${AS_OF}" not in "".join(n["source"] for n in nodes.values())
