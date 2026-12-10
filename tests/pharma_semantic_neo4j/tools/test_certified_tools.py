"""Arm N trace_supply_exposure and shortest_bom_path: contract pairs P5 and P6.

Each tool reads its certified query text from the graph node and runs it on the
warehouse with the runner it was given. The inputs go only as named parameters,
never into the text (contract revision 3.1, P5 and P6 binding).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.certified import CERTIFIED_DIR, load_certified
from pharma_semantic.shared.tool_contract import (
    ROW_LIMIT,
    TIMEOUT_S,
    Platform,
    ToolResult,
)

from ..conftest import FakeGraph

TOOLS = ("shortest_bom_path", "trace_supply_exposure")
NODES: list[dict[str, Any]] = [
    {
        "name": q.name,
        "description": q.description,
        "inputs": [*q.inputs],
        "text": q.text,
    }
    for q in load_certified()
]
TEXT: dict[str, str] = {n["name"]: n["text"] for n in NODES}


class RunnerError(Exception):
    """The fake warehouse's statement error."""


@dataclass
class Rows:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False


@dataclass
class FakeRunner:
    out: Rows | Exception = field(default_factory=lambda: Rows(["a"], [[1], [2]]))
    calls: list[tuple[str, object, int, int]] = field(default_factory=list)
    parameters: list[Mapping[str, object] | None] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: object,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        self.calls.append((sql, principal, max_rows, timeout_s))
        self.parameters.append(parameters)
        if isinstance(self.out, Exception):
            raise self.out
        return self.out


@dataclass(frozen=True)
class Principal:
    name: str = "supply-planner-sp"


@dataclass(frozen=True)
class Ctx:
    principal: Principal = Principal()


def call(tool: str, args: dict[str, Any], runner: FakeRunner) -> ToolResult:
    graph = FakeGraph(
        {"certified_query": lambda p: [n for n in NODES if n["name"] == p["queryName"]]}
    )
    tools = NeoTools(graph, warehouse=Warehouse(runner, (RunnerError,)))
    return tools.warehouse_registry()[tool](args, Ctx())


def _words(text: str) -> str:
    return " ".join(text.split())


def test_node_text_equals_the_shared_sql(plan: LoadPlan) -> None:
    """Contract P5 and P6 offline: the node text is the shared file's SQL."""
    nodes = {r["key"]: r["props"]["text"] for r in plan.node_rows("CertifiedQuery")}
    assert set(TOOLS) <= nodes.keys()
    for path in sorted(CERTIFIED_DIR.glob("*.sql")):
        lines = path.read_text(encoding="utf-8").splitlines()
        body = [line for line in lines if not line.startswith("--")]
        assert _words(nodes[path.stem]) == _words("\n".join(body)), path.name


def test_trace_supply_exposure_runs_the_text_with_named_parameters() -> None:
    """A missing optional input is a None parameter, as lane B sends arm D's."""
    runner = FakeRunner()
    out = call("trace_supply_exposure", {"supplier_id": "SUP-1"}, runner)
    want = TEXT["trace_supply_exposure"]
    assert runner.calls == [(want, Principal(), ROW_LIMIT, TIMEOUT_S)]
    assert runner.parameters == [{"supplier_id": "SUP-1", "material_id": None}]
    assert out.error is None
    assert out.result == {
        "certified_query": "trace_supply_exposure",
        "sql": want,
        "columns": ["a"],
        "rows": [{"a": 1}, {"a": 2}],
        "row_count": 2,
        "truncated": False,
    }
    assert out.meta.platform is Platform.DATABRICKS
    assert out.meta.rows_returned == 2
    [stamp] = out.meta.sql
    assert (stamp.sql, stamp.rows_returned, stamp.principal) == (
        want,
        2,
        "supply-planner-sp",
    )


INJECTIONS = ["\\' OR 1=1 --", "O'Brien", ":material_id", ":finished_good"]


@pytest.mark.parametrize("value", INJECTIONS)
def test_no_input_ever_reaches_the_sql_text(value: str) -> None:
    """Seq 3.1 M1 and review M1: a backslash-quote, a plain quote and a value
    that looks like a marker each reach the runner only as a parameter."""
    for tool, args in (
        ("trace_supply_exposure", {"supplier_id": value, "material_id": value}),
        ("shortest_bom_path", {"material_id": value, "finished_good": value}),
    ):
        runner = FakeRunner()
        out = call(tool, args, runner)
        assert [c[0] for c in runner.calls] == [TEXT[tool]]
        assert runner.parameters == [args]
        assert out.result["sql"] == TEXT[tool]


def test_physical_names_map_in_the_text_never_in_a_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "pilot_data")
    runner = FakeRunner()
    args = {"supplier_id": "pharma_demo.core.product"}
    out = call("trace_supply_exposure", args, runner)
    want = TEXT["trace_supply_exposure"].replace("pharma_demo.", "pilot_data.")
    assert "pilot_data.core.product" in want
    assert [c[0] for c in runner.calls] == [want] and out.result["sql"] == want
    assert runner.parameters[0] == args | {"material_id": None}


def test_shortest_bom_path_passes_both_inputs() -> None:
    runner = FakeRunner(Rows(["step"], [[0]], truncated=True))
    args = {"material_id": "M1", "finished_good": "FG-9"}
    out = call("shortest_bom_path", args, runner)
    assert runner.parameters == [args]
    assert out.result["truncated"] is True and out.meta.truncated is True


def test_an_empty_optional_input_goes_as_none() -> None:
    """Review recheck NIT 1: "" counts as missing, so material_id is None."""
    runner = FakeRunner()
    args = {"supplier_id": "SUP-1", "material_id": ""}
    out = call("trace_supply_exposure", args, runner)
    assert out.error is None
    assert runner.parameters == [{"supplier_id": "SUP-1", "material_id": None}]


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("shortest_bom_path", {"material_id": "M1"}),
        ("shortest_bom_path", {"material_id": "M1", "finished_good": ""}),
        ("trace_supply_exposure", {"material_id": "M1"}),
        ("trace_supply_exposure", {"supplier_id": "", "material_id": "M1"}),
        ("trace_supply_exposure", {"supplier_id": "S", "extra": "x"}),
        ("trace_supply_exposure", {"supplier_id": 7}),
    ],
)
def test_bad_input_runs_no_sql(tool: str, args: dict[str, Any]) -> None:
    runner = FakeRunner()
    out = call(tool, args, runner)
    assert out.result is None and out.error
    assert runner.calls == [] and out.meta.sql == []


def test_a_failed_statement_is_an_error_envelope() -> None:
    runner = FakeRunner(RunnerError("warehouse said no"))
    out = call("trace_supply_exposure", {"supplier_id": "S"}, runner)
    assert out.result is None and out.error == "warehouse said no"
    [stamp] = out.meta.sql
    assert stamp.error == "warehouse said no"


def test_a_missing_node_is_an_error() -> None:
    tools = NeoTools(FakeGraph(), warehouse=Warehouse(FakeRunner(), (RunnerError,)))
    out = tools.trace_supply_exposure({"supplier_id": "S"}, Ctx())
    assert out.error == "no certified query named trace_supply_exposure"


def test_no_warehouse_is_an_error() -> None:
    out = NeoTools(FakeGraph()).shortest_bom_path(
        {"material_id": "M", "finished_good": "F"}, Ctx()
    )
    assert out.result is None
    assert out.error == "shortest_bom_path: no warehouse runner is configured"


def test_registered() -> None:
    assert set(NeoTools(FakeGraph()).warehouse_registry()) >= set(TOOLS)
