"""Resolve native tools and the matching prompt for one benchmark arm."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from typing import TYPE_CHECKING

from langchain.tools import BaseTool
from pydantic import BaseModel

from pharma_eval.prompts import knowledge_text, system_prompt
from pharma_eval.tool_context import Arm, AttemptContext, validate_arm
from pharma_eval.tools.warehouse import TableCatalog, warehouse_tools
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.shared.tool_contract import BASE_TOOLS, TOOL_PAIRS, Platform
from pharma_settings.resources import ResourceNames

if TYPE_CHECKING:
    from databricks.sdk.service.dashboards import GenieAPI

    from pharma_semantic.neo4j.graph import Graph


@dataclass(frozen=True)
class ArmInputs:
    """Use directly as the system prompt and tools of the shared agent."""

    system_prompt: str
    tools: tuple[BaseTool, ...]
    knowledge_digest: str | None
    arm: Arm
    warehouse: str
    role: str
    principal: str

    def validate(self, context: AttemptContext) -> None:
        """Reject a different persona, platform or prompt before the first token."""
        context.validate()
        if (
            context.arm != self.arm
            or context.warehouse != self.warehouse
            or context.role != self.role
            or context.principal != self.principal
        ):
            raise ValueError("Attempt does not match composed arm identity")

    @property
    def tools_digest(self) -> str:
        """Pin the ordered public call schemas, without injected runtime values."""
        contracts = []
        for tool in self.tools:
            schema = tool.tool_call_schema
            if not isinstance(schema, dict):
                if not issubclass(schema, BaseModel):
                    raise TypeError("A native Pydantic v2 tool schema is required")
                schema = schema.model_json_schema()
            contracts.append((tool.name, tool.description, schema))
        return sha256(json.dumps(contracts, sort_keys=True).encode()).hexdigest()


def _select_backend(
    arm: Arm, backend: SqlBackend, layer_backend: SqlBackend | None
) -> SqlBackend:
    validate_arm(arm, backend.platform.value)
    if getattr(backend, "layer_reader", False) is True:
        raise ValueError("The base session cannot have the layer reader role")
    if arm != "S":
        if layer_backend is not None:
            raise ValueError("Only S can receive a layer backend")
        return backend
    if (
        layer_backend is None
        or layer_backend is backend
        or layer_backend.platform is not Platform.SNOWFLAKE
        or getattr(layer_backend, "layer_reader", False) is not True
    ):
        raise ValueError("S requires a dedicated Snowflake layer reader session")
    return layer_backend


def _expected(arm: Arm) -> tuple[str, ...]:
    if arm == "G":
        return ("genie_ask",)
    if arm == "D":
        return BASE_TOOLS + tuple(pair.d_tool for pair in TOOL_PAIRS.values())
    if arm in {"N", "S"}:
        prefix = "sf_" if arm == "S" else ""
        return BASE_TOOLS + tuple(prefix + pair.n_tool for pair in TOOL_PAIRS.values())
    return BASE_TOOLS


def compose_arm(  # noqa: PLR0913
    arm: Arm,
    *,
    backend: SqlBackend,
    principal: Principal,
    as_of: date,
    catalog: TableCatalog | None = None,
    graph: Graph | None = None,
    genie_client: GenieAPI | None = None,
    space_id: str | None = None,
    layer_backend: SqlBackend | None = None,
) -> ArmInputs:
    """Construct only the selected capabilities after run-wide governance preflight.

    The caller owns sessions for the duration of the run. This function performs
    no SQL, authentication or model calls.
    """
    selected = _select_backend(arm, backend, layer_backend)
    if (
        selected.platform is Platform.SNOWFLAKE
        and principal.snowflake
        and principal.snowflake.role != principal.role.value
    ):
        raise ValueError("Snowflake sign-in does not match the persona")
    if (arm == "N") != (graph is not None):
        raise ValueError("Only N requires a graph")
    names = (
        SnowflakeNames.from_env()
        if selected.platform is Platform.SNOWFLAKE
        else ResourceNames.from_env()
    )
    tools: tuple[BaseTool, ...]
    if arm == "G":
        if (
            catalog is not None
            or genie_client is None
            or not space_id
            or not space_id.strip()
        ):
            raise ValueError("G requires a Genie client and space with no base catalog")
        from pharma_eval.tools.genie import make_genie_ask  # noqa: PLC0415

        tools = (make_genie_ask(genie_client, principal, space_id=space_id),)
    else:
        if genie_client is not None or space_id is not None or catalog is None:
            raise ValueError("Warehouse arms require a catalog and no Genie access")
        tools = warehouse_tools(selected, principal, catalog, arm=arm)
        if arm == "D":
            from pharma_eval.tools.databricks import databricks_tools  # noqa: PLC0415

            tools += databricks_tools(selected, principal)
        elif graph is not None:
            from pharma_eval.tools.neo4j import neo4j_tools  # noqa: PLC0415

            tools += neo4j_tools(selected, principal, graph=graph, as_of=as_of)
        elif arm == "S" and isinstance(names, SnowflakeNames):
            from pharma_eval.tools.snowflake import snowflake_tools  # noqa: PLC0415

            tools += snowflake_tools(selected, principal, names=names)
    if tuple(t.name for t in tools) != _expected(arm):
        raise ValueError(f"Unexpected tools for arm {arm}")
    knowledge = knowledge_text(as_of, names) if arm == "K" else None
    return ArmInputs(
        system_prompt=system_prompt(tools, as_of, names, knowledge),
        tools=tools,
        knowledge_digest=sha256(knowledge.encode()).hexdigest() if knowledge else None,
        arm=arm,
        warehouse=selected.platform.value,
        role=principal.role.value,
        principal=principal.name,
    )
