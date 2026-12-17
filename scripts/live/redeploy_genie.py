"""Approved live action: redeploy Genie.

The script calls guard.require_ready() and then guard.require_data(), and loads
nothing when either refuses, so the plan is only built from data/ when it is the
version contracts/tables.json pins. It then loads the settings, refuses the
shared warehouse 1ad956697a680c71, signs in and refuses a Genie space that runs
on the shared warehouse, all before any write. Both checks follow federation_check.py.

It runs ``pharma-dbx deploy --section genie`` on the plan deploy builds in
memory from the repo's data/manifest.json and data/, so nothing in the git
worktree changes and only the Genie space step runs. The knowledge folder and
the dev questions are the CLI's defaults, made absolute under the repo root.
Deploy updates the space in PHARMA_GENIE_SPACE_ID on DATABRICKS_WAREHOUSE_ID.
A deploy that exits nonzero stops the script with exit 1.

It prints one line per step and last the Genie space id.
"""

import sys

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import guard  # type: ignore[import-not-found]
from databricks.sdk.errors import DatabricksError

from pharma_eval.agent.config import DATABRICKS_ENV_DEFAULTS
from pharma_infra.core.context import Context, InfraError
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.databricks.cli import main as pharma_dbx
from pharma_semantic.shared.cli_common import DEFAULT_DEV_QUESTIONS
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR

WAREHOUSE_ENV = DATABRICKS_ENV_DEFAULTS["warehouse_id_env"]
SPACE_ENV = DATABRICKS_ENV_DEFAULTS["genie_space_id_env"]
SECTION = "genie"


def main() -> None:
    guard.require_ready()
    guard.require_data()
    print("guard passed")
    ctx = Context.create(dry_run=False, assume_yes=False)
    try:
        ctx.require_env(WAREHOUSE_ENV, SPACE_ENV)
    except InfraError as err:
        sys.exit(f"redeploy Genie refused: {err}")
    warehouse_id: str = ctx.get(WAREHOUSE_ENV)
    space_id: str = ctx.get(SPACE_ENV)
    if warehouse_id == SHARED_WAREHOUSE_ID:
        sys.exit(f"redeploy Genie refused: {warehouse_id} is the shared warehouse")
    try:
        space_warehouse = ctx.workspace().genie.get_space(space_id).warehouse_id
    except (DatabricksError, InfraError, ValueError) as err:
        sys.exit(f"redeploy Genie could not sign in: {err}")
    if space_warehouse == SHARED_WAREHOUSE_ID:
        sys.exit(
            f"redeploy Genie refused: Genie space {space_id} runs on"
            f" {space_warehouse}, the shared warehouse"
        )
    print(f"warehouse {warehouse_id}, Genie space {space_id} on {space_warehouse}")
    data = guard.ROOT / "data"
    argv = ["deploy", "--manifest", str(data / "manifest.json"), "--data", str(data)]
    argv += ["--knowledge", str(guard.ROOT / DEFAULT_KNOWLEDGE_DIR)]
    argv += ["--dev-questions", str(guard.ROOT / DEFAULT_DEV_QUESTIONS)]
    print(f"deploying the {SECTION} section", flush=True)
    if code := pharma_dbx([*argv, "--section", SECTION]):
        sys.exit(f"redeploy Genie stopped: pharma-dbx deploy exited {code}")
    print(f"done: Genie space {space_id} redeployed")


if __name__ == "__main__":
    main()
