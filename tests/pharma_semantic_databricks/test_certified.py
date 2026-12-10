"""Certified queries: one hand-written ``.sql`` file each, on both arms."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest
import sqlglot
from sqlglot import exp

from pharma_semantic.databricks import functions, joins, tools
from pharma_semantic.databricks.common import TOOLS_SCHEMA
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.tools import (
    MIRRORED,
    DatabricksTools,
    certified_queries,
)
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.certified import (
    CERTIFIED_DIR,
    CertifiedQuery,
    CertifiedQueryError,
    load_certified,
)

from .test_tools import Ctx, FakeExecutor, Rows

QUERIES = {q.name: q for q in load_certified()}


@pytest.mark.parametrize("q", QUERIES.values(), ids=lambda q: q.name)
def test_both_arms_serve_each_file_from_its_certified_query(
    q: CertifiedQuery, ctx: BuildContext, arm_n: NeoTools
) -> None:
    edges = joins.join_edges(ctx.kb, ctx.catalog)
    [fn] = [f for f in functions.compile_functions(ctx, edges) if f.name == q.name]
    out = arm_n.get_context({"question": "BOM of RM-221", "role": "SUPPLY_PLANNER"})
    [node] = [n for n in out.result["certified_queries"] if n["name"] == q.name]
    tree = sqlglot.parse_one(q.text, read="databricks")
    markers = q.inputs
    assert isinstance(tree, exp.Select) and q.inputs
    assert (fn.comment, node["text"]) == (q.description, q.text)
    assert [(p.name, p.sql_type) for p in fn.params] == [(m, "STRING") for m in markers]
    bound = tree.transform(
        lambda n: (
            exp.column(n.name, table=q.name) if isinstance(n, exp.Placeholder) else n
        )
    )
    assert sqlglot.parse_one(fn.body, read="databricks") == bound


def _squash(sql: str) -> str:
    return " ".join(sql.split())


@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("trace_supply_exposure", {"supplier_id": "SUP-014"}),
        ("shortest_bom_path", {"material_id": "RM-221", "finished_good": "FG-1001"}),
    ],
)
def test_function_body_read_back_is_the_sql_d_gives(
    name: str, tool_input: dict[str, str], compiled: Path
) -> None:
    """Revision 3.1, "P5 and P6 `sql`". A UC SQL function body cannot hold a
    ``:<input>`` marker, so each marker reads as ``<function>.<input>``. Read
    back, the body is the shared text with its markers unbound, and that is the
    ``sql`` D gives, whitespace aside."""
    lines = (CERTIFIED_DIR / f"{name}.sql").read_text(encoding="utf-8").splitlines()
    shared = "\n".join(line for line in lines if not line.startswith("--"))
    deployed = (compiled / "sql" / "60_functions.sql").read_text(encoding="utf-8")
    head = f"CREATE OR REPLACE FUNCTION {TOOLS_SCHEMA}.{name}("
    [create] = [s for s in deployed.split(";\n") if head in s]
    body = create.split("\nRETURN\n", 1)[1].rstrip(";")
    read_back = re.sub(rf"(?<![.\w]){name}\.(\w+)", r":\1", body)
    out = DatabricksTools(FakeExecutor()).handlers()[f"uc_{name}"](tool_input, Ctx())
    assert out.error is None
    assert _squash(read_back) == _squash(shared) == _squash(out.result["sql"])
    assert ":" in out.result["sql"]


@pytest.mark.parametrize(
    ("question", "names"),
    [
        ("Which finished goods use raw material RM-221?", list(QUERIES)),
        ("Which territories sit in each district?", []),
        ("zzz qqq", []),
    ],
    ids=["read", "not-read", "no-concept"],
)
def test_get_context_returns_the_certified_queries_that_read_its_tables(
    arm_n: NeoTools, question: str, names: list[str]
) -> None:
    out = arm_n.get_context({"question": question, "role": "SUPPLY_PLANNER"})
    assert bool(out.result["concepts"]) == (question != "zzz qqq"), out.error
    assert out.result["certified_queries"] == [
        {"name": n, "description": QUERIES[n].description,
         "inputs": [*QUERIES[n].inputs], "text": QUERIES[n].text,
         "key": f"certified_queries:{n}"}
        for n in names
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("trace_supply_exposure", {"supplier_id": "SUP-014"}),
        ("shortest_bom_path", {"material_id": "RM-221", "finished_good": "FG-1001"}),
    ],
)
def test_p5_and_p6_return_the_contract_shape(
    name: str, tool_input: dict[str, str]
) -> None:
    """Revision 3 of ``docs/b3/tool-contract.md``, "P5 and P6", with 3.1's
    `sql`: the shared text after physical-name mapping, markers unbound."""
    executor = FakeExecutor(Rows(["a", "b"], [[1, "x"]]))
    out = DatabricksTools(executor).handlers()[f"uc_{name}"](tool_input, Ctx())
    assert out.result == {
        "certified_query": name,
        "sql": QUERIES[name].text,
        "columns": ["a", "b"],
        "rows": [{"a": 1, "b": "x"}],
        "row_count": 1,
        "truncated": False,
    }


def test_certified_sql_maps_physical_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """Revision 3.1, "P5 and P6 binding": physical names in the certified text."""
    monkeypatch.setenv("PHARMA_DBX_FOREIGN_CATALOG", "acme_supply")
    out = DatabricksTools(FakeExecutor()).handlers()["uc_trace_supply_exposure"](
        {"supplier_id": "SUP-014"}, Ctx()
    )
    text = QUERIES["trace_supply_exposure"].text
    assert "supply_demo." in text
    assert out.result["sql"] == text.replace("supply_demo.", "acme_supply.")


TRICKY = ["x\\' OR 1=1 --", "O'Brien", ":material_id"]


@pytest.mark.parametrize("value", TRICKY)
@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("trace_supply_exposure", {"supplier_id": "S", "material_id": "M"}),
        ("shortest_bom_path", {"material_id": "M", "finished_good": "F"}),
    ],
)
def test_each_input_reaches_the_executor_only_as_a_parameter(
    name: str, tool_input: dict[str, str], value: str
) -> None:
    """Revision 3.1, "P5 and P6 binding": no input is written into SQL text."""
    handler = DatabricksTools(executor := FakeExecutor()).handlers()[f"uc_{name}"]
    handler(tool_input, Ctx())
    for field_name in tool_input:
        out = handler({**tool_input, field_name: value}, Ctx())
        assert out.error is None and out.result["sql"] == QUERIES[name].text
        assert executor.calls[-1][0] == executor.calls[0][0]
        assert executor.parameters[-1] == {**tool_input, field_name: value}
        assert out.meta.sql[0].sql == executor.calls[0][0]


def test_a_certified_tool_without_its_query_raises_when_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lane B review S2 and recheck NIT R2: a missing certified query is a
    failed read. It raises when the handler is built, so ``configure`` fails
    before any paid turn, and no SQL runs."""
    [bom] = [t for t in MIRRORED if t.function == "shortest_bom_path"]
    lost = replace(bom, function="lost_query")
    executor = FakeExecutor()
    with pytest.raises(CertifiedQueryError, match="no certified query named lost"):
        DatabricksTools(executor).mirrored(lost)
    monkeypatch.setattr(tools, "MIRRORED", (*MIRRORED, lost))
    monkeypatch.setattr(tools, "_configured", None)
    with pytest.raises(CertifiedQueryError, match="no certified query named lost"):
        tools.configure(executor)
    assert executor.calls == [] and tools._configured is None
    assert certified_queries() is certified_queries(), "parsed once"


def test_every_certified_query_s_tool_is_marked_certified() -> None:
    """Lane B recheck NIT R1: a mirrored tool runs a certified query exactly
    when its function is one, and every certified query has such a tool."""
    certified = [t.function for t in MIRRORED if t.certified]
    assert certified == ["trace_supply_exposure", "shortest_bom_path"]
    assert set(certified) == set(certified_queries())
    assert all(t.certified for t in MIRRORED if t.function in certified_queries())


def test_an_empty_optional_input_is_a_null_parameter() -> None:
    """Revision 3.1, "P5 and P6 inputs": "" counts as missing."""
    executor = FakeExecutor()
    DatabricksTools(executor).handlers()["uc_trace_supply_exposure"](
        {"supplier_id": "SUP-014", "material_id": ""}, Ctx()
    )
    assert executor.parameters == [{"supplier_id": "SUP-014", "material_id": None}]
