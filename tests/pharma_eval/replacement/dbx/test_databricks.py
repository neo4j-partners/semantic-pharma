"""D's native tool schemas, domain reads, scope and audit artifacts."""

from unittest.mock import Mock

import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool
from tests.pharma_eval.replacement.dbx._helpers import FIELD, MARKET, invoke, public

from pharma_eval.tool_context import ToolInfraError
from pharma_eval.tools.databricks import databricks_tools
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.sql import QueryResult, SqlBackend, SqlExecutionError
from pharma_semantic.databricks.common import CONTEXT_STORE
from pharma_semantic.shared.certified import CertifiedQueryError
from pharma_semantic.shared.tool_contract import TOOL_PAIRS, Platform


def test_d_tools_advertise_the_paired_schemas_and_bind_every_call() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    tools = databricks_tools(backend, FIELD)
    store = [[table.rsplit(".", 1)[-1], "[]"] for table in CONTEXT_STORE]
    inputs: tuple[tuple[dict[str, object], QueryResult, str], ...] = (
        (
            {"question": "What is a claim?", "role": "FIELD_SALES"},
            QueryResult(["name", "body"], store),
            "knowledge_keys",
        ),
        (
            {"object": "pharma_demo.core.account"},
            QueryResult(["table_type"], [["MANAGED"]]),
            "found",
        ),
        (
            {
                "metric": "late_ship_rate",
                "role": "SUPPLY_PLANNER",
                "filters": [
                    {"column": "order_month", "op": ">=", "value": "2025-01-01"}
                ],
            },
            QueryResult(["late_ship_rate"], [[0.5]]),
            "metric",
        ),
        (
            {"from": "Claim", "to": "ClaimRejection"},
            QueryResult(
                [],
                [
                    [
                        "p",
                        "Claim",
                        "ClaimRejection",
                        "Approved path.",
                        None,
                        1,
                        1,
                        "step",
                    ]
                ],
            ),
            "paths",
        ),
        ({"supplier_id": "SUP-1"}, QueryResult(["stage"], [[1]]), "certified_query"),
        (
            {"material_id": "M-1", "finished_good": "F-1"},
            QueryResult(["stage"], [[1]]),
            "certified_query",
        ),
        (
            {"set_name": "lead_times", "key": "item"},
            QueryResult(
                ["set_name", "key_value", "row_json"], [["lead_times", "item", "{}"]]
            ),
            "rows",
        ),
        (
            {
                "tables": ["pharma_demo.core.account"],
                "role": "FIELD_SALES",
                "purpose": "review",
            },
            QueryResult(["decision"], [["allow"]]),
            "function",
        ),
    )
    assert len(tools) == len(TOOL_PAIRS)
    for tool, pair, (args, response, field) in zip(
        tools, TOOL_PAIRS.values(), inputs, strict=True
    ):
        assert tool.name == pair.d_tool
        schema = convert_to_openai_tool(tool)["function"]["parameters"]
        assert schema == pair.d.input_schema
        assert schema["properties"].keys() == pair.n.input_schema["properties"].keys()
        assert schema["required"] == pair.n.input_schema["required"]
        backend.execute.return_value = QueryResult(
            response.columns, response.rows, statement_id="private-statement"
        )
        message = invoke(tool, "D", args)
        result = public(message).result
        assert isinstance(result, dict) and field in result
        assert message.status == "success" and message.name == pair.d_tool
        assert "private-statement" not in str(message.content)
        (stmt,) = message.artifact["statements"]
        assert (
            stmt["statement_id"] == "private-statement" and stmt["status"] == "success"
        )
        assert message.artifact["role"] == FIELD.role.value
        sql, principal, limit, timeout = backend.execute.call_args.args
        assert sql == stmt["sql"] and (principal, limit, timeout) == (FIELD, 200, 60)
        assert [s.sql for s in public(message).meta.sql] == [sql]
    assert backend.execute.call_count == len(tools)
    for index, expected in (
        (2, {"f0": "2025-01-01"}),
        (4, {"supplier_id": "SUP-1", "material_id": None}),
        (5, {"material_id": "M-1", "finished_good": "F-1"}),
        (6, {"set_name": "lead_times", "key": "item"}),
        (
            7,
            {
                "table_0": "pharma_demo.core.account",
                "role": "FIELD_SALES",
                "purpose": "review",
            },
        ),
    ):
        query = backend.execute.call_args_list[index]
        assert query.kwargs["parameters"] == expected
        assert all(
            not value or value not in query.args[0] for value in expected.values()
        )


def test_context_and_join_errors_are_distinct_from_a_successful_read() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    tools = databricks_tools(backend, FIELD)
    backend.execute.return_value = QueryResult(
        [], [], truncated=True, statement_id="id"
    )
    message = invoke(tools[3], "D", {"from": "Claim", "to": "ClaimRejection"})
    body = public(message)
    assert message.status == "error" and body.meta.truncated
    assert body.error == "the approved join paths were truncated"
    assert message.artifact["statements"][0]["status"] == "success"

    backend.execute.reset_mock()
    missing = invoke(tools[1], "D", {"object": "unknown"})
    missing_body = public(missing).result
    assert isinstance(missing_body, dict)
    assert (missing_body["found"], missing_body["object"]) == (False, "unknown")
    backend.execute.assert_not_called()


def test_d_rejects_a_swapped_runtime_and_preserves_failure_evidence() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    tool = databricks_tools(backend, FIELD)[4]
    args: dict[str, object] = {"supplier_id": "SUP-1"}
    with pytest.raises(ValueError, match="invalid attempt context"):
        invoke(tool, "D", args, MARKET)
    with pytest.raises(ValueError, match="invalid attempt context"):
        invoke(tool, "N", args)
    backend.execute.assert_not_called()

    backend.execute.side_effect = SqlExecutionError(
        "private metadata", statement_id="private-id"
    )
    result = invoke(tool, "D", args)
    assert public(result).error == "Warehouse query failed."
    assert "private metadata" not in str(result.content)
    assert result.artifact["statements"][0]["statement_id"] == "private-id"
    assert result.artifact["statements"][0]["status"] == "failed"

    backend.execute.side_effect = InfraError(
        "private metadata", statement_id="infra-id"
    )
    with pytest.raises(ToolInfraError, match="Tool infrastructure failure") as failure:
        invoke(tool, "D", args)
    assert failure.value.evidence["status"] == "failed"
    (statement,) = failure.value.evidence["statements"]
    assert (statement["status"], statement["statement_id"]) == ("failed", "infra-id")
    assert "private metadata" not in str(failure.value)


def test_d_factory_refuses_missing_certified_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    monkeypatch.setattr("pharma_semantic.databricks.tools.certified_queries", dict)
    with pytest.raises(CertifiedQueryError, match="trace_supply_exposure"):
        databricks_tools(backend, FIELD)
    backend.execute.assert_not_called()


def test_d_rejects_invalid_model_arguments_before_warehouse_access() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    tool = databricks_tools(backend, FIELD)[6]
    message = invoke(tool, "D", {"set_name": "lead_times", "principal": "other"})
    assert public(message).error == "Invalid tool arguments."
    assert message.artifact["status"] == "blocked"
    backend.execute.assert_not_called()


def test_d_validates_optional_null_and_reference_enum_before_dispatch() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    tools = databricks_tools(backend, FIELD)
    for index, args in (
        (4, {"supplier_id": "SUP-1", "material_id": None}),
        (6, {"set_name": "lead_times", "key": None}),
        (6, {"set_name": "unknown-set"}),
    ):
        result = invoke(tools[index], "D", args)
        assert public(result).error == "Invalid tool arguments."
        assert result.artifact["status"] == "blocked"
    backend.execute.assert_not_called()
    backend.execute.return_value = QueryResult(["key_value"], [["item"]])
    reference = invoke(tools[6], "D", {"set_name": "lead_times"})
    assert reference.status == "success"
    assert backend.execute.call_args.kwargs["parameters"] == {
        "set_name": "lead_times",
        "key": None,
    }
