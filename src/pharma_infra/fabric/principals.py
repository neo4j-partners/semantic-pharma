"""``pharma-infra fabric principals``: one Entra app registration per role.

The harness signs in to the Lakehouse SQL analytics endpoint as each role's
service principal. eval/config/principals.yaml names the apps (``name``) and
the ``.env`` key names for their credentials (``fabric``). The credentials go
to the root ``.env``.

Each app gets a service principal, a client secret that expires after
FABRIC_PRINCIPAL_SECRET_DAYS, membership in the Entra group pharma-fabric-sps and
the Viewer role on the workspace. Viewer can read the SQL analytics endpoint with
T-SQL. A Fabric admin must allow the group to use Fabric APIs by hand.

These are separate from the Databricks-managed principals that
``pharma-infra databricks principals`` creates under the same names.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from pharma_infra.core.cli import CommandGroup
from pharma_infra.core.context import Context, InfraConfigError, InfraError
from pharma_infra.core.roles import PRINCIPALS_YAML, FabricKeys, role_names
from pharma_infra.fabric.entra import Entra
from pharma_infra.fabric.workspace import find_workspace_id
from pharma_infra.fabric.workspace_roles import assign_role, print_roles, remove_role
from pharma_load.fabric_items import WorkspaceRole
from pharma_settings.resources import DEFAULT_FABRIC_ROLE_GROUP
from pharma_settings.roles import Role

GROUP_NAME = DEFAULT_FABRIC_ROLE_GROUP
GROUP_DESCRIPTION = "semantic-pharma role service principals for Fabric"
WORKSPACE_ROLE: WorkspaceRole = "Viewer"
DEFAULT_SECRET_DAYS = 30
SECRET_NAME = "pharma-infra"
ENV_NOTE = "Written by pharma-infra fabric principals"

EPILOG = """\
actions:
  create  Create or reuse one Entra app registration and service principal per role,
          named as in eval/config/principals.yaml. Adds them to the Entra group
          pharma-fabric-sps and gives each one Viewer on the workspace. Creates a
          client secret for a role that has none in .env, or whose secret in .env
          has expired, and writes the tenant id, client ids, secrets and secret
          expiry dates to .env (mode 600). A secret with no recorded date is kept
          when Entra lists a secret for the app that ends after today. Create then
          records the earliest such date.
  show    Print each app, its service principal, its secret expiry dates and the
          workspace roles. Never prints a secret.
  delete  Remove the workspace roles, delete the apps and the group, and empty
          their keys in .env. Only apps and the group you own are deleted.

Needs: FABRIC_WORKSPACE_NAME, "az login" with rights to create app registrations
       and groups
       FABRIC_PRINCIPAL_SECRET_DAYS (default 30, at most 365)
A Fabric admin must then allow pharma-fabric-sps under the tenant setting
"Service principals can call Fabric public APIs".
Cost: none. Entra objects and workspace roles are free.
"""


@dataclass(frozen=True)
class RolePrincipal:
    role: Role
    name: str
    keys: FabricKeys

    @property
    def slot(self) -> str:
        """The role in a dry-run placeholder: FIELD_SALES becomes field-sales."""
        return self.role.value.lower().replace("_", "-")


def role_principals(env: Mapping[str, str] = os.environ) -> list[RolePrincipal]:
    """Every role with a ``fabric`` block in principals.yaml."""
    found = [
        RolePrincipal(r.role, r.name, r.fabric) for r in role_names(env=env) if r.fabric
    ]
    if not found:
        raise InfraConfigError(f"{PRINCIPALS_YAML} has no fabric block for any role")
    return found


def _find_app(entra: Entra, name: str, me: str) -> str | None:
    """The app id of the app called ``name`` that the signed-in user owns."""
    app = entra.find_app(name)
    if app is None:
        return None
    if me not in entra.app_owners(app.object_id):
        raise InfraError(
            f"Entra app {name} ({app.app_id}) exists but you do not own it. "
            "Pick another name in eval/config/principals.yaml or ask its owner."
        )
    return app.app_id


def _find_group(ctx: Context, entra: Entra) -> str | None:
    group = entra.find_group(ctx.resources.fabric_role_group)
    return group.id if group else None


def _require_workspace(ctx: Context, name: str) -> str:
    """The workspace id. A missing workspace raises."""
    workspace_id = find_workspace_id(ctx)
    if workspace_id is None:
        raise InfraError(
            f"Fabric workspace {name} does not exist or you cannot see it. "
            "Run pharma-infra fabric workspace create, or ask a workspace admin "
            "for access."
        )
    return workspace_id


def _secret_days(ctx: Context) -> int:
    raw = ctx.default_env("FABRIC_PRINCIPAL_SECRET_DAYS", str(DEFAULT_SECRET_DAYS))
    if not raw.isdigit() or not 1 <= int(raw) <= 365:
        raise InfraConfigError(
            f"FABRIC_PRINCIPAL_SECRET_DAYS must be 1 to 365 days, not {raw!r}"
        )
    return int(raw)


def _keeps_secret(
    ctx: Context,
    entra: Entra,
    p: RolePrincipal,
    app_id: str,
    values: dict[str, str],
) -> bool:
    """Whether .env holds a secret for ``app_id`` that create keeps.

    A date that is today or past, or malformed, means the secret is dead. With no
    date, Entra decides. See ``_undated_secret_lives``.
    """
    stored = ctx.env
    if stored.get(p.keys.client_id) != app_id or not stored.get(p.keys.client_secret):
        return False
    today = datetime.now(UTC).date()
    raw = stored.get(p.keys.secret_expires, "")
    if not raw:
        return _undated_secret_lives(ctx, entra, p, app_id, values)
    try:
        return date.fromisoformat(raw) > today
    except ValueError:
        ctx.warn(f"{p.keys.secret_expires} is not a YYYY-MM-DD date. Replacing it.")
        return False


def _undated_secret_lives(
    ctx: Context,
    entra: Entra,
    p: RolePrincipal,
    app_id: str,
    values: dict[str, str],
) -> bool:
    """Whether the app has a secret that ends after ``today``, for a kept secret.

    No such secret means the one in .env is dead. Otherwise the earliest live end
    date goes to ``values`` so env check warns early, never late. Entra cannot say
    which secret is in .env. If .env holds an old expired secret while a newer
    live one exists, create keeps it.
    """
    today = datetime.now(UTC).date()
    expiries = entra.password_expiries(app_id)
    if expiries is None:
        raise InfraError(f"Entra app {p.name} ({app_id}) has no readable secrets.")
    ends = [e.astimezone(UTC).date() for e in expiries]
    live = sorted(d for d in ends if d > today)
    if not live:
        ctx.log(f"{p.name} has no live secret in Entra. Replacing the one in .env.")
        return False
    if len(live) > 1:
        ctx.warn(
            f"{p.name} has {len(live)} live secrets, and Entra cannot say which one "
            f"is in .env. Writing the earliest expiry to {p.keys.secret_expires}."
        )
    values[p.keys.secret_expires] = live[0].isoformat()
    return True


def _service_principal(entra: Entra, app_id: str, slot: str) -> tuple[str, bool]:
    """The service principal id for ``app_id``, and whether this run made it."""
    found = entra.find_service_principal(app_id)
    if found:
        return found.id, False
    made = entra.create_service_principal(app_id)
    return (made.id if made else f"<sp-object-id-{slot}>"), True


def _create_all(ctx: Context, principals: list[RolePrincipal]) -> None:
    workspace = ctx.get("FABRIC_WORKSPACE_NAME")
    days = _secret_days(ctx)
    names = ", ".join(p.name for p in principals)
    group_name = ctx.resources.fabric_role_group
    ctx.confirm(
        f"Create or reuse the Entra apps {names}, their service principals, "
        f"client secrets valid {days} days, and the group {group_name}, then give "
        f"each principal {WORKSPACE_ROLE} on the Fabric workspace {workspace}? "
        "Entra objects cost nothing."
    )
    # Before any Entra call, so a missing workspace creates nothing.
    workspace_id = _require_workspace(ctx, workspace)
    entra = Entra(ctx)
    me = entra.me()
    tenant = entra.tenant_id()
    group = _find_group(ctx, entra)
    if group:
        ctx.log(f"Group {group_name} exists: {group}")
    else:
        made = entra.create_group(group_name, GROUP_DESCRIPTION)
        group = made.id if made else "<group-id>"
    if me not in entra.group_owners(group) and not ctx.dry_run:
        entra.add_group_owner(group, me)

    stored = ctx.env
    values: dict[str, str] = {}
    today = datetime.now(UTC).date()
    # Midnight UTC on the end day, as the YYYY-MM-DD date az was given before.
    end = datetime.combine(today + timedelta(days=days), time(), UTC)
    sp_ids: dict[str, str] = {}
    for p in principals:
        app_id = _find_app(entra, p.name, me)
        if app_id:
            ctx.log(f"App {p.name} exists: {app_id}")
        else:
            app = entra.create_app(p.name)
            app_id = app.app_id if app else f"<app-id-{p.slot}>"
        sp_id, created = _service_principal(entra, app_id, p.slot)
        sp_ids[p.name] = sp_id
        # A service principal made in this run is in no group yet, and Graph can
        # lag on checkMemberGroups for a new object, so add it without checking.
        if created or not entra.is_member(sp_id, group):
            entra.add_group_member(group, sp_id)
        if _keeps_secret(ctx, entra, p, app_id, values):
            ctx.log(f"{ctx.env_file} already holds a secret for {p.name}. Keeping it.")
            continue
        # The secret goes to .env only. Entra never logs it.
        added = entra.add_password(app_id, SECRET_NAME, end)
        values[p.keys.client_id] = app_id
        values[p.keys.client_secret] = added.text if added else "<secret>"
        values[p.keys.secret_expires] = end.date().isoformat()
    for key in {p.keys.tenant_id for p in principals}:
        if stored.get(key) != tenant:
            values[key] = tenant
    if values:
        ctx.save_env(values, ENV_NOTE)

    for name, sp_id in sp_ids.items():
        ctx.log(f"Workspace role {WORKSPACE_ROLE} for {name}")
        assign_role(ctx, workspace_id, sp_id, WORKSPACE_ROLE)
    ctx.log(
        f"Next: a Fabric admin allows the group {group_name} under the tenant "
        "setting 'Service principals can call Fabric public APIs'. "
        "See infra/README.md, Fabric settings."
    )


def _show(ctx: Context, principals: list[RolePrincipal]) -> None:
    stored = ctx.env
    entra = Entra(ctx)
    me = entra.me()
    group = _find_group(ctx, entra)
    ctx.log(f"Group {ctx.resources.fabric_role_group}: {group or 'missing'}")
    for p in principals:
        app_id = _find_app(entra, p.name, me)
        if not app_id:
            print(f"{p.role.value}: {p.name} missing")
            continue
        sp = entra.find_service_principal(app_id)
        expiries = entra.password_expiries(app_id) or ()
        in_env = stored.get(p.keys.client_id) == app_id and bool(
            stored.get(p.keys.client_secret)
        )
        print(
            f"{p.role.value}: {p.name} app {app_id} sp {sp.id if sp else 'missing'} "
            f"secrets expire {', '.join(e.isoformat() for e in expiries) or 'none'} "
            f"in .env: {'yes' if in_env else 'no'}"
        )
    workspace_id = find_workspace_id(ctx)
    if workspace_id is None:
        ctx.log(f"Fabric workspace {ctx.get('FABRIC_WORKSPACE_NAME')} is missing.")
    else:
        print_roles(ctx, workspace_id)


def _delete(ctx: Context, principals: list[RolePrincipal]) -> None:
    workspace = ctx.get("FABRIC_WORKSPACE_NAME")
    ctx.confirm(
        f"Delete the Entra apps {', '.join(p.name for p in principals)}, the group "
        f"{ctx.resources.fabric_role_group} and their {WORKSPACE_ROLE} roles on the "
        f"Fabric workspace {workspace}, and empty their keys in {ctx.env_file}?"
    )
    workspace_id = find_workspace_id(ctx)
    if workspace_id is None:
        ctx.log(
            f"Fabric workspace {workspace} is missing. No workspace roles to remove."
        )
    entra = Entra(ctx)
    me = entra.me()
    for p in principals:
        app_id = _find_app(entra, p.name, me) or (
            f"<app-id-{p.slot}>" if ctx.dry_run else None
        )
        if not app_id:
            ctx.log(f"App {p.name} does not exist.")
            continue
        # create assigned the role to the service principal's object id.
        sp = entra.find_service_principal(app_id)
        sp_id = sp.id if sp else (f"<sp-object-id-{p.slot}>" if ctx.dry_run else None)
        if sp_id and workspace_id:
            remove_role(ctx, workspace_id, sp_id)
        entra.delete_app(app_id)
    group = _find_group(ctx, entra) or ("<group-id>" if ctx.dry_run else None)
    if group and (ctx.dry_run or me in entra.group_owners(group)):
        entra.delete_group(group)
    elif group:
        ctx.warn(
            f"Group {ctx.resources.fabric_role_group} ({group}) is not yours. "
            "Not deleting it."
        )
    keys = {
        key
        for p in principals
        for key in (
            p.keys.client_id,
            p.keys.client_secret,
            p.keys.secret_expires,
            p.keys.tenant_id,
        )
    }
    ctx.save_env(dict.fromkeys(sorted(keys), ""), ENV_NOTE)


def run(ctx: Context, action: str) -> int:
    """Create, show or delete the role principals for Fabric."""
    ctx.require_env("FABRIC_WORKSPACE_NAME")
    found = role_principals(ctx.env)
    match action:
        case "create":
            _create_all(ctx, found)
        case "show":
            _show(ctx, found)
        case "delete":
            _delete(ctx, found)
        case _:
            raise InfraError(f"unknown principals action {action}")
    return 0


def register(group: CommandGroup) -> None:
    parser = group.command(
        "principals",
        "manage the role service principals",
        EPILOG,
        lambda args, ctx: run(ctx, args.action),
    )
    parser.add_argument("action", choices=["create", "show", "delete"])
