"""The Databricks reader cannot query a serving endpoint.

SLICE.4 acceptance rules for the endpoint check, fixture rows only:

- AI functions such as ai_query, ai_gen and vector_search are not UDFs, so
  serving-endpoint permissions, not Unity Catalog grants, decide who can call
  them.
- CAN_VIEW passes. CAN_QUERY, CAN_MANAGE or any other level ends the run, in
  any case and spacing.
- The answering endpoint passes only when the SQL reader is also the Gateway
  caller. Any other endpoint is refused either way, system.ai ones included.
- The error names every refused permission, its holder and its endpoint.
- The read keeps the permissions of the reader, the groups /Me lists for it,
  and the users and account users groups, and nobody else's. A read that
  fails or comes back incomplete, such as an access entry with no holder,
  raises, never returns an empty list.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

import pytest
from databricks.sdk.errors import PermissionDenied
from databricks.sdk.service.iam import ComplexValue, User
from databricks.sdk.service.serving import (
    ServingEndpoint,
    ServingEndpointAccessControlResponse,
    ServingEndpointPermission,
    ServingEndpointPermissionLevel,
    ServingEndpointPermissions,
)
from pydantic import ValidationError

from pharma_eval.warehouse.demo import (
    EndpointPermissionRow,
    EndpointScopeError,
    check_endpoint_permissions,
    read_endpoint_permissions,
)
from pharma_eval.warehouse.errors import InfraError

READER = "8a0f4c52-0000-4000-8000-000000000045"
ANSWERING = "system.ai.claude-opus-5-5"
OTHER = "system.ai.gpt-oss-120b"


def row(endpoint: str, grantee: str, level: str) -> EndpointPermissionRow:
    return EndpointPermissionRow(endpoint=endpoint, grantee=grantee, level=level)


def check(rows: list[EndpointPermissionRow], *, reader_calls_gateway: bool) -> None:
    check_endpoint_permissions(
        rows, answering_endpoint=ANSWERING, reader_calls_gateway=reader_calls_gateway
    )


@pytest.mark.parametrize("reader_calls_gateway", [False, True])
def test_view_only_and_no_rows_pass(reader_calls_gateway: bool) -> None:
    check([], reader_calls_gateway=reader_calls_gateway)
    check(
        [row(OTHER, READER, "CAN_VIEW"), row(ANSWERING, "users", "can view")],
        reader_calls_gateway=reader_calls_gateway,
    )


@pytest.mark.parametrize("level", ["CAN_QUERY", "can_query", "CAN MANAGE", "CAN_RUN"])
def test_any_level_above_view_on_another_endpoint_is_refused(level: str) -> None:
    for reader_calls_gateway in (False, True):
        with pytest.raises(
            EndpointScopeError,
            match=f"^the reader may not query endpoints, but {READER} holds "
            f"{level} on endpoint {OTHER}$",
        ):
            check(
                [row(OTHER, READER, level)], reader_calls_gateway=reader_calls_gateway
            )


@pytest.mark.parametrize("level", ["CAN_QUERY", "CAN_MANAGE"])
def test_the_answering_endpoint_passes_only_for_the_gateway_caller(level: str) -> None:
    rows = [row(ANSWERING, READER, level)]
    check(rows, reader_calls_gateway=True)
    with pytest.raises(EndpointScopeError, match=f"endpoint {ANSWERING}$"):
        check(rows, reader_calls_gateway=False)


def test_the_exception_matches_the_answering_endpoint_name_exactly() -> None:
    for name in (ANSWERING.upper(), f"{ANSWERING}-v2", "claude-opus-5-5"):
        with pytest.raises(EndpointScopeError, match=f"endpoint {name}$"):
            check([row(name, READER, "CAN_QUERY")], reader_calls_gateway=True)


def test_broad_access_through_the_users_group_is_refused() -> None:
    with pytest.raises(
        EndpointScopeError, match=f"users holds CAN_QUERY on endpoint {OTHER}$"
    ):
        check([row(OTHER, "users", "CAN_QUERY")], reader_calls_gateway=True)


def test_the_error_names_every_refused_permission() -> None:
    rows = [
        row(OTHER, "users", "CAN_QUERY"),
        row(ANSWERING, READER, "CAN_VIEW"),
        row("vs-endpoint", "q1-readers", "CAN_MANAGE"),
    ]
    with pytest.raises(EndpointScopeError) as raised:
        check(rows, reader_calls_gateway=False)
    assert str(raised.value) == (
        "the reader may not query endpoints, but "
        f"users holds CAN_QUERY on endpoint {OTHER}; "
        "q1-readers holds CAN_MANAGE on endpoint vs-endpoint"
    )
    assert isinstance(raised.value, InfraError)


def test_a_row_that_is_not_all_text_is_refused() -> None:
    with pytest.raises(ValidationError):
        EndpointPermissionRow.model_validate(
            {"endpoint": OTHER, "grantee": READER, "level": None}
        )
    with pytest.raises(ValidationError):
        EndpointPermissionRow.model_validate(
            {"endpoint": OTHER, "grantee": READER, "level": "CAN_VIEW", "x": "y"}
        )


# The read, against SDK dataclasses in a stub client.


def entry(
    *levels: ServingEndpointPermissionLevel | None,
    sp: str | None = None,
    user: str | None = None,
    group: str | None = None,
) -> ServingEndpointAccessControlResponse:
    return ServingEndpointAccessControlResponse(
        service_principal_name=sp,
        user_name=user,
        group_name=group,
        all_permissions=[ServingEndpointPermission(permission_level=x) for x in levels],
    )


Q = ServingEndpointPermissionLevel.CAN_QUERY
V = ServingEndpointPermissionLevel.CAN_VIEW
M = ServingEndpointPermissionLevel.CAN_MANAGE


@dataclass
class StubUsers:
    me_user: User

    def me(self) -> User:
        return self.me_user


@dataclass
class StubEndpoints:
    endpoints: list[ServingEndpoint]
    acls: Mapping[str, list[ServingEndpointAccessControlResponse]]
    denied: bool = False

    def list(self) -> Iterator[ServingEndpoint]:
        return iter(self.endpoints)

    def get_permissions(self, serving_endpoint_id: str) -> ServingEndpointPermissions:
        if self.denied:
            raise PermissionDenied("no CAN_MANAGE")
        return ServingEndpointPermissions(
            access_control_list=self.acls[serving_endpoint_id]
        )


@dataclass
class StubClient:
    current_user: StubUsers
    serving_endpoints: StubEndpoints


def client(
    acls: Mapping[str, list[ServingEndpointAccessControlResponse]],
    *,
    groups: tuple[str | None, ...] = ("q1-readers",),
    user_name: str | None = READER,
    denied: bool = False,
) -> StubClient:
    me = User(user_name=user_name, groups=[ComplexValue(display=g) for g in groups])
    endpoints = [ServingEndpoint(id=f"id-{name}", name=name) for name in acls]
    by_id = {f"id-{name}": acl for name, acl in acls.items()}
    return StubClient(StubUsers(me), StubEndpoints(endpoints, by_id, denied))


def read(stub: StubClient) -> list[EndpointPermissionRow]:
    return read_endpoint_permissions(stub)  # type: ignore[arg-type]


def test_the_read_keeps_the_reader_its_groups_and_users_only() -> None:
    stub = client(
        {
            ANSWERING: [
                entry(Q, sp=READER),
                entry(M, user="ryan@example.com"),
                entry(Q, sp="another-sp"),
            ],
            OTHER: [entry(V, Q, group="users"), entry(M, group="admins")],
            "vs-endpoint": [entry(M, group="q1-readers")],
        }
    )
    assert read(stub) == [
        row(ANSWERING, READER, "CAN_QUERY"),
        row(OTHER, "users", "CAN_VIEW"),
        row(OTHER, "users", "CAN_QUERY"),
        row("vs-endpoint", "q1-readers", "CAN_MANAGE"),
    ]


def test_account_users_access_is_read_and_refused() -> None:
    stub = client({OTHER: [entry(Q, group="account users")]}, groups=())
    assert read(stub) == [row(OTHER, "account users", "CAN_QUERY")]
    with pytest.raises(
        EndpointScopeError, match=f"account users holds CAN_QUERY on endpoint {OTHER}$"
    ):
        check(read(stub), reader_calls_gateway=True)


def test_read_rows_feed_the_check_end_to_end() -> None:
    stub = client({OTHER: [entry(Q, group="users")], ANSWERING: [entry(V, sp=READER)]})
    with pytest.raises(
        EndpointScopeError, match=f"users holds CAN_QUERY on endpoint {OTHER}$"
    ):
        check(read(stub), reader_calls_gateway=True)


def test_no_endpoints_reads_as_no_rows() -> None:
    assert read(client({})) == []


def test_a_refused_permissions_read_raises() -> None:
    with pytest.raises(InfraError, match="could not read serving endpoint permissions"):
        read(client({OTHER: [entry(V, sp=READER)]}, denied=True))


@pytest.mark.parametrize(
    ("stub", "message"),
    [
        (client({}, user_name=None), "no user name"),
        (client({}, groups=(None,)), "group of the reader has no name"),
        (client({OTHER: [entry(None, sp=READER)]}), f"endpoint {OTHER} has no level"),
        (
            client({OTHER: [entry(Q)]}),
            f"access entry on endpoint {OTHER} has no holder",
        ),
    ],
)
def test_an_incomplete_read_raises(stub: StubClient, message: str) -> None:
    with pytest.raises(InfraError, match=message):
        read(stub)


def test_an_endpoint_without_an_id_raises() -> None:
    stub = client({})
    stub.serving_endpoints.endpoints = [ServingEndpoint(name=OTHER)]
    with pytest.raises(InfraError, match="no id or name"):
        read(stub)
