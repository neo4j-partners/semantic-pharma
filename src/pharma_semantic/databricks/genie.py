"""The curated Genie Agent space: its ``serialized_space`` and the limits report.

The space holds the certified tables, the ratified metric views, the layer
tables Genie needs, join specs, SQL snippets, one text instruction, example SQL
from the C2 dev question set, the mirrored functions and benchmarks.

The field shapes follow the version 2 export format. Text fields are lists of
strings. Every list is sorted the way the export sorts it, so the output is
stable.

Sources for the version 2 format, checked field by field:
- "Use the Genie Agents API", sections "Understanding the serialized_space field"
  and "Validation rules for serialized_space":
  https://docs.databricks.com/aws/en/genie-agents/conversation-api
- databricks-sdk 0.170.0, databricks/sdk/service/dashboards.py (GenieSpace and
  GenieAPI.create_space point to the page above for the JSON format) and
  databricks/sdk/service/genieagents.py (GenieAgentColumnConfig and
  GenieAgentSqlExpression, the structured form of the same fields).

Version 2 renamed two column config fields. ``get_example_values`` became
``enable_format_assistance`` and ``build_value_dictionary`` became
``enable_entity_matching``. A version 2 space that carries a version 1 name is
rejected with INVALID_PARAMETER_VALUE.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, fields
from typing import Any

from pharma_semantic.databricks.common import (
    CERTIFIED,
    REF_SCHEMA,
    CompileError,
    hex_id,
    is_delta,
    uc_column,
    uc_table,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.functions import UcFunction
from pharma_semantic.databricks.joins import MANY_TO_MANY, MANY_TO_ONE, JoinEdge
from pharma_semantic.databricks.metric_views import MetricView
from pharma_semantic.databricks.uc_metadata import (
    TableDoc,
    certification,
)
from pharma_semantic.shared.knowledge import KnowledgeBase
from pharma_semantic.shared.question_file import question_key as question_key
from pharma_settings.resources import DEFAULT_NAMES

from .genie_examples import (
    DevQuestion as DevQuestion,
)
from .genie_examples import (
    _benchmark_dims,
    _dev_sql,
)
from .genie_examples import (
    load_dev_questions as load_dev_questions,
)
from .genie_instructions import (
    _permitted_rows as _permitted_rows,
)
from .genie_instructions import (
    text_instruction as text_instruction,
)

SPACE_VERSION = 2
MAX_DATA_SOURCES = 50
MAX_INSTRUCTIONS = 100
MAX_SNIPPETS = 200
MAX_TEXT_CHARS = 25_000


SPACE_TITLE = DEFAULT_NAMES.genie_title
SPACE_DESCRIPTION = (
    "Curated Genie Agent over the certified commercial, market access, field and "
    "supply tables, the ratified metric views and the knowledge functions."
)

EXTRA_SOURCES: dict[str, str] = {
    f"{REF_SCHEMA}.dc_service_regions": (
        "Which distribution center serves which states (BR-REGION-01). Join an "
        "account's state to a DC with ARRAY_CONTAINS(states, state), then to "
        "supply_demo.dbo.dc for the region."
    ),
}
"""Layer tables added to the space because dev questions need them."""

CODE_SUFFIXES = ("_cd", "_typ", "_stat", "_flg", "_grp", "_tier")
CODE_COLUMNS = frozenset(
    {"brand_nm", "spclty", "team", "region", "status", "mkt_def", "fqtr", "tier"}
)
"""Low-cardinality columns that get format assistance and entity matching."""

ITEM_KEYS = ("id", "name", "table")
RELATIONSHIP_KEY = ("source", "type", "target")
"""A concept relationship has no id, name or table: its three fields are its key."""
MAIN_TEXT = {
    "platforms": "description",
    "semantic_models": "instructions",
    "join_paths": "description",
    "metric_links": "ratified_by",
    "business_rules": "text",
    "policies": "text",
    "standards": "uri",
    "concepts": "definition",
    "concept_relationships": "type",
    "data_products": "description",
    "reports": "description",
    "teams": "description",
    "roles": "description",
    "table_status": "reason",
    "imported_sets": "source",
    "warehouse_sets": "from_table",
    "table_descriptions": "description",
    "warehouse_metadata": "comment",
    "metrics": "description",
}
"""The main text field of each kind of shared item, as in ``item_parity.yaml``."""

_ROW_TYPES = {
    MANY_TO_ONE: "FROM_RELATIONSHIP_TYPE_MANY_TO_ONE",
    MANY_TO_MANY: "FROM_RELATIONSHIP_TYPE_MANY_TO_MANY",
}


@dataclass
class GenieBuild:
    space: dict[str, Any]
    trims: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    dev_examples: list[str] = field(default_factory=list)
    dev_skipped: list[str] = field(default_factory=list)


def _column_configs(
    uc_name: str, columns: list[str], docs: dict[str, str]
) -> list[dict[str, Any]]:
    """Column descriptions, plus format assistance and entity matching for codes.

    Every documented column carries its description, the text of its UC column
    comment. A foreign catalog table cannot hold UC comments, so for it the space
    is where Genie reads them. Format assistance samples example values so Genie
    learns a code-like column's format. Entity matching indexes the values so
    Genie can match them in a question.
    """
    out = []
    for name in columns:
        col = name if is_delta(uc_name) else name.lower()
        low = col.lower()
        config: dict[str, Any] = {"column_name": col}
        if text := docs.get(name):
            config["description"] = [text]
        if low in CODE_COLUMNS or low.endswith(CODE_SUFFIXES):
            config["enable_format_assistance"] = True
            config["enable_entity_matching"] = True
        if len(config) > 1:
            out.append(config)
    return sorted(out, key=lambda c: c["column_name"])


def _join_specs(edges: list[JoinEdge], in_space: set[str]) -> list[dict[str, Any]]:
    out = []
    for e in edges:
        lt, lc = uc_column(e.left)
        rt, rc = uc_column(e.right)
        if lt not in in_space or rt not in in_space:
            continue
        left_alias = lt.rsplit(".", 1)[1]
        right_alias = e.right_alias or rt.rsplit(".", 1)[1]
        left_expr = (
            e.left_expr.format(alias=f"`{left_alias}`")
            if e.left_expr
            else f"`{left_alias}`.`{lc}`"
        )
        cond = f"{left_expr} = `{right_alias}`.`{rc}`"
        out.append(
            {
                "id": hex_id("join", e.left, e.right, e.left_expr or ""),
                "left": {"identifier": lt, "alias": left_alias},
                "right": {"identifier": rt, "alias": right_alias},
                "sql": [cond, f"--rt={_ROW_TYPES[e.cardinality]}--"],
                "comment": [e.note or f"From join path: {e.source}."],
            }
        )
    return sorted(out, key=lambda j: j["id"])


def _snippets(as_of: str) -> dict[str, list[dict[str, Any]]]:
    def item(
        kind: str, name: str, sql: str, display: str, synonyms: list[str], note: str
    ) -> dict[str, Any]:
        out: dict[str, Any] = {"id": hex_id("snippet", kind, name)}
        if kind != "filter":
            # Expressions and measures carry an alias in the version 2 format.
            out["alias"] = name
        out |= {
            "sql": [sql],
            "display_name": display,
            "synonyms": synonyms,
            "instruction": [note],
        }
        return out

    filters = [
        item(
            "filter",
            "exclude_reversals",
            "clmlns_adj.adj_stat <> 'V'",
            "Exclude reversed claims",
            ["adjudicated claims", "non-reversed claims"],
            "Paid and rejection rates exclude reversals.",
        ),
        item(
            "filter",
            "current_bom_edges",
            f"bom.eff_from <= DATE'{as_of}' AND COALESCE(bom.eff_to, "
            f"DATE'9999-12-31') >= DATE'{as_of}'",
            "Current BOM edges",
            ["active BOM", "current bill of materials"],
            "Superseded BOM rows must not be followed.",
        ),
        item(
            "filter",
            "closed_purchase_orders",
            "purch_ord.status = 'CLOSED'",
            "Closed purchase orders",
            ["closed POs", "completed orders"],
            "The late-ship rate counts closed purchase orders only.",
        ),
        item(
            "filter",
            "qualified_suppliers",
            "supplier_material.qualified_flg = 'Y'",
            "Qualified suppliers",
            ["approved suppliers", "qualified sources"],
            "Only qualified suppliers count as sources.",
        ),
    ]
    expressions = [
        item(
            "expression",
            "ndc11_from_dashed",
            "REPLACE(material_ndc_xref.ndc, '-', '')",
            "NDC11 from a dashed NDC",
            ["undashed NDC", "ndc11"],
            "Joins Fabric NDCs to pharma_demo.core.product.prod_ndc11.",
        ),
        item(
            "expression",
            "fiscal_quarter_of_call",
            "CONCAT(YEAR(call_act.call_dt), 'Q', QUARTER(call_act.call_dt))",
            "Fiscal quarter of a call",
            ["call quarter"],
            "Fiscal quarters follow calendar quarters, for example 2026Q3.",
        ),
    ]
    return {
        "filters": sorted(filters, key=lambda s: s["id"]),
        "expressions": sorted(expressions, key=lambda s: s["id"]),
        "measures": [],
    }


def build_space(
    ctx: BuildContext,
    docs: list[TableDoc],
    views: list[MetricView],
    functions: list[UcFunction],
    edges: list[JoinEdge],
    dev_questions: Sequence[DevQuestion],
) -> GenieBuild:
    trims: list[str] = []
    certified = {t for t, v in certification(ctx).items() if v == CERTIFIED}
    columns_of = {
        uc_table(t.fq_name): [c.name for c in t.columns] for t in ctx.tables()
    }
    tables: list[dict[str, Any]] = []
    for doc in sorted(docs, key=lambda d: d.uc_name):
        if doc.uc_name not in certified:
            continue
        tables.append(
            {
                "identifier": doc.uc_name,
                "description": [doc.comment],
                "column_configs": _column_configs(
                    doc.uc_name, columns_of[doc.uc_name], doc.columns
                ),
            }
        )
    for name, text in sorted(EXTRA_SOURCES.items()):
        tables.append({"identifier": name, "description": [text], "column_configs": []})
    tables.sort(key=lambda t: t["identifier"])
    metric_views: list[dict[str, Any]] = sorted(
        (
            {
                "identifier": v.fq_name,
                "description": [str(v.definition.get("comment", ""))],
                "column_configs": [],
            }
            for v in views
            if v.ratified
        ),
        key=lambda m: m["identifier"],
    )
    in_space = {t["identifier"] for t in tables}
    sources = len(tables) + len(metric_views)
    if sources > MAX_DATA_SOURCES:
        raise CompileError(f"Genie space has {sources} data sources, over the limit")

    dev_sql = _dev_sql(ctx.as_of)
    examples: list[dict[str, Any]] = []
    used, skipped = [], []
    for q in sorted(dev_questions, key=lambda q: q.id):
        sql = dev_sql.get(q.id)
        if sql is None:
            skipped.append(q.id)
            continue
        used.append(q.id)
        examples.append(
            {
                "id": hex_id("example", q.id),
                "question": [q.question],
                "sql": [line + "\n" for line in sql.splitlines()],
            }
        )
    examples.sort(key=lambda e: e["id"])
    unknown = sorted(set(dev_sql) - {q.id for q in dev_questions})
    if unknown:
        raise CompileError(f"example SQL for unknown dev questions: {unknown}")

    sql_functions = sorted(
        (
            {"id": hex_id("function", f.fq_name), "identifier": f.fq_name}
            for f in functions
        ),
        key=lambda f: (f["id"], f["identifier"]),
    )
    text = text_instruction(ctx, views, functions)
    if len(text) > MAX_TEXT_CHARS:
        raise CompileError(
            f"text instruction has {len(text)} characters, over the limit"
        )
    text_instructions = [
        {
            "id": hex_id("text", "main"),
            "content": [line + "\n" for line in text.splitlines()],
        }
    ]
    joins = _join_specs(edges, in_space)
    snippets = _snippets(ctx.as_of)

    instruction_count = 1 + len(examples) + len(sql_functions)
    if instruction_count > MAX_INSTRUCTIONS:
        raise CompileError(f"{instruction_count} instructions, over the limit")
    contributors = [
        ("data sources", sources),
        ("join specs", len(joins)),
        *((f"sql_snippets.{kind}", len(items)) for kind, items in snippets.items()),
        *(
            (f"column configs of {t['identifier']}", len(t["column_configs"]))
            for t in tables
        ),
    ]
    snippet_count = sum(n for _, n in contributors)
    if snippet_count > MAX_SNIPPETS:
        biggest = sorted(contributors, key=lambda c: (-c[1], c[0]))[:5]
        raise CompileError(
            f"the Genie space has {snippet_count} knowledge store snippets, over "
            f"the limit of {MAX_SNIPPETS} per space. The biggest contributors: "
            + ", ".join(f"{label} ({n})" for label, n in biggest)
            + "."
        )

    dims = _benchmark_dims()
    benchmarks: list[dict[str, Any]] = []
    for v in views:
        if not v.ratified:
            continue
        dim = dims.get(v.name)
        if dim is None:
            raise CompileError(f"metric view {v.name} has no benchmark dimension")
        display = str(v.definition["measures"][0].get("display_name", v.name))
        sql = (
            f"SELECT {dim}, MEASURE({v.name}) AS {v.name}\nFROM {v.fq_name}\n"
            f"GROUP BY {dim}\nORDER BY {dim}"
        )
        benchmarks.append(
            {
                "id": hex_id("benchmark", v.name),
                "question": [
                    f"What is the {display.lower()} by {dim.replace('_', ' ')}?"
                ],
                "answer": [
                    {
                        "format": "SQL",
                        "content": [line + "\n" for line in sql.splitlines()],
                    }
                ],
            }
        )
    benchmarks.sort(key=lambda b: b["id"])

    sample = sorted(
        (q.question for q in dev_questions if q.id in used),
    )[:5]
    space: dict[str, Any] = {
        "version": SPACE_VERSION,
        "config": {
            "sample_questions": [
                {"id": hex_id("sample", s), "question": [s]} for s in sample
            ]
        },
        "data_sources": {"tables": tables, "metric_views": metric_views},
        "instructions": {
            "text_instructions": text_instructions,
            "example_question_sqls": examples,
            "sql_functions": sql_functions,
            "join_specs": joins,
            "sql_snippets": snippets,
        },
        "benchmarks": {"questions": benchmarks},
    }
    space["config"]["sample_questions"].sort(key=lambda s: s["id"])
    counts = {
        "data_sources": sources,
        "tables": len(tables),
        "metric_views": len(metric_views),
        "instructions": instruction_count,
        "example_sql": len(examples),
        "functions": len(sql_functions),
        "knowledge_snippets": snippet_count,
        "join_specs": len(joins),
        "sql_snippets": sum(len(v) for v in snippets.values()),
        "text_instruction_chars": len(text),
        "benchmarks": len(benchmarks),
    }
    return GenieBuild(space, trims, counts, used, skipped)


def _uc_or_text(value: str) -> str:
    try:
        return uc_table(value)
    except CompileError:
        return value


def _items(kb: KnowledgeBase) -> dict[str, list[str]]:
    """Each shared item by ``<kind>:<key>``, with the key and main text it needs."""
    groups = {f.name: getattr(kb, f.name) for f in fields(kb) if f.name != "root"}
    groups["metrics"] = tuple(kb.metrics().values())
    if unknown := sorted(groups.keys() ^ MAIN_TEXT.keys()):
        raise CompileError(f"knowledge kinds without a main text field: {unknown}")
    out = {}
    for kind, items in groups.items():
        for item in items:
            names = [a for a in ITEM_KEYS if hasattr(item, a)][:1] or RELATIONSHIP_KEY
            key = [getattr(item, a) for a in names]
            values = (*key, getattr(item, MAIN_TEXT[kind]))
            if (name := f"{kind}:{' '.join(key)}") in out:
                raise CompileError(f"knowledge item key repeated: {name}")
            out[name] = [_uc_or_text(" ".join(v.split())) for v in values if v]
    return out


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, dict | list):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _strings(v)
    elif value is not None:
        yield str(value)


def dropped_items(kb: KnowledgeBase, build: GenieBuild) -> list[str]:
    """The shared items the space leaves out, by ``<kind>:<key>``, sorted [S4].

    It reads ``build.space``, the logical space with the frozen catalog names,
    never the physical serialized space, so the catalog names a compile uses
    do not change the list [genie-arm review SHOULD 1]. An item is in the space
    when its key and main text appear in it, the item parity test's rule for
    arm D. A concept relationship needs them on one line.
    """
    lines = [
        " ".join(ln.split()) for s in _strings(build.space) for ln in s.splitlines()
    ]
    text = " ".join(lines)
    dropped = []
    for item, needles in _items(kb).items():
        if item.startswith("concept_relationships:"):
            served = any(all(v in line for v in needles) for line in lines)
        else:
            served = all(v in text for v in needles)
        if not served:
            dropped.append(item)
    return sorted(dropped)


def space_request(serialized: str, *, title: str = SPACE_TITLE) -> dict[str, Any]:
    """The body of the create and update calls. ``serialized`` is the JSON string."""
    return {
        "title": title,
        "description": SPACE_DESCRIPTION,
        "warehouse_id": "{{WAREHOUSE_ID}}",
        "parent_path": "{{PARENT_PATH}}",
        "serialized_space": serialized,
    }


__all__ = [
    "MAX_DATA_SOURCES",
    "MAX_INSTRUCTIONS",
    "MAX_SNIPPETS",
    "MAX_TEXT_CHARS",
    "DevQuestion",
    "GenieBuild",
    "build_space",
    "dropped_items",
    "load_dev_questions",
    "question_key",
    "space_request",
    "text_instruction",
]
