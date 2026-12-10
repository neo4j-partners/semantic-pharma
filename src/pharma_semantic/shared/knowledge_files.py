"""Input models for the platform, rule, domain, product, org and table files."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, StrictBool, model_validator

from .knowledge_input import Input, Strs
from .knowledge_schema import (
    BusinessRule,
    ColumnFacts,
    Concept,
    ConceptMapping,
    ConceptRelationship,
    DataProduct,
    ImportedSet,
    OrgRole,
    PlatformSpec,
    Report,
    Standard,
    TableDescription,
    TableStatus,
    Team,
    WarehouseMetadata,
    WarehouseSet,
)


def _shape(size: int, problem: str) -> BeforeValidator:
    """A YAML list of exactly ``size`` items, or ``problem``."""

    def check(raw: object) -> object:
        match raw:
            case [*items] if len(items) == size:
                return raw
        raise ValueError(problem)

    return BeforeValidator(check)


def _non_empty_mapping(raw: object) -> object:
    match raw:
        case dict() if raw:
            return raw
    msg = "expected a non-empty mapping"
    raise ValueError(msg)


AlignedPair = Annotated[tuple[str, str], _shape(2, "expected [standard, term] pairs")]
MappingPair = Annotated[
    tuple[str, Strs], _shape(2, "expected [table, [columns]] pairs")
]
Triple = Annotated[tuple[str, str, str], _shape(3, "expected [from, TYPE, to]")]


class _PlatformIn(Input):
    name: str
    namespace_prefix: str
    schemas: Strs
    case: str
    description: str
    federated_namespace: str | None = None

    def build(self) -> PlatformSpec:
        return PlatformSpec(**self.model_dump())


class PlatformsFile(Input):
    """``platforms.yaml``."""

    platforms: tuple[_PlatformIn, ...]


class _BusinessRuleIn(Input):
    id: str
    name: str
    owner: str
    concepts: Strs
    text: str

    def build(self) -> BusinessRule:
        return BusinessRule(**self.model_dump())


class BusinessRulesFile(Input):
    """``business_rules.yaml``."""

    business_rules: tuple[_BusinessRuleIn, ...]


class _StandardIn(Input):
    name: str
    uri: str


class _ConceptIn(Input):
    id: str
    name: str
    area: str
    definition: str
    aligned_with: tuple[AlignedPair, ...] | None = None
    maps_to: tuple[MappingPair, ...] | None = None
    synonyms: Strs = ()
    id_prefixes: Strs = ()

    def build(self) -> Concept:
        return Concept(
            self.id,
            self.name,
            self.area,
            self.definition,
            self.aligned_with or (),
            tuple(ConceptMapping(t, cols) for t, cols in self.maps_to or ()),
            synonyms=self.synonyms,
            id_prefixes=self.id_prefixes,
        )


class DomainFile(Input):
    """``domain.yaml``. Standards are keyed by their short name."""

    standards: dict[str, _StandardIn]
    concepts: tuple[_ConceptIn, ...]
    relationships: tuple[Triple, ...]

    def build_standards(self) -> tuple[Standard, ...]:
        return tuple(Standard(key, s.name, s.uri) for key, s in self.standards.items())

    def build_relationships(self) -> tuple[ConceptRelationship, ...]:
        return tuple(ConceptRelationship(*r) for r in self.relationships)


class _DataProductIn(Input):
    id: str
    name: str
    owner: str
    status: str
    description: str
    tables: Strs
    realizes: Strs

    def build(self) -> DataProduct:
        return DataProduct(**self.model_dump())


class _ReportIn(Input):
    name: str
    owner: str
    description: str
    reads: Strs
    metrics: Strs

    def build(self) -> Report:
        return Report(**self.model_dump())


class DataProductsFile(Input):
    """``data_products.yaml``."""

    data_products: tuple[_DataProductIn, ...]
    reports: tuple[_ReportIn, ...]


class _TeamIn(Input):
    name: str
    description: str

    def build(self) -> Team:
        return Team(**self.model_dump())


class _RoleIn(Input):
    name: str
    team: str
    description: str

    def build(self) -> OrgRole:
        return OrgRole(**self.model_dump())


class OrgFile(Input):
    """``org.yaml``."""

    teams: tuple[_TeamIn, ...]
    roles: tuple[_RoleIn, ...]


class _TableStatusIn(Input):
    table: str
    status: str
    replaced_by: str | None = None
    reason: str | None = None

    def build(self) -> TableStatus:
        return TableStatus(**self.model_dump())


class TableStatusFile(Input):
    """``table_status.yaml``."""

    tables: tuple[_TableStatusIn, ...]


class _ImportedSetIn(Input):
    name: str
    source: str
    key: Strs
    fields: Strs
    optional: Strs = ()
    rules: Strs = ()

    def build(self) -> ImportedSet:
        return ImportedSet(**self.model_dump())


class _WarehouseSetIn(Input):
    name: str
    key: str
    from_table: str = Field(alias="from")
    fields: Annotated[dict[str, str], BeforeValidator(_non_empty_mapping)]
    join: str | None = None

    def build(self) -> WarehouseSet:
        return WarehouseSet(**self.model_dump())


class ReferenceSetsFile(Input):
    """``reference_sets.yaml``."""

    imported: tuple[_ImportedSetIn, ...]
    warehouse: tuple[_WarehouseSetIn, ...]


class _ColumnFactsIn(Input):
    allowed_values: Strs = ()
    unit: str | None = None
    status: Literal["certified", "deprecated", "sandbox"] | None = None

    def build(self) -> ColumnFacts:
        return ColumnFacts(**self.model_dump())


class _TableDescriptionIn(Input):
    table: str
    description: str
    columns: dict[str, str] | None = None
    facts: dict[str, _ColumnFactsIn] | None = None

    @model_validator(mode="after")
    def _facts_name_columns(self) -> Self:
        if unknown := sorted(set(self.facts or {}) - set(self.columns or {})):
            raise ValueError(f"facts for columns not in columns: {unknown}")
        return self

    def build(self) -> TableDescription:
        facts = {c: f.build() for c, f in (self.facts or {}).items()}
        columns = dict(self.columns or {})
        return TableDescription(self.table, self.description, columns, facts)


class TableDescriptionsFile(Input):
    """``table_descriptions.yaml``."""

    tables: tuple[_TableDescriptionIn, ...]


class _WarehouseMetadataIn(Input):
    table: str
    not_null: Strs
    comment: str | None = None
    comment_recovered: StrictBool = True

    @model_validator(mode="after")
    def _comment_given(self) -> Self:
        if self.comment_recovered and "comment" not in self.model_fields_set:
            msg = "comment is required unless comment_recovered is false"
            raise ValueError(msg)
        return self

    def build(self) -> WarehouseMetadata:
        return WarehouseMetadata(
            self.table, self.comment, self.comment_recovered, self.not_null
        )


class WarehouseMetadataFile(Input):
    """``warehouse_metadata.yaml``."""

    tables: tuple[_WarehouseMetadataIn, ...]
