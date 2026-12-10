"""Behavior of scripts/live/r5_equality_p1_p7.py with fake D, N and direct SQL
and no live call [contract 3.8, 3.9, seq M2, M3, S2]."""

import importlib.util
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pharma_eval.records import Role
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.concept_match import concept_terms, match_concepts
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.reference_sql import uc_table
from pharma_semantic.shared.tool_contract import (
    Platform,
    SqlStatement,
    ToolMeta,
    ToolResult,
)
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/live/r5_equality_p1_p7.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("r5_equality_p1_p7", _SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


eq = _load()
ROLES = [Role.FIELD_SALES, Role.SUPPLY_PLANNER]
SETS = [ws.name for ws in load_knowledge().warehouse_sets]
AUDIT_SQL = "SELECT 'audit' AS set_name"
SHOWN_SQL = "SELECT * FROM get_reference(:set_name, :key)"


def _reference(*keys: str, sql: bool = False) -> ToolResult:
    rows = [{"set_name": "s", "key_value": k, "row_json": "{}"} for k in keys]
    statements = [SqlStatement(Platform.DATABRICKS, AUDIT_SQL, shown=SHOWN_SQL)]
    return ToolResult(
        result={"columns": ["set_name", "key_value", "row_json"], "rows": rows},
        meta=ToolMeta(sql=statements if sql else []),
    )


ROWS = _reference("k1")
REFUSED = ToolResult(None, error="SECRET permission denied on k1")


def _side(p1: Any, p7: ToolResult) -> Any:  # noqa: ANN401
    def run(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        return p7 if "reference" in tool else ToolResult(result=p1)

    return run


def _direct(result: ToolResult) -> Any:  # noqa: ANN401
    return lambda sql, params, role: result


N_ROWS = _reference("k1", sql=True)


def test_the_p1_question_reaches_tables_and_certified_queries() -> None:
    kb = load_knowledge()
    concepts = match_concepts(concept_terms(kb), eq.P1_QUESTION, "SUPPLY_PLANNER")
    assert concepts
    tables = {
        uc_table(m.table) for c in kb.concepts if c.name in concepts for m in c.maps_to
    }
    assert tables
    assert [q.name for q in load_certified() if tables & set(q.tables)]


DEV = ResourceNames(data_catalog="dev_pharma_demo")
TABLE = {"table": "pharma_demo.core.product", "comment": "Products"}
P1 = {
    "equal": (
        {"tables": [TABLE]},
        {"tables": [TABLE]},
        DEFAULT_NAMES,
        True,
        "same result",
    ),
    "same keys, other value": (
        {"tables": [TABLE]},
        {"tables": [TABLE | {"comment": "SECRET"}]},
        DEFAULT_NAMES,
        False,
        "value differs at result.tables[0].comment",
    ),
    "equal after the mapping": (
        {"tables": [{"table": "dev_pharma_demo.core.product"}]},
        {"tables": [{"table": "pharma_demo.core.product"}]},
        DEV,
        True,
        "same result",
    ),
    "unequal without the mapping": (
        {"tables": [{"table": "dev_pharma_demo.core.product"}]},
        {"tables": [{"table": "pharma_demo.core.product"}]},
        DEFAULT_NAMES,
        False,
        "value differs at result.tables[0].table",
    ),
    "other keys": (
        {"tables": [], "policies": []},
        {"tables": [], "platforms": []},
        DEFAULT_NAMES,
        False,
        "keys differ at result: platforms, policies",
    ),
    "other lengths": (
        {"tables": [TABLE]},
        {"tables": [TABLE, TABLE]},
        DEFAULT_NAMES,
        False,
        "lengths differ at result.tables",
    ),
    "int against string": (
        {"n": 1},
        {"n": "1"},
        DEFAULT_NAMES,
        False,
        "value differs at result.n",
    ),
}


@pytest.mark.parametrize(("d", "n", "names", "equal", "reason"), P1.values(), ids=P1)
def test_p1_compares_the_whole_result_after_the_mapping(
    d: Any,  # noqa: ANN401
    n: Any,  # noqa: ANN401
    names: ResourceNames,
    equal: bool,
    reason: str,
) -> None:
    out = eq.run_p1_p7(_side(d, ROWS), _side(n, N_ROWS), _direct(ROWS), ROLES, names)
    p1 = out[: len(ROLES)]
    assert [(r.check, r.principal, r.set_name) for r in p1] == [
        ("P1", role.value, None) for role in ROLES
    ]
    assert {(r.equal, r.reason) for r in p1} == {(equal, reason)}
    assert "SECRET" not in reason


def test_a_p1_refusal_is_a_difference() -> None:
    d = _side({}, ROWS)

    def n(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        return REFUSED

    out = eq.run_p1_p7(d, n, _direct(ROWS), [Role.FIELD_SALES], DEFAULT_NAMES)
    assert (out[0].equal, out[0].reason) == (False, "N refused")


AGREE = "D, N and the direct result agree"
D_WIDE = (
    "D differs from the principal's direct result: row counts differ; "
    "D is wider than the principal's rights and must refuse"
)
P7 = {
    "all three equal": (ROWS, N_ROWS, ROWS, True, AGREE),
    "all three refuse": (
        REFUSED,
        ToolResult(None, _reference(sql=True).meta, "x"),
        REFUSED,
        True,
        AGREE,
    ),
    "D wider": (
        _reference("k1", "k2"),
        _reference("k1", sql=True),
        ROWS,
        False,
        D_WIDE,
    ),
    "D answers where the principal is refused": (
        ROWS,
        ToolResult(None, _reference(sql=True).meta, "SECRET"),
        REFUSED,
        False,
        "D differs from the principal's direct result: the direct result refused "
        "and it did not; D is wider than the principal's rights and must refuse",
    ),
    "N wider": (
        ROWS,
        _reference("k1", "k2", sql=True),
        ROWS,
        False,
        "N differs from the principal's direct result: row counts differ",
    ),
    "N's rows differ": (
        ROWS,
        _reference("k2", sql=True),
        ROWS,
        False,
        "N differs from the principal's direct result: column key_value differs",
    ),
    "D refuses where the principal is not": (
        REFUSED,
        _reference("k1", sql=True),
        ROWS,
        False,
        "D differs from the principal's direct result: it refused and the direct "
        "result did not",
    ),
    "no meta.sql": (ROWS, ROWS, ROWS, False, "N's result has no meta.sql entry"),
}


@pytest.mark.parametrize(("d", "n", "direct", "equal", "reason"), P7.values(), ids=P7)
def test_p7_compares_each_side_with_the_direct_result(
    d: ToolResult, n: ToolResult, direct: ToolResult, equal: bool, reason: str
) -> None:
    out = eq.run_p1_p7(
        _side({}, d), _side({}, n), _direct(direct), ROLES, DEFAULT_NAMES
    )
    p7 = out[len(ROLES) :]
    assert [(r.check, r.principal, r.set_name) for r in p7] == [
        ("P7", role.value, name) for name in SETS for role in ROLES
    ]
    assert {(r.equal, r.reason) for r in p7} == {(equal, reason)}
    assert "widen" not in reason
    assert "SECRET" not in reason
    assert "k1" not in reason


def test_the_calls_and_the_direct_sql() -> None:
    seen: list[tuple[str, str, Any, Role]] = []

    def side(name: str) -> Any:  # noqa: ANN401
        def run(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
            seen.append((name, tool, tool_input, role))
            return _reference("k1", sql=True) if "reference" in tool else ToolResult({})

        return run

    def direct(sql: str, params: Mapping[str, str | None], role: Role) -> ToolResult:
        seen.append(("direct", sql, dict(params), role))
        return ROWS

    out = eq.run_p1_p7(
        side("D"), side("N"), direct, [Role.MARKET_ACCESS], DEFAULT_NAMES
    )
    assert all(r.equal for r in out)
    role = Role.MARKET_ACCESS
    p1 = {"question": eq.P1_QUESTION, "role": "MARKET_ACCESS"}
    assert seen[:2] == [
        ("D", "uc_get_context", p1, role),
        ("N", "get_context", p1, role),
    ]
    assert seen[2:] == [
        call
        for name in SETS
        for call in (
            ("D", "uc_get_reference", {"set_name": name}, role),
            ("N", "get_reference", {"set_name": name}, role),
            ("direct", AUDIT_SQL, {"set_name": name, "key": None}, role),
        )
    ]
