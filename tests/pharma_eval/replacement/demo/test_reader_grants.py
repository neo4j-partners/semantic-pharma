"""The four-table reader holds only the grants it needs, on the four tables.

SLICE.4 acceptance rules for the grant check, fixture rows only:

- The allowed grants come from the table contract, never typed in by hand.
  On Snowflake: USAGE on the run's warehouse, the database and the four
  schemas, and SELECT on the four tables. On Databricks: USE_CATALOG on the
  catalog, USE_SCHEMA on the four schemas and SELECT on the four tables.
- The database or catalog is the run's own, such as PHARMA_Q1_DEMO or
  pharma_q1_demo. The schema and table parts always come from the contract.
- Case and spacing of the privilege and object type do not matter. The object
  name must match exactly: canonical upper case and unquoted on Snowflake,
  lower case on Databricks.
- Any other grant ends the run. That covers a grant of the right type on the
  wrong object, such as another table, schema, database, catalog or warehouse,
  and any grant of another type, such as a function, procedure, external
  access integration, connection, role, database role such as
  SNOWFLAKE.CORTEX_USER on PUBLIC, ownership or EXECUTE.
- The error names every refused grant and who holds it.
- A named exception passes one exact row only, keyed to Ryan's answer. The
  check returns each matched row for the run record. The shipped list is
  empty.
- A role, database role or application role can never be an exception. The
  check does not read what a role holds, so accepting one would accept grants
  nobody has seen.
- A row that is not all text is refused when it is built.
- The exception key is grantee, privilege, object type and object name. Where
  the platform says a grant is inherited from another securable, that is kept
  on the matched row for the run record but is never part of the key.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    ACCEPTED_GRANTS,
    AcceptedGrant,
    AcceptedGrantRow,
    GrantRow,
    GrantScopeError,
    ReaderScope,
    check_reader_grants,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import SnowflakeEndpoint
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.resources import DEFAULT_NAMES

READER = "PHARMA_Q1_MARKET_ACCESS"
SP = "8a0f4c52-0000-4000-8000-000000000045"
NAMES = SnowflakeNames(DEFAULT_NAMES, "PHARMA_BENCH")
ENDPOINT = SnowflakeEndpoint("HIYSSHM-EXAMPLE", "PHARMA_BENCH_WH", "PHARMA_BENCH")
SNOWFLAKE = ReaderScope.snowflake(ENDPOINT, NAMES)
DATABRICKS = ReaderScope.databricks("pharma_demo")
FIXTURE = Path(__file__).parent / "fixtures" / "snowflake_public_grants.json"
ROLE_TYPES = ("ROLE", "DATABASE_ROLE", "APPLICATION_ROLE")


def grant(grantee: str, privilege: str, on_type: str, on_name: str) -> GrantRow:
    return GrantRow(
        grantee=grantee, privilege=privilege, on_type=on_type, on_name=on_name
    )


SNOWFLAKE_READER = [
    grant(READER, "USAGE", "WAREHOUSE", "PHARMA_BENCH_WH"),
    grant(READER, "USAGE", "DATABASE", "PHARMA_BENCH"),
    *(
        grant(READER, "USAGE", "SCHEMA", f"PHARMA_BENCH.{s}")
        for s in ("RAW_3P", "BIZ", "CORE", "REF")
    ),
    *(
        grant(READER, "SELECT", "TABLE", f"PHARMA_BENCH.{t}")
        for t in ("RAW_3P.RXT_WKLY", "BIZ.MKT_DEF_DRIVER", "CORE.PRODUCT", "REF.CHNL")
    ),
]
DATABRICKS_READER = [
    grant(SP, "USE_CATALOG", "CATALOG", "pharma_demo"),
    *(
        grant(SP, "USE_SCHEMA", "SCHEMA", f"pharma_demo.{s}")
        for s in ("raw_3p", "biz", "core", "ref")
    ),
    *(
        grant(SP, "SELECT", "TABLE", f"pharma_demo.{t}")
        for t in ("raw_3p.rxt_wkly", "biz.mkt_def_driver", "core.product", "ref.chnl")
    ),
]


def public_rows() -> list[GrantRow]:
    """The 262 rows SHOW GRANTS TO ROLE PUBLIC returned in Stage A."""
    data = json.loads(FIXTURE.read_text())
    return [GrantRow.model_validate(r) for r in data["rows"]]


def refused_text(row: GrantRow) -> str:
    return f"{row.grantee} holds {row.privilege} on {row.on_type} {row.on_name}"


# The scope, built from the table contract.


def test_the_snowflake_scope_is_the_planned_ten_grants() -> None:
    assert SNOWFLAKE.platform is Platform.SNOWFLAKE
    assert SNOWFLAKE.allowed == frozenset(
        (row.privilege, row.on_type, row.on_name) for row in SNOWFLAKE_READER
    )
    assert len(SNOWFLAKE.allowed) == 10


def test_the_databricks_scope_is_the_planned_nine_grants() -> None:
    assert DATABRICKS.platform is Platform.DATABRICKS
    assert DATABRICKS.allowed == frozenset(
        (row.privilege, row.on_type, row.on_name) for row in DATABRICKS_READER
    )
    assert len(DATABRICKS.allowed) == 9


def test_an_unquoted_lower_case_warehouse_is_written_in_upper_case() -> None:
    endpoint = SnowflakeEndpoint("HIYSSHM-EXAMPLE", "pharma_bench_wh", "PHARMA_BENCH")
    assert ReaderScope.snowflake(endpoint, NAMES) == SNOWFLAKE


@pytest.mark.parametrize("warehouse", ['"PHARMA_BENCH_WH"', "WH-1", "", "A.B"])
def test_a_warehouse_that_is_not_a_plain_identifier_is_refused(warehouse: str) -> None:
    endpoint = SnowflakeEndpoint("HIYSSHM-EXAMPLE", warehouse, "PHARMA_BENCH")
    with pytest.raises(ConfigError, match="warehouse"):
        ReaderScope.snowflake(endpoint, NAMES)


def test_an_endpoint_on_another_database_is_refused() -> None:
    endpoint = SnowflakeEndpoint("HIYSSHM-EXAMPLE", "PHARMA_BENCH_WH", "OTHER_DB")
    with pytest.raises(ConfigError, match="OTHER_DB"):
        ReaderScope.snowflake(endpoint, NAMES)


def test_a_snowflake_run_on_its_own_database_scopes_that_database() -> None:
    endpoint = SnowflakeEndpoint("HIYSSHM-EXAMPLE", "PHARMA_BENCH_WH", "PHARMA_Q1_DEMO")
    names = SnowflakeNames(DEFAULT_NAMES, "PHARMA_Q1_DEMO")
    scope = ReaderScope.snowflake(endpoint, names)
    assert ("USAGE", "DATABASE", "PHARMA_Q1_DEMO") in scope.allowed
    assert ("SELECT", "TABLE", "PHARMA_Q1_DEMO.CORE.PRODUCT") in scope.allowed
    assert ("USAGE", "SCHEMA", "PHARMA_Q1_DEMO.RAW_3P") in scope.allowed
    assert not any("PHARMA_BENCH." in name for _, _, name in scope.allowed)
    assert len(scope.allowed) == 10


@pytest.mark.parametrize("catalog", ["pharma_q1_demo", "PHARMA_Q1_DEMO"])
def test_a_databricks_run_on_its_own_catalog_scopes_that_catalog(catalog: str) -> None:
    scope = ReaderScope.databricks(catalog)
    assert scope.allowed == frozenset(
        (privilege, on_type, name.replace("pharma_demo", "pharma_q1_demo", 1))
        for privilege, on_type, name in DATABRICKS.allowed
    )
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(scope, DATABRICKS_READER)
    assert f"{SP} holds SELECT on TABLE pharma_demo.core.product" in str(raised.value)


@pytest.mark.parametrize("catalog", ["`pharma_demo`", "pharma-demo", "", "a.b"])
def test_a_catalog_that_is_not_a_plain_identifier_is_refused(catalog: str) -> None:
    with pytest.raises(ConfigError, match="catalog"):
        ReaderScope.databricks(catalog)


# The check.


def test_the_planned_reader_grants_pass() -> None:
    assert check_reader_grants(SNOWFLAKE, SNOWFLAKE_READER) == []
    assert check_reader_grants(DATABRICKS, DATABRICKS_READER) == []


def test_a_role_with_no_grants_passes() -> None:
    assert check_reader_grants(SNOWFLAKE, []) == []


def test_case_and_spacing_of_privilege_and_type_do_not_matter() -> None:
    check_reader_grants(
        DATABRICKS, [grant(SP, "use catalog", "catalog", "pharma_demo")]
    )
    check_reader_grants(
        SNOWFLAKE, [grant(READER, "usage", "Warehouse", "PHARMA_BENCH_WH")]
    )


@pytest.mark.parametrize(
    ("scope", "row"),
    [
        pytest.param(
            SNOWFLAKE,
            grant(READER, "USAGE", "WAREHOUSE", "pharma_bench_wh"),
            id="snowflake-lower-case",
        ),
        pytest.param(
            SNOWFLAKE,
            grant(READER, "SELECT", "TABLE", 'PHARMA_BENCH.CORE."PRODUCT"'),
            id="snowflake-quoted",
        ),
        pytest.param(
            SNOWFLAKE,
            grant(READER, "USAGE", "DATABASE", " PHARMA_BENCH"),
            id="snowflake-space",
        ),
        pytest.param(
            DATABRICKS,
            grant(SP, "USE_CATALOG", "CATALOG", "PHARMA_DEMO"),
            id="databricks-upper-case",
        ),
        pytest.param(
            DATABRICKS,
            grant(SP, "SELECT", "TABLE", "`pharma_demo`.core.product"),
            id="databricks-quoted",
        ),
    ],
)
def test_a_name_that_is_not_canonical_is_refused(
    scope: ReaderScope, row: GrantRow
) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(scope, [row])
    assert refused_text(row) in str(raised.value)


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            grant(READER, "SELECT", "TABLE", "PHARMA_BENCH.CORE.CUSTOMER"),
            id="table-outside-the-four",
        ),
        pytest.param(
            grant(READER, "SELECT", "TABLE", "PHARMA_BENCH.BIZ.PRODUCT"),
            id="same-table-other-schema",
        ),
        pytest.param(
            grant(READER, "SELECT", "TABLE", "OTHER_DB.CORE.PRODUCT"),
            id="same-table-other-database",
        ),
        pytest.param(
            grant(READER, "USAGE", "DATABASE", "SNOWFLAKE_SAMPLE_DATA"),
            id="other-database",
        ),
        pytest.param(
            grant(READER, "USAGE", "SCHEMA", "PHARMA_BENCH.PUBLIC"),
            id="other-schema",
        ),
        pytest.param(
            grant(READER, "USAGE", "SCHEMA", "OTHER_DB.CORE"),
            id="same-schema-other-database",
        ),
        pytest.param(
            grant(READER, "USAGE", "WAREHOUSE", "COMPUTE_WH"), id="other-warehouse"
        ),
    ],
)
def test_a_snowflake_grant_on_another_object_ends_the_run(row: GrantRow) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SNOWFLAKE, [*SNOWFLAKE_READER, row])
    assert str(raised.value) == (
        f"the reader may only read the four tables, but {refused_text(row)}"
    )


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            grant(SP, "USE_CATALOG", "CATALOG", "supplychain"), id="other-catalog"
        ),
        pytest.param(
            grant(SP, "USE_SCHEMA", "SCHEMA", "pharma_demo.default"),
            id="other-schema",
        ),
        pytest.param(
            grant(SP, "USE_SCHEMA", "SCHEMA", "pharma_demo.information_schema"),
            id="information-schema",
        ),
        pytest.param(
            grant(SP, "SELECT", "TABLE", "pharma_demo.core.customer"),
            id="table-outside-the-four",
        ),
        pytest.param(
            grant(SP, "SELECT", "TABLE", "supplychain.core.product"),
            id="same-table-other-catalog",
        ),
    ],
)
def test_a_databricks_grant_on_another_object_ends_the_run(row: GrantRow) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(DATABRICKS, [*DATABRICKS_READER, row])
    assert refused_text(row) in str(raised.value)


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            grant(READER, "USAGE", "FUNCTION", "UTIL.NET.HTTP_REQUEST(VARCHAR)"),
            id="function",
        ),
        pytest.param(
            grant(READER, "USAGE", "PROCEDURE", "UTIL.NET.FETCH(VARCHAR)"),
            id="procedure",
        ),
        pytest.param(grant(READER, "USAGE", "INTEGRATION", "WEB_EAI"), id="eai"),
        pytest.param(
            grant("PUBLIC", "USAGE", "DATABASE_ROLE", "SNOWFLAKE.CORTEX_USER"),
            id="cortex-user-on-public",
        ),
        pytest.param(grant(READER, "USAGE", "ROLE", "PHARMA_DATA_READER"), id="role"),
        pytest.param(
            grant(READER, "OWNERSHIP", "TABLE", "PHARMA_BENCH.CORE.PRODUCT"),
            id="ownership",
        ),
        pytest.param(grant(READER, "USAGE", "MODEL", "ML.M1"), id="model"),
        pytest.param(
            grant(READER, "SELECT", "VIEW", "PHARMA_BENCH.CORE.PRODUCT"), id="view"
        ),
    ],
)
def test_a_snowflake_grant_beyond_reading_tables_ends_the_run(row: GrantRow) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SNOWFLAKE, [*SNOWFLAKE_READER, row])
    assert refused_text(row) in str(raised.value)
    assert isinstance(raised.value, InfraError)


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            grant(SP, "EXECUTE", "SCHEMA", "pharma_demo.core"), id="execute-schema"
        ),
        pytest.param(
            grant(SP, "EXECUTE", "FUNCTION", "pharma_demo.core.fetch"),
            id="execute-fn",
        ),
        pytest.param(grant(SP, "USE_CONNECTION", "CONNECTION", "web"), id="connection"),
        pytest.param(
            grant("account users", "ALL_PRIVILEGES", "CATALOG", "pharma_demo"),
            id="all-privileges-on-account-users",
        ),
        pytest.param(
            grant(SP, "SELECT", "CATALOG", "pharma_demo"), id="select-catalog"
        ),
    ],
)
def test_a_databricks_grant_beyond_reading_tables_ends_the_run(row: GrantRow) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(DATABRICKS, [*DATABRICKS_READER, row])
    assert refused_text(row) in str(raised.value)


def test_the_error_names_every_refused_grant() -> None:
    rows = [
        grant(READER, "USAGE", "FUNCTION", "A.B.F()"),
        grant("PUBLIC", "USAGE", "DATABASE_ROLE", "SNOWFLAKE.CORTEX_USER"),
    ]
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SNOWFLAKE, rows)
    message = str(raised.value)
    assert "A.B.F()" in message
    assert "PUBLIC holds USAGE on DATABASE_ROLE SNOWFLAKE.CORTEX_USER" in message


def test_a_grant_on_one_platform_is_not_allowed_on_the_other() -> None:
    with pytest.raises(GrantScopeError):
        check_reader_grants(
            DATABRICKS, [grant(SP, "USAGE", "WAREHOUSE", "PHARMA_BENCH_WH")]
        )


def test_a_row_that_is_not_text_is_refused() -> None:
    with pytest.raises(ValidationError):
        GrantRow.model_validate(
            {"grantee": READER, "privilege": None, "on_type": "TABLE", "on_name": "X"}
        )


# The recorded PUBLIC rows from Stage A.


def test_every_recorded_public_row_is_refused() -> None:
    rows = public_rows()
    assert len(rows) == 262
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SNOWFLAKE, [*SNOWFLAKE_READER, *rows])
    message = str(raised.value)
    assert all(refused_text(row) in message for row in rows)
    for warehouse in ("AURA_DEMO", "COMPUTE_WH", "MY_WH", "WC2026_WH"):
        assert f"PUBLIC holds USAGE on WAREHOUSE {warehouse}" in message


def test_the_recorded_rows_pass_only_as_named_exceptions() -> None:
    rows = [r for r in public_rows() if r.on_type not in ROLE_TYPES]
    assert len(rows) == 246
    accepted = tuple(
        AcceptedGrant("Q10 (a)", r.grantee, r.privilege, r.on_type, r.on_name)
        for r in rows
    )
    matched = check_reader_grants(SNOWFLAKE, [*SNOWFLAKE_READER, *rows], accepted)
    assert len(matched) == 246
    assert {m.answer for m in matched} == {"Q10 (a)"}
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SNOWFLAKE, rows, accepted[1:])
    assert str(raised.value) == (
        f"the reader may only read the four tables, but {refused_text(rows[0])}"
    )


def test_the_recorded_role_rows_can_never_be_exceptions() -> None:
    roles = [r for r in public_rows() if r.on_type in ROLE_TYPES]
    assert len(roles) == 16
    assert {r.on_type for r in roles} == set(ROLE_TYPES)
    for r in roles:
        with pytest.raises(ValueError, match="role"):
            AcceptedGrant("Q10 (a)", r.grantee, r.privilege, r.on_type, r.on_name)


# Named exceptions.

EXTRA = grant("PUBLIC", "USAGE", "WAREHOUSE", "COMPUTE_WH")
EXCEPTION = AcceptedGrant("Q10 (a)", "PUBLIC", "USAGE", "WAREHOUSE", "COMPUTE_WH")


def test_the_shipped_exception_list_is_empty() -> None:
    assert ACCEPTED_GRANTS == ()
    with pytest.raises(GrantScopeError):
        check_reader_grants(SNOWFLAKE, [*SNOWFLAKE_READER, EXTRA])


def test_an_accepted_row_passes_and_is_returned() -> None:
    matched = check_reader_grants(SNOWFLAKE, [*SNOWFLAKE_READER, EXTRA], (EXCEPTION,))
    assert matched == [
        AcceptedGrantRow(
            grantee="PUBLIC",
            privilege="USAGE",
            on_type="WAREHOUSE",
            on_name="COMPUTE_WH",
            answer="Q10 (a)",
        )
    ]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(grant(READER, "USAGE", "WAREHOUSE", "COMPUTE_WH"), id="grantee"),
        pytest.param(
            grant("PUBLIC", "OPERATE", "WAREHOUSE", "COMPUTE_WH"), id="privilege"
        ),
        pytest.param(grant("PUBLIC", "USAGE", "DATABASE", "COMPUTE_WH"), id="on-type"),
        pytest.param(grant("PUBLIC", "USAGE", "WAREHOUSE", "MY_WH"), id="on-name"),
        pytest.param(grant("PUBLIC", "usage", "WAREHOUSE", "COMPUTE_WH"), id="case"),
    ],
)
def test_a_row_differing_in_one_field_from_an_exception_raises(row: GrantRow) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SNOWFLAKE, [*SNOWFLAKE_READER, row], (EXCEPTION,))
    assert refused_text(row) in str(raised.value)


@pytest.mark.parametrize(
    "answer", ["", "answer 13", "Q10", "Q10 a", "q10 (a)", "Q10 (a) and more"]
)
def test_an_exception_answer_has_a_fixed_form(answer: str) -> None:
    with pytest.raises(ValueError, match="answer"):
        AcceptedGrant(answer, "PUBLIC", "USAGE", "WAREHOUSE", "X")


@pytest.mark.parametrize(
    "on_type", [*ROLE_TYPES, "database role", "Application_Role", "role"]
)
def test_a_role_row_cannot_be_an_exception(on_type: str) -> None:
    with pytest.raises(ValueError, match="role"):
        AcceptedGrant("Q10 (a)", "PUBLIC", "USAGE", on_type, "SNOWFLAKE.CORTEX_USER")


def test_an_exception_with_an_empty_field_is_refused() -> None:
    with pytest.raises(ValueError, match="empty"):
        AcceptedGrant("Q10 (a)", "PUBLIC", "USAGE", "", "X")


def test_inherited_from_is_kept_on_the_matched_row_but_not_matched_on() -> None:
    inherited = GrantRow(
        grantee="account users",
        privilege="USE_SCHEMA",
        on_type="SCHEMA",
        on_name="partner_demo_workspace_v2.default",
        inherited_from="CATALOG partner_demo_workspace_v2",
    )
    accepted = (
        AcceptedGrant(
            "Q12 (a)",
            "account users",
            "USE_SCHEMA",
            "SCHEMA",
            "partner_demo_workspace_v2.default",
        ),
    )
    matched = check_reader_grants(DATABRICKS, [*DATABRICKS_READER, inherited], accepted)
    assert matched == [
        AcceptedGrantRow(
            grantee="account users",
            privilege="USE_SCHEMA",
            on_type="SCHEMA",
            on_name="partner_demo_workspace_v2.default",
            answer="Q12 (a)",
            inherited_from="CATALOG partner_demo_workspace_v2",
        )
    ]


def test_an_inherited_planned_grant_passes() -> None:
    row = GrantRow(
        grantee=SP,
        privilege="USE_SCHEMA",
        on_type="SCHEMA",
        on_name="pharma_demo.core",
        inherited_from="CATALOG pharma_demo",
    )
    assert check_reader_grants(DATABRICKS, [row]) == []
