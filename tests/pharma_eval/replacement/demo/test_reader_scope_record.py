"""The run record carries every named exception the checks matched.

SLICE.4 acceptance rules for the scope record:

- Each grant and endpoint row a named exception passed is in the record,
  with the answer that approved it. With none, the record says "none".
- Each listed warehouse a named exception passed is in the record too, or
  "none".
- On Databricks the record carries how the Unity Catalog grant read ran:
  who listed, who read the grants, the groups, the call count.
- On Databricks the record says what the server-side checks leave out:
  system.ai EXECUTE is unreadable, so AI Functions on system models are
  covered client-side only. Every securable type the read skips is named,
  and online tables. The four AI service types, AGENT_SERVICE, MCP_SERVICE,
  MODEL_PROVIDER_SERVICE and MODEL_SERVICE, are also named on their own line
  as a known limit, since a grant on one may reach paid model calls. A
  warehouse usable through a group is assumed to be listed.
- On Snowflake there is no endpoint, warehouse or Unity Catalog check, so
  each reads "not applicable". Passing any of those on Snowflake, or
  leaving one out on Databricks, is a programming error.
- On Snowflake the record carries the hierarchy check's record: the role
  memberships and grants it accepted and the roles held with no grants
  listed. Leaving it out on Snowflake, or passing one on Databricks, is a
  programming error. On Databricks it reads "not applicable".
"""

from __future__ import annotations

import json

import pytest
from databricks.sdk.service.catalog import SecurableType

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    AI_SERVICES_NOT_READ,
    DATABRICKS_NOT_CHECKED,
    GRANT_READ_TYPES,
    GRANT_TYPES_NOT_READ,
    NESTED_GROUP_NOT_READ,
    SYSTEM_AI_NOT_CHECKED,
    UNITY_CATALOG_NOT_READ,
    WAREHOUSE_GROUP_ASSUMPTION,
    AcceptedEndpointRow,
    AcceptedGrantRow,
    AcceptedRoleRow,
    AcceptedWarehouseRow,
    HierarchyRecord,
    ReaderGroup,
    ReaderScopeRecord,
    UnityCatalogRead,
    reader_scope_record,
)
from pharma_semantic.shared.tool_contract import Platform

GRANT = AcceptedGrantRow(
    grantee="account users",
    privilege="USE_CATALOG",
    on_type="CATALOG",
    on_name="partner_demo_workspace_v2",
    answer="Q12 (a)",
)
ENDPOINT = AcceptedEndpointRow(
    endpoint="databricks-claude-opus-5-5", level="CAN_QUERY", answer="Q13 (a2)"
)

WAREHOUSE = AcceptedWarehouseRow(warehouse_id="0a1b2c3d4e5f6789", answer="Q14 (a)")
UC_READ = UnityCatalogRead(
    listed_as="00000000-0000-4000-8000-000000000001",
    grants_read_as="7001",
    groups=[ReaderGroup(name="pharma-readers", membership="direct")],
    principals=[
        "00000000-0000-4000-8000-000000000001",
        "pharma-readers",
        "account users",
    ],
    securables=11,
    calls=52,
)
ROLE = AcceptedRoleRow(
    grantee="PUBLIC",
    on_type="DATABASE_ROLE",
    on_name="SNOWFLAKE.CORTEX_USER",
    answer="Q10 (c)",
    inherited_from="PHARMA_Q1_MARKET_ACCESS -> PUBLIC",
)
HIERARCHY = HierarchyRecord(
    accepted_roles=[ROLE], accepted_grants=[], held_no_grants=["SNOWFLAKE.X"]
)


def databricks(
    grants: list[AcceptedGrantRow],
    endpoints: list[AcceptedEndpointRow],
    warehouses: list[AcceptedWarehouseRow],
) -> ReaderScopeRecord:
    return reader_scope_record(
        Platform.DATABRICKS,
        grants,
        endpoints,
        warehouses=warehouses,
        unity_catalog=UC_READ,
    )


def snowflake(grants: list[AcceptedGrantRow]) -> ReaderScopeRecord:
    return reader_scope_record(
        Platform.SNOWFLAKE,
        grants,
        None,
        warehouses=None,
        unity_catalog=None,
        hierarchy=HIERARCHY,
    )


def dumped(record: ReaderScopeRecord) -> dict[str, object]:
    data: dict[str, object] = json.loads(record.model_dump_json())
    return data


def test_matched_rows_appear_in_the_written_record() -> None:
    record = databricks([GRANT], [ENDPOINT], [WAREHOUSE])
    assert dumped(record) == {
        "accepted_grants": [
            {
                "grantee": "account users",
                "privilege": "USE_CATALOG",
                "on_type": "CATALOG",
                "on_name": "partner_demo_workspace_v2",
                "answer": "Q12 (a)",
                "inherited_from": None,
            }
        ],
        "accepted_endpoints": [
            {
                "endpoint": "databricks-claude-opus-5-5",
                "level": "CAN_QUERY",
                "answer": "Q13 (a2)",
            }
        ],
        "accepted_warehouses": [
            {"warehouse_id": "0a1b2c3d4e5f6789", "answer": "Q14 (a)"}
        ],
        "unity_catalog_read": {
            "listed_as": "00000000-0000-4000-8000-000000000001",
            "grants_read_as": "7001",
            "groups": [{"name": "pharma-readers", "membership": "direct"}],
            "principals": [
                "00000000-0000-4000-8000-000000000001",
                "pharma-readers",
                "account users",
            ],
            "securables": 11,
            "calls": 52,
        },
        "not_checked": list(DATABRICKS_NOT_CHECKED),
        "hierarchy": "not applicable",
    }


def test_no_matched_rows_reads_none() -> None:
    record = databricks([], [], [])
    assert dumped(record)["accepted_grants"] == "none"
    assert dumped(record)["accepted_endpoints"] == "none"
    assert dumped(record)["accepted_warehouses"] == "none"


def test_the_databricks_record_names_the_unchecked_ai_functions() -> None:
    assert SYSTEM_AI_NOT_CHECKED == (
        "system.ai AI Functions: not checked server-side. system.ai EXECUTE is "
        "unreadable; AI Functions on system models are covered client-side only"
    )


def test_the_databricks_record_names_every_unchecked_part() -> None:
    assert DATABRICKS_NOT_CHECKED == (
        SYSTEM_AI_NOT_CHECKED,
        UNITY_CATALOG_NOT_READ,
        AI_SERVICES_NOT_READ,
        NESTED_GROUP_NOT_READ,
        WAREHOUSE_GROUP_ASSUMPTION,
    )
    assert UNITY_CATALOG_NOT_READ == (
        "Unity Catalog securable types not read: AGENT_SERVICE, CLEAN_ROOM, "
        "EXTERNAL_METADATA, FEATURE, MCP_SERVICE, MODEL_PROVIDER_SERVICE, "
        "MODEL_SERVICE, PIPELINE, PROVIDER, RECIPIENT, SHARE, SKILL, "
        "STAGING_TABLE, and online tables. The grant read covers the "
        "metastore, catalogs, schemas, tables and views, functions, volumes, "
        "registered models, external locations, storage credentials, service "
        "credentials and connections the reader lists. Registered models are "
        "read with the function type; unverified"
    )
    assert NESTED_GROUP_NOT_READ == (
        "a grant through a nested account group that SCIM Me does not list is not "
        "read; Stage B compares the reader's own effective grants with the union "
        "over its groups"
    )
    assert WAREHOUSE_GROUP_ASSUMPTION == (
        "a warehouse the reader can use through a group is assumed to appear in "
        "its list; unverified"
    )


def test_a_snowflake_record_has_no_databricks_checks() -> None:
    record = snowflake([GRANT])
    assert dumped(record)["accepted_endpoints"] == "not applicable"
    assert dumped(record)["accepted_warehouses"] == "not applicable"
    assert dumped(record)["unity_catalog_read"] == "not applicable"
    assert dumped(record)["not_checked"] == []
    assert dumped(record)["accepted_grants"] == [GRANT.model_dump()]


def test_a_snowflake_record_carries_the_hierarchy_record() -> None:
    record = snowflake([])
    assert record.hierarchy == HIERARCHY
    assert dumped(record)["hierarchy"] == {
        "accepted_roles": [
            {
                "grantee": "PUBLIC",
                "on_type": "DATABASE_ROLE",
                "on_name": "SNOWFLAKE.CORTEX_USER",
                "answer": "Q10 (c)",
                "inherited_from": "PHARMA_Q1_MARKET_ACCESS -> PUBLIC",
            }
        ],
        "accepted_grants": [],
        "held_no_grants": ["SNOWFLAKE.X"],
        "accepted_share_grants": [],
    }


def test_a_snowflake_record_needs_the_hierarchy_record() -> None:
    with pytest.raises(ConfigError, match="snowflake run needs the hierarchy"):
        reader_scope_record(
            Platform.SNOWFLAKE, [], None, warehouses=None, unity_catalog=None
        )


def test_a_hierarchy_record_on_databricks_is_refused() -> None:
    with pytest.raises(ConfigError, match="hierarchy record on a databricks run"):
        reader_scope_record(
            Platform.DATABRICKS,
            [],
            [],
            warehouses=[],
            unity_catalog=UC_READ,
            hierarchy=HIERARCHY,
        )


def test_the_record_refuses_a_missing_hierarchy_field() -> None:
    data = dumped(databricks([], [], []))
    del data["hierarchy"]
    with pytest.raises(ValueError, match="hierarchy"):
        ReaderScopeRecord.model_validate_json(json.dumps(data))


@pytest.mark.parametrize(
    ("endpoints", "warehouses", "unity_catalog"),
    [
        ([], None, None),
        (None, [], None),
        (None, None, UC_READ),
    ],
)
def test_databricks_rows_on_snowflake_are_refused(
    endpoints: list[AcceptedEndpointRow] | None,
    warehouses: list[AcceptedWarehouseRow] | None,
    unity_catalog: UnityCatalogRead | None,
) -> None:
    with pytest.raises(ConfigError, match="snowflake run"):
        reader_scope_record(
            Platform.SNOWFLAKE,
            [],
            endpoints,
            warehouses=warehouses,
            unity_catalog=unity_catalog,
            hierarchy=HIERARCHY,
        )


@pytest.mark.parametrize(
    ("endpoints", "warehouses", "unity_catalog"),
    [
        (None, [], UC_READ),
        ([], None, UC_READ),
        ([], [], None),
    ],
)
def test_a_databricks_record_needs_every_check(
    endpoints: list[AcceptedEndpointRow] | None,
    warehouses: list[AcceptedWarehouseRow] | None,
    unity_catalog: UnityCatalogRead | None,
) -> None:
    with pytest.raises(ConfigError, match="needs endpoint, warehouse"):
        reader_scope_record(
            Platform.DATABRICKS,
            [],
            endpoints,
            warehouses=warehouses,
            unity_catalog=unity_catalog,
        )


def test_every_sdk_securable_type_is_read_or_named_as_not_read() -> None:
    """An SDK bump that adds a securable type fails here until it is placed."""
    assert set(SecurableType) == GRANT_READ_TYPES | GRANT_TYPES_NOT_READ
    assert not GRANT_READ_TYPES & GRANT_TYPES_NOT_READ


def test_the_record_names_every_type_the_read_skips() -> None:
    for securable in GRANT_TYPES_NOT_READ:
        assert securable.value in UNITY_CATALOG_NOT_READ


def test_service_credentials_are_read() -> None:
    assert SecurableType.CREDENTIAL in GRANT_READ_TYPES


def test_the_four_ai_service_types_are_a_named_known_limit() -> None:
    services = {
        SecurableType.AGENT_SERVICE,
        SecurableType.MCP_SERVICE,
        SecurableType.MODEL_PROVIDER_SERVICE,
        SecurableType.MODEL_SERVICE,
    }
    assert services <= GRANT_TYPES_NOT_READ
    assert AI_SERVICES_NOT_READ == (
        "Unity Catalog AI service securables not read: AGENT_SERVICE, "
        "MCP_SERVICE, MODEL_PROVIDER_SERVICE and MODEL_SERVICE. The SDK has no "
        "list call for them, and a grant on one may reach paid model calls. A "
        "known limit: the client-side AI checks are the only block"
    )
