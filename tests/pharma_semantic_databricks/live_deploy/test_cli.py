"""Deploy preflight and CLI targeting against fake clients."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from databricks.sdk.service.dashboards import GenieSpace

from pharma_semantic.databricks import deploy
from pharma_semantic.databricks.cli import main
from pharma_semantic.databricks.common import CompileError
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR
from pharma_settings.ownership import DEPLOYMENT_ID_VAR, marker
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

from ..conftest import DEV_QUESTIONS, FIXTURES
from .conftest import (
    OURS,
    WH,
    FakeWorkspace,
    _index,
    _space,
)


def test_section_and_step_filters(plan: dict[str, Any]) -> None:
    domains = deploy.select_steps(plan, section="domains")
    assert len(domains) == 7
    assert {s["section"] for _, s in domains} == {"domains"}
    index = _index(plan, "pages")
    assert deploy.select_steps(plan, step=index) == [(index, plan["steps"][index])]
    abac = _index(plan, "governance_abac")
    with pytest.raises(CompileError, match="no plan steps"):
        deploy.select_steps(plan, step=abac)
    with pytest.raises(CompileError, match=r"--section"):
        deploy.select_steps(plan, section="nothing")
    with pytest.raises(CompileError, match=r"--step"):
        deploy.select_steps(plan, step=len(plan["steps"]))


def test_live_preflight_lists_missing_variables(plan: dict[str, Any]) -> None:
    pages = deploy.select_steps(plan, section="pages")
    with pytest.raises(deploy.DeployError) as err:
        deploy.check_live(pages, {})
    assert "--var PAGE_OWNER_ID=" in str(err.value)
    assert "--var WAREHOUSE_ID=" in str(err.value)
    genie = deploy.select_steps(plan, section="genie")
    deploy.check_live(genie, {"WAREHOUSE_ID": WH, "PARENT_PATH": "/Users/me"})


# CLI


@pytest.fixture
def fake_workspace(monkeypatch: pytest.MonkeyPatch) -> FakeWorkspace:
    ws = FakeWorkspace()
    profiles: list[str | None] = []

    def factory(profile: str | None) -> FakeWorkspace:
        profiles.append(profile)
        return ws

    monkeypatch.setattr(deploy, "workspace_client", factory)
    monkeypatch.setenv(DEPLOYMENT_ID_VAR, OURS)
    ws.profiles = profiles  # type: ignore[attr-defined]
    return ws


def test_cli_missing_warehouse_fails_before_the_client_is_built(
    compiled: Path, fake_workspace: FakeWorkspace, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["deploy", "--plan", str(compiled / "deploy_plan.json")])
    assert code == 2
    assert "WAREHOUSE_ID" in capsys.readouterr().err
    assert fake_workspace.profiles == []  # type: ignore[attr-defined]
    assert fake_workspace.call_count() == 0


def test_cli_bad_input_exits_config(
    compiled: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = str(compiled / "deploy_plan.json")
    assert main(["deploy", "--plan", plan, "--dry-run", "--var", "NOEQUALS"]) == 2
    assert "--var needs KEY=VALUE" in capsys.readouterr().err
    assert main(["deploy", "--plan", plan + ".missing", "--dry-run"]) == 2


def test_cli_exits_non_zero_on_a_failed_step(
    compiled: Path, fake_workspace: FakeWorkspace, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_workspace.statement_execution.fail_on = "CREATE SCHEMA"
    plan = str(compiled / "deploy_plan.json")
    argv = ["deploy", "--plan", plan, "--var", f"WAREHOUSE_ID={WH}"]
    code = main([*argv, "--step", "0", "--profile", "dev"])
    assert code == 1
    captured = capsys.readouterr()
    assert "host=https://fake.databricks" in captured.out
    assert f"warehouse={WH}" in captured.out
    assert "steps=1" in captured.out
    assert "pharma-dbx: step 0 [schemas] CREATE SCHEMA" in captured.err
    assert fake_workspace.profiles == ["dev"]  # type: ignore[attr-defined]
    assert len(fake_workspace.statement_execution.executed) == 1


def test_cli_prints_the_genie_space_id(
    compiled: Path, fake_workspace: FakeWorkspace, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = str(compiled / "deploy_plan.json")
    code = main(
        [
            "deploy",
            "--plan",
            plan,
            "--section",
            "genie",
            "--var",
            f"WAREHOUSE_ID={WH}",
            "--var",
            "PARENT_PATH=/Users/me",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "phase=all section=genie steps=1" in out
    assert "Genie space created: new-space" in out
    assert "--var GENIE_SPACE_ID=new-space" in out
    [created] = fake_workspace.genie.created
    assert json.loads(created["serialized_space"])["version"] == 2


@pytest.mark.parametrize("override", [None, "cli-space"])
def test_cli_genie_uses_configured_space_id(
    compiled: Path,
    fake_workspace: FakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    override: str | None,
) -> None:
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", WH)
    monkeypatch.delenv("GENIE_PARENT_PATH", raising=False)
    monkeypatch.setenv("PHARMA_GENIE_SPACE_ID", "configured-space")
    plan_path = str(compiled / "deploy_plan.json")
    args = ["deploy", "--plan", plan_path, "--section", "genie"]
    if override:
        args.extend(["--var", f"GENIE_SPACE_ID={override}"])
    target = override or "configured-space"
    fake_workspace.genie.details[target] = _space(target)
    assert main(args) == 0
    assert fake_workspace.genie.listed == []
    assert set(fake_workspace.genie.fetched) == {target}
    assert fake_workspace.genie.created == []
    assert [call["space_id"] for call in fake_workspace.genie.updated] == [target]


def test_live_genie_section_writes_only_the_configured_space(
    fake_workspace: FakeWorkspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        pytest.fail("the genie section listed or created a space")

    monkeypatch.setattr(fake_workspace.genie, "list_spaces", refuse)
    monkeypatch.setattr(fake_workspace.genie, "create_space", refuse)
    fake_workspace.genie.details["configured-space"] = _space("configured-space")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", WH)
    monkeypatch.setenv("PHARMA_GENIE_SPACE_ID", "configured-space")
    monkeypatch.delenv("GENIE_PARENT_PATH", raising=False)
    inputs = ["--manifest", str(FIXTURES / "manifest.json"), "--data", str(FIXTURES)]
    inputs += ["--knowledge", str(DEFAULT_KNOWLEDGE_DIR.resolve())]
    inputs += ["--dev-questions", str(DEV_QUESTIONS)]
    # A manifest deploy keeps its record under the working folder: keep it here.
    monkeypatch.chdir(tmp_path)
    assert main(["deploy", *inputs, "--section", "genie"]) == 0
    assert fake_workspace.genie.listed == []
    assert [c["space_id"] for c in fake_workspace.genie.updated] == ["configured-space"]
    # The check before the first step and the check in the step each read once.
    assert fake_workspace.genie.fetched == ["configured-space"] * 2
    assert fake_workspace.call_count() == 3


@pytest.mark.parametrize(
    ("env", "flag", "owner"),
    [
        ("owner-123", None, "owner-123"),
        ("owner-123", "owner-456", "owner-456"),
        (None, None, None),
    ],
)
def test_cli_pages_owner_from_env_or_flag(
    compiled: Path,
    fake_workspace: FakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    env: str | None,
    flag: str | None,
    owner: str | None,
) -> None:
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", WH)
    if env:
        monkeypatch.setenv("PHARMA_PAGE_OWNER_ID", env)
    else:
        monkeypatch.delenv("PHARMA_PAGE_OWNER_ID", raising=False)
    plan_path = str(compiled / "deploy_plan.json")
    args = ["deploy", "--plan", plan_path, "--section", "pages"]
    if flag:
        args.extend(["--var", f"PAGE_OWNER_ID={flag}"])

    code = main(args)

    if owner is None:
        assert code == 2
        assert "live deploy needs --var PAGE_OWNER_ID=..." in capsys.readouterr().err
        assert fake_workspace.call_count() == 0
    else:
        assert code == 0
        posts = [b for m, _, b in fake_workspace.api_client.calls if m == "POST"]
        assert posts
        assert {tuple(b["owner_ids"]) for b in posts if b} == {(owner,)}


def _renamed_genie_plan(
    plan: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, title: str
) -> Path:
    settings = {
        "PHARMA_DBX_SEMANTIC_CATALOG": "pilot_layer",
        "PHARMA_GENIE_SPACE_TITLE": title,
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", WH)
    genie = plan["steps"][_index(plan, "genie")]
    renamed_plan = {
        **plan,
        "catalog_prerequisite": settings["PHARMA_DBX_SEMANTIC_CATALOG"],
        "metadata_scope": settings["PHARMA_DBX_SEMANTIC_CATALOG"],
        "resource_names": ResourceNames.from_env(settings).compiled_settings(),
        "steps": [{**genie, "body": {**genie["body"], "title": title}}],
    }
    path = tmp_path / "renamed_plan.json"
    path.write_text(json.dumps(renamed_plan))
    return path


@pytest.mark.parametrize(
    ("title", "listed_parent", "expected_action"),
    [
        (DEFAULT_NAMES.genie_title, None, "refused"),
        (DEFAULT_NAMES.genie_title, "/Users/me", "refused"),
        ("Pilot Genie", None, "refused"),
        ("Pilot Genie", "/Workspace/Users/me/", "updated"),
        (DEFAULT_NAMES.genie_title, "/Users/someone", "created"),
    ],
)
def test_cli_renamed_deploy_checks_implicit_genie_target(
    plan: dict[str, Any],
    tmp_path: Path,
    fake_workspace: FakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    title: str,
    listed_parent: str | None,
    expected_action: str,
) -> None:
    path = _renamed_genie_plan(plan, tmp_path, monkeypatch, title)
    monkeypatch.setenv("GENIE_PARENT_PATH", "/Users/me")
    monkeypatch.delenv("PHARMA_GENIE_SPACE_ID", raising=False)
    listed = GenieSpace(
        space_id="listed",
        title=title,
        parent_path=listed_parent,
        description=marker(OURS),
    )
    fake_workspace.genie.pages = [[listed]]
    fake_workspace.genie.details["listed"] = listed

    code = main(["deploy", "--plan", str(path), "--section", "genie"])

    if expected_action == "refused":
        assert code != 0
        assert "GENIE_SPACE_ID" in capsys.readouterr().err
        assert fake_workspace.genie.created == fake_workspace.genie.updated == []
    else:
        assert code == 0
        assert f"Genie space {expected_action}" in capsys.readouterr().out
        assert len(fake_workspace.genie.created) == int(expected_action == "created")
        if expected_action == "updated":
            assert set(fake_workspace.genie.fetched) == {"listed"}
            assert [call["space_id"] for call in fake_workspace.genie.updated] == [
                "listed"
            ]
        else:
            assert fake_workspace.genie.updated == []


@pytest.mark.parametrize(
    ("title", "parent", "actual_title", "actual_parent", "error"),
    [
        ("Pilot Genie", "/pilot", DEFAULT_NAMES.genie_title, "/main", "title"),
        ("Pilot Genie", "/pilot", "Pilot Genie", "/main", "parent"),
        ("Pilot Genie", "/pilot", "Pilot Genie", None, "parent"),
        (
            DEFAULT_NAMES.genie_title,
            None,
            DEFAULT_NAMES.genie_title,
            "/main",
            "default title",
        ),
        (
            DEFAULT_NAMES.genie_title,
            "/pilot",
            DEFAULT_NAMES.genie_title,
            "/Workspace/pilot/",
            None,
        ),
        ("Pilot Genie", None, "Pilot Genie", None, None),
        ("Pilot Genie", "/pilot", None, None, "not found"),
    ],
)
def test_cli_renamed_deploy_verifies_configured_genie_id(
    plan: dict[str, Any],
    tmp_path: Path,
    fake_workspace: FakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    title: str,
    parent: str | None,
    actual_title: str | None,
    actual_parent: str | None,
    error: str | None,
) -> None:
    path = _renamed_genie_plan(plan, tmp_path, monkeypatch, title)
    monkeypatch.setenv("PHARMA_GENIE_SPACE_ID", "configured-space")
    if parent:
        monkeypatch.setenv("GENIE_PARENT_PATH", parent)
    else:
        monkeypatch.delenv("GENIE_PARENT_PATH", raising=False)
    if actual_title:
        fake_workspace.genie.details["configured-space"] = GenieSpace(
            space_id="configured-space",
            title=actual_title,
            parent_path=actual_parent,
            description=marker(OURS),
        )

    code = main(["deploy", "--plan", str(path), "--section", "genie"])

    assert set(fake_workspace.genie.fetched) == {"configured-space"}
    assert fake_workspace.genie.listed == []
    assert fake_workspace.genie.created == []
    if error:
        assert code == 1
        assert error in capsys.readouterr().err
        assert fake_workspace.genie.updated == []
    else:
        assert code == 0
        assert [call["space_id"] for call in fake_workspace.genie.updated] == [
            "configured-space"
        ]


def test_cli_dry_run_honours_the_step_filter(
    plan: dict[str, Any], compiled: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index = _index(plan, "domains")
    path = str(compiled / "deploy_plan.json")
    assert main(["deploy", "--dry-run", "--plan", path, "--step", str(index)]) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "# [domains] POST /api/2.0/domains "
        f"(PATCH {plan['steps'][index]['update_path']} when it exists)",
        "# Its ownership is not checked. If it exists, a live deploy requires "
        "[semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>] in its description.",
    ]
    assert "# 1 steps" in captured.err


# The deploy record arm D's run checks


ALL_VARS = [f"WAREHOUSE_ID={WH}", "PARENT_PATH=/Users/me", "PAGE_OWNER_ID=owner-1"]
OTHER_LAYER = '{"layer_snapshot": "sha256:' + "0" * 64 + '"}'


@pytest.fixture
def layer(compiled: Path, tmp_path: Path) -> Path:
    """A copy of the compiled layer, so a deploy record stays in this test."""
    out = tmp_path / "layer"
    shutil.copytree(compiled, out)
    return out


def _deploy(layer: Path, *extra: str) -> int:
    variables = [arg for value in ALL_VARS for arg in ("--var", value)]
    return main(
        ["deploy", "--plan", str(layer / "deploy_plan.json"), *variables, *extra]
    )


def _record(layer: Path) -> dict[str, Any] | None:
    path = layer / "deployed.json"
    return json.loads(path.read_text()) if path.is_file() else None


def _compiled_snapshot(layer: Path) -> str:
    snapshot: str = json.loads((layer / "snapshot.json").read_text())["layer_snapshot"]
    return snapshot


def test_a_live_deploy_records_the_layer_it_applied(
    layer: Path, fake_workspace: FakeWorkspace
) -> None:
    assert _deploy(layer) == 0
    assert _record(layer) == {"layer_snapshot": _compiled_snapshot(layer)}


def test_a_dry_run_records_nothing(layer: Path) -> None:
    assert main(["deploy", "--dry-run", "--plan", str(layer / "deploy_plan.json")]) == 0
    assert _record(layer) is None


def test_a_part_deploy_keeps_the_record_of_its_own_layer(
    layer: Path, fake_workspace: FakeWorkspace
) -> None:
    assert _deploy(layer) == 0
    assert _deploy(layer, "--only", "metadata") == 0
    assert _record(layer) == {"layer_snapshot": _compiled_snapshot(layer)}


@pytest.mark.parametrize(
    ("extra", "fail_on", "code"),
    [
        (["--only", "metadata"], None, 0),
        (["--step", "0"], None, 0),
        ([], "CREATE SCHEMA", 1),
    ],
    ids=["part deploy", "one step", "failed deploy"],
)
def test_a_deploy_drops_the_record_of_another_layer(
    layer: Path,
    fake_workspace: FakeWorkspace,
    extra: list[str],
    fail_on: str | None,
    code: int,
) -> None:
    """The live layer is no longer the recorded one, and not yet all this one."""
    (layer / "deployed.json").write_text(OTHER_LAYER)
    fake_workspace.statement_execution.fail_on = fail_on
    assert _deploy(layer, *extra) == code
    assert _record(layer) is None


def test_a_plan_without_its_compiled_layer_drops_the_record(
    layer: Path, fake_workspace: FakeWorkspace
) -> None:
    """Without snapshot.json the deploy cannot say which layer it applied."""
    (layer / "deployed.json").write_text(OTHER_LAYER)
    (layer / "snapshot.json").unlink()
    assert _deploy(layer) == 0
    assert _record(layer) is None


def test_a_manifest_deploy_records_its_layer_where_the_run_reads(
    compiled: Path,
    fake_workspace: FakeWorkspace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = ["--manifest", str(FIXTURES / "manifest.json"), "--data", str(FIXTURES)]
    inputs += ["--knowledge", str(DEFAULT_KNOWLEDGE_DIR.resolve())]
    inputs += ["--dev-questions", str(DEV_QUESTIONS)]
    variables = [arg for value in ALL_VARS for arg in ("--var", value)]
    monkeypatch.chdir(tmp_path)
    assert main(["deploy", *inputs, *variables]) == 0
    assert _record(tmp_path / "data/semantic/databricks") == {
        "layer_snapshot": _compiled_snapshot(compiled)
    }


def test_a_stale_plan_is_not_deployed(
    layer: Path, fake_workspace: FakeWorkspace, capsys: pytest.CaptureFixture[str]
) -> None:
    """A plan whose SQL differs from its snapshot.json matches no compiled layer."""
    (layer / "deployed.json").write_text(OTHER_LAYER)
    path = layer / "deploy_plan.json"
    plan = json.loads(path.read_text())
    step = next(s for s in plan["steps"] if s["section"] == "functions")
    step["sql"] += "\n-- edited after compile"
    path.write_text(json.dumps(plan))
    assert _deploy(layer) == 2
    assert "is stale" in capsys.readouterr().err
    assert fake_workspace.call_count() == 0
    assert _record(layer) == json.loads(OTHER_LAYER)
