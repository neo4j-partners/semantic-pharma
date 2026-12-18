"""``pharma-load``: load the generator's data into both platforms and verify it.

    uv run pharma-load databricks --manifest data/manifest.json
    uv run pharma-load fabric --manifest data/manifest.json
    uv run pharma-load verify --manifest data/manifest.json [--platform all]

Every command writes a JSON run log that records the manifest hash.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pharma_load.azure_auth import azure_auth
from pharma_load.config import (
    ConfigError,
    DatabricksSqlSettings,
    DatabricksStagingSettings,
    FabricSqlSettings,
    OneLakeApiSettings,
)
from pharma_load.databricks_loader import DatabricksLoader, SdkVolumeFiles, VolumeFiles
from pharma_load.engines import (
    EngineError,
    SqlEngine,
    connect_databricks,
    connect_fabric,
)
from pharma_load.fabric_loader import FabricLoader, OneLakeApiLoader
from pharma_load.fabric_target import verify_fabric_sql_target
from pharma_load.manifest import Manifest, ManifestError, load_manifest
from pharma_load.report import LoadError
from pharma_load.verify import run_verify
from pharma_semantic.shared.cli_common import load_settings
from pharma_semantic.shared.tool_contract import Platform

log = logging.getLogger("pharma_load")

RELOAD_WARNING = (
    "WARNING: reloading replaced the pharma_demo tables, which drops the deployed "
    "comments, tags, constraints, column masks and row filters. Run "
    "`uv run pharma-dbx deploy --manifest data/manifest.json --data data "
    "--profile <admin profile> --var WAREHOUSE_ID=<warehouse id> --only metadata` "
    "before any run on Databricks. The harness refuses to start until the masks "
    "and row filters are back."
)


@dataclass
class Clients:
    """Factories for every platform client, so tests can swap in fakes."""

    databricks_engine: Callable[[], AbstractContextManager[SqlEngine]]
    fabric_engine: Callable[[str], AbstractContextManager[SqlEngine]]
    volume_files: Callable[[], VolumeFiles]
    staging_volume: Callable[[], str]
    fabric_loader: Callable[[], FabricLoader]


def default_clients(env: Mapping[str, str] = os.environ) -> Clients:
    """Real clients. Each reads its environment variables only when used."""

    def volume_files() -> VolumeFiles:
        from databricks.sdk import WorkspaceClient

        return SdkVolumeFiles(WorkspaceClient())

    def fabric_loader() -> FabricLoader:
        settings = OneLakeApiSettings.from_env(env)
        return OneLakeApiLoader(
            azure_auth(env),
            settings.workspace_id,
            settings.lakehouse_id,
            workspace_name=settings.workspace_name,
            lakehouse_name=settings.lakehouse_name,
        )

    def fabric_engine(database: str) -> AbstractContextManager[SqlEngine]:
        settings = FabricSqlSettings.from_env(env)
        verify_fabric_sql_target(env, database, settings.sql_endpoint)
        return connect_fabric(settings, database)

    return Clients(
        databricks_engine=lambda: connect_databricks(
            DatabricksSqlSettings.from_env(env)
        ),
        fabric_engine=fabric_engine,
        volume_files=volume_files,
        staging_volume=lambda: DatabricksStagingSettings.from_env(env).staging_volume,
        fabric_loader=fabric_loader,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pharma-load",
        description="Load the generator's parquet into Databricks and Fabric.",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/manifest.json"),
        help="manifest path",
    )
    common.add_argument(
        "--log-dir",
        type=Path,
        default=None,
        help="run log folder, default <manifest folder>/load-logs",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "databricks",
        parents=[common],
        help="stage parquet in the UC volume and load pharma_demo",
    )
    commands.add_parser(
        "fabric", parents=[common], help="load SUPPLY_DEMO.dbo into the Lakehouse"
    )
    verify = commands.add_parser(
        "verify", parents=[common], help="compare each platform with the manifest"
    )
    verify.add_argument(
        "--platform", choices=["databricks", "fabric", "all"], default="all"
    )
    verify.add_argument(
        "--no-foreign",
        action="store_true",
        help="skip the supply_demo foreign catalog check",
    )
    verify.add_argument(
        "--wait-seconds",
        type=float,
        default=600,
        help="how long to retry Fabric and foreign catalog checks while metadata syncs",
    )
    verify.add_argument("--poll-seconds", type=float, default=15)
    return parser


def _lakehouse_name(manifest: Manifest) -> str:
    catalogs = {table.catalog for table in manifest.for_platform(Platform.FABRIC)}
    if len(catalogs) != 1:
        raise ManifestError(f"expected one Fabric lakehouse, found {sorted(catalogs)}")
    return catalogs.pop()


def _verify(
    args: argparse.Namespace, manifest: Manifest, clients: Clients
) -> dict[str, Any]:
    with ExitStack() as stack:
        databricks = fabric = None
        if args.platform in ("databricks", "all"):
            databricks = stack.enter_context(clients.databricks_engine())
        if args.platform in ("fabric", "all"):
            fabric = stack.enter_context(
                clients.fabric_engine(_lakehouse_name(manifest))
            )
        report = run_verify(
            manifest,
            databricks=databricks,
            fabric=fabric,
            check_foreign=not args.no_foreign,
            wait_s=args.wait_seconds,
            poll_s=args.poll_seconds,
        )
    for check in report.failures():
        print(f"FAIL {check.target} {check.table} {check.name}: {check.detail}")
    for check in report.skipped():
        print(f"SKIP {check.target} {check.table} {check.name}: {check.detail}")
    print(
        f"{len(report.checks)} checks, {len(report.failures())} failed, "
        f"{len(report.skipped())} skipped (governed)"
    )
    return report.to_dict()


def _run(
    args: argparse.Namespace, manifest: Manifest, clients: Clients
) -> dict[str, Any]:
    match args.command:
        case "databricks":
            with clients.databricks_engine() as engine:
                loader = DatabricksLoader(
                    clients.volume_files(), engine, clients.staging_volume()
                )
                load_report = loader.load(manifest)
        case "fabric":
            load_report = clients.fabric_loader().load(manifest)
        case _:
            return _verify(args, manifest, clients)
    for warning in load_report.warnings:
        print(f"WARN {warning}")
    print(f"loaded {len(load_report.tables)} tables into {load_report.platform}")
    if args.command == "databricks":
        print(RELOAD_WARNING, file=sys.stderr)
    return {"ok": True, **load_report.to_dict()}


def _write_log(log_dir: Path, command: str, record: dict[str, Any]) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = log_dir / f"{command}-{stamp}.json"
    path.write_text(json.dumps(record, indent=2, default=str) + "\n")
    return path


def main(argv: Sequence[str] | None = None, clients: Clients | None = None) -> int:
    load_settings("pharma-load")
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    started = datetime.now(UTC).isoformat()
    try:
        manifest = load_manifest(args.manifest)
        result = _run(args, manifest, clients or default_clients())
    except (ConfigError, ManifestError, LoadError, EngineError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    record = {
        "command": args.command,
        "manifest": str(args.manifest),
        "manifest_hash": manifest.manifest_hash,
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
        "result": result,
    }
    path = _write_log(args.log_dir or manifest.root / "load-logs", args.command, record)
    print(f"run log: {path}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
