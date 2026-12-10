"""P4, ``uc_join_path``: "P4, the join path rule [S3]" in ``docs/b3/tool-contract.md``,
over the compiled ``join_paths`` function, which runs here in DuckDB."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pytest
import sqlglot

from pharma_semantic.databricks import tools
from pharma_semantic.databricks.common import JOIN_PATHS_FUNCTION
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.tools import ApprovedPath, NoJoinPathError

from .test_tools import Ctx, FakeError, FakeExecutor, Rows

CLAIM = "Claim to ClaimRejection group"
EXPOSURE = "PackagedProduct to customers and payers"
PACK = "Material to PackagedProduct (cross-platform)"
SHARE = "Prescription to TherapeuticMarket"
SUPPLIER = "Supplier to finished goods (multi-level BOM)"
REP = "SalesRep to Prescriber"


@dataclass
class DuckExecutor:
    body: str

    def execute(
        self,
        sql: str,
        principal: object,
        max_rows: int,
        _: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        inlined = sql.replace(f"{JOIN_PATHS_FUNCTION}()", f"({self.body})")
        [duck] = sqlglot.transpile(inlined, read="databricks", write="duckdb")
        cur = duckdb.connect().execute(duck)
        rows = [list(r) for r in cur.fetchall()][:max_rows]
        return Rows([d[0] for d in cur.description], rows)


@pytest.fixture(scope="module")
def duck(compiled: Path) -> DuckExecutor:
    sql = (compiled / "sql" / "60_functions.sql").read_text(encoding="utf-8")
    head = f"CREATE OR REPLACE FUNCTION {JOIN_PATHS_FUNCTION}("
    [create] = [s for s in sql.split(";\n") if head in s]
    return DuckExecutor(create.split("\nRETURN\n", 1)[1].rstrip().rstrip(";"))


def test_the_compiled_function_holds_every_approved_step(
    duck: DuckExecutor, ctx: BuildContext
) -> None:
    out = duck.execute(tools.join_paths_sql(), None, 200, 10)
    assert out.rows == [
        [
            p.name,
            p.from_concept,
            p.to_concept,
            p.description,
            p.transform,
            p.max_depth,
            i,
            step,
        ]
        for p in sorted(ctx.kb.join_paths, key=lambda p: p.name)
        for i, step in enumerate(p.steps, 1)
    ]


def test_no_concept_name_holds_a_dot(ctx: BuildContext) -> None:
    """Revision 3, P4: a name holding a dot is a table, so no concept holds one."""
    ends = {c for p in ctx.kb.join_paths for c in (p.from_concept, p.to_concept)}
    assert [n for n in ends | {c.name for c in ctx.kb.concepts} if "." in n] == []


@pytest.mark.parametrize(
    ("ends", "expected"),
    [
        (("Claim", "ClaimRejection"), (False, [CLAIM])),
        (("ClaimRejection", "claim"), (False, [CLAIM])),
        (("pharma_demo.raw_3p.rxt_wkly", "Account"), (False, [EXPOSURE])),
        (("supply_demo.dbo.material", "SUPPLY_DEMO.dbo.BOM"), (False, [SUPPLIER])),
        (("Supplier", "PackagedProduct"), (True, [SUPPLIER, PACK])),
        (("SalesRep", "TherapeuticMarket"), (True, [REP, EXPOSURE, SHARE])),
        (("Claim", "Supplier"), None),
        ((" Claim", "ClaimRejection "), (False, [CLAIM])),
        (("  ", "Claim"), None),
        (("Nowhere", "Claim"), None),
    ],
    ids=[
        *("direct", "reversed", "table", "fabric", "chain-2", "chain-3", "none"),
        *("spaces", "only-spaces", "unknown"),
    ],
)
def test_join_path_follows_the_rule_over_the_compiled_layer(
    duck: DuckExecutor,
    ctx: BuildContext,
    ends: tuple[str, str],
    expected: tuple[bool, list[str]] | None,
) -> None:
    tool = tools.DatabricksTools(duck, (FakeError,))
    out = tool.uc_join_path({"from": ends[0], "to": ends[1]}, Ctx())
    paths = {p.name: p for p in ctx.kb.join_paths}
    assert out.meta.sql[0].rows_returned == sum(len(p.steps) for p in paths.values())
    if expected is None:
        assert (out.result, out.error) == (None, "no approved join path")
        return
    chained, names = expected
    chosen = [
        {
            "name": p.name,
            "from_concept": p.from_concept,
            "to_concept": p.to_concept,
            "description": p.description,
            "steps": [*p.steps],
            "transform": p.transform,
            "max_depth": p.max_depth,
        }
        for p in (paths[n] for n in names)
    ]
    head = {"from": ends[0], "to": ends[1], "chained": chained}
    assert (out.result, out.error) == ({**head, "paths": chosen}, None)


def _path(name: str, ends: str, *tables: str) -> ApprovedPath:
    """A made-up path: ``ends`` is its from and to concept, one letter each."""
    steps = tuple(f"c.s.{t}.id" for t in tables)
    return ApprovedPath(name, ends[0], ends[1], "", steps, None, None)


TIE = [
    _path("z start", "AM", "t1", "t2"),
    _path("b start", "AM", "t1", "t3"),
    _path("y end", "NB", "t2", "t9"),
    _path("c end", "NB", "t3", "t9"),
    _path("a end", "NB", "t2", "t8"),
]
DIRECT = [
    _path("z", "BA", "t1"),
    _path("m", "AX", "t1"),
    _path("n", "XB", "t1"),
    _path("a", "AB", "t2"),
]
LONG = [
    _path(f"p{i}", e, f"t{i}", f"t{i + 1}")
    for i, e in enumerate(["AX", "XY", "YZ", "ZB"])
]
CODE_POINT = [_path("a", "AB", "t1"), _path("B", "AB", "t2")]
ONCE = [_path("b", "XB", "t2"), _path("a", "AX", "t1", "t2")]
FOLD = [ApprovedPath("s", "Straße", "B", "", ("c.s.Maß.id",), None, None)]


@pytest.mark.parametrize(
    ("paths", "ends", "expected"),
    [
        (TIE, "AB", (True, ["b start", "c end"])),
        (DIRECT, "AB", (False, ["a", "z"])),
        (LONG, "AB", None),
        (LONG[1:], "XB", (True, ["p1", "p2", "p3"])),
        (DIRECT[3:], "AA", None),
        ([_path("p", "AB", "t1")], ("c.s.t1", "A"), (False, ["p"])),
        ([_path("p", "Aa", "t1"), *DIRECT], ("A", "a"), None),
        (DIRECT, ("c.s.t1", "C.S.T1"), None),
        (CODE_POINT, "AB", (False, ["B", "a"])),
        (ONCE, "AB", (True, ["a", "b"])),
        (FOLD, ("STRASSE", "b"), (False, ["s"])),
        (FOLD, ("c.s.MASS", "B"), (False, ["s"])),
    ],
    ids=[
        *("tie", "direct-first", "over-3", "chain-3", "concept-one-end", "table"),
        *("same-concept", "same-table", "code-point", "chain-once"),
        *("casefold-concept", "casefold-table"),
    ],
)
def test_choose_paths_applies_each_step_of_the_rule(
    paths: list[ApprovedPath],
    ends: Sequence[str],
    expected: tuple[bool, list[str]] | None,
) -> None:
    if expected is None:
        with pytest.raises(NoJoinPathError, match="no approved join path"):
            tools.choose_paths(paths, *ends)
        return
    chained, chosen = tools.choose_paths(paths, *ends)
    assert (chained, [p.name for p in chosen]) == expected
    assert len(set(chosen)) == len(chosen), "a chain never uses a path twice"


CUT = "the approved join paths were truncated"


@pytest.mark.parametrize(
    ("tool_input", "executor", "error"),
    [
        ({"from": "C"}, FakeExecutor(), "to is required"),
        ({"from": "C", "to": 3}, FakeExecutor(), "to must be a string"),
        (
            {"from": "C", "to": "x", "via": "y"},
            FakeExecutor(),
            "unknown input fields: via",
        ),
        ({"from": "C", "to": "x"}, FakeExecutor(fail="down"), "down"),
        ({"from": "C", "to": "x"}, FakeExecutor(Rows([], [], truncated=True)), CUT),
    ],
    ids=["missing", "type", "extra", "failed", "truncated"],
)
def test_a_bad_input_or_read_is_an_error(
    tool_input: dict[str, Any], executor: FakeExecutor, error: str
) -> None:
    out = tools.DatabricksTools(executor, (FakeError,)).uc_join_path(tool_input, Ctx())
    assert (out.result, out.error, len(executor.calls)) == (
        None,
        error,
        1 if error in {"down", CUT} else 0,
    )
