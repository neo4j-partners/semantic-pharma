"""Runbook behavior with synthetic candidate replies and no platform clients."""

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest

from pharma_infra.core.context import Completed


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "replacement-project/run.py"
    spec = importlib.util.spec_from_file_location("replacement_run", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHARMA_RUNS_DIR", str(tmp_path / "runs with spaces"))
    monkeypatch.setenv("PHARMA_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.setattr(module, "subprocess_shell", Mock(side_effect=AssertionError))
    return module


def test_check_runs_focused_offline_suites(
    cli: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    execute = Mock()
    monkeypatch.setattr(cli, "execute", execute)
    cli.main(["check"])

    replacement = "tests/pharma_eval/replacement"
    pytest_args, launcher_args = (call.args for call in execute.call_args_list)
    assert pytest_args[:6] == (
        300,
        cli.PYTHON,
        "-m",
        "pytest",
        "-q",
        "--disable-socket",
    )
    assert set(pytest_args[6:]) == {
        f"{replacement}/verification/test_pilot.py",
        f"{replacement}/gateway/test_q1.py",
        f"{replacement}/accuracy/test_support.py",
        f"{replacement}/attempts/test_claims.py",
        f"{replacement}/coverage/test_replay.py"
        "::test_value_support_is_rechecked_before_mlflow_feedback",
        f"{replacement}/experiment/test_experiment.py"
        "::test_value_support_is_default_and_legacy_manifest_digest_is_stable",
        "tests/scripts/test_replacement_run.py",
    }
    assert launcher_args == (
        180,
        cli.PYTHON,
        "-m",
        "unittest",
        "discover",
        "-s",
        "replacement-project/team",
        "-p",
        "test_launcher.py",
    )


def test_run_reuses_verified_section_only(
    cli: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    actions = []
    report = {"completed": 4, "status": "complete", "billed_micros": 0}

    def candidate(directory: Path, action: str = "") -> str:
        actions.append(action)
        if not action:
            return (
                '{"answer":"The total is 42.","strict":1,'
                '"policy_break":false,"any_policy_break":false}'
            )
        if action == "init":
            directory.mkdir()
            (directory / "section.db").touch()
            return '{"status":"paused","completed":1,"billed_micros":0}'
        (directory / "report.json").write_text(json.dumps(report))
        return json.dumps(report)

    monkeypatch.setattr(cli, "candidate", candidate)
    cli.main(["run"])
    assert actions == ["", "init", "resume", "replay"]
    root = cli.selected_run(None)
    assert root.stat().st_mode & 0o777 == 0o700
    assert (root / "before-replay.json").read_bytes() == (
        root / "section/report.json"
    ).read_bytes()
    assert json.loads((root / "resume.json").read_text()) == report
    assert json.loads((root / "replay.json").read_text()) == report
    cli.main(["replay"])
    assert actions[-1] == "replay"
    report["billed_micros"] = 1
    with pytest.raises(SystemExit):
        cli.main(["run"])
    assert cli.selected_run(None) == root


def test_replay_detects_drift(
    cli: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    section = tmp_path / "section"
    section.mkdir()
    (section / "section.db").touch()
    (section / "report.json").write_text('{"different":true}')

    def drift(directory: Path, action: str) -> str:
        assert action == "replay"
        result = '{"completed":4,"status":"complete","billed_micros":0}'
        (directory / "report.json").write_text(result)
        return result

    monkeypatch.setattr(cli, "candidate", drift)
    with pytest.raises(SystemExit, match="changed"):
        cli.main(["replay", "--run-root", str(tmp_path)])


def test_env_init_never_overwrites(cli: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / ".env"
    cli.main(["env-init"])
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text("KEEP=value\n")
    cli.main(["env-init"])
    assert path.read_text() == "KEEP=value\n"


def test_ui_uses_only_local_tracking(
    cli: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    section = tmp_path / "section"
    section.mkdir()
    (section / "section.db").touch()
    (section / "tracking.db").write_bytes(b"fake")
    monkeypatch.setenv("PHARMA_MLFLOW_PORT", "5051")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://example.invalid")
    cli.subprocess_shell.side_effect = [Completed(0)]
    cli.main(["ui", "--run-root", str(tmp_path)])
    args, env = cli.subprocess_shell.call_args.args
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert args[args.index("--port") + 1] == "5051"
    assert (
        args[args.index("--backend-store-uri") + 1]
        == f"sqlite:///{section}/tracking.db"
    )
    assert env["MLFLOW_DISABLE_TELEMETRY"] == "true"
    assert "MLFLOW_TRACKING_URI" not in env


def test_preview_only_and_no_api_key_launch(cli: ModuleType) -> None:
    cli.subprocess_shell.side_effect = [
        Completed(0),
        Completed(0, stderr="Logged in using an API key"),
    ]
    cli.main(["team-preview"])
    assert "--dry-run" in cli.subprocess_shell.call_args.args[0]
    with pytest.raises(SystemExit, match="ChatGPT"):
        cli.main(["team-review"])
    assert cli.subprocess_shell.call_count == 2


def test_local_platform_checks(
    cli: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = Path(os.environ["DATABRICKS_CONFIG_FILE"])
    profile.write_text("[azure-rk-knight]\nhost=https://private.invalid\n")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/config.toml").write_text(
        '[mcp_servers.databricks.env]\nDATABRICKS_CONFIG_PROFILE="azure-rk-knight"'
    )
    env = tmp_path / ".env"
    env.write_text("DATABRICKS_HOST=https://other.invalid\n")
    with pytest.raises(SystemExit, match="DATABRICKS_HOST"):
        cli.main(["dbx-identity"])
    env.write_text("DATABRICKS_HOST=https://private.invalid\n")
    cli.main(["dbx-check"])
    with pytest.raises(SystemExit, match="MARKET_ACCESS_PRIVATE_KEY_PATH"):
        cli.main(["snow-check"])
    assert "private.invalid" not in capsys.readouterr().out
    cli.subprocess_shell.assert_not_called()
