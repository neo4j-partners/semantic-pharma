"""Checks only the code that changed: ruff, the affected tests and mypy.

It compares the working tree with a base ref, by default HEAD, so it counts
staged, unstaged and untracked files. --base REF adds the commits since REF,
and so checks a committed range. For each
changed module under src/ it finds every first-party module that imports it,
directly or through others, with grimp, the import-graph library of
lint-imports. It then selects the test files that changed, that import a
changed or affected module (read with ast), or that sit under a changed or
affected tests/**/conftest.py.

It runs, in this order, ruff check and ruff format --check on the changed .py
files, lint-imports on the whole repository when a .py file under src/ changed
or was deleted, pytest on the selected tests and mypy on the changed .py files.
lint-imports checks every import contract in well under a second, so it needs
no narrower scope. It stops
at the first failure and exits with that step's code, or 124 on a timeout. A
step with no files is left out. Only one run at a time runs steps across the
main checkout and its worktrees: they share one lock beside the main checkout.
A run waits for it and exits 124 when the wait passes --lock-timeout. SIGTERM,
as from the outer timeout, and SIGHUP end the running step's process group
before the lock is released.

For pyproject.toml changes, run Ruff, import checks and affected tests, then
exit 3 to require full CI if local checks passed. A change to uv.lock or
tests/conftest.py goes directly to CI, even when pyproject.toml also changed.
--list prints the changed files, the affected modules and the selected tests,
and exits 0 without running anything.

Selection follows Python imports only. A test that reads a data file, or loads
a script by path or in a subprocess, can be missed. CI's full run catches it.
A changed .py file outside src/ and tests/, such as a script, gets ruff and
mypy only. The script prints one line that names those files.

Run it from the repository root:
    timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null
"""

import argparse
import ast
import contextlib
import fcntl
import os
import signal
import subprocess
import sys
import time
import tomllib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import NoReturn

import dev_steps  # type: ignore[import-not-found]
import grimp
from pydantic import BaseModel, ValidationError

from pharma_infra.neo4j.aura_ids import scratch_dir

FULL_SUITE_TRIGGERS = frozenset({"pyproject.toml", "uv.lock", "tests/conftest.py"})
FULL_SUITE_CODE = 3
TIMEOUT_CODE: int = dev_steps.TIMEOUT_CODE
ERROR_CODE = 2
PYTEST_NO_TESTS_CODE = 5
SRC = "src"
TESTS = "tests"
DEFAULT_BASE = "HEAD"
LOCK_NAME = "changed-checks.lock"
LOCK_POLL_SECONDS = 0.2
DEFAULT_LOCK_TIMEOUT = 600.0
RUFF_TIMEOUT = 300.0
PYTEST_TIMEOUT = 900.0
MYPY_TIMEOUT = 900.0
LINT_IMPORTS_TIMEOUT = 120.0
EXIT_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


class ChangedChecksError(Exception):
    """A read the selection needs failed: git, pyproject.toml or a test file."""


class _ImportLinter(BaseModel):
    root_packages: list[str]


class _Tool(BaseModel):
    importlinter: _ImportLinter


class _Pyproject(BaseModel):
    tool: _Tool


@dataclass(frozen=True)
class Selection:
    """What one run checks. Paths are relative to the repository root.

    ``changed`` holds every changed path, deleted ones too. ``lint_files`` holds
    the changed .py files that still exist. ``affected_modules`` holds the
    changed and affected modules, from src/ and from the tests' helpers.
    ``untested`` holds the files of ``lint_files`` outside src/ and tests/:
    no import from a test reaches them, so no test is selected for them."""

    changed: tuple[str, ...]
    triggers: tuple[str, ...]
    lint_files: tuple[str, ...]
    affected_modules: tuple[str, ...]
    tests: tuple[str, ...]
    untested: tuple[str, ...]


@dataclass(frozen=True)
class _ParsedModule:
    """One .py file under src/ or tests/ with the modules it imports, parents
    included."""

    path: str
    name: str
    imports: frozenset[str]


# Changed files.


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(
            ["git", "--no-pager", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError) as err:
        detail = getattr(err, "stderr", "") or str(err)
        raise ChangedChecksError(f"git {' '.join(args)} failed: {detail}") from err
    return done.stdout


def changed_files(root: Path, base: str) -> tuple[str, ...]:
    """Committed, staged and unstaged changes since ``base``, plus untracked
    files, sorted. A rename counts as both its old and its new path."""
    tracked = _git(root, "diff", "--name-only", "--no-renames", "-z", base, "--")
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    paths = {p for p in (tracked + untracked).split("\0") if p}
    return tuple(sorted(paths))


# Module names.


def _module_name(rel: str) -> str | None:
    """The dotted name of a .py path: src/ is a source root, tests/ sits under
    the repository root as mypy's package bases read it. Other paths have none."""
    path = Path(rel)
    if path.suffix != ".py":
        return None
    parts = path.with_suffix("").parts
    if parts[0] == SRC:
        parts = parts[1:]
    elif parts[0] != TESTS:
        return None
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or None


def _with_parents(name: str) -> Iterator[str]:
    """``a.b.c`` loads ``a`` and ``a.b`` first."""
    parts = name.split(".")
    for end in range(1, len(parts) + 1):
        yield ".".join(parts[:end])


def _is_test_file(rel: str) -> bool:
    name = Path(rel).name
    return name.startswith("test_") or name.endswith("_test.py")


# Source side: grimp.


def _root_packages(root: Path) -> list[str]:
    path = root / "pyproject.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return _Pyproject.model_validate(data).tool.importlinter.root_packages
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as err:
        raise ChangedChecksError(
            f"{path}: no [tool.importlinter] root_packages: {err}"
        ) from err


def _affected_src(
    root: Path, changed: frozenset[str], deleted: frozenset[str]
) -> set[str]:
    """The changed src modules and every first-party module that imports one,
    directly or through others. A changed __init__.py runs on the import of
    anything in its package, so its importers include those of the package.

    grimp sees only the current tree, so the importers of a deleted module are
    found with ast first, and their own importers with grimp."""
    targets: dict[str, bool] = {}
    for rel in sorted(changed):
        name = _module_name(rel)
        if rel.startswith(f"{SRC}/") and name is not None:
            targets[name] = Path(rel).name == "__init__.py"
    gone = _src_names(deleted)
    if gone:
        for module in _parsed_modules(root, SRC, changed):
            if module.imports & gone:
                targets.setdefault(module.name, module.path.endswith("__init__.py"))
    if not targets:
        return set()
    src = str(root / SRC)
    if src not in sys.path:
        sys.path.insert(0, src)
    graph = grimp.build_graph(*_root_packages(root), cache_dir=None)
    affected = set(targets)
    for name, is_package in targets.items():
        if name in graph.modules:
            affected |= graph.find_downstream_modules(name, as_package=is_package)
    return affected


def _src_names(paths: Iterable[str]) -> set[str]:
    names = (_module_name(rel) for rel in paths if rel.startswith(f"{SRC}/"))
    return {name for name in names if name is not None}


# Imports read with ast.


def _resolve_from(module: str, is_package: bool, node: ast.ImportFrom) -> str | None:
    if node.level == 0:
        return node.module
    parts = module.split(".")
    if not is_package:
        parts = parts[:-1]
    keep = len(parts) - (node.level - 1)
    if keep < 1:
        return None
    base = parts[:keep]
    if node.module:
        base.append(node.module)
    return ".".join(base)


def _imports(tree: ast.Module, module: str, is_package: bool) -> frozenset[str]:
    """Every module an ``import a.b`` or ``from a import b`` may load, with its
    parent packages. ``b`` in ``from a import b`` counts as module ``a.b``."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_from(module, is_package, node)
            if base is None:
                continue
            names.add(base)
            names.update(f"{base}.{a.name}" for a in node.names if a.name != "*")
    return frozenset(parent for name in names for parent in _with_parents(name))


def _parsed_modules(
    root: Path, folder: str, changed: frozenset[str]
) -> list[_ParsedModule]:
    """Every .py file under ``folder``. A changed file that does not parse has no
    imports: it is selected for being changed, and ruff names the error."""
    modules = []
    for path in sorted((root / folder).rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        name = _module_name(rel)
        if name is None or "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except SyntaxError as err:
            if rel in changed:
                tree = ast.Module(body=[], type_ignores=[])
            else:
                raise ChangedChecksError(f"{rel} does not parse: {err}") from err
        except OSError as err:
            raise ChangedChecksError(f"{rel} could not be read: {err}") from err
        is_package = path.name == "__init__.py"
        modules.append(_ParsedModule(rel, name, _imports(tree, name, is_package)))
    return modules


def _affected_tests(
    modules: Sequence[_ParsedModule],
    changed: frozenset[str],
    deleted: frozenset[str],
    affected_src: set[str],
) -> set[str]:
    """Paths of the test-tree files that changed or import an affected or
    deleted module, through each other too. The root conftest.py is left out: a
    change to it triggers the full suite, and every test sits under it."""
    root_conftest = f"{TESTS}/conftest.py"
    affected = {m.path for m in modules if m.path in changed}
    affected_names = set(affected_src) | {m.name for m in modules if m.path in affected}
    affected_names |= {
        name
        for name in (_module_name(rel) for rel in deleted)
        if name is not None and name.split(".")[0] == TESTS
    }
    grew = True
    while grew:
        grew = False
        for module in modules:
            if module.path in affected or module.path == root_conftest:
                continue
            if module.imports & affected_names:
                affected.add(module.path)
                affected_names.add(module.name)
                grew = True
    return affected


def select(root: Path, changed: Sequence[str]) -> Selection:
    """The full-suite triggers, files to lint and tests to run for ``changed``."""
    changed_set = frozenset(changed)
    triggers = tuple(sorted(changed_set & FULL_SUITE_TRIGGERS))
    lint_files = tuple(
        rel for rel in changed if rel.endswith(".py") and (root / rel).is_file()
    )
    untested = tuple(rel for rel in lint_files if _module_name(rel) is None)
    if not any(rel.endswith(".py") for rel in changed):
        return Selection(tuple(changed), triggers, (), (), (), ())
    deleted = frozenset(
        rel for rel in changed if rel.endswith(".py") and not (root / rel).exists()
    )
    affected_src = _affected_src(root, changed_set, deleted)
    modules = _parsed_modules(root, TESTS, changed_set)
    affected = _affected_tests(modules, changed_set, deleted, affected_src)
    conftest_dirs = [
        Path(path).parent
        for path in affected | deleted
        if Path(path).name == "conftest.py" and path.startswith(f"{TESTS}/")
    ]
    tests = sorted(
        module.path
        for module in modules
        if _is_test_file(module.path)
        and (
            module.path in affected
            or any(Path(module.path).is_relative_to(d) for d in conftest_dirs)
        )
    )
    helpers = {m.name for m in modules if m.path in affected and m.path not in tests}
    return Selection(
        changed=tuple(changed),
        triggers=triggers,
        lint_files=lint_files,
        affected_modules=tuple(sorted(affected_src | helpers)),
        tests=tuple(tests),
        untested=untested,
    )


# Steps and the lock.


def _src_python_changed(selection: Selection) -> bool:
    """A .py file under src/ changed or was deleted, so an import contract may
    break. The contracts cover src/ packages only."""
    return any(
        rel.startswith(f"{SRC}/") and rel.endswith(".py") for rel in selection.changed
    )


def steps(selection: Selection) -> list[dev_steps.Step]:
    """ruff check, ruff format --check, lint-imports, pytest and mypy, each left
    out when it has no files. pytest with no file arguments would run the whole
    suite. lint-imports takes no file arguments: it always reads the whole graph."""
    lint = selection.lint_files
    plan = []
    config_changed = "pyproject.toml" in selection.triggers
    if lint or config_changed:
        plan.append(
            dev_steps.Step(
                "ruff check",
                ("uv", "run", "ruff", "check", "--force-exclude", *lint),
                RUFF_TIMEOUT,
            )
        )
        plan.append(
            dev_steps.Step(
                "ruff format",
                ("uv", "run", "ruff", "format", "--check", "--force-exclude", *lint),
                RUFF_TIMEOUT,
            )
        )
    if config_changed or _src_python_changed(selection):
        plan.append(
            dev_steps.Step(
                "lint-imports", ("uv", "run", "lint-imports"), LINT_IMPORTS_TIMEOUT
            )
        )
    if selection.tests:
        plan.append(
            dev_steps.Step(
                "pytest", ("uv", "run", "pytest", *selection.tests), PYTEST_TIMEOUT
            )
        )
    if lint:
        plan.append(dev_steps.Step("mypy", ("uv", "run", "mypy", *lint), MYPY_TIMEOUT))
    return plan


def _deselected_is_ok(runner: dev_steps.Runner) -> dev_steps.Runner:
    """pytest exits 5 when a marker such as 'not docker' deselects every
    selected test. Nothing failed, so that counts as passed."""

    def run(step: dev_steps.Step, log_dir: Path) -> int:
        code: int = runner(step, log_dir)
        if step.name == "pytest" and code == PYTEST_NO_TESTS_CODE:
            return 0
        return code

    return run


def _exit_on_signal(signum: int, _frame: FrameType | None) -> NoReturn:
    """Turn SIGTERM or SIGHUP into SystemExit. run_step then ends the step's
    process group, and the lock is released only after that. Without this, the
    outer timeout's SIGTERM kills Python at once, the step runs on under init
    and the lock is free while it still uses the machine."""
    raise SystemExit(128 + signum)


@contextlib.contextmanager
def _signals_exit() -> Iterator[None]:
    """Install the handler for EXIT_SIGNALS while the block runs, then restore
    the handlers that were there."""
    saved = [(sig, signal.signal(sig, _exit_on_signal)) for sig in EXIT_SIGNALS]
    try:
        yield
    finally:
        for sig, handler in saved:
            signal.signal(sig, signal.SIG_DFL if handler is None else handler)


def default_lock_path(root: Path) -> Path:
    """One path for every worktree of the repository: the scratch folder beside
    the main checkout. SCRATCH does not move it, so no run can miss the lock."""
    return scratch_dir({}, root.resolve()) / LOCK_NAME


@contextlib.contextmanager
def _machine_lock(path: Path, timeout: float) -> Iterator[bool]:
    """Hold the lock while the block runs. Yields False when the wait passed
    ``timeout`` seconds."""
    path.parent.mkdir(mode=dev_steps.DIR_MODE, parents=True, exist_ok=True)
    with path.open("a") as handle:
        deadline = time.monotonic() + timeout
        told = False
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                if not told:
                    print(f"waiting for the check lock {path}", flush=True)
                    told = True
                time.sleep(LOCK_POLL_SECONDS)
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


# Output and main.


def _print_list(title: str, items: Sequence[str]) -> None:
    print(f"{title} ({len(items)}):")
    for item in items:
        print(f"  {item}")


def _print_selection(base: str, selection: Selection) -> None:
    print(f"base: {base}")
    _print_list("changed files", selection.changed)
    _print_list("affected modules", selection.affected_modules)
    _print_list("selected tests", selection.tests)
    _print_untested(selection)


def _print_untested(selection: Selection) -> None:
    if selection.untested:
        names = ", ".join(selection.untested)
        print(f"no tests selected for changed files outside src/ and tests/: {names}")


def _full_suite_line(triggers: Sequence[str]) -> str:
    return f"full suite needed: run in CI ({', '.join(triggers)})"


def _parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check only the changed code.")
    parser.add_argument(
        "--base",
        default=DEFAULT_BASE,
        help="also count the commits since this ref (default: HEAD, so only "
        "staged, unstaged and untracked work)",
    )
    parser.add_argument(
        "--list", action="store_true", help="print the selection and run nothing"
    )
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=DEFAULT_LOCK_TIMEOUT,
        help="seconds to wait for the lock before exiting 124",
    )
    return parser.parse_args(argv)


def main(
    argv: Sequence[str] | None = None,
    runner: dev_steps.Runner = dev_steps.run_step,
    root: Path = dev_steps.ROOT,
    lock_path: Path | None = None,
) -> int:
    args = _parse(sys.argv[1:] if argv is None else argv)
    try:
        base = args.base
        changed = changed_files(root, base)
        if args.list:
            selection = select(root, changed)
            _print_selection(base, selection)
            if selection.triggers:
                print(_full_suite_line(selection.triggers))
            return 0
        triggers = tuple(sorted(frozenset(changed) & FULL_SUITE_TRIGGERS))
        if triggers and triggers != ("pyproject.toml",):
            print(_full_suite_line(triggers))
            return FULL_SUITE_CODE
        selection = select(root, changed)
    except ChangedChecksError as err:
        print(f"changed_checks: {err}")
        return ERROR_CODE
    plan = steps(selection)
    if not plan:
        print(f"no code checks: no existing .py file among {len(changed)} changed")
        return 0
    print(
        f"{len(selection.lint_files)} changed .py files, "
        f"{len(selection.affected_modules)} affected modules, "
        f"{len(selection.tests)} selected tests"
    )
    _print_untested(selection)
    lock = lock_path or default_lock_path(root)
    with _signals_exit(), _machine_lock(lock, args.lock_timeout) as got:
        if not got:
            print(f"changed_checks: lock wait passed {args.lock_timeout:g} s")
            return TIMEOUT_CODE
        log_dir = scratch_dir(os.environ) / "dev-changed-checks"
        code: int = dev_steps.run_steps(plan, log_dir, _deselected_is_ok(runner))
    print("changed_checks: passed" if code == 0 else f"changed_checks: exit {code}")
    if not code and selection.triggers:
        print(_full_suite_line(selection.triggers))
        code = FULL_SUITE_CODE
    return code


if __name__ == "__main__":
    sys.exit(main())
