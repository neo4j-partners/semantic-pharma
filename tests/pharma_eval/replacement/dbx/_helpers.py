"""Synthetic native tool invocations shared by the Databricks tests."""

from collections.abc import Mapping

from langchain.tools import BaseTool, ToolRuntime
from langchain_core.messages import ToolMessage

from pharma_eval.tool_context import Arm, AttemptContext, PublicToolResult
from pharma_eval.warehouse.principals import Principal
from pharma_settings.roles import Role

FIELD = Principal(Role.FIELD_SALES, "private-principal")
MARKET = Principal(Role.MARKET_ACCESS, "second-private-principal")


def invoke(
    tool: BaseTool, arm: Arm, args: Mapping[str, object], principal: Principal = FIELD
) -> ToolMessage:
    context = AttemptContext(
        "run",
        principal.role.value,
        ("review",),
        "databricks",
        principal.name,
        "attempt",
        arm,
        "question",
    )
    runtime: ToolRuntime[AttemptContext] = ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="tool-1",
        store=None,
    )
    out = tool.invoke({"runtime": runtime, **args})
    assert isinstance(out, ToolMessage) and out.tool_call_id == "tool-1"
    assert isinstance(out.content, str)
    assert principal.name not in out.content
    return out


def public(message: ToolMessage) -> PublicToolResult:
    assert isinstance(message.content, str)
    return PublicToolResult.model_validate_json(message.content)
