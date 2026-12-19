"""The four-table reader holds only the grants a table reader needs.

SLICE.4 acceptance rules for the grant check, fixture rows only:

- On Snowflake the reader may hold USAGE on a database, schema or warehouse
  and SELECT on a table. On Databricks it may hold USE_CATALOG, USE_SCHEMA
  and SELECT on a table. Case and spacing of the listed words do not matter.
- Any other grant ends the run, whatever the object's name: a function,
  procedure, external access integration, connection, role, database role
  such as SNOWFLAKE.CORTEX_USER on PUBLIC, ownership or EXECUTE.
- The error names every refused grant and who holds it.
- A row that is not all text is refused when it is built.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from pharma_eval.warehouse.demo import GrantRow, GrantScopeError, check_reader_grants
from pharma_eval.warehouse.errors import InfraError
from pharma_semantic.shared.tool_contract import Platform

READER = "PHARMA_Q1_MARKET_ACCESS"
SP = "8a0f4c52-0000-4000-8000-000000000045"


def grant(grantee: str, privilege: str, on_type: str, on_name: str) -> GrantRow:
    return GrantRow(
        grantee=grantee, privilege=privilege, on_type=on_type, on_name=on_name
    )


SNOWFLAKE_READER = [
    grant(READER, "USAGE", "DATABASE", "PHARMA_Q1_DEMO"),
    *(
        grant(READER, "USAGE", "SCHEMA", f"PHARMA_Q1_DEMO.{s}")
        for s in ("RAW_3P", "BIZ", "CORE", "REF")
    ),
    grant(READER, "USAGE", "WAREHOUSE", "PHARMA_BENCH_WH"),
    *(
        grant(READER, "SELECT", "TABLE", f"PHARMA_Q1_DEMO.{t}")
        for t in ("RAW_3P.RXT_WKLY", "BIZ.MKT_DEF_DRIVER", "CORE.PRODUCT", "REF.CHNL")
    ),
]
DATABRICKS_READER = [
    grant(SP, "USE_CATALOG", "CATALOG", "pharma_q1_demo"),
    *(
        grant(SP, "USE_SCHEMA", "SCHEMA", f"pharma_q1_demo.{s}")
        for s in ("raw_3p", "biz", "core", "ref")
    ),
    *(
        grant(SP, "SELECT", "TABLE", f"pharma_q1_demo.{t}")
        for t in ("raw_3p.rxt_wkly", "biz.mkt_def_driver", "core.product", "ref.chnl")
    ),
]


def test_the_planned_reader_grants_pass() -> None:
    check_reader_grants(Platform.SNOWFLAKE, SNOWFLAKE_READER)
    check_reader_grants(Platform.DATABRICKS, DATABRICKS_READER)


def test_a_role_with_no_grants_passes() -> None:
    check_reader_grants(Platform.SNOWFLAKE, [])


def test_case_and_spacing_do_not_matter() -> None:
    check_reader_grants(
        Platform.DATABRICKS, [grant(SP, "use catalog", "catalog", "pharma_q1_demo")]
    )
    check_reader_grants(
        Platform.SNOWFLAKE, [grant(READER, "usage", "Warehouse", "PHARMA_BENCH_WH")]
    )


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
            grant(READER, "OWNERSHIP", "TABLE", "PHARMA_Q1_DEMO.CORE.PRODUCT"),
            id="ownership",
        ),
        pytest.param(grant(READER, "USAGE", "MODEL", "ML.M1"), id="model"),
        pytest.param(grant(READER, "SELECT", "VIEW", "OTHER.V"), id="view"),
    ],
)
def test_a_snowflake_grant_beyond_reading_tables_ends_the_run(row: GrantRow) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(Platform.SNOWFLAKE, [*SNOWFLAKE_READER, row])
    assert f"{row.grantee} holds {row.privilege} on {row.on_type} {row.on_name}" in str(
        raised.value
    )
    assert isinstance(raised.value, InfraError)


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            grant(SP, "EXECUTE", "SCHEMA", "pharma_q1_demo.core"), id="execute-schema"
        ),
        pytest.param(
            grant(SP, "EXECUTE", "FUNCTION", "pharma_q1_demo.core.fetch"),
            id="execute-fn",
        ),
        pytest.param(grant(SP, "USE_CONNECTION", "CONNECTION", "web"), id="connection"),
        pytest.param(
            grant("account users", "ALL_PRIVILEGES", "CATALOG", "pharma_q1_demo"),
            id="all-privileges-on-account-users",
        ),
        pytest.param(
            grant(SP, "SELECT", "CATALOG", "pharma_demo"), id="select-catalog"
        ),
    ],
)
def test_a_databricks_grant_beyond_reading_tables_ends_the_run(row: GrantRow) -> None:
    with pytest.raises(GrantScopeError, match=row.on_name):
        check_reader_grants(Platform.DATABRICKS, [*DATABRICKS_READER, row])


def test_the_error_names_every_refused_grant() -> None:
    rows = [
        grant(READER, "USAGE", "FUNCTION", "A.B.F()"),
        grant("PUBLIC", "USAGE", "DATABASE_ROLE", "SNOWFLAKE.CORTEX_USER"),
    ]
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(Platform.SNOWFLAKE, rows)
    message = str(raised.value)
    assert "A.B.F()" in message
    assert "PUBLIC holds USAGE on DATABASE_ROLE SNOWFLAKE.CORTEX_USER" in message


def test_a_grant_on_one_platform_is_not_allowed_on_the_other() -> None:
    with pytest.raises(GrantScopeError):
        check_reader_grants(
            Platform.DATABRICKS, [grant(SP, "USAGE", "WAREHOUSE", "PHARMA_BENCH_WH")]
        )


def test_a_row_that_is_not_text_is_refused() -> None:
    with pytest.raises(ValidationError):
        GrantRow.model_validate(
            {"grantee": READER, "privilege": None, "on_type": "TABLE", "on_name": "X"}
        )
