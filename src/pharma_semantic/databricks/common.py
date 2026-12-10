"""Names, SQL quoting and the plan types shared by every compiler in this package."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from pharma_semantic.shared.manifest import DATABRICKS_PREFIX
from pharma_semantic.shared.reference_sql import SqlBuildError
from pharma_semantic.shared.reference_sql import sql_str as sql_str
from pharma_semantic.shared.reference_sql import uc_table as uc_table
from pharma_semantic.shared.tags_constraints import (
    CERTIFICATION_TAG as CERTIFICATION_TAG,
)
from pharma_semantic.shared.tags_constraints import CERTIFIED as CERTIFIED
from pharma_semantic.shared.tags_constraints import DEPRECATED as DEPRECATED
from pharma_settings.resources import DEFAULT_NAMES

LAYER_CATALOG = DEFAULT_NAMES.semantic_catalog
METRICS_SCHEMA = f"{LAYER_CATALOG}.metrics"
REF_SCHEMA = f"{LAYER_CATALOG}.ref"
TOOLS_SCHEMA = f"{LAYER_CATALOG}.tools"
MEMORY_SCHEMA = f"{LAYER_CATALOG}.memory"
TABLE_DOCS = f"{REF_SCHEMA}.table_docs"
"""Table and column docs for every ratified table, foreign tables included."""
TABLE_DOCS_FUNCTION = f"{TOOLS_SCHEMA}.table_docs"
"""Reads ``TABLE_DOCS`` with the owner's rights. ``uc_describe`` calls it."""
JOIN_PATHS_FUNCTION = f"{TOOLS_SCHEMA}.join_paths"
"""The approved join paths, one row per step. ``uc_join_path`` reads it."""
CONTEXT_STORE_FUNCTION = f"{TOOLS_SCHEMA}.context_store"
"""D's store, one row per ``CONTEXT_STORE`` table. ``uc_get_context`` reads it."""
CONTEXT_STORE: dict[str, str] = {
    f"{REF_SCHEMA}.catalog_tables": "table platform description comment "
    "status_listed columns",
    f"{REF_SCHEMA}.table_status": "source_table status replaced_by reason",
    f"{REF_SCHEMA}.policies": "id name effect text source_agreement alternative "
    "purposes applies_to_roles permits_roles tables columns table_status",
    f"{REF_SCHEMA}.certified_queries": "name description inputs text tables",
    f"{REF_SCHEMA}.platforms": "name namespace_prefix schemas description "
    "federated_namespace",
    f"{REF_SCHEMA}.semantic_models": "name instructions metrics",
    f"{REF_SCHEMA}.metric_links": "name measures ratified_by status computed_from "
    "variant_of",
    f"{REF_SCHEMA}.business_rules": "id name owner concepts text",
    f"{REF_SCHEMA}.standards": "key name uri",
    f"{REF_SCHEMA}.concepts": "id name area definition aligned_with maps_to "
    "synonyms id_prefixes",
    f"{REF_SCHEMA}.concept_relationships": "source type target",
    f"{REF_SCHEMA}.data_products": "id name owner status description tables realizes",
    f"{REF_SCHEMA}.reports": "name owner description reads metrics",
    f"{REF_SCHEMA}.teams": "name description",
    f"{REF_SCHEMA}.roles": "role team description",
    f"{REF_SCHEMA}.join_paths": "name from_concept to_concept platforms description "
    "steps transform max_depth",
    f"{MEMORY_SCHEMA}.prior_decisions": "id question answer role when artifacts_used "
    "sql",
}
"""The store tables P1 reads, each with the columns it reads (dbx-layer-7 rule 2)."""
LAYER_SCHEMAS: dict[str, str] = {
    METRICS_SCHEMA: "Metric views compiled from the shared semantic model.",
    REF_SCHEMA: "Reference sets, policies and table status from the shared knowledge.",
    TOOLS_SCHEMA: "UC SQL functions for the certified supply queries, reference "
    "sets and policy checks, plus governance functions and the table docs lookup.",
    MEMORY_SCHEMA: "Decision memory seeded from the shared knowledge.",
}


CompileError = SqlBuildError
"""The shared knowledge cannot be compiled into the Databricks layer."""


def ident(name: str) -> str:
    """Quote one identifier part with backticks."""
    return "`" + name.replace("`", "``") + "`"


def uc_column(ref: str) -> tuple[str, str]:
    """Split a column reference into its UC table name and column name."""
    table, _, column = ref.rpartition(".")
    uc = uc_table(table)
    return uc, column.lower() if uc != table else column


def is_delta(uc_name: str) -> bool:
    """Delta tables live in ``pharma_demo``. Federated tables are foreign tables."""
    return uc_name.startswith(f"{DATABRICKS_PREFIX}.")


def hex_id(*parts: str) -> str:
    """A stable 32-character hex id for a Genie or plan entry."""
    data = "\x1f".join(parts).encode("utf-8")
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def scoped_metadata_id(
    name: str, semantic_catalog: str, *, separator: str = "-"
) -> str:
    """Scope a Domain, Page or governed tag identity to a renamed catalog."""
    if semantic_catalog == LAYER_CATALOG:
        return name
    suffix = hex_id(semantic_catalog, name)
    # Domain IDs and Page names must fit in one RFC 1034 label.
    prefix = name[: 63 - len(separator) - len(suffix)].rstrip(separator)
    return f"{prefix}{separator}{suffix}"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


@dataclass(frozen=True)
class Statement:
    """One SQL statement in the deploy plan, without a trailing semicolon."""

    section: str
    sql: str


@dataclass(frozen=True)
class ApiCall:
    """One REST call in the deploy plan. Values in ``{{...}}`` resolve at deploy."""

    section: str
    method: str
    path: str
    body: dict[str, Any] = field(default_factory=dict)
    update_method: str | None = None
    update_path: str | None = None
    """Where the same body goes when the object already exists, so a re-run updates
    it instead of creating a duplicate."""


def render_sql_file(header: str, statements: list[Statement]) -> str:
    lines = [f"-- {line}" if line else "--" for line in header.strip().splitlines()]
    body = "\n\n".join(f"{s.sql.rstrip()};" for s in statements)
    return "\n".join(lines) + "\n\n" + body + "\n"
