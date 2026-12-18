"""Exercise W with native LangChain tools and no warehouse connection."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain.tools import BaseTool, ToolRuntime
from langchain_core.messages import ToolMessage
from pydantic import ValidationError

from pharma_eval.tool_context import AttemptContext
from pharma_eval.tools.warehouse import TableCatalog, make_run_sql, warehouse_tools
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal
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
    "run", USER.role.value, "analysis", "databricks", USER.name, "try-1"
)
SQL = "SELECT 42 AS total"


def backend(platform: Platform = Platform.DATABRICKS) -> Mock:
    db = Mock(spec=SqlBackend, platform=platform)
    db.execute.return_value = QueryResult(["total"], [[42]], statement_id="stmt-1")
    return db


def call(tool: BaseTool, context: AttemptContext = CTX, **args: object) -> ToolMessage:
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
        "meta": {"truncated": False, "sql": []},
    }
    audit = result.artifact
    assert audit["status"] == "success" and audit["tool_call_id"] == "t1"
    assert audit["statement_id"] == "stmt-1" and audit["sql"] == SQL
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
    assert result.artifact["sql"] == sql and result.artifact["statement_id"] is None
    assert payload(result)["result"] is None
    db.execute.assert_not_called()


def test_identity_and_input_checks_before_dispatch() -> None:
    db = backend()
    run = make_run_sql(db, USER)
    for context in (
        replace(CTX, role="other"),
        replace(CTX, principal="other"),
        replace(CTX, warehouse="snowflake"),
        replace(CTX, purpose=""),
    ):
        with pytest.raises(ValueError):
            call(run, context, sql=SQL)
    with pytest.raises(ValidationError):
        call(run, sql=SQL, role="other")
    with pytest.raises(ValidationError):
        call(run, sql=42)
    with pytest.raises(ValueError):
        make_run_sql(backend(Platform.FABRIC), USER)
    db.execute.assert_not_called()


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
        assert result.artifact["statement_id"] == "stmt-failed"
        assert "private" not in str(payload(result))
    db.execute.side_effect = InfraError("disconnected")
    with pytest.raises(InfraError):
        call(run, sql=SQL)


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
        assert tool.description == schemas[tool.name].description
        assert set(tool.args) == set(schemas[tool.name].input_schema["properties"])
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
    assert message.artifact["statement_id"] == "sample"
    data = payload(message)["result"]
    assert isinstance(data, dict)
    assert data["table"] == name and data["sample_rows"] == [{"date": "2026-01-02"}]
    assert data["columns"][0]["column_name"].upper() == "PARENT_MATERIAL_ID"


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
    assert call(describe, table="metrics.items").status == "error"
    _, metadata, _ = warehouse_tools(db, USER, catalog, sample_rows=0)
    info = payload(call(metadata, table="core.items"))["result"]
    assert isinstance(info, dict) and "sample_rows" not in info
    db.execute.assert_not_called()
    db.execute.side_effect = SqlExecutionError("private", statement_id="sample-1")
    msg = call(describe, table="core.items")
    assert msg.artifact["status"] == "failed"
    assert msg.artifact["statement_id"] == "sample-1"
    info = payload(msg)["result"]
    assert isinstance(info, dict) and info["sample_rows"] == []
    assert "private" not in str(info)
