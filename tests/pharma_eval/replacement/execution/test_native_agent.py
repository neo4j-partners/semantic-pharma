"""Phase 0A. Synthetic role-bound reads on one synchronous compiled agent."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import Mock, patch

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelRequest,
    ModelResponse,
    wrap_model_call,
)
from langchain.agents.middleware.model_call_limit import (
    ModelCallLimitExceededError,
)
from langchain.agents.middleware.types import (
    AgentState,
    InputAgentState,
    OutputAgentState,
)
from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolCall, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel

from pharma_semantic.shared.tool_contract import (
    Platform,
    SqlStatement,
    ToolMeta,
    ToolResult,
)


@dataclass(frozen=True)
class Session:
    role: str
    purpose: str
    warehouse: Platform
    principal: str
    attempt: str


SESSION = Session(
    "field_sales", "market_share_analysis", Platform.DATABRICKS, "sales-test", "trial-1"
)
PAIR = AIMessage(
    content="",
    tool_calls=[
        ToolCall(name="lookup", args={"metric": "units"}, id="z"),
        ToolCall(name="lookup", args={"metric": "sales"}, id="a"),
    ],
)


@wrap_model_call
def visible_messages(
    request: ModelRequest[Session],
    handler: Callable[[ModelRequest[Session]], ModelResponse],
) -> ModelResponse:
    """Keep artifacts in checkpoints and out of chat model inputs."""
    return handler(
        request.override(
            messages=[
                m.model_copy(update={"artifact": None})
                if isinstance(m, ToolMessage)
                else m
                for m in request.messages
            ]
        )
    )


def metric_tool(executions: list[tuple[str, str, Session]], *, fail: bool) -> BaseTool:
    second_started = Event()

    @tool
    def lookup(metric: str, runtime: ToolRuntime[Session]) -> ToolMessage:
        """Read one metric."""
        session = runtime.context
        call_id = runtime.tool_call_id
        assert call_id
        if metric == "units":
            assert not second_started.wait(0.1), "overlapping session use"
        else:
            second_started.set()
        executions.append((call_id, metric, session))
        error = "unknown metric" if metric == "sales" and fail else None
        statement = SqlStatement(
            platform=session.warehouse,
            sql="SELECT audit_only",
            shown="SELECT metric",
            principal=session.principal,
            started_at="2026-01-01T00:00:00Z",
            rows_returned=None if error else 1,
            error=error,
        )
        result = ToolResult(
            None if error else [metric], ToolMeta(sql=[statement]), error
        )
        public = {
            "result": result.result,
            "meta": {
                "truncated": result.meta.truncated,
                "sql": [{"sql": statement.shown}],
            },
        }
        if error:
            public["error"] = error
        return ToolMessage(
            tool_call_id=call_id,
            name="lookup",
            content=json.dumps(public),
            status="error" if error else "success",
            artifact=json.loads(json.dumps(result.to_dict())),
        )

    schema = lookup.tool_call_schema
    assert isinstance(schema, type) and issubclass(schema, BaseModel)
    assert set(schema.model_fields) == {"metric"}
    return lookup


def assert_audit(results: list[ToolMessage], stop: str) -> None:
    assert [m.tool_call_id for m in results] == ["z", "a"]
    for result, metric in zip(results, ("units", "sales"), strict=True):
        statement = result.artifact["meta"]["sql"][0]
        assert statement["sql"] == "SELECT audit_only"
        assert statement["principal"] == SESSION.principal
        assert statement["started_at"] == "2026-01-01T00:00:00Z"
        assert statement["shown"] == "SELECT metric"
        assert statement["platform"] == SESSION.warehouse
        assert statement["rows_returned"] == (
            None if stop == "partial" and metric == "sales" else 1
        )


def assert_visible(messages: list[ToolMessage], stop: str) -> None:
    assert [m.tool_call_id for m in messages] == ["z", "a"]
    for message, metric in zip(messages, ("units", "sales"), strict=True):
        failed = stop == "partial" and metric == "sales"
        assert message.artifact is None
        assert message.additional_kwargs == message.response_metadata == {}
        assert message.status == ("error" if failed else "success")
        assert isinstance(message.content, str)
        assert json.loads(message.content) == {
            "result": None if failed else [metric],
            "meta": {"truncated": False, "sql": [{"sql": "SELECT metric"}]},
            **({"error": "unknown metric"} if failed else {}),
        }


def trial_agent(
    model: FakeMessagesListChatModel,
    lookup: BaseTool,
    saver: SqliteSaver,
    limit: int,
    *,
    interrupt: bool = False,
) -> CompiledStateGraph[
    AgentState[Any], Session, InputAgentState, OutputAgentState[Any]
]:
    return create_agent(
        model,
        tools=[lookup],
        context_schema=Session,
        middleware=[
            ModelCallLimitMiddleware(thread_limit=limit, exit_behavior="error"),  # type: ignore[list-item]  # Adds counters to AgentState.
            visible_messages,
        ],
        checkpointer=saver,
        interrupt_after=["tools"] if interrupt else None,
    )


@pytest.mark.parametrize(
    "stop", ["success", "partial", "refusal", "max_turns", "timeout"]
)
def test_trial(tmp_path: Path, stop: str) -> None:
    """Tighten legacy model_view by explicitly allowing only public fields.

    The old projection retained the principal and start timestamp on each SQL
    entry. Keep them and the raw statement in the checkpoint artifact only.
    """
    executions: list[tuple[str, str, Session]] = []
    lookup = metric_tool(executions, fail=stop == "partial")
    reason = "end_turn" if stop in {"success", "partial"} else stop
    answer = {"success": "Both metrics.", "partial": "Units only."}.get(stop, "")
    final = AIMessage(
        content=answer,
        response_metadata={"stop_reason": reason},
    )
    model = FakeMessagesListChatModel(responses=[PAIR.model_copy(deep=True), final])
    bound = Mock(wraps=model)
    if stop == "timeout":
        bound.invoke.side_effect = [
            PAIR.model_copy(deep=True),
            TimeoutError("offline timeout"),
        ]
    limit = 1 if stop == "max_turns" else 2
    config: RunnableConfig = {
        "max_concurrency": 1,
        "configurable": {"thread_id": SESSION.attempt},
    }
    with (
        SqliteSaver.from_conn_string(str(tmp_path / "trial.db")) as saver,
        patch.object(FakeMessagesListChatModel, "bind_tools", return_value=bound),
    ):
        agent = trial_agent(model, lookup, saver, limit)

        def run() -> None:
            agent.invoke(
                {"messages": [HumanMessage("Compare metrics")]}, config, context=SESSION
            )

        if stop == "max_turns":
            with pytest.raises(ModelCallLimitExceededError):
                run()
        elif stop == "timeout":
            with pytest.raises(TimeoutError, match="offline timeout"):
                run()
        else:
            run()
        messages = agent.get_state(config).values["messages"]

    assert executions == [("z", "units", SESSION), ("a", "sales", SESSION)]
    assert bound.invoke.call_count == limit
    results = [m for m in messages if isinstance(m, ToolMessage)]
    assert_audit(results, stop)
    if limit == 2:
        request = bound.invoke.call_args.args[0]
        for m in request:
            encoded = m.model_dump_json()
            for private in ("audit_only", SESSION.principal, "2026-01-01T00:00:00Z"):
                assert private not in encoded
        assert_visible(request[-2:], stop)
        if stop == "partial":
            assert results[-1].artifact["meta"]["sql"][0]["error"] == "unknown metric"
    if reason in {"refusal", "end_turn"}:
        assert messages[-1].response_metadata["stop_reason"] == reason
        assert messages[-1].content == answer
    else:
        assert messages[-1] == results[-1]


def test_resume_keeps_attempt_limit(tmp_path: Path) -> None:
    """A fresh invocation on a restored attempt has only its remaining turns."""
    executions: list[tuple[str, str, Session]] = []
    lookup = metric_tool(executions, fail=False)
    last = AIMessage(
        content="",
        tool_calls=[ToolCall(name="lookup", args={"metric": "sales"}, id="last")],
    )
    model = FakeMessagesListChatModel(
        responses=[PAIR.model_copy(deep=True), last, AIMessage("Fresh attempt")]
    )
    bound = Mock(wraps=model)
    config: RunnableConfig = {
        "max_concurrency": 1,
        "configurable": {"thread_id": SESSION.attempt},
    }
    path = str(tmp_path / "restart.db")
    with patch.object(FakeMessagesListChatModel, "bind_tools", return_value=bound):
        with SqliteSaver.from_conn_string(path) as saver:
            agent = trial_agent(model, lookup, saver, 2, interrupt=True)
            agent.invoke(
                {"messages": [HumanMessage("Compare metrics")]}, config, context=SESSION
            )
            checkpoint = agent.get_state(config)
            assert checkpoint.next
            assert checkpoint.values["thread_model_call_count"] == 1
            assert bound.invoke.call_count == 1

        with SqliteSaver.from_conn_string(path) as reopened:
            agent = trial_agent(model, lookup, reopened, 2)
            with pytest.raises(ModelCallLimitExceededError) as caught:
                agent.invoke(None, config, context=SESSION)
            assert caught.value.thread_count == caught.value.thread_limit == 2
            assert bound.invoke.call_count == 2
            assert_visible(bound.invoke.call_args.args[0][-2:], "success")
            messages = agent.get_state(config).values["messages"]
            assert_audit(
                [m for m in messages if isinstance(m, ToolMessage)][:2], "success"
            )
            assert executions == [
                ("z", "units", SESSION),
                ("a", "sales", SESSION),
                ("last", "sales", SESSION),
            ]

            fresh = replace(SESSION, attempt="trial-2")
            config["configurable"] = {"thread_id": fresh.attempt}
            result = agent.invoke(
                {"messages": [HumanMessage("New question")]}, config, context=fresh
            )
            assert len(result["messages"]) == 2
            assert result["messages"][-1].content == "Fresh attempt"
            assert bound.invoke.call_count == 3
