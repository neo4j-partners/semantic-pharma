"""Synthetic reads and durable recovery without model or warehouse access."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import mlflow
import pytest
from langchain.tools import ToolRuntime, tool
from langchain_core.exceptions import ContextOverflowError
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolCall, ToolMessage
from langchain_core.messages.ai import UsageMetadata
from langgraph.checkpoint.sqlite import SqliteSaver

from pharma_eval.arms import ArmInputs
from pharma_eval.benchmark import create_attempt_store, run_attempt
from pharma_eval.evaluation.audit import audit_attempt
from pharma_eval.evaluation.replay import check_calls
from pharma_eval.graph import CandidateAgent, build_agent
from pharma_eval.tool_context import (
    AttemptContext,
    AttemptResult,
    ToolInfraError,
    new_evidence,
)
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

CTX = AttemptContext(
    "run",
    "FIELD_SALES",
    ("analysis",),
    "databricks",
    "example",
    "first",
    "W",
    "Q1",
    "revision",
)
USAGE = UsageMetadata(input_tokens=4, output_tokens=1, total_tokens=5)


@pytest.fixture(autouse=True)
def tracking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    eid = mlflow.create_experiment(
        "example", artifact_location=(tmp_path / "artifacts").as_uri()
    )
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", eid)
    try:
        yield
    finally:
        reset()


@pytest.fixture
def checkpoint_db(tmp_path: Path) -> str:
    path = tmp_path / "checkpoints.db"
    return str(create_attempt_store(path, experiment_id=CTX.experiment_id))


def inputs(calls: list[str]) -> ArmInputs:
    @tool
    def lookup(runtime: ToolRuntime[AttemptContext]) -> ToolMessage:
        """Read a synthetic total."""
        uid = runtime.tool_call_id
        assert uid
        calls.append(uid)
        evidence = new_evidence(
            runtime.context,
            uid,
            arm="W",
            platform=Platform.DATABRICKS,
            principal=Principal(Role.FIELD_SALES, "example"),
        )
        evidence["statements"].append(
            {
                "sql": "SELECT 42",
                "statement_id": None if uid == "unknown" else f"read-{len(calls)}",
                "started_at": evidence["started_at"],
                "status": "success",
            }
        )
        if uid == "failed":
            raise ToolInfraError(evidence)
        return ToolMessage(
            content='{"result":42,"meta":{"sql":[],"truncated":false}}',
            tool_call_id=uid,
            artifact=evidence,
        )

    return ArmInputs(
        "Lookup", (lookup,), None, "W", "databricks", "FIELD_SALES", "example"
    )


def request(*ids: str) -> AIMessage:
    return AIMessage(
        "",
        tool_calls=[ToolCall(name="lookup", args={}, id=i) for i in ids],
        usage_metadata=USAGE,
    )


def assert_mixed_turn(
    agent: CandidateAgent, first: AttemptResult, calls: list[str]
) -> None:
    state = agent.get_state({"configurable": {"thread_id": CTX.attempt_id}})
    outputs = [m for m in state.values["messages"] if isinstance(m, ToolMessage)]
    audit = audit_attempt(
        CTX, first.artifacts, expected_call_ids=calls, messages=outputs
    )
    (first_output,) = outputs
    assert first_output.tool_call_id == "z"
    assert first_output.artifact == first.artifacts[0]
    assert first_output.content == '{"result":42,"meta":{"sql":[],"truncated":false}}'
    assert audit.missing == ("failed",)
    assert first.artifacts[-1]["status"] == "failed"


@pytest.mark.parametrize("mode", ["timeout", "tool", "restart"])
def test_recovery(checkpoint_db: str, mode: str) -> None:
    calls: list[str] = []
    model = FakeMessagesListChatModel(
        responses=[
            request("z", "failed" if mode == "tool" else "a"),
            AIMessage("42", usage_metadata=USAGE),
        ]
    )
    original = model._generate
    with (
        SqliteSaver.from_conn_string(checkpoint_db) as store,
        patch.object(type(model), "bind_tools", return_value=model),
        patch.object(
            type(model),
            "_generate",
            side_effect=[original([]), TimeoutError("driver-private-marker")]
            if mode == "timeout"
            else original,
        ),
    ):
        agent = build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )
        first = run_attempt(
            agent,
            question="Total?",
            context=CTX,
            pause="after_tools" if mode == "restart" else None,
        )
        assert first.status == ("interrupted" if mode == "restart" else "infra_error")
        assert [a["tool_call_id"] for a in first.artifacts] == calls
        assert len(calls) == 2
        assert first.artifacts[0]["statements"][0]["statement_id"] == "read-1"
        assert first.usage == ((USAGE, None) if mode == "timeout" else (USAGE,))
        saved = mlflow.get_trace(first.trace_id)
        assert saved is not None
        assert saved.info.token_usage == USAGE
        assert saved.info.state == ("OK" if mode == "restart" else "ERROR")
        assert saved.info.tags["manifest"] == CTX.experiment_id
        assert saved.search_spans(name="model")[0].outputs["tool_call_ids"] == calls
        assert saved.data.spans[0].outputs["artifacts"] == list(first.artifacts)
        assert "driver-private-marker" not in saved.to_json()
        if mode == "tool":
            assert_mixed_turn(agent, first, calls)
        with pytest.raises(ValueError):
            run_attempt(agent, question=None, context=CTX)

    retry = replace(CTX, attempt_id="retry")
    with (
        SqliteSaver.from_conn_string(checkpoint_db) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )
        with pytest.raises(ValueError):
            run_attempt(
                agent,
                question=None,
                context=replace(CTX, experiment_id="other"),
                resume_from=first.trace_id,
            )
        if mode == "restart":
            last = run_attempt(
                agent, question=None, context=CTX, resume_from=first.trace_id
            )
            assert last.previous_trace_id == first.trace_id
            assert last.attempt_id == first.attempt_id
        else:
            with pytest.raises(ValueError):
                run_attempt(
                    agent, question=None, context=CTX, resume_from=first.trace_id
                )
            last = run_attempt(agent, question="Total?", context=retry)
            assert last.attempt_id != first.attempt_id
        assert last.status == "answered" and last.answer == "42"
        assert last.usage == (USAGE,)
        assert not last.artifacts
        assert first.trace_id != last.trace_id
        with pytest.raises(ValueError):
            run_attempt(agent, question=None, context=CTX, resume_from=first.trace_id)
        with pytest.raises(ValueError):
            run_attempt(
                agent, question="Total?", context=CTX if mode == "restart" else retry
            )
        assert len(calls) == 2


def boundary_reply(mode: str) -> AIMessage:
    reply = AIMessage("42", usage_metadata=USAGE)
    if mode == "unknown":
        reply = request("unknown")
    elif mode == "missing_usage":
        reply = request("once")
        reply.usage_metadata = None
    elif mode == "turn_limit":
        reply = request("once")
    elif mode == "refusal":
        reply.response_metadata = {"stop_reason": "refusal"}
    elif mode == "cutoff":
        reply.response_metadata = {"finish_reason": "length"}
    elif mode == "empty":
        reply.content = " "
    return reply


@pytest.mark.parametrize(
    "mode",
    [
        "before",
        "unknown",
        "missing_usage",
        "claimed",
        "turn_limit",
        "refusal",
        "cutoff",
        "empty",
    ],
)
def test_boundaries(checkpoint_db: str, mode: str) -> None:
    calls: list[str] = []
    reply = boundary_reply(mode)
    model = FakeMessagesListChatModel(responses=[reply, AIMessage("again")])
    with (
        SqliteSaver.from_conn_string(checkpoint_db) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=1
        )
        pause = mode in {"before", "claimed"}
        first = run_attempt(
            agent,
            question="Total?",
            context=CTX,
            pause="before_model"
            if pause
            else "after_tools"
            if mode in {"missing_usage", "unknown"}
            else None,
        )
        if pause:
            assert first.status == "interrupted" and not first.usage and model.i == 0
        if mode == "before":
            changed = build_agent(
                model,
                inputs=replace(inputs(calls), system_prompt="changed"),
                checkpointer=store,
                thread_limit=1,
            )
            with pytest.raises(ValueError, match="identity"):
                run_attempt(
                    changed, question=None, context=CTX, resume_from=first.trace_id
                )
            result = run_attempt(
                agent, question=None, context=CTX, resume_from=first.trace_id
            )
            assert result.answer == "42" and model.i == 1
        elif mode in {"missing_usage", "claimed", "unknown"}:
            if mode == "claimed":
                mlflow.MlflowClient().set_trace_tag(
                    first.trace_id, "continued_by", "crashed"
                )
            elif mode == "missing_usage":
                assert first.usage == (None,) and calls == ["once"]
            with pytest.raises(ValueError, match="reconciliation"):
                run_attempt(
                    agent, question=None, context=CTX, resume_from=first.trace_id
                )
            assert model.i == int(mode != "claimed")
        else:
            assert first.status == mode and first.answer is None
            assert model.i == 1


def test_overflow(checkpoint_db: str) -> None:
    model = FakeMessagesListChatModel(responses=[])
    with (
        SqliteSaver.from_conn_string(checkpoint_db) as store,
        patch.object(type(model), "bind_tools", return_value=model),
        patch.object(
            type(model), "_generate", side_effect=ContextOverflowError("overflow")
        ),
    ):
        agent = build_agent(
            model, inputs=inputs([]), checkpointer=store, thread_limit=1
        )
        result = run_attempt(agent, question="Total?", context=CTX)
        assert result.status == "context_overflow" and result.answer is None
        assert result.usage == (None,)


def test_trace_chain(checkpoint_db: str) -> None:
    calls: list[str] = []
    model = FakeMessagesListChatModel(
        responses=[request("once"), AIMessage("42", usage_metadata=USAGE)]
    )
    with (
        SqliteSaver.from_conn_string(checkpoint_db) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )
        before = run_attempt(
            agent, question="Total?", context=CTX, pause="before_model"
        )
        after = run_attempt(
            agent,
            question=None,
            context=CTX,
            resume_from=before.trace_id,
            pause="after_tools",
        )
        assert after.status == "interrupted" and after.usage == (USAGE,)
        assert after.previous_trace_id == before.trace_id
        assert after.checkpoint_id != before.checkpoint_id
        with pytest.raises(ValueError):
            run_attempt(agent, question=None, context=CTX, resume_from=before.trace_id)
        assert calls == ["once"] and model.i == 1
        final = run_attempt(
            agent, question=None, context=CTX, resume_from=after.trace_id
        )
        assert final.answer == "42" and final.previous_trace_id == after.trace_id
        assert final.usage == (USAGE,) and not final.artifacts
        assert calls == ["once"]


@pytest.mark.parametrize("with_call", [False, True])
@pytest.mark.parametrize(
    ("reason", "status"),
    [
        ("max_tokens", "cutoff"),
        ("length", "cutoff"),
        ("refusal", "refusal"),
        ("content_filter", "refusal"),
        ("pause_turn", "cutoff"),
        ("model_context_window_exceeded", "context_overflow"),
    ],
)
def test_terminal(
    checkpoint_db: str, reason: str, status: str, with_call: bool
) -> None:
    calls: list[str] = []
    reply = request("never") if with_call else AIMessage("", usage_metadata=USAGE)
    reply.content = "Partial answer"
    key = "finish_reason" if reason in {"length", "content_filter"} else "stop_reason"
    reply.response_metadata = {key: reason}
    model = FakeMessagesListChatModel(responses=[reply, AIMessage("again")])
    with (
        SqliteSaver.from_conn_string(checkpoint_db) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )
        result = run_attempt(agent, question="Total?", context=CTX)
        assert calls == [] and not result.artifacts
        assert model.i == 1 and result.usage == (USAGE,)
        assert result.status == status and result.answer is None
        state = agent.get_state({"configurable": {"thread_id": CTX.attempt_id}})
        assert (
            not state.next
            and state.values["messages"][-1].response_metadata[key] == reason
        )
        trace = mlflow.get_trace(result.trace_id)
        assert trace is not None and trace.info.token_usage == USAGE
        (turn,) = trace.search_spans(name="model")
        assert turn.outputs["stop_reason"] == reason
        assert turn.outputs["tool_call_ids"] == (["never"] if with_call else [])
        check_calls(trace, result, CTX.run_id)


@pytest.mark.parametrize(
    ("reason", "status"),
    [
        ("refusal", "refusal"),
        ("incomplete", "cutoff"),
        ("max_output_tokens", "cutoff"),
        ("content_filter", "refusal"),
        ("model_context_window_exceeded", "context_overflow"),
    ],
)
def test_terminal_content_before_tool(
    checkpoint_db: str, reason: str, status: str
) -> None:
    calls: list[str] = []
    reply = request("never")
    reply.content = [{"type": "text", "text": "42"}]
    if reason == "refusal":
        reply.content.append({"type": "refusal", "refusal": "withheld"})
    else:
        reply.response_metadata = {"status": "incomplete"}
        if reason != "incomplete":
            reply.response_metadata["incomplete_details"] = {"reason": reason}
    model = FakeMessagesListChatModel(responses=[reply, AIMessage("again")])
    with (
        SqliteSaver.from_conn_string(checkpoint_db) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )
        result = run_attempt(agent, question="Total?", context=CTX)
        state = agent.get_state({"configurable": {"thread_id": CTX.attempt_id}})
        assert (
            not state.next
            and state.values["messages"][-1].tool_calls == reply.tool_calls
        )
    assert not calls and not result.artifacts
    assert result.status == status and result.answer is None
    assert model.i == 1 and result.usage == (USAGE,)
    trace = mlflow.get_trace(result.trace_id)
    assert trace is not None
    (turn,) = trace.search_spans(name="model")
    assert turn.outputs["stop_reason"] == reason
    assert turn.outputs["tool_call_ids"] == ["never"]
    check_calls(trace, result, CTX.run_id)
    with pytest.raises(ValueError, match="call"):
        check_calls(trace, replace(result, status="answered"), CTX.run_id)
