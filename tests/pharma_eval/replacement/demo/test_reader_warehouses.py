"""The Databricks reader can use the bench warehouse and no other.

SLICE.4 acceptance rules for the warehouse checks, stub clients only:

- As the reader, warehouses.list() must hold the bench warehouse. The list is
  read to its end inside the error wrapper. Both clients report the same
  workspace id. An empty list, an entry with no id, an id listed twice, a
  missing bench warehouse or any SDK or transport error raises InfraError.
- Any other listed warehouse ends the run with WarehouseScopeError, unless a
  named exception keyed to Ryan's answer accepts that exact id. Its level is
  never worked out: a view-only extra is a safe false stop. The shared
  warehouse 1ad956697a680c71 always ends the run and can never be accepted.
- The operator reads warehouses.get_permissions on the bench id only. CAN_USE
  and CAN_VIEW pass. Any other level, CAN_MONITOR included, held by the
  reader, a group Me lists, users or account users ends the run. Rows held by
  anyone else, such as the operator or the owner, are not the reader's. A
  failed or empty read raises InfraError.
- No call ever names the shared warehouse, even when the reader lists it.
- The bench id must be a warehouse id and never the shared one, or the read
  raises ConfigError before any call.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest
import requests
from databricks.sdk.errors import NotFound, PermissionDenied
from databricks.sdk.service.sql import (
    EndpointInfo,
    WarehouseAccessControlResponse,
    WarehousePermission,
    WarehousePermissionLevel,
    WarehousePermissions,
)

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    ACCEPTED_WAREHOUSES,
    SHARED_WAREHOUSE,
    AcceptedWarehouse,
    AcceptedWarehouseRow,
    ReaderGroup,
    ReaderIdentities,
    WarehousePermissionRow,
    WarehouseScopeError,
    check_reader_warehouses,
    check_warehouse_permissions,
    read_bench_warehouse_permissions,
    read_reader_warehouses,
)
from pharma_eval.warehouse.errors import InfraError

BENCH = "581c0f2b3ff0030c"
OTHER = "0a1b2c3d4e5f6789"
SP = "00000000-0000-4000-8000-000000000001"
GROUP = "pharma-readers"
WORKSPACE = 1234567890123456
IDENTITIES = ReaderIdentities(
    app_id=SP, groups=[ReaderGroup(name=GROUP, membership="direct")]
)

Call = tuple[str, tuple[Any, ...], dict[str, Any]]


def warehouses(*ids: str | None) -> list[EndpointInfo]:
    return [EndpointInfo(id=i, name=f"wh-{i}") for i in ids]


def client(
    log: list[Call],
    *,
    listed: Sequence[EndpointInfo] | Iterator[EndpointInfo] | Exception = (),
    permissions: WarehousePermissions | Exception | None = None,
    workspace: int = WORKSPACE,
) -> SimpleNamespace:
    def record(name: str, result: object) -> Callable[..., object]:
        def call(*args: object, **kwargs: object) -> object:
            log.append((name, args, kwargs))
            if isinstance(result, Exception):
                raise result
            if name == "warehouses.list":
                return iter(cast("Iterable[EndpointInfo]", result))
            return result

        return call

    return SimpleNamespace(
        get_workspace_id=record("get_workspace_id", workspace),
        warehouses=SimpleNamespace(
            list=record("warehouses.list", listed),
            get_permissions=record("warehouses.get_permissions", permissions),
        ),
    )


def read(reader: SimpleNamespace, operator: SimpleNamespace) -> list[str]:
    return read_reader_warehouses(reader, operator)  # type: ignore[arg-type]


def acl(*entries: WarehouseAccessControlResponse) -> WarehousePermissions:
    return WarehousePermissions(
        access_control_list=list(entries), object_id=f"warehouses/{BENCH}"
    )


def entry(
    level: WarehousePermissionLevel, *, inherited: bool = False, **who: str
) -> WarehouseAccessControlResponse:
    return WarehouseAccessControlResponse(
        all_permissions=[
            WarehousePermission(permission_level=level, inherited=inherited)
        ],
        **who,
    )


USE = WarehousePermissionLevel.CAN_USE
VIEW = WarehousePermissionLevel.CAN_VIEW
MONITOR = WarehousePermissionLevel.CAN_MONITOR
MANAGE = WarehousePermissionLevel.CAN_MANAGE
OWNER = WarehousePermissionLevel.IS_OWNER


def permissions(
    acl_value: WarehousePermissions | Exception,
) -> list[WarehousePermissionRow]:
    return read_bench_warehouse_permissions(
        client([], permissions=acl_value),  # type: ignore[arg-type]
        BENCH,
    )


# The list check.


def test_only_the_bench_warehouse_passes() -> None:
    assert check_reader_warehouses([BENCH], BENCH) == []


def test_another_warehouse_ends_the_run() -> None:
    with pytest.raises(WarehouseScopeError) as raised:
        check_reader_warehouses([BENCH, OTHER], BENCH)
    assert str(raised.value) == (
        f"the reader may only use the bench warehouse {BENCH}, "
        f"but it lists warehouse {OTHER}"
    )
    assert isinstance(raised.value, InfraError)


def test_the_shared_warehouse_ends_the_run_by_name() -> None:
    with pytest.raises(WarehouseScopeError) as raised:
        check_reader_warehouses([SHARED_WAREHOUSE, BENCH, OTHER], BENCH)
    assert str(raised.value) == (
        f"the reader may only use the bench warehouse {BENCH}, but it lists "
        f"the shared warehouse {SHARED_WAREHOUSE}; it lists warehouse {OTHER}"
    )


def test_a_missing_bench_warehouse_raises() -> None:
    with pytest.raises(InfraError, match=f"does not list the bench warehouse {BENCH}"):
        check_reader_warehouses([OTHER], BENCH)


def test_the_shipped_exception_list_is_empty() -> None:
    assert ACCEPTED_WAREHOUSES == ()


def test_a_named_exception_passes_its_id_only() -> None:
    accepted = (AcceptedWarehouse("Q11 (a)", OTHER),)
    assert check_reader_warehouses([BENCH, OTHER], BENCH, accepted) == [
        AcceptedWarehouseRow(warehouse_id=OTHER, answer="Q11 (a)")
    ]
    with pytest.raises(WarehouseScopeError, match=r"lists warehouse 1111111111111111$"):
        check_reader_warehouses([BENCH, OTHER, "1" * 16], BENCH, accepted)


@pytest.mark.parametrize(
    ("answer", "warehouse", "message"),
    [
        ("Q11 (a)", SHARED_WAREHOUSE, "shared warehouse can never be accepted"),
        ("Q11 (a)", "not-an-id", "not a warehouse id"),
        ("Q11 (a)", OTHER.upper(), "not a warehouse id"),
        ("Q11", OTHER, "answer"),
    ],
)
def test_an_exception_is_checked_when_built(
    answer: str, warehouse: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        AcceptedWarehouse(answer, warehouse)


@pytest.mark.parametrize("bench", [SHARED_WAREHOUSE, "", "581c0f2b3ff0030", "x" * 16])
def test_a_bad_bench_id_raises_config_error(bench: str) -> None:
    with pytest.raises(ConfigError):
        check_reader_warehouses([BENCH], bench)
    log: list[Call] = []
    with pytest.raises(ConfigError):
        read_bench_warehouse_permissions(client(log), bench)  # type: ignore[arg-type]
    assert log == []


# The list read.


def test_the_reader_lists_every_warehouse() -> None:
    reader_log: list[Call] = []
    operator_log: list[Call] = []
    ids = read(
        client(reader_log, listed=warehouses(BENCH, OTHER)), client(operator_log)
    )
    assert ids == [BENCH, OTHER]
    assert [n for n, _, _ in reader_log] == ["get_workspace_id", "warehouses.list"]
    assert [n for n, _, _ in operator_log] == ["get_workspace_id"]


def test_the_list_is_read_to_its_end_inside_the_wrapper() -> None:
    failure = PermissionDenied("page 2")

    def pages() -> Iterator[EndpointInfo]:
        yield EndpointInfo(id=BENCH)
        raise failure

    with pytest.raises(
        InfraError, match=r"^could not read the reader's warehouses$"
    ) as raised:
        read(client([], listed=pages()), client([]))
    assert raised.value.__cause__ is failure


@pytest.mark.parametrize(
    "error",
    [NotFound("x"), requests.ConnectionError("down"), TimeoutError("retries")],
)
def test_a_failed_list_raises(error: Exception) -> None:
    with pytest.raises(InfraError, match="could not read the reader's warehouses"):
        read(client([], listed=error), client([]))


@pytest.mark.parametrize(
    ("listed", "message"),
    [
        pytest.param([], "the reader lists no warehouses", id="empty"),
        pytest.param(warehouses(BENCH, None), "a warehouse the reader lists has no id"),
        pytest.param(warehouses(BENCH, ""), "a warehouse the reader lists has no id"),
        pytest.param(warehouses(BENCH, BENCH), f"lists warehouse {BENCH} twice"),
    ],
)
def test_a_bad_list_raises(listed: list[EndpointInfo], message: str) -> None:
    with pytest.raises(InfraError, match=message):
        read(client([], listed=listed), client([]))


def test_a_workspace_mismatch_raises_before_the_list() -> None:
    reader_log: list[Call] = []
    with pytest.raises(InfraError, match="not the same workspace"):
        read(
            client(reader_log, listed=warehouses(BENCH)),
            client([], workspace=WORKSPACE + 1),
        )
    assert [n for n, _, _ in reader_log] == ["get_workspace_id"]


# The bench warehouse permissions.


def test_the_operator_reads_the_bench_acl_by_id() -> None:
    log: list[Call] = []
    rows = read_bench_warehouse_permissions(
        client(
            log,
            permissions=acl(
                entry(USE, service_principal_name=SP),
                entry(MANAGE, inherited=True, group_name="admins"),
            ),
        ),  # type: ignore[arg-type]
        BENCH,
    )
    assert log == [("warehouses.get_permissions", (BENCH,), {})]
    assert rows == [
        WarehousePermissionRow(principal=SP, level="CAN_USE", inherited=False),
        WarehousePermissionRow(principal="admins", level="CAN_MANAGE", inherited=True),
    ]


def test_use_and_view_pass_and_others_rows_are_not_the_readers() -> None:
    rows = permissions(
        acl(
            entry(USE, service_principal_name=SP),
            entry(VIEW, group_name=GROUP),
            entry(USE, group_name="users"),
            entry(USE, group_name="account users"),
            entry(MANAGE, user_name="operator@example.com"),
            entry(OWNER, user_name="owner@example.com"),
            entry(MANAGE, inherited=True, group_name="admins"),
        )
    )
    check_warehouse_permissions(rows, IDENTITIES, BENCH)


@pytest.mark.parametrize("level", [MONITOR, MANAGE, OWNER])
@pytest.mark.parametrize(
    ("principal", "group"),
    [(SP, False), (GROUP, True), ("users", True), ("account users", True)],
)
def test_a_level_above_use_in_the_readers_reach_ends_the_run(
    level: WarehousePermissionLevel, principal: str, group: bool
) -> None:
    held = (
        entry(level, group_name=principal)
        if group
        else entry(level, service_principal_name=principal)
    )
    rows = permissions(acl(entry(USE, service_principal_name=SP), held))
    with pytest.raises(WarehouseScopeError) as raised:
        check_warehouse_permissions(rows, IDENTITIES, BENCH)
    assert str(raised.value) == (
        f"the reader may only use the bench warehouse {BENCH}, "
        f"but {principal} holds {level.value} on it"
    )


@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param(PermissionDenied("no"), "could not read the bench warehouse"),
        pytest.param(requests.Timeout("slow"), "could not read the bench warehouse"),
        pytest.param(acl(), "no permissions to read", id="empty"),
        pytest.param(WarehousePermissions(), "no permissions to read", id="none"),
        pytest.param(
            acl(WarehouseAccessControlResponse(all_permissions=[], group_name=GROUP)),
            f"entry for {GROUP} has no permissions",
            id="entry-without-levels",
        ),
        pytest.param(acl(entry(USE)), "an entry with no principal", id="no-principal"),
        pytest.param(
            acl(entry(USE, group_name=GROUP, user_name="a@example.com")),
            "an entry with more than one principal",
            id="two-principals",
        ),
        pytest.param(
            acl(
                WarehouseAccessControlResponse(
                    all_permissions=[WarehousePermission()], group_name=GROUP
                )
            ),
            f"entry for {GROUP} has a permission with no level",
            id="no-level",
        ),
    ],
)
def test_a_bad_permission_read_raises(
    value: WarehousePermissions | Exception, message: str
) -> None:
    with pytest.raises(InfraError, match=message):
        permissions(value)


# No call names the shared warehouse.


def test_no_call_names_the_shared_warehouse() -> None:
    log: list[Call] = []
    reader = client(log, listed=warehouses(BENCH, SHARED_WAREHOUSE))
    operator = client(log, permissions=acl(entry(USE, service_principal_name=SP)))
    ids = read(reader, operator)
    with pytest.raises(WarehouseScopeError, match=SHARED_WAREHOUSE):
        check_reader_warehouses(ids, BENCH)
    rows = read_bench_warehouse_permissions(operator, BENCH)  # type: ignore[arg-type]
    check_warehouse_permissions(rows, IDENTITIES, BENCH)
    assert {n for n, _, _ in log} == {
        "get_workspace_id",
        "warehouses.list",
        "warehouses.get_permissions",
    }
    for _, args, kwargs in log:
        assert SHARED_WAREHOUSE not in repr((args, kwargs))
