"""Keep the replacement trials offline, including optional SDK integrations."""

import pytest

# MLflow initializes telemetry on import, while collecting the trace fixtures.
# A fixture would run too late to prevent the telemetry configuration request.
_collection_env = pytest.MonkeyPatch()
_collection_env.setenv("MLFLOW_DISABLE_TELEMETRY", "true")


def pytest_unconfigure() -> None:
    _collection_env.undo()


@pytest.fixture(autouse=True)
def _offline_integrations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MLFLOW_ENABLE_OTLP_EXPORTER", "false")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGSMITH_TRACING_V2", "false")
    # Mock transports need no TCP keepalive capability probe.
    monkeypatch.setenv("LANGCHAIN_OPENAI_TCP_KEEPALIVE", "0")
