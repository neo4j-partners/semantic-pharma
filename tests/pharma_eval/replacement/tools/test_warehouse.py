"""Exercise W with native LangChain tools and no warehouse connection."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain.tools import BaseTool, ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import ValidationError

from pharma_eval.tool_context import Arm, AttemptContext, ToolInfraError
from pharma_eval.tools.warehouse import TableCatalog, make_run_sql, warehouse_tools
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal, SnowflakeCredentials
from pharma_eval.warehouse.sql import (
    QueryResult,
    SqlBackend,
    SqlExecutionError,
    SqlTimeoutError,
)
from pharma_semantic.shared.tool_contract import (
    BASE_TOOL_SCHEMAS,
    SNOWFLAKE_BASE_TOOL_SCHEMAS,
    Platform,
)
from pharma_settings.roles import Role

USER = Principal(role=Role.FIELD_SALES, name="private-user")
CTX = AttemptContext(
    "run",
    USER.role.value,
    ("analysis", "reporting"),
    "databricks",
    USER.name,
    "try-1",
    arm="W",
    question_id="Q1",
)
SQL = "SELECT 42 AS total"


def backend(platform: Platform = Platform.DATABRICKS) -> Mock:
    db = Mock(spec=SqlBackend, platform=platform)
    db.execute.return_value = QueryResult(["total"], [[42]], statement_id="stmt-1")
    return db


def call(
    tool: BaseTool, context: AttemptContext = CTX, /, **args: object
) -> ToolMessage:
    runtime: ToolRuntime[AttemptContext] = ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="t1",
        store=None,
    )
    result = tool.invoke({"runtime": runtime, **args})
    assert isinstance(result, ToolMessage)
    assert result.tool_call_id == "t1"
    assert isinstance(result.content, str)
    assert USER.name not in result.content and "stmt-1" not in result.content
    return result


def payload(message: ToolMessage) -> dict[str, object]:
    assert isinstance(message.content, str)
    value = json.loads(message.content)
    assert isinstance(value, dict)
    return value


@pytest.mark.parametrize("platform", [Platform.DATABRICKS, Platform.SNOWFLAKE])
def test_native_read_and_artifact(platform: Platform) -> None:
    db = backend(platform)
    context = replace(CTX, warehouse=platform.value)
    result = call(make_run_sql(db, USER), context, sql=SQL)
    db.execute.assert_called_once_with(SQL, USER, 200, 60)
    assert result.status == "success"
    assert payload(result) == {
        "result": {
            "columns": ["total"],
            "rows": [[42]],
            "row_count": 1,
            "truncated": False,
        },
        "meta": {"truncated": False, "sql": [{"sql": SQL}]},
    }
    audit = result.artifact
    assert audit["status"] == "success" and audit["tool_call_id"] == "t1"
    assert audit["statements"] == [
        {
            "statement_id": "stmt-1",
            "sql": SQL,
            "started_at": audit["started_at"],
            "status": "success",
            "rows_returned": 1,
        }
    ]
    assert audit["arm"] == "W" and audit["question_id"] == "Q1"
    assert audit["purposes"] == ["analysis", "reporting"]
    assert audit["principal"] == USER.name and audit["role"] == USER.role.value
    assert audit["attempt_id"] == CTX.attempt_id and audit["run_id"] == CTX.run_id
    assert audit["warehouse"] == platform.value and audit["started_at"]


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM core.sales",
        "SELECT 1; SELECT 2",
        "SELECT * FROM pharma_semantic.metrics.x",
        "SELECT * FROM staging.data",
    ],
)
def test_guard_rejections_are_not_executions(sql: str) -> None:
    db = backend(Platform.SNOWFLAKE)
    result = call(make_run_sql(db, USER), replace(CTX, warehouse="snowflake"), sql=sql)
    assert result.status == "error" and result.artifact["status"] == "blocked"
    (statement,) = result.artifact["statements"]
    assert statement["sql"] == sql and statement["statement_id"] is None
    assert statement["status"] == "blocked"
    assert payload(result)["result"] is None
    db.execute.assert_not_called()


def test_identity_and_input_checks_before_dispatch() -> None:
    db = backend()
    run = make_run_sql(db, USER)
    for context in (
        replace(CTX, role=Role.MARKET_ACCESS.value),
        replace(CTX, principal="other"),
        replace(CTX, warehouse="snowflake"),
        replace(CTX, purposes=("analysis", " ")),
        replace(CTX, question_id=" "),
        replace(CTX, arm="K"),
    ):
        with pytest.raises(ValueError):
            call(run, context, sql=SQL)
    for field in ("role", "principal", "arm", "question_id", "purposes", "warehouse"):
        with pytest.raises(ValidationError):
            call(run, sql=SQL, **{field: "other"})
    with pytest.raises(ValidationError):
        call(run, sql=42)
    with pytest.raises(ValidationError):
        call(run)
    with pytest.raises(TypeError, match="trusted tool runtime"):
        call(run, sql=SQL, runtime={"context": {}})
    with pytest.raises(ValueError):
        make_run_sql(backend(Platform.FABRIC), USER)
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "arm, platform",
    [
        ("W", Platform.DATABRICKS),
        ("K", Platform.DATABRICKS),
        ("N", Platform.DATABRICKS),
        ("D", Platform.DATABRICKS),
        ("W", Platform.SNOWFLAKE),
        ("K", Platform.SNOWFLAKE),
    ],
)
def test_base_sql_fence(arm: Arm, platform: Platform) -> None:
    db = backend(platform)
    context = replace(CTX, arm=arm, warehouse=platform.value, purposes=())
    run = make_run_sql(db, USER, arm=arm)
    result = call(run, context, sql="SELECT * FROM pharma_semantic.metrics.x")
    assert result.artifact["status"] == "blocked"
    assert result.artifact["purposes"] == []
    db.execute.assert_not_called()


def test_arm_and_layer_reader_isolation(root: Path) -> None:
    db = backend(Platform.SNOWFLAKE)
    credentials = SnowflakeCredentials(
        user="TEST_USER", private_key_path="TEST_PATH", role="MARKET_ACCESS"
    )
    with pytest.raises(ValueError, match="persona"):
        make_run_sql(db, replace(USER, snowflake=credentials))
    catalog = TableCatalog.load(
        root / "eval/config/tables.snowflake.json", {"SNOWFLAKE_DATABASE": "SYNTHETIC"}
    )
    for invalid in ("D", "N", "G", "S"):
        with pytest.raises(ValueError):
            warehouse_tools(db, USER, catalog, arm=invalid)
    for invalid_dbx in ("S", "G"):
        with pytest.raises(ValueError):
            make_run_sql(backend(), USER, arm=invalid_dbx)
    db.layer_reader = True
    for invalid_base in ("W", "K"):
        with pytest.raises(ValueError):
            warehouse_tools(db, USER, catalog, arm=invalid_base)
    ctx = replace(CTX, arm="S", warehouse="snowflake")
    listing, describe, run = warehouse_tools(db, USER, catalog, arm="S")
    for base, args in (
        (listing, {}),
        (describe, {"table": "bom"}),
        (run, {"sql": SQL}),
    ):
        with pytest.raises(ValueError, match="attempt"):
            call(base, replace(ctx, arm="W"), **args)
    for unsafe in ("DELETE FROM x", "SELECT 1; SELECT 2", "SELECT SYSTEM$WAIT(1)"):
        assert call(run, ctx, sql=unsafe).artifact["status"] == "blocked"
    db.execute.assert_not_called()
    assert call(listing, ctx).artifact["statements"] == []
    assert call(describe, ctx, table="bom").artifact["status"] == "success"
    sql = "SELECT * FROM pharma_semantic.metrics.x"
    assert call(run, ctx, sql=sql).artifact["status"] == "success"
    db.execute.assert_called_with(sql, USER, 200, 60)
    db.layer_reader = False
    with pytest.raises(ValueError, match="layer reader"):
        call(run, ctx, sql=SQL)
    assert db.execute.call_count == 2


def test_repeated_sql_keeps_each_outcome_including_missing_id() -> None:
    db = backend()
    db.execute.side_effect = [
        QueryResult(["total"], [[42]], statement_id="stmt-1"),
        SqlExecutionError("private", statement_id="stmt-2"),
        QueryResult(["total"], [[42]]),
    ]
    run = make_run_sql(db, USER)
    statements = [call(run, sql=SQL).artifact["statements"][0] for _ in range(3)]
    assert [(s["sql"], s["status"], s["statement_id"]) for s in statements] == [
        (SQL, "success", "stmt-1"),
        (SQL, "failed", "stmt-2"),
        (SQL, "success", None),
    ]


@pytest.mark.parametrize(
    "width, count, kept", [(1, 201, 200), (1000, 200, 49), (50001, 1, 0)]
)
def test_result_caps(width: int, count: int, kept: int) -> None:
    db = backend()
    db.execute.return_value = QueryResult(["s"], [["x" * width]] * count)
    result = call(make_run_sql(db, USER), sql=SQL)
    data = payload(result)["result"]
    assert isinstance(data, dict)
    assert data["row_count"] == len(data["rows"]) == kept
    assert data["truncated"] and result.artifact["truncated"]


def test_failure_keeps_statement_identity_private() -> None:
    db = backend()
    run = make_run_sql(db, USER)
    for error in (
        SqlExecutionError("private detail"),
        SqlTimeoutError("private detail"),
    ):
        error.statement_id = "stmt-failed"
        db.execute.side_effect = error
        result = call(run, sql=SQL)
        assert result.status == "error" and result.artifact["status"] == "failed"
        (statement,) = result.artifact["statements"]
        assert statement["statement_id"] == "stmt-failed"
        assert (
            statement["status"] == "failed"
            and statement["error"] == type(error).__name__
        )
        assert "private" not in str(payload(result))


def test_infrastructure_failure_stops_after_one_attempt(root: Path) -> None:
    db = backend()
    catalog = TableCatalog.load(root / "contracts/tables.json", {})
    _, describe, run = warehouse_tools(db, USER, catalog)
    for base, args in ((describe, {"table": "bom"}), (run, {"sql": SQL})):
        db.execute.reset_mock()
        db.execute.side_effect = InfraError(
            "private driver details", statement_id="partial"
        )
        with pytest.raises(ToolInfraError) as caught:
            call(base, CTX, **args)
        db.execute.assert_called_once()
        assert "private" not in str(caught.value)
        assert caught.value.__suppress_context__
        evidence = caught.value.evidence
        assert evidence["status"] == "failed" and evidence["principal"] == USER.name
        (statement,) = evidence["statements"]
        assert statement["sql"] == db.execute.call_args.args[0]
        assert (
            statement["status"] == "failed" and statement["statement_id"] == "partial"
        )
        assert statement["error"] == "InfraError"


@pytest.mark.parametrize("platform", [Platform.DATABRICKS, Platform.SNOWFLAKE])
def test_frozen_catalog_and_warehouse_bound_samples(
    root: Path, platform: Platform
) -> None:
    db = backend(platform)
    snow = platform is Platform.SNOWFLAKE
    ctx = replace(CTX, warehouse=platform.value)
    path = "eval/config/tables.snowflake.json" if snow else "contracts/tables.json"
    catalog = TableCatalog.load(root / path, {"SNOWFLAKE_DATABASE": "SYNTHETIC"})
    listing, describe, run = warehouse_tools(db, USER, catalog)
    schemas = SNOWFLAKE_BASE_TOOL_SCHEMAS if snow else BASE_TOOL_SCHEMAS
    for tool in (listing, describe, run):
        contract = schemas[tool.name]
        assert tool.args_schema == contract.input_schema
        assert convert_to_openai_tool(tool)["function"] == {
            "name": tool.name,
            "description": contract.description,
            "parameters": contract.input_schema,
        }
    for args in ({}, {"table": 42}, {"table": "bom", "role": "MARKET_ACCESS"}):
        with pytest.raises(ValidationError):
            call(describe, ctx, **args)
    with pytest.raises(ValidationError):
        call(listing, ctx, sql=SQL)
    listed = payload(call(listing, ctx))["result"]
    assert isinstance(listed, list)
    names = [row["table_name"] for row in listed]
    assert names == sorted(names)
    name = "synthetic.supply.bom" if snow else "supply_demo.dbo.bom"
    assert name in names
    assert call(describe, ctx, table="missing").status == "error"
    db.execute.assert_not_called()
    db.execute.return_value = QueryResult(
        ["date"], [[date(2026, 1, 2)]], statement_id="sample"
    )
    message = call(describe, ctx, table='"BOM"')
    expected = (
        "SELECT * FROM synthetic.supply.bom LIMIT 3"
        if snow
        else "SELECT * FROM supply_demo.dbo.bom LIMIT 3"
    )
    db.execute.assert_called_once_with(expected, USER, 3, 60)
    (statement,) = message.artifact["statements"]
    assert statement["statement_id"] == "sample" and statement["sql"] == expected
    assert payload(message)["meta"] == {"truncated": False, "sql": [{"sql": expected}]}
    data = payload(message)["result"]
    assert isinstance(data, dict)
    assert data["table"] == name and data["sample_rows"] == [{"date": "2026-01-02"}]
    assert data["columns"][0]["column_name"].upper() == "PARENT_MATERIAL_ID"
    assert call(run, ctx, sql=SQL).status == "success"
    db.execute.assert_called_with(SQL, USER, 200, 60)


def test_catalog_scope_and_sample_controls(tmp_path: Path) -> None:
    db = backend()
    path = tmp_path / "catalog.json"
    tables = [
        {
            "name": "items",
            "fq_name": f"{schema}.items",
            "columns": [],
            "platform": "databricks",
        }
        for schema in ("demo.core", "demo.other", "pharma_semantic.metrics")
    ]
    path.write_text(json.dumps({"tables": tables}))
    catalog = TableCatalog.load(path, {})
    with pytest.raises(ValueError, match="catalog"):
        warehouse_tools(backend(Platform.SNOWFLAKE), USER, catalog)
    with pytest.raises(ValueError, match="sample"):
        warehouse_tools(db, USER, catalog, sample_rows=201)
    _, describe, _ = warehouse_tools(db, USER, catalog)
    assert call(describe, table="items").status == "error"
    blocked = call(describe, table="metrics.items")
    assert blocked.status == "error"
    assert payload(blocked)["meta"] == {"truncated": False, "sql": []}
    _, metadata, _ = warehouse_tools(db, USER, catalog, sample_rows=0)
    no_sample = payload(call(metadata, table="core.items"))
    assert no_sample["meta"] == {"truncated": False, "sql": []}
    info = no_sample["result"]
    assert isinstance(info, dict) and "sample_rows" not in info
    db.execute.assert_not_called()
    db.execute.side_effect = SqlExecutionError("private", statement_id="sample-1")
    msg = call(describe, table="core.items")
    assert msg.artifact["status"] == "failed"
    assert msg.artifact["statements"][0]["statement_id"] == "sample-1"
    assert payload(msg)["meta"] == {
        "truncated": False,
        "sql": [{"sql": "SELECT * FROM demo.core.items LIMIT 3"}],
    }
    info = payload(msg)["result"]
    assert isinstance(info, dict) and info["sample_rows"] == []
    assert "private" not in str(msg.content) and "sample-1" not in str(msg.content)


READER_ROLE = "PHARMA_Q1_MARKET_ACCESS"


def market_access(signed_in_as: str) -> Principal:
    credentials = SnowflakeCredentials(
        user="TEST_USER", private_key_path="TEST_PATH", role=signed_in_as
    )
    return Principal(
        role=Role.MARKET_ACCESS, name="private-user", snowflake=credentials
    )


def pinned_backend(session_role: str | None) -> Mock:
    db = backend(Platform.SNOWFLAKE)
    if session_role is not None:
        db.session_role = session_role
    return db


@pytest.mark.parametrize(
    ("signed_in_as", "session_role"),
    [(Role.MARKET_ACCESS.value, None), (READER_ROLE, READER_ROLE)],
    ids=["persona-default", "pinned-run-role"],
)
def test_snowflake_role_matches_the_expected_run_role(
    signed_in_as: str, session_role: str | None
) -> None:
    db = pinned_backend(session_role)
    principal = market_access(signed_in_as)
    ctx = replace(CTX, role=Role.MARKET_ACCESS.value, warehouse="snowflake")
    run = make_run_sql(db, principal)
    assert call(run, ctx, sql=SQL).artifact["status"] == "success"
    db.execute.assert_called_once_with(SQL, principal, 200, 60)


@pytest.mark.parametrize(
    ("signed_in_as", "session_role"),
    [
        (READER_ROLE, None),
        (Role.FIELD_SALES.value, None),
        ("ACCOUNTADMIN", READER_ROLE),
        (READER_ROLE, "PHARMA_Q1_OTHER"),
        (Role.MARKET_ACCESS.value, READER_ROLE),
    ],
    ids=[
        "run-role-without-pin",
        "other-persona-role",
        "other-role-under-reader-pin",
        "pin-mismatch",
        "persona-under-reader-pin",
    ],
)
def test_snowflake_role_refused_before_send(
    signed_in_as: str, session_role: str | None
) -> None:
    db = pinned_backend(session_role)
    with pytest.raises(ValueError, match="persona"):
        make_run_sql(db, market_access(signed_in_as))
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "run_role",
    [
        "ACCOUNTADMIN",
        "SYSADMIN",
        "PHARMA_Q1_FIELD_SALES",
        READER_ROLE.lower(),
        "Pharma_Q1_Market_Access",
    ],
)
def test_pinned_run_role_outside_the_persona_derivation_is_refused(
    run_role: str,
) -> None:
    db = pinned_backend(run_role)
    with pytest.raises(ValueError, match="persona"):
        make_run_sql(db, market_access(run_role))
    db.execute.assert_not_called()
