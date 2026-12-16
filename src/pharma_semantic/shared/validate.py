"""Validator: every name in the knowledge source must resolve against contract C1.

Errors block the freeze. Warnings flag gaps that are expected before the
generator lands, such as reference data not yet imported.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from pharma_semantic.shared.knowledge import (
    METRIC_STATUSES,
    PLATFORM_NAMES,
    POLICY_EFFECTS,
    TABLE_STATUSES,
    Concept,
    DataProduct,
    KnowledgeBase,
)
from pharma_semantic.shared.manifest import Catalog, Manifest
from pharma_semantic.shared.reference import check_rows, load_imported

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_QUALIFIED = re.compile(r"\b([a-z_][a-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b")
_FULL_REF = re.compile(
    r"\b(?:pharma_demo\.[a-z0-9_]+|SUPPLY_DEMO\.dbo|supply_demo\.dbo)"
    r"\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)?\b"
)
_SHORT_REF = re.compile(
    r"(?<![\w.])(biz|core|mart|raw_3p|ref|sandbox)\.([a-z0-9_]+)(?:\.([a-z0-9_]+))?\b"
)
_ORIGINAL_NAMES = re.compile(r"(?i:snowflake)|PHARMA_DEMO\.")


@dataclass(frozen=True)
class NameRules:
    """How the tables of one platform are named in the knowledge files."""

    full_ref: re.Pattern[str]
    short_ref: re.Pattern[str]
    """``<schema>.<table>`` with an optional column, as three groups."""
    stale: re.Pattern[str]
    stale_message: str
    platforms: frozenset[str]
    label: str


DATABRICKS_RULES = NameRules(
    _FULL_REF,
    _SHORT_REF,
    _ORIGINAL_NAMES,
    "still cites Snowflake names",
    PLATFORM_NAMES,
    "Databricks",
)


def snowflake_rules(database: str) -> NameRules:
    """The names of the native Snowflake files, ``DATABASE.SCHEMA.TABLE``."""
    return NameRules(
        re.compile(
            rf"\b{re.escape(database)}\.[A-Z0-9_]+\.[A-Z0-9_]+(?:\.[A-Z0-9_]+)?\b"
        ),
        re.compile(
            r"(?<![\w.])(BIZ|CORE|MART|RAW_3P|REF|SANDBOX|SUPPLY)"
            r"\.([A-Z0-9_]+)(?:\.([A-Z0-9_]+))?\b"
        ),
        re.compile(r"(?i:pharma_demo|supply_demo)\b"),
        "still cites Databricks or Fabric names",
        frozenset({"snowflake"}),
        "Snowflake",
    )


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refs_checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors


class _Checker:
    def __init__(
        self,
        kb: KnowledgeBase,
        manifest: Manifest,
        rules: NameRules = DATABRICKS_RULES,
    ) -> None:
        self.kb = kb
        self.rules = rules
        self.catalog = Catalog(manifest)
        self.short = self.catalog.short_names()
        self.report = ValidationReport()

    def error(self, msg: str) -> None:
        self.report.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.report.warnings.append(msg)

    def ref(self, ref: str, where: str, *, column: bool | None = None) -> None:
        """Check one fully qualified reference. ``column`` forces table or column."""
        self.report.refs_checked += 1
        parts = ref.count(".") + 1
        if column is True and parts != 4:
            self.error(
                f"{where}: {ref!r} is not a <namespace>.<table>.<column> reference"
            )
        elif column is False and parts != 3:
            self.error(f"{where}: {ref!r} is not a <namespace>.<table> reference")
        elif self.catalog.resolve(ref) is None:
            self.error(f"{where}: {ref!r} does not resolve against the manifest")

    def column_of(self, table: str, column: str, where: str) -> None:
        self.ref(f"{table}.{column}", where, column=True)

    def prose(self, text: str, where: str) -> None:
        """Check names in free text: full references and short names."""
        for match in self.rules.full_ref.finditer(text):
            self.ref(match.group(0), where)
        for schema, table, column in self.rules.short_ref.findall(text):
            self.report.refs_checked += 1
            entry = self.short.get(f"{schema}.{table}")
            if entry is None:
                label = self.rules.label
                self.error(f"{where}: {schema}.{table} is not a {label} table")
            elif column and entry.column(column) is None:
                self.error(f"{where}: {schema}.{table}.{column} is not a column")
        if self.rules.stale.search(text):
            self.error(f"{where}: {self.rules.stale_message}")

    # ------------------------------------------------------------ files

    def semantic_models(self) -> None:
        for model in self.kb.semantic_models:
            mw = f"semantic_model.yaml:{model.name}"
            self.prose(model.description + " " + model.instructions, mw)
            sources = {}
            for ds in model.datasets:
                dw = f"{mw}.datasets.{ds.name}"
                self.ref(ds.source, dw, column=False)
                sources[ds.name] = ds.source
                for expr in (*ds.fields, *ds.primary_key):
                    if _IDENTIFIER.match(expr):
                        self.column_of(ds.source, expr, dw)
                    else:
                        self.warn(f"{dw}: field expression {expr!r} not checked")
            for rel in model.relationships:
                rw = f"{mw}.relationships.{rel.name}"
                for ds_name, cols in (
                    (rel.from_dataset, rel.from_columns),
                    (rel.to_dataset, rel.to_columns),
                ):
                    if ds_name not in sources:
                        self.error(f"{rw}: unknown dataset {ds_name!r}")
                        continue
                    for col in cols:
                        self.column_of(sources[ds_name], col, rw)
            for metric in model.metrics:
                xw = f"{mw}.metrics.{metric.name}"
                self.prose(metric.description, xw)
                for ds_name, col in _QUALIFIED.findall(metric.expression):
                    if ds_name in sources:
                        self.column_of(sources[ds_name], col, xw)

    def metric_links(self, concepts: set[str], teams: set[str]) -> None:
        metrics = self.kb.metrics()
        linked = {m.name for m in self.kb.metric_links}
        for name in sorted(metrics.keys() - linked):
            self.error(f"metric_links.yaml: no link for metric {name!r}")
        for link in self.kb.metric_links:
            lw = f"metric_links.yaml:{link.name}"
            if link.name not in metrics:
                self.error(f"{lw}: no such metric in semantic_model.yaml")
            if link.variant_of and link.variant_of not in metrics:
                self.error(f"{lw}: variant_of {link.variant_of!r} is not a metric")
            if link.measures not in concepts:
                self.error(f"{lw}: measures unknown concept {link.measures!r}")
            if link.ratified_by not in teams:
                self.error(f"{lw}: ratified_by unknown team {link.ratified_by!r}")
            if link.status not in METRIC_STATUSES:
                self.error(f"{lw}: unknown status {link.status!r}")
            for ref in link.computed_from:
                self.ref(ref, lw, column=True)

    def join_paths(self, concepts: set[str]) -> None:
        for path in self.kb.join_paths:
            pw = f"join_paths.yaml:{path.name}"
            for concept in (path.from_concept, path.to_concept):
                if concept not in concepts:
                    self.error(f"{pw}: unknown concept {concept!r}")
            if unknown := set(path.platforms) - self.rules.platforms:
                self.error(f"{pw}: unknown platforms {sorted(unknown)}")
            for step in path.steps:
                self.ref(step, pw, column=True)
            self.prose(path.description, pw)
            if path.transform:
                for match in self.rules.full_ref.finditer(path.transform):
                    self.ref(match.group(0), pw)

    def policies(self, roles: set[str], teams: set[str]) -> None:
        for policy in self.kb.policies:
            pw = f"policies.yaml:{policy.id}"
            if policy.effect not in POLICY_EFFECTS:
                self.error(f"{pw}: unknown effect {policy.effect!r}")
            for role in (*policy.applies_to_roles, *policy.permits_roles):
                if role not in roles:
                    self.error(f"{pw}: unknown role {role!r}")
            if policy.owner not in teams:
                self.error(f"{pw}: unknown owner team {policy.owner!r}")
            if unknown := set(policy.table_status) - TABLE_STATUSES:
                self.error(f"{pw}: unknown table_status {sorted(unknown)}")
            for table in policy.tables:
                self.ref(table, pw, column=False)
            for column in policy.columns:
                self.ref(column, pw, column=True)
            self.prose(policy.text + " " + policy.alternative, pw)

    def business_rules(self, concepts: set[str], teams: set[str]) -> None:
        for rule in self.kb.business_rules:
            rw = f"business_rules.yaml:{rule.id}"
            for concept in rule.concepts:
                if concept not in concepts:
                    self.error(f"{rw}: unknown concept {concept!r}")
            if rule.owner not in teams:
                self.error(f"{rw}: unknown owner team {rule.owner!r}")
            self.prose(rule.text, rw)

    def domain(self, concepts: set[str]) -> None:
        standards = {s.key for s in self.kb.standards}
        for concept in self.kb.concepts:
            cw = f"domain.yaml:{concept.name}"
            for std, _term in concept.aligned_with:
                if std not in standards:
                    self.error(f"{cw}: unknown standard {std!r}")
            for mapping in concept.maps_to:
                self.ref(mapping.table, cw, column=False)
                for col in mapping.columns:
                    self.column_of(mapping.table, col, cw)
            self.prose(concept.definition, cw)
        for rel in self.kb.concept_relationships:
            for name in (rel.source, rel.target):
                if name not in concepts:
                    self.error(f"domain.yaml:relationships: unknown concept {name!r}")

    def data_products(self, concepts: set[str], teams: set[str]) -> None:
        metrics = self.kb.metrics()
        covered: set[str] = set()
        for product in self.kb.data_products:
            pw = f"data_products.yaml:{product.name}"
            if product.owner not in teams:
                self.error(f"{pw}: unknown owner team {product.owner!r}")
            for concept in product.realizes:
                if concept not in concepts:
                    self.error(f"{pw}: unknown concept {concept!r}")
            for ref in product.tables:
                self.ref(ref, pw, column=False)
                covered.add(ref)
        for report in self.kb.reports:
            rw = f"data_products.yaml:reports.{report.name}"
            if report.owner not in teams:
                self.error(f"{rw}: unknown owner team {report.owner!r}")
            for ref in report.reads:
                self.ref(ref, rw, column=False)
            for metric in report.metrics:
                if metric not in metrics:
                    self.error(f"{rw}: unknown metric {metric!r}")
        statused = {s.table for s in self.kb.table_status}
        for table in self.catalog.manifest.tables:
            if table.fq_name not in covered | statused:
                self.warn(f"{table.fq_name}: in no data product and has no status")

    def table_status(self) -> None:
        for status in self.kb.table_status:
            sw = f"table_status.yaml:{status.table}"
            self.ref(status.table, sw, column=False)
            if status.status not in TABLE_STATUSES:
                self.error(f"{sw}: unknown status {status.status!r}")
            if status.replaced_by:
                self.ref(status.replaced_by, sw, column=False)
                if self.kb.status_of(status.replaced_by):
                    self.error(
                        f"{sw}: replaced_by {status.replaced_by} is not ratified"
                    )
            elif status.status == "deprecated":
                self.error(f"{sw}: a deprecated table needs replaced_by")
        for table in self.catalog.manifest.tables:
            sandbox = table.namespace == "pharma_demo.sandbox"
            found = self.kb.status_of(table.fq_name)
            if sandbox and (found is None or found.status != "sandbox"):
                self.error(f"{table.fq_name}: sandbox table without sandbox status")

    def descriptions(self) -> None:
        for desc in self.kb.table_descriptions:
            dw = f"table_descriptions.yaml:{desc.table}"
            self.ref(desc.table, dw, column=False)
            for col in desc.columns:
                self.column_of(desc.table, col, dw)
        known = {m.table for m in self.kb.warehouse_metadata}
        for meta in self.kb.warehouse_metadata:
            mw = f"warehouse_metadata.yaml:{meta.table}"
            self.ref(meta.table, mw, column=False)
            for col in meta.not_null:
                self.column_of(meta.table, col, mw)
            entry = self.catalog.table(meta.table)
            if (
                entry
                and meta.comment_recovered
                and entry.comment
                and entry.comment != (meta.comment or "")
            ):
                self.warn(f"{mw}: manifest comment differs from the frozen comment")
        for table in self.catalog.manifest.tables:
            if table.fq_name not in known and table.namespace != "pharma_demo.sandbox":
                self.warn(f"{table.fq_name}: no frozen warehouse metadata")
            if any(c.comment for c in table.columns):
                self.warn(f"{table.fq_name}: manifest column comments are not served")

    def reference_sets(self) -> None:
        rule_ids = {r.id for r in self.kb.business_rules}
        for spec in self.kb.imported_sets:
            sw = f"reference_sets.yaml:{spec.name}"
            if unknown := set(spec.rules) - rule_ids:
                self.error(f"{sw}: unknown rules {sorted(unknown)}")
            if missing := (set(spec.key) | set(spec.optional)) - set(spec.fields):
                self.error(
                    f"{sw}: key or optional fields not in fields {sorted(missing)}"
                )
            if self.catalog.manifest.knowledge_entry(spec.name) is None:
                self.warn(f"{sw}: not in the manifest knowledge block yet")
        imported = load_imported(self.kb)
        for spec in self.kb.imported_sets:
            if spec.name not in imported:
                self.warn(f"reference/{spec.name}.json: not imported yet")
            else:
                self.report.errors.extend(check_rows(spec, imported[spec.name]))
        for wset in self.kb.warehouse_sets:
            ww = f"reference_sets.yaml:{wset.name}"
            self.ref(wset.from_table, ww, column=False)
            if wset.key not in wset.fields:
                self.error(f"{ww}: key {wset.key!r} is not an output field")
            for ref in wset.fields.values():
                self.ref(ref, ww, column=True)
            if wset.join:
                for match in _FULL_REF.finditer(wset.join):
                    self.ref(match.group(0), ww)

    def unique_names(self) -> None:
        """No two concepts and no two data products share a name.

        The knowledge links entries by name, and Neo4j holds a uniqueness
        constraint on each name, so a shared name is ambiguous and fails the load.
        """
        groups: tuple[tuple[str, str, Sequence[Concept | DataProduct]], ...] = (
            ("concept", "domain.yaml:concepts", self.kb.concepts),
            ("data product", "data_products.yaml:data_products", self.kb.data_products),
        )
        for kind, where, entries in groups:
            first: dict[str, tuple[int, str]] = {}
            for index, entry in enumerate(entries):
                if entry.name not in first:
                    first[entry.name] = (index, entry.id)
                    continue
                prior_index, prior_id = first[entry.name]
                self.error(
                    f"{where}: {kind} name {entry.name!r} is used by two entries, "
                    f"[{prior_index}] with id {prior_id!r} and [{index}] with id "
                    f"{entry.id!r}"
                )

    def org(self) -> set[str]:
        teams = {t.name for t in self.kb.teams}
        for role in self.kb.roles:
            if role.team not in teams:
                self.error(f"org.yaml:{role.name}: unknown team {role.team!r}")
        return teams

    def run(self) -> ValidationReport:
        teams = self.org()
        roles = {r.name for r in self.kb.roles}
        concepts = {c.name for c in self.kb.concepts}
        self.unique_names()
        self.semantic_models()
        self.metric_links(concepts, teams)
        self.join_paths(concepts)
        self.policies(roles, teams)
        self.business_rules(concepts, teams)
        self.domain(concepts)
        self.data_products(concepts, teams)
        self.table_status()
        self.descriptions()
        self.reference_sets()
        return self.report


def validate_platform(
    kb: KnowledgeBase,
    manifest: Manifest,
    rules: NameRules,
    mapped: Mapping[str, Mapping[str, Sequence[str]]],
) -> ValidationReport:
    """Check the platform files of ``kb`` and the columns each graph mapping lists.

    ``mapped`` holds each mapping's tables with their columns, by mapping name.
    """
    checker = _Checker(kb, manifest, rules)
    concepts = {c.name for c in kb.concepts}
    checker.unique_names()
    checker.semantic_models()
    checker.join_paths(concepts)
    checker.domain(concepts)
    for name, tables in mapped.items():
        for table, columns in tables.items():
            checker.ref(table, f"graph_mapping:{name}", column=False)
            for column in columns:
                checker.column_of(table, column, f"graph_mapping:{name}")
    return checker.report


def validate(kb: KnowledgeBase, manifest: Manifest) -> ValidationReport:
    """Check every table, column, metric, concept, role and rule the knowledge names."""
    return _Checker(kb, manifest).run()
