"""Behavior of scripts/live/fresh_genie.py on fakes: the rules of
docs/b3/briefs/r4-fresh-genie.md and r4-genie-learning.md. No live call."""

import ast
import hashlib
import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service import iam
from databricks.sdk.service.dashboards import GenieListSpacesResponse, GenieSpace
from databricks.sdk.service.iam import AccessControlRequest, PermissionLevel

from pharma_data.master import Tables
from pharma_data.spec import TABLES
from pharma_data.writer import write_all
from pharma_infra.core.context import Context
from pharma_infra.core.roles import role_names
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.databricks import common
from pharma_settings import read_env_file
from pharma_settings.resources import BENCHMARK_ROLES, DEFAULT_NAMES, ResourceNames

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "pharma_semantic_shared" / "fixtures"
NEW_ID = "01f1new0space0id"
OLD_ID = "01f1old0space0id"
PARENT = "/Workspace/Users/svc/b3"
SERIALIZED = json.dumps({"instructions": {"sql_functions": []}, "version": 2})
TITLE = f"{DEFAULT_NAMES.genie_title} (B3 arm G)"
OTHER = GenieSpace(space_id=OLD_ID, title=DEFAULT_NAMES.genie_title, parent_path=PARENT)
CERTIFIED = ("shortest_bom_path", "check_policy", "trace_supply_exposure")
READ = GenieSpace(NEW_ID, TITLE, etag="1", serialized_space=SERIALIZED)
SPS = [role.name for role in role_names(env={})]
ROLE, SP = BENCHMARK_ROLES[1], SPS[0]
SCIM = ["groups.list"] * len(BENCHMARK_ROLES) + ["service_principals.list"] * len(SPS)
POST_CREATE = "space exists and the env file holds its id"
Env = dict[str, str | None]
Run = tuple[object, list[str], Path]
Found = tuple[int, int]
Runner = Callable[..., Run]


def _space(parent: str) -> GenieSpace:
    return GenieSpace(space_id=OLD_ID, title=TITLE, parent_path=parent)


def _entry(
    name: str | None, level: object, kind: str, inherited: bool = False
) -> iam.AccessControlResponse:
    permission = iam.Permission(inherited, permission_level=PermissionLevel(level))
    return iam.AccessControlResponse(all_permissions=[permission], **{kind: name})


class Scim:
    """Fake SCIM groups or service principals: Workspace.parents maps a name to
    its groups, and a list finds ``found`` records."""

    def __init__(self, ws: "Workspace", api: str) -> None:
        self.ws, self.api, self.found = ws, api, 1

    def list(self, filter: str, attributes: str) -> list[object]:
        self.ws.calls.append(f"{self.api}.list")
        name = filter.split('"')[1]
        up = [iam.ComplexValue(value=g) for g in self.ws.parents.get(name, [])]
        if self.api == "groups":
            return [iam.Group(display_name=name, groups=up)] * self.found
        app = f"app-{name}"
        found = iam.ServicePrincipal(application_id=app, display_name=name, groups=up)
        return [found] * self.found

    def get(self, id: str) -> iam.Group:
        self.ws.calls.append("groups.get")
        up = [iam.ComplexValue(value=g) for g in self.ws.parents.get(id, [])]
        return iam.Group(display_name=id, groups=up)


class Workspace:
    """Fake genie, permissions and SCIM APIs; any other call raises."""

    def __init__(self, spaces: list[GenieSpace], fail_grant: bool = False) -> None:
        self.genie = self.permissions = self
        self.groups = Scim(self, "groups")
        self.service_principals = Scim(self, "service_principals")
        self.spaces, self.fail_grant, self.new_id = spaces, fail_grant, NEW_ID
        self.calls: list[str] = []
        self.created: dict[str, str] = {}
        self.granted: list[tuple[str | None, PermissionLevel | None]] = []
        self.acl = [_entry("operator@x", "CAN_MANAGE", "user_name")]
        self.parents: dict[str, list[str]] = {}
        self.reads = [READ, READ]

    def list_spaces(self, page_token: str | None = None) -> GenieListSpacesResponse:
        self.calls.append("list_spaces")
        half = len(self.spaces) // 2
        if page_token is None and half:
            first = self.spaces[:half]
            return GenieListSpacesResponse(next_page_token="2", spaces=first)  # noqa: S106
        return GenieListSpacesResponse(spaces=self.spaces[half if page_token else 0 :])

    def create_space(self, warehouse_id: str, serialized: str, **kw: str) -> GenieSpace:
        self.calls.append("create_space")
        self.created = {"warehouse_id": warehouse_id, "serialized": serialized, **kw}
        return GenieSpace.from_dict(
            {"space_id": self.new_id or None, "title": kw["title"]}
        )

    def update(
        self, kind: str, space_id: str, access_control_list: list[AccessControlRequest]
    ) -> None:
        self.calls.append("permissions.update")
        if self.fail_grant:
            raise DatabricksError(f"cannot update space {space_id}")
        assert (kind, space_id) == ("genie", NEW_ID)
        self.granted = [(a.group_name, a.permission_level) for a in access_control_list]
        self.acl += [_entry(g, lvl, "group_name") for g, lvl in self.granted]

    def get(self, kind: str, space_id: str) -> iam.ObjectPermissions:
        self.calls.append("permissions.get")
        assert (kind, space_id) == ("genie", NEW_ID)
        return iam.ObjectPermissions(access_control_list=self.acl)

    def get_space(self, space_id: str, include_serialized_space: bool) -> GenieSpace:
        self.calls.append("get_space")
        assert (space_id, include_serialized_space) == (NEW_ID, True)
        return self.reads.pop(0)


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "fresh_genie", raising=False)
    return importlib.import_module("fresh_genie")


@pytest.fixture
def run(script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Runner:
    """Run main on a fake. ``refuse`` names the guard check that refuses."""

    def runner(
        ws: Workspace, env: Env | None = None, refuse: str = "", **body: str
    ) -> Run:
        env_file = tmp_path / "pharma.env"
        env_file.write_text(f"A=1\nPHARMA_GENIE_SPACE_ID={OLD_ID}\nB=2\n")
        settings: Env = {
            "DATABRICKS_WAREHOUSE_ID": "wh-bench",
            "GENIE_PARENT_PATH": PARENT,
        }
        settings |= {"PHARMA_GENIE_SPACE_ID": OLD_ID, "PHARMA_ENV_FILE": str(env_file)}
        merged = {k: v for k, v in (settings | (env or {})).items() if v is not None}
        steps: list[str] = []

        def check(name: str) -> Callable[[], None]:
            return lambda: steps.append(name) if refuse != name else sys.exit(name)

        def create(**kw: object) -> Context:
            steps.append("settings")
            return Context(env=merged, make_workspace=lambda e: ws)

        monkeypatch.setattr(script.guard, "LIVE_ENV_FILE", env_file)
        monkeypatch.setattr(script.guard, "require_ready", check("ready"))
        if refuse != "real data":
            monkeypatch.setattr(script.guard, "require_data", check("data"))
        monkeypatch.setattr(script.Context, "create", create)
        made = script.SpaceBody("d", body.get("serialized", SERIALIZED))
        monkeypatch.setattr(script, "space_body", lambda manifest, data: made)
        with pytest.raises(SystemExit) as stop:
            script.main()
        return stop.value.code, steps, env_file

    return runner


@pytest.mark.parametrize(
    ("env", "parents", "says"),
    [
        ({}, [], "ready"),
        ({}, [], "data"),
        ({"PHARMA_ENV_FILE": None}, [], "must name guard.LIVE_ENV_FILE"),
        ({"PHARMA_ENV_FILE": "/nonexistent/b3-live.env"}, [], "must name guard.LIVE"),
        ({"DATABRICKS_WAREHOUSE_ID": SHARED_WAREHOUSE_ID}, [], "the shared warehouse"),
        ({}, ["/Users/svc/b3"], "already exists"),
        ({"GENIE_PARENT_PATH": ""}, ["/Users/x"], "already exists"),
        ({"PHARMA_GENIE_SPACE_TITLE": TITLE}, [], "benchmark Genie space's title"),
    ],
)
def test_refusals_before_any_write(
    run: Runner, env: Env, parents: list[str], says: str
) -> None:
    """Rules 1, 2, 11 and the env-file pin: guard, then data, then each refusal,
    by its text, before any write."""
    ws = Workspace([*map(_space, [*parents, "/Users/y"]), OTHER])
    code, done, env_file = run(ws, env, says)
    assert says in str(code)
    full = ["ready", "data", "settings"]
    assert done == (full[: full.index(says)] if says in full else full)
    assert set(ws.calls) <= ({"list_spaces"} if says == "already exists" else set())
    assert f"PHARMA_GENIE_SPACE_ID={OLD_ID}" in env_file.read_text()


@pytest.mark.parametrize(
    "parent",
    [
        "/Workspace/Shared/b3",
        "/Workspace/Shared/",
        "/Shared",
        "/Shared/b3",
        "/Workspace/SharedX",
    ],
)
def test_a_parent_under_shared_is_refused(run: Runner, parent: str) -> None:
    """Review MUST-1: each form of a path under Shared is refused before any
    workspace call, and a sibling such as /Workspace/SharedX is not."""
    ws = Workspace([])
    code, _, _ = run(ws, {"GENIE_PARENT_PATH": parent})
    shared = parent != "/Workspace/SharedX"
    assert ("under /Workspace/Shared" in str(code), ws.calls == []) == (shared, shared)


def test_repo_body_lists_no_store_function(script: ModuleType) -> None:
    """Rule 3 on the body compiled from the repo, as pharma-dbx deploy does it."""
    body = script.space_body(FIXTURES / "manifest.json", FIXTURES)
    names = ResourceNames.from_env()
    assert script.store_functions(body, names) == []
    listed = json.loads(body.serialized)["instructions"]["sql_functions"]
    certified = {names.physical(f"{common.TOOLS_SCHEMA}.{n}") for n in CERTIFIED}
    assert certified <= {f["identifier"] for f in listed}


@pytest.mark.parametrize("store", ["TABLE_DOCS", "JOIN_PATHS", "CONTEXT_STORE"])
def test_a_store_function_is_refused(run: Runner, store: str) -> None:
    """Rule 3: each of D's store functions stops the script before any call."""
    function: str = getattr(common, f"{store}_FUNCTION")
    listed = [{"identifier": ResourceNames.from_env().physical(function)}]
    ws = Workspace([])
    body = json.dumps({"instructions": {"sql_functions": listed}})
    code, _, _ = run(ws, serialized=body)
    assert function.rsplit(".", 1)[1] in str(code)
    assert ws.calls == []


def test_create_grant_id_hidden_hash_printed(
    run: Runner, script: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rules 1, 2, 4 to 6, 13 and 14, and learning rules 1, 4 and 6: the full call
    list, CAN_RUN per role group, the id only in the env file, both hashes
    printed and no tracked file changed."""
    before = script.guard.git("status", "--porcelain")
    ws = Workspace([_space("/Users/x"), OTHER])
    ws.acl.append(_entry("admins", "CAN_MANAGE", "group_name"))
    ws.acl.append(_entry("app-deployer", "CAN_MANAGE", "service_principal_name"))
    code, _, env_file = run(ws)
    assert (code, script.TITLE) == (0, TITLE)
    writes = ["create_space", "permissions.update"]
    reads = ["permissions.get", *SCIM, "get_space", "get_space"]
    assert ws.calls == ["list_spaces"] * 2 + writes + reads
    sent = {"warehouse_id": "wh-bench", "serialized": SERIALIZED, "title": TITLE}
    assert ws.created == sent | {"description": "d", "parent_path": PARENT}
    assert ws.granted == [(group, PermissionLevel.CAN_RUN) for group in BENCHMARK_ROLES]
    printed = "".join(capsys.readouterr())
    assert [i for i in (NEW_ID, OLD_ID) if i in printed] == []
    digest = hashlib.sha256(SERIALIZED.encode()).hexdigest()
    live = script.genie_baseline.space_sha256(READ)
    lines = [f"serialized space sha256 {digest}", f"live space sha256 {live}"]
    lines += ["a user: CAN_MANAGE", "admins: CAN_MANAGE", f"{ROLE}: CAN_RUN"]
    lines += ["app-deployer: CAN_MANAGE"]
    assert set(lines) <= set(printed.splitlines())
    assert "@" not in printed
    saved = read_env_file(env_file)
    assert saved == {"A": "1", "PHARMA_GENIE_SPACE_ID": NEW_ID, "B": "2"}
    assert script.guard.git("status", "--porcelain") == before


def test_a_failure_after_the_create_says_where_the_id_is(
    run: Runner, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule 8: the grant fails, the message hides the id, the env file holds it."""
    code, _, env_file = run(Workspace([], fail_grant=True))
    assert "space exists and the env file holds its id" in str(code)
    assert NEW_ID not in "".join(capsys.readouterr()) + str(code)
    assert read_env_file(env_file)["PHARMA_GENIE_SPACE_ID"] == NEW_ID


def test_a_create_with_no_id_stops_before_the_env_write(run: Runner) -> None:
    """Review SHOULD 1: no id means no env write and no grant; find it by title."""
    ws = Workspace([])
    ws.new_id = ""
    code, _, env_file = run(ws)
    assert "Find the space by its title" in str(code)
    assert "env file holds" not in str(code)
    assert ws.calls == ["list_spaces", "create_space"]
    assert f"PHARMA_GENIE_SPACE_ID={OLD_ID}" in env_file.read_text()


@pytest.mark.parametrize(
    ("held", "parents", "found", "says"),
    [
        (_entry(ROLE, "IS_OWNER", "group_name"), {}, (1, 1), f"{ROLE}: IS_OWNER"),
        (_entry("users", "CAN_MANAGE", "group_name", True), {}, (1, 1), "users: CAN"),
        (_entry("t", "CAN_EDIT", "group_name"), {}, (1, 1), "t: CAN_EDIT"),
        (_entry(None, "CAN_EDIT", "group_name"), {}, (1, 1), "unnamed: CAN_EDIT"),
        (_entry(f"app-{SP}", "CAN_EDIT", "service_principal_name"), {}, (1, 1), "EDIT"),
        (None, {SP: ["in"], "in": ["admins"]}, (1, 1), f"{SP} is a workspace admin"),
        (None, {ROLE: ["admins"]}, (1, 1), f"{ROLE} is a workspace admin"),
        (None, {}, (2, 1), f"role group {BENCHMARK_ROLES[0]} found 2 times"),
        (None, {}, (1, 2), f"role service principal {SP} found 2"),
    ],
    ids=str.split("owner users unknown unnamed sp nested-admin admin twice sp-twice"),
)
def test_the_learning_check_fails_closed(
    run: Runner, held: object, parents: dict[str, list[str]], found: Found, says: str
) -> None:
    """Learning rules 1 to 3 and review MUST-1: any group but admins with an edit
    level (inherited users included, which SCIM does not list), an unnamed
    editor, an editing role SP, a workspace admin, directly or nested, or a role
    principal not found exactly once exits 1 after the grant, says where the id
    is and writes nothing more."""
    ws = Workspace([])
    ws.acl += [held] if isinstance(held, iam.AccessControlResponse) else []
    ws.parents = parents
    ws.groups.found, ws.service_principals.found = found
    code, _, env_file = run(ws)
    assert all(text in str(code) for text in (says, POST_CREATE))
    assert ws.calls.count("permissions.update") == 1 and "get_space" not in ws.calls
    assert read_env_file(env_file)["PHARMA_GENIE_SPACE_ID"] == NEW_ID


def test_two_reads_that_differ(run: Runner, capsys: pytest.CaptureFixture[str]) -> None:
    """Learning rule 4: an etag that moves between the reads stops the script."""
    ws = Workspace([])
    ws.reads = [READ, GenieSpace.from_dict(READ.as_dict() | {"etag": "2"})]
    code, _, _ = run(ws)
    assert POST_CREATE in str(code)
    assert "live space sha256" not in capsys.readouterr().out


def test_the_real_data_tie_refuses_a_changed_file(
    run: Runner, script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Learning rule 5 [seq M1]: the real guard.require_data refuses a changed
    data file before the settings load and before any workspace call."""
    empty: Tables = {t.key: {name: [] for name in t.column_names} for t in TABLES}
    write_all(empty, {"notes": [{"a": 1}]}, 0, tmp_path / "data")
    (tmp_path / "data" / "knowledge" / "notes.json").write_text("[]\n")
    monkeypatch.setattr(script.guard, "DATA", tmp_path / "data")
    ws = Workspace([])
    code, done, _ = run(ws, refuse="real data")
    assert "notes.json does not match" in str(code)
    assert (done, ws.calls) == (["ready"], [])


def test_no_require_data_stub_passes_raising_false() -> None:
    """Learning rule 5: each require_data stub here raises when guard lacks it."""
    tree = ast.parse(Path(__file__).read_text())
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    stubs = [c for c in calls if "'require_data'" in map(ast.unparse, c.args)]
    assert stubs
    assert [k.arg for c in stubs for k in c.keywords] == []
