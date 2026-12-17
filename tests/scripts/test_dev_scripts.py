"""The dev helper scripts: offline preflight and the dev graph rebuild.

Every test uses a fake runner or a harmless child process. Nothing calls a live
service, and no test runs the real preflight."""

import importlib.util
import os
import stat
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Protocol

import pytest

_DEV = Path(__file__).resolve().parents[2] / "scripts" / "dev"
DB_ID = "dbid-0123456789"


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    monkeypatch.syspath_prepend(str(_DEV))
    spec = importlib.util.spec_from_file_location(name, _DEV / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def run_steps(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    return _load(monkeypatch, "dev_steps")


@pytest.fixture
def preflight(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.setenv("SCRATCH", str(tmp_path))
    return _load(monkeypatch, "preflight")


@pytest.fixture
def rebuild(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.setenv("SCRATCH", str(tmp_path))
    return _load(monkeypatch, "rebuild_dev_graph")


class _Step(Protocol):
    name: str
    argv: tuple[str, ...]
    extra_env: tuple[tuple[str, str], ...]


class FakeRunner:
    """Records each step it is given and returns the code set for its name."""

    def __init__(self, codes: dict[str, int] | None = None) -> None:
        self.codes = codes or {}
        self.ran: list[_Step] = []

    def __call__(self, step: _Step, log_dir: Path) -> int:
        self.ran.append(step)
        return self.codes.get(step.name, 0)

    @property
    def names(self) -> list[str]:
        return [step.name for step in self.ran]


def _python(run_steps: ModuleType, name: str, code: str, timeout: float = 30) -> object:
    return run_steps.Step(name, (sys.executable, "-c", code), timeout)


def test_run_steps_prints_one_line_per_step_and_stops_at_the_first_failure(
    run_steps: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    steps = [run_steps.Step(n, (n,), 1) for n in ("a", "b", "c")]
    runner = FakeRunner({"b": 3})
    assert run_steps.run_steps(steps, tmp_path, runner) == 3
    assert runner.names == ["a", "b"]
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["a: ok", f"b: exit 3, log in {tmp_path}"]


def test_run_steps_returns_zero_when_every_step_passes(
    run_steps: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    steps = [run_steps.Step(n, (n,), 1) for n in ("a", "b")]
    runner = FakeRunner()
    assert run_steps.run_steps(steps, tmp_path, runner) == 0
    assert capsys.readouterr().out.splitlines() == ["a: ok", "b: ok"]


def test_run_steps_names_a_timeout(
    run_steps: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner({"slow": 124})
    steps = [run_steps.Step("slow", ("slow",), 1), run_steps.Step("after", ("x",), 1)]
    assert run_steps.run_steps(steps, tmp_path, runner) == 124
    assert runner.names == ["slow"]
    assert "slow: timed out" in capsys.readouterr().out


def test_run_step_returns_the_exit_code_and_keeps_output_in_a_private_log(
    run_steps: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    step = _python(run_steps, "loud step", "import sys; print('hidden'); sys.exit(3)")
    log_dir = tmp_path / "logs"
    assert run_steps.run_step(step, log_dir) == 3
    log = log_dir / "loud-step.log"
    assert log.read_text().strip() == "hidden"
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert capsys.readouterr().out == ""


def test_run_step_closes_stdin(run_steps: ModuleType, tmp_path: Path) -> None:
    """The caller's stdin is an open pipe that never ends. A child that reads
    stdin must still get end of input at once."""
    read_end, write_end = os.pipe()
    saved = os.dup(0)
    os.dup2(read_end, 0)
    try:
        step = _python(
            run_steps, "reader", "import sys; sys.exit(sys.stdin.read() != '')", 10
        )
        assert run_steps.run_step(step, tmp_path) == 0
    finally:
        os.dup2(saved, 0)
        for fd in (saved, read_end, write_end):
            os.close(fd)


def test_run_step_adds_its_environment_to_the_callers(
    monkeypatch: pytest.MonkeyPatch, run_steps: ModuleType, tmp_path: Path
) -> None:
    monkeypatch.setenv("KEPT", "yes")
    code = (
        "import os, sys; "
        "sys.exit(os.environ['KEPT'] != 'yes' or os.environ['ADDED'] != 'dev')"
    )
    step = run_steps.Step("env", (sys.executable, "-c", code), 30, (("ADDED", "dev"),))
    assert run_steps.run_step(step, tmp_path) == 0


def test_run_step_returns_124_when_the_step_times_out(
    run_steps: ModuleType, tmp_path: Path
) -> None:
    step = _python(run_steps, "sleeper", "import time; time.sleep(30)", timeout=0.3)
    assert run_steps.run_step(step, tmp_path) == 124


def test_preflight_runs_the_five_checks_in_order(
    preflight: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner()
    assert preflight.main(runner) == 0
    assert [step.argv for step in runner.ran] == [
        ("uv", "run", "pytest"),
        ("uv", "run", "ruff", "check"),
        ("uv", "run", "ruff", "format", "--check"),
        ("uv", "run", "mypy"),
        ("uv", "run", "lint-imports"),
    ]
    assert capsys.readouterr().out.splitlines() == [
        f"{name}: ok"
        for name in ("pytest", "ruff check", "ruff format", "mypy", "lint-imports")
    ]


@pytest.mark.parametrize(
    ("failing", "ran"),
    [
        ("pytest", 1),
        ("ruff check", 2),
        ("ruff format", 3),
        ("mypy", 4),
        ("lint-imports", 5),
    ],
)
def test_preflight_stops_at_the_first_failure(
    preflight: ModuleType, failing: str, ran: int
) -> None:
    runner = FakeRunner({failing: 7})
    assert preflight.main(runner) == 7
    assert len(runner.ran) == ran
    assert runner.names[-1] == failing


def test_every_preflight_step_has_a_timeout(preflight: ModuleType) -> None:
    assert all(step.timeout > 0 for step in preflight.STEPS)


def test_preflight_logs_under_the_scratch_folder(
    preflight: ModuleType, tmp_path: Path
) -> None:
    assert preflight.log_dir() == tmp_path / "dev-preflight"


def _record(tmp_path: Path, text: str = DB_ID) -> None:
    (tmp_path / "aura-2.dbid").write_text(text + "\n")


def test_rebuild_runs_build_check_and_snapshot_in_order(
    rebuild: ModuleType, tmp_path: Path
) -> None:
    _record(tmp_path)
    runner = FakeRunner()
    assert rebuild.main(runner) == 0
    assert runner.names == ["build", "check", "snapshot"]
    argv = [step.argv for step in runner.ran]
    base = ("uv", "run", "pharma-neo")
    assert argv[0] == (*base, "build", "--expect-db-id", DB_ID)
    assert argv[1] == (*base, "check")
    assert argv[2] == (*base, "snapshot", "--out", str(tmp_path / "dev-layer.cypher"))


def test_rebuild_selects_dev_in_each_childs_environment_only(
    rebuild: ModuleType, tmp_path: Path
) -> None:
    _record(tmp_path)
    runner = FakeRunner()
    rebuild.main(runner)
    assert all(
        step.extra_env == (("PHARMA_NEO4J_INSTANCE", "dev"),) for step in runner.ran
    )


@pytest.mark.parametrize(("failing", "ran"), [("build", 1), ("check", 2)])
def test_rebuild_stops_at_the_first_failure(
    rebuild: ModuleType, tmp_path: Path, failing: str, ran: int
) -> None:
    _record(tmp_path)
    runner = FakeRunner({failing: 1})
    assert rebuild.main(runner) == 1
    assert len(runner.ran) == ran


def test_rebuild_prints_no_id(
    rebuild: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _record(tmp_path)
    rebuild.main(FakeRunner({"check": 1}))
    out = capsys.readouterr()
    assert DB_ID not in out.out + out.err


@pytest.mark.parametrize("text", [None, "", "  "])
def test_rebuild_stops_before_any_step_without_a_recorded_id(
    rebuild: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    text: str | None,
) -> None:
    if text is not None:
        _record(tmp_path, text)
    runner = FakeRunner()
    assert rebuild.main(runner) == 2
    assert runner.ran == []
    assert "record-ids" in capsys.readouterr().err


def test_run_step_kills_a_grandchild_that_outlives_the_timeout(
    run_steps: ModuleType, tmp_path: Path
) -> None:
    marker = tmp_path / "late.txt"
    late = (
        "import time, pathlib; time.sleep(1.5); "
        f"pathlib.Path({str(marker)!r}).write_text('x')"
    )
    code = (
        "import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-c', {late!r}]); "
        "time.sleep(30)"
    )
    step = _python(run_steps, "parent", code, timeout=0.4)
    assert run_steps.run_step(step, tmp_path / "logs") == 124
    time.sleep(2.5)
    assert not marker.exists()


def test_run_step_makes_a_private_log_folder(
    run_steps: ModuleType, tmp_path: Path
) -> None:
    log_dir = tmp_path / "logs"
    run_steps.run_step(_python(run_steps, "ok", "pass"), log_dir)
    assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700


def test_run_step_kills_the_group_when_the_caller_is_interrupted(
    monkeypatch: pytest.MonkeyPatch, run_steps: ModuleType, tmp_path: Path
) -> None:
    marker = tmp_path / "late.txt"
    late = (
        "import time, pathlib; time.sleep(1.5); "
        f"pathlib.Path({str(marker)!r}).write_text('x')"
    )
    code = (
        "import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-c', {late!r}]); "
        "time.sleep(30)"
    )

    def interrupted(self: object, *args: object, **kwargs: object) -> None:
        time.sleep(0.5)
        raise KeyboardInterrupt

    monkeypatch.setattr(run_steps.subprocess.Popen, "communicate", interrupted)
    step = _python(run_steps, "parent", code, timeout=30)
    with pytest.raises(KeyboardInterrupt):
        run_steps.run_step(step, tmp_path / "logs")
    time.sleep(2.5)
    assert not marker.exists()


def test_run_step_ignores_a_group_that_already_exited(
    monkeypatch: pytest.MonkeyPatch, run_steps: ModuleType, tmp_path: Path
) -> None:
    real = os.killpg

    def gone(pid: int, sig: int) -> None:
        real(pid, sig)
        raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", gone)
    step = _python(run_steps, "sleeper", "import time; time.sleep(30)", timeout=0.3)
    assert run_steps.run_step(step, tmp_path) == 124
