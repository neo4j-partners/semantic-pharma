"""A paused run can continue only from the evidence that it actually stored."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import patch

import mlflow
import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from pharma_eval import benchmark, candidate, rehearsal


@pytest.fixture
def paused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", "0")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    try:
        assert candidate._demo(tmp_path, "init")["status"] == "paused"
        yield tmp_path
    finally:
        reset()


def _blocked(root: Path) -> None:
    with (
        patch.object(candidate._Warehouse, "execute") as sql,
        patch.object(candidate, "ChatOpenAI") as model,
        patch.object(benchmark, "run_section") as dispatch,
        pytest.raises(ValueError),
    ):
        candidate._demo(root, "resume")
    sql.assert_not_called()
    model.assert_not_called()
    dispatch.assert_not_called()
    assert not (root / "report.json").exists()


@pytest.mark.parametrize(
    "change", ["observations", "audit", "history", "trace", "checkpoint", "marker"]
)
def test_reject_stale_paused_store(paused: Path, change: str) -> None:
    audits = paused / "audits.json"
    (audit,) = json.loads(audits.read_bytes())
    if change == "observations":
        (paused / "observations.json").write_text("{}")
    elif change == "audit":
        audit["violations"] = ["unexpected"]
        audits.write_text(json.dumps([audit]))
    elif change == "history":
        path = paused / "history.json"
        history = json.loads(path.read_bytes())
        history["snapshot"]["rows"] = []
        path.write_text(json.dumps(history))
    elif change == "trace":
        attempts = json.loads((paused / "attempts.json").read_bytes())
        trace_id = attempts[audit["run_id"]][0]
        mlflow.MlflowClient().set_trace_tag(trace_id, "attempt_id", "swapped")
    elif change == "marker":
        marker = paused / "pause.sha256"
        assert marker.stat().st_mode & 0o077 == 0
        marker.rename(paused / ".pause.pending")
    else:
        with SqliteSaver.from_conn_string(str(paused / "checkpoints.db")) as saver:
            saver.delete_thread(audit["attempt_id"])
    _blocked(paused)


def test_interrupted_resume_never_dispatches_again(paused: Path) -> None:
    with (
        patch.object(candidate, "_attempt", side_effect=RuntimeError) as dispatched,
        pytest.raises(ValueError, match="reconciliation"),
    ):
        candidate._demo(paused, "resume")
    dispatched.assert_called_once()
    _blocked(paused)


def test_replay_does_not_reconstruct_incomplete_history(paused: Path) -> None:
    candidate._demo(paused, "resume")
    path = paused / "history.json"
    history = json.loads(path.read_bytes())
    history["snapshot"]["complete"] = False
    path.write_text(json.dumps(history))
    before = path.read_bytes()
    with (
        patch.object(candidate._Warehouse, "execute") as sql,
        patch.object(candidate, "ChatOpenAI") as model,
        patch.object(mlflow, "log_feedback") as publish,
        pytest.raises(ValueError, match="Stored evidence"),
    ):
        candidate._demo(paused, "replay")
    for action in (sql, model, publish):
        action.assert_not_called()
    assert path.read_bytes() == before


def test_partial_save_rejects_resume_and_replay(paused: Path) -> None:
    def partial_save(
        records: rehearsal.Evidence, root: Path, section: benchmark.SectionReport
    ) -> None:
        (root / "attempts.json").write_text(json.dumps(section.attempts))
        raise OSError("write interrupted")

    with (
        patch.object(rehearsal.Evidence, "save", partial_save),
        pytest.raises(OSError, match="interrupted"),
    ):
        candidate._demo(paused, "resume")
    _blocked(paused)
    with patch.object(mlflow, "log_feedback") as publish, pytest.raises(ValueError):
        candidate._demo(paused, "replay")
    publish.assert_not_called()
