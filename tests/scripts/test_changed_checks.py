"""changed_checks.py: checks only the code that changed.

Each test builds a small git repository under tmp_path with one source package
and three test files, changes some files and calls the script in process with a
fake runner. No test runs ruff, pytest or mypy, and nothing calls a live service.

    src/ccpkg/a.py           VALUE = 1
    src/ccpkg/b.py           imports ccpkg.a
    tests/x/conftest.py
    tests/x/_fakes.py        a test helper
    tests/x/test_uses_a.py   from ccpkg import a; from ._fakes import FAKE
    tests/x/test_uses_b.py   import ccpkg.b
    tests/y/test_plain.py    imports neither module
"""

import fcntl
import importlib.util
import os
import signal
import subprocess  # noqa: TID251 - the fixture repo needs git
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Protocol

import pytest

_DEV = Path(__file__).resolve().parents[2] / "scripts" / "dev"

FILES = {
    "pyproject.toml": '[tool.importlinter]\nroot_packages = ["ccpkg"]\n',
    "README.md": "# demo\n",
    "data/rows.csv": "a,b\n1,2\n",
    "src/ccpkg/__init__.py": "",
    "src/ccpkg/a.py": "VALUE = 1\n",
    "src/ccpkg/b.py": "from ccpkg import a\n\nDOUBLE = a.VALUE * 2\n",
    "tests/conftest.py": "",
    "tests/x/conftest.py": "",
    "tests/x/_fakes.py": "FAKE = 1\n",
    "tests/x/test_uses_a.py": (
        "from ccpkg import a\n\nfrom ._fakes import FAKE\n\n\n"
        "def test_a() -> None:\n    assert a.VALUE == FAKE\n"
    ),
    "tests/x/test_uses_b.py": (
        "import ccpkg.b\n\n\ndef test_b() -> None:\n    assert ccpkg.b.DOUBLE == 2\n"
    ),
    "tests/y/test_plain.py": (
        "import os\n\n\ndef test_plain() -> None:\n    assert os\n"
    ),
}
TEST_A = "tests/x/test_uses_a.py"
TEST_B = "tests/x/test_uses_b.py"
TEST_PLAIN = "tests/y/test_plain.py"


class _Step(Protocol):
    name: str
    argv: tuple[str, ...]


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

    def args(self, name: str) -> list[str]:
        """The file arguments of the named step: the argv items that are paths."""
        (step,) = [step for step in self.ran if step.name == name]
        return [arg for arg in step.argv if arg.endswith(".py")]


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(repo),
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return done.stdout


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel, text in FILES.items():
        _write(root, rel, text)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "start")
    return root


@pytest.fixture
def cc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ModuleType]:
    """The script as a module. sys.path is restored after the test, because the
    script puts the repository's src folder on it for grimp."""
    monkeypatch.setenv("SCRATCH", str(tmp_path / "scratch"))
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.syspath_prepend(str(_DEV))
    spec = importlib.util.spec_from_file_location(
        "changed_checks", _DEV / "changed_checks.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError("changed_checks")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module


def _main(
    cc: ModuleType,
    repo: Path,
    runner: FakeRunner,
    *args: str,
    lock: Path | None = None,
) -> int:
    lock_path = lock or repo.parent / "changed-checks.lock"
    code: int = cc.main(list(args), runner=runner, root=repo, lock_path=lock_path)
    return code


def _selection(cc: ModuleType, repo: Path) -> tuple[list[str], list[str]]:
    """The selected tests and affected modules for the working tree against HEAD."""
    changed = cc.changed_files(repo, cc.DEFAULT_BASE)
    sel = cc.select(repo, changed)
    return list(sel.tests), list(sel.affected_modules)


# Acceptance cases from LIGHT-DEV.md.


def test_a_changed_module_selects_tests_that_import_it_or_an_importer(
    cc: ModuleType, repo: Path
) -> None:
    """b.py imports a. Changing a selects the test that imports a with
    ``from ccpkg import a`` and the one that imports b with ``import ccpkg.b``."""
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    tests, modules = _selection(cc, repo)
    assert tests == [TEST_A, TEST_B]
    assert "ccpkg.a" in modules
    assert "ccpkg.b" in modules


def test_a_test_that_imports_neither_module_is_not_selected(
    cc: ModuleType, repo: Path
) -> None:
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    tests, _ = _selection(cc, repo)
    assert TEST_PLAIN not in tests


def test_a_change_to_b_does_not_select_the_test_that_imports_only_a(
    cc: ModuleType, repo: Path
) -> None:
    _write(repo, "src/ccpkg/b.py", "from ccpkg import a\n\nDOUBLE = 2\n")
    tests, modules = _selection(cc, repo)
    assert tests == [TEST_B]
    assert "ccpkg.a" not in modules


def test_docs_and_csv_changes_run_no_steps_and_exit_0(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "README.md", "# changed\n")
    _write(repo, "data/rows.csv", "a,b\n3,4\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 0
    assert runner.ran == []
    assert "no code checks" in capsys.readouterr().out


@pytest.mark.parametrize("rel", ["uv.lock", "tests/conftest.py"])
def test_a_full_suite_trigger_exits_3_and_runs_nothing(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str], rel: str
) -> None:
    _write(repo, rel, "# changed\n")
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 3
    assert runner.ran == []
    out = capsys.readouterr().out
    assert "full suite needed: run in CI" in out
    assert rel in out


def test_pyproject_with_source_checks_locally_then_requests_ci(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "pyproject.toml", FILES["pyproject.toml"] + "# moved\n")
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 3
    assert runner.names == [
        "ruff check",
        "ruff format",
        "lint-imports",
        "pytest",
        "mypy",
    ]
    assert runner.args("pytest") == [TEST_A, TEST_B]
    assert "full suite needed: run in CI" in capsys.readouterr().out


def test_pyproject_alone_checks_lint_and_contracts_without_unfiltered_pytest(
    cc: ModuleType, repo: Path
) -> None:
    _write(repo, "pyproject.toml", FILES["pyproject.toml"] + "# contracts\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 3
    assert runner.names == ["ruff check", "ruff format", "lint-imports"]
    failed = FakeRunner({"lint-imports": 1})
    assert _main(cc, repo, failed) == 1


def test_a_lockfile_change_still_defers_to_ci(cc: ModuleType, repo: Path) -> None:
    _write(repo, "pyproject.toml", FILES["pyproject.toml"] + "# dependencies\n")
    _write(repo, "uv.lock", "# changed\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 3
    assert not runner.ran


def test_a_folder_conftest_selects_every_test_under_it_and_none_outside(
    cc: ModuleType, repo: Path
) -> None:
    _write(repo, "tests/x/conftest.py", "import pytest\n")
    tests, _ = _selection(cc, repo)
    assert tests == [TEST_A, TEST_B]


def test_a_second_run_waits_for_the_lock_then_runs(
    cc: ModuleType, repo: Path, tmp_path: Path
) -> None:
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    lock = tmp_path / "held.lock"
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        timer = threading.Timer(0.5, fcntl.flock, (held, fcntl.LOCK_UN))
        timer.start()
        runner = FakeRunner()
        started = time.monotonic()
        code = _main(cc, repo, runner, "--lock-timeout", "10", lock=lock)
        waited = time.monotonic() - started
        timer.join()
    assert code == 0
    assert waited >= 0.4
    assert runner.names == [
        "ruff check",
        "ruff format",
        "lint-imports",
        "pytest",
        "mypy",
    ]


def test_a_lock_wait_past_the_timeout_exits_124_and_runs_nothing(
    cc: ModuleType, repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    lock = tmp_path / "held.lock"
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        runner = FakeRunner()
        code = _main(cc, repo, runner, "--lock-timeout", "0.3", lock=lock)
    assert code == 124
    assert runner.ran == []
    assert "lock" in capsys.readouterr().out


# Clarifications from arq and the rest of the spec.


def test_steps_run_in_order_on_the_changed_files_and_the_selected_tests(
    cc: ModuleType, repo: Path
) -> None:
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 0
    assert runner.names == [
        "ruff check",
        "ruff format",
        "lint-imports",
        "pytest",
        "mypy",
    ]
    assert runner.args("ruff check") == ["src/ccpkg/a.py"]
    assert runner.args("ruff format") == ["src/ccpkg/a.py"]
    assert runner.args("pytest") == [TEST_A, TEST_B]
    assert runner.args("mypy") == ["src/ccpkg/a.py"]


def test_the_first_failed_step_stops_the_run_with_its_code(
    cc: ModuleType, repo: Path
) -> None:
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner({"ruff format": 1})
    assert _main(cc, repo, runner) == 1
    assert runner.names == ["ruff check", "ruff format"]


def test_pytest_is_skipped_when_no_test_is_selected(cc: ModuleType, repo: Path) -> None:
    """A plain pytest with no file arguments runs the whole suite, so the step
    is left out."""
    _write(repo, "src/ccpkg/c.py", "UNUSED = 1\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 0
    assert runner.names == ["ruff check", "ruff format", "lint-imports", "mypy"]


def test_pytest_with_every_selected_test_deselected_counts_as_passed(
    cc: ModuleType, repo: Path
) -> None:
    """pytest exits 5 when a marker such as 'not docker' deselects every test."""
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner({"pytest": 5})
    assert _main(cc, repo, runner) == 0
    assert runner.names == [
        "ruff check",
        "ruff format",
        "lint-imports",
        "pytest",
        "mypy",
    ]


def test_deleted_files_are_left_out_of_the_step_arguments(
    cc: ModuleType, repo: Path
) -> None:
    """The test that imports the deleted module still runs, so it shows the break."""
    (repo / "src/ccpkg/b.py").unlink()
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 0
    assert runner.args("ruff check") == ["src/ccpkg/a.py"]
    assert runner.args("mypy") == ["src/ccpkg/a.py"]
    assert runner.args("pytest") == [TEST_A, TEST_B]


def test_lint_imports_runs_on_the_whole_repository_after_a_src_change(
    cc: ModuleType, repo: Path
) -> None:
    """The import contracts span every src/ package, so the step gets no file
    arguments, and a broken contract stops the run before pytest."""
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner({"lint-imports": 1})
    assert _main(cc, repo, runner) == 1
    assert runner.names == ["ruff check", "ruff format", "lint-imports"]
    (step,) = [step for step in runner.ran if step.name == "lint-imports"]
    assert step.argv == ("uv", "run", "lint-imports")


def test_a_deleted_src_module_alone_runs_lint_imports(
    cc: ModuleType, repo: Path
) -> None:
    """With no .py file left to lint, the deletion can still break a contract."""
    (repo / "src/ccpkg/c.py").write_text("UNUSED = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "add c")
    (repo / "src/ccpkg/c.py").unlink()
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 0
    assert runner.names == ["lint-imports"]


def test_a_deleted_src_module_selects_the_tests_of_its_importers(
    cc: ModuleType, repo: Path
) -> None:
    """grimp sees only the current tree, so b's import of the deleted a is read
    with ast. test_uses_b imports b, which breaks, so it is selected."""
    (repo / "src/ccpkg/a.py").unlink()
    tests, modules = _selection(cc, repo)
    assert tests == [TEST_A, TEST_B]
    assert "ccpkg.b" in modules


def test_a_deleted_helper_selects_the_tests_that_imported_it(
    cc: ModuleType, repo: Path
) -> None:
    (repo / "tests/x/_fakes.py").unlink()
    tests, _ = _selection(cc, repo)
    assert tests == [TEST_A]


def test_a_deleted_folder_conftest_selects_every_test_under_its_folder(
    cc: ModuleType, repo: Path
) -> None:
    (repo / "tests/x/conftest.py").unlink()
    tests, _ = _selection(cc, repo)
    assert tests == [TEST_A, TEST_B]


def test_a_deleted_test_file_is_not_selected(cc: ModuleType, repo: Path) -> None:
    (repo / TEST_B).unlink()
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    tests, _ = _selection(cc, repo)
    assert tests == [TEST_A]


def test_a_changed_helper_selects_the_tests_that_import_it(
    cc: ModuleType, repo: Path
) -> None:
    """test_uses_a imports the helper with ``from ._fakes import FAKE``."""
    _write(repo, "tests/x/_fakes.py", "FAKE = 2\n")
    tests, _ = _selection(cc, repo)
    assert tests == [TEST_A]


def test_a_changed_test_file_is_selected(cc: ModuleType, repo: Path) -> None:
    more = "\n\ndef test_more() -> None:\n    pass\n"
    _write(repo, TEST_PLAIN, FILES[TEST_PLAIN] + more)
    tests, _ = _selection(cc, repo)
    assert tests == [TEST_PLAIN]


def _branch_with_every_kind_of_change(repo: Path) -> None:
    """One committed, one staged, one unstaged and one untracked change."""
    _git(repo, "checkout", "-q", "-b", "work")
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    _git(repo, "commit", "-q", "-am", "committed")
    _write(repo, "src/ccpkg/b.py", "from ccpkg import a\n\nDOUBLE = 4\n")
    _git(repo, "add", "src/ccpkg/b.py")
    _write(repo, "README.md", "# unstaged\n")
    _write(repo, "tests/y/test_new.py", "def test_new() -> None:\n    pass\n")


def test_the_default_base_counts_staged_unstaged_and_untracked_work_only(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _branch_with_every_kind_of_change(repo)
    assert _main(cc, repo, FakeRunner(), "--list") == 0
    out = capsys.readouterr().out
    assert "base: HEAD" in out
    for rel in ("README.md", "src/ccpkg/b.py", "tests/y/test_new.py"):
        assert f"  {rel}\n" in out
    assert "  src/ccpkg/a.py\n" not in out


def test_base_adds_the_commits_since_the_ref(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _branch_with_every_kind_of_change(repo)
    assert _main(cc, repo, FakeRunner(), "--list", "--base", "main") == 0
    out = capsys.readouterr().out
    for rel in ("README.md", "src/ccpkg/a.py", "src/ccpkg/b.py", "tests/y/test_new.py"):
        assert f"  {rel}\n" in out


def test_a_changed_script_gets_ruff_and_mypy_and_a_line_naming_the_gap(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Tests load scripts by path, so no import reaches them and CI is the
    backstop. The line shows that gap."""
    _write(repo, "scripts/tool.py", "print(1)\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner) == 0
    assert runner.names == ["ruff check", "ruff format", "mypy"]
    assert runner.args("mypy") == ["scripts/tool.py"]
    out = capsys.readouterr().out
    assert (
        "no tests selected for changed files outside src/ and tests/: scripts/tool.py"
        in out
    )


def test_no_gap_line_when_only_src_changed(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    assert _main(cc, repo, FakeRunner()) == 0
    assert "no tests selected" not in capsys.readouterr().out


def test_list_prints_the_selection_and_runs_nothing(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner, "--list") == 0
    assert runner.ran == []
    out = capsys.readouterr().out
    for text in ("src/ccpkg/a.py", "ccpkg.b", TEST_A, TEST_B):
        assert text in out
    assert TEST_PLAIN not in out


def test_list_names_a_full_suite_trigger_and_exits_0(
    cc: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "pyproject.toml", FILES["pyproject.toml"] + "# changed\n")
    runner = FakeRunner()
    assert _main(cc, repo, runner, "--list") == 0
    assert runner.ran == []
    assert "full suite needed: run in CI (pyproject.toml)" in capsys.readouterr().out


def test_the_default_lock_is_one_path_for_every_worktree(
    cc: ModuleType, repo: Path, tmp_path: Path
) -> None:
    """A linked worktree gets the same lock path as its main checkout, and the
    SCRATCH variable does not move it."""
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", str(linked))
    assert cc.default_lock_path(linked) == cc.default_lock_path(repo)
    expected = (tmp_path / "repo-scratch").resolve()
    assert cc.default_lock_path(repo).parent.resolve() == expected


_SIGTERM_DRIVER = """
import sys
from pathlib import Path
dev, repo, lock, pid_file = sys.argv[1:5]
sys.path.insert(0, dev)
import importlib.util
path = dev + "/changed_checks.py"
spec = importlib.util.spec_from_file_location("changed_checks", path)
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)
child = (
    "import os, sys, time; "
    "open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(120)"
)
step = cc.dev_steps.Step("sleeper", (sys.executable, "-c", child, pid_file), 120)
cc.steps = lambda selection: [step]
sys.exit(cc.main([], root=Path(repo), lock_path=Path(lock)))
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_for(check: Callable[[], object], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_a_sigterm_ends_the_running_step_before_the_lock_is_released(
    repo: Path, tmp_path: Path
) -> None:
    """The outer timeout sends SIGTERM. The step's process group must end with
    the script, not keep running under init after the lock is free."""
    _write(repo, "src/ccpkg/a.py", "VALUE = 2\n")
    lock = tmp_path / "held.lock"
    pid_file = tmp_path / "child.pid"
    env = {**os.environ, "SCRATCH": str(tmp_path / "scratch")}
    argv = [sys.executable, "-c", _SIGTERM_DRIVER, str(_DEV), str(repo)]
    driver = subprocess.Popen(  # noqa: S603
        [*argv, str(lock), str(pid_file)], env=env, stdin=subprocess.DEVNULL
    )
    child = 0
    try:
        assert _wait_for(lambda: pid_file.exists() and pid_file.read_text(), 30)
        child = int(pid_file.read_text())
        assert _alive(child)
        driver.send_signal(signal.SIGTERM)
        assert driver.wait(timeout=30) == 128 + signal.SIGTERM
        assert _wait_for(lambda: not _alive(child), 5), "the step outlived the script"
        with lock.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        if child and _alive(child):
            os.kill(child, signal.SIGKILL)
        if driver.poll() is None:
            driver.kill()
            driver.wait()
