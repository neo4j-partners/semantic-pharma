"""The step runner of the dev helper scripts.

A step is one command with its own timeout and its own extra environment. The
runner starts it with stdin closed, so a command that waits for input gets end
of input and exits. It runs in its own process group, and a timeout ends the whole
group, because `uv run` starts its command as a child. It holds the output back,
writes it to a mode 600 log file under the log folder, and prints one line: the
step name and ok, the exit code or a timeout. It stops at the first step that
fails and returns that exit code, 124 for a timeout, as timeout(1) does.

The output stays out of the line because a build prints the database id.
"""

import contextlib
import os
import signal
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT_CODE = 124
LOG_MODE = 0o600
DIR_MODE = 0o700


@dataclass(frozen=True)
class Step:
    """One command: a name for the line and the log, argv, a timeout in seconds
    and the environment variables to add to the caller's."""

    name: str
    argv: tuple[str, ...]
    timeout: float
    extra_env: tuple[tuple[str, str], ...] = ()


Runner = Callable[[Step, Path], int]


def run_step(step: Step, log_dir: Path) -> int:
    """Run ``step`` from the repository root. Its output goes to
    ``log_dir/<name>.log``. It returns the exit code, or 124 on a timeout."""
    log_dir.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
    log = log_dir / f"{step.name.replace(' ', '-')}.log"
    env = {**os.environ, **dict(step.extra_env)}
    with subprocess.Popen(
        step.argv,
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    ) as proc:
        try:
            output, _ = proc.communicate(timeout=step.timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            output, _ = proc.communicate()
            _write_log(log, output or b"")
            return TIMEOUT_CODE
        except BaseException:
            # Ctrl-C reaches this script only, so end the step's group here.
            _kill_group(proc)
            raise
    _write_log(log, output)
    return proc.returncode


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """End the step and everything it started. A group that already exited is
    not an error."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


def _write_log(path: Path, output: bytes) -> None:
    path.touch(mode=LOG_MODE, exist_ok=True)
    path.chmod(LOG_MODE)
    path.write_bytes(output)


def run_steps(steps: Sequence[Step], log_dir: Path, runner: Runner = run_step) -> int:
    """Run each step in order, print one line per step and stop at the first
    failure. It returns 0 when every step passed, else the failed step's code."""
    for step in steps:
        code = runner(step, log_dir)
        if code == 0:
            print(f"{step.name}: ok")
            continue
        reason = "timed out" if code == TIMEOUT_CODE else f"exit {code}"
        print(f"{step.name}: {reason}, log in {log_dir}")
        return code
    return 0
