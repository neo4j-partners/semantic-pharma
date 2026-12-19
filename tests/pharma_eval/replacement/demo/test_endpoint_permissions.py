"""The Databricks reader cannot query a serving endpoint.

SLICE.4 acceptance rules for the endpoint check, fixture objects only:

- AI functions such as ai_query, ai_gen and vector_search are not UDFs, so
  serving-endpoint permissions, not Unity Catalog grants, decide who can call
  them.
- The reader and the operator clients report the same workspace id, or the
  read raises. Endpoint names alone cannot prove it: system endpoint names are
  the same in every workspace.
- The operator lists the endpoints. The reader must list exactly the same
  names, and the list must not be empty, or the read raises. A reader that
  cannot see an endpoint is a safe false stop.
- As the reader, get(name) gives the reader's own level on each endpoint. The
  operator never calls get. A missing level, any SDK error or a transport
  error the SDK lets through, such as a refused connection or its retry
  timeout, raises InfraError, never "no access".
- CAN_VIEW passes. CAN_QUERY, CAN_MANAGE or any other level ends the run, on
  the answering endpoint too. There is no Gateway-caller exception.
- A named exception keyed to Ryan's answer passes CAN_QUERY only: on an exact
  name, or by the "databricks-pay-per-token" rule on a databricks-* endpoint
  that the operator lists with no id. CAN_MANAGE never passes. The check
  returns each matched row for the run record. The shipped list is Ryan's
  Q13 (a1) answer; test_accepted_rows.py checks it. The tests here pass the
  exceptions they need, or none.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest
import requests
from databricks.sdk.errors import DatabricksError, NotFound, PermissionDenied
from databricks.sdk.service.serving import (
    ServingEndpoint,
    ServingEndpointDetailed,
    ServingEndpointDetailedPermissionLevel,
)
from pydantic import ValidationError

from pharma_eval.warehouse.demo import (
    AcceptedEndpoint,
    AcceptedEndpointRow,
    EndpointPermissionRow,
    EndpointScopeError,
    check_endpoint_permissions,
    read_endpoint_permissions,
)
from pharma_eval.warehouse.errors import InfraError

ANSWERING = "databricks-claude-opus-5-5"
OTHER = "databricks-gpt-oss-120b"
CUSTOM = "q1-vector-search"
WORKSPACE = 1234567890123456

Q = ServingEndpointDetailedPermissionLevel.CAN_QUERY
V = ServingEndpointDetailedPermissionLevel.CAN_VIEW
M = ServingEndpointDetailedPermissionLevel.CAN_MANAGE


def row(endpoint: str, level: str, *, system: bool = True) -> EndpointPermissionRow:
    return EndpointPermissionRow(endpoint=endpoint, level=level, system_endpoint=system)


# The check.


def test_view_only_passes_and_matches_nothing() -> None:
    assert check_endpoint_permissions([row(OTHER, "CAN_VIEW")]) == []
    assert check_endpoint_permissions([row(ANSWERING, "can view")]) == []


def test_no_rows_raises() -> None:
    with pytest.raises(InfraError, match="no serving endpoints to check"):
        check_endpoint_permissions([])


@pytest.mark.parametrize("level", ["CAN_QUERY", "can_query", "CAN MANAGE", "CAN_RUN"])
def test_any_level_above_view_is_refused(level: str) -> None:
    with pytest.raises(
        EndpointScopeError,
        match=f"^the reader may not query endpoints, but it holds "
        f"{level} on endpoint {OTHER}$",
    ):
        check_endpoint_permissions([row(OTHER, level)], ())


@pytest.mark.parametrize("level", ["CAN_QUERY", "CAN_MANAGE"])
def test_the_answering_endpoint_has_no_exception(level: str) -> None:
    with pytest.raises(EndpointScopeError, match=f"endpoint {ANSWERING}$"):
        check_endpoint_permissions([row(ANSWERING, level)], ())


def test_the_error_names_every_refused_endpoint() -> None:
    rows = [
        row(OTHER, "CAN_QUERY"),
        row(ANSWERING, "CAN_VIEW"),
        row(CUSTOM, "CAN_MANAGE", system=False),
    ]
    with pytest.raises(EndpointScopeError) as raised:
        check_endpoint_permissions(rows, ())
    assert str(raised.value) == (
        "the reader may not query endpoints, but it holds "
        f"CAN_QUERY on endpoint {OTHER}; it holds CAN_MANAGE on endpoint {CUSTOM}"
    )
    assert isinstance(raised.value, InfraError)


def test_a_row_that_is_not_typed_is_refused() -> None:
    with pytest.raises(ValidationError):
        EndpointPermissionRow.model_validate(
            {"endpoint": OTHER, "level": None, "system_endpoint": True}
        )
    with pytest.raises(ValidationError):
        EndpointPermissionRow.model_validate(
            {"endpoint": OTHER, "level": "CAN_VIEW", "system_endpoint": "yes"}
        )
    with pytest.raises(ValidationError):
        EndpointPermissionRow.model_validate(
            {"endpoint": OTHER, "level": "CAN_VIEW", "system_endpoint": True, "x": 1}
        )


# Named exceptions.

EXACT = AcceptedEndpoint("Q13 (a1)", "exact", frozenset({ANSWERING, CUSTOM}))
RULE = AcceptedEndpoint("Q13 (a2)", "databricks-pay-per-token")


def test_an_exact_name_with_can_query_passes_and_is_returned() -> None:
    matched = check_endpoint_permissions(
        [row(ANSWERING, "CAN_QUERY"), row(OTHER, "CAN_VIEW")], (EXACT,)
    )
    assert matched == [
        AcceptedEndpointRow(endpoint=ANSWERING, level="CAN_QUERY", answer="Q13 (a1)")
    ]


def test_an_exact_name_with_can_manage_raises() -> None:
    with pytest.raises(EndpointScopeError, match=f"CAN_MANAGE on endpoint {ANSWERING}"):
        check_endpoint_permissions([row(ANSWERING, "CAN_MANAGE")], (EXACT,))


def test_an_exact_rule_does_not_match_another_name() -> None:
    with pytest.raises(EndpointScopeError, match=f"endpoint {OTHER}$"):
        check_endpoint_permissions([row(OTHER, "CAN_QUERY")], (EXACT,))


def test_the_named_rule_passes_a_system_databricks_endpoint() -> None:
    matched = check_endpoint_permissions(
        [row(ANSWERING, "CAN_QUERY"), row(OTHER, "CAN_QUERY")], (RULE,)
    )
    assert [(m.endpoint, m.answer) for m in matched] == [
        (ANSWERING, "Q13 (a2)"),
        (OTHER, "Q13 (a2)"),
    ]


@pytest.mark.parametrize(
    "refused",
    [
        pytest.param(row(OTHER, "CAN_QUERY", system=False), id="endpoint-with-an-id"),
        pytest.param(row(CUSTOM, "CAN_QUERY"), id="name-not-databricks"),
        pytest.param(row("Databricks-x", "CAN_QUERY"), id="name-case"),
        pytest.param(row(OTHER, "CAN_MANAGE"), id="can-manage"),
    ],
)
def test_the_named_rule_refuses_anything_else(refused: EndpointPermissionRow) -> None:
    with pytest.raises(EndpointScopeError, match=f"endpoint {refused.endpoint}$"):
        check_endpoint_permissions([refused], (RULE,))


@pytest.mark.parametrize(
    ("answer", "rule", "names", "message"),
    [
        ("Q13 (a1)", "exact", frozenset(), "exact rule needs names"),
        ("Q13 (a2)", "databricks-pay-per-token", frozenset({OTHER}), "takes no names"),
        ("answer 13", "exact", frozenset({OTHER}), "answer"),
        ("Q13", "exact", frozenset({OTHER}), "answer"),
        ("Q13 (a1)", "exact", frozenset({""}), "empty"),
        ("Q13 (a1)", "prefix", frozenset({OTHER}), "rule"),
    ],
)
def test_an_exception_is_checked_when_built(
    answer: str, rule: str, names: frozenset[str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        AcceptedEndpoint(answer, rule, names)  # type: ignore[arg-type]


# The read, against SDK dataclasses in stub clients.


@dataclass
class StubEndpoints:
    listed: list[ServingEndpoint]
    levels: dict[str, ServingEndpointDetailedPermissionLevel | None]
    error: Exception | None = None
    got: list[str] = field(default_factory=list)

    def list(self) -> Iterator[ServingEndpoint]:
        return iter(self.listed)

    def get(self, name: str) -> ServingEndpointDetailed:
        self.got.append(name)
        if self.error is not None:
            raise self.error
        return ServingEndpointDetailed(name=name, permission_level=self.levels[name])


@dataclass
class StubClient:
    serving_endpoints: StubEndpoints
    workspace_id: int | DatabricksError = WORKSPACE

    def get_workspace_id(self) -> int:
        if isinstance(self.workspace_id, DatabricksError):
            raise self.workspace_id
        return self.workspace_id


def system(name: str) -> ServingEndpoint:
    return ServingEndpoint(name=name)


def custom(name: str) -> ServingEndpoint:
    return ServingEndpoint(name=name, id=f"id-{name}")


def operator(*endpoints: ServingEndpoint) -> StubClient:
    return StubClient(StubEndpoints(list(endpoints), {}))


def reader(
    levels: dict[str, ServingEndpointDetailedPermissionLevel | None],
) -> StubClient:
    return StubClient(StubEndpoints([custom(n) for n in levels], levels))


def read(
    reader_client: StubClient, operator_client: StubClient
) -> list[EndpointPermissionRow]:
    return read_endpoint_permissions(reader_client, operator_client)  # type: ignore[arg-type]


def test_the_read_takes_the_reader_levels_and_the_operator_system_flag() -> None:
    reader_client = reader({ANSWERING: V, CUSTOM: Q})
    operator_client = operator(system(ANSWERING), custom(CUSTOM))
    assert read(reader_client, operator_client) == [
        row(ANSWERING, "CAN_VIEW", system=True),
        row(CUSTOM, "CAN_QUERY", system=False),
    ]
    assert reader_client.serving_endpoints.got == [ANSWERING, CUSTOM]
    assert operator_client.serving_endpoints.got == []


def test_all_view_only_passes_end_to_end() -> None:
    rows = read(
        reader({ANSWERING: V, OTHER: V}), operator(system(ANSWERING), system(OTHER))
    )
    assert check_endpoint_permissions(rows) == []


def test_can_manage_on_the_answering_endpoint_stops_end_to_end() -> None:
    rows = read(
        reader({ANSWERING: M, OTHER: V}), operator(system(ANSWERING), system(OTHER))
    )
    expected = f"CAN_MANAGE on endpoint {ANSWERING}$"
    with pytest.raises(EndpointScopeError, match=expected):
        check_endpoint_permissions(rows)


def test_can_query_on_the_answering_endpoint_passes_under_q13_end_to_end() -> None:
    rows = read(
        reader({ANSWERING: Q, OTHER: V}), operator(system(ANSWERING), system(OTHER))
    )
    assert check_endpoint_permissions(rows) == [
        AcceptedEndpointRow(endpoint=ANSWERING, level="CAN_QUERY", answer="Q13 (a1)")
    ]


def test_a_workspace_id_mismatch_raises() -> None:
    reader_client = reader({OTHER: V})
    reader_client.workspace_id = WORKSPACE + 1
    with pytest.raises(InfraError, match="not the same workspace"):
        read(reader_client, operator(system(OTHER)))
    assert reader_client.serving_endpoints.got == []


def test_a_failed_workspace_id_read_raises() -> None:
    operator_client = operator(system(OTHER))
    operator_client.workspace_id = PermissionDenied("no")
    with pytest.raises(InfraError, match="could not read serving endpoint"):
        read(reader({OTHER: V}), operator_client)


@pytest.mark.parametrize(
    ("levels", "listed"),
    [
        pytest.param(
            {OTHER: V}, (system(OTHER), system(ANSWERING)), id="reader-sees-fewer"
        ),
        pytest.param({OTHER: V, CUSTOM: V}, (system(OTHER),), id="reader-sees-more"),
        pytest.param({ANSWERING: V}, (system(OTHER),), id="different-names"),
    ],
)
def test_a_name_set_mismatch_raises(
    levels: dict[str, ServingEndpointDetailedPermissionLevel | None],
    listed: tuple[ServingEndpoint, ...],
) -> None:
    reader_client = reader(levels)
    with pytest.raises(InfraError, match="the reader does not see the same endpoints"):
        read(reader_client, operator(*listed))
    assert reader_client.serving_endpoints.got == []


def test_an_empty_list_raises() -> None:
    with pytest.raises(InfraError, match="lists no serving endpoints"):
        read(reader({}), operator())


def test_a_missing_level_raises() -> None:
    with pytest.raises(InfraError, match=f"no permission level on endpoint {OTHER}"):
        read(reader({OTHER: None}), operator(system(OTHER)))


@pytest.mark.parametrize(
    "error",
    [
        PermissionDenied("no"),
        NotFound("gone"),
        DatabricksError("other"),
        requests.ConnectionError("refused"),
        requests.Timeout("slow"),
        TimeoutError("Timed out after 0:05:00"),
    ],
    ids=["permission-denied", "not-found", "any", "connection", "timeout", "retries"],
)
def test_an_sdk_error_on_get_raises_never_no_access(error: Exception) -> None:
    reader_client = reader({OTHER: V})
    reader_client.serving_endpoints.error = error
    with pytest.raises(InfraError, match="could not read serving endpoint"):
        read(reader_client, operator(system(OTHER)))


def test_an_endpoint_without_a_name_raises() -> None:
    with pytest.raises(InfraError, match="has no name"):
        read(reader({OTHER: V}), operator(system(OTHER), ServingEndpoint(id="x")))


def test_a_name_listed_twice_raises() -> None:
    with pytest.raises(InfraError, match=f"lists endpoint {OTHER} twice"):
        read(reader({OTHER: V}), operator(system(OTHER), system(OTHER)))
