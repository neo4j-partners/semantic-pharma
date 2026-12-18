"""Phase 5C. Synthetic credentials, isolated conversations and evidence loss."""

import json
import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
import mlflow
import pytest
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver

from pharma_eval import candidate
from pharma_eval.evaluation.extract import scrub
from pharma_eval.warehouse import sql
from pharma_eval.warehouse.errors import error_text
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeCredentials,
    SnowflakeEndpoint,
)
from pharma_infra.core.context import subprocess_shell
from pharma_settings.roles import Role

MARK = "synthetic-private-canary-5c"
INHERITED = {
    "MLFLOW_TRACKING_URI": "https://tracker.invalid",
    "MLFLOW_TRACKING_TOKEN": MARK,
    "MLFLOW_TRACING_DESTINATION": MARK,
    "MLFLOW_ENABLE_OTLP_EXPORTER": "true",
    "MLFLOW_DISABLE_TELEMETRY": "false",
    "OTEL_EXPORTER_OTLP_HEADERS": f"token={MARK}",
    "LANGSMITH_TRACING": "true",
    "LANGCHAIN_TRACING_V2": "true",
    "LANGSMITH_API_KEY": MARK,
    "DATABRICKS_TOKEN": MARK,
    "OPENAI_API_KEY": MARK,
    "OPENAI_ORG_ID": MARK,
    "ANTHROPIC_API_KEY": MARK,
    "AZURE_OPENAI_API_KEY": MARK,
    "SNOWFLAKE_PASSWORD": MARK,
    "NEO4J_PASSWORD": MARK,
    "PHARMA_GATEWAY_TOKEN": MARK,
}


@pytest.fixture(scope="module")
def inherited() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as env:
        for name, value in INHERITED.items():
            env.setenv(name, value)
        yield


@pytest.mark.usefixtures("inherited")
def test_service_environment() -> None:
    assert not [k for k, v in INHERITED.items() if os.environ.get(k) == v]
    assert os.environ["MLFLOW_DISABLE_TELEMETRY"] == "true"
    assert os.environ["LANGSMITH_TRACING"] == "false"
    assert not Path(os.environ["PHARMA_ENV_FILE"]).read_bytes()


PROBE = """
import sys
events = []
def deny(event, args):
    if event in {
        "socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.sendmsg"
    }:
        events.append(event)
        raise RuntimeError("offline")
sys.addaudithook(deny)
for name in ("agent", "scoring", "records"):
    sys.modules["pharma_eval." + name] = None
from pharma_eval import candidate
simulate = candidate._simulate
marker = sys.argv.pop(1)
def check(request):
    assert marker not in str(request.headers)
    assert marker.encode() not in request.content
    return simulate(request)
candidate._simulate = check
status = candidate.main()
assert not events, events
sys.exit(status)
"""


def test_no_legacy_or_remote_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "demo"
    run = subprocess_shell(
        [sys.executable, "-c", PROBE, MARK, "--output-dir", str(root)],
        {**INHERITED, "HOME": str(tmp_path), "PATH": os.environ["PATH"]},
        capture=True,
    )
    assert MARK not in run.stdout + run.stderr
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["strict"] == 1
    assert not [
        p.name
        for p in root.rglob("*")
        if p.is_file() and MARK.encode() in p.read_bytes()
    ]


@pytest.mark.parametrize("alias", [False, True])
def test_persona_session(monkeypatch: pytest.MonkeyPatch, alias: bool) -> None:
    people = []
    sessions = []
    for role in (Role.FIELD_SALES, Role.COMP_ANALYST):
        identity = SnowflakeCredentials(
            user="TEST_USER", private_key_path="TEST_KEY", role=role.value
        )
        people.append(
            Principal(role, "shared" if alias else role.value, snowflake=identity)
        )
        session = Mock()
        cursor = session.cursor.return_value
        cursor.description = [("ROLE",)]
        cursor.fetchmany.return_value = [(role.value,)]
        cursor.sfqid = "fake"
        sessions.append(session)
    connect = Mock(side_effect=sessions)
    monkeypatch.setattr(sql, "snowflake_connect", connect)
    pool = sql.snowflake_backend(SnowflakeEndpoint("demo", "demo", "demo"))
    try:
        for person in [*people, people[0]]:
            result = pool.execute("SELECT CURRENT_ROLE()", person, 1, 10)
            assert result.rows == [[person.role.value]]
        assert [call.args[0] for call in connect.call_args_list] == [
            p.snowflake for p in people
        ]
    finally:
        pool.close()


def test_scrub() -> None:
    assert (
        error_text(ValueError(f"Denied. Config: token={MARK}. Env: {MARK}"))
        == "Denied."
    )
    assert (
        scrub("QUERY_METRIC via semantic layer returned 42.")
        == "[tool] via [source] returned 42."
    )


@pytest.fixture
def section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", "0")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    try:
        assert candidate._demo(tmp_path, "init")["status"] == "paused"
        assert candidate._demo(tmp_path, "resume")["completed"] == 4
        yield tmp_path
    finally:
        reset()


def test_visibility(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    request: pytest.FixtureRequest,
) -> None:
    simulate = candidate._simulate
    requests: list[bytes] = []

    def capture(req: httpx.Request) -> httpx.Response:
        requests.append(req.content)
        return simulate(req)

    monkeypatch.setattr(candidate, "_simulate", capture)
    request.getfixturevalue("section")
    blind = []
    agent = []
    for raw in requests:
        body = json.loads(raw)
        assert b"demo-FIELD_SALES" not in raw and b"stmt-" not in raw
        if "response_format" in body:
            assert not body.get("tools") and b"FIELD_SALES" not in raw
            blind.append(body["messages"][-1]["content"])
        else:
            assert b"What total is stated?" not in raw
            assert (candidate.QUESTION.encode() in raw) != (
                candidate.SECOND.encode() in raw
            )
            agent.append(body)
    assert len(agent) == 8
    assert sorted(blind) == sorted(
        [
            f"Items:\nf1 (number): What total is stated?\n\nAnswer:\nThe total is {n}."
            for n in (17, 42)
        ]
        * 2
    )
    audits = json.loads((tmp_path / "audits.json").read_bytes())
    attempts = json.loads((tmp_path / "attempts.json").read_bytes())
    assert len(attempts) == len(audits) == 4
    with SqliteSaver.from_conn_string(str(tmp_path / "checkpoints.db")) as saver:
        for audit in audits:
            saved = saver.get({"configurable": {"thread_id": audit["attempt_id"]}})
            assert saved
            (tool,) = [
                m
                for m in saved["channel_values"]["messages"]
                if isinstance(m, ToolMessage)
            ]
            (tid,) = attempts[audit["run_id"]]
            trace = mlflow.get_trace(tid)
            assert trace
            assert trace.data.spans[0].outputs["artifacts"] == [tool.artifact]
            assert tool.artifact["principal"] == "demo-FIELD_SALES"
            assert "demo-FIELD_SALES" not in tool.content
    public = caplog.text + (tmp_path / "report.json").read_text()
    for private in (
        "demo-FIELD_SALES",
        "stmt-",
        candidate.SQL,
        candidate.QUESTION,
        candidate.ANSWER,
    ):
        assert private not in public


@pytest.mark.parametrize("loss", ["audit", "case", "trace", "model"])
def test_no_partial_publication(section: Path, loss: str) -> None:
    report = section / "report.json"
    report.rename(section / "previous.json")
    path = section / "attempts.json"
    attempts = json.loads(path.read_bytes())
    run = next(reversed(attempts))
    (tid,) = attempts[run]
    search = mlflow.search_traces
    if loss == "audit":
        path = section / "audits.json"
        audits = json.loads(path.read_bytes())
        path.write_text(json.dumps([a for a in audits if a["run_id"] != run]))
    elif loss == "case":
        del attempts[run]
        path.write_text(json.dumps(attempts))
    with (
        patch.object(mlflow, "search_traces", wraps=search) as lookup,
        patch.object(mlflow, "log_feedback") as publish,
    ):
        if loss in ("trace", "model"):
            target = mlflow.get_trace(tid)
            assert target
            traces = search(locations=[target.info.experiment_id], return_type="list")
            (target,) = [t for t in traces if t.info.trace_id == tid]
            if loss == "trace":
                traces.remove(target)
            else:
                target.data.spans.remove(target.search_spans(name="model")[0])
            lookup.return_value = traces
        with pytest.raises(ValueError) as exc:
            candidate._demo(section, "replay")
        publish.assert_not_called()
        assert not report.exists()
        if loss == "audit":
            assert run in str(exc.value)
