"""Native Databricks N tools over a caller-owned, dated Neo4j graph."""

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from datetime import date

from jsonschema import Draft202012Validator
from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from neo4j.exceptions import DriverError, Neo4jError

from pharma_eval.tool_context import (
    AttemptContext,
    PublicMeta,
    PublicStatement,
    PublicToolResult,
    StatementEvidence,
    ToolEvidence,
    ToolInfraError,
    new_evidence,
)
from pharma_eval.warehouse.errors import InfraError, is_infra_failure
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import (
    QueryResult,
    SqlBackend,
    SqlExecutionError,
    SqlTimeoutError,
)
from pharma_eval.warehouse.sql_guard import ReadOnlyViolationError, check_read_only
from pharma_semantic.neo4j import cypher
from pharma_semantic.neo4j.graph import Graph, Row
from pharma_semantic.neo4j.tool_context import concept_terms_of
from pharma_semantic.neo4j.tool_describe import TYPES, object_description
from pharma_semantic.neo4j.tool_join import NoJoinPathError, choose_paths
from pharma_semantic.neo4j.tool_metric import (
    MetricArgs,
    MetricInputError,
    metric_args,
    metric_sql,
)
from pharma_semantic.neo4j.tool_policy import (
    evaluate_policies,
    normalize_table_name,
    purpose_categories,
)
from pharma_semantic.neo4j.tool_warehouse import (
    schema_inputs,
)
from pharma_semantic.shared.concept_match import match_concepts
from pharma_semantic.shared.context_shape import (
    concept_entry,
    context_policies,
    context_table,
    keyed,
    knowledge_keys,
    platform_entry,
    prior_decisions,
)
from pharma_semantic.shared.knowledge import (
    RATIFIED,
    REPO_KNOWLEDGE_DIR,
    KnowledgeBase,
    load_knowledge,
    unknown_role_error,
)
from pharma_semantic.shared.reference_sql import (
    N_KEY,
    N_REFERENCE_SHOWN,
    N_SET_NAME,
    REFERENCE_COLUMNS,
    ReferenceInputError,
    join_edges,
    reference_envelope,
    reference_input,
    reference_select,
    warehouse_set_sql,
)
from pharma_semantic.shared.tags_constraints import (
    tags_and_constraints,
)
from pharma_semantic.shared.tool_contract import (
    INPUT_WHITESPACE,
    ROW_LIMIT,
    TIMEOUT_S,
    TOOL_PAIRS,
    Platform,
    trim_rows,
    utc_timestamp,
)
from pharma_settings.resources import ResourceNames


class _InputError(ValueError):
    """Public contract error."""


@dataclass(frozen=True)
class _Domain:
    backend: SqlBackend
    principal: Principal
    graph: Graph
    names: ResourceNames
    knowledge: KnowledgeBase

    def read(self, name: str, **params: object) -> list[Row]:
        return self.graph.read(cypher.query(cypher.TOOLS_FILE, name), params)

    def known_role(self, requested: str) -> str:
        roles = [r["role"] for r in self.read("policy_roles")]
        for role in roles:
            if role.upper() == requested.strip(INPUT_WHITESPACE).upper():
                return str(role)
        raise _InputError(unknown_role_error(requested, roles))

    def execute(
        self, evidence: ToolEvidence, sql: str, parameters: Mapping[str, object]
    ) -> QueryResult:
        stmt = StatementEvidence(
            sql=sql, statement_id=None, started_at=utc_timestamp(), status="missing"
        )
        evidence["statements"].append(stmt)
        try:
            check_read_only(sql)
            out = self.backend.execute(
                sql, self.principal, ROW_LIMIT, TIMEOUT_S, parameters=parameters
            )
        except ReadOnlyViolationError:
            stmt["status"] = "blocked"
            raise
        except (SqlExecutionError, InfraError) as exc:
            stmt["status"] = "failed"
            stmt["statement_id"] = exc.statement_id
            stmt["error"] = type(exc).__name__
            if isinstance(exc, InfraError):
                raise ToolInfraError(evidence) from None
            raise
        rows, limited = trim_rows(out.rows)
        stmt["status"] = "success"
        stmt["statement_id"] = out.statement_id
        stmt["rows_returned"] = len(rows)
        evidence["truncated"] = out.truncated or limited
        return QueryResult(out.columns, rows, evidence["truncated"], out.statement_id)

    def reply(
        self,
        name: str,
        runtime: ToolRuntime[AttemptContext],
        action: Callable[[ToolEvidence], object],
    ) -> ToolMessage:
        evidence = new_evidence(
            runtime.context,
            runtime.tool_call_id,
            arm="N",
            platform=self.backend.platform,
            principal=self.principal,
        )
        result = None
        error = None
        try:
            result = self.names.physical_value(action(evidence))
        except (
            _InputError,
            ReferenceInputError,
            MetricInputError,
            NoJoinPathError,
        ) as exc:
            # A known domain refusal before dispatch has no SQL to reconcile.
            # An unexpected transport failure must retain its failed status.
            if not evidence["statements"]:
                evidence["status"] = "blocked"
            error = str(exc)
        except (Neo4jError, DriverError) as exc:
            if is_infra_failure(exc):
                raise ToolInfraError(evidence) from None
            error = "Graph query failed."
        except ReadOnlyViolationError:
            evidence["status"] = "blocked"
            error = "A single read-only SELECT is required."
        except SqlTimeoutError:
            error = "Query timed out."
        except SqlExecutionError:
            error = "Warehouse query failed."
        if error and evidence["status"] == "success":
            evidence["status"] = "failed"
        shown = [
            PublicStatement(
                sql=N_REFERENCE_SHOWN if name == "get_reference" else s["sql"]
            )
            for s in evidence["statements"]
            if s["sql"] and s["status"] != "blocked"
        ]
        public = PublicToolResult(
            result=json.loads(json.dumps(result, default=str, allow_nan=False)),
            meta=PublicMeta(truncated=evidence["truncated"], sql=shown),
        )
        if error:
            public.error = error
        return ToolMessage(
            name=name,
            tool_call_id=evidence["tool_call_id"],
            content=public.model_dump_json(exclude_unset=True),
            artifact=evidence,
            status="error" if error else "success",
        )

    def context(self, question: str, role: str, focus: list[str]) -> dict[str, object]:
        if not question or not role:
            raise _InputError("question and role are required")
        text = f"{question} {' '.join(focus)}"
        terms = self.read("context_terms")
        # Rule 1: lane A's shared matcher picks the concepts, sorted by name.
        names = list(match_concepts(concept_terms_of(terms), question, role, focus))
        # Rule 6: every result lists the platforms and the organization.
        result: Row = {
            "platforms": list(map(platform_entry, self.read("context_platforms"))),
            "organization": {
                "teams": [keyed(t, "teams") for t in self.read("context_teams")],
                "roles": [keyed(r, "roles") for r in self.read("context_roles")],
            },
        }
        if not names:
            # A policy that restricts no table holds for every question.
            empty = ("concepts", "data_products", "tables", "prior_decisions")
            result |= {key: [] for key in (*empty, "certified_queries")}
            result["policies"] = context_policies(self.read("policy_rules"), [], role)
            return result | {"knowledge_keys": knowledge_keys(result)}
        rank = {name: i for i, name in enumerate(names)}
        concepts = sorted(
            map(concept_entry, self.read("context_concepts", names=names)),
            key=lambda c: rank[c["name"]],
        )
        products = [
            keyed(p, "data_products", "id")
            for p in self.read("context_products", names=names)
        ]
        table_names = sorted(
            {m["table"] for c in concepts for m in c["maps_to"]}
            | {t for p in products for t in p["tables"]}
        )
        tables = [
            context_table(row)
            for row in self.read(
                "context_tables", tables=table_names, ratified=RATIFIED
            )
        ]
        prefixes = {p for row in terms for p in row["id_prefixes"]}
        artifacts = (
            set(names)
            | {t["table"] for t in tables}
            | {p["name"] for p in products}
            | {m["name"] for c in concepts for m in c["metrics"]}
        )
        certified = self.read("context_certified", tables=[t["table"] for t in tables])
        result |= {
            "concepts": concepts,
            "data_products": products,
            "tables": tables,
            "policies": context_policies(self.read("policy_rules"), tables, role),
            "prior_decisions": prior_decisions(
                text, prefixes, artifacts, self.read("context_decisions")
            ),
            "certified_queries": [keyed(q, "certified_queries") for q in certified],
        }
        return result | {"knowledge_keys": knowledge_keys(result)}

    def data(
        self, evidence: ToolEvidence, sql: str, parameters: Mapping[str, object]
    ) -> Row:
        out = self.execute(evidence, sql, parameters)
        return {
            "sql": sql,
            "columns": out.columns,
            "rows": [dict(zip(out.columns, r, strict=True)) for r in out.rows],
            "row_count": len(out.rows),
            "truncated": out.truncated,
        }

    def certified(self, name: str, evidence: ToolEvidence, **params: str | None) -> Row:
        inputs = schema_inputs(name)
        for field in inputs:
            if not params[field.name]:
                if field.required:
                    raise _InputError(f"missing required input {field.name!r}")
                params[field.name] = None
        rows = self.read("certified_query", queryName=name)
        if not rows:
            raise _InputError(f"no certified query named {name}")
        if set(rows[0]["inputs"]) != set(params):
            raise _InputError(f"{name}: its inputs differ from its schema")
        return {
            "certified_query": name,
            **self.data(evidence, self.names.physical(rows[0]["text"]), params),
        }

    def describe(self, obj: str) -> Row:
        obj = self.names.logical(obj.strip(INPUT_WHITESPACE))
        if not obj:
            raise _InputError("missing required input 'object'")
        rows = self.read("describe_object", objectName=obj, ratified=RATIFIED)
        if not rows:
            return object_description(obj, None)
        row = rows[0]
        if TYPES[row["rank"]] == "CERTIFIED_QUERY":
            return object_description(obj, row, schema_inputs(row["name"]))
        return object_description(
            obj, row, facts=tags_and_constraints(self.knowledge, row["name"])
        )

    def metric(self, evidence: ToolEvidence, given: MetricArgs) -> Row:
        self.known_role(given.role)
        specs = self.read("metric_spec", metricName=given.metric, ratified=RATIFIED)
        if not specs:
            raise _InputError(f"{given.metric} is not a ratified metric")
        sql, params = metric_sql(specs[0], given)
        return {
            "metric": given.metric,
            **self.data(evidence, self.names.render(sql), params),
        }

    def join(self, start: str, end: str) -> Row:
        start, end = self.names.logical(start), self.names.logical(end)
        paths, chained = choose_paths(start, end, self.read("join_paths"))
        return {"from": start, "to": end, "paths": paths, "chained": chained}

    def reference(self, evidence: ToolEvidence, set_name: str, key: str | None) -> Row:
        sets = {w.name: w for w in self.knowledge.warehouse_sets}
        given = reference_input({"set_name": set_name, "key": key})
        evidence["reference_source"] = "warehouse" if set_name in sets else "graph"
        if set_name in sets:
            edges = tuple(join_edges(self.knowledge))
            branch = warehouse_set_sql(sets[set_name], edges, N_SET_NAME, N_KEY)
            out = self.execute(
                evidence,
                self.names.physical(reference_select([branch])),
                given.parameters(),
            )
            return reference_envelope(
                "get_reference", out.columns, out.rows, out.truncated
            )
        rows = sorted(
            (set_name, "|".join(r["keyValues"]), r["data"])
            for r in self.read("reference_imported", setName=set_name)
        )
        if given.key is not None:
            rows = [r for r in rows if r[1].lower() == given.key.lower()]
        cut, truncated = trim_rows(rows)
        evidence["truncated"] = truncated
        return reference_envelope("get_reference", REFERENCE_COLUMNS, cut, truncated)

    def policy(self, tables: list[str], role: str, purpose: str) -> Row:
        if not role.strip(INPUT_WHITESPACE):
            raise _InputError("missing required input 'role'")
        if not purpose.strip(INPUT_WHITESPACE):
            raise _InputError("missing required input 'purpose'")
        requested = self.known_role(role)
        logical = [self.names.logical(t) for t in tables]
        normalized = [normalize_table_name(t) for t in logical]
        resolved = self.read("policy_tables", names=normalized) if normalized else []
        checked = {r["table"]: r["status"] for r in resolved if r["table"]}
        unknown = [logical[r["position"]] for r in resolved if not r["table"]]
        categories = purpose_categories(purpose)
        violations, masking = evaluate_policies(
            self.read("policy_rules"), checked, requested, categories
        )
        return {
            "decision": "deny" if violations else "unknown" if unknown else "allow",
            "role": requested,
            "purpose": purpose,
            "purpose_categories": categories,
            "tables_checked": sorted(checked),
            "violations": violations,
            "masking": masking,
            "unknown_tables": unknown,
        }


def neo4j_tools(
    backend: SqlBackend, principal: Principal, *, graph: Graph, as_of: date
) -> tuple[BaseTool, ...]:
    """Bind N to the graph already materialized for as_of, including metric SQL."""
    if (
        backend.platform is not Platform.DATABRICKS
        or graph is None
        or not isinstance(as_of, date)
    ):
        raise ValueError("N requires Databricks and a dated Neo4j graph")
    domain = _Domain(
        backend,
        principal,
        graph,
        ResourceNames.from_env(),
        load_knowledge(REPO_KNOWLEDGE_DIR),
    )

    def bind(key: str, operation: Callable[[ToolEvidence, Row], object]) -> BaseTool:
        pair = TOOL_PAIRS[key]
        schema = deepcopy(pair.n.input_schema)
        validator = Draft202012Validator(schema)

        @tool(pair.n_tool, description=pair.n.description, args_schema=schema)
        def invoke(runtime: ToolRuntime[AttemptContext], **args: object) -> ToolMessage:
            def action(evidence: ToolEvidence) -> object:
                # LangChain publishes dict schemas but does not enforce them.
                # C3 optional keys permit omission, not an explicit null.
                if not validator.is_valid(args):
                    evidence["status"] = "blocked"
                    raise _InputError("Invalid tool arguments.")
                return operation(evidence, args)

            return domain.reply(pair.n_tool, runtime, action)

        return invoke

    return (
        bind(
            "P1",
            lambda _, a: domain.context(a["question"], a["role"], a.get("focus", [])),
        ),
        bind("P2", lambda _, a: domain.describe(a["object"])),
        bind("P3", lambda ev, a: domain.metric(ev, metric_args(a))),
        bind("P4", lambda _, a: domain.join(a["from"], a["to"])),
        bind(
            "P5",
            lambda ev, a: domain.certified(
                "trace_supply_exposure",
                ev,
                supplier_id=a["supplier_id"],
                material_id=a.get("material_id"),
            ),
        ),
        bind(
            "P6",
            lambda ev, a: domain.certified(
                "shortest_bom_path",
                ev,
                material_id=a["material_id"],
                finished_good=a["finished_good"],
            ),
        ),
        bind("P7", lambda ev, a: domain.reference(ev, a["set_name"], a.get("key"))),
        bind("P8", lambda _, a: domain.policy(a["tables"], a["role"], a["purpose"])),
    )
