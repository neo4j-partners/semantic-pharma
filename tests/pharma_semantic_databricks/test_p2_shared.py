"""D's compiled tags and keys come from the shared P2 function, contract 3.1."""

from __future__ import annotations

import json
from typing import Any

from pharma_semantic.databricks.common import METRICS_SCHEMA, uc_column, uc_table
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.joins import JOIN_PATH_EDGES, JoinEdge
from pharma_semantic.shared.tags_constraints import (
    CERTIFICATION_TAG,
    JOIN_PATH_KEYS,
    JoinPathKey,
    tags_and_constraints,
)

from .conftest import COMMITTED


def _key(edge: JoinEdge) -> JoinPathKey:
    table, _, column = edge.left.rpartition(".")
    references, _, references_column = edge.right.rpartition(".")
    return JoinPathKey(table, column, references, references_column)


def test_the_shared_join_path_keys_are_the_key_giving_edges_both_ways() -> None:
    from_d = {
        name: tuple(_key(e) for e in edges if e.declares_fk)
        for name, edges in JOIN_PATH_EDGES.items()
    }
    assert {n: keys for n, keys in from_d.items() if keys} == JOIN_PATH_KEYS


def test_the_function_gives_what_d_compiled_for_every_object(
    ctx: BuildContext,
) -> None:
    meta: dict[str, Any] = json.loads((COMMITTED / "uc_metadata.json").read_text())
    certification: dict[str, str] = {}
    policy_tags: dict[str, dict[str, str]] = {}
    primary_keys: dict[str, list[str]] = {}
    foreign_keys: list[dict[str, str]] = []
    for entry in ctx.tables():
        got = tags_and_constraints(ctx.kb, entry.fq_name)
        uc = uc_table(entry.fq_name)
        if (value := got.tag(CERTIFICATION_TAG)) is not None:
            certification[uc] = value
        if policy := {t.key: t.value for t in got.tags if t.key != CERTIFICATION_TAG}:
            policy_tags[uc] = policy
        for c in got.column_tags:
            name = ".".join(uc_column(f"{entry.fq_name}.{c.column}"))
            policy_tags.setdefault(name, {})[c.key] = c.value
        if got.primary_key:
            primary_keys[uc] = list(got.primary_key)
        foreign_keys.extend(
            {"table": uc, "column": f.column, "references": uc_table(f.references)}
            for f in got.foreign_keys
        )
    for name in ctx.kb.metrics():
        got = tags_and_constraints(ctx.kb, name)
        assert not got.primary_key and not got.foreign_keys, name
        if (value := got.tag(CERTIFICATION_TAG)) is not None:
            certification[f"{METRICS_SCHEMA}.{name}"] = value
    assert certification == meta["certification"]
    assert policy_tags == meta["policy_tags"]
    assert primary_keys == meta["constraints"]["primary_keys"]
    assert foreign_keys == meta["constraints"]["foreign_keys"]
