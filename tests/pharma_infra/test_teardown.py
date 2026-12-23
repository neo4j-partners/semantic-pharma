"""``pharma-infra teardown smoke|all`` with replayed Azure calls and fake SDK clients.

Rules:

- ``teardown smoke`` needs FABRIC_WORKSPACE_NAME as well as the ids. Before it
  asks or removes anything, it checks the names against the ids with
  ``verify_target``: GET the workspace, then GET the Lakehouse. A different
  displayName, a Lakehouse in another workspace or a failed GET raises, and
  nothing is deleted.
- Before it asks or removes anything, ``teardown smoke`` also checks the marker
  in the data catalog's comment and reads the smoke schema. A catalog that is
  not owned, a missing or malformed marker, no PHARMA_DEPLOYMENT_ID and a failed
  read of either one raise, and nothing is deleted. A missing catalog has no
  smoke schema to delete, and the rest is removed.
- ``teardown all`` checks the owner of both UC catalogs, the storage credential,
  the connection and the foreign catalog before the capacity read, the resume
  and every step. It names each refused object. A refusal or a failed read stops
  it with nothing deleted. A dry run reads nothing and prints one line for each.
- ``teardown smoke`` needs no ``fab`` CLI. For Files/smoke, then
  Tables/dbo/<t>, then Tables/<t>, it checks the path with ``OneLake.exists``
  and deletes it with ``OneLake.delete_directory``. A deleted table is
  followed by one SQL endpoint metadata refresh. A dry run prints a label for
  each call and sends no request.
- ``_capacity_paused`` reads the capacity through ``capacity.state``: Paused
  is True, Active and 404 are False, a 403 or 500 raises ``InfraError`` so
  ``teardown all`` stops before it deletes anything, and a dry run reads
  nothing.
- ``teardown all`` goes on after a wrapped SDK error in a step.
- ``teardown all`` keeps Aura unless ``--delete-aura`` is passed. Without the
  flag the "Aura instance" step is skipped with "Aura is kept. Pass
  --delete-aura to delete it.", in a run and in a dry run, with or without
  AURA_INSTANCE_ID, and listed in the summary. With the flag and an id the
  step runs ``aura delete`` once. The flag without AURA_INSTANCE_ID stops with
  exit 2 before the confirm, the capacity read and any step, in a dry run too.
- ``teardown all`` checks the Fabric target with ``verify_target`` after any
  capacity resume and before the first delete. A mismatch stops the whole
  teardown, suspends a capacity it resumed, and deletes nothing. A failed read
  (a ``FabricApiError`` such as a 404) is a per-step failure and the rest run.
  No FABRIC_WORKSPACE_ID skips the check with one line. FABRIC_WORKSPACE_ID
  without FABRIC_WORKSPACE_NAME stops before the capacity read and the resume,
  with exit 2 and no request sent. A dry run sends nothing and prints a "Would
  verify target" line before the deletes.
- A half-built setup has FABRIC_WORKSPACE_ID set and FABRIC_LAKEHOUSE_ID unset.
  ``teardown all`` logs one line, then GETs the workspace alone and needs its
  id (in any case) and its exact displayName. A mismatch stops the same way. A
  failed GET is a failed step. The smoke step is then skipped with the reason
  "FABRIC_LAKEHOUSE_ID unset", listed in the summary and never counted as a
  failure. Its warning names the local smoke parquet that is left. A "Smoke
  Genie space" step then trashes the one smoke Genie space in GENIE_PARENT_PATH
  and sends no Fabric smoke call. Any other missing setting still fails the
  smoke step. A standalone ``teardown smoke`` still needs FABRIC_LAKEHOUSE_ID
  and sends nothing without it.
- Every stop after a failed resume reads the capacity state once. It suspends
  a capacity that is not Paused, sends nothing for a Paused or missing one, and
  names "pharma-infra fabric capacity suspend" in the stop when the read fails.
  A stop with no resume tried reads no state and suspends nothing.
- When this teardown resumed the capacity, or tried to, and the capacity is not
  deleted by the end, the resume is undone exactly once: when any exception,
  KeyboardInterrupt included, escapes a step, when the capacity step is
  skipped, and when it fails or raises. Before the capacity step the undo uses
  the real resume result. Once that step has started, the state is read once,
  and only a capacity that is not Paused is suspended. A preflight mismatch
  stop undoes once and the guard adds nothing. The escaping error always
  reaches the caller: a failed undo is a WARN naming "pharma-infra fabric
  capacity suspend", and the note of an unknown state is a WARN. A capacity
  this teardown did not resume is never read again or suspended.
- The smoke work dir is under the temp folder, which the tests move to tmp_path.
- Cross-test: a ``fabric workspace create`` whose Lakehouse POST fails leaves
  FABRIC_WORKSPACE_ID alone in .env. ``teardown all`` on that .env reads the
  settings before any ARM request, checks the workspace alone after the
  capacity GET, skips the smoke step and trashes the smoke Genie space. Its
  workspace step GETs FABRIC_WORKSPACE_ID once, needs the exact displayName,
  then DELETEs that id once. It never lists the workspaces.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest
from azure.core.exceptions import ServiceResponseError
from azure.core.pipeline.transport import HttpTransport
from azure.core.rest import HttpRequest
from databricks.sdk.errors import (
    DatabricksError,
    InternalError,
    NotFound,
    PermissionDenied,
)
from databricks.sdk.service.catalog import (
    AzureManagedIdentityResponse,
    CatalogInfo,
    ConnectionInfo,
    StorageCredentialInfo,
)
from databricks.sdk.service.dashboards import GenieListSpacesResponse, GenieSpace

from pharma_infra import cli, teardown
from pharma_infra.core.context import Context, InfraConfigError, InfraError
from pharma_infra.fabric import smoke
from pharma_infra.fabric.workspace import DEFAULT_LAKEHOUSE
from pharma_load.azure_auth import AzureAuth
from pharma_load.fabric_api import FabricApiError, FabricNotFoundError
from pharma_load.report import LoadError
from pharma_settings import read_env_file
from pharma_settings.neo4j_instance import Neo4jInstance
from pharma_settings.ownership import DEPLOYMENT_ID_VAR, marker

from ..azure_replay import (
    Fixture,
    NoSleepReplay,
    StaticCredential,
    load_fixture,
)
from ..pharma_load.test_fabric_loader import _ids_in_upper_case
from .conftest import ContextFactory
from .test_fabric_smoke import BASE as FABRIC
from .test_fabric_smoke import BLOB, DFS, LH, WS, dfs, fabric, sent

OURS = "0123456789abcdef0123456789abcdef"
THEIRS = "fedcba9876543210fedcba9876543210"
ENV = {
    DEPLOYMENT_ID_VAR: OURS,
    "FABRIC_WORKSPACE_NAME": "example-ws",
    "FABRIC_LAKEHOUSE_NAME": "example_lh",
    "FABRIC_WORKSPACE_ID": WS,
    "FABRIC_LAKEHOUSE_ID": LH,
    "FABRIC_SMOKE_TABLE": "table_a",
    "GENIE_PARENT_PATH": "/Shared/smoke",
}
SQL_ENDPOINT = "44444444-4444-4444-8444-444444444444"
OPERATION = "55555555-5555-4555-8555-555555555555"
# teardown.smoke and the Genie cleanup as imported, before the steps fixture
# replaces them.
REAL_SMOKE = teardown.smoke
REAL_GENIE = teardown._remove_smoke_genie
REAL_WORKSPACE_RUN = teardown.workspace.run
REAL_OWNERSHIP = teardown._require_owned_targets


@pytest.fixture
def work_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """The local smoke parquet folder, with the temp folder moved to tmp_path.

    So a hardcoded /tmp path fails on every system, macOS and Linux alike.
    """
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    path = teardown._smoke_work_dir()
    assert path == tmp_path / teardown.SMOKE_WORK_DIR
    return str(path)


@dataclass
class FakeGenie:
    spaces: list[GenieSpace] = field(default_factory=list)
    trashed: list[str] = field(default_factory=list)
    listed: int = 0

    def list_spaces(self) -> GenieListSpacesResponse:
        self.listed += 1
        return GenieListSpacesResponse(spaces=self.spaces)

    def trash_space(self, space_id: str) -> None:
        self.trashed.append(space_id)


@dataclass
class FakeSchemas:
    exists: bool = True
    error: DatabricksError | None = None
    deleted: list[tuple[str, bool]] = field(default_factory=list)

    def get(self, full_name: str) -> Any:
        if self.error is not None:
            raise self.error
        if not self.exists:
            raise NotFound(f"Schema '{full_name}' does not exist.")
        return SimpleNamespace(full_name=full_name)

    def delete(self, full_name: str, *, force: bool) -> None:
        self.deleted.append((full_name, force))


@dataclass
class FakeCatalogs:
    """The catalogs by name. One named in ``errors`` cannot be read."""

    found: dict[str, CatalogInfo] = field(default_factory=dict)
    errors: dict[str, DatabricksError] = field(default_factory=dict)

    def get(self, name: str) -> CatalogInfo:
        if name in self.errors:
            raise self.errors[name]
        if name not in self.found:
            raise NotFound(f"Catalog '{name}' does not exist.")
        return self.found[name]


def _workspace(schema_exists: bool = True) -> Any:
    spaces = [
        GenieSpace(
            space_id="a",
            title="semantic-pharma P1 smoke",
            parent_path="/Workspace/Shared/smoke/",
        ),
        GenieSpace(space_id="b", title="another space"),
        GenieSpace(
            space_id="c",
            title="semantic-pharma P1 smoke",
            parent_path="/Shared/main",
        ),
        GenieSpace(space_id="unknown", title="semantic-pharma P1 smoke"),
    ]
    return SimpleNamespace(
        genie=FakeGenie(spaces=spaces),
        schemas=FakeSchemas(exists=schema_exists),
        catalogs=FakeCatalogs({"pharma_demo": CatalogInfo(comment=marker(OURS))}),
    )


DBO_TABLE = "Tables/dbo/table_a"
FLAT_TABLE = "Tables/table_a"
REFRESH = ("lakehouse_get", "refresh_202", "operation_succeeded", "refresh_result")


# The workspace and Lakehouse GETs of verify_target, which match ENV.
VERIFY_NAMES = ("workspace_get", "lakehouse_get")
VERIFY = tuple(fabric(name) for name in VERIFY_NAMES)
VERIFY_SENT = [
    ("GET", f"/v1/workspaces/{WS}"),
    ("GET", f"/v1/workspaces/{WS}/lakehouses/{LH}"),
]


def delete(path: str) -> Fixture:
    return dfs("delete", path)


def assert_removed_nothing(transport: NoSleepReplay) -> None:
    """No HEAD existence check, no DELETE and no refreshMetadata POST was sent."""
    methods = {request.method for request in transport.received}
    assert "HEAD" not in methods
    assert "DELETE" not in methods
    assert not any(
        request.method == "POST"
        and urlsplit(request.url).path.endswith("/refreshMetadata")
        for request in transport.received
    )


def with_body(name: str, **fields: object) -> Fixture:
    """The Fabric fixture ``name`` with some response body fields replaced."""
    data = fabric(name).model_dump(mode="json")
    data["response"]["body"].update(fields)
    return Fixture.model_validate(data)


def failing(name: str, status: int) -> Fixture:
    """The Fabric fixture ``name`` answered with an error ``status``."""
    data = fabric(name).model_dump(mode="json")
    data["response"]["status"] = status
    data["response"]["body"] = {"errorCode": "Denied", "message": "no"}
    return Fixture.model_validate(data)


def over(
    make_ctx: ContextFactory, fixtures: Sequence[Fixture], **kwargs: Any
) -> tuple[NoSleepReplay, Context]:
    transport = NoSleepReplay(fixtures)
    auth = AzureAuth(StaticCredential(), transport)
    return transport, make_ctx(kwargs.pop("env", ENV), azure=auth, **kwargs)


def test_teardown_smoke_removes_every_object(make_ctx, shell, capsys, work_dir) -> None:  # type: ignore[no-untyped-def]
    transport, ctx = over(
        make_ctx,
        [
            *VERIFY,
            dfs("head_found", "Files/smoke"),
            delete("Files/smoke"),
            dfs("head_found", DBO_TABLE),
            delete(DBO_TABLE),
            dfs("head_404", FLAT_TABLE),
            *[fabric(name) for name in REFRESH],
        ],
        workspace=(ws := _workspace()),
    )
    assert teardown.smoke(ctx, keep_fabric_table=False) == 0
    path = f"/{WS}/{LH}"
    assert sent(transport) == [
        *VERIFY_SENT,
        ("HEAD", f"{path}/Files/smoke"),
        ("DELETE", f"{path}/Files/smoke"),
        ("HEAD", f"{path}/{DBO_TABLE}"),
        ("DELETE", f"{path}/{DBO_TABLE}"),
        ("HEAD", f"{path}/{FLAT_TABLE}"),
        ("GET", f"/v1/workspaces/{WS}/lakehouses/{LH}"),
        ("POST", f"/v1/workspaces/{WS}/sqlEndpoints/{SQL_ENDPOINT}/refreshMetadata"),
        ("GET", f"/v1/operations/{OPERATION}"),
        ("GET", f"/v1/operations/{OPERATION}/result"),
    ]
    transport.assert_all_used()
    assert ws.genie.trashed == ["a"]
    assert ws.schemas.deleted == [("pharma_demo.p1_smoke", True)]
    assert shell.calls == [["rm", "-rf", work_dir]]
    err = capsys.readouterr().err
    assert (
        "Remove the smoke files in Lakehouse example_lh of workspace example-ws, "
        "the smoke Genie space in /Shared/smoke"
    ) in err
    assert "Smoke cleanup finished. Logs kept in" in err


def test_teardown_smoke_keeps_the_fabric_table(make_ctx, capsys) -> None:  # type: ignore[no-untyped-def]
    transport, ctx = over(
        make_ctx,
        [*VERIFY, dfs("head_found", "Files/smoke"), delete("Files/smoke")],
        workspace=_workspace(),
    )
    assert teardown.smoke(ctx, keep_fabric_table=True) == 0
    transport.assert_all_used()
    assert not any("Tables" in request.url for request in transport.received)
    assert "The Fabric table is kept." in capsys.readouterr().err


def test_teardown_smoke_skips_what_is_gone(make_ctx, shell, work_dir) -> None:  # type: ignore[no-untyped-def]
    ws = _workspace(schema_exists=False)
    ws.genie.spaces = []
    paths = ("Files/smoke", DBO_TABLE, FLAT_TABLE)
    transport, ctx = over(
        make_ctx, [*VERIFY, *(dfs("head_404", path) for path in paths)], workspace=ws
    )
    assert teardown.smoke(ctx, keep_fabric_table=False) == 0
    methods = [request.method for request in transport.received]
    assert methods == ["GET"] * 2 + ["HEAD"] * 3
    transport.assert_all_used()
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.ran("rm", "-rf", work_dir)


def test_teardown_smoke_stops_when_refused(make_ctx, shell, asker) -> None:  # type: ignore[no-untyped-def]
    asker.answer = "no"
    ws = _workspace()
    transport, ctx = over(make_ctx, VERIFY, workspace=ws, assume_yes=False)
    with pytest.raises(InfraError, match="Stopped by user"):
        teardown.smoke(ctx, keep_fabric_table=False)
    assert "--keep-fabric-table" in asker.prompts[0]
    assert sent(transport) == VERIFY_SENT
    assert shell.calls == []
    assert ws.genie.trashed == []


@pytest.mark.parametrize(
    ("comment", "own_id", "error"),
    [
        pytest.param(
            marker(THEIRS), OURS, "catalog pharma_demo does not belong", id="not-owned"
        ),
        pytest.param(None, OURS, "Cannot tell whether catalog", id="no-marker"),
        pytest.param(marker(OURS), "", "Cannot tell whether catalog", id="no-id"),
    ],
)
def test_teardown_smoke_keeps_a_catalog_that_is_not_ours(  # type: ignore[no-untyped-def]  # noqa: PLR0913, PLR0917
    make_ctx, shell, asker, comment, own_id, error
) -> None:
    ws = _workspace()
    ws.catalogs.found["pharma_demo"] = CatalogInfo(comment=comment)
    env = {**ENV, DEPLOYMENT_ID_VAR: own_id}
    transport, ctx = over(make_ctx, VERIFY, env=env, workspace=ws, assume_yes=False)
    with pytest.raises(InfraError, match=error):
        teardown.smoke(ctx, keep_fabric_table=False)
    assert asker.prompts == []
    assert sent(transport) == VERIFY_SENT
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


@pytest.mark.parametrize("what", ["catalog", "schema"])
def test_teardown_smoke_failed_read_is_not_a_missing_object(  # type: ignore[no-untyped-def]
    make_ctx, shell, what
) -> None:
    ws = _workspace()
    denied = PermissionDenied(f"no access to the {what}")
    if what == "catalog":
        ws.catalogs.errors["pharma_demo"] = denied
    else:
        ws.schemas.error = denied
    transport, ctx = over(make_ctx, VERIFY, workspace=ws)
    with pytest.raises(PermissionDenied, match=what):
        teardown.smoke(ctx, keep_fabric_table=False)
    assert sent(transport) == VERIFY_SENT
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


def test_teardown_smoke_without_a_data_catalog_removes_the_rest(  # type: ignore[no-untyped-def]
    make_ctx, shell, work_dir
) -> None:
    ws = _workspace()
    ws.catalogs.found.clear()
    ws.schemas.error = InternalError("the schema must not be read")
    env = {**ENV, DEPLOYMENT_ID_VAR: ""}
    fixtures = [*VERIFY, dfs("head_404", "Files/smoke")]
    _, ctx = over(make_ctx, fixtures, env=env, workspace=ws)
    assert teardown.smoke(ctx, keep_fabric_table=True) == 0
    assert ws.genie.trashed == ["a"]
    assert ws.schemas.deleted == []
    assert shell.ran("rm", "-rf", work_dir)


def test_teardown_smoke_does_not_trash_without_a_parent(make_ctx, capsys) -> None:  # type: ignore[no-untyped-def]
    ws = _workspace()
    env = {**ENV, "GENIE_PARENT_PATH": ""}
    _, ctx = over(
        make_ctx, [*VERIFY, dfs("head_404", "Files/smoke")], env=env, workspace=ws
    )
    assert teardown.smoke(ctx, keep_fabric_table=True) == 0
    assert ws.genie.trashed == []
    assert "set GENIE_PARENT_PATH" in capsys.readouterr().err


def test_teardown_smoke_leaves_duplicate_scoped_spaces(make_ctx, capsys) -> None:  # type: ignore[no-untyped-def]
    ws = _workspace()
    ws.genie.spaces.append(
        GenieSpace(
            space_id="duplicate",
            title="semantic-pharma P1 smoke",
            parent_path="/Shared/smoke",
        )
    )
    _, ctx = over(make_ctx, [*VERIFY, dfs("head_404", "Files/smoke")], workspace=ws)
    assert teardown.smoke(ctx, keep_fabric_table=True) == 0
    assert ws.genie.trashed == []
    assert "multiple matching Genie spaces" in capsys.readouterr().err


def test_teardown_smoke_dry_run_calls_nothing(  # type: ignore[no-untyped-def]
    make_ctx, shell, capsys, work_dir
) -> None:
    transport, ctx = over(make_ctx, [], dry_run=True)
    assert teardown.smoke(ctx, keep_fabric_table=False) == 0
    assert shell.calls == []
    assert transport.received == []
    err = capsys.readouterr().err
    verify = (
        f"+ GET {FABRIC}/workspaces/{WS}, then GET {FABRIC}/workspaces/{WS}/"
        f"lakehouses/{LH} # target check"
    )
    first_delete = f"+ DELETE {DFS}/{LH}/Files/smoke?recursive=true"
    assert verify in err
    assert first_delete in err
    ask = (
        "[dry-run] Would ask: Remove the smoke files in Lakehouse example_lh "
        "of workspace example-ws"
    )
    assert ask in err
    assert err.index(verify) < err.index(ask)
    assert err.index(verify) < err.index(first_delete)
    for line in (
        f"+ HEAD {BLOB}/{LH}/Files/smoke # existence check",
        f"+ DELETE {DFS}/{LH}/Files/smoke?recursive=true",
        f"+ HEAD {BLOB}/{LH}/{DBO_TABLE} # existence check",
        f"+ DELETE {DFS}/{LH}/{DBO_TABLE}?recursive=true",
        f"+ DELETE {DFS}/{LH}/{FLAT_TABLE}?recursive=true",
        f"+ GET {FABRIC}/workspaces/{WS}/lakehouses/{LH}, then POST {FABRIC}/"
        f"workspaces/{WS}/sqlEndpoints/<sql-endpoint-id>/refreshMetadata",
        "+ genie trash-space <space-id>",
        "+ schemas delete pharma_demo.p1_smoke --force",
        f"+ rm -rf {work_dir}",
    ):
        assert line in err


def test_teardown_smoke_needs_the_lakehouse_ids(make_ctx) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InfraError, match="FABRIC_WORKSPACE_ID"):
        teardown.smoke(make_ctx(), keep_fabric_table=False)
    env = {"FABRIC_WORKSPACE_ID": WS}
    with pytest.raises(InfraError, match="FABRIC_LAKEHOUSE_ID"):
        teardown.smoke(make_ctx(env), keep_fabric_table=False)


def test_teardown_smoke_without_a_lakehouse_id_sends_nothing(make_ctx, shell) -> None:  # type: ignore[no-untyped-def]
    env = {**ENV, "FABRIC_LAKEHOUSE_ID": ""}
    transport, ctx = over(make_ctx, [], env=env, workspace=(ws := _workspace()))
    with pytest.raises(InfraConfigError, match="FABRIC_LAKEHOUSE_ID"):
        teardown.smoke(ctx, keep_fabric_table=False)
    assert transport.received == []
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


@pytest.mark.parametrize("lakehouse", [DEFAULT_LAKEHOUSE, ""])
def test_teardown_smoke_needs_the_workspace_name(  # type: ignore[no-untyped-def]
    make_ctx, shell, lakehouse
) -> None:
    # Without it verify_target would return early for the default Lakehouse
    # name and check nothing. An empty FABRIC_LAKEHOUSE_NAME is the default.
    env = {
        "FABRIC_WORKSPACE_NAME": "",
        "FABRIC_LAKEHOUSE_NAME": lakehouse,
        "FABRIC_WORKSPACE_ID": WS,
        "FABRIC_LAKEHOUSE_ID": LH,
    }
    transport, ctx = over(make_ctx, [], env=env, workspace=(ws := _workspace()))
    with pytest.raises(InfraConfigError, match="FABRIC_WORKSPACE_NAME"):
        teardown.smoke(ctx, keep_fabric_table=False)
    assert transport.received == []
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


def test_an_empty_lakehouse_name_is_the_default_and_still_checked(make_ctx) -> None:  # type: ignore[no-untyped-def]
    env = {**ENV, "FABRIC_LAKEHOUSE_NAME": ""}
    transport, ctx = over(make_ctx, VERIFY, env=env, workspace=_workspace())
    with pytest.raises(
        LoadError, match=f"expected displayName '{DEFAULT_LAKEHOUSE}', got 'example_lh'"
    ):
        teardown.smoke(ctx, keep_fabric_table=False)
    assert ctx.get("FABRIC_LAKEHOUSE_NAME") == DEFAULT_LAKEHOUSE
    assert sent(transport) == VERIFY_SENT


# Ids with hex letters, so an upper-case id in a body differs from the setting.
HEX_WS = "aaaaaaaa-1111-4111-8111-111111111111"
HEX_LH = "bbbbbbbb-3333-4333-8333-333333333333"


def _at_hex_ids(fixture: Fixture) -> Fixture:
    text = fixture.model_dump_json().replace(WS, HEX_WS).replace(LH, HEX_LH)
    return Fixture.model_validate_json(text)


def test_teardown_smoke_matches_ids_in_any_case(make_ctx) -> None:  # type: ignore[no-untyped-def]
    # Fabric may answer with the ids in upper case. The check still passes.
    upper = [_ids_in_upper_case(name, HEX_WS, HEX_LH) for name in VERIFY_NAMES]
    files = [dfs("head_found", "Files/smoke"), delete("Files/smoke")]
    env = {**ENV, "FABRIC_WORKSPACE_ID": HEX_WS, "FABRIC_LAKEHOUSE_ID": HEX_LH}
    transport, ctx = over(
        make_ctx, [*upper, *map(_at_hex_ids, files)], env=env, workspace=_workspace()
    )
    assert teardown.smoke(ctx, keep_fabric_table=True) == 0
    transport.assert_all_used()
    assert sent(transport)[-1] == ("DELETE", f"/{HEX_WS}/{HEX_LH}/Files/smoke")


# The workspaceId in fabric/lakehouse_get_other_workspace.json.
OTHER_WS = "11111111-1111-4111-8111-999999999999"


@pytest.mark.parametrize(
    ("fixtures", "error"),
    [
        pytest.param(
            [with_body("workspace_get", displayName="other-ws")],
            "expected displayName 'example-ws', got 'other-ws'",
            id="workspace-name",
        ),
        pytest.param(
            [VERIFY[0], with_body("lakehouse_get", displayName="other_lh")],
            "expected displayName 'example_lh', got 'other_lh'",
            id="lakehouse-name",
        ),
        pytest.param(
            [VERIFY[0], fabric("lakehouse_get_other_workspace")],
            f"expected workspaceId '{WS}', got '{OTHER_WS}'",
            id="lakehouse-workspace",
        ),
        pytest.param(
            [failing("workspace_get", 403)],
            "Get Fabric workspace for FABRIC_WORKSPACE_ID failed: .*403",
            id="workspace-403",
        ),
        pytest.param(
            [VERIFY[0], failing("lakehouse_get", 403)],
            "Get Fabric Lakehouse for FABRIC_LAKEHOUSE_ID failed: .*403",
            id="lakehouse-403",
        ),
        pytest.param(
            [failing("workspace_get", 500)] * 4,
            "Get Fabric workspace for FABRIC_WORKSPACE_ID failed: .*500",
            id="workspace-500",
        ),
    ],
)
def test_a_wrong_target_deletes_nothing(  # type: ignore[no-untyped-def]
    make_ctx, shell, fixtures, error
) -> None:
    transport, ctx = over(make_ctx, fixtures, workspace=(ws := _workspace()))
    with pytest.raises(LoadError, match=error):
        teardown.smoke(ctx, keep_fabric_table=False)
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert {method for method, _ in sent(transport)} == {"GET"}
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


def test_a_failed_refresh_stops_the_rest(make_ctx, shell) -> None:  # type: ignore[no-untyped-def]
    failed_refresh = (*REFRESH[:-1], "refresh_result_failure")
    transport, ctx = over(
        make_ctx,
        [
            *VERIFY,
            dfs("head_404", "Files/smoke"),
            dfs("head_found", DBO_TABLE),
            delete(DBO_TABLE),
            dfs("head_404", FLAT_TABLE),
            *[fabric(name) for name in failed_refresh],
        ],
        workspace=(ws := _workspace()),
    )
    with pytest.raises(LoadError, match="Refresh SQL endpoint metadata"):
        teardown.smoke(ctx, keep_fabric_table=False)
    transport.assert_all_used()
    assert sent(transport)[-1] == ("GET", f"/v1/operations/{OPERATION}/result")
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


@pytest.mark.parametrize(
    ("fixtures", "status"),
    [
        pytest.param([*VERIFY, dfs("head_403", "Files/smoke")], 403, id="403"),
        pytest.param([*VERIFY, *[dfs("head_500", "Files/smoke")] * 4], 500, id="500"),
    ],
)
def test_a_failed_exists_check_raises(  # type: ignore[no-untyped-def]
    make_ctx, shell, monkeypatch, fixtures, status
) -> None:
    # The storage SDK backs off through HttpTransport.sleep, not the replay's.
    monkeypatch.setattr(HttpTransport, "sleep", lambda _self, _seconds: None)
    transport, ctx = over(make_ctx, fixtures, workspace=_workspace())
    with pytest.raises(
        LoadError, match=f"OneLake exists Files/smoke failed: HTTP {status}"
    ):
        teardown.smoke(ctx, keep_fabric_table=False)
    transport.assert_all_used()
    assert shell.calls == []


def test_grep_smoke_and_teardown_use_no_fab_cli() -> None:
    for module in (teardown, smoke):
        source = Path(module.__file__ or "").read_text()
        assert '"fab"' not in source
        assert "fab_exists" not in source


def test_cli_parses_teardown_smoke() -> None:
    parser = cli.build_parser()
    args = parser.parse_args(["teardown", "smoke", "--keep-fabric-table", "-y"])
    assert (args.platform, args.command, args.keep_fabric_table, args.yes) == (
        "teardown",
        "smoke",
        True,
        True,
    )
    assert parser.parse_args(["teardown", "smoke"]).keep_fabric_table is False


# teardown all

ORDER = [
    "smoke",
    "aura delete",
    "federation delete",
    "principals delete",
    "fabric_principals delete",
    "catalogs delete",
    "warehouse delete",
    "workspace delete",
    "capacity delete",
]
CAPACITY_ENV = {
    "AZURE_SUBSCRIPTION_ID": "00000000-0000-0000-0000-000000000001",
    "AZURE_RESOURCE_GROUP": "TestRG",
    "FABRIC_CAPACITY_NAME": "pharmacap",
}


@dataclass
class Steps:
    """The delete steps that ran.

    A step named in ``fail`` raises a step error. A step named in ``escape``
    raises that exception, which the step handler does not catch.
    """

    calls: list[str] = field(default_factory=list)
    fail: set[str] = field(default_factory=set)
    escape: dict[str, BaseException] = field(default_factory=dict)
    only: dict[str, object] = field(default_factory=dict)


@pytest.fixture
def steps(monkeypatch) -> Steps:  # type: ignore[no-untyped-def]
    """Replace each delete with a recorder."""
    recorded = Steps()

    def recorder(name: str):  # type: ignore[no-untyped-def]
        def run(ctx, action: str, only=None) -> int:  # type: ignore[no-untyped-def]
            assert ctx.assume_yes
            label = f"{name} {action}"
            recorded.calls.append(label)
            recorded.only[label] = only
            if label in recorded.fail:
                raise InfraError(f"{label} broke")
            if label in recorded.escape:
                raise recorded.escape[label]
            return 0

        return run

    for module in ("aura", "federation", "principals", "fabric_principals",
                   "catalogs", "warehouse", "workspace", "capacity"):  # fmt: skip
        monkeypatch.setattr(getattr(teardown, module), "run", recorder(module))

    def fake_smoke(ctx, keep_fabric_table: bool) -> int:  # type: ignore[no-untyped-def]
        assert ctx.assume_yes and not keep_fabric_table
        recorded.calls.append("smoke")
        return 0

    monkeypatch.setattr(teardown, "smoke", fake_smoke)

    def fake_genie(ctx) -> None:  # type: ignore[no-untyped-def]
        assert ctx.assume_yes
        recorded.calls.append("smoke genie")

    monkeypatch.setattr(teardown, "_remove_smoke_genie", fake_genie)
    # The ownership tests below put the real check back.
    monkeypatch.setattr(teardown, "_require_owned_targets", lambda _child: None)
    return recorded


CONNECTOR = "pharma-onelake-connector"


def _owned_workspace() -> Any:
    """Every UC object that ``teardown all`` deletes, as ``create`` makes it."""
    ours = marker(OURS)
    group = (
        f"/subscriptions/{CAPACITY_ENV['AZURE_SUBSCRIPTION_ID']}/resourceGroups/"
        f"{CAPACITY_ENV['AZURE_RESOURCE_GROUP']}"
    )
    credential = StorageCredentialInfo(
        comment=ours,
        azure_managed_identity=AzureManagedIdentityResponse(
            f"{group}/providers/Microsoft.Databricks/accessConnectors/{CONNECTOR}"
        ),
    )
    connection = ConnectionInfo(
        comment=ours, options={"workspace": WS, "credential": "onelake_supply_cred"}
    )
    ws = _workspace()
    ws.catalogs.found |= {
        "pharma_semantic": CatalogInfo(comment=ours),
        "supply_demo": CatalogInfo(
            comment=ours,
            connection_name="onelake_supply_demo",
            options={"data_item": LH},
        ),
    }
    ws.storage_credentials = SimpleNamespace(get=lambda _name: credential)
    ws.connections = SimpleNamespace(get=lambda _name: connection)
    return ws


OWNERSHIP_ENV = {**ENV, **CAPACITY_ENV}
STOP = "^Teardown stopped before any delete. "
FABRIC_DELETES = (
    "pharma-infra fabric principals delete",
    "pharma-infra fabric workspace delete",
    "pharma-infra fabric capacity delete",
)


def _assert_names_fabric_deletes(message: str) -> None:
    """The stop tells the operator how to delete the Fabric side alone, in order."""
    places = [message.index(command) for command in FABRIC_DELETES]
    assert places == sorted(places)


def test_teardown_all_checks_the_owners_before_the_capacity(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch
) -> None:
    # Everything is ours, so the capacity is read, resumed and every step runs.
    monkeypatch.setattr(teardown, "_require_owned_targets", REAL_OWNERSHIP)
    transport, ctx = over(
        make_ctx,
        [*capacity("capacity_get_paused"), *VERIFY],
        env=OWNERSHIP_ENV,
        workspace=_owned_workspace(),
    )
    assert teardown.teardown_all(ctx) == 0
    transport.assert_all_used()
    assert steps.calls == ["capacity resume", *NO_AURA_ORDER]


@pytest.mark.parametrize(
    "name",
    ["pharma_demo", "pharma_semantic", "supply_demo", "credential", "connection"],
)
@pytest.mark.parametrize(
    ("comment", "error"),
    [
        pytest.param(marker(THEIRS), "does not belong", id="not-owned"),
        pytest.param("a hand-made object", "Cannot tell whether", id="cannot-tell"),
    ],
)
def test_teardown_all_stops_on_one_object_that_is_not_ours(  # type: ignore[no-untyped-def]  # noqa: PLR0913, PLR0917
    make_ctx, steps, monkeypatch, name, comment, error
) -> None:
    monkeypatch.setattr(teardown, "_require_owned_targets", REAL_OWNERSHIP)
    ws = _owned_workspace()
    objects = {
        **ws.catalogs.found,
        "credential": ws.storage_credentials.get(name),
        "connection": ws.connections.get(name),
    }
    objects[name].comment = comment
    transport, ctx = over(make_ctx, [], env=OWNERSHIP_ENV, workspace=ws)
    with pytest.raises(InfraError, match=f"{STOP}(.|\n)*{error}") as raised:
        teardown.teardown_all(ctx)
    _assert_names_fabric_deletes(str(raised.value))
    assert transport.received == []
    assert steps.calls == []


def test_teardown_all_names_every_object_without_an_id(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch
) -> None:
    monkeypatch.setattr(teardown, "_require_owned_targets", REAL_OWNERSHIP)
    env = {**OWNERSHIP_ENV, DEPLOYMENT_ID_VAR: ""}
    transport, ctx = over(make_ctx, [], env=env, workspace=_owned_workspace())
    with pytest.raises(InfraError, match=STOP) as raised:
        teardown.teardown_all(ctx)
    for what in (
        "catalog pharma_demo",
        "catalog pharma_semantic",
        "storage credential onelake_supply_cred",
        "connection onelake_supply_demo",
        "foreign catalog supply_demo",
    ):
        assert f"Cannot tell whether {what} belongs" in str(raised.value)
    _assert_names_fabric_deletes(str(raised.value))
    assert transport.received == []
    assert steps.calls == []


def test_teardown_all_stops_on_a_failed_ownership_read(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch
) -> None:
    monkeypatch.setattr(teardown, "_require_owned_targets", REAL_OWNERSHIP)
    ws = _owned_workspace()
    ws.catalogs.errors["supply_demo"] = PermissionDenied("no access")
    transport, ctx = over(make_ctx, [], env=OWNERSHIP_ENV, workspace=ws)
    with pytest.raises(InfraError, match=f"{STOP}no access") as raised:
        teardown.teardown_all(ctx)
    assert isinstance(raised.value.__cause__, PermissionDenied)
    _assert_names_fabric_deletes(str(raised.value))
    assert transport.received == []
    assert steps.calls == []


def test_teardown_all_with_a_malformed_id_is_a_settings_error(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch
) -> None:
    monkeypatch.setattr(teardown, "_require_owned_targets", REAL_OWNERSHIP)
    env = {**OWNERSHIP_ENV, DEPLOYMENT_ID_VAR: "not-an-id"}
    _, ctx = over(make_ctx, [], env=env, workspace=_owned_workspace())
    with pytest.raises(
        InfraConfigError, match=f"{STOP}.*{DEPLOYMENT_ID_VAR}"
    ) as raised:
        teardown.teardown_all(ctx)
    _assert_names_fabric_deletes(str(raised.value))
    assert steps.calls == []


def test_teardown_all_dry_run_says_no_owner_is_checked(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(teardown, "_require_owned_targets", REAL_OWNERSHIP)
    ctx = make_ctx(dry_run=True)
    assert teardown.teardown_all(ctx) == 0
    assert steps.calls == NO_AURA_ORDER
    err = capsys.readouterr().err
    assert err.count("[dry-run] Ownership of ") == 5
    assert err.index("[dry-run] Ownership of ") < err.index("=== Smoke objects")


AURA_KEPT = (
    "WARN: Step skipped: Aura instance: Aura is kept. "
    "Pass --delete-aura to delete it.\n"
)
AURA_KEPT_SUMMARY = "Teardown skipped: Aura instance (Aura is kept)\n"
NO_AURA_ORDER = [s for s in ORDER if s != "aura delete"]


@pytest.mark.parametrize("dry_run", [False, True], ids=["run", "dry-run"])
@pytest.mark.parametrize("aura_id", ["abc", ""], ids=["id", "no-id"])
def test_teardown_all_keeps_aura_without_the_flag(  # type: ignore[no-untyped-def]
    make_ctx, steps, capsys, dry_run, aura_id
) -> None:
    ctx = make_ctx({"AURA_INSTANCE_ID": aura_id}, dry_run=dry_run)
    assert teardown.teardown_all(ctx) == 0
    assert steps.calls == NO_AURA_ORDER
    err = capsys.readouterr().err
    assert err.count(AURA_KEPT) == 1
    assert "Would delete the Aura" not in err
    order = [
        err.index("=== Smoke objects"),
        err.index("=== Aura instance"),
        err.index(AURA_KEPT),
        err.index("=== OneLake federation"),
        err.index(AURA_KEPT_SUMMARY),
    ]
    assert order == sorted(order)


def test_teardown_all_deletes_aura_once_with_the_flag(make_ctx, steps, capsys) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx({"AURA_INSTANCE_ID": "abc"})
    assert cli.main(["teardown", "all", "--delete-aura", "--yes"], lambda **_: ctx) == 0
    assert steps.calls == ORDER
    assert steps.calls.count("aura delete") == 1
    assert steps.only["aura delete"] is Neo4jInstance.SCORED
    err = capsys.readouterr().err
    assert "=== Aura instance" in err
    assert "Aura is kept" not in err
    assert "Teardown skipped" not in err


def test_the_cli_keeps_aura_without_the_flag(make_ctx, steps, capsys) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx({"AURA_INSTANCE_ID": "abc"})
    assert cli.main(["teardown", "all", "--yes"], lambda **_: ctx) == 0
    assert steps.calls == NO_AURA_ORDER
    assert capsys.readouterr().err.count(AURA_KEPT) == 1


NO_AURA_ID_ENV = {**ENV, **CAPACITY_ENV, "AURA_INSTANCE_ID": ""}


@pytest.mark.parametrize(
    "mode",
    [
        pytest.param({}, id="yes"),
        pytest.param({"assume_yes": False}, id="confirm"),
        pytest.param({"dry_run": True}, id="dry-run"),
    ],
)
def test_the_flag_without_an_instance_id_stops_first(  # type: ignore[no-untyped-def]  # noqa: PLR0913, PLR0917
    make_ctx, steps, shell, asker, capsys, mode
) -> None:
    # A half-done teardown is worse than an early stop: nothing is asked,
    # read, resumed, checked or deleted. The CLI run reuses the same context.
    asker.answer = teardown.CONFIRM_PHRASE
    transport, ctx = over(
        make_ctx, [], env=NO_AURA_ID_ENV, workspace=(ws := _workspace()), **mode
    )
    message = (
        "Teardown stopped before any delete. --delete-aura needs AURA_INSTANCE_ID. "
        f"Set it in {ctx.env_file}, or leave out --delete-aura to keep Aura. "
        "Nothing was deleted."
    )
    with pytest.raises(InfraConfigError, match=f"^{re.escape(message)}$"):
        teardown.teardown_all(ctx, delete_aura=True)
    assert cli.main(["teardown", "all", "--delete-aura"], lambda **_: ctx) == 2
    err = capsys.readouterr().err
    assert err == f"ERROR: {message}\n"
    assert asker.prompts == []
    assert transport.received == []
    assert steps.calls == []
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


def test_teardown_all_keeps_going_after_a_failed_step(make_ctx, steps, capsys) -> None:  # type: ignore[no-untyped-def]
    steps.fail.add("federation delete")
    ctx = make_ctx({"AURA_INSTANCE_ID": "abc"})
    assert teardown.teardown_all(ctx, delete_aura=True) == 1
    assert steps.calls == ORDER
    err = capsys.readouterr().err
    assert "Step failed: OneLake federation: federation delete broke" in err
    assert "Teardown finished with failures: OneLake federation" in err


def capacity(*names: str) -> list[Fixture]:
    return [load_fixture("arm", name) for name in names]


def test_teardown_all_resumes_a_paused_capacity_first(make_ctx, steps) -> None:  # type: ignore[no-untyped-def]
    transport, ctx = over(make_ctx, capacity("capacity_get_paused"), env=CAPACITY_ENV)
    assert teardown.teardown_all(ctx) == 0
    transport.assert_all_used()
    assert steps.calls[0] == "capacity resume"
    assert steps.calls[-1] == "capacity delete"


@pytest.mark.parametrize("name", ["capacity_get", "capacity_get_404"])
def test_teardown_all_resumes_no_active_or_missing_capacity(
    make_ctx, steps, name
) -> None:  # type: ignore[no-untyped-def]
    transport, ctx = over(make_ctx, capacity(name), env=CAPACITY_ENV)
    assert teardown.teardown_all(ctx) == 0
    transport.assert_all_used()
    assert steps.calls[0] == "smoke"
    assert "capacity resume" not in steps.calls


# The undo of this teardown's resume when the capacity is not deleted.
SUSPEND = "capacity suspend"
UNDO_FAILED = (
    "WARN: Could not undo the Fabric capacity resume: suspend exploded. "
    "Run: pharma-infra fabric capacity suspend\n"
)
STATE_UNKNOWN = "WARN: The Fabric capacity state is unknown after the failed resume ("


def capacity_reads(transport: NoSleepReplay) -> int:
    """How many capacity GETs the teardown sent."""
    return sum("/capacities/" in path for _, path in sent(transport))


def test_a_full_teardown_after_a_resume_suspends_nothing(make_ctx, steps) -> None:  # type: ignore[no-untyped-def]
    # The capacity step deleted the capacity, so nothing is undone or read.
    transport, ctx = over(make_ctx, capacity("capacity_get_paused"), env=CAPACITY_ENV)
    assert teardown.teardown_all(ctx) == 0
    transport.assert_all_used()
    assert capacity_reads(transport) == 1
    assert steps.calls == ["capacity resume", *NO_AURA_ORDER]


@pytest.mark.parametrize(
    "error", [KeyboardInterrupt(), RuntimeError("boom")], ids=["interrupt", "error"]
)
@pytest.mark.parametrize(
    ("resume_fails", "reread", "reads"),
    [
        pytest.param(False, [], 1, id="resumed"),
        pytest.param(True, ["capacity_get"], 2, id="failed-resume"),
    ],
)
def test_an_escape_before_the_capacity_step_undoes_the_resume_once(  # type: ignore[no-untyped-def]  # noqa: PLR0913, PLR0917
    make_ctx, steps, error, resume_fails, reread, reads
) -> None:
    # The capacity step never runs, so it is not deleted. A resume that worked
    # is suspended with no read; after a failed resume the state is read once.
    if resume_fails:
        steps.fail.add("capacity resume")
    steps.escape["federation delete"] = error
    fixtures = capacity("capacity_get_paused", *reread)
    transport, ctx = over(make_ctx, fixtures, env=CAPACITY_ENV)
    with pytest.raises(type(error)) as raised:
        teardown.teardown_all(ctx)
    assert raised.value is error
    transport.assert_all_used()
    assert capacity_reads(transport) == reads
    assert steps.calls == ["capacity resume", "smoke", "federation delete", SUSPEND]


@pytest.mark.parametrize(
    ("env", "fixtures"),
    [
        pytest.param(CAPACITY_ENV, ["capacity_get"], id="active"),
        pytest.param({}, [], id="no-capacity-settings"),
    ],
)
def test_an_escape_without_a_resume_touches_no_capacity(  # type: ignore[no-untyped-def]
    make_ctx, steps, env, fixtures
) -> None:
    error = RuntimeError("boom")
    steps.escape["federation delete"] = error
    transport, ctx = over(make_ctx, capacity(*fixtures), env=env)
    with pytest.raises(RuntimeError) as raised:
        teardown.teardown_all(ctx)
    assert raised.value is error
    transport.assert_all_used()
    assert capacity_reads(transport) == len(fixtures)
    assert steps.calls == ["smoke", "federation delete"]


def test_a_failed_undo_never_replaces_the_error(make_ctx, steps, capsys) -> None:  # type: ignore[no-untyped-def]
    error = RuntimeError("step exploded")
    steps.escape["federation delete"] = error
    steps.escape[SUSPEND] = RuntimeError("suspend exploded")
    transport, ctx = over(make_ctx, capacity("capacity_get_paused"), env=CAPACITY_ENV)
    with pytest.raises(RuntimeError, match=r"^step exploded$") as raised:
        teardown.teardown_all(ctx)
    assert raised.value is error
    transport.assert_all_used()
    assert steps.calls[-1] == SUSPEND
    assert capsys.readouterr().err.count(UNDO_FAILED) == 1


def test_an_escape_after_a_failed_resume_warns_the_note(
    make_ctx, steps, capsys
) -> None:  # type: ignore[no-untyped-def]
    error = RuntimeError("boom")
    steps.fail.add("capacity resume")
    steps.escape["federation delete"] = error
    fixtures = capacity("capacity_get_paused", "capacity_get_403")
    transport, ctx = over(make_ctx, fixtures, env=CAPACITY_ENV)
    with pytest.raises(RuntimeError) as raised:
        teardown.teardown_all(ctx)
    assert raised.value is error
    transport.assert_all_used()
    assert SUSPEND not in steps.calls
    err = capsys.readouterr().err
    assert err.count(STATE_UNKNOWN) == 1
    assert "403" in err[err.index(STATE_UNKNOWN) :]
    assert "Run: pharma-infra fabric capacity suspend.\n" in err


@pytest.mark.parametrize(
    ("state", "after"),
    [
        pytest.param("capacity_get", [SUSPEND], id="active"),
        pytest.param("capacity_get_paused", [], id="paused"),
        pytest.param("capacity_get_404", [], id="gone"),
    ],
)
@pytest.mark.parametrize("how", ["returns-false", "raises"])
def test_a_failed_capacity_delete_undoes_the_resume_once(  # type: ignore[no-untyped-def]
    make_ctx, steps, how, state, after
) -> None:
    # Once the capacity step starts its state is unknown: one read, then a
    # suspend only for a capacity that is not Paused.
    error = RuntimeError("delete exploded")
    if how == "raises":
        steps.escape["capacity delete"] = error
    else:
        steps.fail.add("capacity delete")
    transport, ctx = over(
        make_ctx, capacity("capacity_get_paused", state), env=CAPACITY_ENV
    )
    if how == "raises":
        with pytest.raises(RuntimeError) as raised:
            teardown.teardown_all(ctx)
        assert raised.value is error
    else:
        assert teardown.teardown_all(ctx) == 1
    transport.assert_all_used()
    assert capacity_reads(transport) == 2
    assert steps.calls == ["capacity resume", *NO_AURA_ORDER, *after]


def test_a_skipped_capacity_step_undoes_the_resume(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys
) -> None:
    # This test forces the skip directly. A kept workspace is the real cause. See
    # test_a_half_created_workspace_with_another_name_is_kept.
    # The guard needs no step of its own.
    real_steps = teardown._steps

    def kept(ctx, *, delete_aura):  # type: ignore[no-untyped-def]
        listed = real_steps(ctx, delete_aura=delete_aura)
        return [
            (name, teardown.Skipped("kept by the test"))
            if name == teardown.CAPACITY_STEP
            else (name, step)
            for name, step in listed
        ]

    monkeypatch.setattr(teardown, "_steps", kept)
    transport, ctx = over(make_ctx, capacity("capacity_get_paused"), env=CAPACITY_ENV)
    assert teardown.teardown_all(ctx) == 0
    transport.assert_all_used()
    assert capacity_reads(transport) == 1
    assert steps.calls == ["capacity resume", *NO_AURA_ORDER[:-1], SUSPEND]
    assert "Fabric capacity (kept by the test)" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("names", "status"),
    [
        pytest.param(["capacity_get_403"], 403, id="403"),
        pytest.param(["capacity_get_500"] * 4, 500, id="500"),
    ],
)
def test_a_failed_capacity_read_stops_before_any_delete(  # type: ignore[no-untyped-def]
    make_ctx, steps, names, status
) -> None:
    transport, ctx = over(make_ctx, capacity(*names), env=CAPACITY_ENV)
    with pytest.raises(InfraError, match=str(status)):
        teardown.teardown_all(ctx)
    transport.assert_all_used()
    assert steps.calls == []


def test_capacity_paused_reads_nothing_in_a_dry_run(make_ctx, capsys) -> None:  # type: ignore[no-untyped-def]
    transport, ctx = over(make_ctx, [], env=CAPACITY_ENV, dry_run=True)
    assert teardown._capacity_paused(ctx) is False
    assert transport.received == []
    assert "pharmacap" in capsys.readouterr().err


def test_capacity_paused_is_false_without_the_settings(make_ctx) -> None:  # type: ignore[no-untyped-def]
    for name in CAPACITY_ENV:
        transport, ctx = over(make_ctx, [], env={**CAPACITY_ENV, name: ""})
        assert teardown._capacity_paused(ctx) is False
        assert transport.received == []


def test_teardown_all_goes_on_after_a_onelake_error(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    transport, ctx = over(
        make_ctx,
        [*VERIFY, *VERIFY, dfs("head_403", "Files/smoke")],
        workspace=_workspace(),
    )
    assert teardown.teardown_all(ctx) == 1
    transport.assert_all_used()
    assert steps.calls == [s for s in ORDER if s not in {"smoke", "aura delete"}]
    err = capsys.readouterr().err
    assert (
        "Step failed: Smoke objects: OneLake exists Files/smoke failed: HTTP 403" in err
    )


PAUSED_ENV = {**ENV, **CAPACITY_ENV, "AURA_INSTANCE_ID": "abc"}
SKIP_LINE = "FABRIC_WORKSPACE_ID is not set. Skipping the Fabric target check."
OTHER_LH = "33333333-3333-4333-8333-999999999999"


def test_the_mismatch_type_escapes_the_step_handler() -> None:
    # A failed read is a LoadError, so the per-step handler catches it; a
    # mismatch is not, so it stops the teardown.
    assert issubclass(FabricNotFoundError, FabricApiError)
    assert issubclass(FabricApiError, LoadError)
    assert issubclass(FabricApiError, teardown.STEP_ERRORS)
    assert not issubclass(teardown.TargetMismatchError, teardown.STEP_ERRORS)
    # InfraConfigError is a step error, so the settings check runs outside it.
    assert issubclass(InfraConfigError, teardown.STEP_ERRORS)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            (
                [with_body("workspace_get", displayName="other-ws")],
                "Get Fabric workspace for FABRIC_WORKSPACE_ID: "
                "expected displayName 'example-ws', got 'other-ws'",
            ),
            id="workspace-name",
        ),
        pytest.param(
            (
                [VERIFY[0], with_body("lakehouse_get", displayName="other_lh")],
                "Get Fabric Lakehouse for FABRIC_LAKEHOUSE_ID: "
                "expected displayName 'example_lh', got 'other_lh'",
            ),
            id="lakehouse-name",
        ),
        pytest.param(
            (
                [VERIFY[0], with_body("lakehouse_get", id=OTHER_LH)],
                "Get Fabric Lakehouse for FABRIC_LAKEHOUSE_ID: "
                f"expected id '{LH}', got '{OTHER_LH}'",
            ),
            id="lakehouse-id",
        ),
        pytest.param(
            (
                [VERIFY[0], fabric("lakehouse_get_other_workspace")],
                "Get Fabric Lakehouse for FABRIC_LAKEHOUSE_ID: "
                f"expected workspaceId '{WS}', got '{OTHER_WS}'",
            ),
            id="lakehouse-workspace",
        ),
    ],
)
def test_teardown_all_stops_on_a_target_mismatch(  # type: ignore[no-untyped-def]
    make_ctx, steps, shell, monkeypatch, case
) -> None:
    fixtures, error = case
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    transport, ctx = over(
        make_ctx,
        [*capacity("capacity_get_paused"), *fixtures],
        env=PAUSED_ENV,
        workspace=(ws := _workspace()),
    )
    message = (
        "Teardown stopped before any delete. The Fabric target does not match "
        f"the settings. {error}. Nothing was deleted."
    )
    with pytest.raises(InfraError, match=f"^{re.escape(message)}$") as raised:
        teardown.teardown_all(ctx)
    assert type(raised.value) is InfraError
    assert isinstance(raised.value.__cause__, teardown.TargetMismatchError)
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == ["capacity resume", "capacity suspend"]
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


def test_a_failed_undo_on_a_mismatch_keeps_the_stop(  # type: ignore[no-untyped-def]
    make_ctx, steps, shell, monkeypatch
) -> None:
    # The guard is disarmed before the undo, so the suspend is tried once and
    # its error becomes a note in the stop, which is still the error raised.
    steps.escape[SUSPEND] = RuntimeError("suspend exploded")
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    transport, ctx = over(
        make_ctx,
        [
            *capacity("capacity_get_paused"),
            with_body("workspace_get", displayName="other-ws"),
        ],
        env=PAUSED_ENV,
        workspace=(ws := _workspace()),
    )
    message = (
        "Teardown stopped before any delete. The Fabric target does not match "
        "the settings. Get Fabric workspace for FABRIC_WORKSPACE_ID: "
        "expected displayName 'example-ws', got 'other-ws'. "
        "Could not undo the Fabric capacity resume: suspend exploded. "
        "Run: pharma-infra fabric capacity suspend. Nothing was deleted."
    )
    with pytest.raises(InfraError, match=f"^{re.escape(message)}$") as raised:
        teardown.teardown_all(ctx)
    assert type(raised.value) is InfraError
    assert isinstance(raised.value.__cause__, teardown.TargetMismatchError)
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == ["capacity resume", "capacity suspend"]
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(([failing("workspace_get", 404)], FabricNotFoundError), id="404"),
        pytest.param(([failing("workspace_get", 403)], FabricApiError), id="403"),
        pytest.param(([failing("workspace_get", 500)] * 4, FabricApiError), id="500"),
    ],
)
def test_teardown_all_goes_on_after_a_failed_target_read(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys, case
) -> None:
    fixtures, kind = case
    status = int(fixtures[0].response.status)
    raised: list[BaseException] = []
    check = teardown._verify_target

    def spy(ctx, target) -> None:  # type: ignore[no-untyped-def]
        try:
            check(ctx, target)
        except BaseException as err:
            raised.append(err)
            raise

    monkeypatch.setattr(teardown, "_verify_target", spy)
    transport, ctx = over(
        make_ctx, [*capacity("capacity_get_paused"), *fixtures], env=PAUSED_ENV
    )
    assert teardown.teardown_all(ctx, delete_aura=True) == 1
    transport.assert_all_used()
    assert [type(err) for err in raised] == [kind]
    assert steps.calls == ["capacity resume", *ORDER]
    err = capsys.readouterr().err
    assert (
        "Step failed: Verify Fabric target: "
        "Get Fabric workspace for FABRIC_WORKSPACE_ID failed: "
    ) in err
    assert f"returned {status}" in err
    assert "Teardown finished with failures: Verify Fabric target" in err


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"AURA_INSTANCE_ID": "abc"}, id="neither"),
        pytest.param(
            {"AURA_INSTANCE_ID": "abc", "FABRIC_WORKSPACE_NAME": "example-ws"},
            id="name-only",
        ),
    ],
)
def test_teardown_all_skips_the_target_check_without_a_workspace_id(  # type: ignore[no-untyped-def]
    make_ctx, steps, capsys, env
) -> None:
    transport, ctx = over(make_ctx, [], env=env)
    assert teardown.teardown_all(ctx, delete_aura=True) == 0
    assert transport.received == []
    assert steps.calls == ORDER
    assert capsys.readouterr().err.count(SKIP_LINE) == 1


@pytest.mark.parametrize("missing", ["FABRIC_WORKSPACE_NAME"])
def test_teardown_all_stops_without_the_workspace_name(  # type: ignore[no-untyped-def]
    make_ctx, steps, shell, capsys, missing
) -> None:
    # The settings are read before the capacity, so nothing is resumed or sent.
    env = {**PAUSED_ENV, missing: ""}
    transport, ctx = over(make_ctx, [], env=env, workspace=(ws := _workspace()))
    message = (
        "Teardown stopped before any delete. FABRIC_WORKSPACE_ID is set, so the "
        "Fabric target is checked first. Set these variables in "
        f"{ctx.env_file} (see .env.sample): {missing}. "
        "Nothing was deleted."
    )
    with pytest.raises(InfraConfigError, match=f"^{re.escape(message)}$") as raised:
        teardown.teardown_all(ctx)
    assert type(raised.value) is InfraConfigError
    assert cli.main(["teardown", "all", "--yes"], lambda **_: ctx) == 2
    assert capsys.readouterr().err.endswith(f"ERROR: {message}\n")
    assert transport.received == []
    assert steps.calls == []
    assert ws.genie.trashed == []
    assert shell.calls == []


def test_a_failed_resume_is_a_failed_step_and_the_deletes_run(  # type: ignore[no-untyped-def]
    make_ctx, steps, capsys
) -> None:
    steps.fail.add("capacity resume")
    transport, ctx = over(
        make_ctx, [*capacity("capacity_get_paused"), *VERIFY], env=PAUSED_ENV
    )
    # No exception escapes: the failed resume is one failed step.
    assert teardown.teardown_all(ctx, delete_aura=True) == 1
    transport.assert_all_used()
    assert steps.calls == ["capacity resume", *ORDER]
    err = capsys.readouterr().err
    assert f"Step failed: {teardown.RESUME_STEP}: capacity resume broke" in err
    assert f"Teardown finished with failures: {teardown.RESUME_STEP}\n" in err


@pytest.mark.parametrize(
    ("state", "calls"),
    [
        pytest.param("capacity_get_paused", ["capacity resume"], id="paused"),
        pytest.param(
            "capacity_get", ["capacity resume", "capacity suspend"], id="active"
        ),
    ],
)
def test_a_mismatch_after_a_failed_resume_reads_the_state(  # type: ignore[no-untyped-def]
    make_ctx, steps, state, calls
) -> None:
    # Only a capacity that is not Paused is suspended.
    steps.fail.add("capacity resume")
    mismatch = with_body("workspace_get", displayName="other-ws")
    fixtures = [*capacity("capacity_get_paused"), mismatch, *capacity(state)]
    transport, ctx = over(make_ctx, fixtures, env=PAUSED_ENV)
    with pytest.raises(InfraError, match="Nothing was deleted"):
        teardown.teardown_all(ctx)
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == calls


def test_a_mismatch_after_a_failed_resume_and_no_capacity(
    make_ctx, steps, capsys
) -> None:  # type: ignore[no-untyped-def]
    # A capacity that is gone has nothing to suspend.
    steps.fail.add("capacity resume")
    mismatch = with_body("workspace_get", displayName="other-ws")
    fixtures = [
        *capacity("capacity_get_paused"),
        mismatch,
        *capacity("capacity_get_404"),
    ]
    transport, ctx = over(make_ctx, fixtures, env=PAUSED_ENV)
    with pytest.raises(InfraError, match="Nothing was deleted"):
        teardown.teardown_all(ctx)
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == ["capacity resume"]
    err = capsys.readouterr().err
    assert "The Fabric capacity was not found. Nothing to suspend.\n" in err
    assert "Could not suspend" not in err


def test_a_mismatch_after_a_failed_resume_and_state_read(make_ctx, steps) -> None:  # type: ignore[no-untyped-def]
    steps.fail.add("capacity resume")
    mismatch = with_body("workspace_get", displayName="other-ws")
    fixtures = [*capacity("capacity_get_paused"), mismatch]
    transport, ctx = over(
        make_ctx, [*fixtures, *capacity("capacity_get_403")], env=PAUSED_ENV
    )
    with pytest.raises(InfraError) as raised:
        teardown.teardown_all(ctx)
    message = str(raised.value)
    assert message.startswith("Teardown stopped before any delete. The Fabric")
    assert "The Fabric capacity state is unknown after the failed resume (" in message
    assert message.endswith(
        "Run: pharma-infra fabric capacity suspend. Nothing was deleted."
    )
    assert "403" in message
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == ["capacity resume"]


def _time_out_capacity_rereads(
    monkeypatch: pytest.MonkeyPatch, transport: NoSleepReplay
) -> None:
    """Answer every capacity GET after the first with a read timeout."""
    send = transport.send
    reads: list[str] = []

    def timed_out(request: HttpRequest, **kwargs: object) -> object:
        if "/capacities/" in request.url:
            reads.append(request.url)
            if len(reads) > 1:
                raise ServiceResponseError("Read timed out.")
        return send(request, **kwargs)

    monkeypatch.setattr(transport, "send", timed_out)


# The whole reason a capacity read that ends on capacity_get_500 gives.
CAPACITY_500 = (
    "(Cannot read Fabric capacity pharmacap: 500 InternalServerError: "
    "An internal server error occurred. Retry the request.)"
)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param((["capacity_get_500"] * 4, False, CAPACITY_500), id="500"),
        pytest.param(([], True, "Read timed out."), id="timeout"),
    ],
)
def test_a_failed_state_reread_suspends_nothing(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, case
) -> None:
    reread, timeout, reason = case
    steps.fail.add("capacity resume")
    mismatch = with_body("workspace_get", displayName="other-ws")
    fixtures = [*capacity("capacity_get_paused"), mismatch, *capacity(*reread)]
    transport, ctx = over(make_ctx, fixtures, env=PAUSED_ENV)
    if timeout:
        _time_out_capacity_rereads(monkeypatch, transport)
    with pytest.raises(InfraError) as raised:
        teardown.teardown_all(ctx)
    message = str(raised.value)
    assert "The Fabric capacity state is unknown after the failed resume (" in message
    assert reason in message
    assert message.endswith(
        "Run: pharma-infra fabric capacity suspend. Nothing was deleted."
    )
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == ["capacity resume"]


def test_a_mismatch_with_no_resume_tried_sends_nothing(  # type: ignore[no-untyped-def]
    make_ctx, steps, capsys
) -> None:
    # An Active capacity is not resumed, so the stop reads no state again.
    active = capacity("capacity_get")
    mismatch = with_body("workspace_get", displayName="other-ws")
    transport, ctx = over(make_ctx, [*active, mismatch], env=PAUSED_ENV)
    assert cli.main(["teardown", "all", "--yes"], lambda **_: ctx) == 1
    assert "Nothing was deleted." in capsys.readouterr().err
    assert sent(transport) == [
        ("GET", urlsplit(active[0].request.url).path),
        ("GET", f"/v1/workspaces/{WS}"),
    ]
    assert steps.calls == []


def test_a_failed_suspend_still_shows_the_stop(make_ctx, steps, capsys) -> None:  # type: ignore[no-untyped-def]
    steps.fail.add("capacity suspend")
    mismatch = with_body("workspace_get", displayName="other-ws")
    transport, ctx = over(
        make_ctx, [*capacity("capacity_get_paused"), mismatch], env=PAUSED_ENV
    )
    assert cli.main(["teardown", "all", "--yes"], lambda **_: ctx) == 1
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == ["capacity resume", "capacity suspend"]
    err = capsys.readouterr().err
    assert (
        "WARN: Could not suspend the Fabric capacity again: capacity suspend broke. "
        "Run: pharma-infra fabric capacity suspend\n"
    ) in err
    assert "ERROR: Teardown stopped before any delete. The Fabric target" in err
    assert err.endswith("Nothing was deleted.\n")


def test_teardown_all_dry_run_prints_the_target_check_first(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    transport, ctx = over(make_ctx, [], env={**ENV, **CAPACITY_ENV}, dry_run=True)
    assert teardown.teardown_all(ctx) == 0
    assert transport.received == []
    err = capsys.readouterr().err
    would = (
        "[dry-run] Would verify target Lakehouse example_lh in workspace "
        "example-ws before any delete."
    )
    verify = (
        f"+ GET {FABRIC}/workspaces/{WS}, then GET {FABRIC}/workspaces/{WS}/"
        f"lakehouses/{LH} # target check"
    )
    first_delete = f"+ DELETE {DFS}/{LH}/Files/smoke?recursive=true"
    assert err.count(would) == 1
    order = [
        err.index("pharmacap"),
        err.index("=== Verify Fabric target"),
        err.index(would),
        err.index(verify),
        err.index("=== Smoke objects"),
        err.index(first_delete),
    ]
    assert order == sorted(order)


# A half-built setup: the workspace exists, the Lakehouse id is unset.
HALF_BUILT_ENV = {**ENV, "FABRIC_LAKEHOUSE_ID": "", "AURA_INSTANCE_ID": "abc"}
WORKSPACE_ONLY = "FABRIC_LAKEHOUSE_ID is not set. Checking the Fabric workspace only."


def smoke_skipped(work_dir: str) -> str:
    """The skip warning, which names the local smoke parquet ``work_dir`` left."""
    return (
        "WARN: Step skipped: Smoke objects: FABRIC_LAKEHOUSE_ID unset. "
        f"The local smoke parquet in {work_dir} is not removed.\n"
    )


SKIPPED_SUMMARY = "Teardown skipped: Smoke objects (FABRIC_LAKEHOUSE_ID unset)\n"
# The Genie cleanup runs in place of smoke, then every later step.
HALF_BUILT_ORDER = ["smoke genie", *ORDER[1:]]


def test_teardown_all_checks_the_workspace_alone_without_a_lakehouse_id(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys, work_dir
) -> None:
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    transport, ctx = over(make_ctx, VERIFY[:1], env=HALF_BUILT_ENV)
    assert teardown.teardown_all(ctx, delete_aura=True) == 0
    transport.assert_all_used()
    assert sent(transport) == VERIFY_SENT[:1]
    assert_removed_nothing(transport)
    # Every later step runs, the workspace delete among them.
    assert steps.calls == HALF_BUILT_ORDER
    err = capsys.readouterr().err
    assert err.count(WORKSPACE_ONLY) == 1
    assert "Step failed" not in err
    order = [
        err.index("=== Verify Fabric target"),
        err.index(WORKSPACE_ONLY),
        err.index("=== Smoke objects"),
        err.index(smoke_skipped(work_dir)),
        err.index("=== Smoke Genie space"),
        err.index(SKIPPED_SUMMARY),
        err.index("Teardown finished. Check the Azure portal"),
    ]
    assert order == sorted(order)


def test_a_skipped_smoke_step_does_not_hide_a_failed_delete(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    steps.fail.add("workspace delete")
    transport, ctx = over(make_ctx, VERIFY[:1], env=HALF_BUILT_ENV)
    assert teardown.teardown_all(ctx, delete_aura=True) == 1
    transport.assert_all_used()
    assert steps.calls == HALF_BUILT_ORDER
    err = capsys.readouterr().err
    assert SKIPPED_SUMMARY in err
    assert "Teardown finished with failures: Fabric workspace and Lakehouse\n" in err


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            ({"displayName": "other-ws"}, "displayName 'example-ws', got 'other-ws'"),
            id="name",
        ),
        pytest.param(
            (
                {"displayName": "EXAMPLE-WS"},
                "displayName 'example-ws', got 'EXAMPLE-WS'",
            ),
            id="name-case",
        ),
        pytest.param(({"id": OTHER_WS}, f"id '{WS}', got '{OTHER_WS}'"), id="id"),
    ],
)
def test_teardown_all_stops_when_the_lone_workspace_differs(  # type: ignore[no-untyped-def]
    make_ctx, steps, shell, capsys, case
) -> None:
    # The preflight stops before any step, so smoke need not be the real one.
    fields, error = case
    transport, ctx = over(
        make_ctx,
        [*capacity("capacity_get_paused"), with_body("workspace_get", **fields)],
        env={**PAUSED_ENV, "FABRIC_LAKEHOUSE_ID": ""},
        workspace=(ws := _workspace()),
    )
    assert cli.main(["teardown", "all", "--yes"], lambda **_: ctx) == 1
    message = (
        "Teardown stopped before any delete. The Fabric target does not match "
        "the settings. Get Fabric workspace for FABRIC_WORKSPACE_ID: "
        f"expected {error}. "
        "Nothing was deleted."
    )
    assert f"ERROR: {message}\n" in capsys.readouterr().err
    transport.assert_all_used()
    assert_removed_nothing(transport)
    fabric_paths = [path for _, path in sent(transport) if path.startswith("/v1/")]
    assert fabric_paths == [f"/v1/workspaces/{WS}"]
    assert steps.calls == ["capacity resume", "capacity suspend"]
    assert ws.genie.trashed == []
    assert ws.schemas.deleted == []
    assert shell.calls == []


def test_a_half_built_teardown_trashes_the_smoke_genie_space(  # type: ignore[no-untyped-def]  # noqa: PLR0913, PLR0917
    make_ctx, steps, shell, monkeypatch, capsys, work_dir
) -> None:
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    monkeypatch.setattr(teardown, "_remove_smoke_genie", REAL_GENIE)
    transport, ctx = over(
        make_ctx, VERIFY[:1], env=HALF_BUILT_ENV, workspace=(ws := _workspace())
    )
    assert teardown.teardown_all(ctx, delete_aura=True) == 0
    transport.assert_all_used()
    # No Fabric smoke call: no Lakehouse GET, no DFS call and no refresh.
    assert sent(transport) == VERIFY_SENT[:1]
    assert_removed_nothing(transport)
    assert ws.genie.listed == 1
    assert ws.genie.trashed == ["a"]
    assert ws.schemas.deleted == []
    assert shell.calls == []
    # The workspace step still runs.
    assert steps.calls == ORDER[1:]
    err = capsys.readouterr().err
    order = [
        err.index(smoke_skipped(work_dir)),
        err.index("=== Smoke Genie space"),
        err.index("+ genie list-spaces"),
        err.index("+ genie trash-space a"),
        err.index(SKIPPED_SUMMARY),
    ]
    assert order == sorted(order)
    assert "Step failed" not in err


def test_the_lone_workspace_check_matches_ids_in_any_case(make_ctx, steps) -> None:  # type: ignore[no-untyped-def]
    upper = _ids_in_upper_case("workspace_get", HEX_WS, HEX_LH)
    env = {**HALF_BUILT_ENV, "FABRIC_WORKSPACE_ID": HEX_WS}
    transport, ctx = over(make_ctx, [upper], env=env)
    assert teardown.teardown_all(ctx, delete_aura=True) == 0
    transport.assert_all_used()
    assert steps.calls == HALF_BUILT_ORDER


@pytest.mark.parametrize(
    "fixtures",
    [
        pytest.param([failing("workspace_get", 404)], id="404"),
        pytest.param([failing("workspace_get", 403)], id="403"),
        pytest.param([failing("workspace_get", 500)] * 4, id="500"),
    ],
)
def test_a_failed_lone_workspace_read_is_a_failed_step(  # type: ignore[no-untyped-def]
    make_ctx, steps, capsys, fixtures
) -> None:
    transport, ctx = over(make_ctx, fixtures, env=HALF_BUILT_ENV)
    assert teardown.teardown_all(ctx, delete_aura=True) == 1
    transport.assert_all_used()
    assert steps.calls == HALF_BUILT_ORDER
    err = capsys.readouterr().err
    assert "Step failed: Verify Fabric target: " in err
    assert f"returned {fixtures[0].response.status}" in err
    assert "Teardown finished with failures: Verify Fabric target\n" in err


def test_teardown_all_checks_the_lakehouse_too_when_both_ids_are_set(  # type: ignore[no-untyped-def]
    make_ctx, steps, capsys
) -> None:
    transport, ctx = over(make_ctx, VERIFY, env={**ENV, "AURA_INSTANCE_ID": "abc"})
    assert teardown.teardown_all(ctx, delete_aura=True) == 0
    transport.assert_all_used()
    assert sent(transport) == VERIFY_SENT
    assert steps.calls == ORDER
    err = capsys.readouterr().err
    assert WORKSPACE_ONLY not in err
    assert "skipped" not in err


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"AURA_INSTANCE_ID": "abc"}, id="no-fabric-settings"),
        pytest.param(
            {"AURA_INSTANCE_ID": "abc", "FABRIC_LAKEHOUSE_ID": LH},
            id="no-workspace-id-or-name",
        ),
    ],
)
def test_another_missing_setting_fails_the_smoke_step(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, capsys, env
) -> None:
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    transport, ctx = over(make_ctx, [], env=env)
    assert teardown.teardown_all(ctx, delete_aura=True) == 1
    assert transport.received == []
    assert steps.calls == ORDER[1:]
    err = capsys.readouterr().err
    assert "Step failed: Smoke objects: " in err
    assert "skipped" not in err


def test_teardown_all_dry_run_names_the_lone_workspace_check(  # type: ignore[no-untyped-def]
    make_ctx, steps, capsys, work_dir
) -> None:
    env = {**HALF_BUILT_ENV, **CAPACITY_ENV}
    transport, ctx = over(make_ctx, [], env=env, dry_run=True)
    assert teardown.teardown_all(ctx) == 0
    assert transport.received == []
    err = capsys.readouterr().err
    would = (
        "[dry-run] Would verify target workspace example-ws (no Lakehouse) "
        "before any delete."
    )
    label = f"+ GET {FABRIC}/workspaces/{WS} # target check"
    assert err.count(would) == 1
    assert "lakehouses/" not in err
    order = [
        err.index("=== Verify Fabric target"),
        err.index(WORKSPACE_ONLY),
        err.index(would),
        err.index(label),
        err.index("=== Smoke objects"),
        err.index(smoke_skipped(work_dir)),
    ]
    assert order == sorted(order)


# Cross-test: a create whose Lakehouse POST fails, then teardown all on its .env.
# One set of settings for both commands, with no Fabric ids: those come from the
# .env that create writes. capacities_list names the capacity CAPACITY_ENV reads.
CROSS_ENV = {
    **{k: v for k, v in ENV.items() if not k.endswith("_ID")},
    **CAPACITY_ENV,
    "AURA_INSTANCE_ID": "abc",
}
CAP = "22222222-2222-4222-8222-222222222222"
CAPACITY = {"id": CAP, "displayName": "pharmacap"}
CAPACITY_FIELDS = {**CAPACITY, "sku": "F2", "region": "West US", "state": "Active"}
NO_PAGES = {"continuationToken": None, "continuationUri": None}
HALF_CREATE = [
    with_body("capacities_list", value=[CAPACITY_FIELDS]),
    with_body("workspaces_list", value=[], **NO_PAGES),
    fabric("workspace_create"),
    with_body("lakehouses_list", value=[]),
    failing("lakehouse_create_202", 500),
]
WORKSPACE_PATH = f"/v1/workspaces/{WS}"
HALF_CREATE_SENT = [
    ("GET", "/v1/capacities"),
    ("GET", "/v1/workspaces"),
    ("POST", "/v1/workspaces"),
    ("GET", f"{WORKSPACE_PATH}/lakehouses"),
    ("POST", f"{WORKSPACE_PATH}/lakehouses"),
]
ARM_GET = ("GET", urlsplit(capacity("capacity_get_paused")[0].request.url).path)
RENAMED = with_body("workspace_get", displayName="EXAMPLE-WS")
# What the cross-test spies on, with the teardown requests sent before each.
Events = list[tuple[str, int]]
CrossRun = Callable[[Sequence[Fixture]], tuple[int, NoSleepReplay, Any, Events]]


@pytest.fixture
def create_then_teardown(make_ctx, steps, monkeypatch, tmp_path) -> CrossRun:  # type: ignore[no-untyped-def]
    """Run the failing create, check its .env, then ``teardown all`` on it.

    The real smoke, Genie and workspace steps run, the rest are recorders.
    Returns teardown's exit code and transport, the fake Databricks workspace
    and the spied calls.
    """
    return lambda fixtures: _create_then_teardown(
        make_ctx, steps, monkeypatch, tmp_path, fixtures
    )


def _create_then_teardown(  # type: ignore[no-untyped-def]
    make_ctx, steps, monkeypatch, tmp_path, fixtures: Sequence[Fixture]
) -> tuple[int, NoSleepReplay, Any, Events]:
    created, transport = NoSleepReplay(HALF_CREATE), NoSleepReplay(fixtures)
    events: Events = []

    def spy(name: str, real: Any) -> Any:
        def record(*args: object) -> object:
            events.append((name, len(transport.received)))
            return real(*args)

        return record

    for name in ("_settings_target", "_fabric_target", "_verify_target"):
        monkeypatch.setattr(teardown, name, spy(name, getattr(teardown, name)))

    def workspace_run(ctx: Context, action: str) -> int:
        steps.calls.append(f"workspace {action}")
        return int(spy(f"workspace {action}", REAL_WORKSPACE_RUN)(ctx, action))

    monkeypatch.setattr(teardown.workspace, "run", workspace_run)
    monkeypatch.setattr(teardown, "smoke", REAL_SMOKE)
    monkeypatch.setattr(teardown, "_remove_smoke_genie", REAL_GENIE)
    ws = _workspace()

    def over_env(replay: NoSleepReplay) -> ContextFactory:
        auth = AzureAuth(StaticCredential(), replay)
        return lambda **kw: make_ctx(CROSS_ENV, azure=auth, workspace=ws, **kw)

    assert cli.main(["fabric", "workspace", "create", "--yes"], over_env(created)) == 1
    created.assert_all_used()
    assert sent(created) == HALF_CREATE_SENT
    saved = read_env_file(tmp_path / ".env")
    assert saved["FABRIC_WORKSPACE_ID"] == WS
    assert not saved.get("FABRIC_LAKEHOUSE_ID")
    assert steps.calls == ["workspace create"]
    code = cli.main(["teardown", "all", "--delete-aura", "--yes"], over_env(transport))
    return code, transport, ws, events


def test_a_failed_lakehouse_post_then_teardown_all_deletes_the_workspace_by_id(  # type: ignore[no-untyped-def]
    create_then_teardown, steps, shell, capsys, work_dir
) -> None:
    fixtures = [*capacity("capacity_get_paused"), VERIFY[0], VERIFY[0]]
    code, transport, ws, events = create_then_teardown(
        [*fixtures, fabric("workspace_delete")]
    )
    assert code == 0
    transport.assert_all_used()
    # The target check GETs the workspace, then its step GETs it once and
    # DELETEs it by id. No list, no Lakehouse call and no smoke call.
    assert sent(transport) == [
        ARM_GET,
        ("GET", WORKSPACE_PATH),
        ("GET", WORKSPACE_PATH),
        ("DELETE", WORKSPACE_PATH),
    ]
    assert events == [
        ("workspace create", 0),
        ("_settings_target", 0),
        ("_fabric_target", 0),
        ("_verify_target", 1),
        ("workspace delete", 2),
    ]
    assert steps.calls == ["workspace create", "capacity resume", *ORDER[1:]]
    assert ws.genie.trashed == ["a"]
    assert ws.schemas.deleted == []
    assert shell.calls == []
    err = capsys.readouterr().err
    assert err.count(WORKSPACE_ONLY) == 1
    assert "Step failed" not in err
    order = [
        err.index("=== Verify Fabric target"),
        err.index(smoke_skipped(work_dir)),
        err.index("=== Smoke Genie space"),
        err.index("+ genie trash-space a"),
        err.index(f"+ DELETE /v1/workspaces/{WS}"),
        err.index(SKIPPED_SUMMARY),
        err.index("Teardown finished. Check the Azure portal"),
    ]
    assert order == sorted(order)


WORKSPACE_KEPT = (
    "WARN: Step skipped: Fabric capacity: the Fabric workspace was kept. "
    "Fix FABRIC_WORKSPACE_ID or FABRIC_WORKSPACE_NAME, then rerun "
    "pharma-infra teardown all.\n"
)
KEPT_SUMMARY = (
    "Teardown skipped: Smoke objects (FABRIC_LAKEHOUSE_ID unset), "
    "Fabric capacity (the Fabric workspace was kept)\n"
)
WORKSPACE_FAILED = "Teardown finished with failures: Fabric workspace and Lakehouse\n"
# The kept workspace keeps the capacity it runs on: the capacity step is
# skipped and the resume of this teardown is undone once.
KEPT_CALLS = ["capacity resume", *ORDER[1:-1], SUSPEND]


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            ([RENAMED], ["capacity resume", "capacity suspend"], [], False),
            id="target-check",
        ),
        pytest.param(([VERIFY[0], RENAMED], KEPT_CALLS, ["a"], True), id="its-step"),
    ],
)
def test_a_half_created_workspace_with_another_name_is_kept(  # type: ignore[no-untyped-def]
    create_then_teardown, steps, capsys, work_dir, case
) -> None:
    # The names must match exactly: a case change alone keeps the workspace.
    gets, calls, trashed, kept = case
    fixtures = [*capacity("capacity_get_paused"), *gets]
    code, transport, ws, _ = create_then_teardown(fixtures)
    assert code == 1
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert sent(transport) == [ARM_GET, *[("GET", WORKSPACE_PATH)] * len(gets)]
    assert steps.calls == ["workspace create", *calls]
    assert steps.calls.count(SUSPEND) == 1
    assert ws.genie.trashed == trashed
    err = capsys.readouterr().err
    assert "expected displayName 'example-ws', got 'EXAMPLE-WS'" in err
    assert (WORKSPACE_KEPT in err, KEPT_SUMMARY in err) == (kept, kept)
    assert (WORKSPACE_FAILED in err) == kept


def test_a_workspace_step_that_fails_otherwise_still_deletes_the_capacity(  # type: ignore[no-untyped-def]
    create_then_teardown, steps, capsys, work_dir
) -> None:
    # Only a kept workspace skips the capacity step. A Fabric 500 on the
    # workspace step's GET is a failed step, and the capacity delete still runs.
    fixtures = [
        *capacity("capacity_get_paused"),
        VERIFY[0],
        *[failing("workspace_get", 500)] * 4,
    ]
    code, transport, _, _ = create_then_teardown(fixtures)
    assert code == 1
    transport.assert_all_used()
    assert_removed_nothing(transport)
    assert steps.calls == ["workspace create", "capacity resume", *ORDER[1:]]
    assert SUSPEND not in steps.calls
    err = capsys.readouterr().err
    assert "Step failed: Fabric workspace and Lakehouse: Get Fabric workspace" in err
    assert "500: Denied: no" in err
    assert "the Fabric workspace was kept" not in err
    assert WORKSPACE_FAILED in err


def test_teardown_all_needs_the_phrase(make_ctx, asker, steps) -> None:  # type: ignore[no-untyped-def]
    asker.answer = "yes"
    with pytest.raises(InfraError, match="Stopped by user"):
        teardown.teardown_all(make_ctx(assume_yes=False))
    assert "Type 'delete everything'" in asker.prompts[0]
    assert steps.calls == []


def test_teardown_all_asks_once_then_runs(make_ctx, asker, steps) -> None:  # type: ignore[no-untyped-def]
    asker.answer = "delete everything"
    assert teardown.teardown_all(make_ctx(assume_yes=False)) == 0
    assert len(asker.prompts) == 1
    assert steps.calls[0] == "smoke"


def test_teardown_all_refuses_without_a_terminal(make_ctx, steps) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InfraError, match="pass --yes"):
        teardown.teardown_all(make_ctx(assume_yes=False, interactive=False))
    assert steps.calls == []


def test_teardown_all_dry_run_asks_nothing(make_ctx, asker, steps, capsys) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx(dry_run=True, assume_yes=False)
    assert teardown.teardown_all(ctx) == 0
    assert asker.prompts == []
    assert steps.calls == NO_AURA_ORDER
    assert capsys.readouterr().err.count(AURA_KEPT) == 1


def test_cli_parses_teardown_all() -> None:
    args = cli.build_parser().parse_args(["teardown", "all", "--dry-run"])
    assert (args.platform, args.command, args.dry_run) == ("teardown", "all", True)
    assert args.delete_aura is False
    args = cli.build_parser().parse_args(["teardown", "all", "--delete-aura"])
    assert args.delete_aura is True
