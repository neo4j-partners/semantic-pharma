"""Arm N describe_object: contract pair P2.

The result has the keys of revision 3's P2 shape. A table gives its comment,
its warehouse comment when that differs, and columns with lane A's facts. A
metric adds its definition, and a certified query adds its text and its
parameters from the shared input schema (revision 3.1).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.tags_constraints import (
    CERTIFICATION_TAG,
    CERTIFIED,
    ColumnTag,
    ForeignKey,
    Tag,
    TagsAndConstraints,
    UnknownNameError,
    tags_and_constraints,
)
from pharma_semantic.shared.tool_contract import ToolResult

from ..conftest import FakeGraph
from .conftest import ok

EMPTY = {"tags": {}, "constraints": [], "found": True, "truncated": False}


def column(name: str, **props: object) -> dict[str, object]:
    base = {"name": name, "description": None, "comment": None}
    facts: dict[str, object] = {"allowed_values": [], "unit": None, "status": None}
    return base | {"data_type": "STRING", "not_null": False} | facts | props


TABLE: dict[str, Any] = {
    "rank": 0,
    "name": "cat.s.orders",
    "description": "Curated orders text.",
    "comment": "Warehouse comment.",
    "warehouse_comment": "Frozen warehouse comment.",
    "columns": [
        column("id", data_type="BIGINT", not_null=True, comment="Order id."),
        column("site", description="Curated site.", comment="Raw site."),
        column("note"),
        column("qty", allowed_values=["1", "2"], unit="case", status="certified"),
    ],
    "definition": None,
}
METRIC: dict[str, Any] = {
    "rank": 1,
    "name": "on_time_rate",
    "description": "Share of orders on time.",
    "comment": None,
    "warehouse_comment": None,
    "columns": [],
    "definition": "SUM(on_time) / COUNT(*)",
}
QUERY: dict[str, Any] = {
    "rank": 2,
    "name": "shortest_bom_path",
    "description": "The shortest bill of materials path.",
    "comment": None,
    "warehouse_comment": None,
    "columns": [],
    "definition": "SELECT 1 WHERE m = :material_id AND f = :finished_good",
}


def want(
    name: str, data_type: str, nullable: str, comment: str | None, **facts: object
) -> dict[str, object]:
    """One column of the result: revision 3's column shape, plus each of lane
    A's facts the shared knowledge declares."""
    return {
        "name": name,
        "type": data_type,
        "nullable": nullable,
        "comment": comment,
        "tags": {},
    } | facts


NO_FACTS = TagsAndConstraints((), (), (), ())


def describe(
    rows: list[dict[str, Any]],
    obj: object = "x",
    tags_of: Callable[[str], TagsAndConstraints] | None = lambda _: NO_FACTS,
) -> tuple[ToolResult, FakeGraph]:
    """``tags_of`` None reads the shared knowledge, as a run does."""
    graph = FakeGraph({"describe_object": rows})
    return NeoTools(graph, tags_of=tags_of).describe_object({"object": obj}), graph


def test_a_table_gives_its_comment_and_columns_in_order() -> None:
    """An unratified metric is never served (revision 3), so the statement
    matches ratified metrics only."""
    out, graph = describe([TABLE], "CAT.S.ORDERS")
    call = {"objectName": "CAT.S.ORDERS", "ratified": "ratified"}
    assert graph.calls == [("describe_object", call)]
    assert ok(out) == EMPTY | {
        "object": "cat.s.orders",
        "type": "TABLE",
        "comment": "Curated orders text.",
        "warehouse_comment": "Frozen warehouse comment.",
        "columns": [
            want("id", "BIGINT", "NO", "Order id."),
            want("site", "STRING", "YES", "Curated site."),
            want("note", "STRING", "YES", None),
            want(
                "qty",
                "STRING",
                "YES",
                None,
                allowed_values=["1", "2"],
                unit="case",
                status="certified",
            ),
        ],
        "definition": None,
        "parameters": [],
    }


def test_a_table_without_a_description_gives_its_warehouse_comment() -> None:
    out, _ = describe([TABLE | {"description": None}])
    assert ok(out)["comment"] == "Warehouse comment."


@pytest.mark.parametrize("frozen", ["Curated orders text.", None])
def test_a_warehouse_comment_equal_to_the_comment_is_null(frozen: str | None) -> None:
    """Revision 3: warehouse_comment is given only when it differs from comment."""
    out, _ = describe([TABLE | {"warehouse_comment": frozen}])
    assert ok(out)["warehouse_comment"] is None


def test_a_metric_adds_its_definition() -> None:
    out, _ = describe([METRIC])
    assert ok(out) == EMPTY | {
        "object": "on_time_rate",
        "type": "METRIC",
        "comment": "Share of orders on time.",
        "warehouse_comment": None,
        "columns": [],
        "definition": "SUM(on_time) / COUNT(*)",
        "parameters": [],
    }


def test_a_certified_query_adds_its_inputs_and_text() -> None:
    """Revision 3.1, P2 parameters: name, type and required, from the shared
    input schema in its order."""
    out, _ = describe([QUERY])
    assert ok(out) == EMPTY | {
        "object": "shortest_bom_path",
        "type": "CERTIFIED_QUERY",
        "comment": "The shortest bill of materials path.",
        "warehouse_comment": None,
        "columns": [],
        "definition": QUERY["definition"],
        "parameters": [
            {"name": "material_id", "type": "string", "required": True},
            {"name": "finished_good", "type": "string", "required": True},
        ],
    }


def test_an_optional_input_is_not_required() -> None:
    query = QUERY | {"name": "trace_supply_exposure"}
    out, _ = describe([query])
    assert ok(out)["parameters"] == [
        {"name": "supplier_id", "type": "string", "required": True},
        {"name": "material_id", "type": "string", "required": False},
    ]


def test_the_first_match_wins() -> None:
    """The statement orders a table before a metric before a certified query."""
    out, _ = describe([TABLE, METRIC])
    assert ok(out)["type"] == "TABLE"


def test_an_unknown_object_is_not_found() -> None:
    out, _ = describe([], "nope")
    assert ok(out) == {
        "object": "nope",
        "type": None,
        "comment": None,
        "warehouse_comment": None,
        "tags": {},
        "columns": [],
        "constraints": [],
        "definition": None,
        "parameters": [],
        "found": False,
        "truncated": False,
    }


def test_the_input_is_trimmed() -> None:
    """Review N4: the lookup and an unknown object's name use the trimmed input."""
    out, graph = describe([], " \tcat.s.orders\n")
    call = {"objectName": "cat.s.orders", "ratified": "ratified"}
    assert graph.calls == [("describe_object", call)]
    assert ok(out)["object"] == "cat.s.orders"


@pytest.mark.parametrize("args", [{}, {"object": ""}, {"object": " \t"}, {"object": 3}])
def test_bad_input_is_an_error(args: dict[str, Any]) -> None:
    graph = FakeGraph({"describe_object": [TABLE]})
    out = NeoTools(graph).describe_object(args)
    assert out.result is None and out.error
    assert graph.calls == []


POLICY = "pharma_policy_pol_phi_02"
FACTS = TagsAndConstraints(
    tags=(Tag(POLICY, "mask"), Tag(CERTIFICATION_TAG, CERTIFIED)),
    column_tags=(ColumnTag("site", POLICY, "mask"),),
    primary_key=("id",),
    foreign_keys=(ForeignKey("site", "cat.s.sites"),),
)


def recorder(
    facts: TagsAndConstraints,
) -> tuple[list[str], Callable[[str], TagsAndConstraints]]:
    """A ``tags_of`` that gives ``facts`` and records each name it is asked."""
    asked: list[str] = []

    def tags_of(name: str) -> TagsAndConstraints:
        asked.append(name)
        return facts

    return asked, tags_of


def test_a_table_gives_the_shared_tags_and_constraints_of_its_exact_name() -> None:
    """Contract 3.1, "P2 tags and constraints": the case-free lookup finds the
    knowledge name, and the shared function gets that exact name."""
    asked, tags_of = recorder(FACTS)
    out, _ = describe([TABLE], "CAT.S.ORDERS", tags_of)
    result = ok(out)
    assert asked == ["cat.s.orders"]
    assert result["tags"] == {POLICY: "mask", CERTIFICATION_TAG: CERTIFIED}
    assert [c["tags"] for c in result["columns"]] == [{}, {POLICY: "mask"}, {}, {}]
    assert result["constraints"] == [
        {"type": "PRIMARY KEY", "columns": ["id"], "references": None},
        {"type": "FOREIGN KEY", "columns": ["site"], "references": "cat.s.sites"},
    ]


def test_a_metric_gives_its_shared_tags_and_a_certified_query_none() -> None:
    tag = Tag(CERTIFICATION_TAG, CERTIFIED)
    asked, tags_of = recorder(TagsAndConstraints((tag,), (), (), ()))
    out, _ = describe([METRIC], "On_Time_Rate", tags_of)
    assert (ok(out)["tags"], ok(out)["constraints"]) == ({tag.key: tag.value}, [])
    out, _ = describe([QUERY], "shortest_bom_path", tags_of)
    assert (ok(out)["tags"], ok(out)["constraints"]) == ({}, [])
    assert asked == ["on_time_rate"]


@pytest.mark.parametrize(
    "name",
    [
        "pharma_demo.core.prescriber",
        "pharma_demo.raw_3p.pathpt_lvl",
        "SUPPLY_DEMO.dbo.SUPPLIER_MATERIAL",
    ],
)
def test_a_run_reads_the_shared_function_over_the_shared_knowledge(name: str) -> None:
    """Without ``tags_of``, N calls ``tags_and_constraints`` over the shared
    knowledge. Under D's rule only Databricks tables have keys, so a SAP table
    has no primary key."""
    row = TABLE | {"name": name, "columns": [column("pat_key")]}
    result = ok(describe([row], name.upper(), None)[0])
    want_facts = tags_and_constraints(load_knowledge(), name)
    assert result["tags"] == {t.key: t.value for t in want_facts.tags}
    assert result["columns"][0]["tags"] == {
        c.key: c.value for c in want_facts.column_tags if c.column == "pat_key"
    }
    pk = list(want_facts.primary_key)
    assert result["constraints"] == [
        *([{"type": "PRIMARY KEY", "columns": pk, "references": None}] if pk else []),
        *(
            {"type": "FOREIGN KEY", "columns": [f.column], "references": f.references}
            for f in want_facts.foreign_keys
        ),
    ]
    assert bool(pk) == (name == "pharma_demo.core.prescriber")


def test_a_graph_name_that_is_no_knowledge_name_raises() -> None:
    """A failed read raises: a table the shared knowledge does not hold is an
    error, never empty tags."""
    with pytest.raises(UnknownNameError, match=r"'cat\.s\.orders'"):
        describe([TABLE], "cat.s.orders", None)


def test_registered() -> None:
    assert "describe_object" in NeoTools(FakeGraph()).registry()
