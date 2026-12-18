"""Role-bound warehouse tools. Every invocation uses a trusted attempt context."""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from pydantic import BaseModel

from pharma_eval.tool_context import (
    Arm,
    AttemptContext,
    PublicMeta,
    PublicStatement,
    PublicToolResult,
    StatementEvidence,
    ToolEvidence,
    ToolInfraError,
    new_evidence,
    validate_arm,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend, SqlExecutionError, SqlTimeoutError
from pharma_eval.warehouse.sql_guard import (
    ReadOnlyViolationError,
    SemanticFence,
    check_read_only,
    semantic_fence,
)
from pharma_eval.warehouse_names import COMMITTED_DATABASE, SnowflakeNames
from pharma_semantic.shared.tool_contract import (
    BASE_TOOL_SCHEMAS,
    ROW_LIMIT,
    SNOWFLAKE_BASE_TOOL_SCHEMAS,
    TIMEOUT_S,
    Platform,
    ToolSchema,
    trim_rows,
    trim_rows_to_chars,
)
from pharma_settings.resources import ResourceNames
from pharma_settings.roles import expected_run_roles


class _Column(BaseModel, frozen=True, strict=True):
    name: str
    type: str
    nullable: bool | Literal["YES", "NO"] = True
    comment: str | None = None


class _Table(BaseModel, frozen=True, strict=True):
    name: str
    fq_name: str | None = None
    federated_name: str | None = None
    platform: Platform
    comment: str | None = None
    row_count: int | None = None
    columns: tuple[_Column, ...]


class TableCatalog(BaseModel, frozen=True, strict=True):
    """Original-level metadata for W and every other arm with base tools."""

    tables: tuple[_Table, ...]

    @classmethod
    def load(cls, path: Path, env: Mapping[str, str] = os.environ) -> "TableCatalog":
        text = ResourceNames.from_env(env).physical(path.read_text(encoding="utf-8"))
        raw = cls.model_validate_json(text)
        tables = []
        for table in raw.tables:
            name = table.federated_name or table.fq_name or table.name
            head, dot, rest = name.partition(".")
            if table.platform == Platform.SNOWFLAKE:
                database = SnowflakeNames.from_env(env).database
                if head.upper() == COMMITTED_DATABASE:
                    name = database + dot + rest
            if not all(
                part.replace("$", "_").isidentifier() for part in name.split(".")
            ):
                raise ValueError("invalid catalog table name")
            tables.append(table.model_copy(update={"name": name.lower()}))
        if not tables:
            raise ValueError("empty table catalog")
        return cls(tables=tuple(sorted(tables, key=lambda t: t.name)))

    def find(self, table: str) -> _Table:
        parts = [part.strip().strip('"`[]').lower() for part in table.split(".")]
        matches = [t for t in self.tables if t.name.split(".")[-len(parts) :] == parts]
        if not matches:
            raise LookupError("Table not found in the frozen catalog.")
        if len(matches) > 1:
            raise LookupError("Ambiguous table name. Use the qualified name.")
        return matches[0]


class _Inputs(BaseModel, strict=True, extra="forbid", hide_input_in_errors=True):
    """LangChain publishes literal JSON schemas without validating the arguments."""


class _SQL(_Inputs):
    sql: str


class _Describe(_Inputs):
    table: str


def _schemas(platform: Platform) -> dict[str, ToolSchema]:
    if platform is Platform.DATABRICKS:
        return BASE_TOOL_SCHEMAS
    if platform is Platform.SNOWFLAKE:
        return SNOWFLAKE_BASE_TOOL_SCHEMAS
    raise ValueError("unsupported warehouse platform")


def _check_access(backend: SqlBackend, principal: Principal, arm: Arm) -> None:
    validate_arm(arm, backend.platform.value)
    if arm == "G":
        raise ValueError("Genie cannot use base tools")
    if getattr(backend, "layer_reader", False) is not (arm == "S"):
        raise ValueError("only S requires the Snowflake layer reader")
    if backend.platform is Platform.SNOWFLAKE and principal.snowflake is not None:
        # The expected run role is the role the backend pinned on its sessions,
        # else the persona role's own name. A pin must be one the persona may
        # run as; this repeats the backend's own check before any send.
        pinned = getattr(backend, "session_role", None)
        if pinned is not None and pinned not in expected_run_roles(principal.role):
            raise ValueError("the pinned run role is not one this persona may use")
        expected = principal.role.value if pinned is None else pinned
        if principal.snowflake.role != expected:
            raise ValueError("Snowflake sign-in does not match the persona")


def _evidence(
    runtime: ToolRuntime[AttemptContext],
    backend: SqlBackend,
    principal: Principal,
    arm: Arm,
) -> ToolEvidence:
    if not isinstance(runtime, ToolRuntime) or not isinstance(
        runtime.context, AttemptContext
    ):
        raise TypeError("missing trusted tool runtime")
    _check_access(backend, principal, arm)
    return new_evidence(
        runtime.context,
        runtime.tool_call_id,
        arm=arm,
        platform=backend.platform,
        principal=principal,
    )


def _message(
    name: str,
    evidence: ToolEvidence,
    result: object,
    error: str | None = None,
    *,
    public_sql: str | None = None,
) -> ToolMessage:
    public = PublicToolResult(
        result=json.loads(json.dumps(result, default=str, allow_nan=False)),
        meta=PublicMeta(
            truncated=evidence["truncated"],
            sql=[PublicStatement(sql=public_sql)] if public_sql is not None else [],
        ),
    )
    if error is not None:
        public.error = error
    return ToolMessage(
        name=name,
        tool_call_id=evidence["tool_call_id"],
        content=public.model_dump_json(exclude_unset=True),
        status="error" if error else "success",
        artifact=evidence,
    )


def _refusal(sql: str, fence: SemanticFence | None) -> str | None:
    try:
        check_read_only(sql)
    except ReadOnlyViolationError:
        return "A single read-only SELECT is required."
    return fence.refusal(sql) if fence is not None else None


def _statement(evidence: ToolEvidence, sql: str) -> StatementEvidence:
    statement = StatementEvidence(
        sql=sql, statement_id=None, started_at=evidence["started_at"], status="blocked"
    )
    evidence["statements"].append(statement)
    return statement


def _record_failure(
    evidence: ToolEvidence, exc: SqlExecutionError | InfraError
) -> None:
    evidence["status"] = "failed"
    statement = evidence["statements"][-1]
    statement["status"] = "failed"
    statement["error"] = type(exc).__name__
    statement["statement_id"] = exc.statement_id
    if isinstance(exc, InfraError):
        raise ToolInfraError(evidence) from None


def make_run_sql(
    backend: SqlBackend, principal: Principal, *, arm: Arm = "W"
) -> BaseTool:
    """Bind the warehouse and principal outside the model-controlled arguments."""
    schema = _schemas(backend.platform)["run_sql"]
    _check_access(backend, principal, arm)
    fence = None if arm == "S" else semantic_fence(platform=backend.platform)

    @tool(description=schema.description, args_schema=schema.input_schema)
    def run_sql(runtime: ToolRuntime[AttemptContext], **args: object) -> ToolMessage:
        sql = _SQL.model_validate(args).sql
        evidence = _evidence(runtime, backend, principal, arm)
        statement = _statement(evidence, sql)
        if refusal := _refusal(sql, fence):
            evidence["status"] = "blocked"
            return _message("run_sql", evidence, None, refusal, public_sql=sql)
        try:
            out = backend.execute(sql, principal, ROW_LIMIT, TIMEOUT_S)
        except (SqlExecutionError, InfraError) as exc:
            _record_failure(evidence, exc)
            timed_out = isinstance(exc, SqlTimeoutError)
            error = "Query timed out." if timed_out else "Warehouse query failed."
            return _message("run_sql", evidence, None, error, public_sql=sql)
        rows, limited = trim_rows(out.rows)
        rows, cut = trim_rows_to_chars(rows)
        truncated = limited or cut or out.truncated
        evidence["truncated"] = truncated
        statement["status"] = "success"
        statement["statement_id"] = out.statement_id
        statement["rows_returned"] = len(rows)
        result = {
            "columns": out.columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }
        return _message("run_sql", evidence, result, public_sql=sql)

    return run_sql


def warehouse_tools(
    backend: SqlBackend,
    principal: Principal,
    catalog: TableCatalog,
    *,
    sample_rows: int = 3,
    arm: Arm = "W",
) -> tuple[BaseTool, BaseTool, BaseTool]:
    """Bind three base tools to one warehouse and its frozen catalog."""
    schemas = _schemas(backend.platform)
    _check_access(backend, principal, arm)
    fence = None if arm == "S" else semantic_fence(platform=backend.platform)
    if type(sample_rows) is not int or not 0 <= sample_rows <= ROW_LIMIT:
        raise ValueError("invalid sample row count")
    snow = backend.platform is Platform.SNOWFLAKE
    if any((t.platform is Platform.SNOWFLAKE) != snow for t in catalog.tables):
        raise ValueError("catalog and warehouse disagree")

    @tool(
        description=schemas["list_tables"].description,
        args_schema=schemas["list_tables"].input_schema,
    )
    def list_tables(
        runtime: ToolRuntime[AttemptContext], **args: object
    ) -> ToolMessage:
        _Inputs.model_validate(args)
        evidence = _evidence(runtime, backend, principal, arm)
        rows = [
            {"table_name": t.name, "row_count": t.row_count, "comment": t.comment}
            for t in catalog.tables
        ]
        return _message("list_tables", evidence, rows)

    @tool(
        description=schemas["describe_table"].description,
        args_schema=schemas["describe_table"].input_schema,
    )
    def describe_table(
        runtime: ToolRuntime[AttemptContext], **args: object
    ) -> ToolMessage:
        table = _Describe.model_validate(args).table
        evidence = _evidence(runtime, backend, principal, arm)
        try:
            info = catalog.find(table)
        except LookupError as exc:
            evidence["status"] = "blocked"
            return _message("describe_table", evidence, None, str(exc))
        result: dict[str, object] = {
            "table": info.name,
            "comment": info.comment,
            "columns": [
                {
                    "column_name": c.name,
                    "data_type": c.type,
                    "is_nullable": "NO" if c.nullable in (False, "NO") else "YES",
                    "comment": c.comment,
                }
                for c in info.columns
            ],
        }
        sql = None
        if sample_rows:
            # Only the catalog's validated identifier enters the sample statement.
            sql = f"SELECT * FROM {info.name} LIMIT {sample_rows}"  # noqa: S608
            statement = _statement(evidence, sql)
            if refusal := _refusal(sql, fence):
                evidence["status"] = "blocked"
                return _message("describe_table", evidence, None, refusal)
            try:
                out = backend.execute(sql, principal, sample_rows, TIMEOUT_S)
            except (SqlExecutionError, InfraError) as exc:
                _record_failure(evidence, exc)
                result.update(sample_rows=[], sample_error="Warehouse sample failed.")
            else:
                rows, limited = trim_rows(out.rows, sample_rows)
                rows, cut = trim_rows_to_chars(rows)
                evidence["truncated"] = limited or cut or out.truncated
                statement["status"] = "success"
                statement["statement_id"] = out.statement_id
                statement["rows_returned"] = len(rows)
                result["sample_rows"] = [
                    dict(zip(out.columns, row, strict=True)) for row in rows
                ]
        return _message("describe_table", evidence, result, public_sql=sql)

    return list_tables, describe_table, make_run_sql(backend, principal, arm=arm)
