"""The native Snowflake knowledge files in ``semantic/snowflake/knowledge/``.

The platform files, the metric specs and the certified queries there are written
with Snowflake names [snowflake.md step 6.1]. The other knowledge files are the
neutral ones in ``semantic/shared/knowledge/``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from pharma_semantic.shared.tool_contract import Platform

from .certified import CertifiedQuery, load_certified
from .graph_mapping import TraceMapping, TraceMappingsFile
from .knowledge import _read_yaml, load_knowledge
from .knowledge_files import DomainFile, PlatformsFile
from .knowledge_input import Input, parse
from .knowledge_model import JoinPathsFile, SemanticModelFile
from .knowledge_schema import (
    DATABASE_PLACEHOLDER,
    REPO_KNOWLEDGE_DIR,
    KnowledgeBase,
    KnowledgeError,
)
from .manifest import ColumnEntry, Manifest, TableEntry
from .metric_specs import SharedMetricSpec, load_metric_specs
from .validate import ValidationReport, snowflake_rules, validate_platform

NATIVE_DIR = REPO_KNOWLEDGE_DIR.parents[1] / "snowflake" / "knowledge"
_TRACE_FILE = "graph_mapping.yaml"
_SUPPLY_SCHEMA = "SUPPLY"


@dataclass(frozen=True)
class NativeKnowledge:
    database: str
    knowledge: KnowledgeBase
    """The native platform files over the neutral files."""
    metrics: dict[str, SharedMetricSpec]
    certified: tuple[CertifiedQuery, ...]
    traces: dict[str, TraceMapping]
    """The graph mapping of each certified query, by name."""


def load_native(
    database: str,
    as_of: str,
    *,
    root: Path = NATIVE_DIR,
    shared: Path = REPO_KNOWLEDGE_DIR,
) -> NativeKnowledge:
    """Load the native files for a database and an ISO as-of date."""
    fills = {DATABASE_PLACEHOLDER: database}

    def read[M: Input](model: type[M], name: str) -> M:
        return parse(model, _read_yaml(root / name, fills), name)

    platforms = read(PlatformsFile, "platforms.yaml")
    models = read(SemanticModelFile, "semantic_model.yaml")
    joins = read(JoinPathsFile, "join_paths.yaml")
    domain = read(DomainFile, "domain.yaml")
    knowledge = replace(
        load_knowledge(shared),
        platforms=tuple(p.build() for p in platforms.platforms),
        semantic_models=tuple(m.build() for m in models.semantic_model),
        join_paths=tuple(j.build() for j in joins.join_paths),
        standards=domain.build_standards(),
        concepts=tuple(c.build() for c in domain.concepts),
        concept_relationships=domain.build_relationships(),
    )
    folder = root / "certified"
    certified = load_certified(folder, dialect="snowflake", database=database)
    raw = _read_yaml(folder / _TRACE_FILE, fills)
    traces = parse(TraceMappingsFile, raw, _TRACE_FILE).graph_mapping
    if wrong := sorted({q.name for q in certified} ^ set(traces)):
        raise KnowledgeError(f"{_TRACE_FILE}: no query or no mapping for {wrong}")
    metrics = load_metric_specs(as_of, root, database=database, links_root=shared)
    return NativeKnowledge(database, knowledge, metrics, tuple(certified), traces)


def _native_table(table: TableEntry, database: str) -> TableEntry:
    fabric = table.platform is Platform.FABRIC
    schema = _SUPPLY_SCHEMA if fabric else table.namespace.split(".", 1)[1].upper()
    return replace(
        table,
        platform=Platform.SNOWFLAKE,
        namespace=f"{database}.{schema}",
        name=table.name.upper(),
        columns=tuple(
            ColumnEntry(c.name.upper(), c.type, c.comment) for c in table.columns
        ),
    )


def native_manifest(manifest: Manifest, database: str) -> Manifest:
    """The source manifest with every table and column as Snowflake names it."""
    tables = tuple(_native_table(t, database) for t in manifest.tables)
    return replace(manifest, tables=tables)


def validate_native(native: NativeKnowledge, manifest: Manifest) -> ValidationReport:
    """Check the names in the native platform files and graph mappings."""
    mappings = {
        name: spec.graph_mapping.tables
        for name, spec in native.metrics.items()
        if spec.graph_mapping
    } | {name: trace.tables for name, trace in native.traces.items()}
    return validate_platform(
        native.knowledge,
        native_manifest(manifest, native.database),
        snowflake_rules(native.database),
        mappings,
    )
