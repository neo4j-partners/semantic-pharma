"""The Databricks reader's grants are read per identity, as rows the check takes.

SLICE.4 acceptance rules for the Unity Catalog grant read, stub clients only:

- The reader signs in through SCIM Me as its own application id, or the read
  raises. Its identities are the service principal, each group Me lists with
  its direct or indirect membership, and account users, added when Me does not
  list it. Me is never read for anyone else.
- Both clients report the same workspace id, or the read raises.
- The reader lists the securables it can see, BROWSE included: the metastore,
  catalogs, schemas, tables and views, functions, volumes, registered models,
  external locations, storage credentials, service credentials and
  connections. Service credentials are listed with purpose SERVICE only, since
  storage credentials have their own list. The operator reads
  grants.get_effective on each one, once per identity, paginated to the end.
  The reader never reads grants and the operator never lists.
- A privilege the API marks as inherited becomes a row on its source
  securable: its type upper case and its name as the API gives it. Rows are
  deduplicated on principal, privilege, type and name. A direct row keeps the
  securable it was read on. A view reads as TABLE, so a view in a contract
  schema is refused by its name.
- The read must hold every contract grant, or it raises "reader grant read
  incomplete". An empty read never passes.
- The read stops at a fixed call count or an overall deadline and raises
  "reader grant read too large". It never returns part of a read. The record
  says how many calls the read made and which identity made each kind of read.
- A failed read, a row for another principal, a privilege with no name, half
  an inherited source or a securable with no name raises InfraError.
"""

from __future__ import annotations

import itertools
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
import requests
from databricks.sdk.errors import NotFound, PermissionDenied
from databricks.sdk.service.catalog import (
    CatalogInfo,
    ConnectionInfo,
    CredentialInfo,
    CredentialPurpose,
    EffectivePermissionsList,
    EffectivePrivilege,
    EffectivePrivilegeAssignment,
    ExternalLocationInfo,
    FunctionInfo,
    MetastoreAssignment,
    Privilege,
    RegisteredModelInfo,
    SchemaInfo,
    SecurableType,
    StorageCredentialInfo,
    TableInfo,
    TableType,
    VolumeInfo,
)
from databricks.sdk.service.iam import ComplexValue, User

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    GRANT_READ_SECONDS,
    MAX_GRANT_READ_CALLS,
    GrantRow,
    GrantScopeError,
    ReaderGrants,
    ReaderGroup,
    ReaderIdentities,
    ReaderScope,
    check_reader_grants,
    read_reader_grants,
    read_reader_identities,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_semantic.shared.tool_contract import Platform

APP = uuid.UUID("00000000-0000-4000-8000-000000000001")
SP = str(APP)
GROUP = "pharma-readers"
NESTED = "field-analysts"
ACCOUNT_USERS = "account users"
WORKSPACE = 1234567890123456
METASTORE = "62b20e7e-cd6f-4c4f-9475-14dbf36230f5"
OPERATOR_ID = "7001"
CATALOG = "pharma_demo"
SCHEMAS = ("raw_3p", "biz", "core", "ref")
TABLES = {
    "raw_3p": ("rxt_wkly",),
    "biz": ("mkt_def_driver",),
    "core": ("product",),
    "ref": ("chnl",),
}
SCOPE = ReaderScope.databricks(CATALOG)
IDENTITIES = ReaderIdentities(
    app_id=SP,
    groups=[
        ReaderGroup(name=GROUP, membership="direct"),
        ReaderGroup(name=NESTED, membership="indirect"),
    ],
)
PRINCIPALS = [SP, GROUP, NESTED, ACCOUNT_USERS]


def contract() -> list[tuple[str, str, str]]:
    """The 9 contract grants as (lower-case type, full name, privilege)."""
    rows = [("catalog", CATALOG, "USE_CATALOG")]
    for schema in SCHEMAS:
        rows.append(("schema", f"{CATALOG}.{schema}", "USE_SCHEMA"))
        rows += [("table", f"{CATALOG}.{schema}.{t}", "SELECT") for t in TABLES[schema]]
    return rows


Key = tuple[str, str, str]


@dataclass
class World:
    """What the reader can list and what the operator reads per principal."""

    tables: dict[str, list[tuple[str, TableType]]] = field(
        default_factory=lambda: {
            f"{CATALOG}.{s}": [(t, TableType.MANAGED) for t in TABLES[s]]
            for s in SCHEMAS
        }
    )
    catalogs: list[str] = field(default_factory=lambda: [CATALOG])
    functions: dict[str, list[str]] = field(default_factory=dict)
    volumes: dict[str, list[str]] = field(default_factory=dict)
    models: dict[str, list[str]] = field(default_factory=dict)
    external_locations: list[str] = field(default_factory=list)
    storage_credentials: list[str] = field(default_factory=list)
    service_credentials: list[str] = field(default_factory=list)
    connections: list[str] = field(default_factory=list)
    # (type, full name, principal) -> privileges the API returns.
    effective: dict[Key, list[EffectivePrivilege]] = field(default_factory=dict)
    page_size: int = 100
    empty_first_page: bool = False
    effective_error: Exception | None = None
    list_error: Exception | None = None
    reader_calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = field(
        default_factory=list
    )
    operator_calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = field(
        default_factory=list
    )

    def grant(self, kind: str, name: str, privilege: str, principal: str = SP) -> None:
        self.effective.setdefault((kind, name, principal), []).append(
            EffectivePrivilege(privilege=Privilege(privilege))
        )

    def inherit(
        self,
        kind: str,
        name: str,
        privilege: str,
        source: tuple[SecurableType, str],
        principal: str = SP,
    ) -> None:
        self.effective.setdefault((kind, name, principal), []).append(
            EffectivePrivilege(
                privilege=Privilege(privilege),
                inherited_from_type=source[0],
                inherited_from_name=source[1],
            )
        )

    def schemas(self, catalog: str) -> list[str]:
        prefix = f"{catalog}."
        names = {*self.tables, *self.functions, *self.volumes, *self.models}
        return sorted(name for name in names if name.startswith(prefix))


def with_contract() -> World:
    world = World()
    for kind, name, privilege in contract():
        world.grant(kind, name, privilege)
    return world


def recorder(
    log: list[tuple[str, tuple[Any, ...], dict[str, Any]]],
    name: str,
    body: Callable[..., Any],
) -> Callable[..., Any]:
    def call(*args: object, **kwargs: object) -> object:
        log.append((name, args, kwargs))
        return body(*args, **kwargs)

    return call


def listing(world: World, items: list[Any]) -> Iterator[Any]:
    if world.list_error is not None:
        raise world.list_error
    return iter(items)


def reader_client(
    world: World,
    *,
    me: User | Exception | None = None,
    workspace: int = WORKSPACE,
) -> SimpleNamespace:
    log = world.reader_calls
    signed_in = me or User(user_name=SP)

    def who() -> User:
        if isinstance(signed_in, Exception):
            raise signed_in
        return signed_in

    def schemas(catalog_name: str, **_: object) -> Iterator[SchemaInfo]:
        return listing(
            world, [SchemaInfo(full_name=s) for s in world.schemas(catalog_name)]
        )

    def tables(catalog_name: str, schema_name: str, **_: object) -> Iterator[TableInfo]:
        schema = f"{catalog_name}.{schema_name}"
        return listing(
            world,
            [
                TableInfo(full_name=f"{schema}.{t}", table_type=kind)
                for t, kind in world.tables.get(schema, [])
            ],
        )

    def in_schema(
        found: dict[str, list[str]], info: Callable[..., Any]
    ) -> Callable[..., Iterator[Any]]:
        def items(
            catalog_name: str | None = None, schema_name: str | None = None, **_: object
        ) -> Iterator[Any]:
            schema = f"{catalog_name}.{schema_name}"
            return listing(
                world, [info(full_name=f"{schema}.{n}") for n in found.get(schema, [])]
            )

        return items

    return SimpleNamespace(
        get_workspace_id=recorder(log, "get_workspace_id", lambda: workspace),
        current_user=SimpleNamespace(me=recorder(log, "me", who)),
        metastores=SimpleNamespace(
            current=recorder(
                log,
                "metastores.current",
                lambda: MetastoreAssignment(
                    workspace_id=WORKSPACE, metastore_id=METASTORE
                ),
            )
        ),
        catalogs=SimpleNamespace(
            list=recorder(
                log,
                "catalogs.list",
                lambda **_: listing(
                    world, [CatalogInfo(name=c, full_name=c) for c in world.catalogs]
                ),
            )
        ),
        schemas=SimpleNamespace(list=recorder(log, "schemas.list", schemas)),
        tables=SimpleNamespace(list=recorder(log, "tables.list", tables)),
        functions=SimpleNamespace(
            list=recorder(
                log, "functions.list", in_schema(world.functions, FunctionInfo)
            )
        ),
        volumes=SimpleNamespace(
            list=recorder(log, "volumes.list", in_schema(world.volumes, VolumeInfo))
        ),
        registered_models=SimpleNamespace(
            list=recorder(
                log,
                "registered_models.list",
                in_schema(world.models, RegisteredModelInfo),
            )
        ),
        external_locations=SimpleNamespace(
            list=recorder(
                log,
                "external_locations.list",
                lambda **_: listing(
                    world,
                    [ExternalLocationInfo(name=n) for n in world.external_locations],
                ),
            )
        ),
        storage_credentials=SimpleNamespace(
            list=recorder(
                log,
                "storage_credentials.list",
                lambda **_: listing(
                    world,
                    [StorageCredentialInfo(name=n) for n in world.storage_credentials],
                ),
            )
        ),
        credentials=SimpleNamespace(
            list_credentials=recorder(
                log,
                "credentials.list_credentials",
                lambda **_: listing(
                    world,
                    [
                        CredentialInfo(name=n, purpose=CredentialPurpose.SERVICE)
                        for n in world.service_credentials
                    ],
                ),
            )
        ),
        connections=SimpleNamespace(
            list=recorder(
                log,
                "connections.list",
                lambda **_: listing(
                    world, [ConnectionInfo(name=n) for n in world.connections]
                ),
            )
        ),
    )


def operator_client(world: World, *, workspace: int = WORKSPACE) -> SimpleNamespace:
    log = world.operator_calls

    def get_effective(
        securable_type: str,
        full_name: str,
        *,
        principal: str | None = None,
        max_results: int | None = None,
        page_token: str | None = None,
    ) -> EffectivePermissionsList:
        if world.effective_error is not None:
            raise world.effective_error
        assert principal is not None
        assert max_results == 0
        found = world.effective.get((securable_type, full_name, principal), [])
        pages = [
            found[i : i + world.page_size]
            for i in range(0, len(found), world.page_size)
        ] or [[]]
        if world.empty_first_page:
            pages = [[], *pages]
        index = int(page_token or 0)
        page = pages[index]
        return EffectivePermissionsList(
            privilege_assignments=(
                [EffectivePrivilegeAssignment(principal=principal, privileges=page)]
                if page
                else []
            ),
            next_page_token=str(index + 1) if index + 1 < len(pages) else None,
        )

    return SimpleNamespace(
        get_workspace_id=recorder(log, "get_workspace_id", lambda: workspace),
        current_user=SimpleNamespace(
            me=recorder(log, "me", lambda: User(id=OPERATOR_ID, user_name="op"))
        ),
        grants=SimpleNamespace(
            get_effective=recorder(log, "grants.get_effective", get_effective)
        ),
    )


def read(  # noqa: PLR0913
    world: World,
    *,
    reader: SimpleNamespace | None = None,
    operator: SimpleNamespace | None = None,
    identities: ReaderIdentities = IDENTITIES,
    max_calls: int = MAX_GRANT_READ_CALLS,
    seconds: float = GRANT_READ_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> ReaderGrants:
    return read_reader_grants(
        reader or reader_client(world),  # type: ignore[arg-type]
        operator or operator_client(world),  # type: ignore[arg-type]
        SCOPE,
        identities,
        max_calls=max_calls,
        seconds=seconds,
        clock=clock,
    )


def effective_calls(world: World) -> list[tuple[str, str, str | None]]:
    return [
        (args[0], args[1], kwargs["principal"])
        for name, args, kwargs in world.operator_calls
        if name == "grants.get_effective"
    ]


def direct(privilege: str, on_type: str, on_name: str, who: str = SP) -> GrantRow:
    return GrantRow(grantee=who, privilege=privilege, on_type=on_type, on_name=on_name)


CONTRACT_ROWS = [
    direct(privilege, kind.upper(), name) for kind, name, privilege in contract()
]


# The identities.


def test_the_identities_are_the_reader_its_groups_and_account_users() -> None:
    me = User(
        user_name=SP,
        groups=[
            ComplexValue(display=GROUP, type="direct"),
            ComplexValue(display=NESTED, type="indirect"),
        ],
    )
    world = World()
    identities = read_reader_identities(
        reader_client(world, me=me),  # type: ignore[arg-type]
        APP,
    )
    assert identities == IDENTITIES
    assert identities.principals() == PRINCIPALS
    assert [name for name, _, _ in world.reader_calls] == ["me"]


def test_account_users_listed_by_me_is_not_read_twice() -> None:
    identities = ReaderIdentities(
        app_id=SP, groups=[ReaderGroup(name=ACCOUNT_USERS, membership="direct")]
    )
    assert identities.principals() == [SP, ACCOUNT_USERS]


@pytest.mark.parametrize(
    ("me", "message"),
    [
        pytest.param(User(user_name="someone@example.com"), "signed in", id="person"),
        pytest.param(User(user_name=str(uuid.uuid4())), "signed in", id="other-sp"),
        pytest.param(User(), "signed in", id="no-user-name"),
        pytest.param(
            User(user_name=SP, groups=[ComplexValue(type="direct")]),
            "a group the reader belongs to has no name",
            id="group-without-name",
        ),
        pytest.param(
            User(user_name=SP, groups=[ComplexValue(display=GROUP, type="owner")]),
            f"group {GROUP} has membership 'owner'",
            id="unknown-membership",
        ),
        pytest.param(
            User(
                user_name=SP,
                groups=[
                    ComplexValue(display=GROUP, type="direct"),
                    ComplexValue(display=GROUP, type="indirect"),
                ],
            ),
            f"lists group {GROUP} twice",
            id="group-twice",
        ),
        pytest.param(PermissionDenied("no"), "could not read the reader's groups"),
        pytest.param(requests.ConnectionError("down"), "could not read the reader"),
        pytest.param(TimeoutError("retries"), "could not read the reader's groups"),
    ],
)
def test_a_bad_identity_read_raises(me: User | Exception, message: str) -> None:
    with pytest.raises(InfraError) as raised:
        read_reader_identities(
            reader_client(World(), me=me),  # type: ignore[arg-type]
            APP,
        )
    assert message in str(raised.value)


# The read.


def test_the_contract_grants_read_directly_pass() -> None:
    world = with_contract()
    grants = read(world)
    assert len(grants.rows) == len(CONTRACT_ROWS)
    assert set(grants.rows) == set(CONTRACT_ROWS)
    assert check_reader_grants(SCOPE, list(grants.rows)) == []


def test_the_reader_lists_and_the_operator_reads_each_identity() -> None:
    world = with_contract()
    grants = read(world)
    securables = [("metastore", METASTORE), ("catalog", CATALOG)]
    securables += [("schema", f"{CATALOG}.{schema}") for schema in SCHEMAS]
    for schema in sorted(f"{CATALOG}.{s}" for s in SCHEMAS):
        securables += [("table", f"{schema}.{t}") for t, _ in world.tables[schema]]
    assert sorted(effective_calls(world)) == sorted(
        (kind, name, who) for kind, name in securables for who in PRINCIPALS
    )
    assert {name for name, _, _ in world.operator_calls} == {
        "get_workspace_id",
        "me",
        "grants.get_effective",
    }
    assert "grants.get_effective" not in {n for n, _, _ in world.reader_calls}
    assert grants.read.listed_as == SP
    assert grants.read.grants_read_as == OPERATOR_ID
    assert grants.read.groups == IDENTITIES.groups
    assert grants.read.principals == PRINCIPALS
    assert grants.read.securables == len(securables)
    assert grants.read.calls == len(world.reader_calls) + len(world.operator_calls)


def test_every_list_asks_for_browse_only_securables_too() -> None:
    world = with_contract()
    read(world)
    browse = {
        name
        for name, _, kwargs in world.reader_calls
        if kwargs.get("include_browse") is True
    }
    assert browse == {
        "catalogs.list",
        "schemas.list",
        "tables.list",
        "functions.list",
        "volumes.list",
        "registered_models.list",
        "external_locations.list",
    }


def test_every_securable_kind_is_read_with_its_grants_type() -> None:
    world = with_contract()
    world.functions[f"{CATALOG}.core"] = ["fn"]
    world.volumes[f"{CATALOG}.core"] = ["vol"]
    world.models[f"{CATALOG}.core"] = ["mdl"]
    world.external_locations = ["landing"]
    world.storage_credentials = ["cred"]
    world.service_credentials = ["svc"]
    world.connections = ["pg"]
    read(world)
    kinds = {(kind, name) for kind, name, who in effective_calls(world) if who == SP}
    assert {
        ("function", f"{CATALOG}.core.fn"),
        ("volume", f"{CATALOG}.core.vol"),
        ("function", f"{CATALOG}.core.mdl"),
        ("external_location", "landing"),
        ("storage_credential", "cred"),
        ("credential", "svc"),
        ("connection", "pg"),
    } <= kinds


def test_service_credentials_are_listed_by_purpose_service_only() -> None:
    world = with_contract()
    read(world)
    asked = [
        kwargs
        for name, _, kwargs in world.reader_calls
        if name == "credentials.list_credentials"
    ]
    assert asked == [{"purpose": CredentialPurpose.SERVICE}]


def test_the_contract_grants_read_through_inheritance_pass() -> None:
    world = with_contract()
    catalog = (SecurableType.CATALOG, CATALOG)
    for schema in SCHEMAS:
        name = f"{CATALOG}.{schema}"
        world.inherit("schema", name, "USE_CATALOG", catalog)
        for table in TABLES[schema]:
            world.inherit("table", f"{name}.{table}", "USE_CATALOG", catalog)
            world.inherit(
                "table", f"{name}.{table}", "USE_SCHEMA", (SecurableType.SCHEMA, name)
            )
    rows = list(read(world).rows)
    assert {(r.privilege, r.on_type, r.on_name) for r in rows} == {
        (r.privilege, r.on_type, r.on_name) for r in CONTRACT_ROWS
    }
    assert len(rows) == len({(r.privilege, r.on_type, r.on_name) for r in rows})
    assert check_reader_grants(SCOPE, rows) == []


def test_an_inherited_row_takes_its_source_and_is_deduplicated() -> None:
    world = with_contract()
    source = (SecurableType.CATALOG, "partner_demo_workspace_v2")
    for schema in SCHEMAS:
        world.inherit("schema", f"{CATALOG}.{schema}", "BROWSE", source, ACCOUNT_USERS)
    rows = [r for r in read(world).rows if r.privilege == "BROWSE"]
    assert rows == [
        GrantRow(
            grantee=ACCOUNT_USERS,
            privilege="BROWSE",
            on_type="CATALOG",
            on_name="partner_demo_workspace_v2",
            inherited_from="CATALOG partner_demo_workspace_v2",
        )
    ]


def test_a_select_inherited_from_a_whole_schema_is_refused_on_that_schema() -> None:
    world = with_contract()
    world.inherit(
        "table",
        f"{CATALOG}.core.product",
        "SELECT",
        (SecurableType.SCHEMA, f"{CATALOG}.core"),
        GROUP,
    )
    rows = list(read(world).rows)
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SCOPE, rows)
    assert str(raised.value).endswith(
        f"but {GROUP} holds SELECT on SCHEMA {CATALOG}.core"
    )


def test_a_metastore_grant_inherited_by_the_catalog_is_one_metastore_row() -> None:
    world = with_contract()
    metastore = (SecurableType.METASTORE, METASTORE)
    world.inherit("catalog", CATALOG, "USE_MARKETPLACE_ASSETS", metastore, SP)
    world.grant("metastore", METASTORE, "USE_MARKETPLACE_ASSETS", SP)
    rows = [r for r in read(world).rows if r.privilege == "USE_MARKETPLACE_ASSETS"]
    assert [(r.on_type, r.on_name) for r in rows] == [("METASTORE", METASTORE)]


@pytest.mark.parametrize("kind", [TableType.VIEW, TableType.MATERIALIZED_VIEW])
def test_a_view_in_a_contract_schema_is_refused_by_name(kind: TableType) -> None:
    world = with_contract()
    view = f"{CATALOG}.biz.v_driver_share"
    world.tables[f"{CATALOG}.biz"].append(("v_driver_share", kind))
    world.grant("table", view, "SELECT")
    rows = list(read(world).rows)
    assert direct("SELECT", "TABLE", view) in rows
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SCOPE, rows)
    assert str(raised.value).endswith(f"but {SP} holds SELECT on TABLE {view}")


@pytest.mark.parametrize("empty_first", [False, True])
def test_every_page_is_read(empty_first: bool) -> None:
    world = with_contract()
    for privilege in ("MODIFY", "APPLY_TAG", "READ_VOLUME"):
        world.grant("table", f"{CATALOG}.core.product", privilege)
    world.page_size = 1
    world.empty_first_page = empty_first
    rows = list(read(world).rows)
    assert {r.privilege for r in rows if r.on_name == f"{CATALOG}.core.product"} == {
        "SELECT",
        "MODIFY",
        "APPLY_TAG",
        "READ_VOLUME",
    }
    tokens = [
        kwargs["page_token"]
        for name, args, kwargs in world.operator_calls
        if name == "grants.get_effective"
        and args[1] == f"{CATALOG}.core.product"
        and kwargs["principal"] == SP
    ]
    assert tokens == [None, "1", "2", "3", *(["4"] if empty_first else [])]


# Incomplete, too large and failed reads.


def test_a_missing_contract_grant_is_an_incomplete_read() -> None:
    world = with_contract()
    world.effective.pop(("table", f"{CATALOG}.ref.chnl", SP))
    with pytest.raises(InfraError) as raised:
        read(world)
    assert str(raised.value) == (
        "reader grant read incomplete: no identity holds SELECT on TABLE "
        f"{CATALOG}.ref.chnl"
    )


def test_an_empty_read_is_incomplete() -> None:
    with pytest.raises(InfraError, match=r"^reader grant read incomplete: "):
        read(World())


def test_a_reader_that_cannot_list_the_contract_catalog_is_incomplete() -> None:
    world = with_contract()
    world.catalogs = []
    with pytest.raises(InfraError, match=r"^reader grant read incomplete: "):
        read(world)


def test_the_call_cap_raises_and_returns_nothing() -> None:
    world = with_contract()
    calls = read(world).read.calls
    assert read(with_contract(), max_calls=calls).read.calls == calls
    with pytest.raises(InfraError) as raised:
        read(with_contract(), max_calls=calls - 1)
    assert str(raised.value) == (
        f"reader grant read too large: more than {calls - 1} calls"
    )


def test_the_deadline_raises() -> None:
    ticks = itertools.count()
    with pytest.raises(InfraError) as raised:
        read(with_contract(), seconds=20.0, clock=lambda: float(next(ticks)))
    assert str(raised.value) == "reader grant read too large: over 20.0 seconds"


def test_the_deadline_is_checked_inside_a_long_list() -> None:
    world = with_contract()
    world.catalogs = [CATALOG, *(f"c{i}" for i in range(50))]
    now = [0.0]

    def clock() -> float:
        now[0] += 0.5
        return now[0]

    with pytest.raises(InfraError, match=r"too large: over 10\.0 seconds"):
        read(world, seconds=10.0, clock=clock)
    assert "schemas.list" not in {name for name, _, _ in world.reader_calls}


@pytest.mark.parametrize(
    "error",
    [
        NotFound("gone"),
        PermissionDenied("no"),
        requests.ConnectionError("down"),
        TimeoutError("retries"),
    ],
)
@pytest.mark.parametrize("where", ["list", "effective"])
def test_a_failed_read_raises(error: Exception, where: str) -> None:
    world = with_contract()
    if where == "list":
        world.list_error = error
    else:
        world.effective_error = error
    with pytest.raises(InfraError, match=r"^could not read reader grants$") as raised:
        read(world)
    assert raised.value.__cause__ is error


def test_a_workspace_mismatch_raises_before_any_list() -> None:
    world = with_contract()
    with pytest.raises(InfraError, match="not the same workspace"):
        read(world, operator=operator_client(world, workspace=WORKSPACE + 1))
    assert [n for n, _, _ in world.reader_calls] == ["get_workspace_id"]
    assert effective_calls(world) == []


def test_a_row_for_another_principal_raises() -> None:
    world = with_contract()
    operator = operator_client(world)
    real = operator.grants.get_effective

    def wrong(*args: object, **kwargs: object) -> EffectivePermissionsList:
        page: EffectivePermissionsList = real(*args, **kwargs)
        for assignment in page.privilege_assignments or []:
            assignment.principal = "admins"
        return page

    operator.grants.get_effective = wrong
    with pytest.raises(InfraError, match=f"for {SP} returned a row for admins"):
        read(world, operator=operator)


@pytest.mark.parametrize(
    ("privilege", "message"),
    [
        pytest.param(EffectivePrivilege(), "a privilege with no name", id="no-name"),
        pytest.param(
            EffectivePrivilege(
                privilege=Privilege.SELECT, inherited_from_type=SecurableType.SCHEMA
            ),
            "half an inherited source",
            id="type-only",
        ),
        pytest.param(
            EffectivePrivilege(privilege=Privilege.SELECT, inherited_from_name="x.y"),
            "half an inherited source",
            id="name-only",
        ),
    ],
)
def test_a_malformed_privilege_raises(
    privilege: EffectivePrivilege, message: str
) -> None:
    world = with_contract()
    world.effective[("catalog", CATALOG, GROUP)] = [privilege]
    with pytest.raises(InfraError, match=message):
        read(world)


@pytest.mark.parametrize(
    ("kind", "what"),
    [("connections", "connection"), ("service_credentials", "service credential")],
)
def test_a_securable_with_no_name_raises(kind: str, what: str) -> None:
    world = with_contract()
    setattr(world, kind, [""])
    with pytest.raises(InfraError, match=f"a {what} the reader lists has no name"):
        read(world)


def test_the_scope_must_be_databricks() -> None:
    snowflake = ReaderScope(Platform.SNOWFLAKE, SCOPE.allowed)
    world = with_contract()
    with pytest.raises(ConfigError, match="Databricks"):
        read_reader_grants(
            reader_client(world),  # type: ignore[arg-type]
            operator_client(world),  # type: ignore[arg-type]
            snowflake,
            IDENTITIES,
        )
    assert world.reader_calls == []
