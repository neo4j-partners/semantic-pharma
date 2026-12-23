"""Deploy behavior for Domains, governed tags and Pages."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from databricks.sdk.errors import (
    AlreadyExists,
    PermissionDenied,
)
from databricks.sdk.service.domains import Domain
from databricks.sdk.service.tags import TagPolicy, Value

from pharma_semantic.databricks import deploy
from pharma_settings.ownership import with_marker

from .conftest import (
    OURS,
    PAGES,
    FakeApiClient,
    FakeDomains,
    FakeTagPolicies,
    FakeWorkspace,
    _call_domain,
    _call_page,
    _call_tag_policy,
    _client,
    _index,
)


def _domain_body(description: str = "Weekly demand.") -> dict[str, Any]:
    return {
        "domain_id": "commercial-demand",
        "tag_key": "pharma_domain_commercial_demand",
        "description": description,
    }


def test_domain_is_created_when_missing() -> None:
    ws = FakeWorkspace()
    _call_domain(_client(ws), _domain_body())
    [(domain_id, domain)] = ws.domains.created
    assert domain_id == "commercial-demand"
    assert domain == Domain(
        tag_key="pharma_domain_commercial_demand",
        description=with_marker("Weekly demand.", OURS),
    )
    assert ws.domains.updated == []


def test_domain_is_updated_with_a_mask_of_changed_fields() -> None:
    existing = Domain(
        tag_key="pharma_domain_commercial_demand",
        description=with_marker("Old text.", OURS),
        name="domains/commercial-demand",
        domain_id="commercial-demand",
    )
    ws = FakeWorkspace(
        domains=FakeDomains(existing={"domains/commercial-demand": existing})
    )
    _call_domain(_client(ws), _domain_body())
    assert ws.domains.created == []
    [(name, domain, mask)] = ws.domains.updated
    assert name == "domains/commercial-demand"
    assert domain.description == with_marker("Weekly demand.", OURS)
    assert mask == ["description"]


def test_domain_that_matches_is_left_alone() -> None:
    existing = Domain(
        tag_key="pharma_domain_commercial_demand",
        description=with_marker("Weekly demand.", OURS),
    )
    ws = FakeWorkspace(
        domains=FakeDomains(existing={"domains/commercial-demand": existing})
    )
    _call_domain(_client(ws), _domain_body())
    assert ws.domains.created == []
    assert ws.domains.updated == []


def test_domain_body_must_fit_the_sdk_type() -> None:
    with pytest.raises(deploy.DeployError, match="not in the SDK Domain"):
        deploy.domain_request(_domain_body() | {"display_name": "x"})
    with pytest.raises(deploy.DeployError, match="set by the server"):
        deploy.domain_request(_domain_body() | {"name": "commercial-demand"})
    body = _domain_body()
    del body["tag_key"]
    with pytest.raises(deploy.DeployError, match="tag_key"):
        deploy.domain_request(body)


def test_compiled_domain_bodies_fit_the_sdk_type(plan: dict[str, Any]) -> None:
    bodies = [s["body"] for s in plan["steps"] if s["section"] == "domains"]
    assert bodies
    for body in bodies:
        domain_id, domain = deploy.domain_request(body)
        assert domain.tag_key == f"pharma_domain_{domain_id.replace('-', '_')}"


# Governed tags (tag policies)

TAG = "pharma_domain_commercial_demand"


def _tag_body(description: str = "Membership in the domain.") -> dict[str, Any]:
    return {"tag_key": TAG, "description": description}


def test_tag_policy_is_created_when_missing() -> None:
    ws = FakeWorkspace()
    _call_tag_policy(_client(ws), _tag_body())
    assert ws.tag_policies.created == [
        TagPolicy(tag_key=TAG, description="Membership in the domain.")
    ]
    assert ws.tag_policies.created[0].values is None
    assert ws.tag_policies.updated == []


def test_tag_policy_that_exists_gets_its_description_updated() -> None:
    existing = TagPolicy(tag_key=TAG, description="Old text.", id="tp-1")
    ws = FakeWorkspace(tag_policies=FakeTagPolicies(existing={TAG: existing}))
    _call_tag_policy(_client(ws), _tag_body())
    assert ws.tag_policies.created == []
    [(tag_key, policy, mask)] = ws.tag_policies.updated
    assert tag_key == TAG
    assert policy.description == "Membership in the domain."
    assert mask == "description"


def test_tag_policy_that_matches_is_left_alone() -> None:
    existing = TagPolicy(
        tag_key=TAG, description="Membership in the domain.", id="tp-1"
    )
    ws = FakeWorkspace(tag_policies=FakeTagPolicies(existing={TAG: existing}))
    _call_tag_policy(_client(ws), _tag_body())
    assert ws.tag_policies.created == []
    assert ws.tag_policies.updated == []


def test_tag_policy_get_error_other_than_not_found_stops() -> None:
    class Denied(FakeTagPolicies):
        def get_tag_policy(self, tag_key: str) -> TagPolicy:
            raise PermissionDenied("no account admin", error_code="PERMISSION_DENIED")

    ws = FakeWorkspace(tag_policies=Denied())
    with pytest.raises(deploy.DeployError, match=f"get tag policy {TAG}"):
        _call_tag_policy(_client(ws), _tag_body())
    assert ws.tag_policies.created == []


class RacedTags(FakeTagPolicies):
    """Another workspace creates the tag between the lookup and the create."""

    def __init__(self, other: TagPolicy | None) -> None:
        super().__init__()
        self.other = other

    def create_tag_policy(self, tag_policy: TagPolicy) -> TagPolicy:
        if self.other is not None:
            self.existing[tag_policy.tag_key] = self.other
        raise AlreadyExists("tag policy exists", error_code="ALREADY_EXISTS")


def test_tag_policy_created_by_another_deploy_is_looked_up_and_updated() -> None:
    other = TagPolicy(tag_key=TAG, description="Other text.", id="tp-1")
    ws = FakeWorkspace(tag_policies=RacedTags(other))
    _call_tag_policy(_client(ws), _tag_body())
    [(tag_key, policy, mask)] = ws.tag_policies.updated
    assert tag_key == TAG
    assert policy.description == "Membership in the domain."
    assert mask == "description"


def test_tag_policy_that_exists_but_cannot_be_found_stops() -> None:
    ws = FakeWorkspace(tag_policies=RacedTags(None))
    with pytest.raises(deploy.DeployError, match="cannot be found"):
        _call_tag_policy(_client(ws), _tag_body())
    assert ws.tag_policies.updated == []


def test_tag_policy_create_error_other_than_exists_stops() -> None:
    class Denied(FakeTagPolicies):
        def create_tag_policy(self, tag_policy: TagPolicy) -> TagPolicy:
            raise PermissionDenied("no account admin", error_code="PERMISSION_DENIED")

    ws = FakeWorkspace(tag_policies=Denied())
    with pytest.raises(deploy.DeployError, match=f"create tag policy {TAG}"):
        _call_tag_policy(_client(ws), _tag_body())
    assert ws.tag_policies.updated == []


class DeniedUpdate(FakeTagPolicies):
    def update_tag_policy(
        self, tag_key: str, tag_policy: TagPolicy, update_mask: str
    ) -> TagPolicy:
        super().update_tag_policy(tag_key, tag_policy, update_mask)
        raise PermissionDenied("not the tag owner", error_code="PERMISSION_DENIED")


def test_refused_description_only_update_warns_and_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    existing = TagPolicy(tag_key=TAG, description="Old text.", id="tp-1")
    ws = FakeWorkspace(tag_policies=DeniedUpdate(existing={TAG: existing}))
    with caplog.at_level("WARNING", logger=deploy.__name__):
        _call_tag_policy(_client(ws), _tag_body())
    [(_, _, mask)] = ws.tag_policies.updated
    assert mask == "description"
    [record] = caplog.records
    assert record.levelname == "WARNING"
    assert f"update tag policy {TAG}" in record.getMessage()
    assert "Only the description differs" in record.getMessage()


@pytest.mark.parametrize("description", ["Membership in the domain.", "Old text."])
def test_refused_update_of_the_allowed_values_stops(description: str) -> None:
    existing = TagPolicy(
        tag_key=TAG, description=description, values=[Value(name="a")], id="tp-1"
    )
    ws = FakeWorkspace(tag_policies=DeniedUpdate(existing={TAG: existing}))
    body = _tag_body() | {"values": [{"name": "a"}, {"name": "b"}]}
    with pytest.raises(deploy.DeployError, match=f"update tag policy {TAG}"):
        _call_tag_policy(_client(ws), body)
    [(_, _, mask)] = ws.tag_policies.updated
    assert "values" in mask.split(",")


def test_tag_policy_body_must_fit_the_sdk_type() -> None:
    with pytest.raises(deploy.DeployError, match="not in the SDK TagPolicy"):
        deploy.tag_policy_request(_tag_body() | {"domain_id": "x"})
    with pytest.raises(deploy.DeployError, match="set by the server"):
        deploy.tag_policy_request(_tag_body() | {"id": "tp-1"})
    with pytest.raises(deploy.DeployError, match="no tag_key"):
        deploy.tag_policy_request({"description": "d"})


def test_compiled_tag_policies_come_before_their_domains(
    plan: dict[str, Any],
) -> None:
    steps = plan["steps"]
    tags = [i for i, s in enumerate(steps) if s["section"] == "tag_policies"]
    domains = [i for i, s in enumerate(steps) if s["section"] == "domains"]
    assert tags
    assert max(tags) < min(domains)
    assert {steps[i]["phase"] for i in tags} == {"metadata"}
    domain_keys = [steps[i]["body"]["tag_key"] for i in domains]
    tag_keys = [deploy.tag_policy_request(steps[i]["body"]).tag_key for i in tags]
    assert tag_keys == domain_keys
    assert len(set(tag_keys)) == len(tag_keys)
    for i in tags:
        body = steps[i]["body"]
        assert set(body) == {"tag_key", "description"}
        assert body["description"]


def test_live_plan_creates_each_tag_before_its_domain(plan: dict[str, Any]) -> None:
    order: list[str] = []

    class Tags(FakeTagPolicies):
        def create_tag_policy(self, tag_policy: TagPolicy) -> TagPolicy:
            order.append(f"tag {tag_policy.tag_key}")
            return super().create_tag_policy(tag_policy)

    class Domains(FakeDomains):
        def create_domain(
            self, domain: Domain, *, domain_id: str | None = None
        ) -> Domain:
            assert f"tag {domain.tag_key}" in order, domain.tag_key
            order.append(f"domain {domain.tag_key}")
            return super().create_domain(domain, domain_id=domain_id)

    ws = FakeWorkspace(tag_policies=Tags(), domains=Domains())
    knowledge = {
        "steps": [
            s for s in plan["steps"] if s["section"] in {"tag_policies", "domains"}
        ]
    }
    assert deploy.run(knowledge, _client(ws)) == 14
    assert len(ws.tag_policies.created) == len(ws.domains.created) == 7


def test_abac_governed_tag_upsert_is_idempotent(plan: dict[str, Any]) -> None:
    index = _index(plan, "governance_abac")
    ws = FakeWorkspace()
    client = _client(ws)
    assert deploy.run(plan, client, governance="abac", step=index) == 1
    [created] = ws.tag_policies.created
    names = [v["name"] for v in plan["steps"][index]["body"]["values"]]
    assert created.tag_key == "pharma_governance"
    assert created.values == [Value(name=n) for n in names]
    assert ws.api_client.calls == []

    ws.tag_policies.existing[created.tag_key] = replace(created, id="tp-1")
    deploy.run(plan, client, governance="abac", step=index)
    assert len(ws.tag_policies.created) == 1
    assert ws.tag_policies.updated == []

    assert created.values is not None
    stale = replace(created, id="tp-1", values=created.values[:-1])
    ws.tag_policies.existing[created.tag_key] = stale
    deploy.run(plan, client, governance="abac", step=index)
    [(tag_key, policy, mask)] = ws.tag_policies.updated
    assert tag_key == "pharma_governance"
    assert mask == "values"
    assert policy.values == created.values


# Pages


def test_page_is_created_then_updated_on_the_next_run() -> None:
    ws = FakeWorkspace()
    client = _client(ws)
    _call_page(client, "account")
    _call_page(client, "account")
    body = {"name": "account", "state": "DRAFT"}
    assert ws.api_client.calls == [
        ("POST", PAGES, body),
        ("POST", PAGES, body),
        ("PATCH", "/api/2.0/knowledge/account", body),
    ]


def test_page_error_other_than_exists_is_not_retried_as_update() -> None:
    ws = FakeWorkspace(
        api_client=FakeApiClient(fail=PermissionDenied("nope", error_code="DENIED"))
    )
    with pytest.raises(deploy.DeployError, match=r"POST /api/2\.0/knowledge/pages"):
        _call_page(_client(ws), "account")
    assert len(ws.api_client.calls) == 1


def test_publish_step_without_update_path_is_one_call() -> None:
    ws = FakeWorkspace()
    path = "/api/2.0/knowledge/account"
    _client(ws).call_api("pages", "PATCH", path, {"state": "PUBLISHED"}, None, None)
    assert ws.api_client.calls == [("PATCH", path, {"state": "PUBLISHED"})]
