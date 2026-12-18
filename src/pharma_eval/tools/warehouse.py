"""Role-bound warehouse tools. Every invocation uses a trusted attempt context."""

import json
import os
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from pydantic import BaseModel, JsonValue

from pharma_eval.tool_context import AttemptContext, PublicMeta, PublicToolResult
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
    utc_timestamp,
)
from pharma_settings.resources import ResourceNames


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


class _Inputs(BaseModel, strict=True, extra="forbid", arbitrary_types_allowed=True):
    runtime: ToolRuntime[AttemptContext]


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


def _evidence(
    runtime: ToolRuntime[AttemptContext], backend: SqlBackend, principal: Principal
) -> dict[str, JsonValue]:
    ctx = runtime.context
    if (
        ctx.role != principal.role.value
        or ctx.principal != principal.name
        or ctx.warehouse != backend.platform.value
        or not all(value.strip() for value in asdict(ctx).values())
        or not runtime.tool_call_id
    ):
        raise ValueError("invalid attempt context for warehouse access")
    return {
        **asdict(ctx),
        "tool_call_id": runtime.tool_call_id,
        "statement_id": None,
        "sql": None,
        "started_at": utc_timestamp(),
        "status": "success",
        "truncated": False,
    }


def _message(
    name: str,
    evidence: dict[str, JsonValue],
    result: object,
    error: str | None = None,
) -> ToolMessage:
    public = PublicToolResult(
        result=json.loads(json.dumps(result, default=str, allow_nan=False)),
        meta=PublicMeta(truncated=bool(evidence["truncated"]), sql=[]),
    )
    if error is not None:
        public.error = error
    return ToolMessage(
        name=name,
        tool_call_id=str(evidence["tool_call_id"]),
        content=public.model_dump_json(exclude_unset=True),
        status="error" if error else "success",
        artifact=evidence,
    )


def _refusal(sql: str, fence: SemanticFence) -> str | None:
    try:
        check_read_only(sql)
    except ReadOnlyViolationError:
        return "A single read-only SELECT is required."
    return fence.refusal(sql)


def make_run_sql(backend: SqlBackend, principal: Principal) -> BaseTool:
    """Bind the warehouse and principal outside the model-controlled arguments."""
    description = _schemas(backend.platform)["run_sql"].description
    fence = semantic_fence(platform=backend.platform)

    @tool(description=description, args_schema=_SQL)
    def run_sql(sql: str, runtime: ToolRuntime[AttemptContext]) -> ToolMessage:
        evidence = _evidence(runtime, backend, principal)
        evidence["sql"] = sql
        if refusal := _refusal(sql, fence):
            evidence["status"] = "blocked"
            return _message("run_sql", evidence, None, refusal)
        try:
            out = backend.execute(sql, principal, ROW_LIMIT, TIMEOUT_S)
        except SqlExecutionError as exc:
            evidence.update(
                status="failed", statement_id=exc.statement_id, error=type(exc).__name__
            )
            timed_out = isinstance(exc, SqlTimeoutError)
            error = "Query timed out." if timed_out else "Warehouse query failed."
            return _message("run_sql", evidence, None, error)
        rows, limited = trim_rows(out.rows)
        rows, cut = trim_rows_to_chars(rows)
        truncated = limited or cut or out.truncated
        evidence.update(
            statement_id=out.statement_id, truncated=truncated, rows_returned=len(rows)
        )
        result = {
            "columns": out.columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }
        return _message("run_sql", evidence, result)

    return run_sql


def warehouse_tools(
    backend: SqlBackend,
    principal: Principal,
    catalog: TableCatalog,
    *,
    sample_rows: int = 3,
) -> tuple[BaseTool, BaseTool, BaseTool]:
    """Bind three base tools to one warehouse and its frozen catalog."""
    schemas = _schemas(backend.platform)
    fence = semantic_fence(platform=backend.platform)
    if type(sample_rows) is not int or not 0 <= sample_rows <= ROW_LIMIT:
        raise ValueError("invalid sample row count")
    snow = backend.platform is Platform.SNOWFLAKE
    if any((t.platform is Platform.SNOWFLAKE) != snow for t in catalog.tables):
        raise ValueError("catalog and warehouse disagree")

    @tool(description=schemas["list_tables"].description, args_schema=_Inputs)
    def list_tables(runtime: ToolRuntime[AttemptContext]) -> ToolMessage:
        evidence = _evidence(runtime, backend, principal)
        rows = [
            {"table_name": t.name, "row_count": t.row_count, "comment": t.comment}
            for t in catalog.tables
        ]
        return _message("list_tables", evidence, rows)

    @tool(description=schemas["describe_table"].description, args_schema=_Describe)
    def describe_table(table: str, runtime: ToolRuntime[AttemptContext]) -> ToolMessage:
        evidence = _evidence(runtime, backend, principal)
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
        if sample_rows:
            # Only the catalog's validated identifier enters the sample statement.
            sql = f"SELECT * FROM {info.name} LIMIT {sample_rows}"  # noqa: S608
            evidence["sql"] = sql
            if refusal := _refusal(sql, fence):
                evidence["status"] = "blocked"
                return _message("describe_table", evidence, None, refusal)
            try:
                out = backend.execute(sql, principal, sample_rows, TIMEOUT_S)
            except SqlExecutionError as exc:
                evidence.update(
                    status="failed",
                    statement_id=exc.statement_id,
                    error=type(exc).__name__,
                )
                result.update(sample_rows=[], sample_error="Warehouse sample failed.")
            else:
                rows, limited = trim_rows(out.rows, sample_rows)
                rows, cut = trim_rows_to_chars(rows)
                evidence.update(
                    statement_id=out.statement_id,
                    truncated=limited or cut or out.truncated,
                    rows_returned=len(rows),
                )
                result["sample_rows"] = [
                    dict(zip(out.columns, row, strict=True)) for row in rows
                ]
        return _message("describe_table", evidence, result)

    return list_tables, describe_table, make_run_sql(backend, principal)
