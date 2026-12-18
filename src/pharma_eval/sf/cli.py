"""pharma-sf, the Snowflake command line of snowflake.md Rounds 2 to 5.

``pharma-sf catalog`` freezes the native table catalog from the live database
(step 6.2). It signs in as one role that sees every table, and it writes nothing
unless every check passes.

``pharma-sf compile`` writes the semantic layer's SQL and deploy plan (step 7.1).
It reads files only.

``pharma-sf deploy`` runs that plan (step 7.2). It signs in as the deployer, which
owns the data tables, and no other command does.

``pharma-sf preflight`` checks the benchmark roles, auditor, data and optional layer.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from pharma_eval.sf.catalog import NATIVE_CATALOG, freeze_catalog
from pharma_eval.sf.compile import (
    COMPILED_DIR,
    CompileError,
    compile_layer,
    write_layer,
)
from pharma_eval.sf.deploy import DeployError, prepare, run_deploy
from pharma_eval.sf.plan import SNAPSHOT_FILE
from pharma_eval.sf.preflight import READER, cmd_snowflake_preflight
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import (
    SnowflakeEndpoint,
    check_snowflake_environment,
    load_deployer_principal,
    load_principals,
)
from pharma_eval.warehouse.sql import (
    SqlExecutionError,
    closing_backends,
    snowflake_backend,
)
from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    SNOWFLAKE_DATABASE_ENV,
    SnowflakeNames,
)
from pharma_semantic.shared.cli_common import (
    DEFAULT_CONFIG,
    DEFAULT_MANIFEST,
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_INFRA,
    EXIT_OK,
    load_settings,
)
from pharma_settings import EnvFileError

PROG = "pharma-sf"


def cmd_catalog(args: argparse.Namespace) -> int:
    principals = load_principals(args.config_dir / "principals.yaml")
    check_snowflake_environment([principals[READER]])
    endpoint = SnowflakeEndpoint.from_env()
    names = SnowflakeNames.from_env()
    backend = snowflake_backend(endpoint)
    with closing_backends({backend.platform: backend}):
        frozen = freeze_catalog(backend, principals[READER], names.database)
    args.out.write_text(frozen.text, encoding="utf-8")
    print(f"wrote {args.out}: {frozen.tables} tables, hash {frozen.hash}")
    if frozen.left_out:
        print("left out, not in contracts/tables.json: " + ", ".join(frozen.left_out))
    return EXIT_OK


def cmd_compile(args: argparse.Namespace) -> int:
    database = os.environ.get(SNOWFLAKE_DATABASE_ENV, COMMITTED_DATABASE).upper()
    layer = compile_layer(args.manifest, args.catalog, database)
    write_layer(layer, args.out)
    print(f"wrote {args.out}: {len(layer.plan.statements)} statements")
    return EXIT_OK


def cmd_deploy(args: argparse.Namespace) -> int:
    prepared = prepare(args.plan_dir, SnowflakeNames.from_env().database)
    principal = load_deployer_principal(args.config_dir / "principals.yaml")
    if (credentials := principal.snowflake) is None:
        raise ConfigError(f"principal {principal.name} has no Snowflake sign-in")
    credentials.sign_in()  # an unset name fails here, before any connection
    backend = snowflake_backend(SnowflakeEndpoint.from_env())
    with closing_backends({backend.platform: backend}):
        run_deploy(prepared, backend, principal)
    print(f"wrote {args.plan_dir / SNAPSHOT_FILE}: {prepared.snapshot.layer_snapshot}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    load_settings(PROG)
    parser = argparse.ArgumentParser(prog=PROG, description="Snowflake commands.")
    parser.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG)
    commands = parser.add_subparsers(dest="command", required=True)
    catalog = commands.add_parser(
        "catalog", help="freeze the native table catalog from the live database"
    )
    catalog.add_argument("--out", type=Path, default=NATIVE_CATALOG)
    catalog.set_defaults(func=cmd_catalog)
    build = commands.add_parser("compile", help="write the semantic layer's SQL")
    build.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    build.add_argument("--catalog", type=Path, default=NATIVE_CATALOG)
    build.add_argument("--out", type=Path, default=COMPILED_DIR)
    build.set_defaults(func=cmd_compile)
    deploy = commands.add_parser("deploy", help="run the compiled layer's plan")
    deploy.add_argument("--plan-dir", type=Path, required=True)
    deploy.set_defaults(func=cmd_deploy)
    preflight = commands.add_parser(
        "preflight", help="check each Snowflake role, data, policies and catalog"
    )
    preflight.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    preflight.add_argument(
        "--plan-dir", type=Path, help="also check the layer deployed from this plan"
    )
    preflight.set_defaults(func=cmd_snowflake_preflight)
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, EnvFileError, CompileError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except DeployError as exc:
        print(f"{PROG}: deploy: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except SqlExecutionError as exc:
        print(f"{PROG}: a read failed: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except InfraError as exc:
        print(f"{PROG}: infra error: {exc}", file=sys.stderr)
        return EXIT_INFRA


if __name__ == "__main__":
    sys.exit(main())
