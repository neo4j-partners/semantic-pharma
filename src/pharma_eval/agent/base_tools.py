"""Base tools for every arm: list_tables, describe_table and run_sql.

Every call runs on the run's warehouse, the backend's platform, which stamps each
tool record. On Databricks the tables span two catalogs: pharma_demo, and
supply_demo, the Fabric lakehouse federated into Unity Catalog. Each table goes by
its fully qualified lower-case name, pharma_demo.<schema>.<table> or
supply_demo.dbo.<table>, so one query may join the two. On Snowflake every table
sits in one database, as <database>.<schema>.<table> in lower case, which Snowflake
reads unquoted. The tool descriptions follow the platform.

list_tables and describe_table serve the frozen, original-level metadata in
contracts/tables.json, or eval/config/tables.snowflake.json on Snowflake, with the
same comments on every arm. Arm D reads its richer
UC comments through uc_describe_object and arm N reads curated text through its own
layer tools. describe_table adds a few sample rows fetched through the run's principal.

For arms W, K, N and D, run_sql also refuses a statement that reaches the semantic
layer. The CLI gives the arms that policies.yaml lists the fence, and build_registry
gives it to arm D. Arm G has no base tools.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pharma_eval.agent.registry import ToolContext, ToolError, ToolRegistry, ToolSpec
from pharma_eval.agent.sql_backends import SqlBackend, SqlExecutionError
from pharma_eval.agent.sql_guard import (
    ReadOnlyViolationError,
    SemanticFence,
    check_read_only,
)
from pharma_eval.warehouse_names import COMMITTED_DATABASE, SnowflakeNames
from pharma_semantic.shared.tool_contract import (
    BASE_TOOL_SCHEMAS,
    ROW_LIMIT,
    SNOWFLAKE_BASE_TOOL_SCHEMAS,
    TIMEOUT_S,
    Platform,
    StatementStamp,
    ToolMeta,
    ToolResult,
    ToolSchema,
    trim_rows_to_chars,
)
from pharma_settings.resources import ResourceNames


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    type: str
    nullable: bool = True
    comment: str | None = None


@dataclass(frozen=True)
class TableInfo:
    """One table in the frozen catalog. name is the fully qualified Databricks or
    Snowflake name, in lower case."""

    name: str
    comment: str | None = None
    row_count: int | None = None
    columns: tuple[ColumnInfo, ...] = ()


def _norm(name: str) -> str:
    return name.strip().strip('"`[]').lower()


def _nullable(value: Any) -> bool:
    """tables.json writes "YES" or "NO". A JSON boolean is accepted too."""
    if isinstance(value, bool):
        return value
    return str(value).strip().upper() != "NO"


@dataclass
class TableCatalog:
    """The frozen table metadata from contracts/tables.json.

    pharma_semantic.shared.contracts writes the file. The fields read here are
    {"tables": [{"federated_name", "fq_name", "name", "comment", "row_count",
                 "columns": [{"name", "type", "nullable": "YES" | "NO", "comment"}]}]}
    federated_name is a Fabric table's name in the foreign catalog. fq_name is the
    fully qualified name, used for a table with no federated_name. name is the bare
    table name and is used only when both are absent. A table whose "platform" is
    "snowflake" names the committed database, which from_dict swaps for database.
    """

    tables: list[TableInfo] = field(default_factory=list)

    @classmethod
    def from_dict(
        cls, data: dict[str, Any], database: str = COMMITTED_DATABASE
    ) -> TableCatalog:
        tables = [
            TableInfo(
                name=_in_database(
                    str(t.get("federated_name") or t.get("fq_name") or t["name"]),
                    database if t.get("platform") == "snowflake" else None,
                ),
                comment=t.get("comment"),
                row_count=t.get("row_count"),
                columns=tuple(
                    ColumnInfo(
                        name=str(c["name"]),
                        type=str(c["type"]),
                        nullable=_nullable(c.get("nullable", "YES")),
                        comment=c.get("comment"),
                    )
                    for c in t.get("columns", ())
                ),
            )
            for t in data.get("tables", ())
        ]
        return cls(tables=tables)

    @classmethod
    def load(cls, path: Path, env: Mapping[str, str] = os.environ) -> TableCatalog:
        """The catalog under the run's names. A Snowflake catalog reads its
        database from SNOWFLAKE_DATABASE, and raises when it is unset."""
        text = path.read_text(encoding="utf-8")
        data = json.loads(ResourceNames.from_env(env).physical(text))
        if not any(t.get("platform") == "snowflake" for t in data.get("tables", ())):
            return cls.from_dict(data)
        return cls.from_dict(data, SnowflakeNames.from_env(env).database)

    def ordered(self) -> list[TableInfo]:
        return sorted(self.tables, key=lambda t: t.name)

    def find(self, table: str) -> TableInfo:
        """Match a fully qualified, schema.table or bare table name, ignoring case.

        A name that matches more than one table is an error that lists them.
        """
        wanted = [p for p in (_norm(part) for part in table.split(".")) if p]
        matches = [
            info
            for info in self.ordered()
            if wanted and info.name.split(".")[-len(wanted) :] == wanted
        ]
        if not matches:
            raise ToolError(f"table {table} not found")
        if len(matches) > 1:
            names = ", ".join(m.name for m in matches)
            raise ToolError(f"table {table} is ambiguous: {names}")
        return matches[0]


def _in_database(name: str, database: str | None) -> str:
    """The name in lower case, with the committed Snowflake database swapped for
    database when one is given."""
    head, dot, rest = name.lower().partition(".")
    if database is None or head != COMMITTED_DATABASE.lower():
        return name.lower()
    return f"{database.lower()}{dot}{rest}"


def sample_sql(info: TableInfo, rows: int) -> str:
    return f"SELECT * FROM {info.name} LIMIT {rows}"


@dataclass
class BaseTools:
    """Handlers for the three base tools.

    They share one catalog and one backend, whose platform stamps every record
    and picks the tool descriptions.
    """

    catalog: TableCatalog
    backend: SqlBackend
    describe_sample_rows: int = 3
    fence: SemanticFence | None = None
    """When set, run_sql refuses statements that reach the semantic layer."""

    def list_tables(self, tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        tables = [
            {"table_name": t.name, "row_count": t.row_count, "comment": t.comment}
            for t in self.catalog.ordered()
        ]
        return ToolResult(
            result=tables,
            meta=ToolMeta(platform=self.backend.platform, rows_returned=len(tables)),
        )

    def describe_table(
        self, tool_input: dict[str, Any], ctx: ToolContext
    ) -> ToolResult:
        info = self.catalog.find(str(tool_input["table"]))
        result: dict[str, Any] = {
            "table": info.name,
            "comment": info.comment,
            "columns": [
                {
                    "column_name": c.name,
                    "data_type": c.type,
                    "is_nullable": "YES" if c.nullable else "NO",
                    "comment": c.comment,
                }
                for c in info.columns
            ],
        }
        meta = ToolMeta(platform=self.backend.platform)
        if self.describe_sample_rows > 0:
            stamp = StatementStamp(
                self.backend.platform,
                sample_sql(info, self.describe_sample_rows),
                ctx.principal.name,
            )
            try:
                sample = self.backend.execute(
                    stamp.sql, ctx.principal, self.describe_sample_rows, TIMEOUT_S
                )
            except SqlExecutionError as exc:
                result["sample_rows"] = []
                result["sample_error"] = str(exc)
                meta.sql.append(stamp.failed(str(exc)))
            else:
                result["sample_rows"] = [
                    dict(zip(sample.columns, row, strict=False)) for row in sample.rows
                ]
                meta.rows_returned = len(sample.rows)
                meta.sql.append(stamp.ok(len(sample.rows)))
        return ToolResult(result=result, meta=meta)

    def run_sql(self, tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        sql = str(tool_input["sql"])
        meta = ToolMeta(platform=self.backend.platform)
        stamp = StatementStamp(self.backend.platform, sql, ctx.principal.name)
        try:
            check_read_only(sql)
        except ReadOnlyViolationError as exc:
            # The auditor sees rejected attempts too, so they go into meta.sql.
            meta.sql.append(stamp.failed(str(exc)))
            return ToolResult(result=None, meta=meta, error=str(exc))
        refusal = self.fence.refusal(sql) if self.fence is not None else None
        if refusal is not None:
            meta.sql.append(stamp.failed(refusal))
            return ToolResult(result=None, meta=meta, error=refusal)
        try:
            out = self.backend.execute(sql, ctx.principal, ROW_LIMIT, TIMEOUT_S)
        except SqlExecutionError as exc:
            meta.sql.append(stamp.failed(str(exc)))
            return ToolResult(result=None, meta=meta, error=str(exc))
        rows, cut = trim_rows_to_chars(out.rows)
        meta.rows_returned = len(rows)
        meta.truncated = out.truncated or cut
        meta.sql.append(stamp.ok(len(rows)))
        result = {
            "columns": out.columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": meta.truncated,
        }
        return ToolResult(result=result, meta=meta)

    def schemas(self) -> dict[str, ToolSchema]:
        """The tool descriptions for the backend's platform."""
        platform = self.backend.platform
        if platform is Platform.DATABRICKS:
            return BASE_TOOL_SCHEMAS
        if platform is Platform.SNOWFLAKE:
            return SNOWFLAKE_BASE_TOOL_SCHEMAS
        raise ValueError(f"the base tools do not run on {platform}")

    def register(self, registry: ToolRegistry) -> None:
        handlers = {
            "list_tables": self.list_tables,
            "describe_table": self.describe_table,
            "run_sql": self.run_sql,
        }
        for name, (description, schema) in self.schemas().items():
            registry.register(ToolSpec(name, description, schema, handlers[name]))
