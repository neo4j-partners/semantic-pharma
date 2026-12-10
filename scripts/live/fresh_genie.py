"""Approved live action: create a fresh Genie space for B3 arm G.

The rules are docs/b3/briefs/r4-fresh-genie.md. The script takes no arguments.
It calls guard.require_ready() and guard.require_data() first, then refuses,
before any write, a PHARMA_ENV_FILE that is unset or names another file than
guard.LIVE_ENV_FILE, the shared warehouse 1ad956697a680c71, a title equal to the
benchmark space's, a GENIE_PARENT_PATH under /Workspace/Shared, where every
user inherits CAN_MANAGE, a body that lists one of lane D's store functions and
a space that already has this title (in GENIE_PARENT_PATH when that is set).

It builds the Genie body in memory the way ``pharma-dbx deploy --section
genie`` does, from the repo's data/manifest.json and data/, and creates the
space. It never updates, trashes or deletes a space. The new id replaces
PHARMA_GENIE_SPACE_ID in the env file and is never printed. Each role group
gets CAN_RUN.

Then come the read-only checks of docs/b3/briefs/r4-genie-learning.md. The
learning check reads the space's permissions and SCIM groups. It fails when a
role principal is a workspace admin, directly or through nested groups, and
when any group but admins, an unnamed holder or a role service principal holds
an edit level. Users pass and print as "a user". Two read-backs must give the
same canonical hash,
which prints as the live baseline. The reads come after the grant, so the
baseline is the space as the script leaves it.
"""

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import genie_baseline  # type: ignore[import-not-found]
import guard  # type: ignore[import-not-found]
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.iam import AccessControlResponse, ComplexValue

from pharma_eval.agent.config import DATABRICKS_ENV_DEFAULTS
from pharma_infra.core.context import Context, InfraError
from pharma_infra.core.roles import role_names
from pharma_infra.databricks.grants import genie_can_run
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.databricks import deploy
from pharma_semantic.databricks.common import (
    CONTEXT_STORE_FUNCTION,
    JOIN_PATHS_FUNCTION,
    TABLE_DOCS_FUNCTION,
)
from pharma_semantic.databricks.compile import build_plan
from pharma_semantic.databricks.context import load_context
from pharma_semantic.shared.cli_common import DEFAULT_DEV_QUESTIONS
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR
from pharma_settings import ENV_FILE_VAR
from pharma_settings.resources import (
    DEFAULT_NAMES,
    ResourceNames,
    same_workspace_path,
)

TITLE = f"{DEFAULT_NAMES.genie_title} (B3 arm G)"
WAREHOUSE_ENV = DATABRICKS_ENV_DEFAULTS["warehouse_id_env"]
SPACE_ENV = DATABRICKS_ENV_DEFAULTS["genie_space_id_env"]
STORE_FUNCTIONS = (TABLE_DOCS_FUNCTION, JOIN_PATHS_FUNCTION, CONTEXT_STORE_FUNCTION)
POST_CREATE = "The space exists and the env file holds its id."
EDIT_LEVELS = frozenset({"CAN_EDIT", "CAN_MANAGE", "IS_OWNER"})
ADMINS = "admins"
SCIM_FIELDS = "id,displayName,applicationId,groups"
RERUN = "A rerun refuses by title."
NO_ID = f"Find the space by its title, {TITLE}. The env file is unchanged."


@dataclass(frozen=True)
class SpaceBody:
    """The parts of deploy's Genie step that the create sends."""

    description: str
    serialized: str


@dataclass(frozen=True)
class Principal:
    """A role group or role service principal: the names an ACL entry can give
    it and every group it is in, nested groups included."""

    name: str
    names: frozenset[str]
    groups: frozenset[str]


def space_body(manifest: Path, data: Path) -> SpaceBody:
    """Deploy's Genie step body, built in memory from the compile inputs."""
    ctx = load_context(manifest, guard.ROOT / DEFAULT_KNOWLEDGE_DIR, data)
    plan = build_plan(ctx, guard.ROOT / DEFAULT_DEV_QUESTIONS)
    [(_, step)] = deploy.select_steps(plan, section="genie")
    body = step["body"]
    return SpaceBody(str(body.get("description") or ""), str(body["serialized_space"]))


def store_functions(body: SpaceBody, names: ResourceNames) -> list[str]:
    """The store functions of lane D that the body lists, by physical name."""
    listed = json.loads(body.serialized).get("instructions", {})
    identifiers = {f["identifier"] for f in listed.get("sql_functions", [])}
    return sorted(identifiers & {names.physical(f) for f in STORE_FUNCTIONS})


def _refuse(reason: str) -> None:
    sys.exit(f"fresh Genie refused: {reason}")


def _require_live_env_file(named: str) -> None:
    """Refuse unless the env file is the one the harness loads, so the new id
    lands where arm G reads it."""
    if not named or Path(named).expanduser().resolve() != guard.LIVE_ENV_FILE.resolve():
        _refuse(f"{ENV_FILE_VAR} must name guard.LIVE_ENV_FILE")


def _refuse_shared(parent: str) -> None:
    """A space under Shared inherits users: CAN_MANAGE [review MUST-1]."""
    path = parent.rstrip("/").removeprefix("/Workspace")
    if path == "/Shared" or path.startswith("/Shared/"):
        _refuse(f"{parent} is under /Workspace/Shared, where users can manage it")


def _same_title(ws: WorkspaceClient, parent: str) -> bool:
    token: str | None = None
    while True:
        page = ws.genie.list_spaces(page_token=token)
        for space in page.spaces or []:
            where = space.parent_path or ""
            if space.title == TITLE and (
                not parent or same_workspace_path(where, parent)
            ):
                return True
        token = page.next_page_token
        if not token:
            return False


def _above(ws: WorkspaceClient, start: list[ComplexValue] | None) -> set[str]:
    """Every group above ``start``, by display name, read through SCIM."""
    names: set[str] = set()
    seen: set[str] = set()
    todo = list(start or [])
    while todo:
        ref = todo.pop()
        if not ref.value:
            raise InfraError("a SCIM group reference has no id")
        if ref.value in seen:
            continue
        seen.add(ref.value)
        group = ws.groups.get(ref.value)
        names.add(group.display_name or ref.display or ref.value)
        todo += group.groups or []
    return names


def _principals(ctx: Context, ws: WorkspaceClient) -> list[Principal]:
    """Each role group and role service principal, each found exactly once."""
    out = []
    for name in ctx.resources.role_groups:
        query = f'displayName eq "{name}"'
        found = list(ws.groups.list(filter=query, attributes=SCIM_FIELDS))
        if len(found) != 1:
            raise InfraError(f"role group {name} found {len(found)} times")
        above = _above(ws, found[0].groups)
        out.append(Principal(name, frozenset(), frozenset({name, *above})))
    for role in role_names(env=ctx.env):
        query = f'displayName eq "{role.name}"'
        sps = list(ws.service_principals.list(filter=query, attributes=SCIM_FIELDS))
        if len(sps) != 1:
            raise InfraError(f"role service principal {role.name} found {len(sps)}")
        names = frozenset({role.name, sps[0].application_id or role.name})
        out.append(Principal(role.name, names, frozenset(_above(ws, sps[0].groups))))
    return out


def _holder(entry: AccessControlResponse) -> str:
    if entry.user_name:
        return "a user"
    named = entry.group_name or entry.display_name or entry.service_principal_name
    return named or "unnamed"


def _edits(entry: AccessControlResponse, principals: list[Principal]) -> bool:
    """Whether an entry with an edit level fails [review MUST-1]. A group fails
    unless it is admins, which the admin check has shown holds no role
    principal, because SCIM may not list system groups such as users. A user is
    no role principal. A service principal fails if it is a role's."""
    if entry.user_name:
        return False
    if entry.group_name:
        return entry.group_name != ADMINS
    if not entry.service_principal_name:
        return True
    held = {entry.service_principal_name, entry.display_name}
    return any(held & p.names for p in principals)


def learning_check(ctx: Context, ws: WorkspaceClient, space_id: str) -> list[str]:
    """Print each ACL entry's name and levels, and return the failures."""
    acl = ws.permissions.get("genie", space_id).access_control_list or []
    principals = _principals(ctx, ws)
    failures = [
        f"{p.name} is a workspace admin" for p in principals if ADMINS in p.groups
    ]
    for entry in acl:
        levels = {
            p.permission_level.value
            for p in entry.all_permissions or []
            if p.permission_level is not None
        }
        line = f"{_holder(entry)}: {', '.join(sorted(levels))}"
        print(line)
        if levels & EDIT_LEVELS and _edits(entry, principals):
            failures.append(line)
    return failures


def _after_create(ctx: Context, ws: WorkspaceClient, space_id: str) -> None:
    """The grant, the learning check and the live baseline. Raises on a failure."""
    genie_can_run(ctx, space_id)
    print("CAN_RUN granted to the role groups")
    if failures := learning_check(ctx, ws, space_id):
        raise InfraError("learning check failed: " + "; ".join(failures))
    print("learning check passed")
    first, second = (
        genie_baseline.space_sha256(
            ws.genie.get_space(space_id, include_serialized_space=True)
        )
        for _ in range(2)
    )
    if first != second:
        raise InfraError("the two read-backs hash differently, so no baseline")
    print(f"live space sha256 {first}")


def main() -> None:
    guard.require_ready()
    print("guard passed")
    guard.require_data()
    print("data check passed")
    ctx = Context.create(dry_run=False, assume_yes=False)
    _require_live_env_file(ctx.get(ENV_FILE_VAR))
    try:
        ctx.require_env(WAREHOUSE_ENV)
    except InfraError as err:
        _refuse(str(err))
    warehouse: str = ctx.get(WAREHOUSE_ENV)
    parent: str = ctx.get("GENIE_PARENT_PATH")
    if warehouse == SHARED_WAREHOUSE_ID:
        _refuse(f"{warehouse} is the shared warehouse")
    if ctx.resources.genie_title == TITLE:
        _refuse("the title is the benchmark Genie space's title")
    _refuse_shared(parent)
    print("settings read")
    body = space_body(guard.ROOT / "data" / "manifest.json", guard.ROOT / "data")
    listed = store_functions(body, ctx.resources)
    if listed:
        _refuse("the body lists store functions " + ", ".join(listed))
    print("space body compiled, no store function")
    try:
        ws = ctx.workspace()
        if _same_title(ws, parent):
            _refuse(f"a space titled {TITLE} already exists")
        print("no space with this title")
        space = ws.genie.create_space(
            warehouse,
            body.serialized,
            title=TITLE,
            description=body.description,
            parent_path=parent or None,
        )
    except (DatabricksError, InfraError, ValueError) as err:
        sys.exit(f"fresh Genie failed at or before the create: {err}. {RERUN}")
    space_id = space.space_id or ""
    if not space_id:
        sys.exit(f"fresh Genie: the create returned no space id. {NO_ID}")
    print("space created")
    digest = hashlib.sha256(body.serialized.encode()).hexdigest()
    print(f"serialized space sha256 {digest}")
    try:
        ctx.save_env({SPACE_ENV: space_id}, note="fresh Genie space for B3 arm G")
    except (InfraError, ValueError, OSError) as err:
        message = str(err).replace(space_id, "<new space>")
        sys.exit(f"fresh Genie: the space exists, the env file write failed: {message}")
    print(f"{SPACE_ENV} written to the env file")
    try:
        _after_create(ctx, ws, space_id)
    except (DatabricksError, InfraError, ValueError, OSError) as err:
        message = str(err).replace(space_id, "<new space>")
        sys.exit(f"fresh Genie failed after the create: {message}. {POST_CREATE}")
    sys.exit(0)


if __name__ == "__main__":
    main()
