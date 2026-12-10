"""Schemas and load SQL for the reference data, the policies and the decision memory."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

from pharma_semantic.databricks.common import (
    LAYER_SCHEMAS,
    MEMORY_SCHEMA,
    REF_SCHEMA,
    TABLE_DOCS,
    CompileError,
    Statement,
    ident,
    is_delta,
    sql_str,
    uc_table,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.uc_metadata import doc_rows
from pharma_semantic.shared.certified import CertifiedQuery, load_certified
from pharma_semantic.shared.knowledge import (
    KnowledgeBase,
    phrase_pattern,
    purpose_context_patterns,
    purpose_keywords,
)
from pharma_semantic.shared.manifest import TableEntry
from pharma_semantic.shared.reference_sql import row_json

MEMORY_SETS = frozenset({"prior_decisions"})
KNOWLEDGE_TABLES: dict[str, str] = {
    "platforms": "The data platforms, their namespaces and how they case names.",
    "semantic_models": "The semantic models with their instructions, datasets, "
    "relationships and metrics.",
    "metric_links": "Each metric's concept, owner, status and source columns.",
    "business_rules": "Business rules, their owners and the concepts they govern.",
    "standards": "The industry standards concepts align with.",
    "concepts": "Business concepts with their terms, standards and table maps.",
    "concept_relationships": "Typed links from one concept to another.",
    "data_products": "Data products, their owners, tables and concepts.",
    "reports": "Reports, their owners, the tables they read and their metrics.",
    "teams": "The teams of the org model.",
    "roles": "The requester roles of the org model. The check_policy function "
    "accepts only these roles, matched without case.",
    "join_paths": "The join paths between two concepts with their steps, "
    "transform, depth limit and platforms.",
}
"""A ``ref`` table for each kind of knowledge P1 serves, by knowledge field.

Contract P1, own store: each holds the items as the knowledge states them, one
row each, and never warehouse data or query results.
"""
COLUMN_DOCS: dict[str, str] = {
    "name": "The item's name.",
    "role": "The role's name.",
    "id": "The item's id.",
    "key": "The standard's short key.",
    "description": "What the item is, in words.",
    "namespace_prefix": "The catalog or database prefix of the platform's names.",
    "schemas": "The platform's schemas.",
    "case": "How the platform cases names.",
    "federated_namespace": "The namespace the platform's tables federate into.",
    "instructions": "How to use the semantic model.",
    "datasets": "The model's datasets with their source, fields and keys.",
    "relationships": "The joins between the model's datasets.",
    "metrics": "A model's metrics with name, description and expression, or the "
    "names of the metrics a report shows.",
    "measures": "The concept the metric measures.",
    "ratified_by": "The team that ratifies the metric.",
    "status": "The item's status, such as ratified.",
    "computed_from": "The source columns the metric is computed from.",
    "variant_of": "The metric this one is a variant of, if any.",
    "owner": "The team that owns the item.",
    "concepts": "The concepts the rule governs.",
    "text": "The rule's text.",
    "uri": "Where the standard is published.",
    "area": "The business area of the concept.",
    "definition": "What the concept means.",
    "aligned_with": "Pairs of standard key and the standard's term.",
    "maps_to": "The tables and columns that hold the concept.",
    "synonyms": "Words and phrases a question may use for the concept.",
    "id_prefixes": "Prefixes of the concept's ids.",
    "source": "The concept the relationship starts from.",
    "type": "The relationship's type.",
    "target": "The concept the relationship points to.",
    "tables": "The tables the data product holds.",
    "realizes": "The concepts the data product realizes.",
    "reads": "The tables the report reads.",
    "team": "The team the role belongs to.",
    "from_concept": "The concept the join path starts from.",
    "to_concept": "The concept the join path ends at.",
    "platforms": "The platforms whose tables the join path reads.",
    "steps": "The join path's steps, in order.",
    "transform": "The transform the join path applies, if any.",
    "max_depth": "The most hops the join path may walk, if limited.",
}
STORE_TABLES: dict[str, str] = {
    "certified_queries": "The certified queries with their inputs, their SQL "
    "text and the tables each reads. Each is also a Unity Catalog function.",
    "catalog_tables": "Every catalog table with its platform, curated "
    "description, comment, status listing and column names.",
}
"""The other ``ref`` tables P1 reads, by table name (dbx-layer-8)."""
CERTIFIED_DOCS: dict[str, str] = {
    "name": "The certified query's name.",
    "description": "What the query answers, in words.",
    "inputs": "The names of the query's inputs.",
    "text": "The query's SQL text, each input marked as :<input>.",
    "tables": "The knowledge names of the tables the query reads.",
}
CATALOG_DOCS: dict[str, str] = {
    "table": "The table's knowledge name.",
    "platform": "The platform that holds the table.",
    "description": "The table's curated description, if it has one.",
    "comment": "The table's warehouse comment when it was recovered, else its "
    "catalog comment.",
    "status_listed": "Whether the table status list names the table.",
    "columns": "The table's column names, in ordinal order.",
}


def schema_statements() -> list[Statement]:
    return [
        Statement(
            "schemas",
            f"CREATE SCHEMA IF NOT EXISTS {schema} COMMENT {sql_str(comment)}",
        )
        for schema, comment in LAYER_SCHEMAS.items()
    ]


def _merge(a: str | None, b: str | None) -> str | None:
    if a is None:
        return b
    if b is None or a == b:
        return a
    if {a, b} == {"BIGINT", "DOUBLE"}:
        return "DOUBLE"
    raise CompileError(f"cannot merge SQL types {a} and {b}")


def sql_type(value: Any) -> str | None:
    """The SQL type of a JSON value, or ``None`` for null."""
    match value:
        case None:
            return None
        case bool():
            return "BOOLEAN"
        case int():
            return "BIGINT"
        case float():
            return "DOUBLE"
        case str():
            return "STRING"
        case list():
            inner: str | None = None
            for item in value:
                inner = _merge(inner, sql_type(item))
            return f"ARRAY<{inner or 'STRING'}>"
        case dict():
            fields = ", ".join(
                f"{k}: {sql_type(v) or 'STRING'}" for k, v in sorted(value.items())
            )
            return f"STRUCT<{fields}>"
    raise CompileError(f"unsupported JSON value {value!r}")


def sql_literal(value: Any) -> str:
    match value:
        case None:
            return "NULL"
        case bool():
            return "TRUE" if value else "FALSE"
        case int() | float():
            return repr(value)
        case str():
            return sql_str(value)
        case list():
            return f"ARRAY({', '.join(sql_literal(v) for v in value)})"
        case dict():
            parts = ", ".join(
                f"{sql_str(k)}, {sql_literal(v)}" for k, v in sorted(value.items())
            )
            return f"NAMED_STRUCT({parts})"
    raise CompileError(f"unsupported JSON value {value!r}")


def _table_statements(
    table: str,
    comment: str,
    columns: list[tuple[str, str]],
    rows: list[list[Any]],
    docs: Mapping[str, str] | None = None,
) -> list[Statement]:
    """``docs`` holds a comment for each column, by column name."""
    notes = {k: f" COMMENT {sql_str(v)}" for k, v in (docs or {}).items()}
    cols = ",\n".join(
        f"  {ident(name)} {typ}{notes.get(name, '')}" for name, typ in columns
    )
    out = [
        Statement(
            "reference_load",
            f"CREATE OR REPLACE TABLE {table} (\n{cols}\n) COMMENT {sql_str(comment)}",
        )
    ]
    if rows:
        values = ",\n".join(
            "  (" + ", ".join(sql_literal(v) for v in row) + ")" for row in rows
        )
        out.append(Statement("reference_load", f"INSERT INTO {table} VALUES\n{values}"))
    return out


def imported_table(ctx: BuildContext, name: str) -> str:
    schema = MEMORY_SCHEMA if name in MEMORY_SETS else REF_SCHEMA
    return f"{schema}.{name}"


def key_value(key: tuple[str, ...], row: dict[str, Any]) -> str:
    """The lookup key of a reference row: its non-null key parts joined by ``|``."""
    return "|".join(str(row[k]) for k in key if row.get(k) is not None)


def _imported_statements(ctx: BuildContext) -> list[Statement]:
    out: list[Statement] = []
    for spec in ctx.kb.imported_sets:
        rows = ctx.reference[spec.name]
        columns = []
        for f in spec.fields:
            typ: str | None = None
            for row in rows:
                typ = _merge(typ, sql_type(row.get(f)))
            columns.append((f, typ or "STRING"))
        rules = f" Rules: {', '.join(spec.rules)}." if spec.rules else ""
        comment = (
            f"Reference set {spec.name} imported from {spec.source}. Key: "
            f"{', '.join(spec.key)}.{rules}"
        )
        data = [[row.get(f) for f in spec.fields] for row in rows]
        out.extend(
            _table_statements(imported_table(ctx, spec.name), comment, columns, data)
        )
    return out


def _reference_rows(ctx: BuildContext) -> list[Statement]:
    # N writes the same row_json text [contract 3.9, seq M1].
    rows = [
        [spec.name, key_value(spec.key, row), row_json(row)]
        for spec in ctx.kb.imported_sets
        for row in ctx.reference[spec.name]
    ]
    return _table_statements(
        f"{REF_SCHEMA}.reference_rows",
        "Every imported reference row as JSON, keyed by set name and key value. "
        "The get_reference function reads it.",
        [("set_name", "STRING"), ("key_value", "STRING"), ("row_json", "STRING")],
        rows,
    )


def _policies(ctx: BuildContext) -> list[Statement]:
    columns = [
        ("id", "STRING"),
        ("name", "STRING"),
        ("effect", "STRING"),
        ("text", "STRING"),
        ("source_agreement", "STRING"),
        ("owner", "STRING"),
        ("alternative", "STRING"),
        ("purposes", "ARRAY<STRING>"),
        ("applies_to_roles", "ARRAY<STRING>"),
        ("permits_roles", "ARRAY<STRING>"),
        ("tables", "ARRAY<STRING>"),
        ("columns", "ARRAY<STRING>"),
        ("table_status", "ARRAY<STRING>"),
    ]
    rows = [
        [
            p.id,
            p.name,
            p.effect,
            p.text,
            p.source_agreement,
            p.owner,
            p.alternative,
            list(p.purposes),
            list(p.applies_to_roles),
            list(p.permits_roles),
            list(p.tables),
            list(p.columns),
            list(p.table_status),
        ]
        for p in ctx.kb.policies
    ]
    return _table_statements(
        f"{REF_SCHEMA}.policies",
        "Data-use policies from the shared knowledge. Tables and columns use the "
        "knowledge names. The check_policy function reads it.",
        columns,
        rows,
    )


def _short_names(fq: str) -> set[str]:
    parts = fq.split(".")
    names = {fq.lower(), uc_table(fq), ".".join(parts[1:]).lower(), parts[-1].lower()}
    return names


def known_table_rows(ctx: BuildContext) -> list[list[Any]]:
    """Every alias a caller may use for a contract table.

    An alias is dropped when it names more than one table, so the check falls
    back to ``unknown_table`` rather than guessing.
    """
    owners: dict[str, set[str]] = {}
    for entry in ctx.tables():
        for alias in _short_names(entry.fq_name):
            owners.setdefault(alias, set()).add(entry.fq_name)
    rows = []
    for alias, tables in sorted(owners.items()):
        if len(tables) != 1:
            continue
        fq = next(iter(tables))
        rows.append([alias, uc_table(fq), fq, ctx.status(fq)])
    return rows


def _known_tables(ctx: BuildContext) -> list[Statement]:
    return _table_statements(
        f"{REF_SCHEMA}.known_tables",
        "Aliases for every contract table with its UC name, its knowledge name and "
        "its status (ratified, deprecated or sandbox).",
        [
            ("alias", "STRING"),
            ("uc_table", "STRING"),
            ("source_table", "STRING"),
            ("status", "STRING"),
        ],
        known_table_rows(ctx),
    )


def _table_status(ctx: BuildContext) -> list[Statement]:
    rows = [
        [
            uc_table(s.table),
            s.table,
            s.status,
            uc_table(s.replaced_by) if s.replaced_by else None,
            s.reason,
        ]
        for s in sorted(ctx.kb.table_status, key=lambda s: s.table)
    ]
    return _table_statements(
        f"{REF_SCHEMA}.table_status",
        "Deprecated and sandbox tables with their ratified replacement. Do not use "
        "them for reported numbers (POL-GOV-04).",
        [
            ("uc_table", "STRING"),
            ("source_table", "STRING"),
            ("status", "STRING"),
            ("replaced_by", "STRING"),
            ("reason", "STRING"),
        ],
        rows,
    )


def purpose_keyword_rows(kb: KnowledgeBase) -> list[list[Any]]:
    """The ``ref.purpose_keywords`` rows: category, keyword, keyword pattern and
    context pattern.

    The keyword pattern finds the keyword as a whole word or phrase. The context
    pattern is NULL for a category that needs no context. Arm N builds the same
    patterns from the same knowledge with the same function.
    """
    keywords = purpose_keywords(kb.policies)
    patterns = purpose_context_patterns(kb.policies)
    return [
        [cat, word, phrase_pattern((word,)), patterns.get(cat)]
        for cat, words in sorted(keywords.items())
        for word in words
    ]


def _purpose_keywords(ctx: BuildContext) -> list[Statement]:
    return _table_statements(
        f"{REF_SCHEMA}.purpose_keywords",
        "Keywords that map a stated purpose to policy purpose categories. A row "
        "counts when the lowercased purpose matches its keyword_pattern, which "
        "finds the keyword as a whole word or phrase. A row with a context_pattern "
        "counts only when the purpose also matches it.",
        [
            ("category", "STRING"),
            ("keyword", "STRING"),
            ("keyword_pattern", "STRING"),
            ("context_pattern", "STRING"),
        ],
        purpose_keyword_rows(ctx.kb),
    )


def _column_type(values: list[Any]) -> str:
    """The type of a column. A list column merges the items of every row, so an
    empty list takes its type from the others."""
    if values and all(isinstance(v, list) for v in values):
        return sql_type([item for v in values for item in v]) or "ARRAY<STRING>"
    typ: str | None = None
    for value in values:
        typ = _merge(typ, sql_type(value))
    return typ or "STRING"


def _knowledge(ctx: BuildContext) -> list[Statement]:
    """One ``ref`` table per kind of knowledge, a column per item field.

    ``ref.roles`` keeps the column ``role`` that check_policy reads.
    """
    out: list[Statement] = []
    for kind, comment in KNOWLEDGE_TABLES.items():
        rows = [json.loads(json.dumps(asdict(i))) for i in getattr(ctx.kb, kind)]
        if not rows:
            raise CompileError(f"the knowledge has no {kind}")
        rename = {"name": "role"} if kind == "roles" else {}
        columns = [
            (rename.get(c, c), _column_type([r[c] for r in rows])) for c in rows[0]
        ]
        data = [list(r.values()) for r in rows]
        table = f"{REF_SCHEMA}.{kind}"
        out.extend(_table_statements(table, comment, columns, data, COLUMN_DOCS))
    return out


def _table_docs(ctx: BuildContext) -> list[Statement]:
    return _table_statements(
        TABLE_DOCS,
        "Table and column descriptions for every ratified table, the same text the "
        "UC comments carry. A foreign catalog table cannot hold a UC comment, so "
        "uc_describe reads its descriptions here. A table row has a null "
        "column_name.",
        [("uc_table", "STRING"), ("column_name", "STRING"), ("comment", "STRING")],
        doc_rows(ctx),
    )


def _certified_queries(
    ctx: BuildContext, queries: Sequence[CertifiedQuery]
) -> list[Statement]:
    """A query names a Fabric table by its federated name, so each table maps
    back to its knowledge name, as arm N's READS links do."""
    known = {e.federated_name or e.fq_name: e.fq_name for e in ctx.tables()}
    rows = [
        [
            q.name,
            q.description,
            list(q.inputs),
            q.text,
            sorted(known.get(t, t) for t in q.tables),
        ]
        for q in queries
    ]
    columns = [
        ("name", "STRING"),
        ("description", "STRING"),
        ("inputs", "ARRAY<STRING>"),
        ("text", "STRING"),
        ("tables", "ARRAY<STRING>"),
    ]
    table = f"{REF_SCHEMA}.certified_queries"
    comment = STORE_TABLES["certified_queries"]
    return _table_statements(table, comment, columns, rows, CERTIFIED_DOCS)


def _comment(ctx: BuildContext, entry: TableEntry) -> str | None:
    """The warehouse comment when it was recovered, else the catalog comment."""
    meta = ctx.kb.metadata_of(entry.fq_name)
    if meta is not None and meta.comment_recovered:
        return meta.comment
    return entry.comment or None


def _catalog_tables(ctx: BuildContext) -> list[Statement]:
    curated = {d.table: d.description for d in ctx.kb.table_descriptions}
    rows = [
        [
            e.fq_name,
            e.platform.value,
            curated.get(e.fq_name),
            _comment(ctx, e),
            ctx.kb.status_of(e.fq_name) is not None,
            [c.name for c in e.columns],
        ]
        for e in ctx.tables()
    ]
    columns = [
        ("table", "STRING"),
        ("platform", "STRING"),
        ("description", "STRING"),
        ("comment", "STRING"),
        ("status_listed", "BOOLEAN"),
        ("columns", "ARRAY<STRING>"),
    ]
    table = f"{REF_SCHEMA}.catalog_tables"
    comment = STORE_TABLES["catalog_tables"]
    return _table_statements(table, comment, columns, rows, CATALOG_DOCS)


def load_statements(
    ctx: BuildContext, certified: Sequence[CertifiedQuery] | None = None
) -> list[Statement]:
    """``certified`` defaults to the repo's certified query files."""
    for spec in ctx.kb.imported_sets:
        if spec.name not in ctx.reference:
            raise CompileError(f"reference set {spec.name} has no rows")
    queries = load_certified() if certified is None else certified
    return [
        *_certified_queries(ctx, queries),
        *_catalog_tables(ctx),
        *_imported_statements(ctx),
        *_reference_rows(ctx),
        *_policies(ctx),
        *_table_status(ctx),
        *_known_tables(ctx),
        *_purpose_keywords(ctx),
        *_knowledge(ctx),
        *_table_docs(ctx),
    ]


__all__ = [
    "MEMORY_SETS",
    "imported_table",
    "is_delta",
    "key_value",
    "known_table_rows",
    "load_statements",
    "purpose_keyword_rows",
    "schema_statements",
    "sql_literal",
    "sql_type",
]
