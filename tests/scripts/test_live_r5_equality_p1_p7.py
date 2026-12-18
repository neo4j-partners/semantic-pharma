"""Behavior of scripts/live/r5_equality_p1_p7.py with fake D, N and direct SQL
and no live call [contract 3.8, 3.9, seq M2, M3, S2]."""

import importlib.util
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.neo4j.tools import NeoTools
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
from pharma_settings.roles import Role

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
    "no meta.sql": (ROWS, ROWS, ROWS, False, "N failed before its statement ran"),
}


@pytest.mark.parametrize(("d", "n", "direct", "equal", "reason"), P7.values(), ids=P7)
def test_p7_compares_each_side_with_the_direct_result(
    d: ToolResult, n: ToolResult, direct: ToolResult, equal: bool, reason: str
) -> None:
    out = eq.run_p1_p7(
        _side({}, d), _side({}, n), _direct(direct), ROLES, DEFAULT_NAMES
    )
    p7 = out[len(ROLES) :]
    assert [(r.check, r.principal, r.set_name, r.keyed) for r in p7] == [
        ("P7", role.value, name, keyed)
        for name in SETS
        for keyed in (False, True)
        for role in ROLES
    ]
    assert {(r.equal, r.reason) for r in p7 if not r.keyed} == {(equal, reason)}
    # The same fakes answer the keyed calls, which need a direct row for a key.
    has_key = direct.error is None and bool(n.meta.sql)
    keyed = {(equal, reason)} if has_key else {(False, "no key to test")}
    assert {(r.equal, r.reason) for r in p7 if r.keyed} == keyed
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
        for key in (None, "k1")
        for given in [{"set_name": name} | ({"key": key} if key else {})]
        for call in (
            ("D", "uc_get_reference", given, role),
            ("N", "get_reference", given, role),
            ("direct", AUDIT_SQL, {"set_name": name, "key": key}, role),
        )
    ]


KEY = "FAKE-KEY-1"
ROLES3 = [Role.FIELD_SALES, Role.SUPPLY_PLANNER, Role.MARKET_ACCESS]
Rights = dict[Role, list[str | None] | None]
Seen = list[tuple[str, Role, str | None]]
COLUMNS = ["set_name", "key_value", "row_json"]


def _world(
    rights: Rights, seen: Seen, n_keyed: bool = True, keyed: Rights | None = None
) -> Any:  # noqa: ANN401
    """D, N and direct SQL over one made-up set: each role's key values, or None
    for a refused role, and ``keyed`` in their place for a keyed call. N ignores
    the key when ``n_keyed`` is False."""

    def answer(keys: list[str | None] | None, key: str | None, sql: bool) -> ToolResult:
        meta = _reference(sql=sql).meta
        if keys is None:
            return ToolResult(None, meta, f"SECRET permission denied on {KEY}")
        kept = [k for k in keys if key is None or (k or "").lower() == key.lower()]
        # A NULL key's row gets the set name "a", so it sorts first, ahead of the
        # key column, as the M2 sort would put it before a later set's rows.
        rows = [
            {
                "set_name": "s" if k is not None else "a",
                "key_value": k,
                "row_json": "{}",
            }
            for k in kept
        ]
        return ToolResult({"columns": COLUMNS, "rows": rows}, meta)

    def given(role: Role, key: str | None) -> list[str | None] | None:
        return (keyed or rights)[role] if key is not None else rights[role]

    def side(name: str) -> Any:  # noqa: ANN401
        def run(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
            if "reference" not in tool:
                return ToolResult({})
            key = tool_input.get("key")
            seen.append((name, role, key))
            used = key if name == "D" or n_keyed else None
            return answer(given(role, key), used, sql=name == "N")

        return run

    def direct(sql: str, params: Mapping[str, str | None], role: Role) -> ToolResult:
        seen.append(("direct", role, params["key"]))
        return answer(given(role, params["key"]), params["key"], sql=False)

    return side("D"), side("N"), direct


AGREE_ALL = {(True, AGREE)}
KEYED = {
    "matching fakes": (
        {r: ["FAKE-KEY-2", KEY] for r in ROLES3},
        True,
        KEY,
        AGREE_ALL,
    ),
    "N ignores the key": (
        {r: ["FAKE-KEY-2", KEY] for r in ROLES3},
        False,
        KEY,
        {(False, "N differs from the principal's direct result: row counts differ")},
    ),
    "the first principal refused, a later one with rows": (
        {Role.FIELD_SALES: None, Role.SUPPLY_PLANNER: [], Role.MARKET_ACCESS: [KEY]},
        True,
        KEY,
        AGREE_ALL,
    ),
    "no principal with a row": (
        {Role.FIELD_SALES: None, Role.SUPPLY_PLANNER: [], Role.MARKET_ACCESS: None},
        True,
        None,
        {(False, "no key to test")},
    ),
    "a NULL first row, a later key": (
        {r: [None, KEY] for r in ROLES3},
        True,
        KEY,
        AGREE_ALL,
    ),
    "an empty first key, a later principal's key": (
        {
            Role.FIELD_SALES: [""],
            Role.SUPPLY_PLANNER: ["", KEY],
            Role.MARKET_ACCESS: [],
        },
        True,
        KEY,
        AGREE_ALL,
    ),
    "only NULL or empty keys": (
        {
            Role.FIELD_SALES: [None, ""],
            Role.SUPPLY_PLANNER: [""],
            Role.MARKET_ACCESS: None,
        },
        True,
        None,
        {(False, "no key to test")},
    ),
}


@pytest.mark.parametrize(
    ("rights", "n_keyed", "key", "keyed"), KEYED.values(), ids=KEYED
)
def test_keyed_p7_runs_one_key_under_every_principal(
    rights: Rights, n_keyed: bool, key: str | None, keyed: set[tuple[bool, str]]
) -> None:
    seen: Seen = []
    d, n, direct = _world(rights, seen, n_keyed)
    out = eq.run_p1_p7(d, n, direct, ROLES3, DEFAULT_NAMES)
    p7 = out[len(ROLES3) :]
    assert {(r.equal, r.reason) for r in p7 if not r.keyed} == AGREE_ALL
    assert {(r.equal, r.reason) for r in p7 if r.keyed} == keyed
    assert len([r for r in p7 if r.keyed]) == len(SETS) * len(ROLES3)
    keyed_calls = [(name, role) for name, role, k in seen if k is not None]
    assert {k for _, _, k in seen} == {None, key}
    if key is not None:
        # D, N and the direct run, under every principal, for every set.
        each = [(s, role) for role in ROLES3 for s in ("D", "N", "direct")]
        assert sorted(keyed_calls) == sorted(len(SETS) * each)
    assert KEY not in repr(out)
    assert "SECRET" not in repr(out)


def test_the_source_principal_needs_a_keyed_direct_row() -> None:
    rights: Rights = {
        Role.FIELD_SALES: None,
        Role.SUPPLY_PLANNER: [KEY],
        Role.MARKET_ACCESS: [KEY],
    }
    # The keyed path returns nothing on D, N and direct alike for the source.
    keyed: Rights = rights | {Role.SUPPLY_PLANNER: []}
    seen: Seen = []
    d, n, direct = _world(rights, seen, keyed=keyed)
    out = eq.run_p1_p7(d, n, direct, ROLES3, DEFAULT_NAMES)
    found = {(r.principal, r.equal, r.reason) for r in out if r.keyed}
    assert found == {
        ("FIELD_SALES", True, AGREE),
        ("SUPPLY_PLANNER", False, eq.NO_SOURCE_ROWS),
        ("MARKET_ACCESS", True, AGREE),
    }
    assert (
        eq.NO_SOURCE_ROWS == "keyed direct result has no rows for the source principal"
    )
    assert KEY not in repr(out)


class RunnerError(Exception):
    """The fake warehouse's statement error."""


@dataclass
class Rows:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False


@dataclass(frozen=True)
class Principal:
    name: str


@dataclass(frozen=True)
class Ctx:
    principal: Principal


class NoGraph:
    """A warehouse set reads no graph."""

    def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        raise AssertionError(query)

    def write(self, query: str, params: Mapping[str, Any] | None = None) -> None:
        raise AssertionError(query)


@dataclass
class RefusingRunner:
    """Refuses every statement for one principal, with made-up rows for others."""

    refused: str

    def execute(
        self,
        sql: str,
        principal: Any,  # noqa: ANN401
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        if principal.name == self.refused:
            raise RunnerError(f"SECRET permission denied for {principal.name}")
        return Rows(["set_name", "key_value", "row_json"], [["s", "k1", "{}"]])


def test_a_refused_n_statement_is_stamped_and_compares_by_the_refusal_rule() -> None:
    names = {Role.FIELD_SALES: "sp-fake-refused", Role.SUPPLY_PLANNER: "sp-fake-ok"}
    warehouse = Warehouse(RefusingRunner(names[Role.FIELD_SALES]), (RunnerError,))
    tools = NeoTools(NoGraph(), warehouse=warehouse)
    n_results: list[tuple[Role, ToolResult]] = []

    def n(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        if tool != "get_reference":
            return ToolResult({})
        found = tools.get_reference(tool_input, Ctx(Principal(names[role])))
        n_results.append((role, found))
        return found

    def d(tool: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        if tool != "uc_get_reference":
            return ToolResult({})
        return REFUSED if role == Role.FIELD_SALES else ROWS

    def direct(sql: str, params: Mapping[str, str | None], role: Role) -> ToolResult:
        return REFUSED if role == Role.FIELD_SALES else ROWS

    out = eq.run_p1_p7(d, n, direct, list(names), DEFAULT_NAMES)
    refused = [r for role, r in n_results if role == Role.FIELD_SALES]
    assert refused
    for found in refused:
        [stamp] = found.meta.sql
        assert (found.error is not None, stamp.error is not None) == (True, True)
        assert stamp.principal == names[Role.FIELD_SALES]
    p7 = [r for r in out if r.check == "P7" and r.principal == "FIELD_SALES"]
    assert {(r.equal, r.reason) for r in p7} == {(True, AGREE)}
    assert all(r.equal for r in out if r.check == "P7")
