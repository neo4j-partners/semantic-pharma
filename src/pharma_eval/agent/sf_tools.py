"""Arm S: eight sf_ tools over the compiled Snowflake semantic layer
[snowflake.md Phase 8]. None of their SQL has run on Snowflake.

Each tool takes the inputs of its arm N partner and runs as the question's
principal. Every input value goes to Snowflake as a bound parameter. The only
names written into a statement are the layer's database and names the shared
knowledge declares.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Json, ValidationError

from pharma_eval.agent.registry import ToolContext
from pharma_eval.agent.sf_plan import LAYER_SCHEMA
from pharma_eval.agent.sql_backends import QueryResult
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.databricks import tools as dbx
from pharma_semantic.shared.reference_sql import (
    REFERENCE_COLUMNS,
    ReferenceInputError,
    reference_envelope,
    reference_input,
)
from pharma_semantic.shared.tags_constraints import object_description
from pharma_semantic.shared.tool_contract import (
    INPUT_WHITESPACE,
    ROW_LIMIT,
    TIMEOUT_S,
    TOOL_PAIRS,
    Platform,
    StatementStamp,
    ToolMeta,
    ToolResult,
)

_PARTNERS = {f"sf_{p.n_tool}": p for p in TOOL_PAIRS.values()}
TOOL_NAMES = tuple(_PARTNERS)

# In every statement below the only text that is not a literal is the layer's
# database, a tool's own function or view name and names the shared knowledge
# declares, hence the S608 marks.

# The order of each certified query's rows, as its function body writes it.
_ORDER = {
    "trace_supply_exposure": ", ".join(
        f"{column} NULLS FIRST"
        for column in (
            "row_type",
            "material",
            "finished_good",
            "brand",
            "former_parent",
            "ndc11",
            "ndc_dashed",
            "ended",
            "qualified",
        )
    ),
    "shortest_bom_path": "step",
}
_ARRAY_COLUMNS = frozenset({"example_path"})


class _AnswerError(Exception):
    """Snowflake answered with something a tool cannot return as a result."""


class _PolicyRow(BaseModel):
    """One row of CHECK_POLICY. The connector returns an ARRAY as JSON text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: str | None
    role: str | None
    purpose: str | None
    purpose_categories: Json[list[str]] | None
    finding: Literal[
        "summary", "table_checked", "unknown_table", "violation", "masking", "error"
    ]
    policy: str | None
    table_name: str | None
    columns: Json[list[str]] | None
    text: str | None
    source_agreement: str | None
    alternative: str | None


def _policy_result(out: QueryResult, asked: list[str]) -> dict[str, Any]:
    """CHECK_POLICY's rows in arm N's shape. The function cannot raise, so a bad
    input is a row with finding 'error'."""
    try:
        found = [
            _PolicyRow.model_validate(dict(zip(out.columns, row, strict=True)))
            for row in out.rows
        ]
    except ValidationError as exc:
        raise _AnswerError(f"CHECK_POLICY returned an unreadable row: {exc}") from exc
    if errors := [r.text for r in found if r.finding == "error"]:
        raise _AnswerError(errors[0] or "CHECK_POLICY returned an error")
    if not found:
        raise _AnswerError("CHECK_POLICY returned no rows")
    if out.truncated:
        raise _AnswerError("the policy findings were truncated")
    violations = [
        {
            "policy": r.policy,
            "table": r.table_name,
            "text": r.text,
            "source_agreement": r.source_agreement,
            "alternative": r.alternative,
        }
        for r in found
        if r.finding == "violation"
    ]
    masking = [
        {
            "policy": r.policy,
            "table": r.table_name,
            "columns": r.columns,
            "text": r.text,
        }
        for r in found
        if r.finding == "masking"
    ]
    unknown = {r.table_name for r in found if r.finding == "unknown_table"}
    head = found[0]
    return {
        "decision": head.decision,
        "role": head.role,
        "purpose": head.purpose,
        "purpose_categories": head.purpose_categories,
        "tables_checked": sorted(
            {r.table_name for r in found if r.finding == "table_checked"}
        ),
        "violations": _distinct(violations),
        "masking": _distinct(masking),
        "unknown_tables": [t for t in dict.fromkeys(asked) if t in unknown],
    }


def _distinct(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A table asked twice gives each of its findings twice."""
    return list({json.dumps(item, sort_keys=True): item for item in items}.values())


@dataclass(frozen=True)
class SnowflakeTools:
    """The arm S handlers over one guarded Snowflake executor."""

    executor: dbx.SqlExecutor
    names: SnowflakeNames
    error_types: tuple[type[Exception], ...] = ()

    def call(
        self, name: str, tool_input: dict[str, Any], ctx: ToolContext
    ) -> ToolResult:
        """Run the named tool. An expected failure is the envelope's error."""
        meta = ToolMeta(platform=Platform.SNOWFLAKE)
        handler: Callable[[dict[str, Any], ToolContext, ToolMeta], Any] = getattr(
            self, name
        )
        expected: tuple[type[Exception], ...] = (
            dbx.ToolInputError,
            dbx.ContextStoreError,
            dbx.NoJoinPathError,
            ReferenceInputError,
            _AnswerError,
            *self.error_types,
        )
        try:
            result = handler(tool_input, ctx, meta)
        except expected as exc:
            return ToolResult(result=None, meta=meta, error=str(exc))
        return ToolResult(result=result, meta=meta)

    def _execute(
        self,
        sql: str,
        ctx: ToolContext,
        meta: ToolMeta,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        """Run one statement as the principal and stamp it in ``meta``. Column
        names come back in lower case, as the arm N tools name them."""
        stamp = StatementStamp(Platform.SNOWFLAKE, sql, ctx.principal.name)
        try:
            out = self.executor.execute(
                sql, ctx.principal, ROW_LIMIT, TIMEOUT_S, parameters=parameters
            )
        except self.error_types as exc:
            meta.sql.append(stamp.failed(str(exc)))
            raise
        meta.rows_returned = (meta.rows_returned or 0) + len(out.rows)
        meta.truncated = meta.truncated or out.truncated
        meta.sql.append(stamp.ok(len(out.rows)))
        columns = [c.lower() for c in out.columns]
        return QueryResult(columns, out.rows, out.truncated)

    def _layer(self, name: str) -> str:
        return f"{self.names.database}.{LAYER_SCHEMA}.{name.upper()}"

    def _table(self, function: str, args: str = "") -> str:
        return f"TABLE({self._layer(function)}({args}))"

    def _input(self, tool: str, tool_input: dict[str, Any]) -> None:
        schema = _PARTNERS[tool].n.input_schema
        dbx.check_input(tool_input, dbx.input_params(schema))

    def _native(self, value: object) -> object:
        """Table names in the shared knowledge's text, as Snowflake shows them."""
        match value:
            case str():
                return self.names.render(value)
            case list():
                return [self._native(v) for v in value]
            case dict():
                return {k: self._native(v) for k, v in value.items()}
        return value

    def sf_get_context(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        self._input("sf_get_context", tool_input)
        for name in ("question", "role"):
            if not tool_input[name]:
                raise dbx.ToolInputError(f"{name} is required")
        source = self._table("CONTEXT_STORE")
        sql = f"SELECT name, body FROM {source} ORDER BY name"  # noqa: S608
        store = dbx.context_store(self._execute(sql, ctx, meta))
        focus: list[str] = tool_input.get("focus") or []
        question, role = tool_input["question"], tool_input["role"]
        return dbx.get_context(store, question, role, focus, uc_name=str)

    def _find(self, obj: str) -> dbx.P2Name | None:
        """The shared knowledge entry of a name as Snowflake or the knowledge
        files write it."""
        wanted = obj.lower()
        layer = f"{self.names.database}.{LAYER_SCHEMA}.".lower()
        if wanted.startswith(layer):
            short = wanted.removeprefix(layer)
            return next(
                (
                    e
                    for e in dbx.p2_names().values()
                    if e[0] and e[1].lower().split(".")[-1] == short
                ),
                None,
            )
        if self.names.knows(wanted):
            wanted = self.names.databricks_name(wanted)
        return dbx.p2_names().get(self.names.resources.logical(wanted))

    def sf_describe_object(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        """One statement checks that Snowflake holds the object. The rest is the
        shared knowledge, as arms D and N read it."""
        self._input("sf_describe_object", tool_input)
        if not (obj := tool_input["object"].strip(INPUT_WHITESPACE)):
            raise dbx.ToolInputError("object is required")
        if (entry := self._find(obj)) is None:
            return object_description(obj, None)
        rank, uc, _ = entry
        if rank:
            schema, name = LAYER_SCHEMA, uc.split(".")[-1].upper()
            shown = self._layer(name)
        else:
            shown = self.names.snowflake_name(self.names.resources.physical(uc))
            _, schema, name = shown.split(".")
        view, prefix = {
            0: ("TABLES", "table"),
            1: ("SEMANTIC_VIEWS", ""),
            2: ("FUNCTIONS", "function"),
        }[rank]
        column = f"{prefix}_" if prefix else ""
        sql = (
            f"SELECT {column}name FROM {self.names.database}.INFORMATION_SCHEMA.{view}"  # noqa: S608
            f" WHERE {column}schema = :schema AND {column}name = :name"
        )
        found = self._execute(sql, ctx, meta, {"schema": schema, "name": name})
        if not found.rows:
            return object_description(obj, None)
        described = dbx.p2_description(entry, self.names.resources)
        # The object's own name is set apart: render knows table names only.
        del described["object"]
        native = {k: self._native(v) for k, v in described.items()}
        return {"object": shown, **native, "truncated": meta.truncated}

    def sf_query_metric(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        # Every name in the text is one the shared knowledge declares, and every
        # value is a parameter.
        given = dbx.metric_input(tool_input)
        dbx.known_role(given.role)
        if (declared := dbx.ratified_dimensions().get(given.metric)) is None:
            raise dbx.ToolInputError(f"{given.metric} is not a ratified metric")
        asked = list(dict.fromkeys(given.dimensions or ()))
        filters = given.filters or []
        used = [*asked, *(f.column for f in filters)]
        if bad := [n for n in used if n not in declared]:
            raise dbx.ToolInputError(
                f"{given.metric} does not declare {', '.join(dict.fromkeys(bad))}; "
                f"its dimensions are: {', '.join(declared)}"
            )
        clauses = [
            self._layer(given.metric),
            f"METRICS metric_rows.{given.metric}",
        ]
        if asked:
            dimensions = ", ".join(f"metric_rows.{d}" for d in asked)
            clauses.append(f"DIMENSIONS {dimensions}")
        if filters:
            where = [
                f"metric_rows.{f.column} {f.op} :f{i}" for i, f in enumerate(filters)
            ]
            clauses.append("WHERE " + " AND ".join(where))
        columns = ", ".join([*asked, given.metric])
        sql = f"SELECT {columns}\nFROM SEMANTIC_VIEW(\n  " + "\n  ".join(clauses)
        sql += "\n)" + (f"\nORDER BY {', '.join(asked)}" if asked else "")
        parameters = {
            f"f{i}": f.value if isinstance(f.value, str) else json.dumps(f.value)
            for i, f in enumerate(filters)
        }
        out = self._execute(sql, ctx, meta, parameters or None)
        return {"metric": given.metric, "sql": sql} | _table_result(out)

    def sf_join_path(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        self._input("sf_join_path", tool_input)
        columns = "path, from_concept, to_concept, description, transform, "
        columns += "max_depth, ordinal, step"
        source = self._table("JOIN_PATHS")
        sql = f"SELECT {columns} FROM {source} ORDER BY path, ordinal"  # noqa: S608
        out = self._execute(sql, ctx, meta)
        if out.truncated:
            raise _AnswerError("the approved join paths were truncated")
        start, end = tool_input["from"], tool_input["to"]
        chained, chosen = dbx.choose_paths(dbx.approved_paths(out.rows), start, end)
        paths = [{**asdict(p), "steps": [*p.steps]} for p in chosen]
        return {"from": start, "to": end, "chained": chained, "paths": paths}

    def _certified(
        self, name: str, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        schema = _PARTNERS[f"sf_{name}"].n.input_schema
        parameters = dbx.certified_inputs(tool_input, dbx.input_params(schema))
        args = ", ".join(f"CAST(:{p} AS VARCHAR)" for p in parameters)
        source = self._table(name, args)
        sql = f"SELECT * FROM {source} ORDER BY {_ORDER[name]}"  # noqa: S608
        out = self._execute(sql, ctx, meta, parameters)
        head = {
            "certified_query": name,
            "sql": self.names.render(dbx.certified_query(name).text),
        }
        return head | _table_result(out)

    def sf_trace_supply_exposure(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        return self._certified("trace_supply_exposure", tool_input, ctx, meta)

    def sf_shortest_bom_path(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        return self._certified("shortest_bom_path", tool_input, ctx, meta)

    def sf_get_reference(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        given = reference_input(tool_input)
        self._input("sf_get_reference", tool_input)
        columns = ", ".join(REFERENCE_COLUMNS)
        source = self._table("GET_REFERENCE", ":set_name, :key")
        sql = f"SELECT {columns} FROM {source} ORDER BY {columns}"  # noqa: S608
        out = self._execute(sql, ctx, meta, given.parameters())
        return reference_envelope("get_reference", out.columns, out.rows, out.truncated)

    def sf_check_policy(
        self, tool_input: dict[str, Any], ctx: ToolContext, meta: ToolMeta
    ) -> dict[str, Any]:
        self._input("sf_check_policy", tool_input)
        columns = ", ".join(_PolicyRow.model_fields)
        source = self._table(
            "CHECK_POLICY", "PARSE_JSON(:tables)::ARRAY, :role, :purpose"
        )
        sql = f"SELECT {columns} FROM {source} ORDER BY finding, policy, table_name"  # noqa: S608
        parameters = {
            "tables": json.dumps(tool_input["tables"]),
            "role": tool_input["role"],
            "purpose": tool_input["purpose"],
        }
        out = self._execute(sql, ctx, meta, parameters)
        return _policy_result(out, tool_input["tables"])


def _table_result(out: QueryResult) -> dict[str, Any]:
    rows = [dict(zip(out.columns, r, strict=True)) for r in out.rows]
    for row in rows:
        for column in _ARRAY_COLUMNS & row.keys():
            if isinstance(text := row[column], str):
                row[column] = _array(column, text)
    return {
        "columns": out.columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": out.truncated,
    }


def _array(column: str, text: str) -> list[Any]:
    """An ARRAY cell, which the connector returns as JSON text."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _AnswerError(f"{column} is not JSON: {exc}") from exc
    if not isinstance(value, list):
        raise _AnswerError(f"{column} is not an array")
    return value


_configured: SnowflakeTools | None = None


def configure(
    executor: dbx.SqlExecutor,
    names: SnowflakeNames,
    error_types: tuple[type[Exception], ...] = (),
) -> None:
    """Set the executor that ``tool_handler`` uses."""
    global _configured  # noqa: PLW0603
    _configured = SnowflakeTools(executor, names, error_types)


def tool_handler(name: str) -> Callable[[dict[str, Any], ToolContext], ToolResult]:
    """The ``py:`` factory for ``eval/config/arms.yaml``."""
    if name not in TOOL_NAMES:
        raise KeyError(f"no arm S tool named {name}")

    def handler(tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _configured is None:
            return ToolResult(
                result=None,
                meta=ToolMeta(platform=Platform.SNOWFLAKE),
                error=f"{name}: no Snowflake executor is configured",
            )
        return _configured.call(name, tool_input, ctx)

    return handler
