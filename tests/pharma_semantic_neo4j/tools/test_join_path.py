"""Arm N join_path: the contract's P4 rule over the JoinPath nodes."""

from __future__ import annotations

from typing import Any

import pytest

from pharma_semantic.neo4j.tools import NO_JOIN_PATH, NeoTools
from pharma_semantic.shared.tool_contract import ToolResult

from ..conftest import FakeGraph
from .conftest import ok


def path(name: str, ends: str, *tables: str) -> dict[str, Any]:
    """One join_paths row from concept ``ends[0]`` to ``ends[1]`` whose steps
    read ``tables``, one key column each."""
    return {
        "name": name,
        "from_concept": ends[0],
        "to_concept": ends[1],
        "description": f"{name} text",
        "steps": [f"cat.s.{t}.k" for t in tables],
        "transform": None,
        "max_depth": None,
    }


# Rows out of name order, so the tests see the tool sort them.
PATHS = [
    path("AB2", "BA", "t1", "t3"),
    path("AB1", "AB", "t1", "t2"),
    path("CD", "CD", "t4", "t5"),
    path("DE", "DE", "t5", "t6"),
    path("EF", "EF", "t6", "t7"),
    path("FZ", "FZ", "t7", "t13"),
    path("G2", "GY", "t20", "t21"),
    path("H1", "YH", "t21", "t22"),
    path("G1", "GX", "t23", "t24"),
    path("H2", "XH", "t24", "t25"),
    path("Q", "QR", "t30"),
]


def join(start: str, end: str) -> ToolResult:
    tools = NeoTools(FakeGraph({"join_paths": PATHS}))
    return tools.join_path({"from": start, "to": end})


def names(start: str, end: str) -> list[str]:
    out = ok(join(start, end))
    return [p["name"] for p in out["paths"]]


def test_direct_paths_in_either_direction_sorted_by_name() -> None:
    assert names("A", "B") == ["AB1", "AB2"]
    assert names("B", "A") == ["AB1", "AB2"]
    out = ok(join("A", "B"))
    assert out["chained"] is False
    assert out["paths"][0] == PATHS[1]


def test_a_table_matches_every_path_whose_steps_read_it() -> None:
    assert names("CAT.S.T1", "B") == ["AB1", "AB2"]
    assert names("cat.s.t3", "B") == ["AB2"]


def test_chain_of_two_shares_a_step_table() -> None:
    out = ok(join("C", "E"))
    assert out["chained"] is True
    assert [p["name"] for p in out["paths"]] == ["CD", "DE"]
    assert names("E", "C") == ["DE", "CD"]


def test_chain_of_three() -> None:
    assert names("C", "F") == ["CD", "DE", "EF"]


def test_tied_chains_take_the_smallest_tuple_of_names() -> None:
    assert names("G", "H") == ["G1", "H2"]


@pytest.mark.parametrize(
    ("start", "end"),
    [("C", "Z"), ("A", "C"), ("A", "nope"), ("Q", "Q"), ("cat.s.t9", "A")],
)
def test_no_approved_path(start: str, end: str) -> None:
    """A chain of 4 is too long, and an unknown name matches no path."""
    out = join(start, end)
    assert out.result is None
    assert out.error == NO_JOIN_PATH == "no approved join path"


@pytest.mark.parametrize(
    ("start", "end"), [("A", "a "), ("cat.s.t1", "CAT.S.T1"), ("B", "b")]
)
def test_from_equal_to_after_case_folding_is_an_error(start: str, end: str) -> None:
    """Revision 3.1: before, ("A", "a") gave the chain AB1, AB2 and the table
    pair gave the direct paths that read it."""
    assert join(start, end).error == NO_JOIN_PATH


@pytest.mark.parametrize("name", [" Claim", "   ", "", "Nope"])
def test_an_input_that_matches_nothing_gives_the_one_error_text(name: str) -> None:
    """Contract revision 3.2, P4 input spaces and P4 input errors: a padded
    unknown name, a name of only spaces, an empty name and an unknown name, on
    either side."""
    for start, end in ((name, "A"), ("A", name)):
        out = join(start, end)
        assert out.result is None
        assert out.error == "no approved join path"


def test_spaces_around_a_known_name_are_stripped() -> None:
    assert names(" A\t", "B ") == ["AB1", "AB2"]


def test_names_sort_by_code_point() -> None:
    """Upper case sorts before lower case, unlike a case-folded sort."""
    rows = [path(n, "AB", "t1") for n in ("b", "a", "B")]
    out = NeoTools(FakeGraph({"join_paths": rows})).join_path({"from": "A", "to": "B"})
    assert [p["name"] for p in ok(out)["paths"]] == ["B", "a", "b"]


@pytest.mark.parametrize(
    "args",
    [{"from": "A"}, {"to": "B"}, {"from": "A", "to": 3}],
)
def test_bad_input_is_an_error(args: dict[str, Any]) -> None:
    out = NeoTools(FakeGraph({"join_paths": PATHS})).join_path(args)
    assert out.result is None and out.error


def test_registered() -> None:
    assert "join_path" in NeoTools(FakeGraph()).registry()
