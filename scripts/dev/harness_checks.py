"""Settings, gateway and harness checks that start no batch.

It runs, in this order, pharma-infra env check, pharma-eval dry-run and
pharma-eval gateway-check --dry-run. It stops at the first step that fails and
exits with that step's code, or 124 on a timeout. Each step prints one line. The
output of each step goes to a mode 600 log under the scratch folder, in
dev-harness-checks/.

With --paid it ends with pharma-eval gateway-check, one short paid model call.

Run it from the repository root: uv run python scripts/dev/harness_checks.py
"""

import argparse
import os
import sys
from pathlib import Path

import dev_steps  # type: ignore[import-not-found]

from pharma_infra.neo4j.aura_ids import scratch_dir

DRY_RESULTS = "dry-run-results"


def log_dir() -> Path:
    return scratch_dir(os.environ) / "dev-harness-checks"


def steps(results_dir: Path, paid: bool) -> tuple[dev_steps.Step, ...]:
    free = (
        dev_steps.Step("env check", ("uv", "run", "pharma-infra", "env", "check"), 300),
        dev_steps.Step(
            "dry-run",
            ("uv", "run", "pharma-eval", "dry-run", "--results-dir", str(results_dir)),
            900,
        ),
        dev_steps.Step(
            "gateway-check dry-run",
            ("uv", "run", "pharma-eval", "gateway-check", "--dry-run"),
            300,
        ),
    )
    if not paid:
        return free
    paid_step = dev_steps.Step(
        "gateway-check", ("uv", "run", "pharma-eval", "gateway-check"), 300
    )
    return (*free, paid_step)


def main(
    argv: list[str] | None = None, runner: dev_steps.Runner = dev_steps.run_step
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--paid",
        action="store_true",
        help="also send one short paid message through the AI Gateway",
    )
    paid = parser.parse_args(argv).paid
    logs = log_dir()
    return dev_steps.run_steps(steps(logs / DRY_RESULTS, paid), logs, runner)


if __name__ == "__main__":
    sys.exit(main())
