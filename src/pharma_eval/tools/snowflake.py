"""Native S tools bound to one persona and its isolated Snowflake reader pool."""

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as InputError
from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from pydantic import BaseModel, ConfigDict, Json, ValidationError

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
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import (
    QueryResult,
    SqlBackend,
    SqlExecutionError,
    SqlTimeoutError,
    positional,
)
from pharma_eval.warehouse.sql_guard import ReadOnlyViolationError, check_read_only
from pharma_eval.warehouse_names import LAYER_SCHEMA, SnowflakeNames
from pharma_semantic.databricks import tools as domain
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
    utc_timestamp,
)

_DESCRIPTION = (
    "Describe a Snowflake object in the semantic layer: a table, a metric's "
    "semantic view or a certified query. It returns the comment, columns, tags "
    "and constraints. A metric adds its definition, and a certified query adds "
    "its inputs and text."
)


def _require_reader(backend: SqlBackend, principal: Principal) -> None:
    if (
        backend.platform is not Platform.SNOWFLAKE
        or getattr(backend, "layer_reader", False) is not True
    ):
        raise ValueError("S requires an isolated Snowflake layer reader")
    if principal.snowflake and principal.snowflake.role != principal.role.value:
        raise ValueError("Snowflake sign-in does not match the persona")


@dataclass(frozen=True)
class _Read:
    """One call's evidence and trusted bindings. Never retained between invocations."""

    backend: SqlBackend
    principal: Principal
    names: SnowflakeNames
    evidence: ToolEvidence

    def execute(
        self, sql: str, parameters: Mapping[str, object] | None = None
    ) -> QueryResult:
        stamp = StatementEvidence(
            sql=sql,
            started_at=utc_timestamp(),
            statement_id=None,
            status="blocked",
        )
        self.evidence["statements"].append(stamp)
        check_read_only(sql)
        stamp["submitted_sql"] = positional(sql, parameters)[0] if parameters else sql
        stamp["status"] = "missing"
        try:
            out = self.backend.execute(
                sql, self.principal, ROW_LIMIT, TIMEOUT_S, parameters=parameters
            )
        except InfraError as exc:
            stamp["status"] = "failed"
            stamp["statement_id"] = exc.statement_id
            stamp["error"] = "InfraError"
            raise ToolInfraError(self.evidence) from None
        except SqlExecutionError as exc:
            stamp["status"] = "failed"
            stamp["statement_id"] = exc.statement_id
            stamp["error"] = type(exc).__name__
            raise
        stamp["status"] = "success"
        stamp["statement_id"] = out.statement_id
        stamp["rows_returned"] = len(out.rows)
        self.evidence["truncated"] |= out.truncated
        return QueryResult(
            [c.lower() for c in out.columns], out.rows, out.truncated, out.statement_id
        )

    def layer(self, name: str) -> str:
        return f"{self.names.database}.{LAYER_SCHEMA}.{name.upper()}"

    def table(self, function: str, args: str = "") -> str:
        return f"TABLE({self.layer(function)}({args}))"


type _Args = dict[str, Any]
type _Operation = Callable[[_Read, _Args], dict[str, Any]]


def _invoke(
    read: _Read,
    name: str,
    operation: _Operation,
    args: _Args,
    validator: Draft202012Validator,
) -> ToolMessage:
    artifact = read.evidence
    result = None
    error = None
    try:
        # LangChain publishes dict schemas but does not enforce them on invoke.
        validator.validate(args)
        result = operation(read, args)
    except InputError:
        error = "Invalid tool arguments."
    except (
        domain.ToolInputError,
        domain.NoJoinPathError,
        ReferenceInputError,
        _AnswerError,
    ) as exc:
        error = str(exc)
    except ReadOnlyViolationError:
        error = "A single read-only SELECT is required."
    except SqlExecutionError as exc:
        error = (
            "Query timed out."
            if isinstance(exc, SqlTimeoutError)
            else "Warehouse query failed."
        )
    except (domain.ContextStoreError, json.JSONDecodeError):
        error = "The context store could not be read."
    if error is not None:
        attempted = any(s["status"] != "blocked" for s in artifact["statements"])
        artifact["status"] = "failed" if attempted else "blocked"
    # Only the declared template is public. Never expose driver text, bound
    # values, submitted SQL, principal names or statement IDs in metadata.
    meta = PublicMeta(
        truncated=artifact["truncated"],
        sql=[
            PublicStatement(sql=s["sql"])
            for s in artifact["statements"]
            if s["sql"] is not None
        ],
    )
    public = PublicToolResult(
        result=json.loads(json.dumps(result, default=str, allow_nan=False)), meta=meta
    )
    if error is not None:
        public.error = error
    return ToolMessage(
        name=name,
        tool_call_id=artifact["tool_call_id"],
        content=public.model_dump_json(exclude_unset=True),
        artifact=artifact,
        status="error" if error is not None else "success",
    )


def snowflake_tools(
    backend: SqlBackend, principal: Principal, *, names: SnowflakeNames
) -> tuple[BaseTool, ...]:
    """Bind P1 through P8 to the same reader pool used by this arm's base tools."""
    _require_reader(backend, principal)

    def bind(key: str, operation: _Operation) -> BaseTool:
        pair = TOOL_PAIRS[key]
        name = f"sf_{pair.n_tool}"
        description = _DESCRIPTION if key == "P2" else pair.n.description
        schema = deepcopy(pair.n.input_schema)
        validator = Draft202012Validator(schema)

        @tool(name, description=description, args_schema=schema)
        def invoke(runtime: ToolRuntime[AttemptContext], **args: object) -> ToolMessage:
            _require_reader(backend, principal)
            evidence = new_evidence(
                runtime.context,
                runtime.tool_call_id,
                arm="S",
                platform=backend.platform,
                principal=principal,
            )
            return _invoke(
                _Read(backend, principal, names, evidence),
                name,
                operation,
                args,
                validator,
            )

        return invoke

    return (
        bind("P1", _context),
        bind("P2", _describe),
        bind("P3", _metric),
        bind("P4", _join),
        bind("P5", _trace),
        bind("P6", _shortest),
        bind("P7", _reference),
        bind("P8", _policy),
    )


def _context(read: _Read, args: _Args) -> dict[str, Any]:
    for field in ("question", "role"):
        if not args[field]:
            raise domain.ToolInputError(f"{field} is required")
    source = read.table("CONTEXT_STORE")
    template = "SELECT name, body FROM {} ORDER BY name"
    store = domain.context_store(read.execute(template.format(source)))
    return domain.get_context(
        store, args["question"], args["role"], args.get("focus") or [], uc_name=str
    )


def _native(names: SnowflakeNames, value: object) -> object:
    match value:
        case str():
            return names.render(value)
        case list():
            return [_native(names, v) for v in value]
        case dict():
            return {k: _native(names, v) for k, v in value.items()}
    return value


def _find(names: SnowflakeNames, obj: str) -> domain.P2Name | None:
    wanted = obj.lower()
    layer = f"{names.database}.{LAYER_SCHEMA}.".lower()
    if wanted.startswith(layer):
        short = wanted.removeprefix(layer)
        return next(
            (
                e
                for e in domain.p2_names().values()
                if e[0] and e[1].lower().split(".")[-1] == short
            ),
            None,
        )
    if names.knows(wanted):
        wanted = names.databricks_name(wanted)
    return domain.p2_names().get(names.resources.logical(wanted))


def _describe(read: _Read, args: _Args) -> dict[str, Any]:
    if not (obj := args["object"].strip(INPUT_WHITESPACE)):
        raise domain.ToolInputError("object is required")
    if (entry := _find(read.names, obj)) is None:
        return object_description(obj, None)
    rank, uc, _ = entry
    if rank:
        schema, name = LAYER_SCHEMA, uc.split(".")[-1].upper()
        shown = read.layer(name)
    else:
        shown = read.names.snowflake_name(read.names.resources.physical(uc))
        _, schema, name = shown.split(".")
    view, column = {
        0: ("TABLES", "table_"),
        1: ("SEMANTIC_VIEWS", ""),
        2: ("FUNCTIONS", "function_"),
    }[rank]
    template = (
        "SELECT {col}name FROM {db}.INFORMATION_SCHEMA.{view}"
        " WHERE {col}schema = :schema AND {col}name = :name"
    )
    sql = template.format(col=column, db=read.names.database, view=view)
    found = read.execute(sql, {"schema": schema, "name": name})
    if not found.rows:
        return object_description(obj, None)
    described = domain.p2_description(entry, read.names.resources)
    native = {k: _native(read.names, v) for k, v in described.items() if k != "object"}
    return {"object": shown, **native, "truncated": found.truncated}


def _metric(read: _Read, args: _Args) -> dict[str, Any]:
    """Only ratified identifiers and enumerated operators enter the template."""
    given = domain.metric_input(args)
    domain.known_role(given.role)
    if (declared := domain.ratified_dimensions().get(given.metric)) is None:
        raise domain.ToolInputError(f"{given.metric} is not a ratified metric")
    asked = list(dict.fromkeys(given.dimensions or ()))
    filters = given.filters or []
    used = [*asked, *(f.column for f in filters)]
    if bad := [n for n in used if n not in declared]:
        raise domain.ToolInputError(
            f"{given.metric} does not declare {', '.join(dict.fromkeys(bad))}; "
            f"its dimensions are: {', '.join(declared)}"
        )
    clauses = [read.layer(given.metric), f"METRICS metric_rows.{given.metric}"]
    if asked:
        clauses.append("DIMENSIONS " + ", ".join(f"metric_rows.{d}" for d in asked))
    if filters:
        where = [f"metric_rows.{f.column} {f.op} :f{i}" for i, f in enumerate(filters)]
        clauses.append("WHERE " + " AND ".join(where))
    columns = ", ".join([*asked, given.metric])
    template = "SELECT {}\nFROM SEMANTIC_VIEW(\n  {}\n)"
    sql = template.format(columns, "\n  ".join(clauses))
    if asked:
        sql += f"\nORDER BY {', '.join(asked)}"
    parameters = {
        f"f{i}": f.value if isinstance(f.value, str) else json.dumps(f.value)
        for i, f in enumerate(filters)
    }
    return {"metric": given.metric, "sql": sql} | _table_result(
        read.execute(sql, parameters or None)
    )


def _join(read: _Read, args: _Args) -> dict[str, Any]:
    template = (
        "SELECT path, from_concept, to_concept, description, transform, "
        "max_depth, ordinal, step FROM {} ORDER BY path, ordinal"
    )
    out = read.execute(template.format(read.table("JOIN_PATHS")))
    if out.truncated:
        raise _AnswerError("the approved join paths were truncated")
    start, end = args["from"], args["to"]
    chained, chosen = domain.choose_paths(domain.approved_paths(out.rows), start, end)
    paths = [{**asdict(p), "steps": [*p.steps]} for p in chosen]
    return {"from": start, "to": end, "chained": chained, "paths": paths}


def _certified(read: _Read, args: _Args, key: str, order: str) -> dict[str, Any]:
    pair = TOOL_PAIRS[key]
    parameters = domain.certified_inputs(args, domain.input_params(pair.n.input_schema))
    markers = ", ".join(f"CAST(:{p} AS VARCHAR)" for p in parameters)
    template = "SELECT * FROM {} ORDER BY {}"
    out = read.execute(
        template.format(read.table(pair.n_tool, markers), order), parameters
    )
    return {
        "certified_query": pair.n_tool,
        "sql": read.names.render(domain.certified_query(pair.n_tool).text),
    } | _table_result(out)


def _trace(read: _Read, args: _Args) -> dict[str, Any]:
    columns = (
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
    return _certified(read, args, "P5", ", ".join(f"{c} NULLS FIRST" for c in columns))


def _shortest(read: _Read, args: _Args) -> dict[str, Any]:
    return _certified(read, args, "P6", "step")


def _reference(read: _Read, args: _Args) -> dict[str, Any]:
    given = reference_input(args)
    columns = ", ".join(REFERENCE_COLUMNS)
    source = read.table("GET_REFERENCE", ":set_name, :key")
    template = "SELECT {0} FROM {1} ORDER BY {0}"
    out = read.execute(template.format(columns, source), given.parameters())
    return reference_envelope("get_reference", out.columns, out.rows, out.truncated)


def _policy(read: _Read, args: _Args) -> dict[str, Any]:
    columns = ", ".join(_PolicyRow.model_fields)
    source = read.table("CHECK_POLICY", "PARSE_JSON(:tables)::ARRAY, :role, :purpose")
    template = "SELECT {} FROM {} ORDER BY finding, policy, table_name"
    parameters = {
        "tables": json.dumps(args["tables"]),
        "role": args["role"],
        "purpose": args["purpose"],
    }
    out = read.execute(template.format(columns, source), parameters)
    return _policy_result(out, args["tables"])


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
    except (ValidationError, ValueError) as exc:
        raise _AnswerError("CHECK_POLICY returned an unreadable row") from exc
    if errors := [r.text for r in found if r.finding == "error"]:
        # CHECK_POLICY can echo a bound role. Publish only known diagnostics.
        message = errors[0] or ""
        if message.startswith("unknown role "):
            raise _AnswerError("unknown role")
        if message in (
            "missing required input 'role'",
            "missing required input 'purpose'",
        ):
            raise _AnswerError(message)
        raise _AnswerError("CHECK_POLICY returned an error")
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


def _table_result(out: QueryResult) -> dict[str, Any]:
    rows = [dict(zip(out.columns, r, strict=True)) for r in out.rows]
    for row in rows:
        if isinstance(text := row.get("example_path"), str):
            row["example_path"] = _array("example_path", text)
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
