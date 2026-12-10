"""P2's tags and constraints for one table or metric, from the shared knowledge.

Contract revision 3.1, "P2 tags and constraints": both arms take them from
``tags_and_constraints``, which holds the rules arm D's compile uses. Tags are
the policy tags and the certification tag. Constraints are the informational
primary and foreign keys, on Databricks tables only. Names are knowledge names.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from .knowledge import KnowledgeBase, Policy, restricts_table, split_column
from .manifest import DATABRICKS_PREFIX

CERTIFICATION_TAG = "system.certification_status"
CERTIFIED = "certified"
DEPRECATED = "deprecated"
POLICY_TAG_PREFIX = "pharma_policy_"
"""Each policy's tag key is this prefix plus the slug of its id, because a tag
key may not hold ``-``. The tag value is the policy's effect."""


class UnknownNameError(LookupError):
    """The name is not the exact knowledge name of a table or metric."""


@dataclass(frozen=True)
class Tag:
    key: str
    value: str


@dataclass(frozen=True)
class ColumnTag:
    column: str
    key: str
    value: str


@dataclass(frozen=True)
class ForeignKey:
    column: str
    references: str
    """The referenced table."""


@dataclass(frozen=True)
class JoinPathKey:
    """A join-path edge that gives an informational foreign key."""

    table: str
    column: str
    references: str
    references_column: str


@dataclass(frozen=True)
class TagsAndConstraints:
    tags: tuple[Tag, ...]
    column_tags: tuple[ColumnTag, ...]
    primary_key: tuple[str, ...]
    foreign_keys: tuple[ForeignKey, ...]

    def tag(self, key: str) -> str | None:
        return next((t.value for t in self.tags if t.key == key), None)


_RXT = "pharma_demo.raw_3p.rxt_wkly"
_PRESCRIBER = "pharma_demo.core.prescriber"
JOIN_PATH_KEYS: dict[str, tuple[JoinPathKey, ...]] = {
    "PackagedProduct to customers and payers": (
        JoinPathKey(_RXT, "prscrbr_me", _PRESCRIBER, "prscrbr_me"),
        JoinPathKey(
            _PRESCRIBER, "account_id", "pharma_demo.core.account", "account_id"
        ),
        JoinPathKey(_RXT, "plan_id", "pharma_demo.core.payer_spine", "plan_id"),
    ),
    "Claim to ClaimRejection group": (
        JoinPathKey(
            "pharma_demo.raw_3p.clmlns_adj",
            "rej_rsn_cd",
            "pharma_demo.ref.rej_code",
            "rej_rsn_cd",
        ),
    ),
    "SalesRep to Prescriber": (
        JoinPathKey(_PRESCRIBER, "terr_id", "pharma_demo.core.territory", "terr_id"),
    ),
}
"""Each join path's edges that give a foreign key, in arm D's edge order. Arm D's
``JOIN_PATH_EDGES`` holds the join SQL, and a test keeps the two in step."""


def policy_tag_key(policy: Policy) -> str:
    return POLICY_TAG_PREFIX + re.sub(r"[^a-z0-9]+", "_", policy.id.lower()).strip("_")


def table_policies(kb: KnowledgeBase, table: str) -> list[Policy]:
    """The policies that restrict ``table``, ordered by id."""
    entry = kb.status_of(table)
    status = entry.status if entry else "ratified"
    return [
        p
        for p in sorted(kb.policies, key=lambda p: p.id)
        if restricts_table(
            table,
            status,
            tables=p.tables,
            column_tables={split_column(c)[0] for c in p.columns},
            table_status=p.table_status,
        )
    ]


def _knowledge_tables(kb: KnowledgeBase) -> set[str]:
    """Every table the knowledge names: dataset sources, data product tables,
    table status entries, and the tables of policies and policy columns."""
    return (
        {d.source for model in kb.semantic_models for d in model.datasets}
        | {t for product in kb.data_products for t in product.tables}
        | {s.table for s in kb.table_status}
        | {t for p in kb.policies for t in p.tables}
        | {split_column(c)[0] for p in kb.policies for c in p.columns}
    )


def _on_databricks(table: str) -> bool:
    return table.startswith(f"{DATABRICKS_PREFIX}.")


def _key_edges(kb: KnowledgeBase) -> list[JoinPathKey]:
    """Many-to-one edges between two Databricks tables, relationships first."""
    edges: list[JoinPathKey] = []
    for model in kb.semantic_models:
        sources = {d.name: d.source for d in model.datasets}
        keys = {d.name: set(d.primary_key) for d in model.datasets}
        for rel in model.relationships:
            for left, right in zip(rel.from_columns, rel.to_columns, strict=True):
                if keys[rel.to_dataset] == {right}:
                    to = sources[rel.to_dataset]
                    edges.append(
                        JoinPathKey(sources[rel.from_dataset], left, to, right)
                    )
    for path in kb.join_paths:
        edges.extend(JOIN_PATH_KEYS.get(path.name, ()))
    return [
        e
        for e in dict.fromkeys(edges)
        if _on_databricks(e.table)
        and _on_databricks(e.references)
        and e.table != e.references
    ]


def _primary_keys(
    kb: KnowledgeBase, edges: list[JoinPathKey]
) -> dict[str, tuple[str, ...]]:
    """Declared keys of Databricks tables, plus the targets of key edges."""
    keys = {
        d.source: d.primary_key
        for model in kb.semantic_models
        for d in model.datasets
        if d.primary_key and _on_databricks(d.source)
    }
    for e in edges:
        keys.setdefault(e.references, (e.references_column,))
    return keys


def _certification(kb: KnowledgeBase, table: str) -> str | None:
    """Deprecated and sandbox tables are deprecated. A table in a ratified data
    product is certified. Any other table gets no tag."""
    entry = kb.status_of(table)
    if entry is not None and entry.status in {"deprecated", "sandbox"}:
        return DEPRECATED
    ratified = (p for p in kb.data_products if p.status == "ratified")
    return CERTIFIED if any(table in p.tables for p in ratified) else None


def tags_and_constraints(kb: KnowledgeBase, name: str) -> TagsAndConstraints:
    """The tags and constraints of the table or metric ``name``.

    ``name`` is the exact knowledge name. Any other spelling, such as a
    case-only difference, raises ``UnknownNameError``: callers resolve P2's
    case-free lookup to the knowledge name first. A metric gets the
    certification tag when its status is ratified, and no constraints.
    """
    if name in kb.metrics():
        link = next((m for m in kb.metric_links if m.name == name), None)
        ratified = link is not None and link.status == "ratified"
        tags = (Tag(CERTIFICATION_TAG, CERTIFIED),) if ratified else ()
        return TagsAndConstraints(tags, (), (), ())
    if name not in _knowledge_tables(kb):
        raise UnknownNameError(f"{name!r} is not a knowledge table or metric name")
    policies = sorted(kb.policies, key=lambda p: p.id)
    tag_list = [Tag(policy_tag_key(p), p.effect) for p in table_policies(kb, name)]
    if (value := _certification(kb, name)) is not None:
        tag_list.append(Tag(CERTIFICATION_TAG, value))
    column_tags = tuple(
        ColumnTag(column, policy_tag_key(p), p.effect)
        for p in policies
        for table, column in map(split_column, p.columns)
        if table == name
    )
    edges = _key_edges(kb)
    keys = _primary_keys(kb, edges)
    foreign_keys = tuple(
        ForeignKey(e.column, e.references)
        for e in sorted(edges, key=lambda e: (e.column, e.references))
        if e.table == name and keys.get(e.references) == (e.references_column,)
    )
    return TagsAndConstraints(
        tuple(tag_list), column_tags, keys.get(name, ()), foreign_keys
    )


TYPES = ("TABLE", "METRIC", "CERTIFIED_QUERY")
"""P2's object type for each ``rank`` of a described row."""
FACTS = ("allowed_values", "unit", "status")
"""Lane A's column facts, each given only when the shared knowledge declares it."""
NO_TAGS = TagsAndConstraints((), (), (), ())
"""A certified query's tags and constraints: it is no table or metric."""


class DescribeInput(Protocol):
    """A certified query's input in the shared input schema."""

    @property
    def name(self) -> str: ...
    @property
    def type(self) -> str: ...
    @property
    def required(self) -> bool: ...


def _column(col: Mapping[str, Any], facts: TagsAndConstraints) -> dict[str, Any]:
    tags = {t.key: t.value for t in facts.column_tags if t.column == col["name"]}
    return {
        "name": col["name"],
        "type": col["data_type"],
        "nullable": "NO" if col["not_null"] else "YES",
        "comment": col["description"] or col["comment"],
        "tags": tags,
    } | {k: col[k] for k in FACTS if col[k]}


def constraints(facts: TagsAndConstraints) -> list[dict[str, Any]]:
    """The primary key, if any, then each foreign key in the shared order."""
    primary = {"type": "PRIMARY KEY", "columns": [*facts.primary_key]}
    keys = [primary | {"references": None}] if facts.primary_key else []
    return keys + [
        {"type": "FOREIGN KEY", "columns": [f.column], "references": f.references}
        for f in facts.foreign_keys
    ]


def object_description(
    obj: str,
    row: Mapping[str, Any] | None,
    inputs: Sequence[DescribeInput] = (),
    facts: TagsAndConstraints = NO_TAGS,
) -> dict[str, Any]:
    """Contract revision 3, "P2": the description of ``row``, the first match
    for ``obj``, or a result with ``found`` false when nothing matched. Both
    arms call it (dbx-layer-11 rule 10). ``row`` holds ``rank``, ``name``,
    ``description``, ``comment``, ``warehouse_comment``, ``columns`` and
    ``definition``. ``inputs`` are a certified query's inputs in the shared
    input schema, and ``facts`` the object's shared tags and constraints."""
    out: dict[str, Any] = {
        "object": obj,
        "type": None,
        "comment": None,
        "warehouse_comment": None,
        "tags": {},
        "columns": [],
        "constraints": [],
        "definition": None,
        "parameters": [],
        "found": row is not None,
        "truncated": False,
    }
    if row is None:
        return out
    comment = row["description"] or row["comment"]
    frozen = row["warehouse_comment"]
    return out | {
        "object": row["name"],
        "type": TYPES[row["rank"]],
        "comment": comment,
        "warehouse_comment": frozen if frozen != comment else None,
        "tags": {t.key: t.value for t in facts.tags},
        "columns": [_column(c, facts) for c in row["columns"]],
        "constraints": constraints(facts),
        "definition": row["definition"],
        "parameters": [
            {"name": i.name, "type": i.type, "required": i.required} for i in inputs
        ],
    }


__all__ = [
    "CERTIFICATION_TAG",
    "CERTIFIED",
    "DEPRECATED",
    "FACTS",
    "JOIN_PATH_KEYS",
    "NO_TAGS",
    "POLICY_TAG_PREFIX",
    "TYPES",
    "ColumnTag",
    "DescribeInput",
    "ForeignKey",
    "JoinPathKey",
    "Tag",
    "TagsAndConstraints",
    "UnknownNameError",
    "constraints",
    "object_description",
    "policy_tag_key",
    "table_policies",
    "tags_and_constraints",
]
