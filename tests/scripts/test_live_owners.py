"""The live deploy scripts check who owns everything they would change, before
their first change. The real pharma-dbx runs on fakes, with no live call."""

import importlib.util
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import NoReturn

import pytest
from databricks.sdk.errors import NotFound, PermissionDenied
from databricks.sdk.service.catalog import CatalogInfo
from databricks.sdk.service.dashboards import GenieSpace
from databricks.sdk.service.domains import Domain

from pharma_infra.core.context import Context
from pharma_infra.databricks.federation import DEFAULT_CONNECTION
from pharma_semantic.databricks import deploy, deploy_live
from pharma_settings.ownership import marker

from ..pharma_semantic_databricks.conftest import DEV_QUESTIONS, FIXTURES
from ..pharma_semantic_databricks.live_deploy.conftest import (
    OTHER,
    OURS,
    WH,
    FakeWorkspace,
)

_LIVE = Path(__file__).resolve().parents[2] / "scripts" / "live"
SPACE = "given"
DOMAIN = "commercial-demand"
RAW = "raw text from https://adb-1.example.test"
ENV = {
    "PHARMA_DEPLOYMENT_ID": OURS,
    "DATABRICKS_WAREHOUSE_ID": WH,
    "PHARMA_GENIE_SPACE_ID": SPACE,
    "GENIE_PARENT_PATH": "/Shared/pharma",
    "FABRIC_LAKEHOUSE_ID": "lakehouse-1",
}
DATABRICKS = ["build", "metadata", "domains"]
PHASES = {
    "no argument": [*DATABRICKS, "genie", "key check"],
    "--databricks-only": [*DATABRICKS, "grants"],
    "arm D --live": [*DATABRICKS, "genie", "grants"],
}
PATHS = list(PHASES)
GENIE_PATHS = ["no argument", "arm D --live"]


@dataclass
class FakeCatalogs:
    existing: dict[str, CatalogInfo] = field(default_factory=dict)

    def get(self, name: str) -> CatalogInfo:
        if name not in self.existing:
            raise NotFound(f"{name} not found")
        return self.existing[name]


@dataclass
class Workspace(FakeWorkspace):
    """Every object exists and is ours, until a test changes one."""

    catalogs: FakeCatalogs = field(default_factory=FakeCatalogs)

    def __post_init__(self) -> None:
        mine = marker(OURS)
        self.catalogs.existing = {
            "pharma_demo": CatalogInfo(comment=mine),
            "pharma_semantic": CatalogInfo(comment=mine),
            "supply_demo": CatalogInfo(
                comment=mine,
                connection_name=DEFAULT_CONNECTION,
                options={"data_item": ENV["FABRIC_LAKEHOUSE_ID"]},
            ),
        }
        self.mark_domain(mine)
        self.mark_space(mine)

    def mark_domain(self, description: str | None) -> None:
        self.domains.existing[f"domains/{DOMAIN}"] = Domain(
            tag_key="pharma_domain_commercial_demand", description=description
        )

    def mark_space(self, description: str | None) -> None:
        self.genie.details[SPACE] = GenieSpace(
            space_id=SPACE, title="T", description=description, warehouse_id=WH
        )

    def changes(self) -> int:
        """Every statement and every API write."""
        return (
            len(self.statement_execution.executed)
            + len(self.tag_policies.created)
            + len(self.tag_policies.updated)
            + len(self.domains.created)
            + len(self.domains.updated)
            + len(self.genie.created)
            + len(self.genie.updated)
            + len(self.api_client.calls)
        )


@dataclass
class Rig:
    workspace: Workspace
    run: Callable[[str], None]
    phases: list[str]


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _LIVE / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(arm_d: ModuleType, layers: ModuleType, path: str) -> None:
    match path:
        case "arm D --live":
            arm_d.main(["--live"])
        case "no argument":
            layers.main([])
        case _:
            layers.main([path])


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Rig:
    """Both scripts on the fixture data, with the guard and the warehouse checks
    passed. ``phases`` records each live deploy call that starts, the grants and
    the key check."""
    monkeypatch.syspath_prepend(str(_LIVE))
    arm_d = _load("redeploy_arm_d")
    layers: ModuleType = arm_d.deploy_layers
    ws = Workspace()
    phases: list[str] = []

    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    for module in (arm_d, layers):
        monkeypatch.setattr(module, "DEFAULT_MANIFEST", FIXTURES / "manifest.json")
        monkeypatch.setattr(module, "DEFAULT_DATA", FIXTURES)
        monkeypatch.setattr(module, "DEFAULT_DEV_QUESTIONS", DEV_QUESTIONS)
    monkeypatch.setattr(arm_d, "OUT_REL", tmp_path / "out")

    def context(**_: object) -> Context:
        return Context(env=dict(ENV), make_workspace=lambda _: ws)

    real_main = layers.cli.main

    def dbx(argv: list[str]) -> int:
        if argv[0] == "deploy" and "--dry-run" not in argv:
            phases.append(argv[-1])
        code: int = real_main(argv)
        return code

    def grant(ctx: Context, *, semantic_only: bool) -> int:
        phases.append("grants")
        return 0

    def key_check(ctx: Context) -> int:
        phases.append("key check")
        return 0

    monkeypatch.setattr(deploy, "workspace_client", lambda _: ws)
    monkeypatch.setattr(layers.guard, "require_ready", lambda: None)
    monkeypatch.setattr(layers.guard, "require_data", lambda: None)
    monkeypatch.setattr(layers, "require_openssl3", lambda: None)
    monkeypatch.setattr(layers, "verify_named_warehouse", lambda *_: None)
    monkeypatch.setattr(layers, "live_context", context)
    monkeypatch.setattr(layers.Context, "create", context)
    monkeypatch.setattr(layers.cli, "main", dbx)
    monkeypatch.setattr(layers.grants, "run", grant)
    monkeypatch.setattr(layers, "key_check", key_check)

    return Rig(ws, partial(_run, arm_d, layers), phases)


def _refused(rig: Rig, path: str) -> str:
    """The text of a run that stops before its first change."""
    with pytest.raises(SystemExit) as stop:
        rig.run(path)
    message = stop.value.code
    assert isinstance(message, str)  # Python prints it and exits 1.
    assert rig.phases == []
    assert rig.workspace.changes() == 0
    assert message.count("Nothing was changed.") == 1
    return message


@pytest.mark.parametrize("path", PATHS)
def test_an_unmarked_domain_stops_the_run_before_any_change(
    rig: Rig, path: str
) -> None:
    rig.workspace.mark_domain("Old.")
    message = _refused(rig, path)
    assert f"domain {DOMAIN}" in message
    assert "no ownership marker" in message


@pytest.mark.parametrize("path", GENIE_PATHS)
def test_an_unmarked_genie_space_stops_the_run_before_any_change(
    rig: Rig, path: str
) -> None:
    rig.workspace.mark_space("Old.")
    message = _refused(rig, path)
    assert f"Genie space {SPACE!r}" in message
    assert "no ownership marker" in message


def test_databricks_only_never_reads_the_genie_space(rig: Rig) -> None:
    rig.workspace.mark_space("Old.")
    rig.run("--databricks-only")
    assert rig.workspace.genie.fetched == rig.workspace.genie.listed == []


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("name", ["pharma_demo", "pharma_semantic", "supply_demo"])
def test_another_deployments_catalog_stops_the_run_before_any_change(
    rig: Rig, path: str, name: str
) -> None:
    """The metadata phase writes comments or tags in all three catalogs."""
    rig.workspace.catalogs.existing[name].comment = marker(OTHER)
    message = _refused(rig, path)
    assert f"catalog {name} does not belong to this deployment" in message


def test_every_refused_object_is_named_at_once(rig: Rig) -> None:
    rig.workspace.catalogs.existing["pharma_demo"].comment = None
    rig.workspace.mark_domain(None)
    rig.workspace.mark_space(None)
    message = _refused(rig, "arm D --live")
    for name in ("catalog pharma_demo", f"domain {DOMAIN}", f"Genie space {SPACE!r}"):
        assert message.count(name) == 1


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("error", [PermissionDenied, ConnectionError])
def test_an_unreadable_object_stops_the_run_without_the_raw_error(
    monkeypatch: pytest.MonkeyPatch, rig: Rig, path: str, error: type[Exception]
) -> None:
    def fail(name: str) -> NoReturn:
        raise error(RAW)

    monkeypatch.setattr(rig.workspace.domains, "get_domain", fail)
    monkeypatch.setattr(rig.workspace.catalogs, "get", fail)
    message = _refused(rig, path)
    reason = f"could not be read ({error.__name__})"
    assert f"catalog pharma_semantic {reason}" in message
    assert f"domain {DOMAIN} {reason}" in message
    assert RAW not in message


def test_a_client_that_cannot_be_set_up_is_named_without_the_raw_error(
    monkeypatch: pytest.MonkeyPatch, rig: Rig
) -> None:
    def no_client(**_: object) -> NoReturn:
        raise ValueError(RAW)

    monkeypatch.setattr(deploy_live, "WorkspaceClient", no_client)
    monkeypatch.setattr(deploy, "workspace_client", deploy_live.workspace_client)
    message = _refused(rig, "--databricks-only")
    assert "the Databricks client could not be configured (ValueError)" in message
    assert RAW not in message


def test_a_new_workspace_without_a_deployment_id_is_refused(
    monkeypatch: pytest.MonkeyPatch, rig: Rig
) -> None:
    """Nothing exists yet, so only the missing ID can stop the run."""
    rig.workspace.catalogs.existing.clear()
    rig.workspace.domains.existing.clear()
    monkeypatch.delitem(ENV, "PHARMA_DEPLOYMENT_ID")
    monkeypatch.delenv("PHARMA_DEPLOYMENT_ID")
    message = _refused(rig, "--databricks-only")
    assert "needs PHARMA_DEPLOYMENT_ID" in message


def test_a_missing_deploy_input_stops_the_run_without_its_path(
    monkeypatch: pytest.MonkeyPatch, rig: Rig, tmp_path: Path
) -> None:
    missing = tmp_path / "missing.json"
    monkeypatch.setattr("deploy_layers.DEFAULT_MANIFEST", missing)
    message = _refused(rig, "--databricks-only")
    assert "the deploy inputs could not be read (FileNotFoundError)" in message
    assert str(tmp_path) not in message


@pytest.mark.parametrize("path", PATHS)
def test_marked_objects_let_every_phase_run_in_order(
    rig: Rig, path: str, capsys: pytest.CaptureFixture[str]
) -> None:
    if path == "no argument":
        with pytest.raises(SystemExit) as stop:
            rig.run(path)
        assert stop.value.code == 0
    else:
        rig.run(path)
    assert rig.phases == PHASES[path]
    assert rig.workspace.changes() > 0
    assert "owners: ok" in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("path", PATHS)
def test_objects_that_do_not_exist_yet_pass(rig: Rig, path: str) -> None:
    rig.workspace.catalogs.existing.clear()
    rig.workspace.domains.existing.clear()
    try:
        rig.run(path)
    except SystemExit as stop:
        assert stop.code == 0
    assert rig.phases == PHASES[path]


def test_the_key_check_alone_needs_no_owner(rig: Rig) -> None:
    rig.workspace.mark_domain("Old.")
    rig.workspace.catalogs.existing["pharma_demo"].comment = None
    with pytest.raises(SystemExit) as stop:
        rig.run("--key-check-only")
    assert stop.value.code == 0
    assert rig.phases == ["key check"]
