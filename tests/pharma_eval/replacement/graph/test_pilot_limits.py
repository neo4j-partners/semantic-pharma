"""The public pilot may request one tool only, across the entire attempt."""

import hashlib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import mlflow
import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse, wrap_model_call
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from tests.pharma_eval.replacement.attempts.test_recovery import (
    CTX,
    USAGE,
    inputs,
    request,
)
from tests.pharma_eval.replacement.attempts.test_recovery import tracking as tracking

from pharma_eval.benchmark import create_attempt_store, run_attempt
from pharma_eval.evaluation.replay import check_calls
from pharma_eval.graph import build_agent, invoke_candidate
from pharma_eval.tool_context import AttemptContext, AttemptResult

POLICY_DIGEST = hashlib.sha256(b"inspect-public:v1").hexdigest()


@pytest.mark.parametrize(
    ("enabled", "digest"),
    [
        (False, POLICY_DIGEST),
        (True, None),
        (True, ""),
        (True, "a" * 63),
        (True, "g" * 64),
        (True, POLICY_DIGEST.upper()),
        (True, POLICY_DIGEST + "\n"),
    ],
)
def test_middleware_requires_paired_digest(
    tmp_path: Path, enabled: bool, digest: str | None
) -> None:
    @wrap_model_call
    def forward(
        req: ModelRequest[AttemptContext],
        handler: Callable[[ModelRequest[AttemptContext]], ModelResponse],
    ) -> ModelResponse:
        return handler(req)

    with (
        SqliteSaver.from_conn_string(str(tmp_path / "attempt.db")) as store,
        pytest.raises(ValueError, match="middleware_digest"),
    ):
        build_agent(
            FakeMessagesListChatModel(responses=[AIMessage("unused")]),
            inputs=inputs([]),
            checkpointer=store,
            thread_limit=2,
            model_middleware=forward if enabled else None,
            middleware_digest=digest,
        )


def _unscorable(result: AttemptResult, suppressed: list[str]) -> None:
    assert result.status == "failed" and result.answer is None
    trace = mlflow.get_trace(result.trace_id)
    assert trace and trace.info.state == "ERROR" and not trace.info.assessments
    assert trace.search_spans(name="model")[-1].outputs["tool_call_ids"] == suppressed
    with pytest.raises(ValueError, match="tool call evidence"):
        check_calls(trace, result, CTX.run_id)


@pytest.mark.parametrize("multi", [True, False])
def test_excess_stops_whole_turn_before_execution(tmp_path: Path, multi: bool) -> None:
    calls: list[str] = []
    extra = ["one", "two"] if multi else ["two"]
    prohibited = request(*extra)
    prohibited.content = "Use this fabricated answer."
    turns = [prohibited] if multi else [request("one"), prohibited]
    model = FakeMessagesListChatModel(
        responses=[*turns, AIMessage("Unexpected extra turn", usage_metadata=USAGE)]
    )
    create_attempt_store(tmp_path / "attempt.db", experiment_id=CTX.experiment_id)
    with (
        SqliteSaver.from_conn_string(str(tmp_path / "attempt.db")) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model,
            inputs=inputs(calls),
            checkpointer=store,
            thread_limit=2,
            single_tool=True,
        )
        result = run_attempt(agent, question="Total?", context=CTX)
        _unscorable(result, extra)
        assert model.i == len(turns) and result.usage == (USAGE,) * len(turns)
        assert calls == ([] if multi else ["one"])
        assert [a["tool_call_id"] for a in result.artifacts] == calls
        state = agent.get_state({"configurable": {"thread_id": CTX.attempt_id}})
        messages = state.values["messages"]
        assert [m.tool_call_id for m in messages if isinstance(m, ToolMessage)] == calls
        assert messages[-1].content == prohibited.content
        with pytest.raises(ValueError):
            run_attempt(agent, question=None, context=CTX, resume_from=result.trace_id)
        assert model.i == len(turns)


@pytest.mark.parametrize("second_request", [True, False])
def test_one_tool_is_persistent_across_restart(
    tmp_path: Path, second_request: bool
) -> None:
    calls: list[str] = []
    db = str(
        create_attempt_store(tmp_path / "attempt.db", experiment_id=CTX.experiment_id)
    )
    initial = FakeMessagesListChatModel(responses=[request("one"), AIMessage("again")])
    with (
        SqliteSaver.from_conn_string(db) as store,
        patch.object(type(initial), "bind_tools", return_value=initial),
    ):
        first = build_agent(
            initial,
            inputs=inputs(calls),
            checkpointer=store,
            thread_limit=2,
            single_tool=True,
        )
        paused = run_attempt(first, question="Total?", context=CTX, pause="after_tools")
        assert paused.status == "interrupted" and calls == ["one"] and initial.i == 1
    reply = request("two") if second_request else AIMessage("42", usage_metadata=USAGE)
    fresh = FakeMessagesListChatModel(responses=[reply, AIMessage("again")])
    with (
        SqliteSaver.from_conn_string(db) as store,
        patch.object(type(fresh), "bind_tools", return_value=fresh),
    ):
        unrestricted = build_agent(
            fresh, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )
        with pytest.raises(ValueError, match="identity mismatch"):
            run_attempt(
                unrestricted, question=None, context=CTX, resume_from=paused.trace_id
            )
        assert fresh.i == 0 and calls == ["one"]
        agent = build_agent(
            fresh,
            inputs=inputs(calls),
            checkpointer=store,
            thread_limit=2,
            single_tool=True,
        )
        result = run_attempt(
            agent, question=None, context=CTX, resume_from=paused.trace_id
        )
        assert fresh.i == 1 and calls == ["one"] and not result.artifacts
        assert result.previous_trace_id == paused.trace_id
        if second_request:
            _unscorable(result, ["two"])
        else:
            assert result.status == "answered" and result.answer == "42"
            trace = mlflow.get_trace(result.trace_id)
            assert trace
            check_calls(trace, result, CTX.run_id)


def test_default_allows_multiple_requests(tmp_path: Path) -> None:
    calls: list[str] = []
    model = FakeMessagesListChatModel(
        responses=[request("one", "two"), AIMessage("42", usage_metadata=USAGE)]
    )
    create_attempt_store(tmp_path / "attempt.db", experiment_id=CTX.experiment_id)
    with (
        SqliteSaver.from_conn_string(str(tmp_path / "attempt.db")) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )
        result = run_attempt(agent, question="Total?", context=CTX)
        assert result.answer == "42" and calls == ["one", "two"]


def test_model_middleware_receives_only_authorized_public_messages(
    tmp_path: Path,
) -> None:
    calls: list[str] = []
    observed: list[str] = []

    @wrap_model_call
    def inspect_public(
        req: ModelRequest[AttemptContext],
        handler: Callable[[ModelRequest[AttemptContext]], ModelResponse],
    ) -> ModelResponse:
        """Inspect exactly what an admitted model call would receive."""
        observed.append(req.runtime.context.attempt_id)
        assert all(not m.artifact for m in req.messages if isinstance(m, ToolMessage))
        return handler(req)

    model = FakeMessagesListChatModel(
        responses=[request("one"), request("two"), AIMessage("again")]
    )
    create_attempt_store(tmp_path / "attempt.db", experiment_id=CTX.experiment_id)
    with (
        SqliteSaver.from_conn_string(str(tmp_path / "attempt.db")) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(
            model,
            inputs=inputs(calls),
            checkpointer=store,
            thread_limit=4,
            single_tool=True,
            model_middleware=inspect_public,
            middleware_digest=POLICY_DIGEST,
        ).with_config(tags=["synthetic"])
        with pytest.raises(ValueError, match="identity"):
            invoke_candidate(
                agent,
                question="Total?",
                context=replace(CTX, principal="other", attempt_id="bad"),
            )
        assert not observed and not calls and model.i == 0
        paused = run_attempt(agent, question="Total?", context=CTX, pause="after_tools")
        assert observed == [CTX.attempt_id] and calls == ["one"]
        changed_policy = build_agent(
            model,
            inputs=inputs(calls),
            checkpointer=store,
            thread_limit=4,
            single_tool=True,
            model_middleware=inspect_public,
            middleware_digest=hashlib.sha256(b"inspect-public:v2").hexdigest(),
        ).with_config(tags=["synthetic"])
        with pytest.raises(ValueError, match="identity mismatch"):
            run_attempt(
                changed_policy, question=None, context=CTX, resume_from=paused.trace_id
            )
        assert observed == [CTX.attempt_id] and calls == ["one"] and model.i == 1
        without_observer = build_agent(
            model,
            inputs=inputs(calls),
            checkpointer=store,
            thread_limit=4,
            single_tool=True,
        ).with_config(tags=["synthetic"])
        with pytest.raises(ValueError, match="identity mismatch"):
            run_attempt(
                without_observer,
                question=None,
                context=CTX,
                resume_from=paused.trace_id,
            )
        result = run_attempt(
            agent, question=None, context=CTX, resume_from=paused.trace_id
        )
        _unscorable(result, ["two"])
    assert observed == [CTX.attempt_id, CTX.attempt_id] and calls == ["one"]
    assert model.i == 2
