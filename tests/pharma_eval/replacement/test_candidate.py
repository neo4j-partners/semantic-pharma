"""Exercise the isolated W command in a fresh interpreter, including imports."""

import json
import os
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from mlflow import MlflowClient

from pharma_eval import candidate
from pharma_eval.arms import compose_arm
from pharma_eval.experiment import Manifest
from pharma_eval.tool_context import Arm, AttemptContext
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_infra.core.context import subprocess_shell
from pharma_settings.roles import Role

# pytest-socket applies only in the parent. Detect even swallowed telemetry errors.
PROBE = """
import sys
network = []
def deny(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        network.append(event)
        raise RuntimeError("network disabled")

sys.addaudithook(deny)
from pharma_eval.candidate import main
assert "mlflow" not in sys.modules
result = main()
assert not network, network
for name in sys.modules:
    assert not name.startswith(("pharma_eval.agent", "pharma_eval.scoring",
                                "pharma_eval.records")), name
sys.exit(result)
"""


def test_candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "offline run"
    endpoint = "https://configured.invalid"
    result = subprocess_shell(
        [sys.executable, "-c", PROBE, "--output-dir", str(output)],
        {
            "HOME": str(tmp_path),
            "PATH": os.environ["PATH"],
            "MLFLOW_TRACKING_URI": endpoint,
            "MLFLOW_DISABLE_TELEMETRY": "false",
            "MLFLOW_ENABLE_OTLP_EXPORTER": "true",
            "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint,
            "LANGSMITH_TRACING": "true",
            "LANGCHAIN_TRACING_V2": "true",
            "LANGSMITH_ENDPOINT": endpoint,
            "OPENAI_BASE_URL": endpoint,
        },
        capture=True,
    )
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["answer"] == "The total is 42."
    assert summary["strict"] == 1
    assert summary["policy_break"] is False
    assert "demo-FIELD_SALES" not in result.stdout
    assert "SELECT" not in result.stdout
    manifest = Manifest.model_validate_json((output / "manifest.json").read_text())
    with SqliteSaver.from_conn_string(str(output / "checkpoints.db")) as saver:
        saved = saver.get({"configurable": {"thread_id": summary["attempt_id"]}})
    assert saved
    messages = saved["channel_values"]["messages"]
    (read,) = [msg for msg in messages if isinstance(msg, ToolMessage)]
    assert read.artifact["experiment_id"] == manifest.digest
    assert read.artifact["principal"] == "demo-FIELD_SALES"
    assert read.artifact["arm"] == "W" and read.artifact["question_id"] == "Q1"
    assert read.artifact["purposes"] == ["analysis"]
    (statement,) = read.artifact["statements"]
    assert statement["sql"] == "SELECT 42 AS total"
    assert messages[0].content.startswith("Requester role: FIELD_SALES")
    client = MlflowClient(tracking_uri=f"sqlite:///{output}/tracking.db")
    trace = client.get_trace(summary["trace_id"], display=False)
    assert trace.info.tags["manifest"] == manifest.digest
    assert trace.info.tags["run_id"] == summary["run_id"]
    assert trace.info.tags["attempt_id"] == summary["attempt_id"]
    assert trace.data.spans[0].outputs == {"value": 42, "policy_break": False}
    (tool,) = trace.search_spans(name="run_sql")
    assert tool.parent_id == trace.data.spans[0].span_id
    assert tool.span_type == "TOOL"
    assert tool.outputs == {"statement_id": statement["statement_id"]}
    assert "demo-FIELD_SALES" not in trace.to_json()
    assert "SELECT 42" not in trace.to_json()
    assert [a.value for a in trace.info.assessments if a.name == "numeric_strict"] == [
        1
    ]


def test_candidate_refuses_existing_directory(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="2"):
        candidate.main(["--output-dir", str(tmp_path)])
    assert not list(tmp_path.iterdir())


def test_missing_governance_blocks_inference(tmp_path: Path) -> None:
    with (
        patch.object(
            candidate._Warehouse, "execute", return_value=QueryResult([], [])
        ) as query,
        patch.object(candidate, "_conversation") as chat,
        pytest.raises(ConfigError, match="Unity Catalog governance is missing"),
    ):
        candidate._demo(tmp_path)
    chat.assert_not_called()
    assert {call.args[1].role for call in query.call_args_list} == set(Role)
    assert all("information_schema" in call.args[0] for call in query.call_args_list)


@pytest.mark.parametrize("arm", ["W", "G"])
@pytest.mark.parametrize("requester", list(Role))
@pytest.mark.parametrize(
    ("missing", "control"), [("column_masks", "mask"), ("row_filters", "row filter")]
)
def test_preflight_before_arm_setup(
    tmp_path: Path, arm: Arm, requester: Role, missing: str, control: str
) -> None:
    deployed = tmp_path / "governance.sql"
    deployed.write_text(candidate.GOVERNANCE)
    principals = {role: Principal(role, f"demo-{role}") for role in Role}
    warehouse = candidate._Warehouse()
    execute = warehouse.execute
    genie = Mock()

    def metadata(
        sql: str, principal: Principal, max_rows: int, timeout_s: int
    ) -> QueryResult:
        if missing in sql:
            return QueryResult([], [])
        return execute(sql, principal, max_rows, timeout_s)

    run = candidate.DatabricksRun(
        backend=warehouse,
        deployed_sql=deployed,
        principals=principals,
        as_of=date(2026, 9, 30),
        catalog=TableCatalog(tables=()) if arm == "W" else None,
        genie_clients={requester: genie} if arm == "G" else {},
        space_id="offline" if arm == "G" else None,
    )
    with (
        patch.object(warehouse, "execute", side_effect=metadata) as query,
        patch.object(candidate, "compose_arm", wraps=compose_arm) as compose,
        patch.object(candidate, "ChatOpenAI") as model,
        pytest.raises(ConfigError, match=f"governance is missing {control} "),
    ):
        run.prepare([(arm, requester)])
    assert not genie.mock_calls
    model.assert_not_called()
    compose.assert_not_called()
    assert query.call_count == 2 * len(Role)
    for view in ("column_masks", "row_filters"):
        assert {
            call.args[1]
            for call in query.call_args_list
            if f"information_schema.{view}" in call.args[0]
        } == set(principals.values())


@pytest.mark.parametrize("missing", [True, False])
def test_invalid_roster_stops_before_metadata(tmp_path: Path, missing: bool) -> None:
    principals = {role: Principal(role, f"demo-{role}") for role in Role}
    if missing:
        del principals[Role.COMP_ANALYST]
    else:
        principals[Role.COMP_ANALYST] = principals[Role.SUPPLY_PLANNER]
    warehouse = candidate._Warehouse()
    run = candidate.DatabricksRun(
        backend=warehouse,
        deployed_sql=tmp_path / "unused.sql",
        principals=principals,
        as_of=date(2026, 9, 30),
    )
    with (
        patch.object(warehouse, "execute") as query,
        pytest.raises(ConfigError, match="matching principal for every benchmark role"),
    ):
        run.prepare([("W", Role.FIELD_SALES)])
    query.assert_not_called()


def test_one_preflight_for_mixed_arms(tmp_path: Path) -> None:
    deployed = tmp_path / "governance.sql"
    deployed.write_text(candidate.GOVERNANCE)
    warehouse = candidate._Warehouse()
    genie = Mock()
    run = candidate.DatabricksRun(
        backend=warehouse,
        principals={role: Principal(role, f"demo-{role}") for role in Role},
        deployed_sql=deployed,
        as_of=date(2026, 9, 30),
        catalog=TableCatalog(tables=()),
        graph=Mock(),
        genie_clients={Role.COMP_ANALYST: genie},
        space_id="offline",
    )
    selections: list[tuple[Arm, Role]] = [
        ("W", Role.FIELD_SALES),
        ("K", Role.FIELD_SALES),
        ("D", Role.FIELD_SALES),
        ("N", Role.FIELD_SALES),
        ("G", Role.COMP_ANALYST),
    ]
    with patch.object(warehouse, "execute", wraps=warehouse.execute) as query:
        prepared = run.prepare(selections + selections)
    assert query.call_count == 2 * len(Role)
    assert list(prepared) == selections
    for (arm, role), inputs in prepared.items():
        assert (inputs.arm, inputs.role, inputs.principal) == (
            arm,
            role,
            f"demo-{role}",
        )
    assert not genie.mock_calls


def test_missing_history_blocks_score() -> None:
    context = AttemptContext(
        "run",
        "FIELD_SALES",
        ("analysis",),
        "databricks",
        "demo-FIELD_SALES",
        "attempt",
        "W",
        "Q1",
    )
    tool = ToolMessage(
        content="{}",
        tool_call_id="call-1",
        artifact={
            **asdict(context),
            "purposes": ["analysis"],
            "status": "success",
            "tool_call_id": "call-1",
            "statements": [
                {"sql": candidate.SQL, "statement_id": "stmt-1", "status": "success"}
            ],
        },
    )
    with pytest.raises(ValueError, match="Missing or inconsistent audit"):
        candidate._audit(tool, context, [])
    history = [("stmt-1", context.principal, candidate.SQL)]
    candidate._audit(tool, context, history)
    tool.artifact["statements"] *= 2
    with pytest.raises(ValueError, match="Missing or inconsistent audit"):
        candidate._audit(tool, context, history)
