"""A live deploy updates only the domains and the Genie space it owns."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pytest
from databricks.sdk.errors import PermissionDenied
from databricks.sdk.service.dashboards import GenieSpace
from databricks.sdk.service.domains import Domain

from pharma_semantic.databricks import deploy
from pharma_semantic.databricks.cli import main
from pharma_semantic.databricks.deploy_live import has_owner
from pharma_semantic.databricks.pages import MAX_DOMAIN_DESCRIPTION, TAG_POLICY_PATH
from pharma_settings.ownership import DEPLOYMENT_ID_VAR, marker, with_marker

from .conftest import (
    OTHER,
    OURS,
    WH,
    FakeDomains,
    FakeWorkspace,
    _call_domain,
    _call_genie,
    _client,
    _genie_body,
)

NOT_OURS = [
    pytest.param(with_marker("Text.", OTHER), "does not belong", id="not owned"),
    pytest.param("Text.", "no ownership marker", id="no marker"),
    pytest.param(None, "no ownership marker", id="no description"),
    pytest.param(
        "Text. [semantic-pharma deployment=]", "malformed", id="malformed marker"
    ),
]
DOMAIN = {"domain_id": "demand", "tag_key": "pharma_domain_demand", "description": "D."}
RECORD = '{"layer_snapshot": "sha256:' + "0" * 64 + '"}'


def _domain(description: str | None) -> Domain:
    return Domain(tag_key="pharma_domain_demand", description=description)


def _denied(*_: object, **__: object) -> NoReturn:
    raise PermissionDenied("no access", error_code="PERMISSION_DENIED")


def _writes(ws: FakeWorkspace) -> int:
    """Every call that changes something, on any fake."""
    return (
        len(ws.statement_execution.executed)
        + len(ws.genie.created)
        + len(ws.genie.updated)
        + len(ws.domains.created)
        + len(ws.domains.updated)
        + len(ws.tag_policies.created)
        + len(ws.tag_policies.updated)
        + len(ws.api_client.calls)
    )


# One step


@pytest.mark.parametrize(("description", "reason"), NOT_OURS)
def test_a_domain_that_is_not_ours_is_not_updated(
    description: str | None, reason: str
) -> None:
    ws = FakeWorkspace()
    ws.domains.existing["domains/demand"] = _domain(description)
    with pytest.raises(deploy.DeployError, match=reason) as caught:
        _call_domain(_client(ws), DOMAIN)
    assert "domain demand" in str(caught.value)
    assert _writes(ws) == 0


def test_a_domain_that_cannot_be_read_is_not_created() -> None:
    ws = FakeWorkspace()
    ws.domains.get_domain = _denied  # type: ignore[method-assign]
    with pytest.raises(deploy.DeployError, match="get domain demand failed"):
        _call_domain(_client(ws), DOMAIN)
    assert _writes(ws) == 0


@pytest.mark.parametrize(("description", "reason"), NOT_OURS)
def test_a_genie_space_that_is_not_ours_is_not_updated(
    description: str | None, reason: str
) -> None:
    ws = FakeWorkspace()
    ws.genie.details["given"] = GenieSpace(
        space_id="given", title="T", description=description
    )
    with pytest.raises(deploy.DeployError, match=reason) as caught:
        _call_genie(_client(ws, GENIE_SPACE_ID="given"), _genie_body())
    assert "Genie space 'given'" in str(caught.value)
    assert _writes(ws) == 0


def test_a_space_found_by_title_is_checked_too() -> None:
    ws = FakeWorkspace()
    title = _genie_body()["title"]
    ws.genie.pages = [[GenieSpace(space_id="found", title=title)]]
    ws.genie.details["found"] = GenieSpace(
        space_id="found", title=title, description=marker(OTHER)
    )
    with pytest.raises(deploy.DeployError, match="does not belong"):
        _call_genie(_client(ws), _genie_body())
    assert _writes(ws) == 0


def test_a_genie_space_that_cannot_be_read_is_not_updated() -> None:
    ws = FakeWorkspace()
    ws.genie.get_space = _denied  # type: ignore[method-assign]
    with pytest.raises(deploy.DeployError, match="PermissionDenied"):
        _call_genie(_client(ws, GENIE_SPACE_ID="given"), _genie_body())
    assert _writes(ws) == 0


def test_a_configured_space_that_is_missing_is_not_replaced_by_a_new_one() -> None:
    ws = FakeWorkspace()
    with pytest.raises(deploy.DeployError, match="given not found"):
        _call_genie(_client(ws, GENIE_SPACE_ID="given"), _genie_body())
    assert _writes(ws) == 0


@pytest.mark.parametrize(
    "call",
    [
        lambda client: _call_domain(client, DOMAIN),
        lambda client: _call_genie(client, _genie_body()),
    ],
    ids=["domain", "genie"],
)
def test_nothing_is_created_without_a_deployment_id(
    call: Callable[[deploy.LiveClient], None],
) -> None:
    ws = FakeWorkspace()
    client = _client(ws)
    client.deployment_id = None
    with pytest.raises(deploy.DeployConfigError, match=DEPLOYMENT_ID_VAR):
        call(client)
    assert _writes(ws) == 0


def test_a_second_deploy_finds_its_own_domain_unchanged() -> None:
    ws = FakeWorkspace()
    client = _client(ws)
    _call_domain(client, DOMAIN)
    [(_, created)] = ws.domains.created
    ws.domains.existing["domains/demand"] = created
    _call_domain(client, DOMAIN)
    assert len(ws.domains.created) == 1
    assert ws.domains.updated == []


def test_the_marker_counts_toward_the_description_limit() -> None:
    room = MAX_DOMAIN_DESCRIPTION - len(with_marker("", OURS))
    ws = FakeWorkspace()
    _call_domain(_client(ws), DOMAIN | {"description": "x" * room})
    assert len(ws.domains.created) == 1
    with pytest.raises(deploy.DeployError, match=r"domain demand.* over 4096"):
        _call_domain(_client(ws), DOMAIN | {"description": "x" * (room + 1)})
    assert len(ws.domains.created) == 1


def test_every_compiled_domain_has_room_for_the_marker(plan: dict[str, Any]) -> None:
    ws = FakeWorkspace()
    steps = deploy.select_steps(plan, section="domains")
    deploy.check_owners(steps, _client(ws), {})
    assert len(ws.domains.fetched) == len(steps) == 7
    assert _writes(ws) == 0


def test_a_tag_policy_has_no_marker_in_any_section() -> None:
    assert has_owner("domains", "/api/2.0/domains")
    assert not has_owner("domains", TAG_POLICY_PATH)


def test_the_first_check_reads_the_target_with_its_variables_filled() -> None:
    ws = FakeWorkspace()
    ws.domains.existing["domains/demand"] = _domain("Text.")
    step = {
        "kind": "api",
        "section": "domains",
        "path": "/api/2.0/domains",
        "body": DOMAIN | {"domain_id": "{{WHICH}}"},
    }
    with pytest.raises(deploy.DeployError, match="domain demand"):
        deploy.check_owners([(0, step)], _client(ws), {"WHICH": "demand"})


def test_a_new_genie_space_is_refused_at_the_first_check_without_an_id() -> None:
    client = _client(FakeWorkspace())
    client.deployment_id = None
    with pytest.raises(deploy.DeployConfigError, match=DEPLOYMENT_ID_VAR):
        client.check_target("genie", _genie_body())


# The whole command


@pytest.fixture
def workspace(monkeypatch: pytest.MonkeyPatch) -> FakeWorkspace:
    ws = FakeWorkspace()
    monkeypatch.setattr(deploy, "workspace_client", lambda _: ws)
    monkeypatch.setenv(DEPLOYMENT_ID_VAR, OURS)
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", WH)
    monkeypatch.setenv("GENIE_PARENT_PATH", "/Users/me")
    monkeypatch.setenv("PHARMA_PAGE_OWNER_ID", "owner-1")
    return ws


@pytest.fixture
def plan_path(plan: dict[str, Any], tmp_path: Path) -> Path:
    """The compiled plan next to the record of an earlier deploy."""
    path = tmp_path / "deploy_plan.json"
    path.write_text(json.dumps(plan))
    (tmp_path / "deployed.json").write_text(RECORD)
    return path


def _domain_names(plan: dict[str, Any]) -> list[str]:
    return [
        f"domains/{step['body']['domain_id']}"
        for step in plan["steps"]
        if step["section"] == "domains"
    ]


def test_a_whole_deploy_checks_every_target_before_its_first_step(
    plan: dict[str, Any],
    plan_path: Path,
    workspace: FakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first, *_, last = _domain_names(plan)
    workspace.domains.existing = {
        first: _domain(marker(OURS)),
        last: _domain(marker(OTHER)),
    }
    monkeypatch.setenv("PHARMA_GENIE_SPACE_ID", "given")
    workspace.genie.details["given"] = GenieSpace(space_id="given", title="T")

    assert main(["deploy", "--plan", str(plan_path)]) == 1

    err = capsys.readouterr().err
    assert f"domain {last.removeprefix('domains/')} does not belong" in err
    assert "Genie space 'given'" in err
    assert first not in err
    assert "Nothing was changed." in err
    assert _writes(workspace) == 0
    assert (plan_path.parent / "deployed.json").read_text() == RECORD


def test_a_failed_read_stops_the_deploy_before_its_first_step(
    plan_path: Path, workspace: FakeWorkspace, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace.domains.get_domain = _denied  # type: ignore[method-assign]
    assert main(["deploy", "--plan", str(plan_path)]) == 1
    err = capsys.readouterr().err
    assert "PermissionDenied" in err
    assert "Nothing was changed." in err
    assert _writes(workspace) == 0


@pytest.mark.parametrize("section", ["domains", "genie"])
def test_a_live_deploy_needs_a_valid_deployment_id(
    plan_path: Path,
    workspace: FakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    section: str,
) -> None:
    for value in ("", "not-an-id"):
        monkeypatch.setenv(DEPLOYMENT_ID_VAR, value)
        assert main(["deploy", "--plan", str(plan_path), "--section", section]) == 2
        assert DEPLOYMENT_ID_VAR in capsys.readouterr().err
    assert workspace.call_count() == 0


def test_steps_without_a_marked_target_need_no_deployment_id(
    plan_path: Path, workspace: FakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(DEPLOYMENT_ID_VAR)
    assert main(["deploy", "--plan", str(plan_path), "--only", "metadata"]) == 0
    assert workspace.domains.fetched == workspace.genie.fetched == []


def test_a_domain_that_changes_hands_after_the_first_check_is_not_updated(
    plan: dict[str, Any],
    plan_path: Path,
    workspace: FakeWorkspace,
    capsys: pytest.CaptureFixture[str],
) -> None:
    name = _domain_names(plan)[0]

    class ChangesHands(FakeDomains):
        def get_domain(self, name: str) -> Domain:
            domain = super().get_domain(name)
            self.existing[name] = _domain(marker(OTHER))
            return domain

    workspace.domains = ChangesHands(existing={name: _domain(marker(OURS))})
    assert main(["deploy", "--plan", str(plan_path), "--section", "domains"]) == 1
    assert "does not belong" in capsys.readouterr().err
    assert _writes(workspace) == 0


def test_a_dry_run_reads_nothing_and_names_the_marker_for_each_target(
    plan_path: Path,
    workspace: FakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv(DEPLOYMENT_ID_VAR)
    assert main(["deploy", "--dry-run", "--plan", str(plan_path)]) == 0
    out = capsys.readouterr().out
    assert out.count(marker("<PHARMA_DEPLOYMENT_ID>")) == 8
    assert workspace.call_count() == 0
