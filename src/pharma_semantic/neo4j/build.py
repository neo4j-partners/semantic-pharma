"""Assemble the load plan from the metadata, then load it in batches.

The graph holds metadata only: the catalog, the shared knowledge and the imported
reference sets. It reads no row from a Fabric or Databricks source table. The plan
is built in a fixed order: catalog, semantics and reference data. Later steps look
up nodes the earlier steps created, for example to link a prior decision to the
tables it used.

The load applies ``schema.cypher`` first, then the nodes label by label, then the
relationships group by group. ``load.cypher`` has one statement per key property
name, or per pair of them. The load writes each group's labels into the statement
text, so the planner seeks the key's unique index, and takes them only from
``NODE_KEYS``. The relationship type travels as a parameter. Each statement runs
as ``UNWIND $rows`` over batches. All statements MERGE on keys, so running the
load twice changes nothing.

Last, the load prunes: for each label the plan manages, it deletes the nodes the
plan does not hold, with their relationships. Nodes with labels the plan does not
manage are left alone. The prune keeps a relationship between two kept nodes and
a property the plan no longer sets, so ``pharma-neo build`` and ``reset`` wipe
the graph before they call ``load``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from pharma_semantic.neo4j import cypher
from pharma_semantic.neo4j.catalog import CatalogReader, compile_catalog
from pharma_semantic.neo4j.graph import Graph
from pharma_semantic.neo4j.model import NODE_KEYS, LoadPlan, PlanError, chunks
from pharma_semantic.neo4j.reference import compile_reference
from pharma_semantic.neo4j.semantic import compile_metric_specs, compile_semantics
from pharma_semantic.shared.knowledge import KnowledgeBase
from pharma_semantic.shared.manifest import Manifest

LAYER_NAME = "pharma-knowledge"
BATCH_SIZE = 1000
LABEL_SLOT = re.compile(r"\$\(\$(label|start|end)\)")


def with_labels(text: str, labels: Mapping[str, str]) -> str:
    """Write ``labels``, keyed by slot name, into the statement's label slots.

    A label outside ``NODE_KEYS`` raises ``PlanError``, so no other text reaches
    a statement.
    """

    def label(slot: re.Match[str]) -> str:
        value = labels[slot[1]]
        if value not in NODE_KEYS:
            raise PlanError(f"undeclared node label {value!r}")
        return value

    return LABEL_SLOT.sub(label, text)


@dataclass(frozen=True)
class BuildInputs:
    manifest: Manifest
    kb: KnowledgeBase
    catalog: CatalogReader
    imported: Mapping[str, list[dict[str, Any]]]


def build_plan(inputs: BuildInputs) -> LoadPlan:
    plan = LoadPlan()
    plan.node(
        "Layer",
        LAYER_NAME,
        {
            "asOf": date.fromisoformat(inputs.manifest.as_of),
            "manifestHash": inputs.manifest.manifest_hash,
            "seed": inputs.manifest.seed,
        },
    )
    compile_catalog(plan, inputs.catalog, inputs.kb)
    compile_semantics(plan, inputs.kb)
    compile_metric_specs(plan, inputs.kb, inputs.manifest.as_of)
    compile_reference(plan, inputs.kb, inputs.imported)
    return plan


def apply_schema(graph: Graph) -> int:
    statements = cypher.load_file(cypher.SCHEMA_FILE)
    for text in statements.values():
        graph.write(text)
    return len(statements)


def load(graph: Graph, plan: LoadPlan, batch_size: int = BATCH_SIZE) -> int:
    """Apply the schema, load every batch, then prune nodes the plan does not hold.

    Returns the number of statements run.
    """
    runs = apply_schema(graph)
    for label, key in NODE_KEYS.items():
        text = with_labels(
            cypher.query(cypher.LOAD_FILE, f"node_{key}"), {"label": label}
        )
        for batch in chunks(plan.node_rows(label), batch_size):
            graph.write(text, {"rows": batch})
            runs += 1
    for name in plan.rels:
        rows = plan.rel_rows(name)
        first = rows[0]
        start, end = first["startLabel"], first["endLabel"]
        statement = f"rel_{NODE_KEYS[start]}_{NODE_KEYS[end]}"
        if first["mergeProp"] is not None:
            statement += f"_by_{first['mergeProp']}"
        labels = {"start": start, "end": end}
        text = with_labels(cypher.query(cypher.LOAD_FILE, statement), labels)
        for batch in chunks(rows, batch_size):
            graph.write(text, {"type": name.split(":")[0], "rows": batch})
            runs += 1
    text = cypher.query(cypher.LOAD_FILE, "rel_concept_to_concept")
    for batch in chunks(plan.concept_rel_rows(), batch_size):
        graph.write(text, {"rows": batch})
        runs += 1
    return runs + prune(graph, plan)


def prune(graph: Graph, plan: LoadPlan) -> int:
    """Delete each managed label's nodes that the plan does not hold.

    ``DETACH DELETE`` removes their relationships too. Returns the number of
    statements run, one per managed label.
    """
    for label, key in NODE_KEYS.items():
        keys = [row["key"] for row in plan.node_rows(label)]
        text = with_labels(
            cypher.query(cypher.LOAD_FILE, f"prune_{key}"), {"label": label}
        )
        graph.write(text, {"keys": keys})
    return len(NODE_KEYS)
