"""Semantic load: the shared knowledge compiled into the graph model.

Every element of the knowledge source becomes a node: teams and roles, standards
and their terms, concepts, semantic models with their joins and metrics, join
paths, business rules, policies, data products, reports and certified queries.
Links to tables and columns use the fully qualified C1 names, so they attach to
the nodes the catalog harvest creates. A certified query reads each table its
text names. Concepts and data products are keyed by their shared ``id``, the
same id that names arm D's pages and domains. The knowledge refers to them by
name, so every link to one turns the name into its id first.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from pharma_semantic.neo4j.model import LoadPlan, PlanError
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.knowledge import (
    Concept,
    DataProduct,
    KnowledgeBase,
    split_column,
)
from pharma_semantic.shared.metric_specs import load_metric_specs


def ids_by_name(kind: str, entries: Iterable[Concept | DataProduct]) -> dict[str, str]:
    """Each entry's id, keyed by its name.

    Raises ``PlanError`` when two entries share a name, because a link that names
    one of them could not tell which node it means.
    """
    out: dict[str, str] = {}
    for entry in entries:
        if entry.name in out:
            raise PlanError(
                f"{kind} name {entry.name!r} is used by ids {out[entry.name]!r} "
                f"and {entry.id!r}"
            )
        out[entry.name] = entry.id
    return out


def concept_ids(kb: KnowledgeBase) -> dict[str, str]:
    return ids_by_name("concept", kb.concepts)


def product_ids(kb: KnowledgeBase) -> dict[str, str]:
    return ids_by_name("data product", kb.data_products)


def node_key(ids: Mapping[str, str], name: str) -> str:
    """The id that ``name`` stands for.

    An unknown name is returned as it is, so the plan reports the link to it as
    dangling instead of dropping it silently.
    """
    return ids.get(name, name)


def term_id(standard: str, term: str) -> str:
    return f"{standard}|{term}"


def join_id(model: str, name: str) -> str:
    return f"{model}.{name}"


def compile_semantics(plan: LoadPlan, kb: KnowledgeBase) -> None:
    _platforms(plan, kb)
    _org(plan, kb)
    _domain(plan, kb)
    _models(plan, kb)
    _join_paths(plan, kb)
    _governance(plan, kb)
    _products(plan, kb)
    _certified(plan)


def compile_metric_specs(plan: LoadPlan, kb: KnowledgeBase, as_of: str) -> None:
    """Each metric's shared spec on its Metric node, for query_metric and P2's
    definition (contract P3 and revision 3). ``as_of`` fills the source's date,
    as arm D's compile fills it."""
    for name, spec in load_metric_specs(as_of, kb.root).items():
        plan.node(
            "Metric",
            name,
            {
                "source": spec.source,
                "measure": spec.measure,
                "filter": spec.filter,
                "dimensions": [d.name for d in spec.dimensions],
                "dimensionExprs": [d.expr for d in spec.dimensions],
            },
        )


def _certified(plan: LoadPlan) -> None:
    """A Fabric table reads by its federated name in the query text."""
    tables = plan.node_rows("Table")
    fq = {t["props"]["federatedName"] or t["key"]: t["key"] for t in tables}
    for q in load_certified():
        props = {"description": q.description, "text": q.text, "inputs": [*q.inputs]}
        plan.node("CertifiedQuery", q.name, props)
        for table in q.tables:
            plan.rel("READS", "CertifiedQuery", q.name, "Table", fq.get(table, table))


def _platforms(plan: LoadPlan, kb: KnowledgeBase) -> None:
    """Each platform on its Database node, for P1's platforms list (rule 6):
    its description and its schemas' and federated namespace's names."""
    for p in kb.platforms:
        names = [f"{p.namespace_prefix}.{s}" for s in p.schemas]
        federated = [p.federated_namespace] if p.federated_namespace else []
        props = {"description": p.description, "physicalNames": names + federated}
        plan.node("Database", p.namespace_prefix, {"platform": p.name} | props)


def _org(plan: LoadPlan, kb: KnowledgeBase) -> None:
    for team in kb.teams:
        plan.node("Team", team.name, {"description": team.description})
    for role in kb.roles:
        plan.node(
            "Role", role.name, {"team": role.team, "description": role.description}
        )
        plan.rel("MEMBER_OF", "Role", role.name, "Team", role.team)


def _domain(plan: LoadPlan, kb: KnowledgeBase) -> None:
    for std in kb.standards:
        plan.node("Standard", std.key, {"name": std.name, "uri": std.uri})
    concepts = concept_ids(kb)
    for concept in kb.concepts:
        plan.node(
            "Concept",
            concept.id,
            {
                "name": concept.name,
                "area": concept.area,
                "definition": concept.definition,
                "synonyms": list(concept.synonyms),
                "idPrefixes": list(concept.id_prefixes),
            },
        )
        for standard, term in concept.aligned_with:
            tid = term_id(standard, term)
            plan.node("StandardTerm", tid, {"term": term, "standard": standard})
            plan.rel("IN_STANDARD", "StandardTerm", tid, "Standard", standard)
            plan.rel("ALIGNED_WITH", "Concept", concept.id, "StandardTerm", tid)
        for mapping in concept.maps_to:
            plan.rel("MAPPED_TO", "Concept", concept.id, "Table", mapping.table)
            for column in mapping.columns:
                plan.rel(
                    "MAPPED_TO",
                    "Concept",
                    concept.id,
                    "Column",
                    f"{mapping.table}.{column}",
                )
    for rel in kb.concept_relationships:
        plan.concept_rel(
            node_key(concepts, rel.source), rel.type, node_key(concepts, rel.target)
        )


def _models(plan: LoadPlan, kb: KnowledgeBase) -> None:
    links = {m.name: m for m in kb.metric_links}
    for model in kb.semantic_models:
        plan.node(
            "SemanticModel",
            model.name,
            {"description": model.description, "instructions": model.instructions},
        )
        sources = {d.name: d.source for d in model.datasets}
        for dataset in model.datasets:
            plan.rel(
                "HAS_DATASET",
                "SemanticModel",
                model.name,
                "Table",
                dataset.source,
                {
                    "fields": list(dataset.fields),
                    "primaryKey": list(dataset.primary_key),
                    "description": dataset.description,
                },
                merge=("name", dataset.name),
            )
        for rel in model.relationships:
            jid = join_id(model.name, rel.name)
            plan.node(
                "Join",
                jid,
                {
                    "name": rel.name,
                    "model": model.name,
                    "fromDataset": rel.from_dataset,
                    "toDataset": rel.to_dataset,
                    "fromColumns": list(rel.from_columns),
                    "toColumns": list(rel.to_columns),
                },
            )
            plan.rel("HAS_JOIN", "SemanticModel", model.name, "Join", jid)
            plan.rel(
                "HAS_SOURCE_TABLE", "Join", jid, "Table", sources[rel.from_dataset]
            )
            plan.rel("HAS_TARGET_TABLE", "Join", jid, "Table", sources[rel.to_dataset])
        for metric in model.metrics:
            link = links.get(metric.name)
            plan.node(
                "Metric",
                metric.name,
                {
                    "description": metric.description,
                    "expression": metric.expression,
                    "model": model.name,
                    "status": link.status if link else None,
                    "ratifiedBy": link.ratified_by if link else None,
                },
            )
            plan.rel("HAS_METRIC", "SemanticModel", model.name, "Metric", metric.name)
    concepts = concept_ids(kb)
    for link in kb.metric_links:
        plan.rel(
            "MEASURES",
            "Metric",
            link.name,
            "Concept",
            node_key(concepts, link.measures),
        )
        plan.rel("RATIFIED_BY", "Metric", link.name, "Team", link.ratified_by)
        for column in link.computed_from:
            plan.rel("COMPUTED_FROM", "Metric", link.name, "Column", column)
        if link.variant_of:
            plan.rel("VARIANT_OF", "Metric", link.name, "Metric", link.variant_of)


def _join_paths(plan: LoadPlan, kb: KnowledgeBase) -> None:
    concepts = concept_ids(kb)
    for path in kb.join_paths:
        plan.node(
            "JoinPath",
            path.name,
            {
                "description": path.description,
                "platforms": list(path.platforms),
                "transform": path.transform,
                "maxDepth": path.max_depth,
                "steps": list(path.steps),
            },
        )
        plan.rel(
            "FROM_CONCEPT",
            "JoinPath",
            path.name,
            "Concept",
            node_key(concepts, path.from_concept),
        )
        plan.rel(
            "TO_CONCEPT",
            "JoinPath",
            path.name,
            "Concept",
            node_key(concepts, path.to_concept),
        )
        for ordinal, column in enumerate(path.steps, start=1):
            plan.rel(
                "USES_COLUMN",
                "JoinPath",
                path.name,
                "Column",
                column,
                {"table": split_column(column)[0]},
                merge=("ordinal", ordinal),
            )


def _governance(plan: LoadPlan, kb: KnowledgeBase) -> None:
    concepts = concept_ids(kb)
    for rule in kb.business_rules:
        plan.node(
            "BusinessRule",
            rule.id,
            {"name": rule.name, "owner": rule.owner, "text": rule.text},
        )
        plan.rel("OWNS_RULE", "Team", rule.owner, "BusinessRule", rule.id)
        for concept in rule.concepts:
            plan.rel(
                "APPLIES_TO",
                "BusinessRule",
                rule.id,
                "Concept",
                node_key(concepts, concept),
            )
    for policy in kb.policies:
        plan.node(
            "Policy",
            policy.id,
            {
                "name": policy.name,
                "sourceAgreement": policy.source_agreement,
                "effect": policy.effect,
                "text": policy.text,
                "purposes": list(policy.purposes),
                "tableStatus": list(policy.table_status),
                "owner": policy.owner,
                "alternative": policy.alternative,
            },
        )
        plan.rel("OWNS_POLICY", "Team", policy.owner, "Policy", policy.id)
        for table in policy.tables:
            plan.rel("RESTRICTS", "Policy", policy.id, "Table", table)
        for column in policy.columns:
            plan.rel(
                "RESTRICTS",
                "Policy",
                policy.id,
                "Column",
                column,
                {"table": split_column(column)[0]},
            )
        for role in policy.applies_to_roles:
            plan.rel("APPLIES_TO", "Policy", policy.id, "Role", role)
        for role in policy.permits_roles:
            plan.rel("PERMITS", "Policy", policy.id, "Role", role)


def _products(plan: LoadPlan, kb: KnowledgeBase) -> None:
    concepts = concept_ids(kb)
    # Names are unique in the graph too, so fail on a shared name before loading.
    product_ids(kb)
    for product in kb.data_products:
        plan.node(
            "DataProduct",
            product.id,
            {
                "name": product.name,
                "owner": product.owner,
                "status": product.status,
                "description": product.description,
            },
        )
        plan.rel("OWNS", "Team", product.owner, "DataProduct", product.id)
        for table in product.tables:
            plan.rel("INCLUDES", "DataProduct", product.id, "Table", table)
        for concept in product.realizes:
            plan.rel(
                "REALIZES",
                "DataProduct",
                product.id,
                "Concept",
                node_key(concepts, concept),
            )
    for report in kb.reports:
        plan.node(
            "Report",
            report.name,
            {"owner": report.owner, "description": report.description},
        )
        plan.rel("PUBLISHES", "Team", report.owner, "Report", report.name)
        for table in report.reads:
            plan.rel("READS", "Report", report.name, "Table", table)
        for metric in report.metrics:
            plan.rel("HAS_METRIC", "Report", report.name, "Metric", metric)
