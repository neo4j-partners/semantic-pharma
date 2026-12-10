"""Unity Catalog rejects an aggregate that mixes a function input with a table
column (AGGREGATE_FUNCTION_MIXED_OUTER_LOCAL_REFERENCES). DuckDB accepts it, so
the DuckDB tests cannot catch it. These tests read the compiled SQL instead.

A UC SQL function body reads an input as ``<function>.<input>``, an outer
reference. Every body here qualifies its inputs that way, so an aggregate whose
arguments name ``<function>.<input>`` is the pattern UC rejects.
"""

from __future__ import annotations

import re
from typing import Any

from pharma_semantic.databricks import functions
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.joins import join_edges

_AGGREGATE = re.compile(
    r"\b(?:MAX|MIN|SUM|AVG|COUNT|COUNT_IF|COLLECT_LIST|COLLECT_SET|ARRAY_AGG"
    r"|MIN_BY|MAX_BY|ANY_VALUE|FIRST|FIRST_VALUE|LAST|LAST_VALUE|BOOL_AND|BOOL_OR"
    r"|EVERY|SOME|STRING_AGG|LISTAGG|MEDIAN|MODE|PERCENTILE\w*|STDDEV\w*"
    r"|VARIANCE|VAR_\w+)\s*\(",
    re.IGNORECASE,
)


def _arguments(text: str, start: int) -> str:
    """The text inside the parentheses that open just before ``start``."""
    depth = 1
    for end in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[end], 0)
        if depth == 0:
            return text[start:end]
    raise AssertionError(f"unbalanced parentheses after {text[start - 20 : start]!r}")


def mixed_aggregates(fn: functions.UcFunction) -> list[str]:
    """Each aggregate call in ``fn``'s body whose arguments read an input."""
    inputs = re.compile(
        rf"\b{fn.name}\s*\.\s*(?:{'|'.join(p.name for p in fn.params)})\b",
        re.IGNORECASE,
    )
    found = []
    for call in _AGGREGATE.finditer(fn.body):
        arguments = _arguments(fn.body, call.end())
        if fn.params and inputs.search(arguments):
            found.append(" ".join(f"{call.group(0)}{arguments})".split()))
    return found


def _all_functions(ctx: BuildContext) -> list[functions.UcFunction]:
    edges = join_edges(ctx.kb, ctx.catalog)
    return [
        *functions.compile_functions(ctx, edges),
        functions.docs_function(),
        functions.join_paths_function(ctx),
    ]


def test_the_check_finds_the_shape_uc_rejects() -> None:
    old = functions.UcFunction(
        name="check_policy",
        params=(functions.FunctionParam("role", "STRING", True, "string"),),
        returns=(("role", "STRING"),),
        comment="",
        body=(
            "SELECT MAX(CASE WHEN UPPER(r.role) = UPPER(TRIM(check_policy.role))"
            " THEN r.role END) AS role FROM pharma_semantic.ref.roles AS r"
        ),
    )
    assert mixed_aggregates(old) == [
        "MAX(CASE WHEN UPPER(r.role) = UPPER(TRIM(check_policy.role)) THEN r.role END)"
    ]


def test_no_function_aggregates_an_input(ctx: BuildContext) -> None:
    found = {fn.name: mixed_aggregates(fn) for fn in _all_functions(ctx)}
    assert {name: calls for name, calls in found.items() if calls} == {}


def test_governance_functions_have_no_aggregate(plan: dict[str, Any]) -> None:
    statements = [
        step["sql"]
        for step in plan["steps"]
        if step["section"] == "governance" and step["kind"] == "sql"
    ]
    assert statements
    assert [sql for sql in statements if _AGGREGATE.search(sql)] == []
