"""neo-layer-5 rule 1, steps.md "P2 names usable": every ``object`` and
``references`` name N's P2 gives for an FK in the load plan is accepted by N's
describe_object and join_path, and by run_sql, which reads every such table."""

from __future__ import annotations

import functools
from collections.abc import Iterable

import pytest
from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from tests._sql_fakes import FakeSqlBackend

from pharma_eval.tool_context import AttemptContext
from pharma_eval.tools.warehouse import make_run_sql
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.neo4j import cypher
from pharma_semantic.neo4j.build import BuildInputs, build_plan
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge_policy import split_column
from pharma_semantic.shared.tags_constraints import tags_and_constraints
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

from ..pharma_semantic_databricks.conftest import PlanGraph
from .tools.conftest import ok

FK = tuple[str, str]


@pytest.fixture(scope="module")
def graph(module_inputs: BuildInputs) -> PlanGraph:
    return PlanGraph(build_plan(module_inputs))


@pytest.fixture(scope="module")
def tools(module_inputs: BuildInputs, graph: PlanGraph) -> NeoTools:
    shared = functools.partial(tags_and_constraints, module_inputs.kb)
    return NeoTools(graph, tags_of=shared)


@pytest.fixture(scope="module")
def fks(tools: NeoTools, graph: PlanGraph) -> list[FK]:
    """Each FK P2 gives for a plan table, as its (object, references)."""
    p2s = [ok(tools.describe_object({"object": t})) for t in graph.nodes("Table")]
    cs = [(p["object"], c) for p in p2s for c in p["constraints"]]
    out = [(o, c["references"]) for o, c in cs if c["type"] == "FOREIGN KEY"]
    assert out, "the plan holds no FK, so the walk checks nothing"
    return out


def _names(fks: list[FK]) -> list[str]:
    return sorted({n for fk in fks for n in fk})


def _reads(steps: Iterable[str]) -> set[str]:
    return {split_column(step)[0] for step in steps}


def _skips(fks: Iterable[FK], reads: Iterable[set[str]]) -> set[FK]:
    """The FKs whose tables no approved path links, alone or in a chain."""
    nets: list[set[str]] = []  # the tables each chain of approved paths links
    for r in reads:
        nets = [c for c in nets if not c & r] + [r.union(*(c for c in nets if c & r))]
    return {fk for fk in fks if not any(set(fk) <= c for c in nets)}


def test_the_skip_walk_links_tables_through_a_chain() -> None:
    """steps.md Lane B dbx-layer-5 review, SHOULD 1: a and c share no path, but
    the a-b and b-c paths chain them, both ways; b-c also bridges to c-f. d and a
    share no chain, and no path reads z, so those FKs are skipped."""
    reads = [{"a", "b"}, {"c", "f"}, {"b", "c"}, {"d", "e"}]
    fks = [("a", "c"), ("c", "a"), ("a", "f"), ("a", "d"), ("a", "z")]
    assert _skips(fks, reads) == _skips(fks, reads[::-1]) == {("a", "d"), ("a", "z")}


def test_describe_object_finds_every_p2_name(tools: NeoTools, fks: list[FK]) -> None:
    for name in _names(fks):
        p2 = ok(tools.describe_object({"object": name}))
        assert (p2["found"], p2["type"], p2["object"]) == (True, "TABLE", name)


def test_join_path_finds_the_paths_that_read_each_p2_name(
    tools: NeoTools, graph: PlanGraph, fks: list[FK], module_inputs: BuildInputs
) -> None:
    """Contract 3.6, seq's SHOULD: skip only an FK no approved path or chain links.
    The skip groups have no chain-length bound on purpose, so an FK that only a
    chain longer than P4's limit links fails this test instead of being skipped."""
    paths = graph.read(cypher.query(cypher.TOOLS_FILE, "join_paths"))
    hits = [(n, p) for p in paths for n in _reads(p["steps"]) if n in _names(fks)]
    asks = [(n, p["to_concept"], {p["name"]}) for n, p in hits]
    yaml = {j.name: _reads(j.steps) for j in module_inputs.kb.join_paths}
    skip = _skips(fks, yaml.values())
    fk_asks = [(a, b, {j for j, r in yaml.items() if {a, b} <= r}) for a, b in fks]
    assert skip == {
        ("pharma_demo.core.prescriber", "pharma_demo.core.territory"),
        ("pharma_demo.raw_3p.clmlns_adj", "pharma_demo.core.payer_spine"),
        ("pharma_demo.raw_3p.clmlns_adj", "pharma_demo.core.product"),
        ("pharma_demo.raw_3p.rxt_wkly", "pharma_demo.core.product"),
    }
    for start, end, want in asks + [ask for ask in fk_asks if ask[:2] not in skip]:
        out = ok(tools.join_path({"from": start, "to": end}))
        names = {p["name"] for p in out["paths"]}
        assert not (want and out["chained"]) and want <= names, start


def test_run_sql_reads_every_p2_name(fks: list[FK]) -> None:
    backend = FakeSqlBackend(Platform.DATABRICKS)
    principal = Principal(role=Role.SUPPLY_PLANNER, name="sp-test-supply-planner")
    run_sql = make_run_sql(backend, principal, arm="N")
    context = AttemptContext(
        "t_N_Q1_r1",
        principal.role.value,
        (),
        Platform.DATABRICKS.value,
        principal.name,
        "a",
        "N",
        "Q1",
    )
    runtime: ToolRuntime[AttemptContext] = ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="call",
        store=None,
    )

    def status(sql: str) -> str | None:
        out = run_sql.invoke({"runtime": runtime, "sql": sql})
        assert isinstance(out, ToolMessage), sql
        return out.status

    semantic = "SELECT * FROM pharma_semantic.x"
    assert status(semantic) == "error", "N's run_sql is fenced"
    # The names come from the knowledge, and the fake backend runs nothing.
    sqls = [f"SELECT * FROM {name}" for name in _names(fks)]  # noqa: S608
    for sql in sqls:
        assert status(sql) == "success", sql
    assert backend.calls == [(principal.name, sql) for sql in sqls]
