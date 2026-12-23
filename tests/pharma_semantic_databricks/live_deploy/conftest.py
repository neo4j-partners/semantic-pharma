"""Fake Databricks clients and deploy helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from databricks.sdk.errors import (
    AlreadyExists,
    DatabricksError,
    NotFound,
)
from databricks.sdk.service.dashboards import GenieListSpacesResponse, GenieSpace
from databricks.sdk.service.domains import Domain
from databricks.sdk.service.sql import (
    ServiceError,
    StatementResponse,
    StatementState,
    StatementStatus,
)
from databricks.sdk.service.tags import TagPolicy

from pharma_semantic.databricks import deploy
from pharma_settings.ownership import with_marker

WH = "wh-123"
OURS = "0123456789abcdef" * 2
OTHER = "f" * 32
PAGES = "/api/2.0/knowledge/pages"


@dataclass
class FakeStatements:
    """Each statement runs ``polls`` times before it ends. A statement that
    contains ``fail_on`` ends FAILED."""

    polls: int = 0
    fail_on: str | None = None
    executed: list[dict[str, Any]] = field(default_factory=list)
    gets: list[str] = field(default_factory=list)
    canceled: list[str] = field(default_factory=list)
    _left: dict[str, int] = field(default_factory=dict)
    _sql: dict[str, str] = field(default_factory=dict)

    def execute_statement(self, **kwargs: Any) -> StatementResponse:
        self.executed.append(kwargs)
        sid = f"st{len(self.executed)}"
        self._left[sid] = self.polls
        self._sql[sid] = kwargs["statement"]
        return self._response(sid)

    def get_statement(self, statement_id: str) -> StatementResponse:
        self.gets.append(statement_id)
        return self._response(statement_id)

    def cancel_execution(self, statement_id: str) -> None:
        self.canceled.append(statement_id)

    def _response(self, sid: str) -> StatementResponse:
        if self._left[sid] > 0:
            self._left[sid] -= 1
            status = StatementStatus(state=StatementState.RUNNING)
        elif self.fail_on and self.fail_on in self._sql[sid]:
            status = StatementStatus(
                state=StatementState.FAILED,
                error=ServiceError(message="[TABLE_OR_VIEW_NOT_FOUND] no such table"),
                sql_state="42P01",
            )
        else:
            status = StatementStatus(state=StatementState.SUCCEEDED)
        return StatementResponse(statement_id=sid, status=status)


@dataclass
class FakeGenie:
    """``pages`` is the list_spaces result, one inner list per page."""

    pages: list[list[GenieSpace]] = field(default_factory=lambda: [[]])
    created: list[dict[str, Any]] = field(default_factory=list)
    updated: list[dict[str, Any]] = field(default_factory=list)
    listed: list[str | None] = field(default_factory=list)
    details: dict[str, GenieSpace] = field(default_factory=dict)
    fetched: list[str] = field(default_factory=list)

    def get_space(self, space_id: str) -> GenieSpace:
        self.fetched.append(space_id)
        if space_id not in self.details:
            raise NotFound(f"Genie space {space_id} not found")
        return self.details[space_id]

    def list_spaces(
        self, *, page_size: int | None = None, page_token: str | None = None
    ) -> GenieListSpacesResponse:
        self.listed.append(page_token)
        i = int(page_token or 0)
        token = str(i + 1) if i + 1 < len(self.pages) else None
        return GenieListSpacesResponse(spaces=self.pages[i], next_page_token=token)

    def create_space(
        self, warehouse_id: str, serialized_space: str, **kwargs: Any
    ) -> GenieSpace:
        self.created.append(
            {"warehouse_id": warehouse_id, "serialized_space": serialized_space}
            | kwargs
        )
        return GenieSpace(space_id="new-space", title=kwargs["title"])

    def update_space(self, space_id: str, **kwargs: Any) -> GenieSpace:
        self.updated.append({"space_id": space_id} | kwargs)
        return GenieSpace(space_id=space_id, title="")


@dataclass
class FakeDomains:
    existing: dict[str, Domain] = field(default_factory=dict)
    created: list[tuple[str | None, Domain]] = field(default_factory=list)
    updated: list[tuple[str, Domain, list[str]]] = field(default_factory=list)
    fetched: list[str] = field(default_factory=list)

    def get_domain(self, name: str) -> Domain:
        self.fetched.append(name)
        if name not in self.existing:
            raise NotFound(f"{name} not found", error_code="NOT_FOUND")
        return self.existing[name]

    def create_domain(self, domain: Domain, *, domain_id: str | None = None) -> Domain:
        self.created.append((domain_id, domain))
        return domain

    def update_domain(self, name: str, domain: Domain, update_mask: Any) -> Domain:
        self.updated.append((name, domain, list(update_mask.paths)))
        return domain


@dataclass
class FakeTagPolicies:
    existing: dict[str, TagPolicy] = field(default_factory=dict)
    created: list[TagPolicy] = field(default_factory=list)
    updated: list[tuple[str, TagPolicy, str]] = field(default_factory=list)

    def get_tag_policy(self, tag_key: str) -> TagPolicy:
        if tag_key not in self.existing:
            raise NotFound(f"{tag_key} not found", error_code="NOT_FOUND")
        return self.existing[tag_key]

    def create_tag_policy(self, tag_policy: TagPolicy) -> TagPolicy:
        self.created.append(tag_policy)
        return tag_policy

    def update_tag_policy(
        self, tag_key: str, tag_policy: TagPolicy, update_mask: str
    ) -> TagPolicy:
        self.updated.append((tag_key, tag_policy, update_mask))
        return tag_policy


@dataclass
class FakeApiClient:
    """Pages: a POST of a name that exists raises AlreadyExists. ``fail`` is
    raised by every call."""

    existing: set[str] = field(default_factory=set)
    fail: DatabricksError | None = None
    calls: list[tuple[str, str, dict[str, Any] | None]] = field(default_factory=list)

    def do(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.calls.append((method, path, body))
        if self.fail is not None:
            raise self.fail
        if method == "POST" and path == PAGES and body is not None:
            if body["name"] in self.existing:
                raise AlreadyExists("page already exists", error_code="ALREADY_EXISTS")
            self.existing.add(body["name"])
        return {}


@dataclass
class FakeWorkspace:
    statement_execution: FakeStatements = field(default_factory=FakeStatements)
    genie: FakeGenie = field(default_factory=FakeGenie)
    domains: FakeDomains = field(default_factory=FakeDomains)
    tag_policies: FakeTagPolicies = field(default_factory=FakeTagPolicies)
    api_client: FakeApiClient = field(default_factory=FakeApiClient)
    config: Any = field(
        default_factory=lambda: SimpleNamespace(host="https://fake.databricks")
    )

    def call_count(self) -> int:
        return (
            len(self.statement_execution.executed)
            + len(self.genie.listed)
            + len(self.genie.fetched)
            + len(self.genie.created)
            + len(self.genie.updated)
            + len(self.domains.fetched)
            + len(self.domains.created)
            + len(self.domains.updated)
            + len(self.tag_policies.created)
            + len(self.tag_policies.updated)
            + len(self.api_client.calls)
        )


@dataclass
class FakeTime:
    now: float = 0.0
    sleeps: list[float] = field(default_factory=list)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now


def _client(
    workspace: FakeWorkspace, time: FakeTime | None = None, **variables: str
) -> deploy.LiveClient:
    time = time or FakeTime()
    return deploy.LiveClient(
        workspace,  # type: ignore[arg-type]
        {"WAREHOUSE_ID": WH} | variables,
        sleep=time.sleep,
        clock=time.clock,
        deployment_id=OURS,
    )


def _space(space_id: str, title: str = "Pharma semantic layer") -> GenieSpace:
    """A live Genie space that belongs to this deployment."""
    return GenieSpace(
        space_id=space_id, title=title, description=with_marker("old", OURS)
    )


def _sql_plan(*statements: str) -> dict[str, Any]:
    return {
        "steps": [
            {"kind": "sql", "section": "schemas", "phase": "build", "sql": s}
            for s in statements
        ]
    }


def _index(plan: dict[str, Any], section: str) -> int:
    return next(i for i, s in enumerate(plan["steps"]) if s["section"] == section)


def _genie_body(parent: str = "/Users/me") -> dict[str, Any]:
    return {
        "title": "Pharma semantic layer",
        "description": "d",
        "warehouse_id": WH,
        "parent_path": parent,
        "serialized_space": '{"version": 2}',
    }


def _call_genie(client: deploy.LiveClient, body: dict[str, Any]) -> None:
    client.call_api(
        "genie",
        "POST",
        "/api/2.0/genie/spaces",
        body,
        "PATCH",
        "/api/2.0/genie/spaces/{{GENIE_SPACE_ID}}",
    )


def _call_domain(client: deploy.LiveClient, body: dict[str, Any]) -> None:
    client.call_api(
        "domains",
        "POST",
        "/api/2.0/domains",
        body,
        "PATCH",
        f"/api/2.0/domains/{body['domain_id']}",
    )


def _call_tag_policy(client: deploy.LiveClient, body: dict[str, Any]) -> None:
    client.call_api(
        "tag_policies",
        "POST",
        "/api/2.1/tag-policies",
        body,
        "PATCH",
        f"/api/2.1/tag-policies/{body['tag_key']}",
    )


def _call_page(client: deploy.LiveClient, name: str) -> None:
    client.call_api(
        "pages",
        "POST",
        PAGES,
        {"name": name, "state": "DRAFT"},
        "PATCH",
        f"/api/2.0/knowledge/{name}",
    )
