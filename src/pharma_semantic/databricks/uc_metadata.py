"""UC table and column comments, informational PK and FK constraints and tags.

The comments carry what arm N's get_context returns for a table: its data
products, its concepts with their definitions, synonyms and id prefixes, the
reports and ratified metrics that read it, its status and its policies' text. Policy
tags name each of those policies on the table, and on the column for a column
policy.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from pharma_semantic.databricks.common import (
    CERTIFICATION_TAG,
    Statement,
    ident,
    is_delta,
    sql_str,
    uc_column,
    uc_table,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.shared import tags_constraints as shared
from pharma_semantic.shared.knowledge import (
    Concept,
    Policy,
    column_policies,
    ratified_metrics_by_column,
)
from pharma_semantic.shared.manifest import TableEntry
from pharma_semantic.shared.tags_constraints import (
    POLICY_TAG_PREFIX,
    TagsAndConstraints,
    policy_tag_key,
    tags_and_constraints,
)


@dataclass(frozen=True)
class TableDoc:
    uc_name: str
    source: str
    comment: str
    columns: dict[str, str]


def table_policies(ctx: BuildContext, table: str) -> list[Policy]:
    """The policies that restrict ``table``, ordered by id, by the shared rule."""
    return shared.table_policies(ctx.kb, table)


def policy_text(policy: Policy) -> str:
    """The policy in sentences, with the fields arm N's get_context returns.

    The implementation note is for people only, so it is left out.
    """
    roles = ", ".join(policy.applies_to_roles) or "all roles"
    purposes = ", ".join(policy.purposes) or "any"
    return (
        f"{policy.id} {policy.name}. Effect: {policy.effect}. Purposes: "
        f"{purposes}. Applies to {roles}. Source: {policy.source_agreement}. "
        f"{policy.text} Alternative: {policy.alternative}"
    )


def concept_text(concept: Concept, column: str | None = None) -> str:
    """One sentence with the concept's name, synonyms and id prefixes.

    The id prefixes are given for an id column, one whose name ends in ``_id``,
    or always when ``column`` is ``None``.
    """
    text = f"Concept: {concept.name}"
    if concept.synonyms:
        text += f", also called {', '.join(concept.synonyms)}"
    is_id = column is None or column.lower().endswith("_id")
    if concept.id_prefixes and is_id:
        text += f". Id prefixes: {', '.join(concept.id_prefixes)}"
    return text + "."


def _status_text(ctx: BuildContext, table: str) -> str:
    entry = ctx.kb.status_of(table)
    if entry is None:
        return ""
    text = f"Status: {entry.status}."
    if entry.reason:
        text += f" {entry.reason}"
    if entry.replaced_by:
        text += f" Use {uc_table(entry.replaced_by)} instead."
    return text


def table_doc(ctx: BuildContext, entry: TableEntry) -> TableDoc:
    """The comment text for one table and its columns.

    A ratified table gets the full doc. A deprecated or sandbox table gets its
    base comment, its status and its policies, and no column docs.
    """
    kb = ctx.kb
    fq = entry.fq_name
    curated = next((d for d in kb.table_descriptions if d.table == fq), None)
    meta = kb.metadata_of(fq)
    if curated is not None:
        base = curated.description
    elif meta is not None and meta.comment_recovered and meta.comment:
        base = meta.comment
    else:
        base = entry.comment
    parts = [base.strip()] if base.strip() else []
    policies = [policy_text(p) for p in table_policies(ctx, fq)]
    uc = uc_table(fq)
    if ctx.status(fq) != "ratified":
        parts.append(_status_text(ctx, fq))
        return TableDoc(uc, fq, " ".join([*parts, *policies]), {})
    parts.extend(
        f"Data product: {p.name}, id {p.id}, owned by {p.owner}, status "
        f"{p.status}. {p.description}"
        for p in kb.data_products
        if fq in p.tables
    )
    parts.extend(
        f"Business concept: {c.name}, id {c.id}. {c.definition}"
        for c in sorted(kb.concepts, key=lambda c: c.name)
        if any(m.table == fq for m in c.maps_to)
    )
    parts.extend(
        f"Report: {r.name}, owned by {r.owner}. {r.description}"
        for r in kb.reports
        if fq in r.reads
    )
    parts.extend(policies)

    col_concepts: dict[str, dict[str, Concept]] = defaultdict(dict)
    for c in kb.concepts:
        for m in c.maps_to:
            if m.table == fq:
                for col in m.columns:
                    col_concepts[col][c.name] = c
    col_metrics = ratified_metrics_by_column(kb, fq)
    col_policies = column_policies(kb, fq)

    columns: dict[str, str] = {}
    for column in entry.columns:
        texts = []
        if curated is not None and column.name in curated.columns:
            texts.append(curated.columns[column.name])
        elif column.comment:
            texts.append(column.comment)
        named = col_concepts.get(column.name, {})
        texts.extend(concept_text(named[n], column.name) for n in sorted(named))
        if names := col_metrics.get(column.name, []):
            texts.append(f"Used by ratified metrics: {', '.join(names)}.")
        governed = col_policies.get(column.name, [])
        if names := sorted({f"{p.id} ({p.effect})" for p in governed}):
            texts.append(f"Governed by {', '.join(names)}.")
        if texts:
            columns[column.name] = " ".join(texts)
    return TableDoc(uc, fq, " ".join(parts), columns)


def _column_name(entry: TableEntry, column: str) -> str:
    return column.lower() if not is_delta(uc_table(entry.fq_name)) else column


def _documented(ctx: BuildContext) -> list[TableEntry]:
    """Every ratified table, and every other table a policy restricts."""
    return [
        t
        for t in ctx.tables()
        if ctx.status(t.fq_name) == "ratified" or table_policies(ctx, t.fq_name)
    ]


def _docs(ctx: BuildContext) -> list[tuple[TableEntry, TableDoc]]:
    return [(entry, table_doc(ctx, entry)) for entry in _documented(ctx)]


def comment_statements(ctx: BuildContext) -> tuple[list[Statement], list[TableDoc]]:
    """COMMENT ON statements for every documented table, and every table's doc.

    The documented tables are the ratified ones and the deprecated or sandbox
    ones that a policy restricts.

    A foreign catalog table gets no COMMENT ON, because Unity Catalog denies it
    there. Its doc still reaches arm D through ``ref.table_docs`` (see
    ``doc_rows``) and the Genie space.
    """
    statements: list[Statement] = []
    docs: list[TableDoc] = []
    for entry, doc in _docs(ctx):
        docs.append(doc)
        if ctx.is_foreign(entry):
            continue
        if doc.comment:
            statements.append(
                Statement(
                    "uc_comments",
                    f"COMMENT ON TABLE {doc.uc_name} IS {sql_str(doc.comment)}",
                )
            )
        for col, text in doc.columns.items():
            name = _column_name(entry, col)
            statements.append(
                Statement(
                    "uc_comments",
                    f"COMMENT ON COLUMN {doc.uc_name}.{ident(name)} IS {sql_str(text)}",
                )
            )
    return statements, docs


def doc_rows(ctx: BuildContext) -> list[list[str | None]]:
    """The ``ref.table_docs`` rows: ``[uc_table, column_name, comment]``.

    One row per documented table, with a null column name, and one per
    documented column. Column names are the UC names. Every documented table is
    listed, so a foreign table, which cannot hold a comment, has its text here
    too.
    """
    rows: list[list[str | None]] = []
    for entry, doc in _docs(ctx):
        if doc.comment:
            rows.append([doc.uc_name, None, doc.comment])
        rows.extend(
            [doc.uc_name, _column_name(entry, col), text]
            for col, text in doc.columns.items()
        )
    return rows


def _constraint_name(table: str, suffix: str) -> str:
    return f"{table.rsplit('.', 1)[1]}_{suffix}"


def _facts(ctx: BuildContext) -> dict[str, TagsAndConstraints]:
    """Each contract table's shared tags and constraints, by knowledge name."""
    return {t.fq_name: tags_and_constraints(ctx.kb, t.fq_name) for t in ctx.tables()}


def constraint_statements(ctx: BuildContext) -> tuple[list[Statement], dict[str, Any]]:
    """Drop the old constraints, then NOT NULL on each key, every PK and every FK.

    The keys come from the shared ``tags_and_constraints``, on Delta tables only.
    The drops make a re-run safe: ``ADD CONSTRAINT`` fails when the constraint
    exists, and a data reload may or may not have removed it.
    """
    facts = _facts(ctx)
    keys = {
        uc_table(t): f.primary_key for t, f in sorted(facts.items()) if f.primary_key
    }
    fk_edges = [
        (uc_table(t), fk.column, uc_table(fk.references))
        for t, f in facts.items()
        for fk in f.foreign_keys
    ]
    statements: list[Statement] = [
        Statement(
            "constraints",
            f"ALTER TABLE {left_table} DROP CONSTRAINT IF EXISTS "
            f"{_constraint_name(left_table, f'{left_col}_fk')}",
        )
        for left_table, left_col, _ in fk_edges
    ]
    statements.extend(
        Statement(
            "constraints",
            f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS "
            f"{_constraint_name(table, 'pk')} CASCADE",
        )
        for table in keys
    )
    for table, cols in keys.items():
        for col in cols:
            statements.append(
                Statement(
                    "constraints",
                    f"ALTER TABLE {table} ALTER COLUMN {ident(col)} SET NOT NULL",
                )
            )
    for table, cols in keys.items():
        col_list = ", ".join(ident(c) for c in cols)
        statements.append(
            Statement(
                "constraints",
                f"ALTER TABLE {table} ADD CONSTRAINT "
                f"{_constraint_name(table, 'pk')} PRIMARY KEY ({col_list})",
            )
        )
    fks = []
    for left_table, left_col, right_table in fk_edges:
        name = _constraint_name(left_table, f"{left_col}_fk")
        fks.append({"table": left_table, "column": left_col, "references": right_table})
        statements.append(
            Statement(
                "constraints",
                f"ALTER TABLE {left_table} ADD CONSTRAINT {name} "
                f"FOREIGN KEY ({ident(left_col)}) REFERENCES {right_table}",
            )
        )
    dump = {
        "primary_keys": {t: list(c) for t, c in keys.items()},
        "foreign_keys": fks,
    }
    return statements, dump


def certification(ctx: BuildContext) -> dict[str, str]:
    """Certification status for each table that gets a tag, keyed by UC name.

    The shared ``tags_and_constraints`` gives it. A ratified table only in a
    restricted product, such as the patient-level panel, gets no tag.
    """
    return {
        uc_table(t): value
        for t, f in _facts(ctx).items()
        if (value := f.tag(CERTIFICATION_TAG)) is not None
    }


def tag_statement(kind: str, name: str, value: str) -> Statement:
    return Statement(
        "certification",
        f"SET TAG ON {kind} {name} {ident(CERTIFICATION_TAG)} = {ident(value)}",
    )


def certification_statements(ctx: BuildContext) -> list[Statement]:
    return [tag_statement("TABLE", t, v) for t, v in certification(ctx).items()]


def policy_tags(ctx: BuildContext) -> dict[str, dict[str, str]]:
    """Each governed table and column, keyed by UC name, with its policy tags.

    A table carries a tag for every policy that restricts it. A column policy
    also tags its column. SET TAG works on foreign catalog tables too. The
    shared ``tags_and_constraints`` gives the tags.
    """
    facts = _facts(ctx)
    out: dict[str, dict[str, str]] = {}
    for t, f in facts.items():
        for tag in f.tags:
            if tag.key != CERTIFICATION_TAG:
                out.setdefault(uc_table(t), {})[tag.key] = tag.value
    for t, f in facts.items():
        for c in f.column_tags:
            name = ".".join(uc_column(f"{t}.{c.column}"))
            out.setdefault(name, {})[c.key] = c.value
    return out


def policy_tag_statements(ctx: BuildContext) -> list[Statement]:
    tables = {uc_table(t.fq_name) for t in ctx.tables()}
    out: list[Statement] = []
    for name, tags in policy_tags(ctx).items():
        if name in tables:
            target = f"TABLE {name}"
        else:
            table, _, column = name.rpartition(".")
            target = f"COLUMN {table}.{ident(column)}"
        out.extend(
            Statement(
                "policy_tags", f"SET TAG ON {target} {ident(key)} = {ident(value)}"
            )
            for key, value in tags.items()
        )
    return out


def table_status_dump(ctx: BuildContext) -> list[dict[str, Any]]:
    return [
        {
            "table": uc_table(s.table),
            "source": s.table,
            "status": s.status,
            "replaced_by": uc_table(s.replaced_by) if s.replaced_by else None,
            "reason": s.reason,
        }
        for s in sorted(ctx.kb.table_status, key=lambda s: uc_table(s.table))
    ]


__all__ = [
    "POLICY_TAG_PREFIX",
    "TableDoc",
    "certification",
    "certification_statements",
    "comment_statements",
    "concept_text",
    "constraint_statements",
    "doc_rows",
    "policy_tag_key",
    "policy_tag_statements",
    "policy_tags",
    "policy_text",
    "table_doc",
    "table_policies",
    "table_status_dump",
    "tag_statement",
]
