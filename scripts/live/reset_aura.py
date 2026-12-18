"""Approved live action: reset Aura. The script never pauses it.

The script takes no arguments. It calls guard.require_ready() first, then
guard.require_data(), and writes nothing when either refuses. It then reads the
expected database id, the only line of aura-b2.id in the scratch folder, and
exits when the file is missing or empty. It loads the settings and builds the
load plan from data/ and the knowledge folder under the repo root. It then calls
pharma-neo's run_reset on the scored instance. run_reset writes nothing unless
db.info() returns the recorded id. It wipes the graph, loads the plan and exports
the snapshot, and the script writes it to the scored snapshot path.

The id is secret. While run_reset runs, stdout replaces it with <recorded id>.
When the gate refuses, the script prints a fixed line, never the error, and
exits nonzero with nothing wiped.
"""

import argparse
import os
import sys
from contextlib import redirect_stdout
from typing import TextIO

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import guard  # type: ignore[import-not-found]

from pharma_semantic.neo4j import cli
from pharma_semantic.neo4j.build import BATCH_SIZE, build_plan
from pharma_semantic.neo4j.config import Neo4jSettings
from pharma_semantic.neo4j.graph import connect
from pharma_semantic.neo4j.reset import ResetRefusedError
from pharma_semantic.shared.cli_common import (
    DEFAULT_DATA,
    DEFAULT_MANIFEST,
    load_settings,
)
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR
from pharma_settings.neo4j_instance import INSTANCE_VAR, Neo4jInstance

ID_FILE = "aura-b2.id"
MASK = "<recorded id>"


class _MaskId:
    """A stdout that passes each write on at once, with the recorded id masked."""

    def __init__(self, secret: str, out: TextIO) -> None:
        self.secret = secret
        self.out = out

    def write(self, text: str) -> int:
        self.out.write(text.replace(self.secret, MASK))
        self.out.flush()
        return len(text)

    def flush(self) -> None:
        self.out.flush()


def main() -> None:
    guard.require_ready()
    guard.require_data()
    print("guard passed")
    id_path = guard.SCRATCH / ID_FILE
    try:
        expected_id = id_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        sys.exit(f"reset refused: {id_path} does not exist")
    if not expected_id:
        sys.exit(f"reset refused: {id_path} is empty")
    print(f"expected database id read from {id_path}")
    load_settings("reset_aura")
    scored = {**os.environ, INSTANCE_VAR: Neo4jInstance.SCORED.value}
    settings = Neo4jSettings.from_env(scored)
    print("settings loaded for the scored instance")
    root = guard.ROOT
    inputs = cli._inputs(
        argparse.Namespace(
            data=root / DEFAULT_DATA,
            manifest=root / DEFAULT_MANIFEST,
            knowledge=root / DEFAULT_KNOWLEDGE_DIR,
        )
    )
    plan = build_plan(inputs)
    print(f"load plan built from {root}")
    try:
        with redirect_stdout(_MaskId(expected_id, sys.stdout)):
            snapshot = cli.run_reset(
                settings, plan, expected_id, batch_size=BATCH_SIZE, connect_fn=connect
            )
    except ResetRefusedError:
        sys.exit("reset refused: the identity gate refused the recorded id")
    snapshot.write(cli.SNAPSHOT_OUT)
    print(f"done: snapshot {snapshot.sha256} in {cli.SNAPSHOT_OUT}")


if __name__ == "__main__":
    main()
