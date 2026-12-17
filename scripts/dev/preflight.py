"""Offline preflight: the checks that run before any live step.

It runs, in this order, pytest, ruff check, ruff format --check, mypy and
lint-imports. It stops at the first one that fails and exits with that step's
code, or 124 when it timed out. Each step prints one line. The output of each
step goes to a mode 600 log under the scratch folder, in dev-preflight/.

Run it from the repository root: uv run python scripts/dev/preflight.py
"""

import os
import sys
from pathlib import Path

import dev_steps  # type: ignore[import-not-found]

from pharma_infra.neo4j.aura_ids import scratch_dir

STEPS = (
    dev_steps.Step("pytest", ("uv", "run", "pytest"), 3600),
    dev_steps.Step("ruff check", ("uv", "run", "ruff", "check"), 600),
    dev_steps.Step("ruff format", ("uv", "run", "ruff", "format", "--check"), 600),
    dev_steps.Step("mypy", ("uv", "run", "mypy"), 1800),
    dev_steps.Step("lint-imports", ("uv", "run", "lint-imports"), 600),
)


def log_dir() -> Path:
    return scratch_dir(os.environ) / "dev-preflight"


def main(runner: dev_steps.Runner = dev_steps.run_step) -> int:
    return dev_steps.run_steps(STEPS, log_dir(), runner)


if __name__ == "__main__":
    sys.exit(main())
