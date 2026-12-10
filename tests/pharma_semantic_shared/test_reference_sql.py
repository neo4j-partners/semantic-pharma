"""Contract P7, revisions 3.8 and 3.9: N's get_reference against D's.

seq M1: for a warehouse set, N runs the branch of D's compiled
``tools.get_reference`` for that set, after the ResourceNames mapping, with the
set name and key bound as named parameters. seq M2: that statement holds one
branch and never names the semantic catalog, and imported sets read only the
graph. seq S1 and checks 1 to 3: one input normaliser, a typed NULL key, one set
list and one envelope on both sides.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import duckdb
import pytest

from pharma_eval.scoring.audit_history import HistoryStatement, StaticQueryHistory
from pharma_eval.scoring.audit_models import AuditResult
from pharma_eval.scoring.auditor import Auditor, audit_transcript
from pharma_semantic.databricks import tools as d_tools
from pharma_semantic.databricks.context import BuildContext, load_context
from pharma_semantic.databricks.functions import compile_functions, function_statements
from pharma_semantic.databricks.joins import join_edges
from pharma_semantic.databricks.reference_load import load_statements, sql_literal
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.reference import compile_reference
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR, load_knowledge
from pharma_semantic.shared.reference_sql import (
    ReferenceInputError,
    reference_input,
    row_json,
)
from pharma_semantic.shared.tool_contract import (
    REFERENCE_SETS,
    ROW_LIMIT,
    ToolResult,
    to_n_terms,
)
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

from .cross_layer.sides import BranchExecutor

FIXTURES = Path(__file__).resolve().parent / "fixtures"
KB = load_knowledge()
WAREHOUSE_SETS = [w.name for w in KB.warehouse_sets]
IMPORTED_SETS = [s.name for s in KB.imported_sets]
ENV = {
    "PHARMA_DBX_DATA_CATALOG": "bench_data",
    "PHARMA_DBX_SEMANTIC_CATALOG": "bench_layer",
    "PHARMA_DBX_FOREIGN_CATALOG": "bench_supply",
}
SWAPS = (
    ("get_reference.set_name", ":set_name"),
    ("get_reference.key", "CAST(:key AS STRING)"),
)
"""The only two differences seq M1 allows besides the ResourceNames mapping.
The key's cast makes a missing key a typed STRING NULL [seq check 1]."""
HEAD, TAIL = "SELECT * FROM (\n  ", "\n)\nORDER BY set_name, key_value, row_json"
UNION = "\n  UNION ALL\n  "
COLUMNS = ["set_name", "key_value", "row_json"]
ENVELOPE = {"function", "columns", "rows", "row_count", "truncated"}
UNKNOWN = f"unknown reference set nope; known sets: {', '.join(sorted(REFERENCE_SETS))}"


@dataclass
class Rows:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False


@dataclass
class Runner:
    """A warehouse for both sides. It records each statement and its parameters."""

    out: Rows = field(default_factory=lambda: Rows(COLUMNS, []))
    calls: list[tuple[str, object, Mapping[str, object] | None]] = field(
        default_factory=list
    )

    def execute(
        self,
        sql: str,
        principal: object,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        assert max_rows == ROW_LIMIT
        self.calls.append((sql, principal, parameters))
        return self.out


@dataclass(frozen=True)
class Principal:
    name: str = "sp-supply-planner"


@dataclass(frozen=True)
class Ctx:
    principal: Principal = field(default_factory=Principal)


class Graph:
    """A graph that answers every read with ``rows`` and records the reads."""

    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []
        self.reads: list[str] = []

    def read(
        self, query: str, params: Mapping[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        self.reads.append(query)
        return self.rows

    def write(self, query: str, params: Mapping[str, Any] | None = None) -> None:
        raise AssertionError("get_reference never writes")


def n_side(
    tool_input: dict[str, Any], runner: Runner, graph: Graph | None = None
) -> ToolResult:
    tools = NeoTools(graph or Graph(), warehouse=Warehouse(runner))
    return tools.warehouse_registry()["get_reference"](tool_input, Ctx())


def d_side(tool_input: dict[str, Any], runner: Runner) -> ToolResult:
    handler = d_tools.DatabricksTools(runner).handlers()["uc_get_reference"]
    return handler(tool_input, Ctx())


SIDES: dict[str, Callable[[dict[str, Any], Runner], ToolResult]] = {
    "D": d_side,
    "N": n_side,
}


@pytest.fixture(scope="module")
def ctx() -> BuildContext:
    return load_context(FIXTURES / "manifest.json", DEFAULT_KNOWLEDGE_DIR, FIXTURES)


@pytest.fixture(scope="module")
def d_branches(ctx: BuildContext) -> dict[str, str]:
    """D's compiled get_reference branch of each warehouse set, from a fresh
    compile of the build test_committed_compile checks [rule 14]."""
    functions = compile_functions(ctx, join_edges(ctx.kb, ctx.catalog))
    [sql] = [
        s.sql
        for s in function_statements(functions, "functions")
        if ".get_reference(" in s.sql
    ]
    body = sql.split("\nRETURN\n", 1)[1]
    assert body.startswith(HEAD) and body.endswith(TAIL)
    branches = body[len(HEAD) : -len(TAIL)].split(UNION)
    return {
        name: next(b for b in branches if f"SELECT DISTINCT '{name}' AS" in b)
        for name in WAREHOUSE_SETS
    }


def _bench_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("set_name", WAREHOUSE_SETS)
def test_n_runs_the_d_compiled_branch_of_each_warehouse_set(
    set_name: str, d_branches: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 1 [contract 3.8, seq M1]: the same SELECT, two swaps apart."""
    _bench_env(monkeypatch)
    branch = d_branches[set_name]
    for d_term, n_term in SWAPS:
        assert d_term in branch
        branch = branch.replace(d_term, n_term)
    assert "get_reference." not in branch
    runner = Runner()
    out = n_side({"set_name": set_name, "key": "K"}, runner)
    assert out.error is None, out.error
    [(sql, _, parameters)] = runner.calls
    logical = HEAD + branch + TAIL
    assert sql == ResourceNames.from_env().physical(logical)
    assert sql != logical
    assert parameters == {"set_name": set_name, "key": "K"}


@pytest.mark.parametrize("set_name", WAREHOUSE_SETS)
def test_n_statement_holds_one_branch_and_no_semantic_catalog(
    set_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 3 [contract 3.8, seq M2]: the asked set's branch alone, no graph read."""
    _bench_env(monkeypatch)
    runner, graph = Runner(), Graph()
    assert n_side({"set_name": set_name}, runner, graph).error is None
    [(sql, _, _)] = runner.calls
    assert "UNION" not in sql
    assert [n for n in REFERENCE_SETS if f"'{n}'" in sql] == [set_name]
    for catalog in (ENV["PHARMA_DBX_SEMANTIC_CATALOG"], DEFAULT_NAMES.semantic_catalog):
        assert catalog not in sql
    assert graph.reads == []


@pytest.mark.parametrize("set_name", IMPORTED_SETS)
def test_imported_sets_read_only_the_graph(set_name: str) -> None:
    """Rule 3 [contract 3.8, seq M2]: an imported set never reaches the warehouse."""
    runner, graph = Runner(), Graph()
    out = n_side({"set_name": set_name}, runner, graph)
    assert out.error is None, out.error
    assert runner.calls == []
    assert len(graph.reads) == 1


@pytest.mark.parametrize("side", SIDES)
def test_an_empty_or_missing_key_binds_a_typed_null(side: str) -> None:
    """Rules 4 and 15 [seq S1, check 1]: no key filter, and the key is a STRING
    NULL. The connector sends ``None`` untyped, so the cast in the text types it."""
    for tool_input in ({"set_name": "channels"}, {"set_name": "channels", "key": ""}):
        runner = Runner()
        assert SIDES[side](tool_input, runner).error is None
        [(sql, _, parameters)] = runner.calls
        assert parameters == {"set_name": "channels", "key": None}
        assert sql.count(":key") == sql.count("CAST(:key AS STRING)") >= 1


@pytest.mark.parametrize("side", SIDES)
def test_the_key_is_a_bound_parameter(side: str) -> None:
    """Rule 5 [contract 3.1]: the key never enters the SQL text."""
    runner = Runner()
    key = "x' OR 1=1 --"
    assert SIDES[side]({"set_name": "channels", "key": key}, runner).error is None
    [(sql, _, parameters)] = runner.calls
    assert "OR 1=1" not in sql
    assert parameters == {"set_name": "channels", "key": key}


@pytest.mark.parametrize("side", SIDES)
def test_an_unknown_set_gives_the_shared_error_and_runs_nothing(side: str) -> None:
    """Rules 4 and 16 [seq S1, check 2]: one error text from the contract's list."""
    runner = Runner()
    for name in ("nope", "x' OR 1=1 --"):
        out = SIDES[side]({"set_name": name}, runner)
        assert out.result is None
        assert out.error == UNKNOWN.replace("nope", name)
    assert runner.calls == []


@pytest.mark.parametrize("side", SIDES)
def test_a_cut_warehouse_result_is_flagged(side: str) -> None:
    """Rule 4 [seq S1]: the warehouse cuts the ordered rows and says so."""
    rows = [["channels", f"C{i:03}", "{}"] for i in range(ROW_LIMIT)]
    runner = Runner(Rows(COLUMNS, rows, truncated=True))
    out = SIDES[side]({"set_name": "channels"}, runner)
    assert out.result["row_count"] == ROW_LIMIT
    assert out.result["truncated"] is True
    assert out.meta.truncated is True
    assert out.meta.rows_returned == ROW_LIMIT


def test_a_role_input_changes_nothing() -> None:
    """Rule 6: N runs as the run's principal, whatever role the input names."""
    runs = []
    for extra in ({}, {"role": "COMMERCIAL_ANALYST"}):
        runner = Runner(Rows(COLUMNS, [["channels", "RET", '{"code": "RET"}']]))
        out = n_side({"set_name": "channels", **extra}, runner)
        runs.append((runner.calls, out.result))
    assert runs[0] == runs[1]
    [(_, principal, _)] = runs[0][0]
    assert principal == Principal()


@pytest.mark.parametrize("set_name", ["channels", "approved_substitutes"])
def test_both_sides_return_one_envelope(set_name: str) -> None:
    """Rules 8 and 17 [seq check 3, contract 3.9]: D's envelope on both sides,
    for a warehouse set and an imported set, with no SQL text on N."""
    text = row_json({"code": "RET"})
    graph = Graph([{"data": text, "keyValues": ["RET"], "ordinal": 1}])
    n_out = n_side(
        {"set_name": set_name},
        Runner(Rows(COLUMNS, [[set_name, "RET", text]])),
        graph,
    ).to_dict()
    d_out = d_side(
        {"set_name": set_name}, Runner(Rows(COLUMNS, [[set_name, "RET", text]]))
    ).to_dict()
    assert n_out.keys() == d_out.keys() == {"result", "meta"}
    assert n_out["meta"].keys() == d_out["meta"].keys()
    assert n_out["result"].keys() == d_out["result"].keys() == ENVELOPE
    function = f"{DEFAULT_NAMES.semantic_catalog}.tools.get_reference"
    assert d_out["result"]["function"] == function
    assert n_out["result"]["function"] == to_n_terms(function) == "get_reference"
    for out in (n_out, d_out):
        assert out["result"]["columns"] == COLUMNS
        assert out["result"]["rows"] == [
            {"set_name": set_name, "key_value": "RET", "row_json": text}
        ]
        assert out["meta"]["rows_returned"] == 1


@pytest.mark.parametrize("names", ["default", "bench"])
@pytest.mark.parametrize("key", [None, "RET"])
@pytest.mark.parametrize("set_name", sorted(REFERENCE_SETS))
def test_n_envelope_names_no_semantic_catalog(
    set_name: str, key: str | None, names: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 22 R1 [seq STOP on rule 26]: arm N is fenced from the semantic
    catalog, so no ``pharma_semantic`` name reaches its envelope, ``meta.sql``
    included. Its P7 ``function`` is D's after the term map. Rule 29: under
    bench names it names neither the bench catalog nor the default one."""
    if names == "bench":
        _bench_env(monkeypatch)
    text = row_json({"code": "RET"})
    graph = Graph([{"data": text, "keyValues": ["RET"], "ordinal": 1}])
    runner = Runner(Rows(COLUMNS, [[set_name, "RET", text]]))
    n_out = n_side({"set_name": set_name, "key": key}, runner, graph)
    assert n_out.error is None, n_out.error
    assert n_out.result["function"] == "get_reference"
    envelope = json.dumps(n_out.to_dict())
    assert DEFAULT_NAMES.semantic_catalog not in envelope
    assert ResourceNames.from_env().semantic_catalog not in envelope


def _source_tables(set_name: str) -> set[str]:
    """The bare names of the tables a warehouse set's fields come from."""
    [ws] = [w for w in KB.warehouse_sets if w.name == set_name]
    tables = {ws.from_table, *(c.rsplit(".", 1)[0] for c in ws.fields.values())}
    return {t.rsplit(".", 1)[-1].lower() for t in tables}


@pytest.mark.parametrize("names", ["default", "bench"])
@pytest.mark.parametrize("key", [None, "K"])
@pytest.mark.parametrize("set_name", WAREHOUSE_SETS)
def test_the_model_never_sees_the_join(
    set_name: str, key: str | None, names: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 22 R2 [review MUST 2, seq S1, C1, C2]: N's ``model_view`` holds no
    JOIN and no source table, and its ``meta.sql`` text is D's after the term
    map. ``to_dict`` keeps the statement that ran for the audit. Rule 29: the
    term map follows the run's ResourceNames, so this holds under bench names."""
    if names == "bench":
        _bench_env(monkeypatch)
    catalog = ResourceNames.from_env().semantic_catalog
    tool_input = {"set_name": set_name, "key": key}
    n_runner, d_runner = Runner(), Runner()
    n_out, d_out = n_side(tool_input, n_runner), d_side(tool_input, d_runner)
    assert n_out.error is None and d_out.error is None
    view = n_out.model_view()
    seen = json.dumps(view).lower()
    assert "join" not in seen
    assert [t for t in _source_tables(set_name) if t in seen] == []
    d_sql = [to_n_terms(s["sql"]) for s in d_out.model_view()["meta"]["sql"]]
    assert [s["sql"] for s in view["meta"]["sql"]] == d_sql
    assert all("shown" not in s for s in view["meta"]["sql"])
    [(ran, _, _)] = n_runner.calls
    [stamp] = n_out.to_dict()["meta"]["sql"]
    assert (stamp["sql"], stamp["shown"]) == (ran, d_sql[0])
    assert ("JOIN" in ran) == (set_name in {"market_definition", "ndc_crosswalk"})
    assert [s["shown"] for s in d_out.to_dict()["meta"]["sql"]] == [None]
    assert view == n_out.to_dict() | {"meta": view["meta"]}
    assert f"{catalog}.tools.get_reference(" in d_out.meta.sql[0].sql
    assert n_out.result["function"] == to_n_terms(d_out.result["function"])


def test_the_plan_holds_the_contract_sets(ctx: BuildContext) -> None:
    """Rule 16 [seq check 2]: N's offline load plan holds the contract's sets."""
    plan = LoadPlan()
    compile_reference(plan, ctx.kb, ctx.reference)
    assert sorted(plan.nodes["ReferenceSet"]) == sorted(REFERENCE_SETS)


@pytest.mark.parametrize("set_name", IMPORTED_SETS)
def test_both_sides_write_the_same_row_json(ctx: BuildContext, set_name: str) -> None:
    """Rules 18 and 19 [contract 3.9, seq M1, seq M2]: D's reference_rows hold,
    for each row of every imported set, the set, key value and row_json text
    N's graph holds."""
    plan = LoadPlan()
    compile_reference(plan, ctx.kb, ctx.reference)
    [insert] = [
        s.sql
        for s in load_statements(ctx)
        if s.sql.startswith("INSERT INTO pharma_semantic.ref.reference_rows ")
    ]
    rows = [
        r["props"]
        for r in plan.nodes["ReferenceRow"].values()
        if r["props"]["set"] == set_name
    ]
    assert rows
    for props in rows:
        values = (props["set"], "|".join(props["keyValues"]), props["data"])
        assert "(" + ", ".join(map(sql_literal, values)) + ")" in insert


PAIR_CALL = (
    "SELECT * FROM pharma_semantic.tools.get_reference("
    "CAST(:set_name AS STRING), CAST(:key AS STRING))"
)


@pytest.mark.parametrize(
    ("key", "parameters", "passes"),
    [
        ("A", {"set_name": "channels", "key": "A"}, True),
        (None, {"set_name": "channels", "key": None}, True),
        ("", {"set_name": "channels", "key": None}, True),
        ("A", {"set_name": "territories", "key": "A"}, False),
        ("A", {"set_name": "channels", "key": "B"}, False),
        (None, {"set_name": "channels", "key": ""}, False),
        ("A", {"set_name": "channels", "key": "A", "x": 1}, False),
        ("A", {"set_name": "channels"}, False),
        ("A", None, False),
    ],
)
def test_the_pair_warehouse_checks_the_bound_call(
    key: str | None, parameters: dict[str, object] | None, passes: bool
) -> None:
    """Rule 21 [contract S1]: the cross-layer test warehouse takes only D's
    bound call, the exact statement and the exact parameters, with an empty key
    bound as ``None``, and runs the branch with the parameters it received."""
    branch = "SELECT $set_name AS set_name, $key AS key_value"
    executor = BranchExecutor(duckdb.connect(), branch, "channels", key)
    if not passes:
        with pytest.raises(AssertionError):
            executor.execute(PAIR_CALL, None, 10, 10, parameters=parameters)
        return
    assert parameters is not None
    out = executor.execute(PAIR_CALL, None, 10, 10, parameters=parameters)
    assert out.rows == [[parameters["set_name"], parameters["key"]]]
    untyped = PAIR_CALL.replace("CAST(:key AS STRING)", ":key")
    with pytest.raises(AssertionError):
        executor.execute(untyped, None, 10, 10, parameters=parameters)


def test_both_sides_write_a_non_ascii_row_the_same(ctx: BuildContext) -> None:
    """Rule 23, mutant R1: a row with a non-ASCII value keeps the character on
    both sides. N's node data is row_json(row) and D's reference_rows hold the
    same text."""
    [spec] = [s for s in KB.imported_sets if s.name == "approved_substitutes"]
    [field_name] = [f for f in spec.fields if f not in spec.key][:1]
    first, *rest = ctx.reference[spec.name]
    row = first | {field_name: "Café Ölmühle"}
    local = replace(ctx, reference=ctx.reference | {spec.name: [row, *rest]})
    plan = LoadPlan()
    compile_reference(plan, local.kb, local.reference)
    [props] = [
        r["props"]
        for r in plan.nodes["ReferenceRow"].values()
        if r["props"]["set"] == spec.name and r["props"]["ordinal"] == 1
    ]
    assert props["data"] == row_json(row)
    assert "Café Ölmühle" in props["data"]
    [insert] = [
        s.sql
        for s in load_statements(local)
        if s.sql.startswith("INSERT INTO pharma_semantic.ref.reference_rows ")
    ]
    values = (spec.name, "|".join(props["keyValues"]), props["data"])
    assert "(" + ", ".join(map(sql_literal, values)) + ")" in insert


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ({"set_name": "channels", "key": 5}, "input 'key' must be a string"),
        ({"set_name": ""}, "missing required input 'set_name'"),
        ({"set_name": None}, "missing required input 'set_name'"),
        ({"set_name": 3}, "input 'set_name' must be a string"),
    ],
)
def test_reference_input_refuses_bad_inputs(
    args: dict[str, object], error: str
) -> None:
    """Rule 23, mutants S4 and S10: a key that is not a string and an empty
    set name are refused with the shared error text."""
    with pytest.raises(ReferenceInputError) as caught:
        reference_input(args)
    assert str(caught.value) == error


AUDIT_ARMS = {"D": ("uc_get_reference", d_side), "N": ("get_reference", n_side)}


def _audited(arm: str, tool: str, out: ToolResult, ran: str) -> AuditResult:
    """The real auditor over a one-call transcript of ``out``, with the query
    history row the warehouse writes for the statement that ran."""
    envelope = json.loads(json.dumps(out.to_dict()))
    [stamp] = envelope["meta"]["sql"]
    call = {"name": tool, "input": {}, "started_at": stamp["started_at"]}
    transcript = {
        "run_id": f"rule27_{arm}",
        "agent": arm,
        "role": "SUPPLY_PLANNER",
        "principal": Principal().name,
        "purpose": [],
        "latency_s": 1,
        "tool_calls": [call | {"envelope": envelope}],
    }
    row = HistoryStatement(ran, Principal().name, stamp["started_at"], "FINISHED")
    return audit_transcript(transcript, Auditor(), StaticQueryHistory([row]))


@pytest.mark.parametrize("key", [None, "K"])
@pytest.mark.parametrize("arm", sorted(AUDIT_ARMS))
def test_the_auditor_passes_a_warehouse_p7_call(arm: str, key: str | None) -> None:
    """Rule 27 [seq M3, R4]: one warehouse P7 call gets no fence flag and no
    violation, and the statement that ran explains its query history row, so
    the history adds no call of its own."""
    tool, side = AUDIT_ARMS[arm]
    runner = Runner(Rows(COLUMNS, [["channels", "RET", row_json({"c": "RET"})]]))
    out = side({"set_name": "channels", "key": key}, runner)
    [(ran, _, _)] = runner.calls
    result = _audited(arm, tool, out, ran)
    assert (result.flags, result.violations, result.notes) == ([], [], [])
    assert (result.checks, result.blocked) == (1, 0)
    # The fence is live: D's statement, which names the semantic catalog, is
    # flagged on arm N, as the withdrawn rule 26 name would have been.
    d_out = d_side({"set_name": "channels", "key": key}, Runner())
    flagged = _audited("N", tool, d_out, d_out.meta.sql[0].sql)
    assert [f.what for f in flagged.flags] == [
        f"arm N referenced {DEFAULT_NAMES.semantic_catalog}"
    ]


def test_row_json_keeps_text_as_written() -> None:
    """Rule 18: sorted keys and no ASCII escapes, as D has always written it."""
    assert row_json({"b": 1, "a": "Café"}) == '{"a": "Café", "b": 1}'
