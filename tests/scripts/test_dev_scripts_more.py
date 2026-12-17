"""The dev helper scripts for the harness checks and the Snowflake redeploy.

Every test uses a fake runner. Nothing calls a live service."""

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Protocol

import pytest

from pharma_eval.sf import layer_functions

_DEV = Path(__file__).resolve().parents[2] / "scripts" / "dev"


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    monkeypatch.syspath_prepend(str(_DEV))
    spec = importlib.util.spec_from_file_location(name, _DEV / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.setenv("SCRATCH", str(tmp_path))
    return _load(monkeypatch, "harness_checks")


@pytest.fixture
def snowflake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.setenv("SCRATCH", str(tmp_path))
    return _load(monkeypatch, "snowflake_redeploy")


class _Step(Protocol):
    name: str
    argv: tuple[str, ...]


class FakeRunner:
    def __init__(self, codes: dict[str, int] | None = None) -> None:
        self.codes = codes or {}
        self.ran: list[_Step] = []

    def __call__(self, step: _Step, log_dir: Path) -> int:
        self.ran.append(step)
        return self.codes.get(step.name, 0)

    @property
    def names(self) -> list[str]:
        return [step.name for step in self.ran]


def test_harness_checks_run_the_three_free_steps_in_order(
    harness: ModuleType, tmp_path: Path
) -> None:
    runner = FakeRunner()
    assert harness.main([], runner) == 0
    assert runner.names == ["env check", "dry-run", "gateway-check dry-run"]
    dry = runner.ran[1].argv
    assert dry[-2:] == (
        "--results-dir",
        str(tmp_path / "dev-harness-checks" / "dry-run-results"),
    )
    assert runner.ran[2].argv[-1] == "--dry-run"


def test_harness_checks_make_the_paid_call_only_with_paid(harness: ModuleType) -> None:
    runner = FakeRunner()
    assert harness.main(["--paid"], runner) == 0
    assert runner.names[-1] == "gateway-check"
    assert runner.ran[-1].argv == ("uv", "run", "pharma-eval", "gateway-check")


def test_harness_checks_make_no_paid_call_when_a_free_step_fails(
    harness: ModuleType,
) -> None:
    runner = FakeRunner({"dry-run": 5})
    assert harness.main(["--paid"], runner) == 5
    assert runner.names == ["env check", "dry-run"]


JOIN = "JOIN t ON kt.alias = LOWER(TRIM(REGEXP_REPLACE(x, 'a', 'b')))"


def _plan(plan_dir: Path, text: str) -> None:
    sql = plan_dir / "sql"
    sql.mkdir(parents=True)
    (sql / "30_functions.sql").write_text(text)


def _catalog(tmp_path: Path) -> Path:
    path = tmp_path / "catalog.json"
    path.write_text("{}")
    return path


def test_snowflake_redeploy_stops_after_the_compile_check_without_live(
    snowflake: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plan_dir = tmp_path / "plan"
    _plan(plan_dir, JOIN)
    runner = FakeRunner()
    code = snowflake.main(["--catalog", str(_catalog(tmp_path))], runner, plan_dir)
    assert code == 0
    assert runner.names == ["compile"]
    assert "pass --live" in capsys.readouterr().out


def test_snowflake_redeploy_live_runs_deploy_preflight_then_fingerprints(
    snowflake: ModuleType, tmp_path: Path
) -> None:
    plan_dir = tmp_path / "plan"
    _plan(plan_dir, JOIN)
    runner = FakeRunner()
    args = ["--catalog", str(_catalog(tmp_path)), "--live"]
    assert snowflake.main(args, runner, plan_dir) == 0
    assert runner.names == ["compile", "deploy", "preflight", "fingerprints"]
    assert runner.ran[1].argv[-2:] == ("--plan-dir", str(plan_dir))


def test_snowflake_redeploy_stops_when_the_deploy_fails(
    snowflake: ModuleType, tmp_path: Path
) -> None:
    plan_dir = tmp_path / "plan"
    _plan(plan_dir, JOIN)
    runner = FakeRunner({"deploy": 9})
    args = ["--catalog", str(_catalog(tmp_path)), "--live"]
    assert snowflake.main(args, runner, plan_dir) == 9
    assert runner.names == ["compile", "deploy"]


def test_snowflake_redeploy_refuses_a_join_that_is_not_normalized(
    snowflake: ModuleType, tmp_path: Path
) -> None:
    plan_dir = tmp_path / "plan"
    _plan(plan_dir, "JOIN ON a = b")
    runner = FakeRunner()
    args = ["--catalog", str(_catalog(tmp_path)), "--live"]
    assert snowflake.main(args, runner, plan_dir) == 1
    assert runner.names == ["compile"]


def test_snowflake_redeploy_raises_when_the_functions_file_is_missing(
    snowflake: ModuleType, tmp_path: Path
) -> None:
    plan_dir = tmp_path / "plan"
    plan_dir.mkdir()
    args = ["--catalog", str(_catalog(tmp_path)), "--live"]
    with pytest.raises(FileNotFoundError):
        snowflake.main(args, FakeRunner(), plan_dir)


def test_snowflake_redeploy_exits_2_for_a_missing_catalog_before_any_step(
    snowflake: ModuleType, tmp_path: Path
) -> None:
    runner = FakeRunner()
    code = snowflake.main(["--catalog", str(tmp_path / "gone.json")], runner)
    assert code == 2
    assert runner.ran == []


def test_snowflake_redeploy_refuses_a_regexp_replace_outside_the_join(
    snowflake: ModuleType, tmp_path: Path
) -> None:
    plan_dir = tmp_path / "plan"
    _plan(plan_dir, "SELECT REGEXP_REPLACE(a, 'b', 'c') JOIN t ON kt.alias = a")
    runner = FakeRunner()
    args = ["--catalog", str(_catalog(tmp_path)), "--live"]
    assert snowflake.main(args, runner, plan_dir) == 1
    assert runner.names == ["compile"]


def test_the_join_marker_matches_the_sql_the_compiler_emits(
    snowflake: ModuleType,
) -> None:
    layer = SimpleNamespace(own=lambda name: name)
    body = layer_functions._check_policy(layer).body  # type: ignore[arg-type]
    assert snowflake.JOIN_MARKER in body
