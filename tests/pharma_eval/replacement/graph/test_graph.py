"""Offline evidence for the candidate conversation graph."""

import json
from dataclasses import replace
from threading import Event
from unittest.mock import Mock, patch

import httpx
import pytest
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolCall, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import SecretStr, ValidationError

from pharma_eval.arms import ArmInputs
from pharma_eval.graph import CandidateAgent, build_agent, invoke_candidate
from pharma_eval.tool_context import AttemptContext

SESSION = AttemptContext(
    run_id="private-run",
    role="FIELD_SALES",
    purposes=("private-analysis", "private-reporting"),
    warehouse="databricks",
    principal="private-user",
    attempt_id="private-attempt",
    arm="W",
    question_id="private-Q1",
)
ANSWER = "The total is 42."


def inputs(tool: BaseTool) -> ArmInputs:
    return ArmInputs(
        system_prompt="Use lookup.",
        tools=(tool,),
        knowledge_digest=None,
        arm=SESSION.arm,
        role=SESSION.role,
        warehouse=SESSION.warehouse,
        principal=SESSION.principal,
    )


def metric_tool(
    calls: list[tuple[str, str, AttemptContext]], *, leak: bool = False
) -> BaseTool:
    started = Event()

    @tool
    def lookup(metric: str, runtime: ToolRuntime[AttemptContext]) -> ToolMessage:
        """Read a metric."""
        call_id = runtime.tool_call_id
        assert call_id
        if metric == "units":
            assert not started.wait(0.05), "overlapping tools"
        else:
            started.set()
        calls.append((call_id, metric, runtime.context))
        failed = metric != "units"
        return ToolMessage(
            name="lookup",
            tool_call_id=call_id,
            artifact={"principal": runtime.context.principal},
            additional_kwargs={"private": "audit"},
            response_metadata={"private": "audit"},
            status="error" if failed else "success",
            content=json.dumps(
                {
                    "result": None if failed else 42,
                    "meta": {"truncated": False, "sql": [{"sql": "public statement"}]},
                    **({"error": "unknown metric"} if failed else {}),
                    **({"principal": runtime.context.principal} if leak else {}),
                }
            ),
        )

    return lookup


@pytest.mark.parametrize("provider", ["openai", "ollama"])
def test_portable_agent(provider: str) -> None:
    calls: list[tuple[str, str, AttemptContext]] = []
    native = provider == "openai"

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "private" not in request.content.decode()
        assert "response_format" not in body
        (function,) = [t["function"] for t in body["tools"]]
        assert set(function["parameters"]["properties"]) == {"metric"}
        messages = body["messages"]
        assert [m["content"] for m in messages[:2]] == ["Use lookup.", "Total?"]
        if calls:
            results = [
                json.loads(m["content"]) for m in messages if m["role"] == "tool"
            ]
            meta = {"truncated": False, "sql": [{"sql": "public statement"}]}
            invalid = {
                "result": None,
                "meta": {"truncated": False, "sql": []},
                "error": "Invalid tool call",
            }
            assert results == [
                {"result": 42, "meta": meta},
                {"result": None, "meta": meta, "error": "unknown metric"},
                invalid,
                invalid,
            ]
        tool_calls = [
            {
                "type": "function",
                "id": key,
                "function": {
                    "name": name,
                    "arguments": json.dumps(args) if native else args,
                },
            }
            for key, name, args in [
                ("z", "lookup", {"metric": "units"}),
                ("a", "lookup", {"metric": "other"}),
                ("b", "lookup", {}),
                ("c", "unknown", {}),
            ]
        ]
        message = {
            "role": "assistant",
            "content": ANSWER if calls else "",
            **({} if calls else {"tool_calls": tool_calls}),
        }
        if native:
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-test",
                    "object": "chat.completion",
                    "created": 1,
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop" if calls else "tool_calls",
                            "message": message,
                        }
                    ],
                },
            )
        return httpx.Response(
            200, json={"model": body["model"], "done": True, "message": message}
        )

    transport = httpx.MockTransport(respond)
    with httpx.Client(transport=transport, trust_env=False) as client:
        model = (
            ChatOpenAI(
                model="gpt-4o",
                api_key=SecretStr("synthetic"),
                base_url="https://synthetic.invalid/v1",
                http_client=client,
                max_retries=0,
            )
            if native
            else ChatOllama(
                model="llama3.1",
                base_url="http://synthetic.invalid",
                client_kwargs={"transport": transport, "trust_env": False},
            )
        )
        agent = build_agent(
            model,
            inputs=inputs(metric_tool(calls)),
            checkpointer=InMemorySaver(),
            thread_limit=2,
        )
        state = invoke_candidate(agent, question="Total?", context=SESSION)
    messages = state["messages"]
    assert messages[-1].content == ANSWER
    first = messages[1]
    assert isinstance(first, AIMessage)
    ids = [c["id"] for c in first.tool_calls]
    assert len(set(ids)) == 4
    assert calls == [(ids[0], "units", SESSION), (ids[1], "other", SESSION)]
    assert [
        (m.tool_call_id, m.status, m.artifact)
        for m in messages
        if isinstance(m, ToolMessage)
    ] == [
        (ids[0], "success", {"principal": SESSION.principal}),
        (ids[1], "error", {"principal": SESSION.principal}),
        (ids[2], "error", None),
        (ids[3], "error", None),
    ]
    assert "metric" in str(messages[-3].content)
    assert "unknown" in str(messages[-2].content)


def scripted_model(metric: str = "units") -> FakeMessagesListChatModel:
    return FakeMessagesListChatModel(
        responses=[
            AIMessage(
                "",
                tool_calls=[ToolCall(name="lookup", args={"metric": metric}, id="z")],
            ),
            AIMessage("", response_metadata={"stop_reason": "refusal"}),
        ]
    )


def test_attempt_limit() -> None:
    model = scripted_model()
    bound = Mock(wraps=model)
    agent = build_agent(
        model,
        inputs=inputs(metric_tool([])),
        checkpointer=InMemorySaver(),
        thread_limit=1,
    )
    with patch.object(type(model), "bind_tools", return_value=bound):
        for question in ("Total?", None):
            with pytest.raises(ModelCallLimitExceededError):
                invoke_candidate(agent, question=question, context=SESSION)
        config: RunnableConfig = {"configurable": {"thread_id": SESSION.attempt_id}}
        assert agent.get_state(config).values["messages"][-1].artifact == {
            "principal": SESSION.principal
        }
        state = invoke_candidate(
            agent, question="Fresh?", context=replace(SESSION, attempt_id="new")
        )
    assert bound.invoke.call_count == 2
    assert len(state["messages"]) == 2
    assert state["messages"][-1].response_metadata["stop_reason"] == "refusal"


def test_invalid_context_stops_before_inference() -> None:
    agent = Mock()
    for invalid in (
        replace(SESSION, role="sales"),
        replace(SESSION, arm="S"),
        replace(SESSION, warehouse="snowflake", arm="N"),
        replace(SESSION, warehouse="unknown"),
        replace(SESSION, question_id=""),
        replace(SESSION, purposes=("",)),
        replace(SESSION, attempt_id=" "),
        replace(SESSION, experiment_id=""),
        replace(SESSION, principal=""),
    ):
        with pytest.raises(ValueError):
            invoke_candidate(agent, question="Total?", context=invalid)
    agent.get_state.assert_not_called()
    agent.invoke.assert_not_called()


def test_composed_identity_checked_before_prompt() -> None:
    model = scripted_model()
    bound = Mock(wraps=model)
    calls: list[tuple[str, str, AttemptContext]] = []
    original = inputs(metric_tool(calls))
    with patch.object(type(model), "bind_tools", return_value=bound):
        for mismatch in (
            replace(
                original,
                arm="K",
                system_prompt="Private knowledge",
                knowledge_digest="a" * 64,
            ),
            replace(original, role="MARKET_ACCESS"),
            replace(original, warehouse="snowflake"),
            replace(original, principal="other-person"),
        ):
            agent = build_agent(
                model, inputs=mismatch, checkpointer=InMemorySaver(), thread_limit=3
            )
            with pytest.raises(ValueError, match="identity"):
                invoke_candidate(agent, question="Total?", context=SESSION)
    bound.invoke.assert_not_called()
    assert not calls


@pytest.mark.parametrize("metric", ["units", "other"])
def test_private_content_rejected(metric: str) -> None:
    model = scripted_model(metric)
    bound = Mock(wraps=model)
    agent = build_agent(
        model,
        inputs=inputs(metric_tool([], leak=True)),
        checkpointer=InMemorySaver(),
        thread_limit=2,
    )
    with (
        patch.object(type(model), "bind_tools", return_value=bound),
        pytest.raises(ValidationError),
    ):
        invoke_candidate(agent, question="Total?", context=SESSION)
    assert bound.invoke.call_count == 1


def test_timeout_after_read() -> None:
    model = scripted_model()
    bound = Mock(wraps=model)
    bound.invoke.side_effect = [model.responses[0], TimeoutError("synthetic")]
    agent = build_agent(
        model,
        inputs=inputs(metric_tool([])),
        checkpointer=InMemorySaver(),
        thread_limit=3,
    )
    with (
        patch.object(type(model), "bind_tools", return_value=bound),
        pytest.raises(TimeoutError, match="synthetic"),
    ):
        invoke_candidate(agent, question="Total?", context=SESSION)
    assert bound.invoke.call_count == 2
    visible = bound.invoke.call_args.args[0][-1]
    assert isinstance(visible, ToolMessage)
    assert visible.artifact is None
    assert visible.response_metadata == visible.additional_kwargs == {}
    checkpoint = agent.get_state({"configurable": {"thread_id": SESSION.attempt_id}})
    assert checkpoint.values["messages"][-1].artifact == {
        "principal": SESSION.principal
    }


def test_checkpoint_identity() -> None:
    model = scripted_model()
    bound = Mock(wraps=model)
    bound.invoke.side_effect = [model.responses[0], TimeoutError, AIMessage(ANSWER)]
    calls: list[tuple[str, str, AttemptContext]] = []
    saver = InMemorySaver()

    def rebuild(*, wrong_arm: bool = False) -> CandidateAgent:
        bound_inputs = inputs(metric_tool(calls))
        if wrong_arm:
            bound_inputs = replace(
                bound_inputs,
                arm="K",
                system_prompt="Private knowledge",
                knowledge_digest="a" * 64,
            )
        return build_agent(
            model,
            inputs=bound_inputs,
            checkpointer=saver,
            thread_limit=3,
        )

    agent = rebuild()
    with patch.object(type(model), "bind_tools", return_value=bound):
        with pytest.raises(ValueError, match="missing"):
            invoke_candidate(agent, question=None, context=SESSION)
        with pytest.raises(TimeoutError):
            invoke_candidate(agent, question="Total?", context=SESSION)
        # A valid W context alone cannot resume with another arm's prompt.
        with pytest.raises(ValueError, match="composed arm identity"):
            invoke_candidate(rebuild(wrong_arm=True), question=None, context=SESSION)
        agent = rebuild()
        with pytest.raises(ValueError, match="exists"):
            invoke_candidate(agent, question="Again?", context=SESSION)
        for changed in (
            replace(SESSION, run_id="other"),
            replace(SESSION, role="COMP_ANALYST"),
            replace(SESSION, principal="other"),
            replace(SESSION, purposes=()),
            replace(SESSION, purposes=tuple(reversed(SESSION.purposes))),
            replace(SESSION, arm="K"),
            replace(SESSION, question_id="Q2"),
            replace(SESSION, warehouse="snowflake"),
            replace(SESSION, experiment_id="other"),
        ):
            with pytest.raises(ValueError, match="identity"):
                invoke_candidate(agent, question=None, context=changed)
        assert bound.invoke.call_count == 2
        state = invoke_candidate(agent, question=None, context=SESSION)
        assert state["messages"][-1].content == ANSWER
        with pytest.raises(ValueError, match="completed"):
            invoke_candidate(agent, question=None, context=SESSION)
        with pytest.raises(ValueError, match="exists"):
            invoke_candidate(agent, question="Again?", context=SESSION)
    assert bound.invoke.call_count == 3
    assert calls == [("z", "units", SESSION)]
