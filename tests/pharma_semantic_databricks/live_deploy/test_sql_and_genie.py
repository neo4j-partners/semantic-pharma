"""SQL execution and Genie SDK behavior."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from databricks.sdk.errors import (
    PermissionDenied,
)
from databricks.sdk.service.dashboards import GenieAPI, GenieSpace
from databricks.sdk.service.sql import (
    ExecuteStatementRequestOnWaitTimeout,
    StatementResponse,
)

from pharma_semantic.databricks import deploy
from pharma_settings.ownership import marker, with_marker
from pharma_settings.resources import DEFAULT_NAMES

from .conftest import (
    OURS,
    WH,
    FakeGenie,
    FakeStatements,
    FakeTime,
    FakeWorkspace,
    _call_genie,
    _client,
    _genie_body,
    _index,
    _space,
    _sql_plan,
)


def test_sql_succeeds_after_polling_with_bounded_backoff() -> None:
    ws = FakeWorkspace(statement_execution=FakeStatements(polls=6))
    time = FakeTime()
    _client(ws, time).execute_sql("schemas", "CREATE SCHEMA IF NOT EXISTS x")
    call = ws.statement_execution.executed[0]
    assert call["warehouse_id"] == WH
    assert call["wait_timeout"] == "50s"
    assert call["on_wait_timeout"] is ExecuteStatementRequestOnWaitTimeout.CONTINUE
    assert ws.statement_execution.gets == ["st1"] * 6
    assert time.sleeps == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]


def test_sql_that_never_ends_is_canceled() -> None:
    ws = FakeWorkspace(statement_execution=FakeStatements(polls=10_000))
    client = _client(ws)
    client.statement_timeout = 60.0
    with pytest.raises(deploy.DeployError, match="did not finish in 60s"):
        client.execute_sql("schemas", "SELECT 1")
    assert ws.statement_execution.canceled == ["st1"]


def test_sql_failure_names_the_step_and_the_server_message() -> None:
    ws = FakeWorkspace(statement_execution=FakeStatements(polls=1, fail_on="bad"))
    plan = _sql_plan("SELECT 1", "COMMENT ON TABLE bad IS 'x'\n-- second line")
    with pytest.raises(deploy.DeployError) as err:
        deploy.run(plan, _client(ws))
    message = str(err.value)
    assert message.startswith("step 1 [schemas] COMMENT ON TABLE bad IS 'x':")
    assert "second line" not in message
    assert "FAILED" in message
    assert "TABLE_OR_VIEW_NOT_FOUND" in message
    assert "42P01" in message


def test_sdk_error_is_chained_into_a_deploy_error() -> None:
    ws = FakeWorkspace()

    def boom(**kwargs: Any) -> StatementResponse:
        raise PermissionDenied("no USE on warehouse", error_code="PERMISSION_DENIED")

    ws.statement_execution.execute_statement = boom  # type: ignore[method-assign]
    with pytest.raises(deploy.DeployError) as err:
        deploy.run(_sql_plan("SELECT 1"), _client(ws))
    assert "step 0 [schemas] SELECT 1" in str(err.value)
    assert "PermissionDenied" in str(err.value)
    assert isinstance(err.value.__cause__, deploy.DeployError)
    assert isinstance(err.value.__cause__.__cause__, PermissionDenied)


def test_deploy_stops_at_the_first_failed_step() -> None:
    ws = FakeWorkspace(statement_execution=FakeStatements(fail_on="bad"))
    plan = _sql_plan("SELECT 1", "SELECT bad", "SELECT 3")
    with pytest.raises(deploy.DeployError, match="step 1"):
        deploy.run(plan, _client(ws))
    assert [c["statement"] for c in ws.statement_execution.executed] == [
        "SELECT 1",
        "SELECT bad",
    ]


def test_missing_warehouse_fails_before_any_call() -> None:
    ws = FakeWorkspace()
    with pytest.raises(deploy.DeployError, match="WAREHOUSE_ID"):
        deploy.LiveClient(ws, {})  # type: ignore[arg-type]
    with pytest.raises(deploy.DeployError, match="WAREHOUSE_ID"):
        deploy.LiveClient(ws, {"WAREHOUSE_ID": ""})  # type: ignore[arg-type]
    assert ws.call_count() == 0


# Genie


def test_genie_is_created_when_no_space_matches() -> None:
    other = GenieSpace(space_id="x", title="Another space")
    ws = FakeWorkspace(genie=FakeGenie(pages=[[other]]))
    client = _client(ws)
    _call_genie(client, _genie_body())
    assert ws.genie.updated == []
    assert ws.genie.created == [
        {
            "warehouse_id": WH,
            "serialized_space": '{"version": 2}',
            "title": "Pharma semantic layer",
            "description": with_marker("d", OURS),
            "parent_path": "/Users/me",
        }
    ]
    assert (client.genie_space_id, client.genie_action) == ("new-space", "created")


def test_genie_space_id_variable_updates_that_space() -> None:
    ws = FakeWorkspace(genie=FakeGenie(details={"given": _space("given")}))
    client = _client(ws, GENIE_SPACE_ID="given")
    _call_genie(client, _genie_body())
    assert ws.genie.listed == []
    assert ws.genie.created == []
    [update] = ws.genie.updated
    assert update["space_id"] == "given"
    assert update["serialized_space"] == '{"version": 2}'
    assert update["warehouse_id"] == WH
    assert update["description"] == with_marker("d", OURS)
    assert (client.genie_space_id, client.genie_action) == ("given", "updated")


@dataclass
class RecordingApi:
    """Stands in for the SDK ``ApiClient`` under a real ``GenieAPI``."""

    _cfg: SimpleNamespace = field(
        default_factory=lambda: SimpleNamespace(workspace_id=None)
    )
    calls: list[tuple[str, str, dict[str, Any] | None]] = field(default_factory=list)

    def do(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        query: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.calls.append((method, path, body))
        return {"space_id": path.rsplit("/", 1)[-1], "description": marker(OURS)}


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def test_genie_update_request_carries_no_title(plan: dict[str, Any]) -> None:
    raw = plan["steps"][_index(plan, "genie")]["body"]
    title = raw["title"]
    api = RecordingApi()
    ws = FakeWorkspace()
    ws.genie = GenieAPI(api)  # type: ignore[assignment,no-untyped-call]
    request = deploy.substitute(raw, {"WAREHOUSE_ID": WH})
    _call_genie(_client(ws, GENIE_SPACE_ID="given"), request)
    [(read, _, _), (method, path, body)] = api.calls
    assert read == "GET"
    assert (method, path) == ("PATCH", "/api/2.0/genie/spaces/given")
    assert body is not None
    assert sorted(body) == ["description", "serialized_space", "warehouse_id"]
    space = json.loads(body["serialized_space"])
    assert title not in [*_strings(body), *_strings(space)]
    levels = [space, *(v for v in space.values() if isinstance(v, dict))]
    assert {"title", "display_name"}.isdisjoint(k for d in levels for k in d)


def test_genie_space_found_by_title_and_path_is_updated() -> None:
    title = "Pharma semantic layer"
    pages = [
        [
            GenieSpace(space_id="a", title="Other"),
            GenieSpace(space_id="b", title=title, parent_path="/Users/someone"),
        ],
        [GenieSpace(space_id="c", title=title, parent_path="/Workspace/Users/me/")],
    ]
    ws = FakeWorkspace(genie=FakeGenie(pages=pages, details={"c": _space("c")}))
    client = _client(ws)
    _call_genie(client, _genie_body())
    assert ws.genie.listed == [None, "1"]
    assert [u["space_id"] for u in ws.genie.updated] == ["c"]
    assert "title" not in ws.genie.updated[0]
    assert ws.genie.created == []
    assert client.genie_space_id == "c"


def test_default_genie_deploy_accepts_a_single_title_without_listed_parent() -> None:
    existing = GenieSpace(space_id="default-space", title=DEFAULT_NAMES.genie_title)
    details = {"default-space": _space("default-space")}
    ws = FakeWorkspace(genie=FakeGenie(pages=[[existing]], details=details))
    _call_genie(_client(ws), _genie_body())
    assert [call["space_id"] for call in ws.genie.updated] == ["default-space"]
    assert ws.genie.created == []


def test_two_spaces_with_the_title_need_an_explicit_id() -> None:
    title = "Pharma semantic layer"
    spaces = [GenieSpace(space_id=i, title=title) for i in ("a", "b")]
    ws = FakeWorkspace(genie=FakeGenie(pages=[spaces]))
    with pytest.raises(deploy.DeployError, match="GENIE_SPACE_ID"):
        _call_genie(_client(ws), _genie_body())
    assert ws.genie.created == ws.genie.updated == []
