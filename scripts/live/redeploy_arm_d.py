"""Approved live action: compile, check and redeploy arm D's layer.

It runs the steps of the Fabric and Databricks runbook, 17 to 19, in one run. It
calls guard.require_ready() first, then the checks of deploy_layers.py
--databricks-only: the data folder matches its pin, PHARMA_ENV_FILE is the live
env file, and the warehouse is set, is not the shared one and has the expected
name. Nothing is written before they pass.

A run without --live stops after the dry run. It compiles into
data/semantic/databricks, never into the committed semantic/databricks. It then
validates the plan and prints the deploy dry run. The validate step creates and
drops a scratch schema, so it uses a few warehouse minutes.

With --live it checks right after the compile who owns the catalogs, the domains
and the Genie space that the run would change. It refuses with the reason when
one is not this deployment's or cannot be read, before validate and any change.
After the dry run it goes on with the live phases, in this order: build, metadata,
domains, genie, grants and snapshot. The deploy calls use the compiled plan that
validate and the dry run just checked. Grants run for the semantic catalog only.
A step that fails stops the run before any later step. Each step prints one line,
held output stays out of the log, and the snapshot step prints the layer hash.
The script never prints a SQL statement or a host. Only an owner refusal can name
the Genie space by its id.
"""

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import deploy_layers  # type: ignore[import-not-found]
import guard  # type: ignore[import-not-found]
from databricks.sdk.errors import DatabricksError

from pharma_infra.core.context import Context, InfraError
from pharma_infra.databricks import grants
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.databricks import cli
from pharma_semantic.shared.cli_common import (
    DEFAULT_DATA,
    DEFAULT_DEV_QUESTIONS,
    DEFAULT_MANIFEST,
)
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR

SCRIPT = "redeploy-arm-d"
OUT_REL = Path("data") / "semantic" / "databricks"
PLAN_NAME = "deploy_plan.json"


@dataclass(frozen=True)
class Phase:
    """One live deploy call: its step name and its plan selection."""

    name: str
    selection: tuple[str, str]


LIVE_DEPLOY = tuple(
    Phase(f"deploy {selection[-1]}", selection)
    for selection in deploy_layers.DEPLOY_SELECTIONS
)


def out_dir() -> Path:
    root: Path = guard.ROOT
    return root / OUT_REL


def compile_argv() -> list[str]:
    root: Path = guard.ROOT
    return [
        "compile",
        "--manifest",
        str(root / DEFAULT_MANIFEST),
        "--data",
        str(root / DEFAULT_DATA),
        "--knowledge",
        str(root / DEFAULT_KNOWLEDGE_DIR),
        "--dev-questions",
        str(root / DEFAULT_DEV_QUESTIONS),
        "--out",
        str(out_dir()),
    ]


def plan_argv(command: str, *tail: str) -> list[str]:
    """``command`` on the compiled plan, with ``tail`` after it."""
    return [command, "--plan", str(out_dir() / PLAN_NAME), *tail]


def refuse_shared_space(ctx: Context) -> None:
    """Refuse an existing Genie space that runs on the shared warehouse. A first
    deploy has no space id, so it has nothing to check."""
    space_env = deploy_layers.SPACE_ENV
    space_id = ctx.env.get(space_env, "")
    if not space_id:
        return
    try:
        warehouse = ctx.workspace().genie.get_space(space_id).warehouse_id
    except (DatabricksError, InfraError, ValueError) as err:
        sys.exit(f"{SCRIPT} could not read the Genie space ({type(err).__name__})")
    if warehouse == SHARED_WAREHOUSE_ID:
        sys.exit(f"{SCRIPT} refused: the Genie space runs on the shared warehouse")


def snapshot_line(output: str) -> str:
    """The snapshot's last printed line, the layer hash and path."""
    lines = output.strip().splitlines()
    if not lines:
        sys.exit(f"{SCRIPT} stopped at snapshot: no output")
    return lines[-1]


def live_calls() -> list[list[str]]:
    """The live deploy calls, one for each phase of ``LIVE_DEPLOY``."""
    return [plan_argv("deploy", *phase.selection) for phase in LIVE_DEPLOY]


def run(live: bool) -> None:
    guard.require_ready()
    ctx = deploy_layers.live_context()
    print("checks passed")
    step: Callable[[str, Callable[[], object]], str] = partial(
        deploy_layers.step, script=SCRIPT
    )
    step("compile", partial(cli.main, compile_argv()))
    if live:
        deploy_layers.check_owners(ctx, live_calls(), SCRIPT)
    step("validate", partial(cli.main, plan_argv("validate")))
    step("dry run", partial(cli.main, plan_argv("deploy", "--dry-run")))
    if not live:
        print("stopped after the dry run: pass --live to deploy")
        return
    refuse_shared_space(ctx)
    for phase, call in zip(LIVE_DEPLOY, live_calls(), strict=True):
        step(phase.name, partial(cli.main, call))
    step("grants", partial(grants.run, ctx, semantic_only=True))
    shown = step("snapshot", partial(cli.main, ["snapshot", "--dir", str(out_dir())]))
    print(snapshot_line(shown))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="after the dry run, deploy build, metadata, domains and genie, grant "
        "and take the snapshot",
    )
    run(parser.parse_args(argv).live)


if __name__ == "__main__":
    main()
