from collections.abc import Callable, Iterator
from pathlib import Path

import mlflow
import pytest

from .trial import Trial, execute, mask


@pytest.fixture
def trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Trial]:
    monkeypatch.chdir(tmp_path)
    uri = f"sqlite:///{tmp_path}/tracking.db"
    monkeypatch.setenv("MLFLOW_ENABLE_TELEMETRY", "false")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    assert mlflow.get_tracking_uri() == uri
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    try:
        experiment = mlflow.create_experiment(
            "trial", artifact_location=(tmp_path / "artifacts").as_uri()
        )
        monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", experiment)
        with mlflow.tracing.configure(span_processors=[mask]):
            yield Trial(experiment, execute(tmp_path / "checkpoints.db"))
    finally:
        reset()
