"""Shared knowledge data types."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

_BUNDLED_KNOWLEDGE = Path(__file__).with_name("_knowledge")
if _BUNDLED_KNOWLEDGE.is_dir():
    DEFAULT_KNOWLEDGE_DIR = REPO_KNOWLEDGE_DIR = _BUNDLED_KNOWLEDGE
else:
    # Local CLIs accept a relative input directory. Tools use the checkout's copy.
    DEFAULT_KNOWLEDGE_DIR = Path("semantic/shared/knowledge")
    REPO_KNOWLEDGE_DIR = Path(__file__).resolve().parents[3] / DEFAULT_KNOWLEDGE_DIR

DATABASE_PLACEHOLDER = "${SNOWFLAKE_DATABASE}"
"""Stands for the database name in the native Snowflake files."""

POLICY_EFFECTS = frozenset({"deny", "allow_only", "mask"})
TABLE_STATUSES = frozenset({"deprecated", "sandbox"})
RATIFIED = "ratified"
"""The status of a ratified metric. A table no status entry marks is ratified too."""
METRIC_STATUSES = frozenset({RATIFIED, "unratified"})
PLATFORM_NAMES = frozenset({"databricks", "fabric"})
PURPOSE_WORD = re.compile(r"^[a-z0-9]+( [a-z0-9]+)*$")
"""A purpose keyword or context word: lowercase words split by single spaces.

The limit keeps every pattern from ``phrase_pattern`` free of regex syntax, so
Python ``re``, Databricks ``RLIKE`` and DuckDB read it the same way.
"""
NOT_ALNUM = "[^a-z0-9]"
"""One character that is not a lowercase letter or a digit: a word edge."""
ENTITY_ID = re.compile(r"^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$")
"""An RFC-1034 label: the form of every data product and concept id."""


class KnowledgeError(ValueError):
    """A knowledge file is missing, unreadable or has a malformed entry."""


# ---------------------------------------------------------------- platforms.yaml


@dataclass(frozen=True)
class PlatformSpec:
    name: str
    namespace_prefix: str
    schemas: tuple[str, ...]
    case: str
    description: str
    federated_namespace: str | None = None


# ---------------------------------------------------------------- semantic_model.yaml


@dataclass(frozen=True)
class Dataset:
    name: str
    source: str
    fields: tuple[str, ...]
    """The ANSI_SQL expression of each field. For datasets these are column names."""
    primary_key: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class Relationship:
    name: str
    from_dataset: str
    to_dataset: str
    from_columns: tuple[str, ...]
    to_columns: tuple[str, ...]


@dataclass(frozen=True)
class Metric:
    name: str
    description: str
    expression: str


@dataclass(frozen=True)
class SemanticModel:
    name: str
    description: str
    instructions: str
    datasets: tuple[Dataset, ...]
    relationships: tuple[Relationship, ...]
    metrics: tuple[Metric, ...]


# ---------------------------------------------------------------- other files


@dataclass(frozen=True)
class JoinPath:
    name: str
    from_concept: str
    to_concept: str
    platforms: tuple[str, ...]
    description: str
    steps: tuple[str, ...]
    transform: str | None = None
    max_depth: int | None = None


@dataclass(frozen=True)
class MetricLink:
    name: str
    measures: str
    ratified_by: str
    status: str
    computed_from: tuple[str, ...]
    variant_of: str | None = None


def metric_guidance(status: str | None, variant_of: str | None) -> str | None:
    """What an agent does with a metric of this status, in one or two sentences.

    A ratified metric, or one with no status, has no guidance. Any other metric
    is refused, and the metric it is a variant of is named as the one to use.
    Both arms give these words: the Genie text and get_context's metrics.
    """
    if status is None or status == "ratified":
        return None
    instead = f" Use {variant_of} instead." if variant_of else ""
    return f"Refuse to report it.{instead}"


@dataclass(frozen=True)
class BusinessRule:
    id: str
    name: str
    owner: str
    concepts: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class PurposeKeywords:
    """Words or phrases that signal one purpose category in a free-text purpose.

    Each one matches as a whole word or phrase (see ``phrase_pattern``). Both
    arms' check_policy match against the same list.
    """

    category: str
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class PurposeContext:
    """Purpose categories that count only when the purpose names one of
    ``words`` as a whole word or phrase, such as a ranking that is about reps."""

    categories: tuple[str, ...]
    words: tuple[str, ...]

    @property
    def pattern(self) -> str:
        """A regex that finds any of ``words`` as a whole word or phrase."""
        return phrase_pattern(self.words)


def phrase_pattern(phrases: Iterable[str]) -> str:
    """A regex that finds any of ``phrases`` as a whole word or phrase.

    The match runs on lowercased text. A phrase must start and end at a word
    edge: the start or end of the text or a character that is not a letter or a
    digit. A space inside a phrase matches any run of such characters or none,
    so "sales force" finds "sales force", "sales-force" and "salesforce". The
    pattern reads the same in Python ``re``, Databricks ``RLIKE`` and DuckDB.
    """
    sep = f"{NOT_ALNUM}*"
    alternatives = "|".join(sep.join(p.split(" ")) for p in phrases)
    return f"(^|{NOT_ALNUM})({alternatives})({NOT_ALNUM}|$)"


@dataclass(frozen=True)
class AuditorFlags:
    """What the auditor flags when an arm that must not see the semantic layer
    reaches it: names in any form, schemas and catalogs read, functions called and
    statement kinds run."""

    arms: tuple[str, ...]
    names: tuple[str, ...]
    schemas: tuple[str, ...]
    statements: tuple[str, ...]
    catalogs: tuple[str, ...] = ()
    functions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Policy:
    id: str
    name: str
    source_agreement: str
    effect: str
    text: str
    purposes: tuple[str, ...]
    applies_to_roles: tuple[str, ...]
    owner: str
    alternative: str
    tables: tuple[str, ...] = ()
    columns: tuple[str, ...] = ()
    table_status: tuple[str, ...] = ()
    permits_roles: tuple[str, ...] = ()
    purpose_keywords: tuple[PurposeKeywords, ...] = ()
    purpose_context: PurposeContext | None = None
    auditor_flags: AuditorFlags | None = None
    implementation_note: str = ""
    """How the deployment enforces the policy. For people only: neither arm
    compiles or returns it."""


@dataclass(frozen=True)
class Standard:
    key: str
    name: str
    uri: str


@dataclass(frozen=True)
class ConceptMapping:
    table: str
    columns: tuple[str, ...]


@dataclass(frozen=True)
class Concept:
    id: str
    name: str
    area: str
    definition: str
    aligned_with: tuple[tuple[str, str], ...]
    maps_to: tuple[ConceptMapping, ...]
    synonyms: tuple[str, ...] = ()
    """Words and phrases a question may use for the concept, such as "customer"."""
    id_prefixes: tuple[str, ...] = ()
    """Prefixes of the concept's ids, such as ``RM`` in ``RM-221``."""


@dataclass(frozen=True)
class ConceptRelationship:
    source: str
    type: str
    target: str


@dataclass(frozen=True)
class DataProduct:
    id: str
    name: str
    owner: str
    status: str
    description: str
    tables: tuple[str, ...]
    realizes: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    name: str
    owner: str
    description: str
    reads: tuple[str, ...]
    metrics: tuple[str, ...]


@dataclass(frozen=True)
class Team:
    name: str
    description: str


@dataclass(frozen=True)
class OrgRole:
    name: str
    team: str
    description: str


@dataclass(frozen=True)
class TableStatus:
    table: str
    status: str
    replaced_by: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class ImportedSet:
    name: str
    source: str
    key: tuple[str, ...]
    fields: tuple[str, ...]
    optional: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(f for f in self.fields if f not in self.optional)


@dataclass(frozen=True)
class WarehouseSet:
    name: str
    key: str
    from_table: str
    fields: dict[str, str]
    """Output field name to the fully qualified column it comes from."""
    join: str | None = None


@dataclass(frozen=True)
class ColumnFacts:
    """Facts about one column beyond its description (contract P2)."""

    allowed_values: tuple[str, ...] = ()
    unit: str | None = None
    status: str | None = None
    """certified, deprecated or sandbox."""


@dataclass(frozen=True)
class TableDescription:
    table: str
    description: str
    columns: dict[str, str]
    facts: dict[str, ColumnFacts] = field(default_factory=dict)
    """Column facts by column name, each citing its b2-diagnosis.md item."""


@dataclass(frozen=True)
class WarehouseMetadata:
    """Frozen original-level metadata for one table, served by ``describe_table``."""

    table: str
    comment: str | None
    comment_recovered: bool
    not_null: tuple[str, ...]


@dataclass(frozen=True)
class KnowledgeBase:
    platforms: tuple[PlatformSpec, ...]
    semantic_models: tuple[SemanticModel, ...]
    join_paths: tuple[JoinPath, ...]
    metric_links: tuple[MetricLink, ...]
    business_rules: tuple[BusinessRule, ...]
    policies: tuple[Policy, ...]
    standards: tuple[Standard, ...]
    concepts: tuple[Concept, ...]
    concept_relationships: tuple[ConceptRelationship, ...]
    data_products: tuple[DataProduct, ...]
    reports: tuple[Report, ...]
    teams: tuple[Team, ...]
    roles: tuple[OrgRole, ...]
    table_status: tuple[TableStatus, ...]
    imported_sets: tuple[ImportedSet, ...]
    warehouse_sets: tuple[WarehouseSet, ...]
    table_descriptions: tuple[TableDescription, ...]
    warehouse_metadata: tuple[WarehouseMetadata, ...]
    root: Path = field(default=DEFAULT_KNOWLEDGE_DIR)

    def metrics(self) -> dict[str, Metric]:
        return {m.name: m for model in self.semantic_models for m in model.metrics}

    def status_of(self, table: str) -> TableStatus | None:
        return next((s for s in self.table_status if s.table == table), None)

    def metadata_of(self, table: str) -> WarehouseMetadata | None:
        return next((m for m in self.warehouse_metadata if m.table == table), None)
