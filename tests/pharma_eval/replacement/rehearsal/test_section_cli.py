"""Run the offline section across fresh processes without inherited services."""

import json
import os
import sys
from pathlib import Path
from typing import Any

from mlflow import MlflowClient

from pharma_eval.experiment import Manifest
from pharma_infra.core.context import subprocess_shell

PROBE = """
import sys
network = []
def deny(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        network.append(event)
        raise RuntimeError("network disabled")

sys.addaudithook(deny)
from pharma_eval import candidate
assert "mlflow" not in sys.modules
if "replay" in sys.argv:
    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected model or warehouse call during replay")
    candidate.ChatOpenAI = candidate.build_agent = forbidden
    candidate._Warehouse.execute = forbidden
    candidate._simulate = forbidden
result = candidate.main()
assert not network, network
sys.exit(result)
"""


def _invoke(root: Path, action: str, *, failure: bool = False) -> dict[str, Any]:
    done = subprocess_shell(
        [sys.executable, "-c", PROBE, "--output-dir", str(root), "--section", action],
        {
            "HOME": str(root.parent),
            "PATH": os.environ["PATH"],
            "MLFLOW_TRACKING_URI": "https://configured.invalid",
            "MLFLOW_DISABLE_TELEMETRY": "false",
            "LANGSMITH_TRACING": "true",
        },
        capture=True,
    )
    assert "unexpected model or warehouse" not in done.stderr
    if failure:
        assert done.returncode != 0 and not done.stdout
        return {}
    assert done.returncode == 0, done.stderr
    assert "SELECT " not in done.stdout and "demo-FIELD_SALES" not in done.stdout
    result: dict[str, Any] = json.loads(done.stdout)
    return result


def test_stop_resume_and_replay(tmp_path: Path) -> None:
    root = tmp_path / "synthetic"
    paused = _invoke(root, "init")
    assert paused["status"] == "paused" and paused["completed"] == 1
    manifest = Manifest.model_validate_json((root / "manifest.json").read_bytes())
    assert manifest.phase.arms == ("W", "K")
    schedule = [item.run_id for item in manifest.phase.schedule()]
    assert len(schedule) == 4
    initial = json.loads((root / "attempts.json").read_bytes())
    assert len(initial[schedule[0]]) == 1
    assert not (root / "report.json").exists()
    final = _invoke(root, "resume")
    assert final["status"] == "complete" and final["completed"] == len(schedule)
    assert final["billed_micros"] == 0
    attempts = json.loads((root / "attempts.json").read_bytes())
    assert list(attempts) == schedule
    assert attempts[schedule[0]] == initial[schedule[0]]
    ids = {trace_id for traces in attempts.values() for trace_id in traces}
    assert len(ids) == len(schedule)
    report_path = root / "report.json"
    report = report_path.read_bytes()
    result = json.loads(report)
    (comparison,) = result["comparisons"]
    assert comparison["arms"] == ["K", "W"]
    assert sorted(comparison["primary"]["questions"]) == ["Q1", "Q2"]
    report_path.unlink()
    evidence = {p: p.read_bytes() for p in root.glob("*.json")}
    assert _invoke(root, "replay") == final
    assert report_path.read_bytes() == report
    assert all(p.read_bytes() == value for p, value in evidence.items())
    client = MlflowClient(tracking_uri=f"sqlite:///{root}/tracking.db")
    for trace_id in ids:
        trace = client.get_trace(trace_id, display=False)
        assert len([a for a in trace.info.assessments if a.name == "strict"]) == 1
    (root / "history.json").unlink()
    report_path.unlink()
    _invoke(root, "replay", failure=True)
    assert not report_path.exists()
