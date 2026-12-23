"""``pharma-infra databricks catalogs``: the UC catalogs, schemas and staging volume.

``create`` makes pharma_demo and pharma_semantic with their C1 schemas, the
staging schema and the managed staging volume, and writes
PHARMA_STAGING_VOLUME_PATH to the root ``.env``. Every step skips what exists.
``show`` reports each of those objects as present or missing. ``delete`` drops
both catalogs and empties PHARMA_STAGING_VOLUME_PATH when it holds the staging
volume path.

``create`` and ``delete`` first check who owns both catalogs, with the marker
that ``create`` puts in each catalog's comment (``pharma_settings.ownership``).
An existing catalog that is not owned, or whose owner is unclear, stops the
command before it changes anything. The first create writes PHARMA_DEPLOYMENT_ID
to the root ``.env``. ``federation`` and ``teardown`` use the same check.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pharma_infra.core.cli import CommandGroup
from pharma_infra.core.context import Context, InfraConfigError, InfraError
from pharma_infra.core.names import (
    PHARMA_DEMO_CATALOG,
    PHARMA_DEMO_SCHEMAS,
    PHARMA_SEMANTIC_CATALOG,
    PHARMA_SEMANTIC_SCHEMAS,
    STAGING_SCHEMA,
    STAGING_VOLUME,
)
from pharma_infra.databricks.warehouse import empty_setting
from pharma_settings import read_env_file
from pharma_settings.ownership import (
    DEPLOYMENT_ID_VAR,
    DeploymentIdError,
    Ownership,
    Verdict,
    deployment_id,
    judge,
    marker,
    new_deployment_id,
    refusal,
    with_marker,
)

DEMO_COMMENT = "semantic-pharma demo data (C1)"
SEMANTIC_COMMENT = "semantic-pharma Databricks semantic layer"
VOLUME_COMMENT = "Parquet staging for the Databricks loader"
STAGING_VOLUME_PATH = (
    f"/Volumes/{PHARMA_DEMO_CATALOG}/{STAGING_SCHEMA}/{STAGING_VOLUME}"
)
ENV_NOTE = "Written by pharma-infra databricks catalogs create"

EPILOG = f"""\
actions:
  create  Create the catalogs {PHARMA_DEMO_CATALOG} and {PHARMA_SEMANTIC_CATALOG}, their
          C1 schemas, the schema {PHARMA_DEMO_CATALOG}.{STAGING_SCHEMA} and the managed
          volume {PHARMA_DEMO_CATALOG}.{STAGING_SCHEMA}.{STAGING_VOLUME}. Skips what
          exists. Writes PHARMA_STAGING_VOLUME_PATH to .env.
  show    Print both catalogs as JSON and report every catalog, schema and the
          volume as present or missing. Exits 1 when any is missing.
  delete  Drop both catalogs with every schema, table and volume in them. Empties
          PHARMA_STAGING_VOLUME_PATH in .env when it holds {STAGING_VOLUME_PATH}.

create and delete change nothing when an existing catalog does not carry this
deployment's marker, "{marker(f"<{DEPLOYMENT_ID_VAR}>")}", in its comment.
The first create writes {DEPLOYMENT_ID_VAR} to .env.

Needs: DATABRICKS_CONFIG_PROFILE (or DATABRICKS_HOST with auth) for a workspace admin
       {DEPLOYMENT_ID_VAR} (delete, and create when a catalog exists)
       DATABRICKS_CATALOG_STORAGE_ROOT (optional, only if the metastore has no
       root storage)
Cost: catalogs, schemas and the volume cost only the storage they hold.
"""


def exists(ctx: Context, label: str, get: Callable[[], object]) -> bool:
    """Run a read-only existence check. A dry run reports missing."""
    from databricks.sdk.errors import NotFound

    def check() -> bool:
        try:
            get()
        except NotFound:
            return False
        return True

    return ctx.read(f"{label} # existence check", check, False)


def catalog_exists(ctx: Context, name: str) -> bool:
    return exists(
        ctx, f"get catalog {name}", lambda: ctx.workspace().catalogs.get(name)
    )


@dataclass(frozen=True, slots=True)
class CheckedTarget:
    """One live resource after the ownership check.

    ``refusal`` says why the resource must stay untouched. It is empty when the
    resource is owned or does not exist.
    """

    exists: bool
    refusal: str = ""


def _own_id(ctx: Context) -> str | None:
    try:
        return deployment_id(ctx.env)
    except DeploymentIdError as err:
        raise InfraConfigError(str(err)) from err


def check_owner(
    ctx: Context,
    what: str,
    *,
    exists: bool,
    comment: str | None,
    targets: list[Verdict],
) -> CheckedTarget:
    """Check who owns ``what`` from its comment and its compared ``targets``.

    A dry run reads nothing, so it says that the check did not run.
    """
    if ctx.dry_run:
        ctx.log(
            f"[dry-run] Ownership of {what} is not checked. If it exists, a live run "
            f"requires {marker(f'<{DEPLOYMENT_ID_VAR}>')} in its comment."
        )
        return CheckedTarget(exists=False)
    if not exists:
        return CheckedTarget(exists=False)
    own_id = _own_id(ctx)
    verdict = judge(comment, own_id, *targets)
    if verdict.ownership is Ownership.OWNED:
        return CheckedTarget(exists=True)
    return CheckedTarget(exists=True, refusal=refusal(what, "comment", verdict, own_id))


def require_owned(*checked: CheckedTarget) -> None:
    """Stop when any target is refused. Call it before the first change."""
    refusals = [target.refusal for target in checked if target.refusal]
    if refusals:
        raise InfraError("\n".join([*refusals, "This command changed nothing."]))


def check_catalog(ctx: Context, name: str) -> CheckedTarget:
    """Read the catalog ``name`` and check who owns it. A failed read raises."""
    from databricks.sdk.errors import NotFound
    from databricks.sdk.service.catalog import CatalogInfo

    def get() -> CatalogInfo | None:
        try:
            return ctx.workspace().catalogs.get(name)
        except NotFound:
            return None

    info = ctx.read(f"get catalog {name} # ownership check", get, None)
    return check_owner(
        ctx,
        f"catalog {name}",
        exists=info is not None,
        comment=info.comment if info else None,
        targets=[],
    )


def check_catalogs(ctx: Context) -> tuple[CheckedTarget, CheckedTarget]:
    """The data catalog and the semantic catalog, both read and checked."""
    return (
        check_catalog(ctx, ctx.resources.data_catalog),
        check_catalog(ctx, ctx.resources.semantic_catalog),
    )


def ensure_deployment_id(ctx: Context, note: str) -> str:
    """This deployment's ID. The first create makes one and saves it to ``.env``.

    Call it after the ownership check and before the first change. A set value
    is never replaced: an ID in the file that the shell hides raises.
    """
    own_id = _own_id(ctx)
    if own_id is not None:
        return own_id
    path = ctx.env_file
    if path.is_file() and read_env_file(path).get(DEPLOYMENT_ID_VAR):
        raise InfraConfigError(
            f"{DEPLOYMENT_ID_VAR} is set in {path}, but your shell sets it empty. "
            "Unset it in the shell."
        )
    own_id = new_deployment_id()
    ctx.save_env({DEPLOYMENT_ID_VAR: own_id}, note)
    if ctx.dry_run:
        own_id = f"<{DEPLOYMENT_ID_VAR}>"
        ctx.env[DEPLOYMENT_ID_VAR] = own_id
    return own_id


def _create_catalog(
    ctx: Context, name: str, comment: str, checked: CheckedTarget
) -> None:
    if checked.exists:
        ctx.log(f"Catalog {name} already exists.")
        return
    root = ctx.get("DATABRICKS_CATALOG_STORAGE_ROOT")
    storage_root = f"{root.rstrip('/')}/{name}" if root else None
    where = f" at {storage_root}" if storage_root else ""
    ctx.change(
        f"create catalog {name}{where}",
        lambda: ctx.workspace().catalogs.create(
            name, comment=comment, storage_root=storage_root
        ),
    )


def _create_schema(ctx: Context, catalog: str, schema: str) -> None:
    full_name = f"{catalog}.{schema}"
    if exists(
        ctx, f"get schema {full_name}", lambda: ctx.workspace().schemas.get(full_name)
    ):
        ctx.log(f"Schema {full_name} already exists.")
        return
    ctx.change(
        f"create schema {full_name}",
        lambda: ctx.workspace().schemas.create(schema, catalog),
    )


def _volume_path(ctx: Context) -> str:
    return f"/Volumes/{ctx.resources.data_catalog}/{STAGING_SCHEMA}/{STAGING_VOLUME}"


def _create_volume(ctx: Context) -> None:
    from databricks.sdk.service.catalog import VolumeType

    full_name = f"{ctx.resources.data_catalog}.{STAGING_SCHEMA}.{STAGING_VOLUME}"
    if exists(
        ctx, f"get volume {full_name}", lambda: ctx.workspace().volumes.read(full_name)
    ):
        ctx.log(f"Volume {full_name} already exists.")
        return
    ctx.change(
        f"create managed volume {full_name}",
        lambda: ctx.workspace().volumes.create(
            ctx.resources.data_catalog,
            STAGING_SCHEMA,
            STAGING_VOLUME,
            VolumeType.MANAGED,
            comment=VOLUME_COMMENT,
        ),
    )


def _create(ctx: Context) -> None:
    data, semantic = check_catalogs(ctx)
    require_owned(data, semantic)
    own_id = ensure_deployment_id(ctx, ENV_NOTE)
    demo_comment = with_marker(DEMO_COMMENT, own_id)
    semantic_comment = with_marker(SEMANTIC_COMMENT, own_id)
    _create_catalog(ctx, ctx.resources.data_catalog, demo_comment, data)
    for schema in (*PHARMA_DEMO_SCHEMAS, STAGING_SCHEMA):
        _create_schema(ctx, ctx.resources.data_catalog, schema)
    _create_catalog(ctx, ctx.resources.semantic_catalog, semantic_comment, semantic)
    for schema in PHARMA_SEMANTIC_SCHEMAS:
        _create_schema(ctx, ctx.resources.semantic_catalog, schema)
    _create_volume(ctx)
    ctx.save_env({"PHARMA_STAGING_VOLUME_PATH": _volume_path(ctx)}, ENV_NOTE)


def _report(ctx: Context, kind: str, full_name: str, found: bool) -> None:
    """Log whether an object exists. A dry run checks nothing, so it reports none."""
    if not ctx.dry_run:
        ctx.log(f"{kind} {full_name}: {'present' if found else 'missing'}")


def _show_catalog(ctx: Context, name: str) -> bool:
    from databricks.sdk.errors import NotFound

    def get() -> dict[str, Any] | None:
        try:
            return ctx.workspace().catalogs.get(name).as_dict()
        except NotFound:
            return None

    placeholder: dict[str, Any] | None = {"name": name}
    info = ctx.read(f"get catalog {name}", get, placeholder)
    _report(ctx, "Catalog", name, info is not None)
    if info is not None:
        print(json.dumps(info, indent=2))
    return info is not None


def _show_schema(ctx: Context, catalog: str, schema: str) -> bool:
    full_name = f"{catalog}.{schema}"
    found = exists(
        ctx, f"get schema {full_name}", lambda: ctx.workspace().schemas.get(full_name)
    )
    _report(ctx, "Schema", full_name, found)
    return found


def _show(ctx: Context) -> None:
    missing: list[str] = []
    if not _show_catalog(ctx, ctx.resources.data_catalog):
        missing.append(ctx.resources.data_catalog)
    for schema in (*PHARMA_DEMO_SCHEMAS, STAGING_SCHEMA):
        if not _show_schema(ctx, ctx.resources.data_catalog, schema):
            missing.append(f"{ctx.resources.data_catalog}.{schema}")
    if not _show_catalog(ctx, ctx.resources.semantic_catalog):
        missing.append(ctx.resources.semantic_catalog)
    for schema in PHARMA_SEMANTIC_SCHEMAS:
        if not _show_schema(ctx, ctx.resources.semantic_catalog, schema):
            missing.append(f"{ctx.resources.semantic_catalog}.{schema}")
    volume = f"{ctx.resources.data_catalog}.{STAGING_SCHEMA}.{STAGING_VOLUME}"
    found = exists(
        ctx, f"get volume {volume}", lambda: ctx.workspace().volumes.read(volume)
    )
    _report(ctx, "Volume", volume, found)
    if not found:
        missing.append(volume)
    if missing and not ctx.dry_run:
        raise InfraError(
            f"Missing: {', '.join(missing)}. "
            "Run pharma-infra databricks catalogs create."
        )


def _delete_catalog(ctx: Context, name: str, checked: CheckedTarget) -> None:
    if not checked.exists and not ctx.dry_run:
        ctx.log(f"Catalog {name} does not exist.")
        return
    ctx.change(
        f"delete catalog {name} with everything in it (force)",
        lambda: ctx.workspace().catalogs.delete(name, force=True),
    )


def _delete(ctx: Context) -> None:
    ctx.confirm(
        f"Drop catalogs {ctx.resources.data_catalog} and "
        f"{ctx.resources.semantic_catalog} with "
        "every schema, table and volume in them?"
    )
    data, semantic = check_catalogs(ctx)
    require_owned(data, semantic)
    _delete_catalog(ctx, ctx.resources.semantic_catalog, semantic)
    _delete_catalog(ctx, ctx.resources.data_catalog, data)
    empty_setting(
        ctx, "PHARMA_STAGING_VOLUME_PATH", _volume_path(ctx), "volume path", ENV_NOTE
    )


def run(ctx: Context, action: str) -> int:
    """Create, show or delete the UC catalogs, schemas and staging volume."""
    match action:
        case "create":
            _create(ctx)
        case "show":
            _show(ctx)
        case "delete":
            _delete(ctx)
        case _:
            raise InfraError(f"unknown catalogs action {action}")
    return 0


def register(group: CommandGroup) -> None:
    parser = group.command(
        "catalogs",
        "manage the UC catalogs, schemas and staging volume",
        EPILOG,
        lambda args, ctx: run(ctx, args.action),
    )
    parser.add_argument("action", choices=["create", "show", "delete"])
