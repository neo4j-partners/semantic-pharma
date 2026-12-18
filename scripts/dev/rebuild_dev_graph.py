"""Rebuild the dev graph on Aura instance 2, check it and write its snapshot.

It reads the database id of instance 2 from aura-2.dbid in the scratch folder.
Run `uv run pharma-infra neo4j aura record-ids` first. A missing or empty file
stops the script with exit 2 before any step. It then runs, in this order,
pharma-neo build --expect-db-id <id>, pharma-neo check and pharma-neo snapshot
--out <scratch>/dev-layer.cypher. Each runs with PHARMA_NEO4J_INSTANCE=dev in its
own environment only, never in .env. The script stops at the first step that
fails and exits with that step's code, or 124 on a timeout.

It prints one line per step and never prints the id. The output of each step goes
to a mode 600 log under the scratch folder, in dev-rebuild/, because a build
prints the database id.

Run it from the repository root: uv run python scripts/dev/rebuild_dev_graph.py
"""

import os
import sys
from pathlib import Path

import dev_steps  # type: ignore[import-not-found]

from pharma_infra.neo4j.aura_ids import scratch_dir
from pharma_infra.neo4j.aura_instances import DEV
from pharma_settings.neo4j_instance import INSTANCE_VAR, Neo4jInstance

USAGE_CODE = 2
DEV_ENV = ((INSTANCE_VAR, Neo4jInstance.DEV.value),)
SNAPSHOT_FILE = "dev-layer.cypher"


class MissingIdError(Exception):
    """The id file of instance 2 is missing, unreadable or empty."""


def expected_id(scratch: Path) -> str:
    """The recorded id of instance 2. A missing or empty file raises."""
    path = scratch / DEV.dbid_file
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError as err:
        raise MissingIdError(f"{path.name} is missing or unreadable") from err
    if not text:
        raise MissingIdError(f"{path.name} is empty")
    return text


def steps(scratch: Path, db_id: str) -> tuple[dev_steps.Step, ...]:
    base = ("uv", "run", "pharma-neo")
    out = str(scratch / SNAPSHOT_FILE)
    return (
        dev_steps.Step(
            "build", (*base, "build", "--expect-db-id", db_id), 1800, DEV_ENV
        ),
        dev_steps.Step("check", (*base, "check"), 600, DEV_ENV),
        dev_steps.Step("snapshot", (*base, "snapshot", "--out", out), 600, DEV_ENV),
    )


def main(runner: dev_steps.Runner = dev_steps.run_step) -> int:
    scratch = scratch_dir(os.environ)
    try:
        db_id = expected_id(scratch)
    except MissingIdError as err:
        print(f"{err}. Run pharma-infra neo4j aura record-ids.", file=sys.stderr)
        return USAGE_CODE
    return dev_steps.run_steps(steps(scratch, db_id), scratch / "dev-rebuild", runner)


if __name__ == "__main__":
    sys.exit(main())
