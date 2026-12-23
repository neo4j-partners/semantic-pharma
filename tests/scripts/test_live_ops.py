"""Behavior of the reload and Genie redeploy live scripts, with the guard, the
settings and every client patched. No test makes a live call."""

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from pharma_infra.core.context import Context
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.databricks import cli as dbx_cli
from pharma_semantic.databricks import deploy
from pharma_semantic.databricks.compile import METADATA_SECTIONS, BuiltLayer
from pharma_settings.ownership import DEPLOYMENT_ID_VAR, marker

_LIVE = Path(__file__).resolve().parents[2] / "scripts" / "live"
_DATA = _LIVE.parents[1] / "data"
_MANIFEST = _DATA / "manifest.json"
_OWN_ID = "0123456789abcdef" * 2
_ENV = {
    "DATABRICKS_WAREHOUSE_ID": "wh-bench",
    "PHARMA_GENIE_SPACE_ID": "space-1",
    DEPLOYMENT_ID_VAR: _OWN_ID,
}


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    monkeypatch.syspath_prepend(str(_LIVE))
    spec = importlib.util.spec_from_file_location(name, _LIVE / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workspace(space_warehouse: str, calls: list[str]) -> SimpleNamespace:
    """A workspace whose only API is the Genie space read and update."""

    def update_space(space_id: str, **kw: str) -> None:
        calls.append(f"update {space_id} on {kw['warehouse_id']}")

    genie = SimpleNamespace(
        get_space=lambda space_id: SimpleNamespace(
            warehouse_id=space_warehouse, title="T", description=marker(_OWN_ID)
        ),
        update_space=update_space,
    )
    return SimpleNamespace(genie=genie, config=SimpleNamespace(host="https://dbx"))


def _patch_settings(
    monkeypatch: pytest.MonkeyPatch,
    script: ModuleType,
    env: dict[str, str],
    space_warehouse: str,
    calls: list[str],
) -> None:
    """Record each settings load and sign-in, in the order they happen."""
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    if script.__name__ == "reload_warehouses":
        monkeypatch.setattr(
            script, "load_settings", lambda prog: calls.append("settings")
        )
        return

    def sign_in(env: object) -> SimpleNamespace:
        calls.append("sign in")
        return _workspace(space_warehouse, calls)

    def create(**kw: object) -> Context:
        calls.append("settings")
        return Context(env=dict(os.environ), make_workspace=sign_in)

    monkeypatch.setattr(script.Context, "create", create)


@pytest.mark.parametrize(
    ("name", "ready", "warehouses", "expected"),
    [
        ("reload_warehouses", False, ("wh-bench", ""), ("refused: test", ["guard"])),
        (
            "redeploy_genie",
            False,
            ("wh-bench", "wh-bench"),
            ("refused: test", ["guard"]),
        ),
        (
            "reload_warehouses",
            True,
            (SHARED_WAREHOUSE_ID, ""),
            (
                f"{SHARED_WAREHOUSE_ID} is the shared warehouse",
                ["guard", "data", "settings"],
            ),
        ),
        (
            "redeploy_genie",
            True,
            (SHARED_WAREHOUSE_ID, "wh-bench"),
            (
                f"{SHARED_WAREHOUSE_ID} is the shared warehouse",
                ["guard", "data", "settings"],
            ),
        ),
        (
            "redeploy_genie",
            True,
            ("wh-bench", SHARED_WAREHOUSE_ID),
            (
                f"space-1 runs on {SHARED_WAREHOUSE_ID}, the shared warehouse",
                ["guard", "data", "settings", "sign in"],
            ),
        ),
    ],
)
def test_guard_and_shared_warehouse_refuse_before_any_write(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    ready: bool,
    warehouses: tuple[str, str],
    expected: tuple[str, list[str]],
) -> None:
    """``warehouses`` is the configured warehouse and the Genie space's warehouse.
    ``expected`` is the refusal message and the steps that ran before it."""
    script = _load(monkeypatch, name)
    configured, space_warehouse = warehouses
    message, steps = expected
    calls: list[str] = []

    def guard() -> None:
        calls.append("guard")
        if not ready:
            sys.exit("live script refused: test")

    monkeypatch.setattr(script.guard, "require_ready", guard)
    monkeypatch.setattr(script.guard, "require_data", lambda: calls.append("data"))
    env = {**_ENV, "DATABRICKS_WAREHOUSE_ID": configured}
    _patch_settings(monkeypatch, script, env, space_warehouse, calls)
    cli = "pharma_load" if name == "reload_warehouses" else "pharma_dbx"
    monkeypatch.setattr(script, cli, lambda argv: calls.append(f"run {argv[0]}"))
    with pytest.raises(SystemExit, match=message):
        script.main()
    assert calls == steps


@pytest.mark.parametrize("name", ["reload_warehouses", "redeploy_genie"])
def test_a_data_refusal_stops_before_the_settings_and_any_write(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The data check runs right after the guard, so data that is not the pinned
    version stops the script before it loads settings or runs a command."""
    script = _load(monkeypatch, name)
    calls: list[str] = []

    def data() -> None:
        calls.append("data")
        sys.exit("live script refused: data")

    monkeypatch.setattr(script.guard, "require_ready", lambda: calls.append("guard"))
    monkeypatch.setattr(script.guard, "require_data", data)
    _patch_settings(monkeypatch, script, _ENV, "wh-bench", calls)
    cli = "pharma_load" if name == "reload_warehouses" else "pharma_dbx"
    monkeypatch.setattr(script, cli, lambda argv: calls.append(f"run {argv[0]}"))
    with pytest.raises(SystemExit, match="refused: data"):
        script.main()
    assert calls == ["guard", "data"]


def _manifest_args(command: str) -> list[str]:
    return [command, "--manifest", str(_MANIFEST)]


@pytest.mark.parametrize(
    ("codes", "ran", "error"),
    [
        ((0, 0, 0), ["databricks", "fabric", "verify"], None),
        ((2,), ["databricks"], "pharma-load databricks exited 2"),
        ((0, 1), ["databricks", "fabric"], "pharma-load fabric exited 1"),
        ((0, 0, 1), ["databricks", "fabric", "verify"], "pharma-load verify exited 1"),
    ],
)
def test_reload_loads_databricks_then_fabric_then_verifies_and_stops_on_a_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    codes: tuple[int, ...],
    ran: list[str],
    error: str | None,
) -> None:
    script = _load(monkeypatch, "reload_warehouses")
    monkeypatch.setattr(script.guard, "require_ready", lambda: None)
    monkeypatch.setattr(script.guard, "require_data", lambda: None)
    _patch_settings(monkeypatch, script, _ENV, "", [])
    argvs: list[list[str]] = []
    results = iter(codes)

    def pharma_load(argv: list[str]) -> int:
        argvs.append(argv)
        return next(results)

    monkeypatch.setattr(script, "pharma_load", pharma_load)
    if error is None:
        script.main()
    else:
        with pytest.raises(SystemExit, match=error) as stopped:
            script.main()
        assert stopped.value.code not in (0, None)
    assert argvs == [_manifest_args(command) for command in ran]
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ["guard passed", "warehouse wh-bench"]
    assert lines[2:] == [f"pharma-load {' '.join(a)}" for a in argvs] + (
        ["done: both warehouses loaded, verify passed"] if error is None else []
    )


_GENIE_STEP = {
    "kind": "api",
    "section": "genie",
    "phase": "knowledge",
    "method": "POST",
    "path": "/api/2.0/genie/spaces",
    "body": {
        "title": "T",
        "serialized_space": "{}",
        "warehouse_id": "{{WAREHOUSE_ID}}",
    },
    "update_method": "PATCH",
    "update_path": "/api/2.0/genie/spaces/{{GENIE_SPACE_ID}}",
}
_PLAN = {
    "metadata_sections": list(METADATA_SECTIONS),
    "steps": [
        {"kind": "sql", "section": "schemas", "phase": "build", "sql": "CREATE X"},
        {"kind": "sql", "section": "uc_comments", "phase": "metadata", "sql": "C"},
        {
            "kind": "api",
            "section": "pages",
            "phase": "knowledge",
            "method": "POST",
            "path": "/api/2.0/knowledge/pages",
            "body": {},
        },
        _GENIE_STEP,
    ],
}


def test_redeploy_runs_only_the_genie_step_of_a_plan_built_from_root_data(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    script = _load(monkeypatch, "redeploy_genie")
    monkeypatch.setattr(script.guard, "require_ready", lambda: None)
    monkeypatch.setattr(script.guard, "require_data", lambda: None)
    calls: list[str] = []
    _patch_settings(monkeypatch, script, _ENV, "wh-bench", calls)
    inputs: list[Path | None] = []

    def load_context(manifest: Path, knowledge: Path, data: Path | None) -> str:
        inputs.extend((manifest, knowledge, data))
        return "ctx"

    def build_layer(ctx: str, dev_questions: Path) -> BuiltLayer:
        inputs.append(dev_questions)
        return BuiltLayer(_PLAN, "sha256:" + "0" * 64)

    monkeypatch.setattr(dbx_cli, "load_context", load_context)
    monkeypatch.setattr(dbx_cli, "build_layer", build_layer)
    # A part deploy may drop a deploy record: keep that out of the checkout.
    monkeypatch.setattr(dbx_cli, "DEFAULT_OUT", tmp_path)
    monkeypatch.setattr(
        deploy, "workspace_client", lambda profile: _workspace("wh-bench", calls)
    )
    script.main()
    root = _LIVE.parents[1]
    assert inputs == [
        _MANIFEST,
        root / "semantic" / "shared" / "knowledge",
        _DATA,
        root / "eval" / "questions" / "dev.yaml",
    ]
    assert calls == ["settings", "sign in", "update space-1 on wh-bench"]
    lines = capsys.readouterr().out.splitlines()
    assert lines[:3] == [
        "guard passed",
        "warehouse wh-bench, Genie space space-1 on wh-bench",
        "deploying the genie section",
    ]
    assert lines[3].endswith("steps=1")
    assert lines[-1] == "done: Genie space space-1 redeployed"
