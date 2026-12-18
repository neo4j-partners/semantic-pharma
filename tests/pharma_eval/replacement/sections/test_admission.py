"""Load signals that arrive after admission but before dispatch."""

from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import Mock, patch

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolCall
from langgraph.checkpoint.sqlite import SqliteSaver
from tests.pharma_eval.replacement.attempts.test_recovery import CTX, USAGE
from tests.pharma_eval.replacement.attempts.test_recovery import tracking as tracking
from tests.pharma_eval.replacement.sections.test_section import (
    RULES,
    plan,
    result,
    saved,
)

from pharma_eval import benchmark
from pharma_eval.arms import ArmInputs
from pharma_eval.benchmark import (
    Dispatch,
    Receipt,
    SectionReport,
    create_attempt_store,
    run_attempt,
    run_section,
)
from pharma_eval.graph import build_agent
from pharma_eval.tools.warehouse import make_run_sql
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlTimeoutError
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role


@pytest.mark.parametrize("signal", ["sql_timeout", "rate_limit"])
def test_load_during_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, signal: str
) -> None:
    manifest = plan(2, ("W", "K"))
    first, next_arm, delayed, last = (s.run_id for s in manifest.phase.schedule())
    started: list[str] = []
    release = Event()
    first_wave = Barrier(2, timeout=10)
    path = tmp_path / "section.db"
    finish = benchmark._Section.finish

    def execute(job: Dispatch) -> Receipt:
        run = job.scenario.run_id
        started.append(run)
        if run in (first, delayed):
            first_wave.wait()
        if run != delayed:
            return result(job, cost=100)
        assert release.wait(timeout=10)
        return result(job, "infra_error", 200).model_copy(
            update={
                "sql_timeouts": int(signal == "sql_timeout"),
                "rate_limited": signal == "rate_limit",
            }
        )

    def after_admission(
        section: benchmark._Section, state: benchmark._State
    ) -> benchmark._State:
        report = SectionReport.model_validate_json(state["report"])
        if next_arm in report.active and not release.is_set():
            # The next arm has a durable identity but has not been submitted.
            assert saved(path).active == report.active
            release.set()
            section.flights[delayed].result(timeout=10)
        return finish(section, state)

    monkeypatch.setattr(benchmark._Section, "finish", after_admission)
    paused = run_section(path, manifest, "d1", RULES, execute, workers=2)
    assert release.is_set()
    assert set(started) == {first, delayed}
    assert paused.stop == signal and paused.billed_micros == 300
    assert not paused.active and saved(path) == paused
    assert not paused.attempts[next_arm] and not paused.attempts[last]
    resumed = run_section(path, manifest, "d1", RULES, result, workers=1, resume=True)
    assert resumed.stop is None
    assert [row.run_id for row in resumed.finished[2:]] == [next_arm, delayed, last]


def test_stop_between_submissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = plan(3)
    path = tmp_path / "section.db"
    started: list[str] = []
    finish = benchmark._Section.finish

    def execute(job: Dispatch) -> Receipt:
        started.append(job.scenario.run_id)
        return result(job, "infra_error", 100).model_copy(update={"rate_limited": True})

    def immediate(
        section: benchmark._Section, state: benchmark._State
    ) -> benchmark._State:
        submit = section.executor.submit

        def complete(fn: Callable[..., object], *args: object) -> Future[object]:
            # A fast worker finishes before submit returns to the scheduler.
            future = submit(fn, *args)
            future.result(timeout=10)
            return future

        with patch.object(section.executor, "submit", side_effect=complete):
            return finish(section, state)

    monkeypatch.setattr(benchmark._Section, "finish", immediate)
    stopped = run_section(path, manifest, "d1", RULES, execute)
    assert started == [stopped.planned[0]]
    assert not stopped.active and stopped.stop == "rate_limit"
    assert stopped.billed_micros == 100


def test_contradictory_answer_requires_reconciliation(tmp_path: Path) -> None:
    path = tmp_path / "section.db"
    manifest = plan()

    def inconsistent(job: Dispatch) -> Receipt:
        return result(job).model_copy(update={"sql_timeouts": 1})

    report = run_section(path, manifest, "d1", RULES, inconsistent)
    assert report.stop == "reconcile"
    with pytest.raises(ValueError, match="reconciliation"):
        run_section(path, manifest, "d1", RULES, result, workers=1, resume=True)


@pytest.mark.parametrize("workers", [1, 2, 3])
def test_sql_timeout_ends_parallel_attempt(tmp_path: Path, workers: int) -> None:
    backend = Mock(platform=Platform.DATABRICKS, layer_reader=False)
    backend.execute.side_effect = SqlTimeoutError("private", statement_id="stmt1")
    sql = make_run_sql(backend, Principal(Role.FIELD_SALES, CTX.principal))
    inputs = ArmInputs("SQL", (sql,), None, "W", CTX.warehouse, CTX.role, CTX.principal)
    call = ToolCall(name="run_sql", args={"sql": "SELECT 1"}, id="timeout")
    model = FakeMessagesListChatModel(
        responses=[
            AIMessage("", tool_calls=[call], usage_metadata=USAGE),
            AIMessage("No result.", usage_metadata=USAGE),
        ]
    )
    create_attempt_store(tmp_path / "attempt.db", experiment_id=CTX.experiment_id)
    with (
        SqliteSaver.from_conn_string(str(tmp_path / "attempt.db")) as saver,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(model, inputs=inputs, checkpointer=saver, thread_limit=2)
        attempt = run_attempt(agent, question="Count?", context=CTX, workers=workers)
    backend.execute.assert_called_once()
    assert attempt.status == ("infra_error" if workers > 1 else "answered")
    assert attempt.answer == (None if workers > 1 else "No result.")
    assert len(attempt.usage) == (1 if workers > 1 else 2)
    (artifact,) = attempt.artifacts
    (statement,) = artifact["statements"]
    assert statement["error"] == "SqlTimeoutError"
    assert statement["statement_id"] == "stmt1"
