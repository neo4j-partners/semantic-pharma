"""Fixtures for the Databricks layer: one build context and one compiled output.

The context reads the repo knowledge and the shared fixture manifest. The
compile runs once per session into a temporary directory. ``arm_n`` runs arm N's
tools over the arm N load plan built from the same context, so tests can compare
the two arms without a database.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from pharma_semantic.databricks.compile import compile_all
from pharma_semantic.databricks.context import BuildContext, load_context
from pharma_semantic.neo4j import cypher
from pharma_semantic.neo4j.catalog import ManifestCatalogReader, compile_catalog
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.semantic import compile_semantics
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "pharma_semantic_shared" / "fixtures"
DEV_QUESTIONS = REPO / "eval" / "questions" / "dev.yaml"
COMMITTED = REPO / "semantic" / "databricks"

Row = dict[str, Any]
JOIN_PATH_FIELDS = ("description", "transform", "steps", "platforms")
COLUMN_FIELDS = ("name", "description", "comment", "unit", "status")


@pytest.fixture(scope="session")
def ctx() -> BuildContext:
    return load_context(FIXTURES / "manifest.json", DEFAULT_KNOWLEDGE_DIR, FIXTURES)


@pytest.fixture(scope="session")
def compiled(ctx: BuildContext, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dbx")
    compile_all(ctx, out, DEV_QUESTIONS)
    return out


@pytest.fixture(scope="session")
def report(compiled: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((compiled / "compile_report.json").read_text())
    return data


@pytest.fixture(scope="session")
def plan(compiled: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((compiled / "deploy_plan.json").read_text())
    return data


@pytest.fixture(scope="session")
def space(compiled: Path) -> dict[str, Any]:
    path = compiled / "genie" / "serialized_space.json"
    data: dict[str, Any] = json.loads(path.read_text())
    return data


@pytest.fixture(scope="session")
def all_sql(compiled: Path) -> str:
    """Every compiled SQL file, joined."""
    return "\n".join(p.read_text() for p in sorted((compiled / "sql").glob("*.sql")))


class PlanGraph:
    """A ``Graph`` that answers arm N's reads from the arm N load plan.

    The plan holds the nodes and relationships ``pharma-neo build`` loads for the
    catalog and the knowledge, so arm N's real tool code runs here without a
    database. Each read a test needs is modelled on its Cypher in
    ``semantic/neo4j/tools.cypher``. Any other statement fails the test.
    """

    def __init__(self, plan: LoadPlan) -> None:
        self.plan = plan
        self._names = {
            text: name for (_, name), text in cypher.all_statements().items()
        }
        self._answers: dict[str, Callable[[Row], list[Row]]] = {
            "context_terms": self._context_terms,
            "context_concepts": self._context_concepts,
            "context_products": self._context_products,
            "context_tables": self._context_tables,
            "context_decisions": self._context_decisions,
            "context_certified": self._context_certified,
            "context_platforms": self._context_platforms,
            "context_teams": lambda _: self._named("Team", "description"),
            "context_roles": lambda _: self._named("Role", "team", "description"),
            "describe_object": self._describe_object,
            "join_paths": self._join_paths,
            "policy_roles": self._policy_roles,
            "policy_tables": self._policy_tables,
            "policy_rules": self._policy_rules,
        }

    def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[Row]:
        name = self._names.get(query)
        assert name in self._answers, f"PlanGraph does not model {name or query}"
        return self._answers[name](dict(params or {}))

    def write(self, query: str, params: Mapping[str, Any] | None = None) -> None:
        raise AssertionError("PlanGraph is read-only")

    def nodes(self, label: str) -> dict[Any, Row]:
        """Each node of ``label`` by key, with its properties."""
        return {row["key"]: row["props"] for row in self.plan.node_rows(label)}

    def ends(self, rel: str, start: Any) -> list[Any]:
        """The sorted end keys of the ``rel`` relationships from ``start``."""
        return sorted(r["end"] for r in self.plan.rel_rows(rel) if r["start"] == start)

    def starts(self, rel: str, end: Any) -> list[Any]:
        """The sorted start keys of the ``rel`` relationships to ``end``."""
        return sorted(r["start"] for r in self.plan.rel_rows(rel) if r["end"] == end)

    def _concept_keys(self) -> dict[str, Any]:
        return {c["name"]: key for key, c in self.nodes("Concept").items()}

    def _context_terms(self, _: Row) -> list[Row]:
        tables = self.nodes("Table")
        products = self.nodes("DataProduct")
        rows = []
        for name, key in sorted(self._concept_keys().items()):
            concept = self.nodes("Concept")[key]
            metrics = self.starts("MEASURES:Metric->Concept", key)
            rows.append(
                {
                    "concept": name,
                    "synonyms": concept.get("synonyms") or [],
                    "id_prefixes": concept.get("idPrefixes") or [],
                    "metrics": metrics,
                    "tables": [
                        tables[t]["name"]
                        for t in self.ends("MAPPED_TO:Concept->Table", key)
                    ],
                    "products": [
                        products[p]["name"]
                        for p in self.starts("REALIZES:DataProduct->Concept", key)
                    ],
                    "reports": sorted(
                        {
                            r
                            for m in metrics
                            for r in self.starts("HAS_METRIC:Report->Metric", m)
                        }
                    ),
                }
            )
        return rows

    def _context_concepts(self, params: Row) -> list[Row]:
        keys = self._concept_keys()
        concepts = self.nodes("Concept")
        rules = self.nodes("BusinessRule")
        metrics = self.nodes("Metric")
        models = self.nodes("SemanticModel")
        columns = self.nodes("Column")
        paths = self.nodes("JoinPath")
        rows = []
        for name in params["names"]:
            if name not in keys:
                continue
            key = keys[name]
            c = concepts[key]
            mapped = self.ends("MAPPED_TO:Concept->Column", key)
            rows.append(
                {
                    "id": key,
                    "name": name,
                    "area": c.get("area"),
                    "definition": c.get("definition"),
                    "synonyms": c.get("synonyms") or [],
                    "id_prefixes": c.get("idPrefixes") or [],
                    "business_rules": [
                        {
                            "id": r,
                            **{k: rules[r].get(k) for k in ("name", "owner", "text")},
                        }
                        for r in self.starts("APPLIES_TO:BusinessRule->Concept", key)
                    ],
                    "metrics": [
                        {
                            "name": m,
                            "description": metrics[m].get("description"),
                            "expression": metrics[m].get("expression"),
                            "status": metrics[m].get("status"),
                            "model": metrics[m].get("model"),
                            "ratified_by": metrics[m].get("ratifiedBy"),
                            "instructions": models[metrics[m]["model"]].get(
                                "instructions"
                            ),
                            "variant_of": self.ends("VARIANT_OF:Metric->Metric", m),
                            "reported_in": self.starts("HAS_METRIC:Report->Metric", m),
                        }
                        for m in self.starts("MEASURES:Metric->Concept", key)
                    ],
                    "maps_to": [
                        {
                            "table": t,
                            "columns": [
                                columns[col]["name"]
                                for col in sorted(
                                    (x for x in mapped if columns[x]["table"] == t),
                                    key=lambda x: columns[x]["ordinal"],
                                )
                            ],
                        }
                        for t in self.ends("MAPPED_TO:Concept->Table", key)
                    ],
                    "join_paths": [
                        {
                            "name": j,
                            **{k: paths[j][k] for k in JOIN_PATH_FIELDS},
                            "max_depth": paths[j]["maxDepth"],
                        }
                        for j in sorted(
                            {
                                *self.starts("FROM_CONCEPT:JoinPath->Concept", key),
                                *self.starts("TO_CONCEPT:JoinPath->Concept", key),
                            }
                        )
                    ],
                    "relationships": [
                        [concepts[s]["name"], t, concepts[e]["name"]]
                        for s, t, e in self.plan.concept_rels
                        if key in (s, e)
                    ],
                    "aligned_with": self._aligned_with(key),
                }
            )
        return rows

    def _aligned_with(self, concept: Any) -> list[Row]:
        terms = self.nodes("StandardTerm")
        standards = self.nodes("Standard")
        rows = [
            {"standard": std, **standards[std], "term": terms[t]["term"]}
            for t in self.ends("ALIGNED_WITH:Concept->StandardTerm", concept)
            for std in self.ends("IN_STANDARD:StandardTerm->Standard", t)
        ]
        return sorted(rows, key=lambda r: (r["standard"], r["term"]))

    def _context_platforms(self, _: Row) -> list[Row]:
        rows = [
            {
                "name": d["platform"],
                "description": d["description"],
                "physical_names": d["physicalNames"],
            }
            for d in self.nodes("Database").values()
            if d.get("description") is not None
        ]
        return sorted(rows, key=lambda r: r["name"])

    def _named(self, label: str, *fields: str) -> list[Row]:
        nodes = sorted(self.nodes(label).items())
        return [{"name": k, **{f: n.get(f) for f in fields}} for k, n in nodes]

    def _describe_object(self, params: Row) -> list[Row]:
        """The Table branch only; the parity tests describe tables."""
        name = params["objectName"].lower()
        assert not any(
            k.lower() == name
            for label in ("Metric", "CertifiedQuery")
            for k in self.nodes(label)
        ), f"PlanGraph models describe_object for tables only: {name}"
        columns = self.nodes("Column")
        rows = []
        for fq, t in self.nodes("Table").items():
            if fq.lower() != name:
                continue
            keys = self.ends("HAS_COLUMN:Table->Column", fq)
            cols = [
                columns[k] for k in sorted(keys, key=lambda k: columns[k]["ordinal"])
            ]
            rows.append(
                {
                    "rank": 0,
                    "name": fq,
                    "description": t.get("description"),
                    "comment": t.get("comment"),
                    "warehouse_comment": t.get("warehouseComment"),
                    "columns": [
                        {
                            **{k: c.get(k) for k in COLUMN_FIELDS},
                            "data_type": c.get("dataType"),
                            "not_null": c.get("notNull"),
                            "allowed_values": c.get("allowedValues") or [],
                        }
                        for c in cols
                    ],
                    "definition": None,
                }
            )
        return rows

    def _join_paths(self, _: Row) -> list[Row]:
        concepts = self.nodes("Concept")
        rows = []
        for key, j in sorted(self.nodes("JoinPath").items()):
            (start,) = self.ends("FROM_CONCEPT:JoinPath->Concept", key)
            (end,) = self.ends("TO_CONCEPT:JoinPath->Concept", key)
            ends = {"from_concept": concepts[start]["name"]}
            ends["to_concept"] = concepts[end]["name"]
            props = {k: j.get(k) for k in ("description", "steps", "transform")}
            rows.append({"name": key, **ends, **props, "max_depth": j.get("maxDepth")})
        return rows

    def _context_products(self, params: Row) -> list[Row]:
        keys = self._concept_keys()
        wanted = {keys[n] for n in params["names"] if n in keys}
        concepts = self.nodes("Concept")
        reports = self.nodes("Report")
        rows = []
        for key, p in self.nodes("DataProduct").items():
            realizes = self.ends("REALIZES:DataProduct->Concept", key)
            if not wanted & set(realizes):
                continue
            tables = self.ends("INCLUDES:DataProduct->Table", key)
            read_by = sorted(
                {r for t in tables for r in self.starts("READS:Report->Table", t)}
            )
            rows.append(
                {
                    "id": key,
                    "name": p["name"],
                    "owner": p.get("owner"),
                    "status": p.get("status"),
                    "description": p.get("description"),
                    "realizes": sorted(concepts[c]["name"] for c in realizes),
                    "tables": tables,
                    "reports": [
                        {
                            "name": r,
                            "owner": reports[r].get("owner"),
                            "description": reports[r].get("description"),
                        }
                        for r in read_by
                    ],
                }
            )
        return sorted(rows, key=lambda r: r["name"])

    def _context_tables(self, params: Row) -> list[Row]:
        tables = self.nodes("Table")
        found: set[str] = set()
        for name in params["tables"]:
            if name in tables:
                found |= {name, *self.starts("REPLACED_BY:Table->Table", name)}
        rows = []
        for fq in sorted(found):
            t = tables[fq]
            replaced_by = self.ends("REPLACED_BY:Table->Table", fq)
            assert len(replaced_by) <= 1, fq
            rows.append(
                {
                    "table": fq,
                    "platform": t.get("platform"),
                    "status": t.get("status"),
                    "replaced_by": replaced_by[0] if replaced_by else None,
                    "reason": t.get("statusReason"),
                    "status_listed": t.get("statusListed"),
                    "description": t.get("description"),
                    "comment": t.get("comment"),
                    "columns": self._table_columns(fq, params["ratified"]),
                }
            )
        return rows

    def _table_columns(self, table: str, ratified: str) -> list[Row]:
        """A ratified table's columns that a ratified metric is computed from or
        a policy restricts, in column order."""
        if self.nodes("Table")[table].get("status") != ratified:
            return []
        metrics = self.nodes("Metric")
        columns = self.nodes("Column")
        rows = []
        for key in sorted(
            self.ends("HAS_COLUMN:Table->Column", table),
            key=lambda k: columns[k]["ordinal"],
        ):
            used_by = [
                m
                for m in self.starts("COMPUTED_FROM:Metric->Column", key)
                if metrics[m].get("status") == ratified
            ]
            policies = self.starts("RESTRICTS:Policy->Column", key)
            if used_by or policies:
                rows.append(
                    {
                        "column": columns[key]["name"],
                        "metrics": sorted(set(used_by)),
                        "policies": [
                            {"id": p, "effect": self.nodes("Policy")[p]["effect"]}
                            for p in sorted(set(policies))
                        ],
                    }
                )
        return rows

    def _context_decisions(self, _: Row) -> list[Row]:
        # The catalog and semantics plan holds no prior decisions; those load
        # with the reference data.
        assert not self.nodes("DecisionTrace"), "PlanGraph models no decisions"
        return []

    def _context_certified(self, params: Row) -> list[Row]:
        return [
            {"name": key, **q}
            for key, q in self.nodes("CertifiedQuery").items()
            if {*params["tables"]} & {*self.ends("READS:CertifiedQuery->Table", key)}
        ]

    def _policy_roles(self, _: Row) -> list[Row]:
        return [{"role": name} for name in sorted(self.nodes("Role"))]

    def _policy_tables(self, params: Row) -> list[Row]:
        tables = self.nodes("Table")
        rows: list[Row] = []
        for position, requested in enumerate(params["names"]):
            found = [
                {"table": fq, "status": t["status"]}
                for fq, t in tables.items()
                if requested.lower() in t["aliases"]
            ]
            for match in found or [{"table": None, "status": None}]:
                rows.append({"position": position, "requested": requested, **match})
        return rows

    def _policy_rules(self, _: Row) -> list[Row]:
        columns = self.nodes("Column")
        return [
            {
                "policy": key,
                "name": p["name"],
                "effect": p["effect"],
                "text": p["text"],
                "source_agreement": p["sourceAgreement"],
                "alternative": p["alternative"],
                "purposes": p["purposes"],
                "table_status": p["tableStatus"],
                "tables": self.ends("RESTRICTS:Policy->Table", key),
                "columns": [
                    {"table": columns[c]["table"], "column": columns[c]["name"]}
                    for c in self.ends("RESTRICTS:Policy->Column", key)
                ],
                "status_tables": [
                    {"table": fq, "status": t["status"]}
                    for fq, t in sorted(self.nodes("Table").items())
                    if t.get("status") in p["tableStatus"]
                ],
                "applies_to": self.ends("APPLIES_TO:Policy->Role", key),
                "permits": self.ends("PERMITS:Policy->Role", key),
            }
            for key, p in self.nodes("Policy").items()
        ]


@pytest.fixture(scope="session")
def n_plan(ctx: BuildContext) -> LoadPlan:
    """The arm N load plan for the catalog and the knowledge."""
    graph_plan = LoadPlan()
    compile_catalog(graph_plan, ManifestCatalogReader(ctx.manifest), ctx.kb)
    compile_semantics(graph_plan, ctx.kb)
    return graph_plan


@pytest.fixture(scope="session")
def arm_n(n_plan: LoadPlan) -> NeoTools:
    """Arm N's tools over a graph that answers from the arm N load plan."""
    return NeoTools(PlanGraph(n_plan))


RFC_1034_LABEL = re.compile(r"[a-z]([a-z0-9-]{0,61}[a-z0-9])?")


def compiled_files(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != "README.md" and p.parent.name != "governance"
    }
