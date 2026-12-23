"""``pharma-infra databricks grants``: UC grants and warehouse CAN_USE for the roles.

Each role group gets read access to pharma_demo, the parts of pharma_semantic
arm D needs (see infra/databricks/sql/grants_pharma.sql) and, once it exists,
the supply_demo foreign catalog. Each also gets SELECT on the pharma_semantic
tables the Genie space lists, once pharma-dbx deploy has created them,
CAN_USE on the warehouse and CAN_RUN on the Genie space in PHARMA_GENIE_SPACE_ID.
Grants are idempotent. Last, it signs in as each role's service principal and
checks that the role can open the Genie space.

Before the first grant it checks who owns each catalog and the Genie space, with
the marker that their creators put in the comment or description
(``pharma_settings.ownership``). One that is not owned, or whose owner is
unclear, stops the command before it changes anything. The warehouse is shared,
so it has no marker and no check.

Earlier versions granted USE SCHEMA, SELECT and EXECUTE on the whole
pharma_semantic catalog. Those legacy grants are listed as a warning, and
``--revoke-legacy`` revokes them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from databricks.sdk.errors import NotFound
from databricks.sdk.service.dashboards import GenieSpace
from databricks.sdk.service.iam import AccessControlRequest, PermissionLevel

from pharma_infra.core.cli import CommandGroup
from pharma_infra.core.context import INFRA_DIR, REPO_DIR, Context, InfraError
from pharma_infra.core.databricks import (
    RoleClientFactory,
    Rows,
    role_workspace_client,
    run_sql,
)
from pharma_infra.core.names import (
    PHARMA_ROLES,
    PHARMA_SEMANTIC_CATALOG,
)
from pharma_infra.core.roles import role_names
from pharma_infra.core.templates import sql_statements
from pharma_infra.databricks.catalogs import (
    CheckedTarget,
    check_catalog,
    check_catalogs,
    check_owner,
    exists,
    require_owned,
)
from pharma_infra.databricks.federation import check_foreign_catalog
from pharma_infra.databricks.warehouse import verify_named_warehouse
from pharma_settings.resources import same_workspace_path

SQL_DIR = INFRA_DIR / "databricks" / "sql"
GRANTS_PHARMA_SQL = SQL_DIR / "grants_pharma.sql"
GRANTS_LAYER_TABLE_SQL = SQL_DIR / "grants_layer_table.sql"
GRANTS_SUPPLY_SQL = SQL_DIR / "grants_supply_demo.sql"

# The compiled space from pharma-dbx compile, then the committed copy.
GENIE_SPACE_FILES = (
    REPO_DIR / "data" / "semantic" / "databricks" / "genie" / "serialized_space.json",
    REPO_DIR / "semantic" / "databricks" / "genie" / "serialized_space.json",
)

# What commit 7f79556 granted on the pharma_semantic catalog and commit e9e77eb
# narrowed to schema grants. USE CATALOG is still granted, so it is not legacy.
LEGACY_CATALOG = PHARMA_SEMANTIC_CATALOG
LEGACY_PRIVILEGES = ("USE SCHEMA", "SELECT", "EXECUTE")

# The Genie space pharma-dbx deploy prints. The operator sets it in .env.
GENIE_SPACE_ENV = "PHARMA_GENIE_SPACE_ID"

# The Databricks SDK ends a sign-in or 401/403 message with ". Config: host=...,
# client_id=..." and then ". Env: ...". The FAIL line leaves that part out, as
# pharma_eval's error_text does.
SDK_DEBUG_INFO = re.compile(r"\. (?:Config|Env): .*\Z", re.DOTALL)

EPILOG = """\
Grants each role group read access to pharma_demo, the parts of pharma_semantic
arm D needs (see infra/databricks/sql/grants_pharma.sql) and, once it exists,
the supply_demo foreign catalog. Grants SELECT on each pharma_semantic table
outside pharma_semantic.metrics that the Genie space lists, once it exists. The
table list comes from data/semantic/databricks/genie/serialized_space.json, or
from the committed semantic/databricks/genie/serialized_space.json. Grants
CAN_USE on the warehouse to every role group. Grants CAN_RUN on the Genie
space in PHARMA_GENIE_SPACE_ID to every role group, once it is set.

Last, it signs in as each role's service principal with
PHARMA_DBX_<ROLE>_CLIENT_ID and PHARMA_DBX_<ROLE>_CLIENT_SECRET and reads the
Genie space. A role that cannot read it is a FAIL, and grants exits 1.

Earlier versions granted USE SCHEMA, SELECT and EXECUTE on the whole
pharma_semantic catalog. grants lists any it finds as a warning.
--revoke-legacy revokes exactly those.

Grants are idempotent. Run after catalogs create and principals. Run again
after federation create and after pharma-dbx deploy.

grants changes nothing when an existing catalog or the Genie space does not
carry this deployment's marker,
"[semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]",
in its comment or description, or when the foreign catalog points at a
connection or lakehouse other than the one in the settings.

Needs: DATABRICKS_CONFIG_PROFILE (or DATABRICKS_HOST with auth) for a catalog
       owner or metastore admin
       DATABRICKS_WAREHOUSE_ID
       PHARMA_DEPLOYMENT_ID (when a catalog or the Genie space exists)
       FABRIC_LAKEHOUSE_ID (when the foreign catalog exists)
       DATABRICKS_ONELAKE_CONNECTION (default onelake_supply_demo)
       PHARMA_GENIE_SPACE_ID and the role credentials, for the Genie steps
Cost: runs a few statements on the warehouse, which starts it if stopped.
"""


def genie_tables(files: tuple[Path, ...] | None = None) -> tuple[Path, list[str]]:
    """The tables the Genie space lists, from the first file that exists.

    ``files`` defaults to GENIE_SPACE_FILES. Fails when no file exists or the
    first one that does cannot be read.
    """
    files = GENIE_SPACE_FILES if files is None else files
    path = next((f for f in files if f.is_file()), None)
    if path is None:
        raise InfraError(
            "Cannot read the Genie table list. None of these files exist: "
            + ", ".join(str(f) for f in files)
        )
    try:
        space = json.loads(path.read_text(encoding="utf-8"))
        tables = [str(t["identifier"]) for t in space["data_sources"]["tables"]]
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise InfraError(
            f"Cannot read the Genie table list from {path}: {err}"
        ) from err
    return path, tables


def layer_tables(
    tables: list[str], catalog: str = PHARMA_SEMANTIC_CATALOG
) -> list[str]:
    """The pharma_semantic tables outside pharma_semantic.metrics."""
    return [
        t
        for t in tables
        if t.startswith(f"{catalog}.") and not t.startswith(f"{catalog}.metrics.")
    ]


def table_exists(ctx: Context, table: str) -> bool:
    return exists(ctx, f"get table {table}", lambda: ctx.workspace().tables.get(table))


def _normal(privilege: str) -> str:
    return " ".join(privilege.replace("_", " ").upper().split())


def legacy_grants(
    rows: Rows, catalog: str = LEGACY_CATALOG, groups: tuple[str, ...] = PHARMA_ROLES
) -> dict[str, list[str]]:
    """The legacy privileges each role holds, from SHOW GRANTS ON CATALOG rows.

    The rows are principal, action type, object type and object key. Only
    grants on the catalog itself, to a role group, count.
    """
    found: dict[str, list[str]] = {}
    for row in rows:
        if len(row) < 4:
            continue
        principal = str(row[0]).strip("`")
        privilege = _normal(str(row[1]))
        on_catalog = str(row[2]).upper() == "CATALOG" and str(row[3]) == catalog
        if principal in groups and privilege in LEGACY_PRIVILEGES and on_catalog:
            held = found.setdefault(principal, [])
            if privilege not in held:
                held.append(privilege)
    return {
        role: [p for p in LEGACY_PRIVILEGES if p in found[role]]
        for role in groups
        if role in found
    }


def _legacy(ctx: Context, warehouse: str, revoke: bool) -> None:
    catalog = ctx.resources.semantic_catalog
    rows = run_sql(
        ctx,
        f"SHOW GRANTS ON CATALOG {catalog}",
        warehouse_id=warehouse,
        changes=False,
    )
    if ctx.dry_run:
        action = "revoke" if revoke else "list"
        ctx.log(f"[dry-run] Would {action} the legacy grants that SHOW GRANTS finds.")
        return
    found = legacy_grants(rows, catalog, ctx.resources.role_groups)
    if not found:
        ctx.log(f"No legacy grants on catalog {catalog}.")
        return
    for role, privileges in found.items():
        listed = ", ".join(privileges)
        if not revoke:
            ctx.warn(
                f"Legacy grant: {listed} ON CATALOG {catalog} TO `{role}`. "
                "Re-run with --revoke-legacy to revoke it."
            )
            continue
        run_sql(
            ctx,
            f"REVOKE {listed} ON CATALOG {catalog} FROM `{role}`",
            warehouse_id=warehouse,
        )


def _warehouse_can_use(ctx: Context, warehouse: str) -> None:
    from databricks.sdk.service.sql import (
        WarehouseAccessControlRequest,
        WarehousePermissionLevel,
    )

    acl = [
        WarehouseAccessControlRequest(
            group_name=role, permission_level=WarehousePermissionLevel.CAN_USE
        )
        for role in ctx.resources.role_groups
    ]
    ctx.change(
        f"update permissions on warehouse {warehouse}: CAN_USE for "
        + ", ".join(ctx.resources.role_groups),
        lambda: ctx.workspace().warehouses.update_permissions(
            warehouse, access_control_list=acl
        ),
    )


def _found(ctx: Context, found: bool, what: str, skipped: str) -> bool:
    """Whether to grant on an object, after its existence check.

    A dry run cannot check, so the check returns False there. The dry run then
    says so and lists the grants a live run makes when the object exists.
    Otherwise a missing object logs ``skipped``.
    """
    if ctx.dry_run:
        ctx.log(
            f"[dry-run] {what}: existence not checked in a dry run. Listing its grants."
        )
        return True
    if not found:
        ctx.log(skipped)
    return found


def run(
    ctx: Context,
    *,
    revoke_legacy: bool = False,
    make_role_client: RoleClientFactory = role_workspace_client,
    semantic_only: bool = False,
) -> int:
    """Grant the role groups their access, then check each role's Genie access.

    Each role gets its UC privileges, CAN_USE on the warehouse and CAN_RUN on
    the Genie space. Then each role must open the space. With
    ``revoke_legacy`` it also revokes the legacy catalog grants on
    pharma_semantic. Without it, it lists them as a warning. Returns 1 when a
    role cannot open the space. ``semantic_only`` runs only the grants on the
    semantic catalog, with no prompt (r4-dbx-only rule 3).

    Every catalog and Genie space that would get a grant or a revoke is checked
    before the first change. ``semantic_only`` checks the semantic catalog.
    """
    ctx.require_env("DATABRICKS_WAREHOUSE_ID")
    warehouse = ctx.get("DATABRICKS_WAREHOUSE_ID")
    resources = ctx.resources
    supply_exists = False
    if semantic_only:
        require_owned(check_catalog(ctx, resources.semantic_catalog))
    else:
        space_id = ctx.get(GENIE_SPACE_ENV)
        question = f"Run the UC grants on warehouse {warehouse}?"
        if revoke_legacy:
            question = (
                "Run the UC grants and revoke the legacy grants on "
                f"{resources.semantic_catalog} on warehouse {warehouse}?"
            )
        if space_id:
            question += (
                f" It also adds CAN_RUN on Genie space {space_id} and checks that "
                "each role can open it."
            )
        ctx.confirm(f"{question} This starts the warehouse if it is stopped.")
        verify_named_warehouse(ctx, warehouse)
        supply = check_foreign_catalog(ctx)
        targets = [*check_catalogs(ctx), supply]
        if space_id:
            targets.append(_check_genie_space(ctx, space_id))
        require_owned(*targets)
        supply_exists = supply.exists

    # Genie reads these tables as the user, so each needs a table grant once
    # pharma-dbx deploy has created it.
    space_file, tables = genie_tables()
    ctx.log(f"Genie table list: {space_file}")
    if space_file == GENIE_SPACE_FILES[1]:
        tables = [resources.physical(table) for table in tables]
    else:
        catalogs = {
            resources.data_catalog,
            resources.semantic_catalog,
            resources.foreign_catalog,
        }
        unexpected = sorted({table.partition(".")[0] for table in tables} - catalogs)
        if unexpected:
            raise InfraError(
                f"{space_file} references unexpected catalogs: "
                f"{', '.join(unexpected)}. "
                "Recompile for this environment before grants."
            )
    has_supply = not semantic_only and _found(
        ctx,
        supply_exists,
        f"Catalog {resources.foreign_catalog}",
        f"Catalog {resources.foreign_catalog} not found yet. Skipping its grants. "
        "Re-run after pharma-infra databricks federation create.",
    )

    found_tables = []
    for table in layer_tables(tables, resources.semantic_catalog):
        if _found(
            ctx,
            table_exists(ctx, table),
            f"Table {table}",
            f"Table {table} not found yet. Skipping its grant. "
            "Re-run after pharma-dbx deploy.",
        ):
            found_tables.append(table)

    for role in ctx.resources.role_groups:
        statements = sql_statements(
            GRANTS_PHARMA_SQL, {"ROLE": role}, resources=ctx.resources
        )
        if semantic_only:  # The word before TO names the object of a grant.
            layer = resources.semantic_catalog
            on = [s.split(" TO ")[0].split()[-1].partition(".")[0] for s in statements]
            statements = [s for s, c in zip(statements, on, strict=True) if c == layer]
        for table in found_tables:
            statements += sql_statements(
                GRANTS_LAYER_TABLE_SQL,
                {"ROLE": role, "LAYER_TABLE": table},
                resources=ctx.resources,
            )
        if has_supply:
            statements += sql_statements(
                GRANTS_SUPPLY_SQL, {"ROLE": role}, resources=ctx.resources
            )
        for statement in statements:
            run_sql(ctx, statement, warehouse_id=warehouse)
    if semantic_only:
        return 0

    _legacy(ctx, warehouse, revoke_legacy)
    _warehouse_can_use(ctx, warehouse)
    if not space_id:
        ctx.log(
            f"{GENIE_SPACE_ENV} is not set. Skipping the Genie space grant and "
            "check. Set it to the id pharma-dbx deploy prints, then re-run."
        )
        return 0
    genie_can_run(ctx, space_id)
    return 0 if _check_genie_access(ctx, space_id, make_role_client) else 1


def _check_genie_space(ctx: Context, space_id: str) -> CheckedTarget:
    """Read the Genie space, then check its title, its folder and who owns it.

    The operator sets its ID, so a missing space raises. A failed read raises.
    """

    def get() -> GenieSpace | None:
        try:
            return ctx.workspace().genie.get_space(space_id)
        except NotFound as err:
            raise InfraError(
                f"Genie space {space_id} not found. Check {GENIE_SPACE_ENV}. "
                "This command changed nothing."
            ) from err

    space = ctx.read(f"genie get-space {space_id} # check grant target", get, None)
    if space is not None:
        _verify_genie_target(ctx, space_id, space)
    return check_owner(
        ctx,
        f"Genie space {space_id}",
        exists=space is not None,
        comment=space.description if space else None,
        field="description",
    )


def _verify_genie_target(ctx: Context, space_id: str, space: GenieSpace) -> None:
    """Compare the title and folder with the settings, when either is set."""
    title = ctx.get("PHARMA_GENIE_SPACE_TITLE")
    parent = ctx.get("GENIE_PARENT_PATH")
    if not (title or parent):
        return
    expected_title = title or ctx.resources.genie_title
    if space.title != expected_title:
        raise InfraError(
            f"Genie space {space_id} has title {space.title!r}, "
            f"expected {expected_title!r}. Check {GENIE_SPACE_ENV}."
        )
    if parent and (
        not space.parent_path or not same_workspace_path(space.parent_path, parent)
    ):
        raise InfraError(
            f"Genie space {space_id} has parent path {space.parent_path!r}, "
            f"expected {parent!r}. Check {GENIE_SPACE_ENV}."
        )


def genie_can_run(ctx: Context, space_id: str) -> None:
    """Add CAN_RUN on the Genie space for every role group.

    pharma-dbx deploy creates the space with no grants, and Genie refuses a
    principal with no permission on it. The update adds to the space's ACL and
    keeps the entries already there.
    """
    acl = [
        AccessControlRequest(group_name=role, permission_level=PermissionLevel.CAN_RUN)
        for role in ctx.resources.role_groups
    ]
    ctx.change(
        "update permissions on the genie space: CAN_RUN for "
        + ", ".join(ctx.resources.role_groups),
        lambda: ctx.workspace().permissions.update(
            "genie", space_id, access_control_list=acl
        ),
    )


def _check_genie_access(
    ctx: Context, space_id: str, make_role_client: RoleClientFactory
) -> bool:
    """Read the Genie space as each role's service principal.

    The read is genie.get_space, which changes nothing. A role whose read fails
    gets a FAIL line. A role with no credentials in .env gets a WARN and no
    check. Returns False when any role failed.
    """
    ok = True
    for names in role_names(env=ctx.env):
        client_id = ctx.get(names.dbx_client_id_key)
        client_secret = ctx.get(names.dbx_client_secret_key)
        label = f"genie get-space {space_id} as {names.name}"
        if ctx.dry_run:
            ctx.log(f"+ {label}")
            continue
        if not client_id or not client_secret:
            ctx.result(
                "WARN",
                f"{names.role.value}: {names.dbx_client_id_key} or "
                f"{names.dbx_client_secret_key} is not set. Skipping its Genie "
                "space check.",
            )
            continue
        host = ctx.get("DATABRICKS_HOST") or ctx.workspace().config.host
        ctx.log(f"+ {label}")
        try:
            client = make_role_client(host, client_id, client_secret)
            client.genie.get_space(space_id)
        except (OSError, ValueError) as exc:
            # DatabricksError, ConnectionError and TimeoutError are OSError
            # subclasses. The SDK raises ValueError when the role cannot sign in.
            ok = False
            ctx.result(
                "FAIL",
                f"{names.role.value} cannot open Genie space {space_id}: "
                + SDK_DEBUG_INFO.sub("", str(exc)),
            )
            continue
        ctx.result("PASS", f"{names.role.value} can open Genie space {space_id}")
    return ok


def register(group: CommandGroup) -> None:
    parser = group.command(
        "grants",
        "grant the role groups their UC privileges and warehouse access",
        EPILOG,
        lambda args, ctx: run(ctx, revoke_legacy=args.revoke_legacy),
    )
    parser.add_argument(
        "--revoke-legacy",
        action="store_true",
        help="revoke the legacy catalog grants on pharma_semantic",
    )
