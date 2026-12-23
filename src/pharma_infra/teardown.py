"""``pharma-infra teardown smoke|all``: remove the smoke objects or every resource.

``smoke`` removes every object the P1 smoke tests create and leaves the
infrastructure in place. Before it asks or removes anything, it checks
FABRIC_WORKSPACE_NAME and FABRIC_LAKEHOUSE_NAME against FABRIC_WORKSPACE_ID and
FABRIC_LAKEHOUSE_ID with ``verify_target``, so a stale id cannot point the
deletes at another Lakehouse. A mismatch raises and removes nothing. It also
checks who owns the data catalog that holds the smoke schema, and reads whether
that schema exists. A catalog that is not owned, or whose owner is unclear, and
a failed read each remove nothing.

- Fabric: Files/smoke in the Lakehouse, and the smoke table dbo.<FABRIC_SMOKE_TABLE>,
  through the OneLake API. A deleted table is followed by a SQL endpoint
  metadata refresh.
- Databricks: the Genie space "semantic-pharma P1 smoke" and the schema
  pharma_demo.p1_smoke.
- Local: the generated smoke parquet file.

The smoke logs in infra/smoke/logs are kept as evidence. The Aura smoke test
runs RETURN 1 only, so it leaves nothing behind.

``all`` deletes every resource the infra commands create, in reverse dependency
order. Each step runs the owning command's ``delete``. A failed step is reported
and the rest still run. When the workspace step keeps a workspace because its
name differs, the capacity step is skipped and the capacity is kept. A capacity
this teardown resumed is suspended again. Before any capacity resume it reads
the Fabric target settings, and a missing FABRIC_WORKSPACE_NAME stops it with
nothing sent. Then it checks who owns the UC catalogs and the OneLake federation
objects, all of them before the resume. One that is not owned, or whose owner is
unclear, or a failed read stops the teardown, and no step runs. After the resume
and before the first delete, it checks the Fabric target the same way as
``smoke``. A mismatch stops the whole teardown and deletes nothing. A
failed read is a failed step. When FABRIC_LAKEHOUSE_ID is unset, the setup is
half built: only the workspace is checked, and the smoke step is skipped, since
the workspace step deletes what is left. A "Smoke Genie space" step still
trashes the smoke Genie space. The Aura instance is kept unless --delete-aura is
passed: without it the Aura step is skipped and listed in the summary. With the
flag the step deletes the scored instance only. The dev instance stays until
``pharma-infra neo4j aura delete --only dev``. --delete-aura without
AURA_INSTANCE_ID stops before the confirm, with nothing read or sent.
"""

from __future__ import annotations

import argparse
import dataclasses
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.dashboards import GenieSpace

from pharma_infra.core.cli import CommandGroup, add_group
from pharma_infra.core.context import (
    REPO_DIR,
    Context,
    InfraConfigError,
    InfraError,
)
from pharma_infra.core.names import (
    SMOKE_SCHEMA,
)
from pharma_infra.databricks import catalogs, federation, principals, warehouse
from pharma_infra.databricks.smoke import smoke_space_ids
from pharma_infra.fabric import capacity, workspace
from pharma_infra.fabric import principals as fabric_principals
from pharma_infra.fabric.smoke import (
    SMOKE_FABRIC_DIR,
    SMOKE_TABLE,
    LakehouseFolders,
    lakehouse_folders,
    refresh_label,
    verify_label,
)
from pharma_infra.fabric.workspace import DEFAULT_LAKEHOUSE
from pharma_infra.neo4j import aura
from pharma_load.engines import EngineError
from pharma_load.fabric_api import FABRIC_API, FabricApiError, Pacing
from pharma_load.fabric_loader import OneLakeApiLoader
from pharma_load.report import LoadError
from pharma_semantic.shared.errors import ConfigError
from pharma_settings import EnvFileError
from pharma_settings.neo4j_instance import Neo4jInstance

SMOKE_WORK_DIR = "semantic-pharma-smoke"

SMOKE_EPILOG = """\
Removes every object the P1 smoke tests create. Infrastructure stays in place.
  Fabric:     Files/smoke in the Lakehouse, and the smoke table
              dbo.<FABRIC_SMOKE_TABLE>.
  Databricks: the Genie space "semantic-pharma P1 smoke" and the schema
              pharma_demo.p1_smoke.
  Local:      the generated smoke parquet file.
The smoke logs in infra/smoke/logs are kept as evidence.
The Aura smoke test runs RETURN 1 only, so it leaves nothing behind.
Removes nothing when the data catalog exists without this deployment's marker in
its comment.

  --keep-fabric-table  Leave dbo.<FABRIC_SMOKE_TABLE> in place. Use this after the
                       P2 loader has loaded the real table under the same name.

Needs: FABRIC_WORKSPACE_NAME FABRIC_LAKEHOUSE_NAME (default SUPPLY_DEMO)
       FABRIC_WORKSPACE_ID FABRIC_LAKEHOUSE_ID, "az login" for the token
       DATABRICKS_CONFIG_PROFILE or DATABRICKS_HOST
       PHARMA_DEPLOYMENT_ID when the data catalog exists
       FABRIC_SMOKE_TABLE (default MATERIAL_NDC_XREF)
       GENIE_PARENT_PATH for automatic deletion of a unique smoke Genie space
Cost: none. The warehouse is not needed. Fabric calls need the capacity active.
"""

ALL_EPILOG = """\
Deletes every resource the infra commands create, in reverse dependency order:
  smoke objects, the Aura instance (only with --delete-aura), the OneLake
  federation objects and access connector, the Databricks role principals and
  groups, the Fabric role principals (Entra apps) and their group, the UC
  catalogs, the SQL warehouse, the Fabric workspace and the Fabric capacity.
Each step runs the owning command's delete. A failed step is reported and the
rest still run. When the workspace step keeps a workspace because its name
differs, the capacity step is skipped and the capacity is kept. A capacity this
teardown resumed is suspended again. Data in the catalogs and the Lakehouse is
lost.
The Aura instance is kept unless --delete-aura is passed.
Before the capacity is resumed, every UC catalog, storage credential, connection
and foreign catalog it would delete is checked for this deployment's marker. One
that is not owned, or that it cannot read, stops the teardown and nothing is
deleted. The error names the commands that delete the Fabric resources alone.
Before the first delete, a set FABRIC_WORKSPACE_ID is checked against
FABRIC_WORKSPACE_NAME and FABRIC_LAKEHOUSE_NAME. A missing
FABRIC_WORKSPACE_NAME stops the teardown before the capacity is resumed. A
mismatch stops it, suspends a capacity it resumed, and deletes nothing. Without
FABRIC_LAKEHOUSE_ID only the workspace is checked, and the smoke objects step
is skipped except for the smoke Genie space.
Without --yes it asks you to type 'delete everything'. The steps then do not
ask again.

  --delete-aura  Delete the scored Aura instance too. The dev instance stays;
                 delete it with: pharma-infra neo4j aura delete --only dev.
                 It needs AURA_INSTANCE_ID, and stops before the confirm and
                 any delete when it is unset.

Needs: Databricks access and PHARMA_DEPLOYMENT_ID for the ownership check, and
       the settings of each command it runs. A step whose settings are missing
       fails and is reported at the end. --delete-aura needs AURA_INSTANCE_ID.
Cost: stops every charge. A paused capacity is resumed first so the Fabric
      workspace can be deleted. That bills for the few minutes the teardown takes.
"""
CONFIRM_PHRASE = "delete everything"
STEP_ERRORS = (
    InfraError,
    ConfigError,
    EnvFileError,
    DatabricksError,
    EngineError,
    LoadError,
)
RESUME_STEP = "Resume Fabric capacity for teardown"
TARGET_STEP = "Verify Fabric target"
NO_LAKEHOUSE = "FABRIC_LAKEHOUSE_ID unset"
STOPPED = "Teardown stopped before any delete."
FABRIC_ALONE = (
    "To delete only the Fabric resources, run these in order: "
    "pharma-infra fabric capacity resume if the capacity is paused, "
    "pharma-infra fabric principals delete, pharma-infra fabric workspace delete, "
    "pharma-infra fabric capacity delete."
)
AURA_STEP = "Aura instance"
WORKSPACE_STEP = "Fabric workspace and Lakehouse"
CAPACITY_STEP = "Fabric capacity"


class TargetMismatchError(Exception):
    """The Fabric target exists but its id or name differs from the settings.

    It derives from ``Exception`` only, so the ``STEP_ERRORS`` handler cannot
    catch it and ``teardown all`` stops.
    """


@dataclasses.dataclass(frozen=True)
class Skipped:
    """A ``teardown all`` step that does not run, why, and what it leaves."""

    reason: str
    left: str = ""


AURA_KEPT = Skipped("Aura is kept", "Pass --delete-aura to delete it.")
WORKSPACE_KEPT = Skipped(
    "the Fabric workspace was kept",
    "Fix FABRIC_WORKSPACE_ID or FABRIC_WORKSPACE_NAME, then rerun "
    "pharma-infra teardown all.",
)


@dataclasses.dataclass(frozen=True)
class FabricTarget:
    """The Fabric ids and the names they must have.

    ``lakehouse_id`` is None for a half-built setup, so only the workspace is
    checked.
    """

    workspace_id: str
    lakehouse_id: str | None
    workspace_name: str
    lakehouse_name: str


def _schema_exists(ctx: Context, full_name: str) -> bool:
    """True when the schema exists. A dry run reports missing."""
    return catalogs.exists(
        ctx, f"schemas get {full_name}", lambda: ctx.workspace().schemas.get(full_name)
    )


def _trash_space(ctx: Context, space_id: str) -> None:
    ctx.change(
        f"genie trash-space {space_id}",
        lambda: ctx.workspace().genie.trash_space(space_id),
    )


def _smoke_work_dir() -> Path:
    """The local smoke parquet folder, written by pharma-infra fabric smoke-load."""
    return Path(tempfile.gettempdir()) / SMOKE_WORK_DIR


def _remove_smoke_genie(ctx: Context) -> None:
    """Trash the one smoke Genie space in GENIE_PARENT_PATH. No Lakehouse needed.

    Several matching spaces warn and trash nothing. An unset GENIE_PARENT_PATH
    warns, since an unscoped match could be another deployment's space.
    """
    parent_path = ctx.get("GENIE_PARENT_PATH")
    if parent_path:
        placeholder = [
            GenieSpace(
                space_id="<space-id>",
                title=ctx.resources.smoke_genie_title,
                parent_path=parent_path,
            )
        ]
        space_ids = smoke_space_ids(ctx, placeholder, parent_path=parent_path)
        if len(space_ids) == 1:
            _trash_space(ctx, space_ids[0])
        elif space_ids:
            ctx.warn(
                f"Found multiple matching Genie spaces in {parent_path}: "
                f"{', '.join(space_ids)}. "
                "Verify which space belongs to this deployment."
            )
    else:
        ctx.warn("Skipping smoke Genie cleanup. To scope it, set GENIE_PARENT_PATH.")


def _remove_fabric_smoke(
    ctx: Context,
    folders: LakehouseFolders,
    loader: OneLakeApiLoader,
    table: str | None,
) -> None:
    """Delete Files/smoke and, unless ``table`` is None, the smoke table.

    A deleted table is followed by a SQL endpoint metadata refresh, so the
    endpoint stops listing it.
    """
    files = f"Files/{SMOKE_FABRIC_DIR}"
    if folders.exists(files) or ctx.dry_run:
        folders.delete(files)
    if table is None:
        return
    deleted = False
    for path in (f"Tables/dbo/{table}", f"Tables/{table}"):
        if folders.exists(path) or ctx.dry_run:
            folders.delete(path)
            deleted = True
    if deleted:
        ctx.change(
            refresh_label(folders.workspace_id, folders.lakehouse_id),
            loader.refresh_metadata,
        )


def smoke(ctx: Context, keep_fabric_table: bool) -> int:
    """Remove the smoke files, the Genie space, the smoke schema and the table.

    ``keep_fabric_table`` leaves dbo.<FABRIC_SMOKE_TABLE> in place, for when the
    P2 loader has loaded the real table under the same name.

    The names are checked against the ids first, so a stale id raises
    ``LoadError`` before anything is removed. The owner of the data catalog is
    checked next, since the smoke schema is deleted by name with all it holds.
    """
    ctx.require_env(
        "FABRIC_WORKSPACE_NAME", "FABRIC_WORKSPACE_ID", "FABRIC_LAKEHOUSE_ID"
    )
    workspace_name = ctx.get("FABRIC_WORKSPACE_NAME")
    lakehouse = ctx.default_env("FABRIC_LAKEHOUSE_NAME", DEFAULT_LAKEHOUSE)
    folders = lakehouse_folders(ctx)
    loader = OneLakeApiLoader(
        ctx.azure(),
        folders.workspace_id,
        folders.lakehouse_id,
        pacing=Pacing(sleep=ctx.sleep),
    )
    ctx.read(
        verify_label(folders.workspace_id, folders.lakehouse_id),
        lambda: loader.verify_target(workspace_name, lakehouse),
        None,
    )
    table = ctx.default_env("FABRIC_SMOKE_TABLE", SMOKE_TABLE)
    data_catalog = catalogs.check_catalog(ctx, ctx.resources.data_catalog)
    catalogs.require_owned(data_catalog)
    schema = f"{ctx.resources.data_catalog}.{SMOKE_SCHEMA}"
    schema_found = (data_catalog.exists or ctx.dry_run) and _schema_exists(ctx, schema)

    parent_path = ctx.get("GENIE_PARENT_PATH")
    genie_target = f", the smoke Genie space in {parent_path}" if parent_path else ""
    files = f"the smoke files in Lakehouse {lakehouse} of workspace {workspace_name}"
    if keep_fabric_table:
        ctx.confirm(
            f"Remove {files}{genie_target} and {schema}? The Fabric table is kept."
        )
    else:
        ctx.confirm(
            f"Remove {files}{genie_target}, {schema} and "
            f"Fabric table dbo.{table}? "
            "If P2 has loaded the real table, re-run with --keep-fabric-table."
        )

    _remove_fabric_smoke(ctx, folders, loader, None if keep_fabric_table else table)

    # Databricks Genie space
    _remove_smoke_genie(ctx)

    # Databricks smoke schema
    if schema_found or ctx.dry_run:
        ctx.change(
            f"schemas delete {schema} --force",
            lambda: ctx.workspace().schemas.delete(schema, force=True),
        )

    # Local smoke parquet, written by pharma-infra fabric smoke-load
    ctx.run(["rm", "-rf", str(_smoke_work_dir())])
    logs = ctx.log_dir
    shown = logs.relative_to(REPO_DIR) if logs.is_relative_to(REPO_DIR) else logs
    ctx.log(f"Smoke cleanup finished. Logs kept in {shown}.")
    return 0


def _capacity_paused(ctx: Context) -> bool:
    """True when the Fabric capacity exists and is paused.

    False when a capacity setting is unset, when the capacity is not found,
    and in a dry run, which reads nothing. Any other failed read raises
    ``InfraError``, so ``teardown all`` stops before it deletes anything.
    """
    names = ("AZURE_SUBSCRIPTION_ID", "AZURE_RESOURCE_GROUP", "FABRIC_CAPACITY_NAME")
    if not all(ctx.get(name) for name in names):
        return False
    return capacity.state(ctx) == "Paused"


def _fabric_target(ctx: Context) -> FabricTarget | None:
    """The Fabric target to check, or None when FABRIC_WORKSPACE_ID is unset.

    Raises ``InfraConfigError`` when the id is set but FABRIC_WORKSPACE_NAME is
    not: without the name ``verify_target`` checks nothing. An unset
    FABRIC_LAKEHOUSE_ID gives a target with no Lakehouse id.
    """
    if not ctx.get("FABRIC_WORKSPACE_ID"):
        ctx.log("FABRIC_WORKSPACE_ID is not set. Skipping the Fabric target check.")
        return None
    ctx.require_env("FABRIC_WORKSPACE_NAME")
    return FabricTarget(
        workspace_id=ctx.get("FABRIC_WORKSPACE_ID"),
        lakehouse_id=ctx.get("FABRIC_LAKEHOUSE_ID") or None,
        workspace_name=ctx.get("FABRIC_WORKSPACE_NAME"),
        lakehouse_name=ctx.default_env("FABRIC_LAKEHOUSE_NAME", DEFAULT_LAKEHOUSE),
    )


def _verify_target(ctx: Context, target: FabricTarget) -> None:
    """Check the target with ``verify_target``, as ``smoke`` does.

    A mismatch raises ``TargetMismatchError``. A failed read raises the
    ``FabricApiError`` unchanged, so it stays a failed step. Without a Lakehouse
    id only the workspace is checked.
    """
    lakehouse_id = target.lakehouse_id
    if lakehouse_id is None:
        _verify_workspace(ctx, target)
        return
    loader = OneLakeApiLoader(
        ctx.azure(),
        target.workspace_id,
        lakehouse_id,
        pacing=Pacing(sleep=ctx.sleep),
    )
    if ctx.dry_run:
        ctx.log(
            f"[dry-run] Would verify target Lakehouse {target.lakehouse_name} "
            f"in workspace {target.workspace_name} before any delete."
        )
    try:
        ctx.read(
            verify_label(target.workspace_id, lakehouse_id),
            lambda: loader.verify_target(target.workspace_name, target.lakehouse_name),
            None,
        )
    except FabricApiError:
        raise  # A failed read, not a mismatch. Check first: it is a LoadError.
    except LoadError as err:
        raise TargetMismatchError(
            f"The Fabric target does not match the settings. {err}"
        ) from err


def _verify_workspace(ctx: Context, target: FabricTarget) -> None:
    """Check the workspace alone, for a setup half built without a Lakehouse.

    As in ``verify_target``, the id must match in any case and the displayName
    exactly. A mismatch raises ``TargetMismatchError``. A failed read raises
    the ``FabricApiError`` unchanged, so it stays a failed step.
    """
    ctx.log("FABRIC_LAKEHOUSE_ID is not set. Checking the Fabric workspace only.")
    if ctx.dry_run:
        ctx.log(
            f"[dry-run] Would verify target workspace {target.workspace_name} "
            "(no Lakehouse) before any delete."
        )
    items = workspace.fabric_items(ctx)
    found = ctx.read(
        f"GET {FABRIC_API}/workspaces/{target.workspace_id} # target check",
        lambda: items.get_workspace(target.workspace_id),
        None,
    )
    if found is None:  # A dry run reads nothing.
        return
    mismatch = workspace.workspace_mismatch(
        found, target.workspace_id, target.workspace_name
    )
    if mismatch is None:
        return
    key, expected, actual = mismatch
    raise TargetMismatchError(
        "The Fabric target does not match the settings. "
        "Get Fabric workspace for FABRIC_WORKSPACE_ID: "
        f"expected {key} {expected!r}, got {actual!r}"
    )


def _run_step(
    ctx: Context, name: str, step: Callable[[], object], failed: list[str]
) -> bool:
    """Run one step. A ``STEP_ERRORS`` failure is reported and returns False."""
    ctx.log("")
    ctx.log(f"=== {name}")
    try:
        step()
    except STEP_ERRORS as err:
        ctx.warn(f"Step failed: {name}: {err}")
        failed.append(name)
        return False
    return True


def _skip_step(ctx: Context, name: str, step: Skipped, skipped: list[str]) -> None:
    """Report a step that does not run. It is never a failure."""
    ctx.log("")
    ctx.log(f"=== {name}")
    line = f"Step skipped: {name}: {step.reason}"
    ctx.warn(f"{line}. {step.left}" if step.left else line)
    skipped.append(f"{name} ({step.reason})")


def _suspend_again(ctx: Context) -> None:
    """Undo the resume of this teardown. A failure warns, so the stop still shows."""
    try:
        capacity.run(ctx, "suspend")
    except STEP_ERRORS as err:
        ctx.warn(
            f"Could not suspend the Fabric capacity again: {err}. "
            "Run: pharma-infra fabric capacity suspend"
        )


def _suspend_after_failed_resume(ctx: Context) -> str:
    """Suspend a capacity that a failed resume may have started.

    Reads the state once, through ``capacity.state``, since the settings were
    checked before the resume. A capacity that is not Paused is suspended, and a
    Paused or missing one gets nothing. Returns a note for the stop message when
    the state cannot be read, and "" otherwise.
    """
    try:
        found = capacity.state(ctx)
    except STEP_ERRORS as err:
        return (
            f" The Fabric capacity state is unknown after the failed resume ({err})."
            " Run: pharma-infra fabric capacity suspend."
        )
    if found is None:
        ctx.log("The Fabric capacity was not found. Nothing to suspend.")
    elif found != "Paused":
        _suspend_again(ctx)
    return ""


def _undo_resume(ctx: Context, *, resumed: bool, attempted: bool) -> str:
    """Undo this teardown's resume before a preflight stop. Every stop calls it.

    A resume that worked is suspended with no state read. After a failed resume
    the state is read once. Returns a note for the stop message, or "".
    """
    if resumed:
        _suspend_again(ctx)
        return ""
    if attempted:
        return _suspend_after_failed_resume(ctx)
    return ""


def _undo_at_exit(ctx: Context, *, resumed: bool, attempted: bool) -> None:
    """Undo this teardown's resume, if any, when the capacity is not deleted.

    The note of an unknown state is a WARN. A failed undo is a WARN too, so an
    error that escapes the steps still reaches the caller unchanged.
    """
    try:
        note = _undo_resume(ctx, resumed=resumed, attempted=attempted)
    except Exception as err:  # noqa: BLE001 - the escaping error must win.
        ctx.warn(
            f"Could not undo the Fabric capacity resume: {err}. "
            "Run: pharma-infra fabric capacity suspend"
        )
        return
    if note:
        ctx.warn(note.strip())


def _steps(
    ctx: Context, *, delete_aura: bool
) -> Iterator[tuple[str, Callable[[], object] | Skipped]]:
    """Every delete step, in reverse dependency order.

    Without ``delete_aura`` the Aura step is skipped, so Aura is kept. The
    steps are yielded one at a time, so the capacity step is chosen after the
    workspace step has run: a workspace that step kept, by raising
    ``WorkspaceKeptError``, skips the capacity step and keeps the capacity.
    """
    kept = False

    def delete_workspace() -> object:
        nonlocal kept
        try:
            return workspace.run(ctx, "delete")
        except workspace.WorkspaceKeptError:
            kept = True  # By type, never by message. It is still a failed step.
            raise

    steps: list[tuple[str, Callable[[], object] | Skipped]] = []
    if ctx.get("FABRIC_WORKSPACE_ID") and not ctx.get("FABRIC_LAKEHOUSE_ID"):
        # Half built: smoke needs the Lakehouse id. The workspace step below
        # deletes the workspace and whatever is in it, but not the Genie space.
        # The UC catalogs step drops the smoke schema with its catalog.
        left = f"The local smoke parquet in {_smoke_work_dir()} is not removed."
        steps.append(("Smoke objects", Skipped(NO_LAKEHOUSE, left)))
        steps.append(("Smoke Genie space", lambda: _remove_smoke_genie(ctx)))
    else:
        steps.append(("Smoke objects", lambda: smoke(ctx, keep_fabric_table=False)))
    if delete_aura:
        steps.append((AURA_STEP, lambda: aura.run(ctx, "delete", Neo4jInstance.SCORED)))
    else:
        steps.append((AURA_STEP, AURA_KEPT))
    steps += [
        ("OneLake federation", lambda: federation.run(ctx, "delete")),
        ("Role principals and groups", lambda: principals.run(ctx, "delete")),
        ("Fabric role principals", lambda: fabric_principals.run(ctx, "delete")),
        ("UC catalogs", lambda: catalogs.run(ctx, "delete")),
        ("SQL warehouse", lambda: warehouse.run(ctx, "delete")),
        (WORKSPACE_STEP, delete_workspace),
    ]
    yield from steps
    if kept:
        yield CAPACITY_STEP, WORKSPACE_KEPT
    else:
        yield CAPACITY_STEP, lambda: capacity.run(ctx, "delete")


def _settings_target(child: Context) -> FabricTarget | None:
    """The Fabric target, read from the settings before anything is resumed.

    A missing FABRIC_WORKSPACE_NAME stops the teardown with nothing sent.
    """
    try:
        # Outside the step handler: InfraConfigError is a step error.
        return _fabric_target(child)
    except InfraConfigError as err:
        raise InfraConfigError(
            f"{STOPPED} FABRIC_WORKSPACE_ID is set, so the Fabric target is "
            f"checked first. {err}. Nothing was deleted."
        ) from err


def _require_owned_targets(child: Context) -> None:
    """Check who owns each UC object that the steps delete, before any step.

    It runs outside the step handler, so a refusal or a failed read stops the
    whole teardown. The error names the commands that delete the Fabric side alone.
    Each step's own delete checks its objects again.
    """
    try:
        data, semantic = catalogs.check_catalogs(child)
        objects = federation.check_objects(child)
        catalogs.require_owned(
            data, semantic, objects.credential, objects.connection, objects.catalog
        )
    except (InfraConfigError, ConfigError, EnvFileError) as err:
        raise InfraConfigError(f"{STOPPED} {err}\n{FABRIC_ALONE}") from err
    except (InfraError, DatabricksError) as err:
        raise InfraError(f"{STOPPED} {err}\n{FABRIC_ALONE}") from err


def _require_aura_id(ctx: Context, *, delete_aura: bool) -> None:
    """Stop when --delete-aura is passed without AURA_INSTANCE_ID.

    It runs first, in a dry run too, so nothing is asked, read or sent.
    """
    if delete_aura and not ctx.get("AURA_INSTANCE_ID"):
        raise InfraConfigError(
            f"{STOPPED} --delete-aura needs AURA_INSTANCE_ID. Set it in "
            f"{ctx.env_file}, or leave out --delete-aura to keep Aura. "
            "Nothing was deleted."
        )


def _confirm_everything(ctx: Context) -> None:
    """Ask for the 'delete everything' phrase, unless --yes or a dry run."""
    if not ctx.dry_run and not ctx.assume_yes:
        if not ctx.interactive():
            raise InfraError("Run from a terminal, or pass --yes.")
        answer = ctx.ask(
            "This deletes every semantic-pharma resource and its data. "
            f"Type '{CONFIRM_PHRASE}' to continue: "
        )
        if answer.strip() != CONFIRM_PHRASE:
            raise InfraError("Stopped by user.")


def _finish(ctx: Context, skipped: list[str], failed: list[str]) -> int:
    """List the skipped and failed steps. Returns 1 when any step failed."""
    ctx.log("")
    if skipped:
        ctx.warn(f"Teardown skipped: {', '.join(skipped)}")
    if failed:
        ctx.warn(f"Teardown finished with failures: {', '.join(failed)}")
        ctx.warn("Check each one by hand. A resource left running keeps billing.")
        return 1
    ctx.log(
        "Teardown finished. Check the Azure portal, the Databricks account console "
        "and the Aura console for leftovers."
    )
    return 0


def teardown_all(ctx: Context, *, delete_aura: bool = False) -> int:
    """Delete every resource. Returns 1 when any step failed.

    A skipped step is listed at the end and never counts as a failure. The
    target settings are read and the owner of each UC object is checked before
    any resume. The target is checked after it and before any delete. Aura is
    kept unless ``delete_aura`` is True, which needs AURA_INSTANCE_ID and is
    checked before anything else.

    When this teardown resumed the capacity, or tried to, and the capacity is
    not deleted by the end, the resume is undone once: after an escaping
    exception, a skipped capacity step or a failed one.

    The steps run with ``--yes``, so the one 'delete everything' question is
    the only prompt.
    """
    _require_aura_id(ctx, delete_aura=delete_aura)
    _confirm_everything(ctx)
    child = dataclasses.replace(ctx, assume_yes=True)
    failed: list[str] = []
    skipped: list[str] = []
    target = _settings_target(child)
    _require_owned_targets(child)
    attempted = _capacity_paused(child)
    resumed = False
    try:
        resumed = attempted and _run_step(
            ctx, RESUME_STEP, lambda: capacity.run(child, "resume"), failed
        )
        if target is not None:
            try:
                _run_step(
                    ctx, TARGET_STEP, lambda: _verify_target(child, target), failed
                )
            except TargetMismatchError as err:
                # Every stop after the resume undoes it, once: disarm the guard
                # first, so a failed undo is a note and the stop still wins.
                was_resumed, was_attempted = resumed, attempted
                resumed = attempted = False
                try:
                    note = _undo_resume(
                        child, resumed=was_resumed, attempted=was_attempted
                    )
                except Exception as undo_err:  # noqa: BLE001 - the stop must win.
                    note = (
                        f" Could not undo the Fabric capacity resume: {undo_err}."
                        " Run: pharma-infra fabric capacity suspend."
                    )
                raise InfraError(
                    f"{STOPPED} {err}.{note} Nothing was deleted."
                ) from err
        for name, step in _steps(child, delete_aura=delete_aura):
            if isinstance(step, Skipped):
                _skip_step(ctx, name, step, skipped)
            elif name != CAPACITY_STEP:
                _run_step(ctx, name, step, failed)
            else:
                resumed = False  # Once the delete starts, the state is unknown.
                if _run_step(ctx, name, step, failed):
                    attempted = False  # Deleted: nothing to undo.
    except BaseException:
        _undo_at_exit(child, resumed=resumed, attempted=attempted)
        raise
    _undo_at_exit(child, resumed=resumed, attempted=attempted)
    return _finish(ctx, skipped, failed)


def register(
    platforms: argparse._SubParsersAction[argparse.ArgumentParser],
    flags: argparse.ArgumentParser,
) -> None:
    group: CommandGroup = add_group(
        platforms, flags, "teardown", "remove the smoke objects or every resource"
    )
    parser = group.command(
        "smoke",
        "remove every object the smoke tests create",
        SMOKE_EPILOG,
        lambda args, ctx: smoke(ctx, args.keep_fabric_table),
    )
    parser.add_argument(
        "--keep-fabric-table",
        action="store_true",
        help="leave dbo.<FABRIC_SMOKE_TABLE> in place",
    )
    parser = group.command(
        "all",
        "delete every resource the infra commands create",
        ALL_EPILOG,
        lambda args, ctx: teardown_all(ctx, delete_aura=args.delete_aura),
    )
    parser.add_argument(
        "--delete-aura",
        action="store_true",
        help="delete the Aura instance too; it is kept by default",
    )
