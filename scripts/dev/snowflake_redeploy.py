"""Compile, check and redeploy the Snowflake semantic layer.

It runs the steps of runbook section 6. It needs --catalog, the frozen catalog
file from pharma-sf catalog. Never freeze it again after a layer deploy, because
the deploy writes comments on data tables. A missing catalog file stops the
script with exit 2 before any step.

A run without --live compiles the layer into runs-local/snowflake-layer and
checks that the compiled check_policy join normalizes its key with
the check_policy join shape. It then stops. It calls no live service.

With --live it goes on with pharma-sf deploy, pharma-sf preflight and
the table fingerprints, in that order, and stops at the first step that fails.
A deploy that fails or loses its connection must be run again before anything
else, because the layer can be left half built.

It prints one line per step. The output of each step goes to a mode 600 log under
the scratch folder, in dev-snowflake/.

Run it from the repository root:
uv run python scripts/dev/snowflake_redeploy.py --catalog <FILE> [--live]
"""

import argparse
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from scripts.dev import dev_steps
else:
    import dev_steps

from pharma_infra.neo4j.aura_ids import scratch_dir

USAGE_CODE = 2
PLAN_DIR = dev_steps.ROOT / "runs-local" / "snowflake-layer"
FUNCTIONS_FILE = "30_functions.sql"
JOIN_MARKER = "kt.alias = LOWER(TRIM(REGEXP_REPLACE("
UV = ("uv", "run")


def log_dir() -> Path:
    return scratch_dir(os.environ) / "dev-snowflake"


def compile_steps(catalog: Path, plan_dir: Path) -> tuple[dev_steps.Step, ...]:
    argv = (*UV, "pharma-sf", "compile", "--manifest", "data/manifest.json")
    return (
        dev_steps.Step(
            "compile",
            (*argv, "--catalog", str(catalog), "--out", str(plan_dir)),
            900,
        ),
    )


def live_steps(plan_dir: Path) -> tuple[dev_steps.Step, ...]:
    plan = str(plan_dir)
    return (
        dev_steps.Step(
            "deploy", (*UV, "pharma-sf", "deploy", "--plan-dir", plan), 3600
        ),
        dev_steps.Step(
            "preflight",
            (*UV, "pharma-sf", "preflight", "--plan-dir", plan),
            1800,
        ),
        dev_steps.Step(
            "fingerprints", (*UV, "python", "-m", "pharma_eval.fingerprints"), 1800
        ),
    )


def join_is_normalized(plan_dir: Path) -> bool:
    """True when the compiled functions file normalizes the check_policy key.

    A plan folder with no functions file raises, so a changed layout is never
    read as a pass."""
    found = sorted(plan_dir.rglob(FUNCTIONS_FILE))
    if not found:
        raise FileNotFoundError(f"no {FUNCTIONS_FILE} under {plan_dir}")
    return any(JOIN_MARKER in path.read_text() for path in found)


def main(
    argv: list[str] | None = None,
    runner: dev_steps.Runner = dev_steps.run_step,
    plan_dir: Path = PLAN_DIR,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument(
        "--live",
        action="store_true",
        help="after the compile check, deploy, run the preflight and fingerprints",
    )
    args = parser.parse_args(argv)
    catalog = args.catalog.resolve()
    if not catalog.is_file():
        print(
            f"{catalog.name} is not a file. Keep the frozen catalog.",
            file=sys.stderr,
        )
        return USAGE_CODE
    logs = log_dir()
    code = dev_steps.run_steps(compile_steps(catalog, plan_dir), logs, runner)
    if code:
        return code
    if not join_is_normalized(plan_dir):
        print(f"{FUNCTIONS_FILE} lacks {JOIN_MARKER}: the join is not normalized")
        return 1
    print("check_policy join: ok")
    if not args.live:
        print("stopped after the compile check: pass --live to deploy")
        return 0
    return dev_steps.run_steps(live_steps(plan_dir), logs, runner)


if __name__ == "__main__":
    sys.exit(main())
