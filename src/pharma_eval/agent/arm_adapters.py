"""Wire the arm N and arm D tool implementations into the harness.

eval/config/arms.yaml names the factories here and in pharma_semantic.databricks.tools.
Both look up their backend when a tool is called, so the CLI configures them once
before the run and an unconfigured tool returns a C3 error envelope.

Arm N: NeoTools graph handlers take one argument and its warehouse handlers take
(args, ctx). neo_tool calls both with the harness shape (tool_input, ctx). The
graph comes from the NEO4J_* environment variables, which the root .env fills.

Arm D: the Databricks tools build their SQL from agent input with literals. The
executor the CLI gives them runs the read-only guard first, the same guard run_sql
uses, and maps a rejection to the error type the tools record in meta.sql. When a
UC function stops with raise_error, Databricks wraps the message as
"[USER_RAISED_EXCEPTION] <message> SQLSTATE: P0001". The executor strips that
wrapper, so arm D shows the model the same text arm N does, such as
"unknown role X; known roles: ...".
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import date
from typing import Any

from neo4j.exceptions import DriverError, Neo4jError

from pharma_eval.agent import sf_tools
from pharma_eval.agent.registry import ToolContext, ToolError, ToolHandler
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import infra_error, is_infra_failure
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlBackend, SqlExecutionError
from pharma_eval.warehouse.sql_guard import ReadOnlyViolationError, check_read_only
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.databricks import tools as dbx_tools
from pharma_semantic.neo4j.config import Neo4jSettings, SettingsError
from pharma_semantic.neo4j.graph import Graph
from pharma_semantic.neo4j.graph import connect as connect_graph
from pharma_semantic.neo4j.tool_warehouse import Context, Warehouse
from pharma_semantic.neo4j.tools import NeoTools, Tool, WarehouseTool
from pharma_semantic.shared.tool_contract import ToolResult
from pharma_settings.neo4j_instance import INSTANCE_VAR
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

_neo_tools: dict[str, WarehouseTool] | None = None

USER_RAISED = re.compile(
    r"\[USER_RAISED_EXCEPTION\] (?P<message>.+) SQLSTATE: P0001", re.DOTALL
)
"""The Databricks error text for a raise_error call in a UC function."""


class GuardedExecutor:
    """A SqlBackend wrapper that refuses anything but one read-only statement and
    unwraps the message of a UC function's raise_error."""

    def __init__(self, backend: SqlBackend) -> None:
        self._backend = backend

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        try:
            check_read_only(sql)
        except ReadOnlyViolationError as exc:
            raise SqlExecutionError(str(exc)) from exc
        try:
            return self._backend.execute(
                sql, principal, max_rows, timeout_s, parameters=parameters
            )
        except SqlExecutionError as exc:
            raised = USER_RAISED.fullmatch(str(exc).strip())
            if raised is None:
                raise
            raise SqlExecutionError(raised["message"]) from exc


def configure_arm_d(backend: SqlBackend) -> None:
    """Give the arm D tools a guarded Databricks executor."""
    dbx_tools.configure(GuardedExecutor(backend), (SqlExecutionError,))


def configure_arm_s(backend: SqlBackend, names: SnowflakeNames) -> None:
    """Give the arm S tools a guarded Snowflake executor."""
    sf_tools.configure(GuardedExecutor(backend), names, (SqlExecutionError,))


def neo_warehouse(backend: SqlBackend) -> Warehouse:
    """The run's warehouse for arm N's SQL tools, behind the same guard as D."""
    return Warehouse(GuardedExecutor(backend), (SqlExecutionError,))


def _no_ctx(tool: Tool) -> WarehouseTool:
    def run(args: Mapping[str, Any], ctx: Context) -> ToolResult:
        return tool(args)

    return run


def configure_neo(
    graph: Graph | None,
    as_of: date | None = None,
    warehouse: Warehouse | None = None,
) -> None:
    """Point the arm N tools at a graph and the run's warehouse, or clear them
    with None. The warehouse tools take the call's context, so a warehouse set's
    get_reference runs as the run's principal [arms-wire rule 12, seq M1]."""
    global _neo_tools
    if graph is None:
        _neo_tools = None
        return
    tools = NeoTools(graph, as_of, warehouse)
    plain = {name: _no_ctx(tool) for name, tool in tools.registry().items()}
    _neo_tools = plain | tools.warehouse_registry()


_NAME_INPUTS: dict[str, tuple[str, ...]] = {
    "check_policy": ("tables",),
    "join_path": ("from", "to"),
    "describe_object": ("object",),
}
"""The N inputs that hold a catalog name, which the graph knows by its logical
name [arms-wire rule 5]."""


def _logical_input(
    name: str, tool_input: dict[str, Any], names: ResourceNames
) -> dict[str, Any]:
    out = dict(tool_input)
    for key in _NAME_INPUTS.get(name, ()):
        value = out.get(key)
        if isinstance(value, str):
            out[key] = names.logical(value)
        elif isinstance(value, list) and all(isinstance(v, str) for v in value):
            out[key] = [names.logical(v) for v in value]
    return out


def neo_tool(name: str) -> ToolHandler:
    """The py: factory for an arm N tool in eval/config/arms.yaml."""

    def handler(tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _neo_tools is None:
            return ToolResult(
                result=None, error=f"{name}: no Neo4j graph is configured"
            )
        if name not in _neo_tools:
            return ToolResult(result=None, error=f"{name}: no arm N tool by that name")
        names = ResourceNames.from_env()
        tool_input = _logical_input(name, tool_input, names)
        try:
            result = _neo_tools[name](tool_input, ctx)
            if names.catalog_settings() != DEFAULT_NAMES.catalog_settings():
                return replace(result, result=names.physical_value(result.result))
            return result
        except DriverError as exc:
            # NeoTools reports Neo4jError itself. A lost connection ends the run;
            # any other driver error is reported to the model.
            if is_infra_failure(exc):
                raise infra_error("neo4j", exc) from exc
            raise ToolError(f"{name}: Neo4j driver error: {exc}") from exc

    return handler


_DEFAULT_INSTANCE_ONLY = (
    "pharma-eval always uses the default Neo4j instance, the NEO4J_* names. "
    f"Unset {INSTANCE_VAR} in the shell and in the settings file."
)


def refuse_instance_selector(env: Mapping[str, str] | None = None) -> None:
    """Raise ConfigError when env, os.environ by default, sets the selector.

    An empty value counts as unset. The message never shows the value.
    """
    if (os.environ if env is None else env).get(INSTANCE_VAR):
        raise ConfigError(_DEFAULT_INSTANCE_ONLY)


def neo4j_settings(env: Mapping[str, str] | None = None) -> Neo4jSettings:
    """The graph's connection settings from env, os.environ by default."""
    try:
        return Neo4jSettings.from_env(os.environ if env is None else env)
    except SettingsError as exc:
        raise ConfigError(
            f"Neo4j settings: {exc}. Fill them in .env (see .env.sample)."
        ) from exc


@contextmanager
def neo_graph(
    settings: Neo4jSettings,
    as_of: date | None = None,
    warehouse: Warehouse | None = None,
) -> Iterator[Graph]:
    """Connect to Neo4j and configure the arm N tools until the block exits."""
    with ExitStack() as stack:
        try:
            graph = stack.enter_context(connect_graph(settings))
        except (DriverError, Neo4jError) as exc:
            raise ConfigError(
                f"could not connect to Neo4j at {settings.uri}: {exc}"
            ) from exc
        yield stack.enter_context(neo_configured(graph, as_of, warehouse))


@contextmanager
def neo_configured(
    graph: Graph, as_of: date | None, warehouse: Warehouse | None
) -> Iterator[Graph]:
    """Configure the arm N tools on graph until the block exits [dry-run-n rule 1]."""
    configure_neo(graph, as_of, warehouse)
    try:
        yield graph
    finally:
        configure_neo(None)
