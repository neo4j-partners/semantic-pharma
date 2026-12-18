"""Native role-bound tools for the Unity Catalog semantic layer."""

import json
import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator
from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from pydantic import BaseModel, Field, ValidationError

from pharma_eval.tool_context import (
    AttemptContext,
    PublicMeta,
    PublicStatement,
    PublicToolResult,
    StatementEvidence,
    ToolInfraError,
    new_evidence,
)
from pharma_eval.warehouse.errors import InfraError, error_text
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import (
    QueryResult,
    SqlBackend,
    SqlExecutionError,
    SqlTimeoutError,
)
from pharma_eval.warehouse.sql_guard import ReadOnlyViolationError, check_read_only
from pharma_semantic.databricks import tools as uc
from pharma_semantic.shared.certified import CertifiedQuery
from pharma_semantic.shared.reference_sql import (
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
    ToolPair,
    utc_timestamp,
)
from pharma_settings.resources import ResourceNames

_RAISED = re.compile(
    r"\[USER_RAISED_EXCEPTION\] (?P<message>.+) SQLSTATE: P0001", re.DOTALL
)


class _Input(BaseModel, strict=True, extra="forbid"):
    pass


class _ContextInput(_Input):
    question: str
    role: str
    focus: list[str] | None = None


class _DescribeInput(_Input):
    object: str


class _MetricInput(_Input, uc.MetricInput):
    pass


class _JoinInput(_Input):
    from_: str = Field(alias="from")
    to: str


class _ExposureInput(_Input):
    supplier_id: str
    material_id: str | None = None


class _BomInput(_Input):
    material_id: str
    finished_good: str


class _ReferenceInput(_Input):
    set_name: str
    key: str | None = None


class _PolicyInput(_Input):
    tables: list[str]
    role: str
    purpose: str


class _Call:
    def __init__(
        self,
        backend: SqlBackend,
        principal: Principal,
        runtime: ToolRuntime[AttemptContext],
    ) -> None:
        self.backend = backend
        self.principal = principal
        self.evidence = new_evidence(
            runtime.context,
            runtime.tool_call_id,
            arm="D",
            platform=Platform.DATABRICKS,
            principal=principal,
        )

    def read(
        self, sql: str, parameters: Mapping[str, object] | None = None
    ) -> QueryResult:
        statement: StatementEvidence = {
            "sql": sql,
            "started_at": utc_timestamp(),
            "status": "missing",
            "statement_id": None,
        }
        self.evidence["statements"].append(statement)
        try:
            check_read_only(sql)
        except ReadOnlyViolationError:
            statement["status"] = "blocked"
            raise
        try:
            out = self.backend.execute(
                sql, self.principal, ROW_LIMIT, TIMEOUT_S, parameters=parameters
            )
        except InfraError as exc:
            statement["error"] = type(exc).__name__
            statement["statement_id"] = exc.statement_id
            if exc.statement_id is not None:
                statement["status"] = "failed"
            raise ToolInfraError(self.evidence) from None
        except SqlExecutionError as exc:
            statement["status"] = "failed"
            statement["statement_id"] = exc.statement_id
            statement["error"] = type(exc).__name__
            raise
        statement["status"] = "success"
        statement["statement_id"] = out.statement_id
        statement["rows_returned"] = len(out.rows)
        self.evidence["truncated"] |= out.truncated
        return out

    def reply(self, name: str, action: Callable[["_Call"], object]) -> ToolMessage:
        result = None
        error = None
        try:
            result = action(self)
        except (
            uc.ToolInputError,
            ReferenceInputError,
            uc.ContextStoreError,
            uc.NoJoinPathError,
        ) as exc:
            error = str(exc)
        except ValidationError as exc:
            error = "; ".join(
                f"input {'.'.join(map(str, issue['loc']))!r}: {issue['msg']}"
                for issue in exc.errors(include_input=False)
            )
        except ReadOnlyViolationError:
            error = "A single read-only SELECT is required."
        except json.JSONDecodeError:
            error = "The context store could not be read."
        except SqlTimeoutError:
            error = "Query timed out."
        except SqlExecutionError as exc:
            raised = _RAISED.fullmatch(error_text(exc).strip())
            error = raised["message"] if raised else "Warehouse query failed."
        statements = self.evidence["statements"]
        public = PublicToolResult(
            result=json.loads(json.dumps(result, default=str, allow_nan=False)),
            meta=PublicMeta(
                truncated=self.evidence["truncated"],
                sql=[
                    PublicStatement(sql=s["sql"])
                    for s in statements
                    if s["sql"] is not None and s["status"] != "blocked"
                ],
            ),
        )
        if error is not None:
            public.error = error
            self.evidence["status"] = (
                "failed"
                if any(s["status"] != "blocked" for s in statements)
                else "blocked"
            )
        return ToolMessage(
            name=name,
            tool_call_id=self.evidence["tool_call_id"],
            content=public.model_dump_json(exclude_unset=True),
            status="error" if error is not None else "success",
            artifact=self.evidence,
        )


def _rows(out: QueryResult) -> dict[str, object]:
    return {
        "columns": out.columns,
        "rows": [dict(zip(out.columns, row, strict=True)) for row in out.rows],
        "row_count": len(out.rows),
        "truncated": out.truncated,
    }


class _Operations:
    def __init__(self) -> None:
        self.names = ResourceNames.from_env()
        self.exposure, self.bom, self.reference, self.policy = uc.MIRRORED
        self.exposure_query = uc.certified_query(self.exposure.function)
        self.bom_query = uc.certified_query(self.bom.function)

    def get_context(
        self, call: _Call, question: str, role: str, focus: list[str] | None
    ) -> dict[str, Any]:
        if not question:
            raise uc.ToolInputError("question is required")
        if not role:
            raise uc.ToolInputError("role is required")
        store = uc.context_store(call.read(uc.context_sql()))
        return uc.get_context(store, question, role, focus or [])

    def describe_object(self, call: _Call, object: str) -> dict[str, Any]:
        requested = object.strip(INPUT_WHITESPACE)
        if not requested:
            raise uc.ToolInputError("object is required")
        entry = uc.p2_names().get(self.names.logical(requested.lower()))
        if entry is None:
            return object_description(requested, None)
        out = call.read(uc.type_sql(entry[1]))
        return uc.visible_object_description(requested, entry, out, self.names)

    def query_metric(
        self,
        call: _Call,
        metric: str,
        role: str,
        dimensions: list[str] | None,
        filters: list[uc.MetricFilter] | None,
    ) -> dict[str, object]:
        given = uc.MetricInput(
            metric=metric, role=role, dimensions=dimensions, filters=filters
        )
        uc.known_role(given.role)
        sql, parameters = uc.metric_sql(given)
        return {"metric": given.metric, "sql": sql, **_rows(call.read(sql, parameters))}

    def join_path(self, call: _Call, from_: str, to: str) -> dict[str, Any]:
        return uc.approved_join_result(call.read(uc.join_paths_sql()), from_, to)

    def _certified(
        self,
        call: _Call,
        function: uc.MirroredTool,
        query: CertifiedQuery,
        inputs: dict[str, str | None],
    ) -> dict[str, object]:
        out = call.read(
            uc.certified_call_sql(function),
            uc.certified_inputs(inputs, function.params),
        )
        return {
            "certified_query": query.name,
            "sql": self.names.physical(query.text),
            **_rows(out),
        }

    def trace_supply_exposure(
        self, call: _Call, supplier_id: str, material_id: str | None
    ) -> dict[str, object]:
        return self._certified(
            call,
            self.exposure,
            self.exposure_query,
            {"supplier_id": supplier_id, "material_id": material_id},
        )

    def shortest_bom_path(
        self, call: _Call, material_id: str, finished_good: str
    ) -> dict[str, object]:
        return self._certified(
            call,
            self.bom,
            self.bom_query,
            {"material_id": material_id, "finished_good": finished_good},
        )

    def get_reference(
        self, call: _Call, set_name: str, key: str | None
    ) -> dict[str, Any]:
        given = reference_input({"set_name": set_name, "key": key})
        out = call.read(uc.certified_call_sql(self.reference), given.parameters())
        return reference_envelope(
            self.reference.fq_function, out.columns, out.rows, out.truncated
        )

    def check_policy(
        self, call: _Call, tables: list[str], role: str, purpose: str
    ) -> dict[str, object]:
        table_parameters = {
            f"table_{index}": table for index, table in enumerate(tables)
        }
        markers = ", ".join(f":{name}" for name in table_parameters)
        array = f"ARRAY({markers})" if markers else "CAST(ARRAY() AS ARRAY<STRING>)"
        function = self.names.physical(self.policy.fq_function)
        # The function is fixed by the domain contract. Only parameter names
        # generated here enter the SQL. Values remain in the driver's bind map.
        sql = f"SELECT * FROM {function}({array}, :role, :purpose)"  # noqa: S608
        return {
            "function": self.policy.fq_function,
            **_rows(
                call.read(sql, {**table_parameters, "role": role, "purpose": purpose})
            ),
        }


def databricks_tools(backend: SqlBackend, principal: Principal) -> tuple[BaseTool, ...]:
    """Bind the eight D tools in contract-pair order to the attempt's principal."""
    if backend.platform is not Platform.DATABRICKS:
        raise ValueError("Databricks semantic tools require a Databricks SQL backend")
    ops = _Operations()

    def bind(
        pair: ToolPair, schema: type[_Input], operation: Callable[..., object]
    ) -> BaseTool:
        published = deepcopy(pair.d.input_schema)
        validator = Draft202012Validator(published)

        @tool(pair.d_tool, description=pair.d.description, args_schema=published)
        def read(runtime: ToolRuntime[AttemptContext], **args: object) -> ToolMessage:
            def perform(call: _Call) -> object:
                if not validator.is_valid(args):
                    raise uc.ToolInputError("Invalid tool arguments.")
                given = schema.model_validate(args)
                values = {name: getattr(given, name) for name in schema.model_fields}
                return operation(call, **values)

            return _Call(backend, principal, runtime).reply(pair.d_tool, perform)

        return read

    return (
        bind(TOOL_PAIRS["P1"], _ContextInput, ops.get_context),
        bind(TOOL_PAIRS["P2"], _DescribeInput, ops.describe_object),
        bind(TOOL_PAIRS["P3"], _MetricInput, ops.query_metric),
        bind(TOOL_PAIRS["P4"], _JoinInput, ops.join_path),
        bind(TOOL_PAIRS["P5"], _ExposureInput, ops.trace_supply_exposure),
        bind(TOOL_PAIRS["P6"], _BomInput, ops.shortest_bom_path),
        bind(TOOL_PAIRS["P7"], _ReferenceInput, ops.get_reference),
        bind(TOOL_PAIRS["P8"], _PolicyInput, ops.check_policy),
    )
