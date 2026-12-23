"""The arm D redeploy wrapper, with fakes and no live call.

A plain run stops after the dry run. --live adds the deploy phases, the grants
and the snapshot, in order, and stops at the first step that fails."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from pharma_infra.core.context import Context
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID

_LIVE = Path(__file__).resolve().parents[2] / "scripts" / "live"
HASH_LINE = "abc123  data/semantic/databricks"
BEFORE_LIVE = ["guard", "checks", "compile", "validate", "deploy --dry-run"]
LIVE = [
    "deploy build",
    "deploy metadata",
    "deploy domains",
    "deploy genie",
    "grants",
    "snapshot",
]
ENV = {"DATABRICKS_WAREHOUSE_ID": "wh-bench"}


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(_LIVE))
    spec = importlib.util.spec_from_file_location(
        "redeploy_arm_d", _LIVE / "redeploy_arm_d.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError("redeploy_arm_d")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _space(warehouse_id: str) -> SimpleNamespace:
    space = SimpleNamespace(warehouse_id=warehouse_id)
    return SimpleNamespace(genie=SimpleNamespace(get_space=lambda space_id: space))


class Fake:
    """Replaces the guard, the checks, pharma-dbx and the grants. ``fail`` names
    the step that fails, with exit 2, or raises when it is a refusal."""

    def __init__(self, fail: str = "", env: dict[str, str] | None = None) -> None:
        self.fail = fail
        self.env = ENV if env is None else env
        self.calls: list[str] = []
        self.argv: list[list[str]] = []
        self.owner_calls: list[list[str]] = []
        self.space_warehouse = "wh-bench"

    def guard(self) -> None:
        self.calls.append("guard")
        if self.fail == "guard":
            sys.exit("live script refused")

    def checks(self) -> Context:
        self.calls.append("checks")
        if self.fail == "checks":
            sys.exit("deploy refused")
        return Context(env=dict(self.env), make_workspace=self.sign_in)

    def owners(self, ctx: Context, calls: list[list[str]]) -> None:
        self.owner_calls = calls

    def sign_in(self, env: object) -> SimpleNamespace:
        self.calls.append("sign in")
        return _space(self.space_warehouse)

    def dbx(self, args: list[str]) -> int:
        self.argv.append(args)
        name = args[0] if args[0] != "deploy" else self._deploy_name(args)
        self.calls.append(name)
        sys.stdout.write("CREATE SCHEMA hidden\n")
        if name == "snapshot":
            sys.stdout.write(f"{HASH_LINE}\n")
        return 2 if self.fail == name else 0

    @staticmethod
    def _deploy_name(args: list[str]) -> str:
        return "deploy --dry-run" if "--dry-run" in args else f"deploy {args[-1]}"

    def grant(self, ctx: Context, *, semantic_only: bool) -> int:
        self.calls.append("grants")
        assert semantic_only
        if self.fail == "grants":
            return 1
        return 0


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, script: ModuleType) -> Fake:
    fake = Fake()
    return _wire(monkeypatch, script, fake)


def _wire(monkeypatch: pytest.MonkeyPatch, script: ModuleType, fake: Fake) -> Fake:
    monkeypatch.setattr(script.guard, "require_ready", fake.guard)
    monkeypatch.setattr(script.deploy_layers, "live_context", fake.checks)
    monkeypatch.setattr(script.deploy_layers, "check_deploy_owners", fake.owners)
    monkeypatch.setattr(script.cli, "main", fake.dbx)
    monkeypatch.setattr(script.grants, "run", fake.grant)
    return fake


def test_a_plain_run_stops_after_the_dry_run(
    script: ModuleType, fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    script.main([])
    assert fake.calls == BEFORE_LIVE
    assert fake.owner_calls == []
    assert capsys.readouterr().out.splitlines() == [
        "checks passed",
        "compile: ok",
        "validate: ok",
        "dry run: ok",
        "stopped after the dry run: pass --live to deploy",
    ]


def test_live_runs_every_phase_in_order_and_prints_the_hash(
    script: ModuleType, fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    script.main(["--live"])
    assert fake.calls == [*BEFORE_LIVE, *LIVE]
    lines = capsys.readouterr().out.splitlines()
    assert lines[-7:-1] == [
        "deploy build: ok",
        "deploy metadata: ok",
        "deploy domains: ok",
        "deploy genie: ok",
        "grants: ok",
        "snapshot: ok",
    ]
    assert lines[-1] == HASH_LINE


@pytest.mark.parametrize("failing", [*BEFORE_LIVE[2:], *LIVE])
def test_a_failed_step_stops_every_later_step(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType, failing: str
) -> None:
    fake = _wire(monkeypatch, script, Fake(fail=failing))
    with pytest.raises(SystemExit) as stop:
        script.main(["--live"])
    everything = [*BEFORE_LIVE, *LIVE]
    assert fake.calls == everything[: everything.index(failing) + 1]
    named = "dry run" if failing == "deploy --dry-run" else failing
    assert stop.value.code == f"redeploy-arm-d stopped at {named}"


@pytest.mark.parametrize("refused", ["guard", "checks"])
def test_a_refusal_comes_before_any_call(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType, refused: str
) -> None:
    fake = _wire(monkeypatch, script, Fake(fail=refused))
    with pytest.raises(SystemExit):
        script.main(["--live"])
    assert fake.calls == BEFORE_LIVE[: BEFORE_LIVE.index(refused) + 1]
    assert fake.argv == []


def test_compile_writes_under_data_never_the_committed_tree(
    script: ModuleType, fake: Fake
) -> None:
    script.main([])
    root = script.guard.ROOT
    args = fake.argv[0]
    options = dict(zip(args[1::2], args[2::2], strict=True))
    assert args[0] == "compile"
    assert options["--out"] == str(root / "data" / "semantic" / "databricks")
    assert options["--manifest"] == str(root / "data" / "manifest.json")
    assert options["--data"] == str(root / "data")
    assert all(Path(p).is_absolute() for p in options.values())


def test_validate_dry_run_and_every_deploy_use_the_compiled_plan(
    script: ModuleType, fake: Fake
) -> None:
    script.main(["--live"])
    plan = str(
        script.guard.ROOT / "data" / "semantic" / "databricks" / "deploy_plan.json"
    )
    later = fake.argv[1:]
    assert fake.owner_calls == later[2:-1]
    assert [args[0] for args in later] == ["validate", *["deploy"] * 5, "snapshot"]
    for args in later[:-1]:
        assert args[1:3] == ["--plan", plan]
    assert later[1][-1] == "--dry-run"
    assert [args[-2:] for args in later[2:-1]] == [
        ["--only", "build"],
        ["--only", "metadata"],
        ["--section", "domains"],
        ["--section", "genie"],
    ]
    assert later[-1] == ["snapshot", "--dir", str(Path(plan).parent)]


def test_step_output_stays_out_of_the_log(
    script: ModuleType, fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    script.main(["--live"])
    out = capsys.readouterr()
    assert "CREATE" not in out.out + out.err


def test_live_refuses_a_genie_space_on_the_shared_warehouse(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType
) -> None:
    fake = Fake(env=ENV | {"PHARMA_GENIE_SPACE_ID": "space-1"})
    fake.space_warehouse = SHARED_WAREHOUSE_ID
    _wire(monkeypatch, script, fake)
    with pytest.raises(SystemExit) as stop:
        script.main(["--live"])
    assert "shared warehouse" in str(stop.value.code)
    assert "space-1" not in str(stop.value.code)
    assert fake.calls == [*BEFORE_LIVE, "sign in"]


def test_live_checks_a_set_space_and_goes_on_when_it_is_not_shared(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType
) -> None:
    fake = _wire(
        monkeypatch, script, Fake(env=ENV | {"PHARMA_GENIE_SPACE_ID": "space-1"})
    )
    script.main(["--live"])
    assert fake.calls == [*BEFORE_LIVE, "sign in", *LIVE]


def test_a_plain_run_never_signs_in_to_read_the_space(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType
) -> None:
    fake = _wire(
        monkeypatch, script, Fake(env=ENV | {"PHARMA_GENIE_SPACE_ID": "space-1"})
    )
    script.main([])
    assert fake.calls == BEFORE_LIVE


def test_live_names_only_the_error_type_when_the_space_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType
) -> None:
    fake = Fake(env=ENV | {"PHARMA_GENIE_SPACE_ID": "space-1"})
    _wire(monkeypatch, script, fake)

    def unreadable(space_id: str) -> None:
        raise ValueError("secret detail space-1 token-xyz")

    monkeypatch.setattr(
        fake,
        "sign_in",
        lambda env: SimpleNamespace(genie=SimpleNamespace(get_space=unreadable)),
    )
    with pytest.raises(SystemExit) as stop:
        script.main(["--live"])
    message = str(stop.value.code)
    assert "could not read the Genie space (ValueError)" in message
    assert "token-xyz" not in message
