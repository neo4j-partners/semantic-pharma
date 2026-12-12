"""Schema and loader for the shared knowledge files in ``semantic/shared/knowledge/``.

Each YAML file is checked by a Pydantic input model and built into frozen
dataclasses. The models reject missing and unknown keys and wrong types, and name
the file and field of each problem. The loader does not check names against the
manifest. ``validate.py`` does that.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import yaml

from pharma_settings.resources import DEFAULT_NAMES

from .knowledge_files import (
    BusinessRulesFile,
    DataProductsFile,
    DomainFile,
    OrgFile,
    PlatformsFile,
    ReferenceSetsFile,
    TableDescriptionsFile,
    TableStatusFile,
    WarehouseMetadataFile,
)
from .knowledge_input import Input, parse
from .knowledge_model import JoinPathsFile, MetricLinksFile, SemanticModelFile
from .knowledge_policy import (
    KNOWN_ROLES,
    ROLE_SEPARATOR,
    UNKNOWN_ROLE,
    PoliciesFile,
    column_policies,
    match_purpose,
    policy_columns,
    purpose_context_patterns,
    purpose_keywords,
    ratified_metrics_by_column,
    restricts_table,
    role_names,
    split_column,
    unknown_role_error,
)
from .knowledge_schema import (
    DEFAULT_KNOWLEDGE_DIR,
    ENTITY_ID,
    METRIC_STATUSES,
    PLATFORM_NAMES,
    POLICY_EFFECTS,
    RATIFIED,
    REPO_KNOWLEDGE_DIR,
    TABLE_STATUSES,
    AuditorFlags,
    Concept,
    DataProduct,
    ImportedSet,
    KnowledgeBase,
    KnowledgeError,
    Policy,
    SemanticModel,
    WarehouseSet,
    metric_guidance,
    phrase_pattern,
)


def _check_ids(kind: str, entries: Iterable[Concept | DataProduct]) -> None:
    """Every id of one kind is an RFC-1034 label and no two entries share one.

    The ids become Databricks domain ids and page names and the ``id`` property of
    the Neo4j nodes, so both arms name each entity the same way.
    """
    seen: dict[str, str] = {}
    for entry in entries:
        if not ENTITY_ID.fullmatch(entry.id):
            raise KnowledgeError(
                f"{kind} {entry.name!r}: id {entry.id!r} is not an RFC-1034 label. "
                "Use 1 to 63 lower-case letters, digits and hyphens, starting with a "
                "letter and ending with a letter or digit."
            )
        if entry.id in seen:
            raise KnowledgeError(
                f"{kind} {entry.name!r}: id {entry.id!r} is already used by "
                f"{seen[entry.id]!r}"
            )
        seen[entry.id] = entry.name


def _read_yaml(path: Path, fills: Mapping[str, str] | None = None) -> dict[str, Any]:
    """One knowledge file, with the catalog names and each ``fills`` key replaced."""
    try:
        text = DEFAULT_NAMES.render(path.read_text(encoding="utf-8"))
        for placeholder, value in (fills or {}).items():
            text = text.replace(placeholder, value)
        data = yaml.safe_load(text)
    except FileNotFoundError as exc:
        raise KnowledgeError(f"missing knowledge file {path}") from exc
    except yaml.YAMLError as exc:
        raise KnowledgeError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise KnowledgeError(f"{path}: expected a mapping at the top level")
    return data


def load_policies(root: Path = DEFAULT_KNOWLEDGE_DIR) -> tuple[Policy, ...]:
    """Load and shape-check ``policies.yaml`` under ``root``."""
    data = _read_yaml(root / "policies.yaml")
    return tuple(p.build() for p in parse(PoliciesFile, data, "policies.yaml").policies)


def load_knowledge(root: Path = DEFAULT_KNOWLEDGE_DIR) -> KnowledgeBase:
    """Load and shape-check every knowledge file under ``root``."""

    def read[M: Input](model: type[M], name: str) -> M:
        return parse(model, _read_yaml(root / name), name)

    platforms = read(PlatformsFile, "platforms.yaml")
    model = read(SemanticModelFile, "semantic_model.yaml")
    joins = read(JoinPathsFile, "join_paths.yaml")
    links = read(MetricLinksFile, "metric_links.yaml")
    rules = read(BusinessRulesFile, "business_rules.yaml")
    domain = read(DomainFile, "domain.yaml")
    products = read(DataProductsFile, "data_products.yaml")
    org = read(OrgFile, "org.yaml")
    status = read(TableStatusFile, "table_status.yaml")
    refsets = read(ReferenceSetsFile, "reference_sets.yaml")
    descriptions = read(TableDescriptionsFile, "table_descriptions.yaml")
    metadata = read(WarehouseMetadataFile, "warehouse_metadata.yaml")

    data_products = tuple(p.build() for p in products.data_products)
    _check_ids("data product", data_products)
    concepts = tuple(c.build() for c in domain.concepts)
    _check_ids("concept", concepts)

    return KnowledgeBase(
        platforms=tuple(p.build() for p in platforms.platforms),
        semantic_models=tuple(m.build() for m in model.semantic_model),
        join_paths=tuple(j.build() for j in joins.join_paths),
        metric_links=links.build(),
        business_rules=tuple(r.build() for r in rules.business_rules),
        policies=load_policies(root),
        standards=domain.build_standards(),
        concepts=concepts,
        concept_relationships=domain.build_relationships(),
        data_products=data_products,
        reports=tuple(r.build() for r in products.reports),
        teams=tuple(t.build() for t in org.teams),
        roles=tuple(r.build() for r in org.roles),
        table_status=tuple(t.build() for t in status.tables),
        imported_sets=tuple(s.build() for s in refsets.imported),
        warehouse_sets=tuple(s.build() for s in refsets.warehouse),
        table_descriptions=tuple(d.build() for d in descriptions.tables),
        warehouse_metadata=tuple(m.build() for m in metadata.tables),
        root=root,
    )


__all__ = [
    "DEFAULT_KNOWLEDGE_DIR",
    "KNOWN_ROLES",
    "METRIC_STATUSES",
    "PLATFORM_NAMES",
    "POLICY_EFFECTS",
    "RATIFIED",
    "REPO_KNOWLEDGE_DIR",
    "ROLE_SEPARATOR",
    "TABLE_STATUSES",
    "UNKNOWN_ROLE",
    "AuditorFlags",
    "Concept",
    "DataProduct",
    "ImportedSet",
    "KnowledgeBase",
    "KnowledgeError",
    "Policy",
    "SemanticModel",
    "WarehouseSet",
    "column_policies",
    "load_knowledge",
    "load_policies",
    "match_purpose",
    "metric_guidance",
    "phrase_pattern",
    "policy_columns",
    "purpose_context_patterns",
    "purpose_keywords",
    "ratified_metrics_by_column",
    "restricts_table",
    "role_names",
    "split_column",
    "unknown_role_error",
]
