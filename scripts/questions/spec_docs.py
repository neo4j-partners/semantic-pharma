"""Render the question authors' business spec and data dictionary.

The business spec compiles from the shared knowledge files and the data
dictionary from the generator's manifest. Every table name in both is fully
qualified and lower case, as an author's SQL reaches it: Databricks tables as
``pharma_demo.<schema>.<table>`` and Fabric tables through the foreign catalog
as ``supply_demo.dbo.<table>``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pharma_data.spec import TABLES, TableSpec
from pharma_semantic.shared.knowledge import (
    KnowledgeBase,
    KnowledgeError,
    SemanticModel,
)
from pharma_semantic.shared.manifest import (
    FEDERATED_NAMESPACE,
    SOURCE_PLATFORMS,
    Manifest,
)
from pharma_semantic.shared.tool_contract import Platform

# A dotted identifier run, such as core.account.parent_account_id.
_RUN = re.compile(r"(?<![\w.])[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")


def _author(table: TableSpec) -> str:
    if table.platform == Platform.FABRIC:
        return f"{FEDERATED_NAMESPACE}.{table.name.lower()}"
    return f"{table.namespace}.{table.name}"


# Each way the knowledge text writes a table, lower case, to its author name.
_FULL = {f"{t.namespace}.{t.name}".lower(): _author(t) for t in TABLES}
_SHORT = {f"{t.schema}.{t.name}".lower(): _author(t) for t in TABLES}
_BARE = {t.name.lower(): _author(t) for t in TABLES}
_COLUMNS = frozenset(c.name.lower() for t in TABLES for c in t.columns)


def author_name(ref: str) -> str:
    """The author name of a fully qualified table reference."""
    return _FULL[ref.lower()]


def _qualify_run(match: re.Match[str]) -> str:
    parts = match[0].split(".")
    low = [p.lower() for p in parts]
    for size, names in ((3, _FULL), (2, _SHORT)):
        if (key := ".".join(low[:size])) in names:
            return ".".join([names[key], *parts[size:]])
    # A bare name is a table when a column follows it, or when it is an
    # identifier that no column shares. Single words such as "prescriber" are
    # left alone, because they are also business words.
    table = _BARE.get(low[0])
    if table and (len(parts) > 1 or ("_" in low[0] and low[0] not in _COLUMNS)):
        return ".".join([table, *parts[1:]])
    return match[0]


def qualify(text: str) -> str:
    """Write every table reference in ``text`` as its author name."""
    return _RUN.sub(_qualify_run, text)


def _code(items: Iterable[str]) -> str:
    return ", ".join(f"`{item}`" for item in items)


def _platforms(kb: KnowledgeBase) -> list[str]:
    lines = ["## Platforms and names", ""]
    for p in kb.platforms:
        form = f"{p.namespace_prefix}.<schema>.<table>"
        if p.federated_namespace:
            form = f"{p.federated_namespace.lower()}.<table>"
        schemas = _code(p.schemas)
        lines.append(f"- **{p.name}:** Tables are `{form}`. Schemas: {schemas}.")
    return [*lines, ""]


def _glossary(kb: KnowledgeBase) -> list[str]:
    lines = ["## Glossary", ""]
    for c in kb.concepts:
        lines.append(f"- **{c.name}:** {c.definition}")
        if c.synonyms:
            lines.append(f"  Also called: {', '.join(c.synonyms)}.")
        lines += [
            f"  Recorded in `{author_name(m.table)}`: {_code(m.columns)}."
            for m in c.maps_to
        ]
    return [*lines, ""]


def _expression(model: SemanticModel, expression: str) -> str:
    """The metric formula, with each dataset name replaced by its table."""
    sources = {d.name: d.source for d in model.datasets}
    alias = re.compile(rf"(?<![\w.])({'|'.join(sources)})(?!\w)")
    return alias.sub(lambda m: sources[m[1]], expression)


def _metrics(kb: KnowledgeBase) -> list[str]:
    links = {link.name: link for link in kb.metric_links}
    lines = ["## Metrics", ""]
    for model in kb.semantic_models:
        lines += [f"### {model.name} metrics", "", model.instructions, ""]
        for metric in model.metrics:
            link = links[metric.name]
            lines += [
                f"#### {metric.name}",
                "",
                f"- **Definition:** {metric.description}",
                f"- **Formula:** `{_expression(model, metric.expression)}`",
                f"- **Ratification:** {link.status}, owned by {link.ratified_by}.",
                f"- **Measures:** {link.measures}",
                f"- **Computed from:** {_code(link.computed_from)}",
            ]
            if link.variant_of:
                lines.append(f"- **Variant of:** {link.variant_of}. Use it instead.")
            lines.append("")
    return lines


def _reports(kb: KnowledgeBase) -> list[str]:
    lines = ["## Reports", ""]
    for r in kb.reports:
        lines += [
            f"- **{r.name}:** {r.description} Owner: {r.owner}.",
            f"  Reads {_code(map(author_name, r.reads))}. Metrics: {_code(r.metrics)}.",
        ]
    return [*lines, ""]


def _rules(kb: KnowledgeBase) -> list[str]:
    lines = ["## Business rules", ""]
    for r in kb.business_rules:
        lines += [
            f"### {r.id}: {r.name}",
            "",
            f"Owner: {r.owner}. Concepts: {', '.join(r.concepts)}.",
            "",
            r.text,
            "",
        ]
    return lines


def _policies(kb: KnowledgeBase) -> list[str]:
    lines = ["## Policies", ""]
    for p in kb.policies:
        lines += [f"### {p.id}: {p.name}", "", f"- **Rule:** {p.text}"]
        lines += [f"- **Source agreement:** {p.source_agreement}"]
        lines += [
            f"- **Effect:** {p.effect}",
            f"- **Purposes:** {', '.join(p.purposes)}",
        ]
        if p.tables:
            lines.append(f"- **Tables:** {_code(map(author_name, p.tables))}")
        if p.columns:
            lines.append(f"- **Columns:** {_code(map(qualify, p.columns))}")
        if p.table_status:
            lines.append(f"- **Tables marked:** {', '.join(p.table_status)}")
        lines.append(f"- **Applies to roles:** {', '.join(p.applies_to_roles)}")
        if p.permits_roles:
            lines.append(f"- **Permitted roles:** {', '.join(p.permits_roles)}")
        lines += [f"- **Owner:** {p.owner}", f"- **Alternative:** {p.alternative}", ""]
    return lines


def _joins(kb: KnowledgeBase) -> list[str]:
    lines = ["## Join paths", ""]
    for j in kb.join_paths:
        lines += [
            f"### {j.name}",
            "",
            f"From {j.from_concept} to {j.to_concept}, on {', '.join(j.platforms)}.",
            "",
            j.description,
            "",
        ]
        if j.transform:
            lines += [f"- **Key transform:** {j.transform}"]
        if j.max_depth is not None:
            lines += [f"- **Most levels:** {j.max_depth}"]
        lines += [f"- **Steps:** {' then '.join(f'`{s}`' for s in j.steps)}", ""]
    return lines


def _table_status(kb: KnowledgeBase) -> list[str]:
    lines = [
        "## Deprecated and sandbox tables",
        "",
        "A table not listed here is ratified.",
        "",
        "| Table | Marked | Reason | Use instead |",
        "|---|---|---|---|",
    ]
    for t in kb.table_status:
        instead = f"`{author_name(t.replaced_by)}`" if t.replaced_by else ""
        lines.append(
            f"| `{author_name(t.table)}` | {t.status} | {t.reason or ''} | {instead} |"
        )
    return [*lines, ""]


def _platform_of(kb: KnowledgeBase, ref: str) -> str:
    for p in kb.platforms:
        if ref.startswith(f"{p.namespace_prefix}."):
            return p.name
    raise KnowledgeError(f"{ref}: no platform in platforms.yaml has its namespace")


def _products(kb: KnowledgeBase) -> list[str]:
    lines = [
        "## System of record",
        "",
        "Only the tables a data product lists are authoritative sources for the "
        "concepts it realizes.",
        "",
    ]
    for d in kb.data_products:
        lines += [
            f"### {d.name}",
            "",
            f"{d.description} Owner: {d.owner}. Standing: {d.status}.",
            f"Realizes: {', '.join(d.realizes)}.",
            "",
            "| Table of record | Platform |",
            "|---|---|",
            *(f"| `{author_name(t)}` | {_platform_of(kb, t)} |" for t in d.tables),
            "",
        ]
    return lines


def _reference(kb: KnowledgeBase) -> list[str]:
    lines = ["## Reference data outside the warehouses", ""]
    for s in kb.imported_sets:
        rules = f" Rules: {', '.join(s.rules)}." if s.rules else ""
        # The prior_decisions source names the eval question it was seeded for.
        source = "" if s.name == "prior_decisions" else f" From the {s.source}."
        lines.append(
            f"- **{s.name}:**{source} Key: {_code(s.key)}. "
            f"Fields: {_code(s.fields)}.{rules}"
        )
    return [*lines, ""]


def _org(kb: KnowledgeBase) -> list[str]:
    lines = ["## Teams, roles and purposes", "", "### Teams", ""]
    lines += [f"- **{t.name}:** {t.description}" for t in kb.teams]
    lines += ["", "### Roles", "", "| Role | Team | Description |", "|---|---|---|"]
    lines += [f"| {r.name} | {r.team} | {r.description} |" for r in kb.roles]
    lines += ["", "### Restricted purposes", ""]
    for p in kb.policies:
        context = p.purpose_context
        for entry in p.purpose_keywords:
            words = f"Signal words: {', '.join(entry.keywords)}."
            if context and entry.category in context.categories:
                words += f" It counts only with one of: {', '.join(context.words)}."
            lines.append(f"- **{entry.category}** ({p.id}): {words}")
    return [*lines, ""]


def business_spec(kb: KnowledgeBase) -> str:
    """The business spec, compiled from the knowledge base."""
    lines = [
        "# Business spec",
        "",
        "This file is generated from the shared knowledge files. Do not edit it.",
        "",
    ]
    for section in (
        _platforms,
        _glossary,
        _metrics,
        _reports,
        _rules,
        _policies,
        _joins,
        _table_status,
        _products,
        _reference,
        _org,
    ):
        lines += section(kb)
    return qualify("\n".join(lines).rstrip() + "\n")


def data_dictionary(manifest: Manifest) -> str:
    """The data dictionary: every table's columns, types, comments and rows."""
    lines = [
        "# Data dictionary",
        "",
        "This file is generated from the data manifest. Do not edit it.",
        "",
    ]
    for platform in SOURCE_PLATFORMS:
        lines += [f"## {platform.value.title()}", ""]
        for t in (t for t in manifest.tables if t.platform is platform):
            comment = f"{t.comment} " if t.comment else ""
            lines += [
                f"### `{t.federated_name or t.fq_name}`",
                "",
                f"{comment}Rows: {t.row_count}.",
                "",
                "| Column | Type | Comment |",
                "|---|---|---|",
                *(f"| {c.name} | {c.type} | {c.comment} |" for c in t.columns),
                "",
            ]
    return qualify("\n".join(lines).rstrip() + "\n")
