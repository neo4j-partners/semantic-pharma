"""The load plan: knowledge coverage and metadata only."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pharma_semantic.neo4j import cypher
from pharma_semantic.neo4j.build import BuildInputs, build_plan, load, with_labels
from pharma_semantic.neo4j.catalog import table_aliases
from pharma_semantic.neo4j.model import NODE_KEYS, LoadPlan, PlanError
from pharma_semantic.neo4j.reference import ReferenceDataError
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.knowledge_schema import ColumnFacts
from pharma_semantic.shared.manifest import Manifest
from pharma_semantic.shared.tags_constraints import tags_and_constraints

from .conftest import FakeGraph, make_inputs, rename_concept


def keys(plan: LoadPlan, label: str) -> set[object]:
    return set(plan.nodes.get(label, {}))


def test_every_knowledge_element_has_a_node(
    inputs: BuildInputs, plan: LoadPlan
) -> None:
    kb = inputs.kb
    assert keys(plan, "Concept") == {c.id for c in kb.concepts}
    assert keys(plan, "Metric") == set(kb.metrics())
    assert keys(plan, "SemanticModel") == {m.name for m in kb.semantic_models}
    assert keys(plan, "JoinPath") == {j.name for j in kb.join_paths}
    assert keys(plan, "BusinessRule") == {r.id for r in kb.business_rules}
    assert keys(plan, "Policy") == {p.id for p in kb.policies}
    assert keys(plan, "Standard") == {s.key for s in kb.standards}
    assert keys(plan, "DataProduct") == {d.id for d in kb.data_products}
    assert keys(plan, "Report") == {r.name for r in kb.reports}
    assert keys(plan, "Team") == {t.name for t in kb.teams}
    assert keys(plan, "Role") == {r.name for r in kb.roles}
    assert keys(plan, "ReferenceSet") == {s.name for s in kb.imported_sets} | {
        s.name for s in kb.warehouse_sets
    }
    assert keys(plan, "Table") == {t.fq_name for t in inputs.manifest.tables}
    assert len(keys(plan, "Column")) == sum(
        len(t.columns) for t in inputs.manifest.tables
    )


def test_concepts_and_data_products_are_keyed_by_id_and_carry_their_names(
    inputs: BuildInputs, plan: LoadPlan
) -> None:
    # schema.cypher makes name unique on both labels, so every node needs its name.
    for label, items in (
        ("Concept", inputs.kb.concepts),
        ("DataProduct", inputs.kb.data_products),
    ):
        names = {k: row["props"]["name"] for k, row in plan.nodes[label].items()}
        assert names == {item.id: item.name for item in items}, label
        assert len(set(names.values())) == len(names), label


def test_schema_keys_concepts_and_data_products_by_id() -> None:
    schema = cypher.load_file(cypher.SCHEMA_FILE)
    for label, name, prop in (
        ("Concept", "constraint_concept_id_key", "id"),
        ("DataProduct", "constraint_data_product_id_key", "id"),
        ("Concept", "constraint_concept_name_unique", "name"),
        ("DataProduct", "constraint_data_product_name_unique", "name"),
    ):
        assert schema[name].strip().endswith(f"REQUIRE n.{prop} IS UNIQUE"), name
        assert f"FOR (n:{label})" in schema[name], name


@pytest.mark.parametrize("label", ["Concept", "DataProduct"])
def test_load_merges_matches_and_prunes_by_id(label: str, plan: LoadPlan) -> None:
    graph = FakeGraph()
    load(graph, plan)
    bound = set()
    for name, params in graph.calls:
        # A load statement's name gives its start key, then its end key.
        keys = name.split("_")[1:]
        ends = (params.get("label", params.get("start")), params.get("end"))
        bound |= {key for key, end in zip(keys, ends, strict=False) if end == label}
    assert bound == {"id"}


def test_a_renamed_concept_keeps_its_key_and_links(
    tmp_path: Path, plan: LoadPlan
) -> None:
    root = tmp_path / "renamed"
    renamed = build_plan(rename_concept(root, "PurchaseOrder", "SupplyOrder"))
    row = renamed.nodes["Concept"]["purchase-order"]
    assert row["props"]["name"] == "SupplyOrder"
    assert set(renamed.nodes["Concept"]) == set(plan.nodes["Concept"])
    assert renamed.rels == plan.rels
    assert renamed.concept_rels == plan.concept_rels


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        ("domain.yaml", "name: ClaimRejection", "name: Claim"),
        ("data_products.yaml", "name: Supply Network", "name: Field Force"),
    ],
)
def test_a_shared_name_fails_the_plan(
    tmp_path: Path, file: str, old: str, new: str
) -> None:
    inputs = make_inputs(tmp_path)
    path = tmp_path / "knowledge" / file
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")
    kb = load_knowledge(tmp_path / "knowledge")
    with pytest.raises(PlanError, match="is used by ids"):
        build_plan(dataclasses.replace(inputs, kb=kb))


def test_policy_nodes_carry_only_the_arm_facing_text(
    inputs: BuildInputs, plan: LoadPlan
) -> None:
    for policy in inputs.kb.policies:
        props = plan.nodes["Policy"][policy.id]["props"]
        assert props["text"] == policy.text
        assert "implementation_note" not in props
        assert all("pharma_semantic" not in str(v) for v in props.values()), policy.id


def test_knowledge_relationships_resolve(inputs: BuildInputs, plan: LoadPlan) -> None:
    kb = inputs.kb
    assert len(plan.concept_rel_rows()) == len(kb.concept_relationships)
    counts = plan.expected_counts()
    assert counts["MEASURES:Metric->Concept"] == len(kb.metric_links)
    assert counts["APPLIES_TO:Policy->Role"] == sum(
        len(p.applies_to_roles) for p in kb.policies
    )


def test_table_status_and_replacements(inputs: BuildInputs, plan: LoadPlan) -> None:
    tables = plan.nodes["Table"]
    for status in inputs.kb.table_status:
        assert tables[status.table]["props"]["status"] == status.status
    # steps.md "Lane C round 3 merged", NIT 2: a table is listed when the status
    # knowledge has an entry for it, whatever the status says.
    listed = {t for t, n in tables.items() if n["props"]["statusListed"]}
    assert listed == {s.table for s in inputs.kb.table_status}
    replaced = {
        (r["start"], r["end"]) for r in plan.rel_rows("REPLACED_BY:Table->Table")
    }
    assert replaced == {
        (s.table, s.replaced_by) for s in inputs.kb.table_status if s.replaced_by
    }


def test_the_shared_function_knows_every_table_and_metric_node(
    inputs: BuildInputs, plan: LoadPlan
) -> None:
    """neo-layer-5 rule 2 (lane C round 4 review NIT 1): P2 looks up a found
    node's exact name, so ``tags_and_constraints`` accepts every one."""
    assert keys(plan, "Metric") and keys(plan, "Table")
    for name in keys(plan, "Table") | keys(plan, "Metric"):
        tags_and_constraints(inputs.kb, str(name))  # an unknown name raises


def test_p2_facts_reach_the_column_and_table_nodes(
    inputs: BuildInputs, plan: LoadPlan
) -> None:
    """Revision 3, P2: lane A's column facts, and each table's frozen comment
    from warehouse_metadata.yaml for its warehouse_comment."""
    kb = inputs.kb
    first, *rest = kb.table_descriptions
    column = next(iter(first.columns))
    facts = {column: ColumnFacts(("A", "B"), "case", "certified")}
    described = dataclasses.replace(first, facts=facts)
    kb = dataclasses.replace(kb, table_descriptions=(described, *rest))
    columns = build_plan(dataclasses.replace(inputs, kb=kb)).nodes["Column"]
    props = columns[f"{first.table}.{column}"]["props"]
    assert [props[k] for k in ("allowedValues", "unit", "status")] == [
        ["A", "B"],
        "case",
        "certified",
    ]
    bare = next(c for c in columns.values() if c["key"] != f"{first.table}.{column}")
    assert [bare["props"][k] for k in ("allowedValues", "unit", "status")] == [
        [],
        None,
        None,
    ]
    tables = plan.nodes["Table"]
    frozen = {m.table: m.comment for m in kb.warehouse_metadata if m.table in tables}
    assert frozen
    assert {t: tables[t]["props"]["warehouseComment"] for t in frozen} == frozen


def test_each_platform_is_on_its_database_node(
    inputs: BuildInputs, plan: LoadPlan
) -> None:
    """Rule 6: P1's platforms list reads each platform's description and its
    schemas' and federated namespace's names from its Database node."""
    databases = plan.nodes["Database"]
    fabric, *_ = (p for p in inputs.kb.platforms if p.federated_namespace)
    for p in inputs.kb.platforms:
        props = databases[p.namespace_prefix]["props"]
        assert (props["platform"], props["description"]) == (p.name, p.description)
        assert props["physicalNames"][: len(p.schemas)] == [
            f"{p.namespace_prefix}.{s}" for s in p.schemas
        ]
    assert databases[fabric.namespace_prefix]["props"]["physicalNames"][-1] == (
        fabric.federated_namespace
    )


def test_reference_rows_and_decision_trace(plan: LoadPlan) -> None:
    rows = plan.nodes["ReferenceRow"]
    row = rows["approved_substitutes|LACRIVIA"]["props"]
    assert json.loads(row["data"])["substitute"] == "CYCLOSPORINE OS"
    trace = plan.nodes["DecisionTrace"]["DT-Q14-001"]["props"]
    assert trace["role"] == "SUPPLY_PLANNER"
    used = {
        name.split("->")[1]: [r["end"] for r in plan.rel_rows(name)]
        for name in plan.rels
        if name.startswith("USED:")
    }
    assert "SUPPLY_DEMO.dbo.SUPPLIER" in used["Table"]
    # The decision names them; the plan links them by id.
    assert used["Concept"] == ["supplier"]
    assert used["DataProduct"] == ["supply-network"]
    assert plan.has_node("LeadTime", "material:RM-221")
    assert plan.has_node("LeadTime", "type:FILL")


def test_each_certified_query_is_a_node_that_reads_its_tables(plan: LoadPlan) -> None:
    reads: set[tuple[str, str]] = set()
    for q in load_certified():
        want = {"description": q.description, "text": q.text, "inputs": [*q.inputs]}
        assert plan.nodes["CertifiedQuery"][q.name]["props"] == want, q.name
        reads |= {(q.name, t) for t in q.tables}
    rows = plan.rel_rows("READS:CertifiedQuery->Table")
    ends = {(r["start"], r["end"]) for r in rows}
    # Each end is a Table key: a Fabric table's fqName, found from its federated name.
    assert all(plan.has_node("Table", e) for _, e in ends)
    assert {(s, e.lower()) for s, e in ends} == reads


def test_plan_holds_no_source_rows(inputs: BuildInputs, plan: LoadPlan) -> None:
    gone = {"Material", "Supplier", "Plant", "DistributionCenter", "Wholesaler",
            "PackagedProduct", "TherapeuticMarket", "Channel", "CoverageTier",
            "RejectCode", "RejectGroup", "Territory", "District"}  # fmt: skip
    assert not gone & (set(NODE_KEYS) | set(plan.nodes))
    subs = inputs.imported["approved_substitutes"]
    names = {r[k] for r in subs for k in ("brand", "substitute") if r.get(k)}
    assert keys(plan, "MedicinalProduct") == names
    assert plan.dangling() == []


def test_missing_reference_import_fails(inputs: BuildInputs) -> None:
    with pytest.raises(ReferenceDataError, match="import-reference"):
        build_plan(dataclasses.replace(inputs, imported={}))


@pytest.mark.parametrize(
    ("add", "match"),
    [
        (lambda p: p.node("Nope", "x"), "undeclared node label Nope"),
        (lambda p: p.node("Policy", ""), "Policy: empty key"),
        (lambda p: p.rel("SUPPLIES", "Material", "a", "Team", "b"), "label Material"),
        (lambda p: p.rel("READS", "Report", "r", "Table", None), "empty endpoint"),
        (lambda _: with_labels("(n:$($label))", {"label": "N)"}), "label 'N\\)'"),
        (
            lambda p: [
                p.rel("USES_COLUMN", "JoinPath", "a", "Column", "b", merge=merge)
                for merge in (("ordinal", 1), None)
            ],
            "merge property",
        ),
    ],
)
def test_plan_rejects_undeclared_shapes(
    add: Callable[[LoadPlan], object], match: str
) -> None:
    with pytest.raises(PlanError, match=match):
        add(LoadPlan())


def test_table_aliases(manifest: Manifest) -> None:
    by_name = {t.fq_name: t for t in manifest.tables}
    dbx = table_aliases(by_name["pharma_demo.raw_3p.pathpt_lvl"], True)
    assert {"raw_3p.pathpt_lvl", "pathpt_lvl"} <= set(dbx)
    fabric = table_aliases(by_name["SUPPLY_DEMO.dbo.SUPPLIER"], True)
    assert "supplier" in fabric
    shared = table_aliases(by_name["pharma_demo.core.account"], False)
    assert "account" not in shared and "core.account" in shared


def test_bare_names_alias_only_unique_tables(plan: LoadPlan) -> None:
    aliases = {row["key"]: row["props"]["aliases"] for row in plan.node_rows("Table")}
    owners: dict[str, list[str]] = {}
    for table, names in aliases.items():
        for name in names:
            owners.setdefault(name, []).append(table)
    assert all(len(tables) == 1 for tables in owners.values())
    assert "pathpt_lvl" in aliases["pharma_demo.raw_3p.pathpt_lvl"]
