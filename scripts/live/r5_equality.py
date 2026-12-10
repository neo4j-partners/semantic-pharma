"""Run the R5 equality calls live on D and N, arms.md rule 10 [contract M2].

``run_equality`` runs each call ``scripts/questions/r5_calls.py`` wrote on both sides
under each principal and compares the results. A P3 call takes the principal's
role as its ``role`` input. Equal means the same refusal on both sides, whatever
its text, or the same rows under the row rule: both sides' rows sorted by every
output column and cut at the same cap, integers, strings, dates and ``None``
exactly equal, and a number that is a ``Decimal`` or a ``float`` on either side
within a relative 1e-9 [contract 3.3]. Two values are equal when they are equal
as the model sees them, that is, as JSON: a numpy array and a list with the same
items are equal, and so are a numpy number and its Python value. Each side's
cells, D, N and the direct result alike, pass through ``plain_value`` before the
sort [seq fix-scope ruling (b)]. A reason names columns, never values or error
text. ``run_equality`` raises ``CoverageError`` when no P3 call filters on a
computed dimension. FB-05 calls it with the live executors; it has no command
line.
"""

import math
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

# The repository root, for scripts.questions.
sys.path.append(str(Path(__file__).resolve().parents[2]))

from scripts.questions.r5_calls import R5Call, is_column

from pharma_eval.agent.sql_backends import plain_value
from pharma_eval.records import Role
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.tool_contract import ROW_LIMIT, ToolResult

Executor = Callable[[str, dict[str, Any], Role], ToolResult]


class CoverageError(ValueError):
    """No P3 call filters on a computed dimension, so the calls miss rule 10."""


@dataclass(frozen=True)
class EqualityResult:
    call_id: str
    principal: str
    equal: bool
    reason: str


def read_calls(path: Path) -> list[R5Call]:
    """The calls file ``r5_calls.write`` wrote. A missing file raises."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [R5Call(**entry) for entry in data["calls"]]


def _filters_computed(calls: Sequence[R5Call]) -> bool:
    """Whether a P3 call filters on a dimension that is not a raw column."""
    # The calls read only names and dimensions, which no as-of date changes.
    specs = load_metric_specs(datetime.now(UTC).date().isoformat())
    for call in calls:
        if call.pair != "P3":
            continue
        exprs = {d.name: d.expr for d in specs[call.input["metric"]].dimensions}
        if any(
            not is_column(exprs[f["column"]]) for f in call.input.get("filters", [])
        ):
            return True
    return False


def _key(value: object) -> tuple[bool, object]:
    return (value is None, value)


def _same(a: object, b: object) -> bool:
    numbers = (int, float, Decimal)
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, numbers) and isinstance(b, numbers):
        if isinstance(a, int) and isinstance(b, int):
            return a == b
        return math.isclose(float(a), float(b), rel_tol=1e-9)
    return a == b


def _sorted(rows: list[dict[str, Any]], columns: list[str]) -> list[dict[str, Any]]:
    plain = [{c: plain_value(v) for c, v in row.items()} for row in rows]
    by = sorted(plain, key=lambda row: [_key(row[c]) for c in columns])
    return by[:ROW_LIMIT]


def _compare(d: ToolResult, n: ToolResult) -> tuple[bool, str]:
    if d.error is not None or n.error is not None:
        if d.error is not None and n.error is not None:
            return True, "both refused"
        return False, "only D refused" if d.error is not None else "only N refused"
    columns = list(d.result["columns"])
    if set(columns) != set(n.result["columns"]):
        differ = sorted(set(columns) ^ set(n.result["columns"]))
        return False, f"columns differ: {', '.join(differ)}"
    d_rows = _sorted(d.result["rows"], columns)
    n_rows = _sorted(n.result["rows"], columns)
    if len(d_rows) != len(n_rows):
        return False, "row counts differ"
    for d_row, n_row in zip(d_rows, n_rows, strict=True):
        for column in columns:
            if not _same(d_row[column], n_row[column]):
                return False, f"column {column} differs"
    return True, "same rows"


def run_equality(
    calls: Sequence[R5Call], d: Executor, n: Executor, roles: Sequence[Role]
) -> tuple[EqualityResult, ...]:
    """One result per call and principal, in call order."""
    if not _filters_computed(calls):
        raise CoverageError("no P3 call filters on a computed dimension")
    out: list[EqualityResult] = []
    for call in calls:
        for role in roles:
            given = call.input | ({"role": role.value} if call.pair == "P3" else {})
            d_result = d(call.d_tool, dict(given), role)
            n_result = n(call.n_tool, dict(given), role)
            equal, reason = _compare(d_result, n_result)
            out.append(EqualityResult(call.id, role.value, equal, reason))
    return tuple(out)
