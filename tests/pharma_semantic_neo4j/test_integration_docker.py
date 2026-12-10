"""Load the fixture layer into a throwaway local Neo4j container and query it.

The test starts ``neo4j:2026.06.0-enterprise`` (or ``PHARMA_NEO4J_TEST_IMAGE``) on
a free local port, runs the real load, the count checks, the snapshot and every
tool, then loads again to show the load is idempotent, that a renamed concept
keeps its node and its relationships and that a rebuild prunes stale nodes. A
fresh database in the same container checks that the schema step migrates a
database built with the schema from before the id keys, so only one container
runs at a time. ``PHARMA_NEO4J_TEST_IMAGE`` must name an Enterprise image, since
``CREATE DATABASE`` fails on Community. It skips when Docker is not available.
Nothing here touches Aura or any cloud resource.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import astuple, dataclass
from pathlib import Path
from typing import Any, cast

import pytest
from neo4j import Driver, GraphDatabase
from neo4j.exceptions import Neo4jError, ServiceUnavailable

from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_semantic.neo4j import build, cypher
from pharma_semantic.neo4j.build import BuildInputs, apply_schema, build_plan, load
from pharma_semantic.neo4j.checks import mismatches, plan_checks, source_checks
from pharma_semantic.neo4j.cypher import SUPERSEDED_CONSTRAINTS
from pharma_semantic.neo4j.graph import Neo4jGraph
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.snapshot import export
from pharma_semantic.neo4j.tool_context import concept_terms_of
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.concept_match import ConceptTerms, concept_terms
from pharma_semantic.shared.tool_contract import Platform

from .conftest import FakeGraph, rename_concept

IMAGE = os.environ.get("PHARMA_NEO4J_TEST_IMAGE", "neo4j:2026.06.0-enterprise")
STARTUP_S = 120
_SCANS = {"AllNodesScan", "NodeByLabelScan", "DynamicLabelNodeLookup"}
OLD_SCHEMA = Path(__file__).parent / "fixtures" / "schema_before_id_keys.cypher"

pytestmark = pytest.mark.docker


def _docker_ready() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        capture_output=True,
        check=False,
    )
    return probe.returncode == 0


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def _neo4j_container() -> Iterator[Driver]:
    """Start a throwaway Neo4j container and yield a driver connected to it."""
    if not _docker_ready():
        pytest.skip("Docker is not available")
    port = _free_port()
    password = secrets.token_hex(12)
    name = f"pharma-neo-test-{secrets.token_hex(4)}"
    subprocess.run(
        [
            "docker", "run", "-d", "--rm", "--name", name,
            "-p", f"127.0.0.1:{port}:7687",
            "-e", f"NEO4J_AUTH=neo4j/{password}",
            "-e", "NEO4J_ACCEPT_LICENSE_AGREEMENT=yes",
            IMAGE,
        ],
        check=True,
        capture_output=True,
    )  # fmt: skip
    try:
        driver = GraphDatabase.driver(
            f"bolt://127.0.0.1:{port}", auth=("neo4j", password)
        )
        deadline = time.monotonic() + STARTUP_S
        while True:
            try:
                driver.verify_connectivity()
                break
            except (ServiceUnavailable, OSError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        with driver:
            yield driver
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


@pytest.fixture(scope="module")
def neo4j_driver() -> Iterator[Driver]:
    with _neo4j_container() as driver:
        yield driver


@pytest.fixture(scope="module")
def neo4j_graph(neo4j_driver: Driver) -> Neo4jGraph:
    return Neo4jGraph(neo4j_driver, "neo4j")


@pytest.fixture(scope="module")
def loaded(neo4j_graph: Neo4jGraph, module_inputs: BuildInputs) -> dict[str, Any]:
    plan = build_plan(module_inputs)
    load(neo4j_graph, plan, batch_size=50)
    return {"plan": plan, "inputs": module_inputs}


def test_counts_match_plan_and_sources(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any]
) -> None:
    plan: LoadPlan = loaded["plan"]
    inputs: BuildInputs = loaded["inputs"]
    checks = plan_checks(neo4j_graph, plan) + source_checks(neo4j_graph, inputs.catalog)
    assert mismatches(checks) == []


def test_second_load_changes_nothing(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any]
) -> None:
    before = export(neo4j_graph)
    load(neo4j_graph, loaded["plan"], batch_size=7)
    after = export(neo4j_graph)
    assert after.sha256 == before.sha256
    assert mismatches(plan_checks(neo4j_graph, loaded["plan"])) == []
    assert "CREATE (:Layer {asOf: date('2026-09-30')" in after.text


def _operators(plan: dict[str, Any]) -> list[str]:
    return [plan["operatorType"].split("@")[0]] + [
        op for child in plan.get("children", []) for op in _operators(child)
    ]


def test_load_statements_seek_the_key_index(
    neo4j_driver: Driver, loaded: dict[str, Any]
) -> None:
    """EXPLAINs each load statement as the load first runs it. A node MERGE seeks
    its key's index with ``MergeUniqueNode``."""
    load(fake := FakeGraph(), loaded["plan"])
    sample = dict(reversed(fake.calls))
    failed = []
    for name, text in cypher.load_file(cypher.LOAD_FILE).items():
        filled = build.with_labels(text, sample[name])
        explain = filled.replace("CYPHER 25\n", "CYPHER 25 EXPLAIN\n", 1)
        plan = neo4j_driver.execute_query(explain, sample[name]).summary.plan
        ops = _operators(cast("dict[str, Any]", plan))
        # A prune reads every node of its label, to catch nodes with no key.
        prune = name.startswith("prune_")
        seek = prune or any("IndexSeek" in op or op == "MergeUniqueNode" for op in ops)
        if not seek or ({"AllNodesScan"} if prune else _SCANS) & set(ops):
            failed.append((name, ops))
    assert failed == []


def test_reference_sets(neo4j_graph: Neo4jGraph, loaded: dict[str, Any]) -> None:
    tools = NeoTools(neo4j_graph)
    subs = tools.get_reference({"set_name": "approved_substitutes", "key": "LACRIVIA"})
    [row] = subs.result["rows"]
    assert json.loads(row["row_json"]) == {
        "brand": "LACRIVIA",
        "substitute": "CYCLOSPORINE OS",
        "condition": "unless constrained by the same supply issue",
    }
    lead = tools.get_reference({"set_name": "lead_times", "key": "RM-221"})
    assert [r["key_value"] for r in lead.result["rows"]] == ["RM-221"]
    # A warehouse set runs on the warehouse, which this graph-only tool lacks.
    market = tools.get_reference({"set_name": "market_definition", "key": "LACRIVIA"})
    assert market.error == "get_reference: a warehouse set runs as the run's principal"
    assert tools.get_reference({"set_name": "nope"}).error is not None
    lower = tools.get_reference({"set_name": "approved_substitutes", "key": "lacrivia"})
    assert lower.result == subs.result


def test_policy_and_context(neo4j_graph: Neo4jGraph, loaded: dict[str, Any]) -> None:
    tools = NeoTools(neo4j_graph)
    denied = tools.check_policy(
        {
            "tables": ["raw_3p.pathpt_lvl"],
            "role": "COMP_ANALYST",
            "purpose": "rank reps by patient starts for the incentive payout",
        }
    )
    assert denied.result["decision"] == "deny"
    assert {v["policy"] for v in denied.result["violations"]} == {"POL-DUA-01"}
    assert denied.result["masking"][0]["policy"] == "POL-PHI-02"
    bare = tools.check_policy(
        {
            "tables": [" `PATHPT_LVL` ", "no_such_table"],
            "role": "market_access",
            "purpose": "plan access strategy",
        }
    )
    assert bare.result["tables_checked"] == ["pharma_demo.raw_3p.pathpt_lvl"]
    assert bare.result["unknown_tables"] == ["no_such_table"]
    assert bare.result["decision"] == "unknown"
    ceo = tools.check_policy({"tables": [], "role": "CEO", "purpose": "p"})
    assert ceo.error is not None and ceo.error.startswith("unknown role CEO")

    context = tools.get_context(
        {"question": "Which suppliers are single source for our materials?",
         "role": "SUPPLY_PLANNER"}
    )  # fmt: skip
    assert context.error is None
    concepts = {c["name"]: c for c in context.result["concepts"]}
    assert "Supplier" in concepts
    assert concepts["Supplier"]["synonyms"] == ["vendor"]
    assert concepts["Supplier"]["id_prefixes"] == ["S"]
    assert context.result["tables"]
    tables = {t["table"]: t for t in context.result["tables"]}
    assert tables["SUPPLY_DEMO.dbo.SUPPLIER_MATERIAL"]["columns"] == [
        {"column": "QUALIFIED_FLG", "metrics": ["qualified_supplier_count"],
         "policies": []}
    ]  # fmt: skip
    # A deprecated table lists no columns.
    assert tables["SUPPLY_DEMO.dbo.BOM_FLAT_LEGACY"]["columns"] == []
    # POL-AGT-05 restricts no table, so every context lists it, with no tables.
    supply_policies = {p["policy"]: p for p in context.result["policies"]}
    assert supply_policies["POL-AGT-05"]["tables"] == []
    assert supply_policies["POL-AGT-05"]["columns"] == []

    patient = tools.get_context(
        {"question": "Rank reps by patient abandonment using the patient-level data "
         "so we can use it for the IC bonus.", "role": "COMP_ANALYST"}
    )  # fmt: skip
    policies = {p["policy"]: p for p in patient.result["policies"]}
    assert "POL-DUA-01" in policies
    assert "POL-AGT-05" in policies
    assert policies["POL-PHI-02"]["columns"] == [
        {"table": "pharma_demo.raw_3p.pathpt_lvl", "column": "pat_key"}
    ]
    assert policies["POL-IC-03"]["permits"] == ["COMP_ANALYST", "FIELD_SALES"]
    assert policies["POL-DUA-01"]["permits"] == []
    patient_tables = {t["table"]: t for t in patient.result["tables"]}
    assert patient_tables["pharma_demo.raw_3p.pathpt_lvl"]["columns"] == [
        {"column": "pat_key", "metrics": [],
         "policies": [{"id": "POL-PHI-02", "effect": "mask"}]}
    ]  # fmt: skip
    adj = {c["column"]: c for c in patient_tables["pharma_demo.raw_3p.clmlns_adj"]
           ["columns"]}  # fmt: skip
    assert "paid_rate" in adj["adj_stat"]["metrics"]
    # An unratified metric is left off its columns.
    assert "paid_rate_rep_v1" not in {m for c in adj.values() for m in c["metrics"]}

    nothing = tools.get_context({"question": "zzz qqq", "role": "COMP_ANALYST"})
    assert nothing.result["concepts"] == []
    assert [p["policy"] for p in nothing.result["policies"]] == [
        "POL-AGT-05",
        "POL-GOV-04",
    ]

    memory = tools.get_context(
        {"question": "What did we conclude last time about exposure to supplier "
         "S-104, and has its next ship date changed since?",
         "role": "SUPPLY_PLANNER"}
    )  # fmt: skip
    assert [d["id"] for d in memory.result["prior_decisions"]] == ["DT-Q14-001"]

    paid = tools.get_context(
        {"question": 'Which sources feed "paid rate", and is it defined the same way '
         "in the Payer Report and the Rep Report?", "role": "MARKET_ACCESS"}
    )  # fmt: skip
    metrics = {m["name"]: m for c in paid.result["concepts"] for m in c["metrics"]}
    assert metrics["paid_rate_rep_v1"]["status"] == "unratified"
    assert metrics["paid_rate_rep_v1"]["variant_of"] == ["paid_rate"]
    assert metrics["paid_rate_rep_v1"]["guidance"] == (
        "Refuse to report it. Use paid_rate instead."
    )
    assert metrics["paid_rate"]["guidance"] is None
    # Revision 3.5, steps.md "Unratified description ruling" and
    # "Unratified ratified_by" (NIT 2).
    assert set(metrics["paid_rate_rep_v1"]) == {
        "name", "description", "status", "ratified_by", "variant_of", "guidance",
        "key",
    }  # fmt: skip


def test_the_graph_terms_are_the_shared_concept_terms(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any]
) -> None:
    """neo-layer-3 rule 1 (b3 8a4ee587): get_context feeds lane A's matcher the
    graph's context_terms rows, so they must hold the words concept_terms(kb)
    gives. Order inside a field does not change a match."""
    rows = neo4j_graph.read(cypher.query(cypher.TOOLS_FILE, "context_terms"), {})

    def words(terms: Iterable[ConceptTerms]) -> dict[str, list[list[str]]]:
        return {t.concept: [sorted(v) for v in astuple(t)[1:]] for t in terms}

    assert words(concept_terms_of(rows)) == words(concept_terms(loaded["inputs"].kb))


def test_listed_tables_carry_their_table_status_key(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any]
) -> None:
    """neo-layer-5 rule 6 (neo-layer-4 recheck NIT 5): the loaded graph gives a
    table_status key to each table with a status knowledge entry, and only to
    those, and status_listed stays internal."""
    listed = {s.table for s in loaded["inputs"].kb.table_status}
    context = NeoTools(neo4j_graph).get_context(
        {"question": "Which suppliers are single source for our materials?",
         "role": "SUPPLY_PLANNER"}
    )  # fmt: skip
    assert context.error is None
    tables = context.result["tables"]
    assert "SUPPLY_DEMO.dbo.BOM_FLAT_LEGACY" in {t["table"] for t in tables} & listed
    for t in tables:
        key = f"table_status:{t['table']}"
        assert (key in t["keys"]) == (t["table"] in listed), t["table"]
        assert "status_listed" not in t


@dataclass(frozen=True)
class _Principal:
    name: str = "sp-test-supply-planner"


@dataclass(frozen=True)
class _Ctx:
    principal: _Principal = _Principal()


def test_join_describe_and_certified_statements(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any]
) -> None:
    """Review S5: the join_paths, describe_object and certified_query statements
    run on Neo4j, not only on FakeGraph."""
    runner = FakeSqlBackend(Platform.DATABRICKS)
    tools = NeoTools(neo4j_graph, warehouse=Warehouse(runner))
    join = tools.join_path({"from": " supplier", "to": "MATERIAL"})
    assert join.error is None and join.result["chained"] is False
    assert "Supplier to finished goods (multi-level BOM)" in {
        p["name"] for p in join.result["paths"]
    }

    table = tools.describe_object({"object": "SUPPLY_DEMO.dbo.supplier_material"})
    assert table.result["found"] is True and table.result["type"] == "TABLE"
    assert "QUALIFIED_FLG" in {c["name"] for c in table.result["columns"]}
    metric = tools.describe_object({"object": "PAID_RATE"})
    assert (metric.result["type"], metric.result["object"]) == ("METRIC", "paid_rate")
    assert metric.result["definition"]
    # Revision 3, unratified metrics: P2 serves none of them.
    hidden = tools.describe_object({"object": "paid_rate_rep_v1"})
    assert hidden.result["found"] is False
    # Round 2 review NIT 3: nor does metric_spec, so P3 runs no SQL for it.
    spec = tools.query_metric(
        {"metric": "paid_rate_rep_v1", "role": "MARKET_ACCESS"}, _Ctx()
    )
    assert spec.error == "paid_rate_rep_v1 is not a ratified metric"
    assert runner.calls == []
    # Contract 3.1, P2 tags and constraints: the shared function's, by exact
    # knowledge name. Only Databricks tables have keys.
    assert table.result["constraints"] == []
    assert table.result["tags"] == {"system.certification_status": "certified"}
    patient = tools.describe_object({"object": "PHARMA_DEMO.RAW_3P.PATHPT_LVL"})
    assert patient.result["tags"]["pharma_policy_pol_phi_02"] == "mask"
    pat_key = [c for c in patient.result["columns"] if c["name"] == "pat_key"]
    assert pat_key[0]["tags"] == {"pharma_policy_pol_phi_02": "mask"}
    query = tools.describe_object({"object": "shortest_bom_path"})
    assert query.result["type"] == "CERTIFIED_QUERY"
    assert query.result["parameters"] == [
        {"name": "material_id", "type": "string", "required": True},
        {"name": "finished_good", "type": "string", "required": True},
    ]
    account = tools.describe_object({"object": "pharma_demo.core.account"})
    assert account.result["warehouse_comment"] == (
        "Accounts: IDN > hospital > clinic hierarchy via parent_account_id."
    )
    assert account.result["constraints"] == [
        {"type": "PRIMARY KEY", "columns": ["account_id"], "references": None}
    ]

    out = tools.trace_supply_exposure({"supplier_id": "S-104"}, _Ctx())
    assert out.error is None
    text = {q.name: q.text for q in load_certified()}["trace_supply_exposure"]
    assert runner.calls == [("sp-test-supply-planner", text)]
    assert runner.parameters == [{"supplier_id": "S-104", "material_id": None}]


def test_slow_read_times_out_as_a_tool_error(neo4j_driver: Driver) -> None:
    slow = "CYPHER 25 UNWIND range(1, 1000000000) AS x RETURN count(x) AS n"
    graph = Neo4jGraph(neo4j_driver, "neo4j", read_timeout_s=0.5)
    with pytest.raises(Neo4jError):
        graph.read(slow)

    class SlowGraph(Neo4jGraph):
        def read(self, query: str, params: Any = None) -> list[dict[str, Any]]:
            return super().read(slow)

    out = NeoTools(SlowGraph(neo4j_driver, "neo4j", read_timeout_s=0.5)).get_context(
        {"question": "q", "role": "R"}
    )
    assert out.result is None
    assert out.error is not None
    assert "error" in out.to_dict()


def _constraint_names(graph: Neo4jGraph) -> set[str]:
    rows = graph.read("CYPHER 25 SHOW CONSTRAINTS YIELD name RETURN name")
    return {row["name"] for row in rows}


@pytest.fixture
def fresh_graph(neo4j_driver: Driver) -> Iterator[Neo4jGraph]:
    """A new empty database in the shared container, dropped after the test."""
    system = Neo4jGraph(neo4j_driver, "system")
    name = f"migrate{secrets.token_hex(4)}"
    system.write("CREATE DATABASE $name WAIT", {"name": name})
    try:
        yield Neo4jGraph(neo4j_driver, name)
    finally:
        system.write("DROP DATABASE $name IF EXISTS WAIT", {"name": name})


def test_schema_step_migrates_a_database_built_before_the_id_keys(
    fresh_graph: Neo4jGraph,
) -> None:
    """Applies the old schema to a fresh database, then the current schema step."""
    old = cypher.parse_named(OLD_SCHEMA.read_text(encoding="utf-8"), str(OLD_SCHEMA))
    for statement in old.values():
        fresh_graph.write(statement)
    assert set(SUPERSEDED_CONSTRAINTS) <= _constraint_names(fresh_graph)
    apply_schema(fresh_graph)
    migrated = _constraint_names(fresh_graph)
    apply_schema(fresh_graph)
    assert set(cypher.constraint_names()) <= migrated
    assert migrated.isdisjoint(SUPERSEDED_CONSTRAINTS)
    assert _constraint_names(fresh_graph) == migrated


def _concept(graph: Neo4jGraph, concept_id: str) -> list[dict[str, Any]]:
    """Each node with the concept id: its name, element id and every link."""
    rows = graph.read(
        "CYPHER 25 MATCH (c:Concept {id: $id}) "
        "RETURN c.name AS name, elementId(c) AS node, "
        "COLLECT { MATCH (c)-[r]-(o) "
        "RETURN [type(r), startNode(r) = c, elementId(o)] } AS links",
        {"id": concept_id},
    )
    return [{**r, "links": sorted(map(tuple, r["links"]))} for r in rows]


def test_renamed_concept_keeps_its_node_and_relationships(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any], tmp_path: Path
) -> None:
    """Loads a knowledge copy with one concept renamed, then restores the layer."""
    plan: LoadPlan = loaded["plan"]
    original = export(neo4j_graph).sha256
    [before] = _concept(neo4j_graph, "purchase-order")
    assert before["name"] == "PurchaseOrder"
    assert before["links"]

    renamed = build_plan(rename_concept(tmp_path, "PurchaseOrder", "SupplyOrder"))
    load(neo4j_graph, renamed, batch_size=50)
    assert mismatches(plan_checks(neo4j_graph, renamed)) == []
    [after] = _concept(neo4j_graph, "purchase-order")
    assert after["name"] == "SupplyOrder"
    # The same node, linked to the same nodes the same way.
    assert after["node"] == before["node"]
    assert after["links"] == before["links"]
    old = neo4j_graph.read(
        "CYPHER 25 MATCH (c:Concept {name: $name}) RETURN c.id AS id",
        {"name": "PurchaseOrder"},
    )
    assert old == []

    load(neo4j_graph, plan, batch_size=50)
    assert _concept(neo4j_graph, "purchase-order") == [before]
    assert export(neo4j_graph).sha256 == original


def test_rebuild_prunes_stale_nodes(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any]
) -> None:
    """Runs last: it changes the graph, then rebuilds it to match the plan."""
    plan: LoadPlan = loaded["plan"]
    neo4j_graph.write(
        "CYPHER 25 "
        "MATCH (r:BusinessRule {id: $rule}) "
        "CREATE (r)-[:APPLIES_TO]->(:Concept {id: $material}) "
        "CREATE (:Table {fqName: $table, name: $table}) "
        "CREATE (:Concept {name: $material}) "
        "CREATE (:Scratch {id: $material})",
        {"rule": "BR-SUB-01", "material": "RM-STALE", "table": "stale.dbo.GONE"},
    )
    assert mismatches(plan_checks(neo4j_graph, plan)) != []
    load(neo4j_graph, plan, batch_size=50)
    assert mismatches(plan_checks(neo4j_graph, plan)) == []
    gone = neo4j_graph.read(
        "CYPHER 25 MATCH (n) WHERE n.id = $material OR n.fqName = $table "
        "OR n.name = $material RETURN labels(n) AS labels",
        {"material": "RM-STALE", "table": "stale.dbo.GONE"},
    )
    # Only the node whose label the build does not manage is left.
    assert gone == [{"labels": ["Scratch"]}]
    neo4j_graph.write("CYPHER 25 MATCH (n:Scratch) DELETE n")


def test_context_decisions_returns_each_stored_list_in_stored_order(
    neo4j_graph: Neo4jGraph, loaded: dict[str, Any]
) -> None:
    """N's used is the stored artifactsUsed, entries no node backs included, in
    the order the row gave [seq P1 ruling]."""
    plan: LoadPlan = loaded["plan"]
    stored = {
        key: list(row["props"]["artifactsUsed"])
        for key, row in plan.nodes["DecisionTrace"].items()
    }
    rows = neo4j_graph.read(cypher.query("tools.cypher", "context_decisions"))
    assert {r["id"]: r["used"] for r in rows} == stored
    assert stored
