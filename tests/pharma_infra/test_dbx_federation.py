"""``pharma-infra databricks federation`` over recorded ARM and Fabric responses.

The access connector replays the ARM fixtures, the workspace role calls replay
the Fabric fixtures, and the UC objects use fakes. ``verify_workspace_id(s)``
is stubbed: its own tests cover the id checks.

``create`` and ``delete`` change a UC object only when its comment carries this
deployment's marker and it points at the target in the settings. All three
objects are checked before the first change.
"""

from __future__ import annotations

import copy
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest
from databricks.sdk.errors import NotFound, PermissionDenied
from databricks.sdk.service.sql import StatementState

from pharma_infra import cli
from pharma_infra.core.context import Context, InfraError
from pharma_infra.databricks import federation
from pharma_load.azure_auth import AzureAuth
from pharma_load.fabric_api import FabricApiError
from pharma_settings import read_env_file
from pharma_settings.ownership import DEPLOYMENT_ID_VAR, deployment_id, marker

from ..azure_replay import Fixture, NoSleepReplay, StaticCredential, load_fixture
from ..pharma_load.fabric_replay import BASE, WS, body, error_fx, fx
from .conftest import Asker, ContextFactory, FakeShell

SUB = "00000000-0000-0000-0000-000000000001"
OURS = "0123456789abcdef0123456789abcdef"
ENV = {
    DEPLOYMENT_ID_VAR: OURS,
    "AZURE_SUBSCRIPTION_ID": SUB,
    "AZURE_RESOURCE_GROUP": "rg",
    "AZURE_LOCATION": "westus",
    "FABRIC_WORKSPACE_NAME": "example-ws",
    "FABRIC_WORKSPACE_ID": WS,
    "FABRIC_LAKEHOUSE_ID": "lh-guid",
    "DATABRICKS_WAREHOUSE_ID": "wh-1",
}
ARM = (
    f"/subscriptions/{SUB}/resourceGroups/rg"
    "/providers/Microsoft.Databricks/accessConnectors/pharma-onelake-connector"
)
SP = "66666666-6666-4666-8666-666666666666"
ROLES = urlsplit(f"{BASE}/workspaces/{WS}/roleAssignments").path
FIND = ("workspaces_list", "workspaces_list_page2")
DELETE = ("access_connector_delete_lro", "access_connector_delete_lro_status")


class Info(SimpleNamespace):
    def as_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class FakeObjects:
    """A UC object API: ``get`` raises NotFound for a name it does not hold."""

    kind: str
    names: set[str] = field(default_factory=set)
    calls: list[tuple[str, ...]] = field(default_factory=list)
    error: Exception | None = None
    metadata: dict[str, dict[str, Any]] = field(default_factory=dict)

    def get(self, name: str) -> Any:
        if self.error:
            raise self.error
        if name not in self.names:
            raise NotFound(f"{self.kind} {name} does not exist")
        return Info(name=name, kind=self.kind, **self.metadata.get(name, {}))

    def create(self, *, name: str, **kwargs: Any) -> Any:
        self.calls.append(("create", name))
        self.kwargs = kwargs
        self.names.add(name)
        return Info(name=name)

    def delete(self, name: str, **kwargs: Any) -> None:
        self.calls.append(("delete", name, *(f"{k}={v}" for k, v in kwargs.items())))
        self.names.discard(name)


@dataclass
class FakeStatements:
    executed: list[str] = field(default_factory=list)

    def execute_statement(self, *, statement: str, **kwargs: Any) -> Any:
        self.executed.append(statement)
        return SimpleNamespace(
            statement_id="st",
            status=SimpleNamespace(state=StatementState.SUCCEEDED),
            result=SimpleNamespace(data_array=[]),
            manifest=SimpleNamespace(total_chunk_count=1),
        )


@dataclass
class FakeWorkspace:
    storage_credentials: FakeObjects = field(
        default_factory=lambda: FakeObjects("credential")
    )
    connections: FakeObjects = field(default_factory=lambda: FakeObjects("connection"))
    catalogs: FakeObjects = field(default_factory=lambda: FakeObjects("catalog"))
    statement_execution: FakeStatements = field(default_factory=FakeStatements)

    def of(self, kind: str) -> tuple[FakeObjects, str]:
        """The API and the default object name for ``kind``."""
        return {
            "credential": (self.storage_credentials, "onelake_supply_cred"),
            "connection": (self.connections, "onelake_supply_demo"),
            "catalog": (self.catalogs, "supply_demo"),
        }[kind]

    def add_owned(self, *kinds: str) -> None:
        """Add objects of this deployment, as ``create`` makes them."""
        for kind in kinds:
            objects, name = self.of(kind)
            objects.names.add(name)
            objects.metadata[name] = copy.deepcopy(OWNED[kind])


KINDS = ("credential", "connection", "catalog")
OWNED: dict[str, dict[str, Any]] = {
    "credential": {
        "comment": f"Access connector {marker(OURS)}",
        "azure_managed_identity": SimpleNamespace(access_connector_id=ARM),
    },
    "connection": {
        "comment": marker(OURS),
        "options": {"workspace": WS, "credential": "onelake_supply_cred"},
    },
    "catalog": {
        "comment": marker(OURS),
        "connection_name": "onelake_supply_demo",
        "options": {"data_item": "lh-guid"},
    },
}


def assert_untouched(workspace: FakeWorkspace) -> None:
    for kind in KINDS:
        assert workspace.of(kind)[0].calls == []
    assert workspace.statement_execution.executed == []


@pytest.fixture
def workspace() -> FakeWorkspace:
    return FakeWorkspace()


@pytest.fixture(autouse=True)
def verified(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stub the Fabric id checks, and record each call."""
    calls: list[str] = []
    monkeypatch.setattr(
        federation, "verify_workspace_ids", lambda _: calls.append("ids")
    )
    monkeypatch.setattr(federation, "verify_workspace_id", lambda _: calls.append("id"))
    return calls


def stale(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    def check(_: Context) -> None:
        raise InfraError("FABRIC_WORKSPACE_ID is stale")

    monkeypatch.setattr(federation, name, check)


class SlowReplay(NoSleepReplay):
    """Replay that holds each request for 0.2 s before it is received.

    azure-core's LROPoller sends its first status poll from a background
    thread at once, so the poll reaches a plain replay even when the caller
    never waits for ``.result()``. Held this long, the poll is received only
    by a caller that waits.
    """

    def send(self, request: object, **kwargs: object) -> object:
        time.sleep(0.2)
        return super().send(request, **kwargs)


def over(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    *fixtures: Fixture | str,
    env: dict[str, str] = ENV,
    replay: type[NoSleepReplay] = NoSleepReplay,
    **kwargs: Any,
) -> tuple[Context, NoSleepReplay]:
    """A context whose Azure calls replay ``fixtures``: ARM, then Fabric names."""
    loaded = [
        f
        if isinstance(f, Fixture)
        else load_fixture("arm", f)
        if f.startswith("access_connector")
        else fx(f)
        for f in fixtures
    ]
    transport = replay(loaded)
    auth = AzureAuth(StaticCredential(), transport)
    return make_ctx(env, workspace=workspace, azure=auth, **kwargs), transport


def sent(transport: NoSleepReplay) -> list[str]:
    return [f"{r.method} {urlsplit(r.url).path}" for r in transport.received]


def test_create_builds_every_object(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    verified: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixtures = ("access_connector_get_404", "access_connector_create_lro", "role_add")
    ctx, transport = over(make_ctx, workspace, *fixtures)
    assert federation.run(ctx, "create") == 0
    transport.assert_all_used()
    assert verified == ["ids"]
    assert sent(transport) == [f"GET {ARM}", f"PUT {ARM}", f"POST {ROLES}"]
    assert body(transport, 1)["tags"] == {"project": "semantic-pharma"}
    assert body(transport, 2) == {
        "principal": {"id": SP, "type": "ServicePrincipal"},
        "role": "Contributor",
    }
    creds = workspace.storage_credentials
    assert creds.calls == [("create", "onelake_supply_cred")]
    assert creds.kwargs["azure_managed_identity"].access_connector_id == ARM
    assert creds.kwargs["comment"] == (
        f"Access connector for OneLake federation to SUPPLY_DEMO {marker(OURS)}"
    )
    assert workspace.statement_execution.executed == [
        "CREATE CONNECTION onelake_supply_demo TYPE onelake\n"
        f"OPTIONS (workspace '{WS}', credential 'onelake_supply_cred')\n"
        f"COMMENT 'OneLake connection for catalog federation {marker(OURS)}'",
        "CREATE FOREIGN CATALOG IF NOT EXISTS supply_demo USING CONNECTION "
        "onelake_supply_demo\n"
        f"COMMENT 'Read-only OneLake federation catalog {marker(OURS)}'\n"
        "OPTIONS (data_item 'lh-guid', item_type 'Lakehouse', "
        "create_volume_for_lakehouse_files 'false')",
    ]
    err = capsys.readouterr().err
    assert f"Connector identity principal id: {SP}" in err
    assert "Running SQL file infra/databricks/sql/federation_connection.sql" in err


def test_create_rejects_stale_fabric_ids_before_writes(
    make_ctx: ContextFactory, workspace: FakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale(monkeypatch, "verify_workspace_ids")
    ctx, transport = over(make_ctx, workspace)
    with pytest.raises(InfraError, match="FABRIC_WORKSPACE_ID is stale"):
        federation.run(ctx, "create")
    assert transport.received == []
    assert workspace.storage_credentials.calls == []
    assert workspace.statement_execution.executed == []


def test_the_first_create_saves_one_id_and_marks_every_object(
    make_ctx: ContextFactory, workspace: FakeWorkspace, tmp_path: Path
) -> None:
    env = {k: v for k, v in ENV.items() if k != DEPLOYMENT_ID_VAR}
    fixtures = ("access_connector_get_404", "access_connector_create_lro", "role_add")
    ctx, _ = over(make_ctx, workspace, *fixtures, env=env)
    federation.run(ctx, "create")
    own_id = deployment_id(read_env_file(tmp_path / ".env"))
    assert own_id is not None
    assert marker(own_id) in workspace.storage_credentials.kwargs["comment"]
    executed = workspace.statement_execution.executed
    assert [marker(own_id) in statement for statement in executed] == [True, True]


OTHER_TARGETS: dict[str, tuple[str, dict[str, Any]]] = {
    "credential connector": (
        "credential",
        {
            "azure_managed_identity": SimpleNamespace(
                access_connector_id=ARM.replace("/rg/", "/other-rg/")
            )
        },
    ),
    "connection workspace": (
        "connection",
        {"options": {"workspace": "other", "credential": "onelake_supply_cred"}},
    ),
    "connection credential": (
        "connection",
        {"options": {"workspace": WS, "credential": "other"}},
    ),
    "catalog connection": ("catalog", {"connection_name": "other"}),
    "catalog lakehouse": ("catalog", {"options": {"data_item": "other"}}),
}
OTHER_MARKERS: dict[str, tuple[str, dict[str, Any]]] = {
    f"{kind} marker": (kind, {"comment": marker("f" * 32)}) for kind in KINDS
}
NOT_OWNED = OTHER_TARGETS | OTHER_MARKERS


@pytest.mark.parametrize("action", ["create", "delete"])
@pytest.mark.parametrize(("kind", "change"), NOT_OWNED.values(), ids=NOT_OWNED)
def test_one_object_that_is_not_ours_stops_every_change(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    action: str,
    kind: str,
    change: dict[str, Any],
) -> None:
    workspace.add_owned(*KINDS)
    objects, name = workspace.of(kind)
    objects.metadata[name].update(change)
    ctx, transport = over(make_ctx, workspace)
    with pytest.raises(InfraError, match=f"{kind} {name} does not belong"):
        federation.run(ctx, action)
    assert transport.received == []
    assert_untouched(workspace)


UNCLEAR: dict[str, tuple[str, dict[str, Any]]] = {
    **{f"{kind} without a marker": (kind, {"comment": None}) for kind in KINDS},
    **{
        f"{kind} with a cut marker": (kind, {"comment": marker(OURS)[:-1]})
        for kind in KINDS
    },
    "credential without an identity": ("credential", {"azure_managed_identity": None}),
    "connection without options": ("connection", {"options": None}),
}


@pytest.mark.parametrize("action", ["create", "delete"])
@pytest.mark.parametrize(("kind", "change"), UNCLEAR.values(), ids=UNCLEAR)
def test_one_object_with_an_unclear_owner_stops_every_change(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    action: str,
    kind: str,
    change: dict[str, Any],
) -> None:
    workspace.add_owned(*KINDS)
    objects, name = workspace.of(kind)
    objects.metadata[name].update(change)
    ctx, transport = over(make_ctx, workspace)
    with pytest.raises(InfraError, match=f"Cannot tell whether .*{kind} {name} "):
        federation.run(ctx, action)
    assert transport.received == []
    assert_untouched(workspace)


@pytest.mark.parametrize(
    "setting", [DEPLOYMENT_ID_VAR, "FABRIC_WORKSPACE_ID", "FABRIC_LAKEHOUSE_ID"]
)
def test_delete_cannot_tell_without_a_setting_that_the_check_needs(
    make_ctx: ContextFactory, workspace: FakeWorkspace, setting: str
) -> None:
    workspace.add_owned(*KINDS)
    env = {k: v for k, v in ENV.items() if k != setting}
    ctx, transport = over(make_ctx, workspace, env=env)
    with pytest.raises(InfraError, match=f"{setting} is not set"):
        federation.run(ctx, "delete")
    assert transport.received == []
    assert_untouched(workspace)


@pytest.mark.parametrize("kind", KINDS)
def test_a_refused_first_create_saves_no_id(
    make_ctx: ContextFactory, workspace: FakeWorkspace, tmp_path: Path, kind: str
) -> None:
    workspace.add_owned(kind)
    env = {k: v for k, v in ENV.items() if k != DEPLOYMENT_ID_VAR}
    ctx, transport = over(make_ctx, workspace, env=env)
    with pytest.raises(InfraError, match="This command changed nothing"):
        federation.run(ctx, "create")
    assert not (tmp_path / ".env").exists()
    assert transport.received == []
    assert_untouched(workspace)


@pytest.mark.parametrize("action", ["create", "delete"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_failed_read_is_not_a_missing_object(
    make_ctx: ContextFactory, workspace: FakeWorkspace, kind: str, action: str
) -> None:
    workspace.add_owned(*(k for k in KINDS if k != kind))
    workspace.of(kind)[0].error = PermissionDenied("no access")
    ctx, transport = over(make_ctx, workspace)
    with pytest.raises(PermissionDenied):
        federation.run(ctx, action)
    assert transport.received == []
    assert_untouched(workspace)


def test_create_again_skips_existing_objects(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace.add_owned("credential", "connection")
    fixtures = ("access_connector_get", "role_add_409", "roles_list")
    ctx, transport = over(make_ctx, workspace, *fixtures)
    federation.run(ctx, "create")
    # The connector exists, and its principal already has Contributor.
    assert sent(transport) == [f"GET {ARM}", f"POST {ROLES}", f"GET {ROLES}"]
    assert workspace.storage_credentials.calls == []
    executed = workspace.statement_execution.executed
    assert len(executed) == 1 and executed[0].startswith("CREATE FOREIGN CATALOG")
    err = capsys.readouterr().err
    assert "Access connector pharma-onelake-connector already exists." in err
    assert "Storage credential onelake_supply_cred already exists." in err
    assert "Connection onelake_supply_demo already exists." in err


def test_create_uses_the_names_from_the_settings(
    make_ctx: ContextFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {
        **ENV,
        "AZURE_ACCESS_CONNECTOR_NAME": "conn",
        "DATABRICKS_ONELAKE_CREDENTIAL": "cred",
        "DATABRICKS_ONELAKE_CONNECTION": "link",
    }
    federation.run(make_ctx(env, dry_run=True), "create")
    err = capsys.readouterr().err
    assert "+ PUT /subscriptions/" in err
    assert "/accessConnectors/conn\n" in err
    assert "+ workspace storage-credentials create cred " in err
    assert "CREATE CONNECTION link TYPE onelake" in err


def test_show_prints_and_reports_each_object(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace.storage_credentials.names.add("onelake_supply_cred")
    workspace.connections.names.add("onelake_supply_demo")
    workspace.catalogs.names.add("supply_demo")
    fixtures = ("access_connector_get", *FIND, "roles_list")
    ctx, transport = over(make_ctx, workspace, *fixtures)
    assert federation.run(ctx, "show") == 0
    transport.assert_all_used()
    out = capsys.readouterr().out
    shown = {"id": ARM, "principalId": SP, "location": "West US"}
    assert json.dumps(shown, indent=2) in out
    assert '"displayName":"example-loader"' in out
    assert '"name": "onelake_supply_cred"' in out
    assert '"kind": "catalog"' in out
    assert "access connector pharma-onelake-connector: present" in out
    assert "storage credential onelake_supply_cred: present" in out
    assert "connection onelake_supply_demo: present" in out
    assert "foreign catalog supply_demo: present" in out


def test_show_reports_every_missing_object_then_fails(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing connector does not hide the state of the UC objects."""
    workspace.connections.names.add("onelake_supply_demo")
    fixtures = ("access_connector_get_404", *FIND, "roles_list")
    ctx, _ = over(make_ctx, workspace, *fixtures)
    with pytest.raises(InfraError) as caught:
        federation.run(ctx, "show")
    assert str(caught.value) == (
        "Missing: access connector pharma-onelake-connector, storage credential "
        "onelake_supply_cred, foreign catalog supply_demo. "
        "Run pharma-infra databricks federation create."
    )
    out = capsys.readouterr().out
    assert "access connector pharma-onelake-connector: missing" in out
    assert "storage credential onelake_supply_cred: missing" in out
    assert "connection onelake_supply_demo: present" in out
    assert '"kind": "connection"' in out
    assert "foreign catalog supply_demo: missing" in out


def test_show_logs_a_missing_workspace_without_failing(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace.storage_credentials.names.add("onelake_supply_cred")
    workspace.connections.names.add("onelake_supply_demo")
    workspace.catalogs.names.add("supply_demo")
    env = {**ENV, "FABRIC_WORKSPACE_NAME": "gone-ws"}
    ctx, transport = over(make_ctx, workspace, "access_connector_get", *FIND, env=env)
    assert federation.run(ctx, "show") == 0
    transport.assert_all_used()
    assert "Fabric workspace gone-ws is missing." in capsys.readouterr().err


def test_show_raises_when_the_role_list_fails(
    make_ctx: ContextFactory, workspace: FakeWorkspace
) -> None:
    failed = error_fx("roles_list", 403, "InsufficientPrivileges")
    ctx, _ = over(make_ctx, workspace, "access_connector_get", *FIND, failed)
    with pytest.raises(FabricApiError, match="403"):
        federation.run(ctx, "show")


def test_show_raises_when_the_workspace_read_fails(
    make_ctx: ContextFactory, workspace: FakeWorkspace
) -> None:
    failed = error_fx("workspaces_list", 403, "InsufficientScopes")
    ctx, _ = over(make_ctx, workspace, "access_connector_get", failed)
    with pytest.raises(FabricApiError, match="403"):
        federation.run(ctx, "show")


@pytest.mark.parametrize("action", ["show", "delete"])
def test_an_arm_error_other_than_404_raises(
    make_ctx: ContextFactory,
    workspace: FakeWorkspace,
    action: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # A catalog that delete would remove, so the empty calls check is real.
    workspace.add_owned("catalog")
    data = load_fixture("arm", "access_connector_get_404").model_dump(mode="json")
    data["response"]["status"] = 403
    data["response"]["body"] = {
        "error": {"code": "AuthorizationFailed", "message": "no"}
    }
    ctx, transport = over(make_ctx, workspace, Fixture.model_validate(data))
    with pytest.raises(InfraError, match="Cannot read access connector"):
        federation.run(ctx, action)
    assert sent(transport) == [f"GET {ARM}"]
    assert "missing" not in capsys.readouterr().out
    assert workspace.catalogs.calls == []


def test_show_does_not_treat_a_refused_check_as_missing(
    make_ctx: ContextFactory, workspace: FakeWorkspace
) -> None:
    workspace.catalogs.error = PermissionDenied("no access")
    fixtures = ("access_connector_get", *FIND, "roles_list")
    ctx, _ = over(make_ctx, workspace, *fixtures)
    with pytest.raises(PermissionDenied):
        federation.run(ctx, "show")


def test_delete_rejects_a_mismatched_fabric_role_target(
    make_ctx: ContextFactory, workspace: FakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale(monkeypatch, "verify_workspace_id")
    workspace.add_owned("credential")
    ctx, transport = over(make_ctx, workspace, "access_connector_get", *FIND)
    with pytest.raises(InfraError, match="FABRIC_WORKSPACE_ID"):
        federation.run(ctx, "delete")
    assert f"DELETE {ARM}" not in sent(transport)
    assert workspace.storage_credentials.calls == []


def test_delete_removes_everything_in_order(
    make_ctx: ContextFactory, workspace: FakeWorkspace, verified: list[str]
) -> None:
    workspace.add_owned(*KINDS)
    fixtures = ("access_connector_get", *FIND, "roles_list", "role_delete", *DELETE)
    # SlowReplay holds the poll, so it is sent by now only if delete waited.
    ctx, transport = over(make_ctx, workspace, *fixtures, replay=SlowReplay)
    federation.run(ctx, "delete")
    transport.assert_all_used()
    assert verified == ["id"]
    assert workspace.catalogs.calls == [("delete", "supply_demo", "force=True")]
    assert workspace.connections.calls == [("delete", "onelake_supply_demo")]
    assert workspace.storage_credentials.calls == [
        ("delete", "onelake_supply_cred", "force=True")
    ]
    assert sent(transport)[-3:] == [
        f"DELETE {ROLES}/{SP}",
        f"DELETE {ARM}",
        f"GET {ARM}/operationStatus/00000000-0000-0000-0000-0000000000d1",
    ]


def test_delete_skips_missing_objects(
    make_ctx: ContextFactory, workspace: FakeWorkspace, verified: list[str]
) -> None:
    ctx, transport = over(make_ctx, workspace, "access_connector_get_404")
    federation.run(ctx, "delete")
    assert sent(transport) == [f"GET {ARM}"]
    assert verified == []
    assert workspace.catalogs.calls == []
    assert workspace.connections.calls == []
    assert workspace.storage_credentials.calls == []


def test_delete_keeps_the_role_when_the_workspace_is_gone(
    make_ctx: ContextFactory, workspace: FakeWorkspace
) -> None:
    env = {**ENV, "FABRIC_WORKSPACE_NAME": "gone-ws"}
    fixtures = ("access_connector_get", *FIND, *DELETE)
    ctx, transport = over(make_ctx, workspace, *fixtures, env=env)
    federation.run(ctx, "delete")
    transport.assert_all_used()
    assert not [s for s in sent(transport) if "roleAssignments" in s]


def test_delete_raises_when_the_workspace_read_fails(
    make_ctx: ContextFactory, workspace: FakeWorkspace
) -> None:
    workspace.add_owned("catalog")
    failed = error_fx("workspaces_list", 403, "InsufficientScopes")
    ctx, transport = over(make_ctx, workspace, "access_connector_get", failed)
    with pytest.raises(FabricApiError, match="403"):
        federation.run(ctx, "delete")
    assert f"DELETE {ARM}" not in sent(transport)
    assert workspace.catalogs.calls == []


def test_delete_asks_first(
    make_ctx: ContextFactory, workspace: FakeWorkspace, asker: Asker
) -> None:
    asker.answer = "no"
    with pytest.raises(InfraError, match="Stopped by user"):
        federation.run(make_ctx(ENV, workspace=workspace, assume_yes=False), "delete")
    assert "Delete foreign catalog supply_demo" in asker.prompts[0]
    assert workspace.catalogs.calls == []


def test_dry_run_builds_no_client_and_runs_nothing(
    make_ctx: ContextFactory, shell: FakeShell, capsys: pytest.CaptureFixture[str]
) -> None:
    for action in ("create", "show", "delete"):
        ctx = make_ctx({}, dry_run=True)

        def no_client(env: object) -> Any:
            raise AssertionError("a dry run built a client")

        ctx.make_account = no_client
        ctx.make_workspace = no_client
        ctx.make_azure = no_client
        assert federation.run(ctx, action) == 0
    assert shell.calls == []
    err = capsys.readouterr().err
    checks = err.count("is not checked. If it exists, a live run requires")
    assert checks == 2 * len(KINDS)
    connector = (
        "/subscriptions/<AZURE_SUBSCRIPTION_ID>/resourceGroups/<AZURE_RESOURCE_GROUP>"
        "/providers/Microsoft.Databricks/accessConnectors/pharma-onelake-connector"
    )
    assert f"+ PUT {connector}\n" in err
    assert "+ POST /v1/workspaces/<FABRIC_WORKSPACE_ID>/roleAssignments\n" in err
    assert "+ workspace storage-credentials create onelake_supply_cred" in err
    assert "CREATE CONNECTION onelake_supply_demo TYPE onelake" in err
    assert "+ GET /v1/workspaces # find <FABRIC_WORKSPACE_NAME>\n" in err
    assert "+ GET /v1/workspaces/<fabric-workspace-id>/roleAssignments\n" in err
    assert "+ workspace catalogs delete supply_demo --force" in err
    assert (
        "+ DELETE /v1/workspaces/<fabric-workspace-id>/roleAssignments/<assignment-id>"
        in err
    )
    assert f"+ DELETE {connector}\n" in err


def test_cli_parses_federation() -> None:
    args = cli.build_parser().parse_args(["databricks", "federation", "show"])
    assert (args.command, args.action) == ("federation", "show")
