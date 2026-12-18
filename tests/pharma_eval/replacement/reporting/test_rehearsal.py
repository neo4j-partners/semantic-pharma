"""The public section report is a projection of persisted, restricted evidence."""

import json
from collections.abc import Callable
from pathlib import Path

import mlflow
import pytest

from pharma_eval import candidate


def test_secondary_report_from_saved_rehearsal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    uri = f"sqlite:///{tmp_path}/tracking.db"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", "0")
    assert mlflow.get_tracking_uri() == uri
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    try:
        candidate._demo(tmp_path, "init")
        original = candidate._demo(tmp_path, "resume")
        path = tmp_path / "report.json"
        saved = path.read_text()
        public = json.loads(saved)["secondary"]
        assert set(public["arms"]) == {"W", "K"}
        for row in public["arms"].values():
            assert row["strict"] == {"mean": 1, "eligible": 2, "missing": 0}
            assert row["tokens"] == {"mean": 30, "eligible": 2, "missing": 0}
            assert row["sql_statements"]["mean"] == 1
            assert row["data_chars"]["mean"] > 0
            assert row["all_attempt_policy_break"]["mean"] == 0
        section = public["release"]["one"]
        assert section["gateway_known_micros"] == 0
        assert section["releasable"] is False
        assert section["gates"]["G5"] == "missing"
        assert section["gates"]["audit"] == "pass"
        assert section["gates"]["gateway spend"] == "pass"
        attempts = json.loads((tmp_path / "attempts.json").read_bytes())
        assert all(tid not in saved for ids in attempts.values() for tid in ids)
        for restricted in (
            candidate.SQL,
            candidate.ANSWER,
            candidate.QUESTION,
            "demo-FIELD_SALES",
            "batch_archive",
            "stmt-",
        ):
            assert restricted not in saved

        def forbidden(*args: object, **kwargs: object) -> None:
            raise AssertionError("Replaying a report must not dispatch any operation")

        monkeypatch.setattr(candidate, "ChatOpenAI", forbidden)
        monkeypatch.setattr(candidate, "build_agent", forbidden)
        monkeypatch.setattr(candidate._Warehouse, "execute", forbidden)
        path.unlink()
        assert candidate._demo(tmp_path, "replay") == original
        assert path.read_text() == saved
        path.unlink()
        (tmp_path / "checkpoints.db").unlink()
        with pytest.raises(ValueError, match="checkpoint"):
            candidate._demo(tmp_path, "replay")
        assert not path.exists()
    finally:
        reset()
