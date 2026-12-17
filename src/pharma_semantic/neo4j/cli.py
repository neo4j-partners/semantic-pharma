"""``pharma-neo``: build, check, snapshot, reset and serve the knowledge layer.

``build``, ``check``, ``snapshot`` and ``serve`` connect with NEO4J_URI,
NEO4J_USERNAME and NEO4J_PASSWORD, plus NEO4J_DATABASE when it is set.
PHARMA_NEO4J_INSTANCE=dev reads the TWO_NEO4J_* names instead, and ``scored`` or
unset reads NEO4J_*. The selector is read from the shell only, never from .env.
``reset --expect-db-id <id>`` needs the selector set to ``scored`` or ``dev``. It
refuses a localhost URI, and refuses before any write unless ``db.info()`` returns
exactly that id. It then wipes the graph, runs the build and writes the snapshot,
all on one connection. A scored reset writes the snapshot path by default. A dev
reset needs ``--out`` outside the repo's semantic/neo4j/snapshot/.
``build --expect-db-id <id>`` passes the same id check, then wipes the graph and
loads it on one connection. It allows an unset selector and a localhost URI, and
writes no snapshot. ``build --dry-run`` needs no id and never connects.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from neo4j.exceptions import DriverError, Neo4jError

from pharma_semantic.neo4j import cypher
from pharma_semantic.neo4j.build import BATCH_SIZE, BuildInputs, build_plan, load
from pharma_semantic.neo4j.catalog import ManifestCatalogReader
from pharma_semantic.neo4j.checks import mismatches, plan_checks, source_checks
from pharma_semantic.neo4j.config import Neo4jSettings, SettingsError
from pharma_semantic.neo4j.graph import Graph, connect
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.neo4j.reference import ReferenceDataError
from pharma_semantic.neo4j.reset import (
    WIPE_QUERY,
    Connect,
    check_identity,
    check_target,
    reset_out,
)
from pharma_semantic.neo4j.snapshot import Snapshot, export
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.cli_common import (
    DEFAULT_DATA,
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_OK,
    MANIFEST_NAME,
    load_settings,
)
from pharma_semantic.shared.knowledge import (
    DEFAULT_KNOWLEDGE_DIR,
    KnowledgeError,
    load_knowledge,
)
from pharma_semantic.shared.manifest import ManifestError, load_manifest
from pharma_semantic.shared.reference import load_imported
from pharma_semantic.shared.tool_contract import ToolResult
from pharma_settings.neo4j_instance import INSTANCE_VAR

SNAPSHOT_OUT = cypher.CYPHER_DIR / "snapshot" / "layer.cypher"


def _inputs(args: argparse.Namespace) -> BuildInputs:
    manifest_path = args.manifest or args.data / MANIFEST_NAME
    manifest = load_manifest(manifest_path)
    kb = load_knowledge(args.knowledge)
    return BuildInputs(
        manifest=manifest,
        kb=kb,
        catalog=ManifestCatalogReader(manifest),
        imported=load_imported(kb),
    )


def _plan_summary(plan: LoadPlan, out: TextIO) -> None:
    for name, count in plan.expected_counts().items():
        print(f"{count:8d}  {name}", file=out)
    for line in plan.dangling():
        print(f"skipped   {line}", file=out)


def run_build(
    settings: Neo4jSettings,
    plan: LoadPlan,
    expected_id: str,
    *,
    batch_size: int,
    connect_fn: Connect,
) -> int:
    """Pass the identity gate, then wipe and load ``plan`` on one connection, and
    return the number of load statements. Nothing is written before the gate
    passes. The wipe drops every relationship and property the plan no longer
    holds, which a MERGE load alone keeps."""
    with connect_fn(settings) as graph:
        db_id = check_identity(graph, expected_id)
        instance = settings.instance.value if settings.instance else "unset"
        print(f"build: instance {instance}, database id {db_id}")
        graph.write(WIPE_QUERY)
        return load(graph, plan, batch_size)


def cmd_build(args: argparse.Namespace) -> int:
    if not args.dry_run and args.expect_db_id is None:
        raise SettingsError(
            "build wipes the graph, so it needs --expect-db-id <the id db.info() "
            "returns>. --dry-run needs none"
        )
    plan = build_plan(_inputs(args))
    _plan_summary(plan, sys.stdout)
    if args.dry_run:
        return EXIT_OK
    runs = run_build(
        Neo4jSettings.from_env(),
        plan,
        args.expect_db_id,
        batch_size=args.batch_size,
        connect_fn=connect,
    )
    print(f"ran {runs} statements")
    return EXIT_OK


def cmd_check(args: argparse.Namespace) -> int:
    inputs = _inputs(args)
    plan = build_plan(inputs)
    with connect(Neo4jSettings.from_env()) as graph:
        checks = plan_checks(graph, plan) + source_checks(graph, inputs.catalog)
    failed = mismatches(checks)
    for c in failed:
        print(f"MISMATCH {c.basis:6s} {c.name}: expected {c.expected}, got {c.actual}")
    print(f"{len(checks) - len(failed)} of {len(checks)} count checks pass")
    return EXIT_FAILED if failed else EXIT_OK


def cmd_snapshot(args: argparse.Namespace) -> int:
    with connect(Neo4jSettings.from_env()) as graph:
        snapshot = export(graph)
    snapshot.write(args.out)
    print(f"{snapshot.sha256}  {args.out}")
    return EXIT_OK


def run_reset(
    settings: Neo4jSettings,
    plan: LoadPlan,
    expected_id: str,
    *,
    batch_size: int,
    connect_fn: Connect,
) -> Snapshot:
    """Pass the identity gate, then wipe, load ``plan`` and export, all on one
    connection. Nothing is written before the gate passes."""
    check_target(settings)
    with connect_fn(settings) as graph:
        db_id = check_identity(graph, expected_id)
        print(f"reset: instance {settings.instance}, database id {db_id}")
        graph.write(WIPE_QUERY)
        runs = load(graph, plan, batch_size)
        print(f"ran {runs} statements")
        return export(graph)


def cmd_reset(args: argparse.Namespace) -> int:
    settings = Neo4jSettings.from_env()
    out = reset_out(settings, args.out, SNAPSHOT_OUT)
    plan = build_plan(_inputs(args))
    snapshot = run_reset(
        settings,
        plan,
        args.expect_db_id,
        batch_size=args.batch_size,
        connect_fn=connect,
    )
    snapshot.write(out)
    print(f"{snapshot.sha256}  {out}")
    return EXIT_OK


def serve(graph: Graph, lines: TextIO, out: TextIO) -> None:
    """Answer one ``{"tool": ..., "input": {...}}`` JSON object per line."""
    tools = NeoTools(graph).registry()
    for line in lines:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            name = request.get("tool")
            # A list or object name would make the dict lookup raise TypeError.
            tool = tools.get(name) if isinstance(name, str) else None
            result = (
                tool(request.get("input") or {})
                if tool is not None
                else ToolResult(
                    result=None, error=f"unknown tool {request.get('tool')}"
                )
            )
        except (json.JSONDecodeError, AttributeError) as exc:
            result = ToolResult(result=None, error=f"bad request: {exc}")
        print(json.dumps(result.to_dict(), default=str), file=out, flush=True)


def cmd_serve(args: argparse.Namespace) -> int:
    with connect(Neo4jSettings.from_env()) as graph:
        serve(graph, sys.stdin, sys.stdout)
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pharma-neo", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def data_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--data", type=Path, default=DEFAULT_DATA)
        p.add_argument("--manifest", type=Path, help=f"default: <data>/{MANIFEST_NAME}")
        p.add_argument("--knowledge", type=Path, default=DEFAULT_KNOWLEDGE_DIR)

    build = sub.add_parser(
        "build", help="wipe the graph and load the knowledge layer into Neo4j"
    )
    data_args(build)
    build.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    build.add_argument(
        "--expect-db-id",
        default=None,
        help="the id db.info() must return; needed unless --dry-run",
    )
    build.add_argument(
        "--dry-run", action="store_true", help="print the plan counts, do not connect"
    )
    build.set_defaults(func=cmd_build)

    check = sub.add_parser(
        "check", help="compare graph counts with the plan and sources"
    )
    data_args(check)
    check.set_defaults(func=cmd_check)

    snapshot = sub.add_parser("snapshot", help="write the C4 Cypher export")
    snapshot.add_argument("--out", type=Path, default=SNAPSHOT_OUT)
    snapshot.set_defaults(func=cmd_snapshot)

    reset = sub.add_parser(
        "reset", help="wipe the selected instance, build it and write the snapshot"
    )
    data_args(reset)
    reset.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    reset.add_argument(
        "--expect-db-id", required=True, help="the id db.info() must return"
    )
    reset.add_argument("--out", type=Path, default=None)
    reset.set_defaults(func=cmd_reset)

    serve_cmd = sub.add_parser("serve", help="serve the tools as JSON lines on stdio")
    serve_cmd.set_defaults(func=cmd_serve)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    # The selector comes from the shell only, so a .env line cannot switch it.
    shell_selector = os.environ.get(INSTANCE_VAR) or None
    load_settings("pharma-neo")
    if (os.environ.get(INSTANCE_VAR) or None) != shell_selector:
        print(
            f"pharma-neo: set {INSTANCE_VAR} in the shell, not in the settings file",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    args = _parser().parse_args(argv)
    try:
        return int(args.func(args))
    except (
        SettingsError,
        KnowledgeError,
        ManifestError,
        ReferenceDataError,
        cypher.CypherFileError,
        DriverError,
        Neo4jError,
    ) as exc:
        print(f"pharma-neo: {exc}", file=sys.stderr)
        return EXIT_CONFIG


if __name__ == "__main__":
    sys.exit(main())
