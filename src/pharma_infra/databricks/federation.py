"""``pharma-infra databricks federation``: OneLake catalog federation (Open 2).

``create`` makes, in order:

1. An Azure Databricks Access Connector with a system-assigned identity
   (azure-mgmt-databricks, through ``access_connector``).
2. A Contributor role for that identity on the Fabric workspace (Fabric REST
   API, through ``pharma_infra.fabric.workspace_roles``).
3. A UC storage credential that uses the connector (Databricks SDK).
4. A UC connection of TYPE onelake (SQL file, run on the warehouse).
5. The read-only foreign catalog supply_demo (SQL file, run on the warehouse).

``create`` marks objects 3 to 5 with this deployment's ID in their comments
(``pharma_settings.ownership``). ``create`` and ``delete`` first check the
marker and the target of each one that exists. One that is not owned, or whose
owner is unclear, stops the command before it changes anything.

Treat OneLake federation as preview until the release notes say otherwise.
The connector and the UC objects are free. Queries on supply_demo run on the
SQL warehouse and also draw Fabric capacity for the OneLake reads.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from databricks.sdk.errors import NotFound
from databricks.sdk.service.catalog import (
    AzureManagedIdentityRequest,
    CatalogInfo,
    ConnectionInfo,
    StorageCredentialInfo,
)

from pharma_infra.core.cli import CommandGroup
from pharma_infra.core.context import INFRA_DIR, REPO_DIR, Context, InfraError
from pharma_infra.core.databricks import run_sql
from pharma_infra.core.templates import sql_statements
from pharma_infra.databricks import access_connector
from pharma_infra.databricks.access_connector import ConnectorTarget
from pharma_infra.databricks.catalogs import (
    CheckedTarget,
    check_owner,
    ensure_deployment_id,
    require_owned,
)
from pharma_infra.fabric.workspace import (
    DEFAULT_LAKEHOUSE,
    find_workspace_id,
    verify_workspace_id,
    verify_workspace_ids,
)
from pharma_infra.fabric.workspace_roles import (
    assign_role,
    print_roles,
    remove_role,
)
from pharma_settings.ownership import DEPLOYMENT_ID_VAR, compare, marker, with_marker

DEFAULT_CONNECTOR = "pharma-onelake-connector"
DEFAULT_CREDENTIAL = "onelake_supply_cred"
DEFAULT_CONNECTION = "onelake_supply_demo"
SQL_DIR = INFRA_DIR / "databricks" / "sql"
CONNECTION_SQL = SQL_DIR / "federation_connection.sql"
CATALOG_SQL = SQL_DIR / "federation_catalog.sql"
WORKSPACE_PLACEHOLDER = "<fabric-workspace-id>"
ENV_NOTE = "Written by pharma-infra databricks federation create"

EPILOG = f"""\
actions:
  create  Create, in order: an Azure Databricks Access Connector with a
          system-assigned identity, a Contributor role for that identity on the
          Fabric workspace, a UC storage credential that uses the connector, a UC
          connection of TYPE onelake, and the read-only foreign catalog supply_demo.
          Skips each object that exists. Setting the role again is harmless,
          so create is safe to re-run.
  show    Print the connector, the workspace roles, the storage credential, the
          connection and the foreign catalog, and whether each is present or
          missing. Exits 1 when any is missing.
  delete  Delete the foreign catalog, the connection, the storage credential, the
          connector's workspace role and the access connector.

create and delete change nothing when an existing credential, connection or
foreign catalog does not carry this deployment's marker,
"{marker(f"<{DEPLOYMENT_ID_VAR}>")}", in its comment,
or points at a target other than the one in the settings. The first create
writes {DEPLOYMENT_ID_VAR} to .env.

Treat OneLake federation as preview until the release notes say otherwise.
Do the Fabric tenant and workspace settings in infra/README.md by hand first.

Needs: AZURE_SUBSCRIPTION_ID AZURE_RESOURCE_GROUP AZURE_LOCATION (create)
       AZURE_ACCESS_CONNECTOR_NAME (default pharma-onelake-connector)
       FABRIC_WORKSPACE_NAME, FABRIC_WORKSPACE_ID FABRIC_LAKEHOUSE_ID (create,
       and delete when the connection and the foreign catalog exist)
       {DEPLOYMENT_ID_VAR} (delete, and create when an object exists)
       FABRIC_LAKEHOUSE_NAME (default SUPPLY_DEMO)
       DATABRICKS_CONFIG_PROFILE (metastore admin, or CREATE CONNECTION,
       CREATE STORAGE CREDENTIAL, CREATE CATALOG)
       DATABRICKS_WAREHOUSE_ID (create)
       DATABRICKS_ONELAKE_CREDENTIAL (default onelake_supply_cred)
       DATABRICKS_ONELAKE_CONNECTION (default onelake_supply_demo)
Run "az login" first.
Cost: the connector and the UC objects are free. Queries on supply_demo run on
the SQL warehouse and also draw Fabric capacity for the OneLake reads.
"""


def _target(ctx: Context) -> ConnectorTarget:
    return ConnectorTarget(
        ctx.get("AZURE_SUBSCRIPTION_ID"),
        ctx.get("AZURE_RESOURCE_GROUP"),
        ctx.get("AZURE_ACCESS_CONNECTOR_NAME"),
    )


def _run_sql_file(ctx: Context, path: Path) -> None:
    ctx.log(f"Running SQL file {path.relative_to(REPO_DIR)}")
    warehouse = ctx.get("DATABRICKS_WAREHOUSE_ID")
    for statement in sql_statements(path, ctx.env):
        run_sql(ctx, statement, warehouse_id=warehouse)


@dataclass(frozen=True, slots=True)
class CheckedObjects:
    """The UC federation objects after the ownership check."""

    credential: CheckedTarget
    connection: CheckedTarget
    catalog: CheckedTarget

    def require_owned(self) -> None:
        """Stop when any object is refused. Call it before the first change."""
        require_owned(self.credential, self.connection, self.catalog)


def _set_defaults(ctx: Context) -> None:
    ctx.default_env("AZURE_ACCESS_CONNECTOR_NAME", DEFAULT_CONNECTOR)
    ctx.default_env("FABRIC_LAKEHOUSE_NAME", DEFAULT_LAKEHOUSE)
    ctx.default_env("DATABRICKS_ONELAKE_CREDENTIAL", DEFAULT_CREDENTIAL)
    ctx.default_env("DATABRICKS_ONELAKE_CONNECTION", DEFAULT_CONNECTION)


def _connector_id(ctx: Context) -> str:
    """The Azure ID of this deployment's connector. Empty when a name is unset."""
    target = _target(ctx)
    return target.path if target.subscription and target.group else ""


def _check_credential(ctx: Context) -> CheckedTarget:
    name = ctx.get("DATABRICKS_ONELAKE_CREDENTIAL")
    info: StorageCredentialInfo | None = _get(
        ctx,
        f"workspace storage-credentials get {name}",
        lambda: ctx.workspace().storage_credentials.get(name),
    )
    identity = info.azure_managed_identity if info else None
    return check_owner(
        ctx,
        f"storage credential {name}",
        exists=info is not None,
        comment=info.comment if info else None,
        targets=[
            compare(
                "access connector",
                identity.access_connector_id if identity else None,
                _connector_id(ctx),
                "the connector in AZURE_SUBSCRIPTION_ID, AZURE_RESOURCE_GROUP and "
                "AZURE_ACCESS_CONNECTOR_NAME",
            )
        ],
    )


def _check_connection(ctx: Context) -> CheckedTarget:
    name = ctx.get("DATABRICKS_ONELAKE_CONNECTION")
    info: ConnectionInfo | None = _get(
        ctx,
        f"workspace connections get {name}",
        lambda: ctx.workspace().connections.get(name),
    )
    options = (info.options if info else None) or {}
    return check_owner(
        ctx,
        f"connection {name}",
        exists=info is not None,
        comment=info.comment if info else None,
        targets=[
            compare(
                "Fabric workspace",
                options.get("workspace"),
                ctx.get("FABRIC_WORKSPACE_ID"),
                "FABRIC_WORKSPACE_ID",
            ),
            compare(
                "storage credential",
                options.get("credential"),
                ctx.get("DATABRICKS_ONELAKE_CREDENTIAL"),
                "DATABRICKS_ONELAKE_CREDENTIAL",
            ),
        ],
    )


def _check_foreign_catalog(ctx: Context) -> CheckedTarget:
    name = ctx.resources.foreign_catalog
    info: CatalogInfo | None = _get(
        ctx,
        f"workspace catalogs get {name}",
        lambda: ctx.workspace().catalogs.get(name),
    )
    options = (info.options if info else None) or {}
    return check_owner(
        ctx,
        f"foreign catalog {name}",
        exists=info is not None,
        comment=info.comment if info else None,
        targets=[
            compare(
                "connection",
                info.connection_name if info else None,
                ctx.get("DATABRICKS_ONELAKE_CONNECTION"),
                "DATABRICKS_ONELAKE_CONNECTION",
            ),
            compare(
                "Fabric Lakehouse",
                options.get("data_item"),
                ctx.get("FABRIC_LAKEHOUSE_ID"),
                "FABRIC_LAKEHOUSE_ID",
            ),
        ],
    )


def check_objects(ctx: Context) -> CheckedObjects:
    """Read the UC federation objects and check who owns each one.

    It changes nothing and refuses nothing itself. A failed read raises.
    """
    _set_defaults(ctx)
    return CheckedObjects(
        credential=_check_credential(ctx),
        connection=_check_connection(ctx),
        catalog=_check_foreign_catalog(ctx),
    )


def _create(ctx: Context) -> None:
    ctx.require_env(
        "AZURE_LOCATION",
        "FABRIC_WORKSPACE_ID",
        "FABRIC_LAKEHOUSE_ID",
        "DATABRICKS_WAREHOUSE_ID",
    )
    connector_name = ctx.get("AZURE_ACCESS_CONNECTOR_NAME")
    credential = ctx.get("DATABRICKS_ONELAKE_CREDENTIAL")
    connection = ctx.get("DATABRICKS_ONELAKE_CONNECTION")
    ctx.confirm(
        "Create the access connector, storage credential, OneLake connection and "
        f"foreign catalog {ctx.resources.foreign_catalog}? "
        "They are free. Queries on them "
        "cost warehouse and Fabric capacity time."
    )

    verify_workspace_ids(ctx)
    checked = check_objects(ctx)
    checked.require_owned()
    own_id = ensure_deployment_id(ctx, ENV_NOTE)

    # 1. Access connector. A new one comes from the create's final result.
    target = _target(ctx)
    connector = access_connector.read(ctx, target, None)
    if connector is not None:
        ctx.log(f"Access connector {connector_name} already exists.")
    else:
        created = access_connector.create(ctx, target, ctx.get("AZURE_LOCATION"))
        connector = created or access_connector.PLACEHOLDER
    connector_id, principal_id = connector.id, connector.principal_id
    ctx.log(f"Connector identity principal id: {principal_id}")

    # 2. Fabric workspace role. A principal with another role is changed to it.
    assign_role(ctx, ctx.get("FABRIC_WORKSPACE_ID"), principal_id, "Contributor")

    # 3. Storage credential. The SDK sends the name in the request body, which
    # keeps the fix for CLI 1.27, which rejected a positional name with --json.
    if checked.credential.exists:
        ctx.log(f"Storage credential {credential} already exists.")
    else:
        comment = with_marker(
            "Access connector for OneLake federation to "
            f"{ctx.get('FABRIC_LAKEHOUSE_NAME')}",
            own_id,
        )
        ctx.change(
            f"workspace storage-credentials create {credential} "
            f"--azure-managed-identity access_connector_id={connector_id}",
            lambda: ctx.workspace().storage_credentials.create(
                name=credential,
                comment=comment,
                azure_managed_identity=AzureManagedIdentityRequest(
                    access_connector_id=connector_id
                ),
            ),
        )

    # 4. Connection. CREATE CONNECTION has no IF NOT EXISTS in the OneLake doc,
    # so check first.
    if checked.connection.exists:
        ctx.log(f"Connection {connection} already exists.")
    else:
        _run_sql_file(ctx, CONNECTION_SQL)

    # 5. Foreign catalog (IF NOT EXISTS)
    _run_sql_file(ctx, CATALOG_SQL)
    ctx.log(
        "Next: pharma-infra databricks grants, "
        "then pharma-infra databricks smoke-federation"
    )


def _print_json(info: Any) -> None:
    if info is not None:
        print(json.dumps(info.as_dict(), indent=2))


def _get(ctx: Context, label: str, get: Callable[[], Any]) -> Any:
    """A UC object's info, or None when it does not exist. A dry run returns None."""

    def call() -> Any:
        try:
            return get()
        except NotFound:
            return None

    return ctx.read(label, call, None)


def _report(ctx: Context, what: str, present: bool, missing: list[str]) -> None:
    """Print whether ``what`` exists. A dry run checks nothing, so reports nothing."""
    if ctx.dry_run:
        return
    print(f"{what}: {'present' if present else 'missing'}")
    if not present:
        missing.append(what)


def _show(ctx: Context) -> None:
    """Report every object as present or missing, then fail when any is missing."""
    connector = ctx.get("AZURE_ACCESS_CONNECTOR_NAME")
    credential = ctx.get("DATABRICKS_ONELAKE_CREDENTIAL")
    connection = ctx.get("DATABRICKS_ONELAKE_CONNECTION")
    missing: list[str] = []
    # Only a 404 with ResourceNotFound or ResourceGroupNotFound is a missing
    # connector. Any other failure raises.
    found = access_connector.read(ctx, _target(ctx), None)
    if found is not None:
        shown = {
            "id": found.id,
            "principalId": found.principal_id,
            "location": found.location,
        }
        print(json.dumps(shown, indent=2))
    _report(ctx, f"access connector {connector}", found is not None, missing)
    workspace_id = find_workspace_id(ctx, WORKSPACE_PLACEHOLDER)
    if workspace_id is None:
        ctx.log(f"Fabric workspace {ctx.get('FABRIC_WORKSPACE_NAME')} is missing.")
    else:
        print_roles(ctx, workspace_id)
    objects: list[tuple[str, str, Callable[[], Any]]] = [
        (
            f"storage credential {credential}",
            f"workspace storage-credentials get {credential}",
            lambda: ctx.workspace().storage_credentials.get(credential),
        ),
        (
            f"connection {connection}",
            f"workspace connections get {connection}",
            lambda: ctx.workspace().connections.get(connection),
        ),
        (
            f"foreign catalog {ctx.resources.foreign_catalog}",
            f"workspace catalogs get {ctx.resources.foreign_catalog}",
            lambda: ctx.workspace().catalogs.get(ctx.resources.foreign_catalog),
        ),
    ]
    for what, label, get in objects:
        info = _get(ctx, label, get)
        _print_json(info)
        _report(ctx, what, info is not None, missing)
    if missing:
        raise InfraError(
            f"Missing: {', '.join(missing)}. "
            "Run pharma-infra databricks federation create."
        )


def _delete(ctx: Context) -> None:
    credential = ctx.get("DATABRICKS_ONELAKE_CREDENTIAL")
    connection = ctx.get("DATABRICKS_ONELAKE_CONNECTION")
    ctx.confirm(
        f"Delete foreign catalog {ctx.resources.foreign_catalog}, connection, storage "
        "credential, the Fabric role and the access connector?"
    )
    checked = check_objects(ctx)
    checked.require_owned()
    target = _target(ctx)
    connector = access_connector.read(ctx, target, access_connector.PLACEHOLDER)
    workspace_id = (
        None if connector is None else find_workspace_id(ctx, WORKSPACE_PLACEHOLDER)
    )
    if workspace_id is not None and ctx.get("FABRIC_WORKSPACE_ID"):
        verify_workspace_id(ctx)

    if checked.catalog.exists or ctx.dry_run:
        ctx.change(
            f"workspace catalogs delete {ctx.resources.foreign_catalog} --force",
            lambda: ctx.workspace().catalogs.delete(
                ctx.resources.foreign_catalog, force=True
            ),
        )
    if checked.connection.exists or ctx.dry_run:
        ctx.change(
            f"workspace connections delete {connection}",
            lambda: ctx.workspace().connections.delete(connection),
        )
    if checked.credential.exists or ctx.dry_run:
        ctx.change(
            f"workspace storage-credentials delete {credential} --force",
            lambda: ctx.workspace().storage_credentials.delete(credential, force=True),
        )
    if connector is not None:
        if workspace_id is not None:
            remove_role(ctx, workspace_id, connector.principal_id)
        access_connector.delete(ctx, target)


def run(ctx: Context, action: str) -> int:
    """Create, show or delete the OneLake catalog federation objects."""
    ctx.require_env("AZURE_SUBSCRIPTION_ID", "AZURE_RESOURCE_GROUP",
                    "FABRIC_WORKSPACE_NAME")  # fmt: skip
    _set_defaults(ctx)
    match action:
        case "create":
            _create(ctx)
        case "show":
            _show(ctx)
        case "delete":
            _delete(ctx)
        case _:
            raise InfraError(f"unknown federation action {action}")
    return 0


def register(group: CommandGroup) -> None:
    parser = group.command(
        "federation",
        "manage the OneLake catalog federation",
        EPILOG,
        lambda args, ctx: run(ctx, args.action),
    )
    parser.add_argument("action", choices=["create", "show", "delete"])
