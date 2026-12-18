"""``pharma-infra fabric principals`` over replayed Graph and Fabric fixtures.

Rules for the Fabric workspace roles:

- Every action finds the workspace id by FABRIC_WORKSPACE_NAME with
  ``GET /v1/workspaces``, reading every page. A failed read raises, a 404
  included.
- create looks the workspace up before any Entra call. A missing workspace
  raises and creates nothing. It then gives each service principal Viewer
  through ``assign_role``. A principal that already has Viewer is kept.
- show prints the roles, one JSON line each. A missing workspace is logged.
  A failed role list raises.
- delete removes each service principal's role through ``remove_role``
  before deleting its app. A failed role read raises and deletes nothing.
  An app with no service principal gets no role call. A missing workspace
  is logged and the apps and group are still deleted.
- No action runs az or fab, and none needs them on PATH.
"""

from __future__ import annotations

import json
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import JsonValue

from pharma_infra import cli
from pharma_infra.core.context import InfraError
from pharma_infra.fabric import principals
from pharma_load.azure_auth import AzureAuth
from pharma_load.fabric_api import FabricApiError
from pharma_settings import read_env_file, update_env
from pharma_settings.roles import Role

from ..azure_replay import (
    Fixture,
    ReplayTransport,
    StaticAsyncCredential,
    StaticCredential,
    load_fixture,
)
from ..pharma_load.fabric_replay import BASE, WS, error_fx, sent
from ..pharma_load.fabric_replay import fx as fabric_fx
from .conftest import ContextFactory, FakeShell
from .graph_replay import GraphReplay, at

GRAPH = "https://graph.microsoft.com/v1.0"
ME, TENANT, GROUP = (
    f"00000000-0000-0000-0000-0000000000{n}" for n in ("a1", "e1", "d1")
)
GROUP_FILTER = f"{GRAPH}/groups?$filter=displayName eq 'pharma-fabric-sps'"
# example-ws is the first workspace in the fabric/workspaces_list fixture.
ENV = {"FABRIC_WORKSPACE_NAME": "example-ws"}
GONE = {"FABRIC_WORKSPACE_NAME": "gone-ws"}
FIND = ("workspaces_list", "workspaces_list_page2")
WORKSPACES = [f"GET {BASE}/workspaces", f"GET {BASE}/workspaces?continuationToken="
              "LDEsMTAwMDAwLDA%3D"]  # fmt: skip
ROLES_URL = f"{BASE}/workspaces/{WS}/roleAssignments"
ROLES_LABEL = "/v1/workspaces/<workspace-id>/roleAssignments"
TENANT_KEY = "AZURE_TENANT_ID"
Run = Callable[..., int]


@dataclass(frozen=True)
class Ids:
    """One role's app, object, service principal and fake secret."""

    role: Role
    name: str
    app: str
    obj: str
    sp: str
    secret: str

    @property
    def keys(self) -> tuple[str, str]:
        prefix = f"PHARMA_FABRIC_{self.role.value}"
        return f"{prefix}_CLIENT_ID", f"{prefix}_CLIENT_SECRET"

    @property
    def expires_key(self) -> str:
        return f"PHARMA_FABRIC_{self.role.value}_SECRET_EXPIRES"

    @property
    def slot(self) -> str:
        return self.role.value.lower().replace("_", "-")


def _id(index: int, kind: str) -> str:
    return f"00000000-0000-0000-0000-{index:08x}{kind}"


ROLES = [
    Ids(role, f"pharma-sp-{role.value.lower().replace('_', '-')}",
        _id(i, "00b1"), _id(i, "00b2"), _id(i, "00c1"), f"fake-secret-{i}")
    for i, role in enumerate(Role)
]  # fmt: skip


def _fx(name: str, method: str = "", url: str = "", **body: JsonValue) -> Fixture:
    """A docs fixture, re-addressed when ``url`` is given, ``body`` merged in."""
    fixture = load_fixture("graph", name)
    if url:
        fixture = at(fixture, method, url)
    if not body:
        return fixture
    assert isinstance(fixture.response.body, dict)
    merged = {**fixture.response.body, **body}
    response = fixture.response.model_copy(update={"body": merged})
    return fixture.model_copy(update={"response": response})


def _first(name: str, **item: JsonValue) -> list[JsonValue]:
    """A one-item ``value`` from fixture ``name``, with ``item`` merged in."""
    body = load_fixture("graph", name).response.body
    assert isinstance(body, dict) and isinstance(body["value"], list)
    first = body["value"][0]
    assert isinstance(first, dict)
    return [{**first, **item}]


def _app_filter(r: Ids) -> str:
    return f"{GRAPH}/applications?$filter=displayName eq '{r.name}'"


def _sp_filter(r: Ids) -> str:
    return f"{GRAPH}/servicePrincipals?$filter=appId eq '{r.app}'"


def _none(url: str) -> Fixture:
    return at(load_fixture("graph", "applications_none"), "GET", url)


def _owners(url: str, *, mine: bool) -> Fixture:
    """An owner list with the signed-in user in it, or with only someone else."""
    return _fx("group_owners" if mine else "app_owners_page3", "GET", url)


def _member(r: Ids, *, member: bool) -> Fixture:
    url = f"{GRAPH}/directoryObjects/{r.sp}/checkMemberGroups"
    return _fx("check_member_groups", "POST", url, value=[GROUP] if member else [])


def _no_content(method: str, path: str) -> Fixture:
    return _fx("no_content", method, f"{GRAPH}{path}")


def _known_app(r: Ids) -> list[Fixture]:
    """The app and its service principal exist, and the signed-in user owns it."""
    return [
        _fx("applications_by_name", "GET", _app_filter(r),
            value=_first("applications_by_name", id=r.obj, appId=r.app)),
        _owners(f"{GRAPH}/applications/{r.obj}/owners", mine=True),
        _fx("service_principals_by_app", "GET", _sp_filter(r),
            value=_first("service_principals_by_app", id=r.sp, appId=r.app)),
    ]  # fmt: skip


def _known_group(*, mine: bool = True) -> list[Fixture]:
    return [
        load_fixture("graph", "groups_by_name"),
        _owners(f"{GRAPH}/groups/{GROUP}/owners", mine=mine),
    ]


def _start() -> list[Fixture]:
    return [load_fixture("graph", "me"), load_fixture("graph", "organization")]


def _new_tenant() -> list[Fixture]:
    """Nothing exists yet: every object is created."""
    found = [*_start(), _none(GROUP_FILTER), load_fixture("graph", "group_create"),
             _owners(f"{GRAPH}/groups/{GROUP}/owners", mine=False),
             _no_content("POST", f"/groups/{GROUP}/owners/$ref")]  # fmt: skip
    for r in ROLES:
        lookup = f"{GRAPH}/applications(appId='{r.app}')?$select=id"
        found += [
            _none(_app_filter(r)),
            _fx("application_create", id=r.obj, appId=r.app, displayName=r.name),
            _none(_sp_filter(r)),
            _fx("service_principal_create", id=r.sp, appId=r.app),
            _no_content("POST", f"/groups/{GROUP}/members/$ref"),
            _fx("application_object_id", "GET", lookup, id=r.obj),
            _fx("add_password", "POST", f"{GRAPH}/applications/{r.obj}/addPassword",
                secretText=r.secret),
        ]  # fmt: skip
    return found


@pytest.fixture
def served() -> Iterator[GraphReplay]:
    """Add fixtures to ``served.unused``; each must be requested by the end."""
    replay = GraphReplay([])
    yield replay
    replay.assert_all_used()


@dataclass
class FabricReplay:
    """Fabric fixtures for one run, and the transport that served them."""

    unused: list[Fixture] = field(default_factory=list)
    transport: ReplayTransport | None = None

    def serve(self) -> ReplayTransport:
        self.transport = ReplayTransport(self.unused)
        return self.transport

    @property
    def sent(self) -> list[str]:
        return [] if self.transport is None else sent(self.transport)


@pytest.fixture
def fabric() -> Iterator[FabricReplay]:
    """Add fixtures to ``fabric.unused``; each must be requested by the end."""
    replay = FabricReplay()
    yield replay
    if replay.unused:
        assert replay.transport is not None, "Fabric fixtures given but never served"
        replay.transport.assert_all_used()


@pytest.fixture(autouse=True)
def no_tools(shell: FakeShell) -> Iterator[None]:
    """No action runs az, fab or any other command."""
    yield
    assert shell.calls == []


@pytest.fixture
def run(make_ctx: ContextFactory, served: GraphReplay, fabric: FabricReplay) -> Run:
    """Run an action over ``served`` for Graph and ``fabric`` for Fabric."""

    def go(action: str, env: dict[str, str] = ENV, *, dry_run: bool = False) -> int:
        auth = AzureAuth(
            StaticCredential(),
            fabric.serve(),
            graph_credential=StaticAsyncCredential(),
            graph_transport=httpx.MockTransport(served),
        )
        return principals.run(make_ctx(env, dry_run=dry_run, azure=auth), action)

    return go


def _found() -> list[Fixture]:
    """Both pages of the workspace list. The first page holds example-ws."""
    return [fabric_fx(name) for name in FIND]


def _assignment(r: Ids, role: str = "Viewer") -> JsonValue:
    return {"id": r.sp, "principal": {"id": r.sp, "type": "ServicePrincipal"},
            "role": role}  # fmt: skip


def _added(r: Ids) -> Fixture:
    return fabric_fx("role_add", body=_assignment(r))


def _listed(*roles: Ids) -> Fixture:
    return fabric_fx("roles_list", body={"value": [_assignment(r) for r in roles]})


def _removed(r: Ids) -> Fixture:
    return at(fabric_fx("role_delete"), "DELETE", f"{ROLES_URL}/{r.sp}")


def _assigned() -> list[Fixture]:
    """The workspace is found, and each POST adds Viewer."""
    return [*_found(), *(_added(r) for r in ROLES)]


@pytest.fixture
def found(fabric: FabricReplay) -> None:
    """The workspace lookup that create makes before any Entra call."""
    fabric.unused += _found()


@pytest.fixture
def assigned(fabric: FabricReplay) -> None:
    """The workspace lookup, then a Viewer POST for each role."""
    fabric.unused += _assigned()


def _posted(fabric: FabricReplay) -> list[JsonValue]:
    assert fabric.transport is not None
    return [json.loads(r.body or "null") for r in fabric.transport.received
            if r.method == "POST"]  # fmt: skip


def _writes(served: GraphReplay) -> list[tuple[str, str]]:
    """Every request that changes state, as (method, path under /v1.0)."""
    return [
        (s.method, s.path.removeprefix("/v1.0"))
        for s in served.sent
        if s.method != "GET" and not s.path.endswith("/checkMemberGroups")
    ]


def _far() -> str:
    return (datetime.now(UTC).date() + timedelta(days=200)).isoformat()


def _dated(*roles: Ids) -> dict[str, str]:
    """An expiry date far from today for each role."""
    return {r.expires_key: _far() for r in roles}


def _seed(tmp_path: Path, *roles: Ids, **extra: str) -> None:
    values = {TENANT_KEY: TENANT, **extra}
    for r in roles:
        values |= dict(zip(r.keys, (r.app, r.secret), strict=True))
    update_env(values, tmp_path / ".env")


def test_create_makes_every_role(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    first = ROLES[0]
    update_env({first.keys[0]: "old-app", first.keys[1]: "old", "OTHER": "kept"},
               tmp_path / ".env")  # fmt: skip
    served.unused += _new_tenant()
    fabric.unused += _assigned()
    day = datetime.now(UTC).date() + timedelta(days=7)
    assert run("create", {**ENV, "FABRIC_PRINCIPAL_SECRET_DAYS": "7"}) == 0

    env_file = tmp_path / ".env"
    expected = {TENANT_KEY: TENANT, "OTHER": "kept"}
    for r in ROLES:
        expected |= dict(zip(r.keys, (r.app, r.secret), strict=True))
        expected[r.expires_key] = day.isoformat()
    assert read_env_file(env_file) == expected
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    per_role = [
        [("POST", "/applications"), ("POST", "/servicePrincipals"),
         ("POST", f"/groups/{GROUP}/members/$ref"),
         ("POST", f"/applications/{r.obj}/addPassword")]
        for r in ROLES
    ]  # fmt: skip
    assert _writes(served) == [
        ("POST", "/groups"),
        ("POST", f"/groups/{GROUP}/owners/$ref"),
        *(write for role in per_role for write in role),
    ]
    posts = [s for s in served.sent if s.method == "POST"]
    refs = [s.body for s in posts if s.path.endswith("/$ref")]
    assert refs == [{"@odata.id": f"{GRAPH}/directoryObjects/{i}"}
                    for i in (ME, *(r.sp for r in ROLES))]  # fmt: skip
    apps = [s.body for s in posts if s.path == "/v1.0/applications"]
    assert [b["displayName"] for b in apps if isinstance(b, dict)] == [
        r.name for r in ROLES
    ]
    sps = [s.body for s in posts if s.path == "/v1.0/servicePrincipals"]
    assert [b["appId"] for b in sps if isinstance(b, dict)] == [r.app for r in ROLES]
    secret = {"displayName": "pharma-infra", "endDateTime": f"{day}T00:00:00+00:00"}
    added = [s.body for s in posts if s.path.endswith("/addPassword")]
    assert added == [{"passwordCredential": secret}] * len(ROLES)
    assert fabric.sent == [*WORKSPACES, *[f"POST {ROLES_URL}"] * len(ROLES)]
    assert _posted(fabric) == [
        {"principal": {"id": r.sp, "type": "ServicePrincipal"}, "role": "Viewer"}
        for r in ROLES
    ]
    captured = capsys.readouterr()
    assert not any(r.secret in captured.out + captured.err for r in ROLES)


def test_create_again_keeps_the_stored_secrets_and_roles(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    _seed(tmp_path, *ROLES, **_dated(*ROLES))
    before = read_env_file(tmp_path / ".env")
    served.unused += [*_start(), *_known_group()]
    for r in ROLES:
        served.unused += [*_known_app(r), _member(r, member=True)]
    # Each POST answers 409, and the list shows Viewer already held.
    fabric.unused += [*_found(), *(fabric_fx("role_add_409") for _ in ROLES),
                      *(_listed(*ROLES) for _ in ROLES)]  # fmt: skip
    run("create")
    assert _writes(served) == []
    assert read_env_file(tmp_path / ".env") == before
    kept = [f"POST {ROLES_URL}", f"GET {ROLES_URL}"] * len(ROLES)
    assert fabric.sent == [*WORKSPACES, *kept]
    err = capsys.readouterr().err
    assert err.count("already holds a secret") == len(ROLES)
    kept = [line for line in err.splitlines() if "already has role" in line]
    assert kept == [f"Principal {r.sp} already has role Viewer." for r in ROLES]
    assert "Wrote" not in err


def _renewal(
    run: Run, served: GraphReplay, tmp_path: Path, *, stale: Ids, expires: str
) -> None:
    """Run create with every role stored. ``stale`` has the given expiry.

    The other roles' secrets expire far away. Only ``stale`` may get a new secret.
    """
    _seed(tmp_path, *ROLES, **_dated(*ROLES))
    update_env({stale.expires_key: expires}, tmp_path / ".env")
    served.unused += [*_start(), *_known_group()]
    for r in ROLES:
        served.unused += [*_known_app(r), _member(r, member=True)]
    lookup = f"{GRAPH}/applications(appId='{stale.app}')?$select=id"
    served.unused += [
        _fx("application_object_id", "GET", lookup, id=stale.obj),
        _fx("add_password", "POST", f"{GRAPH}/applications/{stale.obj}/addPassword",
            secretText="renewed-secret"),
    ]  # fmt: skip
    assert run("create") == 0


@pytest.mark.parametrize("gone", [-3, 0, "soon", "never"])
@pytest.mark.usefixtures("assigned")
def test_create_replaces_an_expired_secret(
    run: Run, served: GraphReplay, tmp_path: Path, gone: int | str
) -> None:
    """An expiry in the past, today or malformed means the stored secret is dead."""
    stale = ROLES[1]
    expires = (
        gone
        if isinstance(gone, str)
        else (datetime.now(UTC).date() + timedelta(days=gone)).isoformat()
    )
    _renewal(run, served, tmp_path, stale=stale, expires=expires)
    added = [w for w in _writes(served) if w[1].endswith("/addPassword")]
    assert added == [("POST", f"/applications/{stale.obj}/addPassword")]
    stored = read_env_file(tmp_path / ".env")
    assert stored[stale.keys[1]] == "renewed-secret"
    assert stored[stale.keys[0]] == stale.app
    new_end = datetime.now(UTC).date() + timedelta(days=30)
    assert stored[stale.expires_key] == new_end.isoformat()
    for r in ROLES:
        if r is not stale:
            assert stored[r.keys[1]] == r.secret


@pytest.mark.usefixtures("assigned")
def test_create_keeps_a_secret_that_has_not_expired(
    run: Run, served: GraphReplay, tmp_path: Path
) -> None:
    tomorrow = (datetime.now(UTC).date() + timedelta(days=1)).isoformat()
    _seed(tmp_path, *ROLES, **_dated(*ROLES))
    update_env({ROLES[1].expires_key: tomorrow}, tmp_path / ".env")
    before = read_env_file(tmp_path / ".env")
    served.unused += [*_start(), *_known_group()]
    for r in ROLES:
        served.unused += [*_known_app(r), _member(r, member=True)]
    assert run("create") == 0
    assert _writes(served) == []
    assert read_env_file(tmp_path / ".env") == before


def _undated(
    run: Run, served: GraphReplay, tmp_path: Path, days: list[int], *, renews: bool
) -> Ids:
    """Run create when the first role's stored secret has no expiry date.

    Entra lists one credential for each of ``days`` from today. The other roles
    have far dates. A new secret is served only when ``renews`` is true.
    """
    first = ROLES[0]
    today = datetime.now(UTC).date()
    _seed(tmp_path, *ROLES, **_dated(*ROLES[1:]))
    served.unused += [*_start(), *_known_group()]
    for r in ROLES:
        served.unused += [*_known_app(r), _member(r, member=True)]
    listed = f"{GRAPH}/applications(appId='{first.app}')?$select=passwordCredentials"
    credentials: list[JsonValue] = [
        {"displayName": "pharma-infra", "hint": "fak", "secretText": None,
         "endDateTime": f"{today + timedelta(days=d)}T00:00:00Z",
         "keyId": _id(i, "00f1"), "startDateTime": "2026-11-24T00:00:00Z"}
        for i, d in enumerate(days)
    ]  # fmt: skip
    served.unused.append(
        _fx("application_passwords", "GET", listed, passwordCredentials=credentials)
    )
    if renews:
        lookup = f"{GRAPH}/applications(appId='{first.app}')?$select=id"
        add = f"{GRAPH}/applications/{first.obj}/addPassword"
        served.unused += [
            _fx("application_object_id", "GET", lookup, id=first.obj),
            _fx("add_password", "POST", add, secretText="renewed-secret"),
        ]
    assert run("create") == 0
    return first


@pytest.mark.usefixtures("assigned")
def test_create_replaces_an_undated_secret_when_entra_lists_none_live(
    run: Run, served: GraphReplay, tmp_path: Path
) -> None:
    first = _undated(run, served, tmp_path, [-10, 0], renews=True)
    assert [w for w in _writes(served) if w[1].endswith("/addPassword")] == [
        ("POST", f"/applications/{first.obj}/addPassword")
    ]
    stored = read_env_file(tmp_path / ".env")
    assert stored[first.keys[1]] == "renewed-secret"
    end = datetime.now(UTC).date() + timedelta(days=30)
    assert stored[first.expires_key] == end.isoformat()


@pytest.mark.usefixtures("assigned")
def test_create_fills_the_date_of_an_undated_secret_from_entra(
    run: Run, served: GraphReplay, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = _undated(run, served, tmp_path, [-10, 40], renews=False)
    assert _writes(served) == []
    stored = read_env_file(tmp_path / ".env")
    assert stored[first.keys[1]] == first.secret
    assert (
        stored[first.expires_key]
        == (datetime.now(UTC).date() + timedelta(days=40)).isoformat()
    )
    assert "live secrets" not in capsys.readouterr().err


@pytest.mark.usefixtures("assigned")
def test_create_writes_the_earliest_live_date_and_warns(
    run: Run, served: GraphReplay, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = _undated(run, served, tmp_path, [90, 25, 60], renews=False)
    assert _writes(served) == []
    stored = read_env_file(tmp_path / ".env")
    assert (
        stored[first.expires_key]
        == (datetime.now(UTC).date() + timedelta(days=25)).isoformat()
    )
    err = capsys.readouterr().err
    assert f"{first.name} has 3 live secrets" in err
    assert first.expires_key in err
    assert first.secret not in err


def test_create_raises_on_a_missing_workspace_before_any_entra_call(
    run: Run, served: GraphReplay, fabric: FabricReplay
) -> None:
    fabric.unused += _found()
    with pytest.raises(InfraError) as raised:
        run("create", GONE)
    assert str(raised.value) == (
        "Fabric workspace gone-ws does not exist or you cannot see it. "
        "Run pharma-infra fabric workspace create, or ask a workspace admin "
        "for access."
    )
    assert fabric.sent == WORKSPACES
    assert served.sent == []


@pytest.mark.parametrize(
    ("status", "code"), [(403, "InsufficientScopes"), (404, "NotFound")]
)
def test_create_raises_when_the_workspace_read_fails(
    run: Run, served: GraphReplay, fabric: FabricReplay, status: int, code: str
) -> None:
    # A failed read, a 404 included, never reads as a missing workspace.
    fabric.unused.append(error_fx("workspaces_list", status, code))
    with pytest.raises(FabricApiError, match=str(status)):
        run("create")
    assert fabric.sent == WORKSPACES[:1]
    assert served.sent == []


def _checks(served: GraphReplay) -> list[str]:
    """The service principal ids sent to checkMemberGroups, in order."""
    return [
        s.path.split("/")[3]
        for s in served.sent
        if s.path.endswith("/checkMemberGroups")
    ]


@pytest.mark.usefixtures("assigned")
def test_create_adds_a_new_sp_to_the_group_without_checking(
    run: Run, served: GraphReplay
) -> None:
    # Graph can lag on checkMemberGroups for an object made seconds before.
    served.unused += _new_tenant()
    run("create")
    assert _checks(served) == []
    members = [w for w in _writes(served) if w[1] == f"/groups/{GROUP}/members/$ref"]
    assert len(members) == len(ROLES)


@pytest.mark.usefixtures("assigned")
def test_create_checks_membership_for_an_existing_sp(
    run: Run, served: GraphReplay, tmp_path: Path
) -> None:
    _seed(tmp_path, *ROLES, **_dated(*ROLES))
    served.unused += [*_start(), *_known_group()]
    added = _no_content("POST", f"/groups/{GROUP}/members/$ref")
    for r in ROLES:
        served.unused += [*_known_app(r), _member(r, member=False), added]
    run("create")
    assert _checks(served) == [r.sp for r in ROLES]
    assert _writes(served) == [("POST", f"/groups/{GROUP}/members/$ref")] * len(ROLES)


@pytest.mark.usefixtures("found")
def test_create_refuses_an_app_someone_else_owns(run: Run, served: GraphReplay) -> None:
    r = ROLES[0]
    theirs = _owners(f"{GRAPH}/applications/{r.obj}/owners", mine=False)
    served.unused += [*_start(), *_known_group(), _known_app(r)[0], theirs]
    with pytest.raises(InfraError) as raised:
        run("create")
    assert str(raised.value) == (
        f"Entra app {r.name} ({r.app}) exists but you do not own it. "
        "Pick another name in eval/config/principals.yaml or ask its owner."
    )
    assert _writes(served) == []


@pytest.mark.usefixtures("found")
def test_create_refuses_two_apps_with_one_name(run: Run, served: GraphReplay) -> None:
    r = ROLES[0]
    two = at(load_fixture("graph", "applications_duplicate"), "GET", _app_filter(r))
    served.unused += [*_start(), *_known_group(), two]
    with pytest.raises(InfraError) as raised:
        run("create")
    assert str(raised.value) == (
        f"GET /applications?$filter=displayName eq '{r.name}' "
        "returned 2 matches; expected at most one"
    )
    assert _writes(served) == []


@pytest.mark.usefixtures("found")
def test_a_denied_lookup_raises(run: Run, served: GraphReplay) -> None:
    served.unused += [*_start(), load_fixture("graph", "error_403")]
    with pytest.raises(InfraError) as raised:
        run("create")
    assert str(raised.value) == (
        "GET /groups?$filter=displayName eq 'pharma-fabric-sps' failed: "
        "403 Authorization_RequestDenied: "
        "Insufficient privileges to complete the operation."
    )
    assert _writes(served) == []


DENIED = (
    "403 Authorization_RequestDenied: "
    "Insufficient privileges to complete the operation."
)


@pytest.mark.usefixtures("found")
def test_a_failed_sp_lookup_raises_and_creates_nothing(
    run: Run, served: GraphReplay
) -> None:
    # A failed lookup never reads as "no service principal".
    r = ROLES[0]
    denied = at(load_fixture("graph", "error_403"), "GET", _sp_filter(r))
    served.unused += [*_start(), *_known_group(), *_known_app(r)[:2], denied]
    with pytest.raises(InfraError) as raised:
        run("create")
    assert str(raised.value) == (
        f"GET /servicePrincipals?$filter=appId eq '{r.app}' failed: {DENIED}"
    )
    assert _writes(served) == []


@pytest.mark.usefixtures("found")
def test_a_failed_member_check_raises_and_adds_nothing(
    run: Run, served: GraphReplay
) -> None:
    # A failed check never reads as "not a member".
    r = ROLES[0]
    url = f"{GRAPH}/directoryObjects/{r.sp}/checkMemberGroups"
    denied = at(load_fixture("graph", "error_403"), "POST", url)
    served.unused += [*_start(), *_known_group(), *_known_app(r), denied]
    with pytest.raises(InfraError) as raised:
        run("create")
    assert str(raised.value) == (
        f"POST /directoryObjects/{r.sp}/checkMemberGroups failed: {DENIED}"
    )
    assert _checks(served) == [r.sp]
    assert _writes(served) == []


def test_create_checks_the_secret_lifetime(run: Run) -> None:
    with pytest.raises(InfraError, match="1 to 365"):
        run("create", {**ENV, "FABRIC_PRINCIPAL_SECRET_DAYS": "400"})


def _plus_lines(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("+ ")]


def test_create_dry_run_sends_nothing(
    run: Run, served: GraphReplay, shell: FakeShell, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    assert run("create", dry_run=True) == 0
    assert (served.sent, shell.calls) == ([], [])
    assert not (tmp_path / ".env").exists()
    expected = ["+ GET /v1/workspaces # find example-ws", "+ GET /me",
                "+ GET /organization",
                "+ GET /groups?$filter=displayName eq 'pharma-fabric-sps'",
                "+ POST /groups", "+ GET /groups/<group-id>/owners"]  # fmt: skip
    for r in ROLES:
        app = f"<app-id-{r.slot}>"
        expected += [
            f"+ GET /applications?$filter=displayName eq '{r.name}'",
            "+ POST /applications",
            f"+ GET /servicePrincipals?$filter=appId eq '{app}'",
            "+ POST /servicePrincipals",
            "+ POST /groups/<group-id>/members/$ref",
            f"+ GET /applications(appId='{app}')?$select=id",
            "+ POST /applications/<app-object-id>/addPassword",
        ]
    expected += [f"+ POST {ROLES_LABEL}"] * len(ROLES)
    err = capsys.readouterr().err
    assert _plus_lines(err) == expected
    assert "[dry-run] Would write" in err


def _shown(served: GraphReplay, tmp_path: Path) -> Ids:
    """Graph for show: only the first role's app exists, with two secrets."""
    first = ROLES[0]
    _seed(tmp_path, first)
    passwords = f"{GRAPH}/applications(appId='{first.app}')?$select=passwordCredentials"
    served.unused += [load_fixture("graph", "me"), *_known_group()[:1],
                      *_known_app(first),
                      _fx("application_passwords", "GET", passwords),
                      *(_none(_app_filter(r)) for r in ROLES[1:])]  # fmt: skip
    return first


def test_show_prints_expiries_roles_and_never_a_secret(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    first = _shown(served, tmp_path)
    fabric.unused += [*_found(), _listed(first)]
    run("show")
    captured = capsys.readouterr()
    *apps, role = captured.out.splitlines()
    assert apps == [
        f"FIELD_SALES: {first.name} app {first.app} sp {first.sp} secrets expire "
        "2026-12-24T00:00:00+00:00, 2027-01-23T00:00:00+00:00 in .env: yes",
        *(f"{r.role.value}: {r.name} missing" for r in ROLES[1:]),
    ]
    printed = json.loads(role)
    assert (printed["principal"]["id"], printed["role"]) == (first.sp, "Viewer")
    assert f"Group pharma-fabric-sps: {GROUP}" in captured.err
    assert first.secret not in captured.out + captured.err
    assert fabric.sent == [*WORKSPACES, f"GET {ROLES_URL}"]


def test_show_logs_a_missing_workspace(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    _shown(served, tmp_path)
    fabric.unused += _found()
    assert run("show", GONE) == 0
    assert fabric.sent == WORKSPACES
    assert "Fabric workspace gone-ws is missing." in capsys.readouterr().err


def test_show_raises_when_the_workspace_read_fails(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path
) -> None:
    # A failed read never reads as a missing workspace.
    _shown(served, tmp_path)
    fabric.unused.append(error_fx("workspaces_list", 403, "InsufficientScopes"))
    with pytest.raises(FabricApiError, match="403"):
        run("show")
    assert fabric.sent == WORKSPACES[:1]


def test_show_raises_when_the_roles_read_fails(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path
) -> None:
    # A failed role list never reads as "no roles".
    _shown(served, tmp_path)
    denied = error_fx("roles_list", 403, "InsufficientScopes")
    fabric.unused += [*_found(), denied]
    with pytest.raises(FabricApiError, match="403"):
        run("show")
    assert fabric.sent == [*WORKSPACES, f"GET {ROLES_URL}"]


def test_delete_raises_when_a_role_read_fails(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path
) -> None:
    # Deleting the app anyway would leave its Fabric role with no principal
    # that a rerun could find, so the failed read stops the delete.
    _seed(tmp_path, *ROLES)
    before = read_env_file(tmp_path / ".env")
    denied = error_fx("roles_list", 403, "InsufficientScopes")
    fabric.unused += [*_found(), denied]
    served.unused += [load_fixture("graph", "me"), *_known_app(ROLES[0])]
    with pytest.raises(FabricApiError, match="403"):
        run("delete")
    assert fabric.sent == [*WORKSPACES, f"GET {ROLES_URL}"]
    assert _writes(served) == []
    assert read_env_file(tmp_path / ".env") == before


def test_delete_raises_when_the_workspace_read_fails(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path
) -> None:
    # A failed read never reads as a missing workspace, so nothing is deleted.
    _seed(tmp_path, *ROLES)
    before = read_env_file(tmp_path / ".env")
    fabric.unused.append(error_fx("workspaces_list", 403, "InsufficientScopes"))
    with pytest.raises(FabricApiError, match="403"):
        run("delete")
    assert fabric.sent == WORKSPACES[:1]
    assert served.sent == []
    assert read_env_file(tmp_path / ".env") == before


def test_a_real_run_needs_neither_az_nor_fab_on_path(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path
) -> None:
    # make_ctx's PATH is an empty dir. Graph and Fabric REST replace az and fab,
    # so a real run must not raise "az is not installed" or the fab one.
    assert not any((tmp_path / "bin").iterdir())
    first = _shown(served, tmp_path)
    fabric.unused += [*_found(), _listed(first)]
    assert run("show") == 0


def _emptied() -> dict[str, str]:
    keys = [TENANT_KEY, *(k for r in ROLES for k in (*r.keys, r.expires_key))]
    return dict.fromkeys(keys, "")


def test_delete_removes_roles_apps_group_and_keys(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path
) -> None:
    _seed(tmp_path, *ROLES, OTHER="kept")
    # Each list holds the roles not yet removed.
    fabric.unused += _found()
    for i, r in enumerate(ROLES):
        fabric.unused += [_listed(*ROLES[i:]), _removed(r)]
    served.unused.append(load_fixture("graph", "me"))
    for r in ROLES:
        delete = _no_content("DELETE", f"/applications(appId='{r.app}')")
        served.unused += [*_known_app(r), delete]
    served.unused += [*_known_group(), _no_content("DELETE", f"/groups/{GROUP}")]
    run("delete")
    assert _writes(served) == [
        *(("DELETE", f"/applications(appId='{r.app}')") for r in ROLES),
        ("DELETE", f"/groups/{GROUP}"),
    ]
    assert fabric.sent == [
        *WORKSPACES,
        *(call for r in ROLES
          for call in (f"GET {ROLES_URL}", f"DELETE {ROLES_URL}/{r.sp}")),
    ]  # fmt: skip
    assert read_env_file(tmp_path / ".env") == {**_emptied(), "OTHER": "kept"}


def test_delete_skips_the_roles_when_the_workspace_is_missing(
    run: Run, served: GraphReplay, fabric: FabricReplay, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    served.unused.append(load_fixture("graph", "me"))
    for r in ROLES:
        delete = _no_content("DELETE", f"/applications(appId='{r.app}')")
        served.unused += [*_known_app(r), delete]
    served.unused += [*_known_group(), _no_content("DELETE", f"/groups/{GROUP}")]
    fabric.unused += _found()
    run("delete", GONE)
    assert fabric.sent == WORKSPACES
    assert _writes(served) == [
        *(("DELETE", f"/applications(appId='{r.app}')") for r in ROLES),
        ("DELETE", f"/groups/{GROUP}"),
    ]
    assert (
        "Fabric workspace gone-ws is missing. No workspace roles to remove."
        in capsys.readouterr().err
    )


def test_delete_makes_no_role_call_for_an_app_with_no_sp(
    run: Run, served: GraphReplay, fabric: FabricReplay
) -> None:
    first = ROLES[0]
    fabric.unused += _found()
    served.unused += [load_fixture("graph", "me"), *_known_app(first)[:2],
                      _none(_sp_filter(first)),
                      _no_content("DELETE", f"/applications(appId='{first.app}')"),
                      *(_none(_app_filter(r)) for r in ROLES[1:]),
                      _none(GROUP_FILTER)]  # fmt: skip
    run("delete")
    assert fabric.sent == WORKSPACES
    assert _writes(served) == [("DELETE", f"/applications(appId='{first.app}')")]


@pytest.mark.usefixtures("found")
def test_delete_keeps_a_group_it_does_not_own(
    run: Run, served: GraphReplay, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    served.unused += [load_fixture("graph", "me"),
                      *(_none(_app_filter(r)) for r in ROLES),
                      *_known_group(mine=False)]  # fmt: skip
    run("delete")
    assert _writes(served) == []
    err = capsys.readouterr().err
    assert (
        f"WARN: Group pharma-fabric-sps ({GROUP}) is not yours. Not deleting it." in err
    )
    assert read_env_file(tmp_path / ".env") == _emptied()


def test_delete_dry_run_sends_nothing(
    run: Run, served: GraphReplay, shell: FakeShell, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    assert run("delete", dry_run=True) == 0
    assert (served.sent, shell.calls) == ([], [])
    assert not (tmp_path / ".env").exists()
    expected = ["+ GET /v1/workspaces # find example-ws", "+ GET /me"]
    for r in ROLES:
        app = f"<app-id-{r.slot}>"
        expected += [
            f"+ GET /applications?$filter=displayName eq '{r.name}'",
            f"+ GET /servicePrincipals?$filter=appId eq '{app}'",
            f"+ GET {ROLES_LABEL}",
            f"+ DELETE {ROLES_LABEL}/<assignment-id>",
            f"+ DELETE /applications(appId='{app}')",
        ]
    expected += ["+ GET /groups?$filter=displayName eq 'pharma-fabric-sps'",
                 "+ DELETE /groups/<group-id>"]  # fmt: skip
    err = capsys.readouterr().err
    assert _plus_lines(err) == expected
    assert "[dry-run] Would write" in err


def test_cli_parses_principals() -> None:
    args = cli.build_parser().parse_args(["fabric", "principals", "show"])
    assert (args.command, args.action) == ("principals", "show")
