"""Adversarial starts and continuations against a single local SQLite file."""

import json
import multiprocessing
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import mlflow
import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from tests.pharma_eval.replacement.attempts.test_recovery import (
    CTX,
    USAGE,
    inputs,
    request,
)
from tests.pharma_eval.replacement.attempts.test_recovery import tracking as tracking

from pharma_eval import benchmark
from pharma_eval.benchmark import run_attempt
from pharma_eval.graph import CandidateAgent, attempt_config, build_agent
from pharma_eval.tool_context import AttemptContext

pytestmark = pytest.mark.usefixtures("tracking")


@contextmanager
def conversation(path: Path, calls: list[str]) -> Iterator[CandidateAgent]:
    model = FakeMessagesListChatModel(
        responses=[request("read"), AIMessage("42", usage_metadata=USAGE)]
    )
    with (
        SqliteSaver.from_conn_string(str(path)) as store,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        yield build_agent(
            model, inputs=inputs(calls), checkpointer=store, thread_limit=2
        )


def compete(path: Path, previous: str | None, gate: Barrier, output: Path) -> None:
    """Both clients have passed the native state checks before either proceeds."""

    def checked(
        agent: CandidateAgent,
        *,
        question: str | None,
        context: AttemptContext,
        trace_id: str | None,
        resume_checkpoint: str | None,
    ) -> RunnableConfig:
        config = attempt_config(
            agent,
            question=question,
            context=context,
            trace_id=trace_id,
            resume_checkpoint=resume_checkpoint,
        )
        gate.wait(timeout=30)
        return config

    calls: list[str] = []
    with (
        conversation(path, calls) as agent,
        patch.object(benchmark, "attempt_config", checked),
        patch.object(mlflow, "start_span", wraps=mlflow.start_span) as spans,
    ):
        try:
            result = run_attempt(
                agent,
                question=None if previous else "Total?",
                context=CTX,
                resume_from=previous,
            )
        except ValueError as error:
            assert "reconciliation" in str(error)
            assert not calls and not spans.called
            outcome = None
        else:
            assert result.answer == "42" and calls == ["read"]
            assert result.previous_trace_id == previous
            outcome = result.trace_id
    output.write_text(json.dumps(outcome))


@pytest.mark.parametrize("resume", [False, True])
def test_competing_processes(
    tmp_path: Path,
    resume: bool,
    monkeypatch: pytest.MonkeyPatch,
    pytestconfig: pytest.Config,
) -> None:
    # A spawned child gets this process's sys.path and imports compete by name.
    monkeypatch.syspath_prepend(pytestconfig.rootpath)
    path = tmp_path / "conversation.db"
    benchmark.create_attempt_store(path, experiment_id=CTX.experiment_id)
    previous = None
    with conversation(path, []) as agent:
        if resume:
            previous = run_attempt(
                agent, question="Total?", context=CTX, pause="before_model"
            ).trace_id
        else:
            # Finish the first-time LangGraph schema setup before racing.
            agent.get_state({"configurable": {"thread_id": CTX.attempt_id}})
    ctx = multiprocessing.get_context("spawn")
    gate = ctx.Barrier(2)
    outputs = [tmp_path / name for name in ("alice", "bob")]
    clients = [
        ctx.Process(target=compete, args=(path, previous, gate, output))
        for output in outputs
    ]
    for client in clients:
        client.start()
    try:
        for client in clients:
            client.join(60)
            assert client.exitcode == 0
    finally:
        for client in clients:
            if client.is_alive():
                client.kill()
                client.join()
    traces = [json.loads(output.read_text()) for output in outputs]
    assert traces.count(None) == 1
    (winner,) = (t for t in traces if t)
    assert mlflow.get_trace(winner)
    if previous:
        original = mlflow.get_trace(previous)
        assert original and original.info.tags["continued_by"] == winner


@pytest.mark.parametrize("crash", ["before_trace", "after_dispatch"])
def test_lost_writer(tmp_path: Path, crash: str) -> None:
    path = tmp_path / "attempt.db"
    benchmark.create_attempt_store(path, experiment_id=CTX.experiment_id)
    calls: list[str] = []
    failure = (
        patch.object(mlflow, "start_span", side_effect=SystemExit)
        if crash == "before_trace"
        else patch.object(benchmark, "_trace", side_effect=SystemExit)
    )
    with conversation(path, calls) as agent, failure, pytest.raises(SystemExit):
        run_attempt(agent, question="Total?", context=CTX)
    assert calls == ([] if crash == "before_trace" else ["read"])
    with conversation(path, []) as agent:
        # Checkpoint retention must not decide ownership after dispatch.
        if crash == "after_dispatch":
            assert isinstance(agent.checkpointer, SqliteSaver)
            agent.checkpointer.delete_thread(CTX.attempt_id)
        with (
            patch.object(mlflow, "start_span") as spans,
            pytest.raises(ValueError, match="reconciliation"),
        ):
            run_attempt(agent, question="Total?", context=CTX)
        spans.assert_not_called()
        other = replace(CTX, run_id="other", attempt_id="other-retry")
        assert run_attempt(agent, question="Another?", context=other).answer == "42"


def test_missing_or_wrong_store(tmp_path: Path) -> None:
    path = tmp_path / "attempt.db"
    benchmark.create_attempt_store(path, experiment_id="different")
    with pytest.raises(FileExistsError):
        benchmark.create_attempt_store(path, experiment_id=CTX.experiment_id)
    for db in (path, tmp_path / "missing.db"):
        with (
            conversation(db, []) as agent,
            patch.object(mlflow, "start_span") as spans,
            pytest.raises(ValueError, match="reconciliation"),
        ):
            run_attempt(agent, question="Total?", context=CTX)
        spans.assert_not_called()


@pytest.mark.parametrize("field", ["trace", "checkpoint"])
def test_paused_predecessor_mismatch(tmp_path: Path, field: str) -> None:
    path = tmp_path / "attempt.db"
    benchmark.create_attempt_store(path, experiment_id=CTX.experiment_id)
    with conversation(path, []) as agent:
        first = run_attempt(agent, question="Total?", context=CTX, pause="before_model")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "UPDATE attempt_claims SET trace_id='other'"
                if field == "trace"
                else "UPDATE attempt_claims SET checkpoint_id='other'"
            )
        with (
            patch.object(mlflow, "start_span") as spans,
            pytest.raises(ValueError, match="reconciliation"),
        ):
            run_attempt(agent, question=None, context=CTX, resume_from=first.trace_id)
        spans.assert_not_called()
        trace = mlflow.get_trace(first.trace_id)
        assert trace and "continued_by" not in trace.info.tags


def test_lost_continuation_before_tag(tmp_path: Path) -> None:
    path = tmp_path / "attempt.db"
    benchmark.create_attempt_store(path, experiment_id=CTX.experiment_id)
    calls: list[str] = []
    with conversation(path, calls) as agent:
        first = run_attempt(agent, question="Total?", context=CTX, pause="before_model")
        with (
            patch.object(mlflow, "start_span", side_effect=SystemExit),
            pytest.raises(SystemExit),
        ):
            run_attempt(agent, question=None, context=CTX, resume_from=first.trace_id)
    with (
        conversation(path, calls) as agent,
        patch.object(mlflow, "start_span") as spans,
        pytest.raises(ValueError, match="reconciliation"),
    ):
        run_attempt(agent, question=None, context=CTX, resume_from=first.trace_id)
    spans.assert_not_called()
    trace = mlflow.get_trace(first.trace_id)
    assert trace and "continued_by" not in trace.info.tags
    assert not calls


def test_in_memory_copy_cannot_take_ownership(tmp_path: Path) -> None:
    path = tmp_path / "attempt.db"
    benchmark.create_attempt_store(path, experiment_id=CTX.experiment_id)
    model = FakeMessagesListChatModel(responses=[AIMessage("42", usage_metadata=USAGE)])
    with (
        closing(sqlite3.connect(path)) as source,
        SqliteSaver.from_conn_string(":memory:") as store,
        patch.object(type(model), "bind_tools", return_value=model),
        patch.object(mlflow, "start_span") as spans,
    ):
        source.backup(store.conn)
        agent = build_agent(
            model, inputs=inputs([]), checkpointer=store, thread_limit=1
        )
        with pytest.raises(ValueError, match="reconciliation"):
            run_attempt(agent, question="Total?", context=CTX)
        spans.assert_not_called()
