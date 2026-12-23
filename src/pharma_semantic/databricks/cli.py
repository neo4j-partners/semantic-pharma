"""``pharma-dbx``: compile, deploy, validate and snapshot the Databricks semantic
layer, and export the live Genie space."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pharma_semantic.databricks import deploy, genie_check, genie_export, validate
from pharma_semantic.databricks.compile import build_layer, compile_all
from pharma_semantic.databricks.context import load_context
from pharma_semantic.databricks.snapshot import (
    DEPLOY_RECORD,
    DeployRecord,
    snapshot_dir,
)
from pharma_semantic.shared.cli_common import (
    DEFAULT_DEV_QUESTIONS,
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_OK,
    load_settings,
)
from pharma_semantic.shared.errors import ConfigError
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR, REPO_KNOWLEDGE_DIR
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

DEFAULT_OUT = Path("data/semantic/databricks")
COMMITTED_OUT = Path("semantic/databricks")
GENIE_PATHS_SHOWN = 40
DATA_HELP = (
    "Generator data dir with knowledge/ reference files. Without it the rows come "
    "from the imported reference files."
)


def _compiled_out() -> Path:
    if (DEFAULT_OUT / "deploy_plan.json").is_file():
        return DEFAULT_OUT
    return COMMITTED_OUT


def _target_plan(args: argparse.Namespace) -> tuple[dict[str, Any], str | None]:
    """The ``--plan`` file, or the plan built in memory from the compile inputs.
    With the plan comes its layer snapshot when it was built in memory."""
    if args.plan is None:
        ctx = load_context(args.manifest, args.knowledge, args.data)
        built = build_layer(ctx, args.dev_questions)
        return built.plan, built.layer_snapshot
    plan = deploy.load_plan(args.plan, knowledge=args.knowledge)
    expected = ResourceNames.from_env().compiled_settings()
    actual = plan.get("resource_names", DEFAULT_NAMES.compiled_settings())
    if expected != actual:
        raise ConfigError(
            f"{args.plan}: resource settings differ from the active environment. "
            "Compile for this environment before deploying or validating."
        )
    return plan, None


def _plan_layer(plan: Path) -> str | None:
    """The layer a plan file applies: the snapshot of its compiled folder, when it
    is that folder's deploy_plan.json and snapshot.json is beside it. Else None,
    because the deploy cannot say which layer it applies. A plan that differs
    from its snapshot.json is stale and raises, so no step runs."""
    out = plan.parent
    if plan.name != "deploy_plan.json" or not (out / "snapshot.json").is_file():
        return None
    layer: str = snapshot_dir(out)["layer_snapshot"]
    return layer


def _deployment_vars(items: list[str]) -> dict[str, str]:
    configured = {
        key: value
        for key, setting in (
            ("WAREHOUSE_ID", "DATABRICKS_WAREHOUSE_ID"),
            ("PARENT_PATH", "GENIE_PARENT_PATH"),
            (deploy.GENIE_SPACE_VAR, "PHARMA_GENIE_SPACE_ID"),
            ("PAGE_OWNER_ID", "PHARMA_PAGE_OWNER_ID"),
        )
        if (value := os.environ.get(setting))
    }
    return {**configured, **deploy.parse_vars(items)}


def _plan_inputs(p: argparse.ArgumentParser) -> None:
    """The plan source, and the other options deploy and validate share."""
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--plan", type=Path, help="A compiled deploy_plan.json.")
    source.add_argument("--manifest", type=Path, help="C1 manifest.json")
    p.add_argument("--data", type=Path, help=DATA_HELP)
    p.add_argument("--dev-questions", type=Path, default=DEFAULT_DEV_QUESTIONS)
    p.add_argument(
        "--knowledge",
        type=Path,
        default=REPO_KNOWLEDGE_DIR,
        help="Use the same knowledge directory that compiled a renamed plan.",
    )
    p.add_argument("--governance", choices=deploy.GOVERNANCE_CHOICES, default="direct")
    p.add_argument(
        "--var",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Fill a {{KEY}} placeholder, for example WAREHOUSE_ID=abc.",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pharma-dbx", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    c = sub.add_parser("compile", help="Compile the shared knowledge into artifacts.")
    c.add_argument("--manifest", type=Path, required=True, help="C1 manifest.json")
    c.add_argument("--data", type=Path, help=DATA_HELP)
    c.add_argument("--knowledge", type=Path, default=DEFAULT_KNOWLEDGE_DIR)
    c.add_argument("--dev-questions", type=Path, default=DEFAULT_DEV_QUESTIONS)
    c.add_argument("--out", type=Path, default=DEFAULT_OUT)

    d = sub.add_parser("deploy", help="Run the deploy plan. Safe to run again.")
    d.add_argument(
        "--dry-run",
        action="store_true",
        help="Print every step without calling Databricks.",
    )
    _plan_inputs(d)
    d.add_argument(
        "--only",
        choices=deploy.PHASES,
        help="Run one phase. Use 'metadata' to re-apply comments and tags after a "
        "data reload.",
    )
    d.add_argument(
        "--section",
        help="Run one plan section, for example 'pages' or 'domains'.",
    )
    d.add_argument(
        "--step",
        type=int,
        help="Run the one step at this index of the plan's steps list.",
    )
    d.add_argument(
        "--profile",
        default=os.environ.get("DATABRICKS_CONFIG_PROFILE"),
        help="Databricks config profile for a live deploy. Defaults to "
        "DATABRICKS_CONFIG_PROFILE.",
    )

    v = sub.add_parser(
        "validate",
        help="Create the plan's functions and metric views in a scratch schema, "
        "report each one Databricks rejects, then drop the schema.",
    )
    v.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the statements without calling Databricks.",
    )
    _plan_inputs(v)
    v.add_argument(
        "--profile",
        default=os.environ.get("DATABRICKS_CONFIG_PROFILE"),
        help="Databricks config profile. Defaults to DATABRICKS_CONFIG_PROFILE.",
    )

    s = sub.add_parser("snapshot", help="Print the C4 layer snapshot hash.")
    s.add_argument("--dir", type=Path, default=_compiled_out())
    s.add_argument(
        "--serialized-space",
        type=Path,
        help="Hash this exported serialized_space instead of the compiled one.",
    )

    g = sub.add_parser(
        "genie-export",
        help="Write the live Genie space's serialized_space to --out. Read-only.",
        description="Read the Genie space in PHARMA_GENIE_SPACE_ID and write "
        '{"serialized_space": ...} to --out, for snapshot --serialized-space.',
    )
    g.add_argument("--out", type=Path, required=True, help="The file to write.")
    g.add_argument(
        "--profile",
        default=os.environ.get("DATABRICKS_CONFIG_PROFILE"),
        help="Databricks config profile. Defaults to DATABRICKS_CONFIG_PROFILE.",
    )

    c = sub.add_parser(
        "genie-check",
        help="Check that a genie-export file holds the compile's Genie content.",
        description="Compare the compile's serialized_space with a genie-export "
        "file, both in the server's form. Prints JSON paths only, never values.",
    )
    c.add_argument("--dir", type=Path, default=_compiled_out())
    c.add_argument("--live", type=Path, required=True, help="A genie-export file.")
    return parser


def _selection(args: argparse.Namespace) -> dict[str, Any]:
    return {k: getattr(args, k) for k in ("governance", "only", "section", "step")}


def _live_client(
    args: argparse.Namespace,
    plan: dict[str, Any],
    steps: list[tuple[int, dict[str, Any]]],
    variables: dict[str, str],
) -> deploy.LiveClient:
    """The client that runs ``steps``, after the checks that need no call."""
    deploy.check_live(steps, variables)
    own_id = deploy.live_deployment_id(steps)
    default_names = DEFAULT_NAMES.compiled_settings()
    return deploy.LiveClient(
        deploy.workspace_client(args.profile),
        variables,
        strict_genie_target=plan.get("resource_names", default_names) != default_names,
        deployment_id=own_id,
    )


def owner_refusals(calls: Sequence[Sequence[str]]) -> list[deploy.OwnerRefusal]:
    """The owner check of several live ``deploy`` calls, before the first one runs.

    ``calls`` holds the arguments of each call, as ``main`` takes them. It only
    reads. A call that could not start raises here.
    """
    load_settings("pharma-dbx")
    refusals = []
    for call in calls:
        args = _parser().parse_args(call)
        plan, _ = _target_plan(args)
        variables = _deployment_vars(args.var)
        steps = deploy.select_steps(plan, **_selection(args))
        client = _live_client(args, plan, steps, variables)
        refusals += deploy.owner_refusals(steps, client, variables)
    return refusals


def _live_deploy(
    args: argparse.Namespace,
    plan: dict[str, Any],
    layer: str | None,
    variables: dict[str, str],
) -> int:
    """Check the variables, then run the steps against the workspace.

    The deploy record beside the plan names the layer the last whole deploy
    applied, and arm D's run checks it. A record of another layer is dropped
    before any step runs. Only a whole deploy of a known layer writes one. A
    failed deploy of the recorded layer keeps its record: the steps can run
    again, and a whole deploy of that layer already succeeded. A refused
    ownership check changes nothing live, so it keeps any record."""
    selection = _selection(args)
    folder = DEFAULT_OUT if args.plan is None else args.plan.parent
    if args.plan is not None:
        layer = _plan_layer(args.plan)
    record, text = folder / DEPLOY_RECORD, None
    if layer is not None:
        text = DeployRecord(layer_snapshot=layer).model_dump_json() + "\n"
    steps = deploy.select_steps(plan, **selection)
    client = _live_client(args, plan, steps, variables)
    filters = "".join(
        f" {key}={selection[key]}"
        for key in ("section", "step")
        if selection[key] is not None
    )
    print(
        f"deploy host={client.workspace.config.host} warehouse={client.warehouse_id} "
        f"governance={args.governance} phase={args.only or 'all'}{filters} "
        f"steps={len(steps)}",
        flush=True,
    )
    deploy.check_owners(steps, client, variables)
    if record.is_file() and record.read_text(encoding="utf-8") != text:
        record.unlink()
    count = deploy.run(
        plan,
        client,
        variables=variables,
        log=sys.stderr,
        knowledge=args.knowledge,
        **selection,
    )
    whole = all(selection[key] is None for key in ("only", "section", "step"))
    if whole and text is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(text, encoding="utf-8")
    if client.genie_space_id:
        print(f"Genie space {client.genie_action}: {client.genie_space_id}")
        print(
            f"Store PHARMA_GENIE_SPACE_ID={client.genie_space_id}, "
            f"or pass --var {deploy.GENIE_SPACE_VAR}={client.genie_space_id}"
        )
    return count


def _validate(args: argparse.Namespace) -> int:
    """Create the plan's functions and metric views in a scratch schema."""
    plan, _ = _target_plan(args)
    variables = _deployment_vars(args.var)
    schema = validate.scratch_schema(validate.plan_catalog(plan))
    found = validate.targets(plan, schema, args.governance, variables)
    client: deploy.DeployClient
    if args.dry_run:
        client = deploy.DryRunClient()
    else:
        deploy.check_live(validate.as_steps(found), variables)
        workspace = deploy.workspace_client(args.profile)
        live = deploy.LiveClient(workspace, variables)
        print(
            f"validate host={workspace.config.host} warehouse={live.warehouse_id} "
            f"governance={args.governance} schema={schema} statements={len(found)}",
            flush=True,
        )
        client = live
    result = validate.run(client, schema, found, log=sys.stderr)
    if args.dry_run:
        print(f"# {len(found)} statements in {schema}", file=sys.stderr)
        return EXIT_OK
    validate.report(result, sys.stdout)
    return EXIT_OK if result.ok else EXIT_FAILED


def _genie_check(args: argparse.Namespace) -> int:
    """Compare the live export with the compile. Prints JSON paths, never values."""
    found = genie_check.check(args.dir, args.live)
    if not found:
        print("genie content match")
        return EXIT_OK
    print(f"genie content differs at {len(found)} paths")
    print("\n".join(found[:GENIE_PATHS_SHOWN]))
    return EXIT_FAILED


def main(argv: list[str] | None = None) -> int:
    load_settings("pharma-dbx")
    args = _parser().parse_args(argv)
    try:
        match args.command:
            case "compile":
                ctx = load_context(args.manifest, args.knowledge, args.data)
                report = compile_all(ctx, args.out, args.dev_questions)
                print(f"wrote {args.out}")
                print(f"layer snapshot {report['snapshot']}")
            case "deploy":
                plan, layer = _target_plan(args)
                variables = _deployment_vars(args.var)
                if args.dry_run:
                    count = deploy.run(
                        plan,
                        deploy.DryRunClient(),
                        variables=variables,
                        knowledge=args.knowledge,
                        **_selection(args),
                    )
                else:
                    count = _live_deploy(args, plan, layer, variables)
                print(f"# {count} steps", file=sys.stderr)
            case "validate":
                return _validate(args)
            case "snapshot":
                print(
                    json.dumps(snapshot_dir(args.dir, args.serialized_space), indent=2)
                )
            case "genie-export":
                space_id = genie_export.space_id(_deployment_vars([]))
                workspace = deploy.workspace_client(args.profile)
                text = genie_export.export_space(workspace.genie, space_id)
                genie_export.write_export(args.out, text)
                print(f"wrote {args.out}")
            case "genie-check":
                return _genie_check(args)
    except (ConfigError, FileNotFoundError) as exc:
        print(f"pharma-dbx: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except (deploy.DeployError, OSError) as exc:
        print(f"pharma-dbx: {exc}", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
