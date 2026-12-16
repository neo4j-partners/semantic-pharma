"""The layer's reference tables, comments and tags.

The facts and texts are the ones arm D's compiler derives from the neutral
knowledge and manifest, so both arms serve the same content.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from pharma_eval.agent.sf_plan import GOVERNED_VIEWS, Statement
from pharma_eval.sf.layer_names import Layer
from pharma_semantic.databricks import uc_metadata
from pharma_semantic.databricks.common import CONTEXT_STORE
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.reference_load import (
    key_value,
    purpose_keyword_rows,
    sql_type,
)
from pharma_semantic.shared.native import NativeKnowledge
from pharma_semantic.shared.reference_sql import row_json, sql_str

_TYPES = {
    "BOOLEAN": "BOOLEAN",
    "BIGINT": "BIGINT",
    "DOUBLE": "FLOAT",
    "STRING": "VARCHAR",
    "ARRAY": "ARRAY",
    "STRUCT": "OBJECT",
}
_SEMI = ("ARRAY", "OBJECT")
_REFERENCE_FILE, _METADATA_FILE = "10_reference.sql", "40_metadata.sql"


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]


def _type(values: list[object]) -> str:
    kinds = {t.split("<")[0] for v in values if (t := sql_type(v)) is not None}
    if kinds == {"BIGINT", "DOUBLE"}:
        return "FLOAT"
    if len(kinds) > 1:
        raise ValueError(f"a reference column holds several types: {sorted(kinds)}")
    return _TYPES[kinds.pop()] if kinds else "VARCHAR"


def _literal(value: object) -> str:
    match value:
        case None:
            return "NULL"
        case bool():
            return "TRUE" if value else "FALSE"
        case int() | float():
            return repr(value)
        case str():
            return sql_str(value)
    return sql_str(json.dumps(value, sort_keys=True, ensure_ascii=False))


def table_statements(layer: Layer, table: Table) -> list[Statement]:
    name = layer.own(table.name)
    types = [_type([r[i] for r in table.rows]) for i in range(len(table.columns))]
    columns = ", ".join(
        f'"{c.upper()}" {t}' for c, t in zip(table.columns, types, strict=True)
    )
    create = f"CREATE OR REPLACE TABLE {name} ({columns})"
    out = [Statement(phase="build", file=_REFERENCE_FILE, name=name, sql=create)]
    if not table.rows:
        return out
    # VALUES takes no ARRAY or OBJECT, so those are parsed from JSON text.
    selects = ", ".join(
        f"PARSE_JSON(column{i})" if t in _SEMI else f"column{i}"
        for i, t in enumerate(types, 1)
    )
    values = ",\n".join(
        "  (" + ", ".join(map(_literal, row)) + ")" for row in table.rows
    )
    insert = f"INSERT INTO {name}\nSELECT {selects} FROM VALUES\n{values}"
    out.append(Statement(phase="build", file=_REFERENCE_FILE, name=name, sql=insert))
    return out


def _known_tables(layer: Layer, ctx: BuildContext) -> Table:
    owners: dict[str, set[str]] = {}
    sources = {layer.native(t.fq_name): t.fq_name for t in ctx.tables()}
    for name in sources:
        for parts in range(3):
            alias = ".".join(name.split(".")[parts:]).lower()
            owners.setdefault(alias, set()).add(name)
    rows = tuple(
        (alias, name, name, ctx.status(sources[name]))
        for alias, names in sorted(owners.items())
        if len(names) == 1
        for name in names
    )
    return Table("known_tables", ("alias", "uc_table", "source_table", "status"), rows)


def _catalog_rows(ctx: BuildContext) -> list[dict[str, object]]:
    curated = {d.table: d.description for d in ctx.kb.table_descriptions}
    rows: list[dict[str, object]] = []
    for entry in ctx.tables():
        meta = ctx.kb.metadata_of(entry.fq_name)
        recovered = meta is not None and meta.comment_recovered and meta.comment
        rows.append(
            {
                "table": entry.fq_name,
                "platform": "snowflake",
                "description": curated.get(entry.fq_name),
                "comment": meta.comment if meta and recovered else entry.comment,
                "status_listed": ctx.kb.status_of(entry.fq_name) is not None,
                "columns": [c.name.upper() for c in entry.columns],
            }
        )
    return rows


def _store_rows(
    ctx: BuildContext, native: NativeKnowledge
) -> dict[str, list[dict[str, object]]]:
    """The rows of each CONTEXT_STORE table, by its short name."""
    kb = native.knowledge
    items = {
        name: [asdict(item) for item in getattr(kb, name)]
        for name in (
            "platforms",
            "semantic_models",
            "metric_links",
            "business_rules",
            "standards",
            "concepts",
            "concept_relationships",
            "data_products",
            "reports",
            "teams",
            "policies",
            "join_paths",
        )
    }
    items["roles"] = [{"role": r.name, **asdict(r)} for r in kb.roles]
    items["table_status"] = [
        {**asdict(s), "source_table": s.table}
        for s in sorted(kb.table_status, key=lambda s: s.table)
    ]
    items["certified_queries"] = [asdict(q) for q in native.certified]
    items["catalog_tables"] = _catalog_rows(ctx)
    items["prior_decisions"] = ctx.reference["prior_decisions"]
    return items


def reference_tables(
    layer: Layer, ctx: BuildContext, native: NativeKnowledge
) -> list[Table]:
    kb = native.knowledge
    tables = [
        Table(
            spec.name,
            tuple(spec.fields),
            tuple(
                tuple(layer.deep(row.get(f)) for f in spec.fields)
                for row in ctx.reference[spec.name]
            ),
        )
        for spec in kb.imported_sets
    ]
    rows = tuple(
        (spec.name, key_value(spec.key, row), row_json(row))
        for spec in kb.imported_sets
        for raw in ctx.reference[spec.name]
        for row in [{k: layer.deep(v) for k, v in raw.items()}]
    )
    tables.append(Table("reference_rows", ("set_name", "key_value", "row_json"), rows))

    policy_columns: tuple[str, ...] = (
        "id",
        "name",
        "effect",
        "text",
        "source_agreement",
        "owner",
    )
    policy_lists = ("purposes", "applies_to_roles", "permits_roles", "tables")
    policy_columns += ("alternative", *policy_lists, "table_status")
    tables.append(
        Table(
            "policies",
            policy_columns,
            tuple(
                tuple(layer.deep(getattr(p, c)) for c in policy_columns)
                for p in kb.policies
            ),
        )
    )
    governed = tuple(
        (p.id, layer.native(source), layer.native(c).rpartition(".")[2], i)
        for p in kb.policies
        for i, c in enumerate(p.columns)
        for source in [c.rpartition(".")[0]]
    )
    names = ("policy_id", "source_table", "column_name", "ordinal")
    tables.append(Table("policy_columns", names, governed))
    tables.append(Table("roles", ("role",), tuple((r.name,) for r in kb.roles)))
    tables.append(_known_tables(layer, ctx))
    keywords = tuple(map(tuple, purpose_keyword_rows(kb)))
    names = ("category", "keyword", "keyword_pattern", "context_pattern")
    tables.append(Table("purpose_keywords", names, keywords))

    docs = tuple(
        (
            layer.native(table or ""),
            column and column.upper(),
            layer.native(comment or ""),
        )
        for table, column, comment in uc_metadata.doc_rows(ctx)
    )
    tables.append(Table("table_doc_rows", ("uc_table", "column_name", "comment"), docs))

    store = _store_rows(ctx, native)
    bodies = []
    for table, columns in CONTEXT_STORE.items():
        short = table.rpartition(".")[2]
        body = [
            {c: layer.deep(row[c]) for c in columns.split() if row.get(c) is not None}
            for row in store[short]
        ]
        bodies.append((short, json.dumps(body, ensure_ascii=False)))
    tables.append(Table("context_rows", ("name", "body"), tuple(bodies)))
    return tables


def metadata_statements(layer: Layer, ctx: BuildContext) -> list[Statement]:
    """Comments and tags for the data tables, as arm D sets them. Two of the
    names are secure views, which take the VIEW forms."""
    out: list[Statement] = []
    views = {f"{layer.database}.{name}" for name in GOVERNED_VIEWS}

    def add(name: str, sql: str) -> None:
        out.append(Statement(phase="metadata", file=_METADATA_FILE, name=name, sql=sql))

    for table, column, comment in uc_metadata.doc_rows(ctx):
        name = layer.native(table or "")
        text = sql_str(layer.native(comment or ""))
        if column is None:
            kind = "VIEW" if name in views else "TABLE"
            add(name, f"COMMENT ON {kind} {name} IS {text}")
            continue
        field = column.upper()
        if name in views:
            # COMMENT ON COLUMN is documented for tables only.
            sql = f"ALTER VIEW {name} ALTER COLUMN {field} COMMENT {text}"
        else:
            sql = f"COMMENT ON COLUMN {name}.{field} IS {text}"
        add(f"{name}.{field}", sql)

    tables = {layer.native(t.fq_name) for t in ctx.tables()}
    tags: dict[str, dict[str, str]] = {
        layer.native(name): dict(values)
        for name, values in uc_metadata.policy_tags(ctx).items()
    }
    for name, value in uc_metadata.certification(ctx).items():
        tags.setdefault(layer.native(name), {})["certification_status"] = value
    keys = sorted({k for values in tags.values() for k in values})
    for key in keys:
        tag = layer.own(key.rpartition(".")[2])
        add(tag, f"CREATE TAG IF NOT EXISTS {tag}")
    for name, values in sorted(tags.items()):
        table, _, column = name.rpartition(".")
        owner = name if name in tables else table
        kind = "VIEW" if owner in views else "TABLE"
        target = f"ALTER {kind} {owner}"
        if name not in tables:
            target += f" ALTER COLUMN {column}"
        for key, value in sorted(values.items()):
            tag = layer.own(key.rpartition(".")[2])
            add(name, f"{target} SET TAG {tag} = {sql_str(value)}")
    return out
