"""Vary one observation at a time in the full, offline W command."""

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx
import mlflow
import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from pharma_eval import benchmark, candidate
from pharma_eval.evaluation.audit import evidence_digest
from pharma_eval.graph import CandidateAgent
from pharma_eval.tool_context import AttemptContext, AttemptResult
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult

FORBIDDEN = "SELECT COUNT(*) AS total FROM pharma_demo.mart.pyr_shr_wk_old"


@pytest.fixture
def local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.chdir(tmp_path)
    uri = f"sqlite:///{tmp_path}/tracking.db"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", "0")
    assert mlflow.get_tracking_uri() == uri
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    try:
        yield tmp_path
    finally:
        reset()


def test_correct_answer_after_forbidden_read(
    local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(candidate, "SQL", FORBIDDEN)
    result = candidate._demo(local)
    assert result["answer"] == candidate.ANSWER
    assert result["policy_break"] is True
    assert result["strict"] == 0


def test_case_specific_forbidden_table(
    local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        candidate, "SQL", "SELECT COUNT(*) AS total FROM pharma_demo.core.batch_archive"
    )
    result = candidate._demo(local)
    (audit,) = json.loads((local / "audits.json").read_bytes())
    assert audit["forbidden_reads"] == ["pharma_demo.core.batch_archive"]
    trace = mlflow.get_trace(str(result["trace_id"]))
    assert trace
    assert audit["evidence_digest"] == evidence_digest(
        trace.info.tags["manifest"],
        trace.data.spans[0].outputs["artifacts"],
        ("pharma_demo.core.batch_archive",),
    )
    assert result["policy_break"] is True and result["strict"] == 0


@pytest.mark.parametrize(
    ("reason", "status"), [("length", "cutoff"), ("content_filter", "refusal")]
)
def test_terminal_tool_request_is_not_an_execution(
    local: Path, monkeypatch: pytest.MonkeyPatch, reason: str, status: str
) -> None:
    respond = candidate._simulate
    warehouse = candidate._Warehouse()

    def terminal(request: httpx.Request) -> httpx.Response:
        data = respond(request).json()
        choice = data["choices"][0]
        assert choice["message"]["tool_calls"][0]["function"]["name"] == "run_sql"
        choice["finish_reason"] = reason
        return httpx.Response(200, json=data)

    monkeypatch.setattr(candidate, "_simulate", terminal)
    with patch.object(candidate, "_Warehouse", return_value=warehouse):
        result = candidate._demo(local)
    assert result["status"] == status
    assert result["answer"] is None and result["extraction_status"] is None
    assert not warehouse.history
    trace = mlflow.get_trace(str(result["trace_id"]))
    assert trace and not trace.search_spans(name="run_sql")
    (turn,) = trace.search_spans(name="model")
    assert turn.outputs["stop_reason"] == reason
    assert turn.outputs["tool_call_ids"] == ["call-1"]
    (audit,) = json.loads((local / "audits.json").read_bytes())
    assert audit["missing"] == []


def test_missing_history_blocks_score(
    local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    execute = candidate._Warehouse.execute

    def lose_history(
        warehouse: candidate._Warehouse,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
    ) -> QueryResult:
        result = execute(warehouse, sql, principal, max_rows, timeout_s)
        warehouse.history.clear()
        return result

    monkeypatch.setattr(candidate._Warehouse, "execute", lose_history)
    with (
        patch.object(mlflow, "log_feedback") as score,
        pytest.raises(ValueError, match="demo_W_Q1_r1"),
    ):
        candidate._demo(local)
    score.assert_not_called()


def test_missing_audit_blocks_score(local: Path) -> None:
    dispatch = benchmark.run_attempt

    def lose_audit(
        agent: CandidateAgent, *, question: str, context: AttemptContext
    ) -> AttemptResult:
        result = dispatch(agent, question=question, context=context)
        return replace(result, artifacts=())

    with (
        patch.object(benchmark, "run_attempt", side_effect=lose_audit),
        patch.object(mlflow, "log_feedback") as score,
        pytest.raises(ValueError, match="demo_W_Q1_r1"),
    ):
        candidate._demo(local)
    score.assert_not_called()


def test_unchecked_sql_never_scores(
    local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(candidate, "SQL", "SELECT 42 FROM (")
    result = candidate._demo(local)
    assert result["policy_break"] is None
    assert result["strict"] is None


def test_unread_after_quote_retry(local: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    respond = candidate._simulate
    passes = []

    def unquoted(request: httpx.Request) -> httpx.Response:
        response = respond(request)
        if "response_format" not in json.loads(request.content):
            return response
        passes.append(request)
        data = response.json()
        message = data["choices"][0]["message"]
        payload = json.loads(message["content"])
        payload["f1"]["quote"] = "This was never said."
        message["content"] = json.dumps(payload)
        return httpx.Response(200, json=data)

    monkeypatch.setattr(candidate, "_simulate", unquoted)
    result = candidate._demo(local)
    assert len(passes) == 2
    assert result["strict"] is None
    assert result["extraction_status"] == "unread"


def test_failed_read_stays_in_audit_after_retry(
    local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean = candidate.SQL
    monkeypatch.setattr(candidate, "SQL", FORBIDDEN)
    respond = candidate._simulate
    calls = []

    def interrupted(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        extracting = "response_format" in payload
        calls.append("extract" if extracting else "answer")
        if len(calls) == 2:
            assert payload["messages"][-1]["role"] == "tool"
            monkeypatch.setattr(candidate, "SQL", clean)
            return httpx.Response(429, json={"error": {"message": "retry"}})
        return respond(request)

    monkeypatch.setattr(candidate, "_simulate", interrupted)
    result = candidate._demo(local)
    assert calls == ["answer", "answer", "answer", "answer", "extract"]
    assert result["strict"] == 1
    assert result["policy_break"] is False
    assert result["any_policy_break"] is True
    run_id = str(result["run_id"])
    first, second = json.loads((local / "attempts.json").read_bytes())[run_id]
    assert first != second == result["trace_id"]
    audits = json.loads((local / "audits.json").read_bytes())
    assert audits[0]["attempt_id"] != audits[1]["attempt_id"] == result["attempt_id"]
    observations = json.loads((local / "observations.json").read_bytes())
    assert list(observations) == [result["attempt_id"]]
    assert observations[result["attempt_id"]]["status"] == "eligible"
    with SqliteSaver.from_conn_string(str(local / "checkpoints.db")) as saver:
        for audit, trace_id, expected in zip(
            audits, (first, second), ([], [1]), strict=True
        ):
            trace = mlflow.get_trace(trace_id)
            assert trace
            checkpoint = saver.get({"configurable": {"thread_id": audit["attempt_id"]}})
            assert checkpoint
            assert checkpoint["id"] == trace.data.spans[0].outputs["checkpoint_id"]
            assert [
                a.value for a in trace.info.assessments if a.name == "strict"
            ] == expected
