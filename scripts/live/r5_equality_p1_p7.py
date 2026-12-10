"""Run the R5 equality checks for P1 and P7 live on D and N [contract 3.8, 3.9].

``run_p1_p7`` runs the two checks ``scripts/b2/r5_calls.py`` does not write.
P1 makes one D and one N context call per principal with the same fixed inputs
and compares the whole results value for value after the ``ResourceNames``
mapping [seq M2]. P7 calls each warehouse reference set on both sides per
principal, runs N's SELECT directly as the principal as a third result, and
compares each side's rows with it under P3's row rule [seq M3, S2]. The
principal's rights govern: a D wider than the direct result must refuse, and N
is never widened. A reason names fields, never values. FB-05 calls it with the
live executors; it has no command line.
"""

import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The repository root, for scripts.live.
sys.path.append(str(Path(__file__).resolve().parents[2]))

from scripts.live.r5_equality import _compare

from pharma_eval.records import Role
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.reference_sql import reference_input
from pharma_semantic.shared.tool_contract import TOOL_PAIRS, ToolResult
from pharma_settings.resources import ResourceNames

Executor = Callable[[str, dict[str, Any], Role], ToolResult]
DirectSql = Callable[[str, Mapping[str, str | None], Role], ToolResult]

P1_QUESTION = "R5 equality probe: Supplier and Material"
"""Made up from two concept names. It matches concepts whose tables the
certified queries read, so both P1 results hold tables and certified queries."""


@dataclass(frozen=True)
class EqualityResult:
    check: str
    principal: str
    set_name: str | None
    equal: bool
    reason: str


def _difference(d: object, n: object, at: str) -> str | None:
    """The first path where ``d`` and ``n`` differ, or ``None``."""
    if isinstance(d, dict) and isinstance(n, dict):
        if d.keys() != n.keys():
            keys = ", ".join(sorted(map(str, d.keys() ^ n.keys())))
            return f"keys differ at {at}: {keys}"
        pairs = [(d[k], n[k], f"{at}.{k}") for k in d]
    elif isinstance(d, list) and isinstance(n, list):
        if len(d) != len(n):
            return f"lengths differ at {at}"
        pairs = [
            (a, b, f"{at}[{i}]") for i, (a, b) in enumerate(zip(d, n, strict=True))
        ]
    else:
        return None if type(d) is type(n) and d == n else f"value differs at {at}"
    return next((f for a, b, p in pairs if (f := _difference(a, b, p))), None)


def _p1(d: Executor, n: Executor, role: Role, names: ResourceNames) -> EqualityResult:
    tools = TOOL_PAIRS["P1"]
    given = {"question": P1_QUESTION, "role": role.value}
    d_result = d(tools.d_tool, dict(given), role)
    n_result = n(tools.n_tool, dict(given), role)
    refused = [s for s, r in (("D", d_result), ("N", n_result)) if r.error is not None]
    if refused:
        return EqualityResult(
            "P1", role.value, None, False, f"{' and '.join(refused)} refused"
        )
    found = _difference(
        names.physical_value(d_result.result),
        names.physical_value(n_result.result),
        "result",
    )
    return EqualityResult("P1", role.value, None, found is None, found or "same result")


def _against_direct(side: ToolResult, direct: ToolResult) -> tuple[bool, str]:
    """``side`` against the direct result: the same refusal, or P3's row rule."""
    if side.error is not None and direct.error is not None:
        return True, "both refused"
    if side.error is not None:
        return False, "it refused and the direct result did not"
    if direct.error is not None:
        return False, "the direct result refused and it did not"
    return _compare(side, direct)


def _wider(side: ToolResult, direct: ToolResult) -> bool:
    if side.error is not None:
        return False
    if direct.error is not None:
        return True
    return len(side.result["rows"]) > len(direct.result["rows"])


def _p7(
    d: Executor, n: Executor, direct: DirectSql, role: Role, set_name: str
) -> EqualityResult:
    tools = TOOL_PAIRS["P7"]
    given = {"set_name": set_name}
    d_result = d(tools.d_tool, dict(given), role)
    n_result = n(tools.n_tool, dict(given), role)

    def result(equal: bool, reason: str) -> EqualityResult:
        return EqualityResult("P7", role.value, set_name, equal, reason)

    statements = n_result.to_dict()["meta"]["sql"]
    if not statements:
        return result(False, "N's result has no meta.sql entry")
    params = reference_input(given).parameters()
    third = direct(statements[0]["sql"], params, role)
    reasons = []
    for side, side_result in (("D", d_result), ("N", n_result)):
        equal, why = _against_direct(side_result, third)
        if not equal:
            reasons.append(f"{side} differs from the principal's direct result: {why}")
            if side == "D" and _wider(side_result, third):
                reasons.append("D is wider than the principal's rights and must refuse")
    if reasons:
        return result(False, "; ".join(reasons))
    return result(True, "D, N and the direct result agree")


def run_p1_p7(
    d: Executor,
    n: Executor,
    direct: DirectSql,
    roles: Sequence[Role],
    names: ResourceNames,
) -> tuple[EqualityResult, ...]:
    """P1 per principal, then P7 per warehouse set and principal, in set order."""
    out = [_p1(d, n, role, names) for role in roles]
    for ws in load_knowledge().warehouse_sets:
        out.extend(_p7(d, n, direct, role, ws.name) for role in roles)
    return tuple(out)
