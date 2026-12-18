"""Offline N tool boundary and execution evidence."""

import json
from dataclasses import replace
from datetime import date
from unittest.mock import Mock

import pytest
from langchain.tools import BaseTool, ToolRuntime
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from pharma_eval.tool_context import AttemptContext, PublicToolResult, ToolInfraError
from pharma_eval.tools.databricks import databricks_tools
from pharma_eval.tools.neo4j import neo4j_tools
from pharma_eval.tools.snowflake import snowflake_tools
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlBackend, SqlExecutionError
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.neo4j.graph import Graph
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.reference_sql import N_REFERENCE_SHOWN, REFERENCE_COLUMNS
from pharma_semantic.shared.tool_contract import (
    RESULT_CHAR_LIMIT,
    ROW_LIMIT,
    TIMEOUT_S,
    TOOL_PAIRS,
    Platform,
)
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

USER = Principal(Role.FIELD_SALES, "private-persona")
CTX = AttemptContext(
    "run", USER.role.value, ("analysis",), "databricks", USER.name, "try", "N", "q"
)
DAY = date(2026, 1, 1)
SET = load_knowledge().warehouse_sets[0].name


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
    message = tool.invoke({"runtime": runtime, **args})
    assert isinstance(message, ToolMessage)
    assert isinstance(message.content, str)
    PublicToolResult.model_validate_json(message.content)
    assert USER.name not in message.content and "private-id" not in message.content
    return message


def test_reference() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    tools = neo4j_tools(backend, USER, graph=graph, as_of=DAY)
    assert [t.name for t in tools] == [p.n_tool for p in TOOL_PAIRS.values()]
    for t, pair in zip(tools, TOOL_PAIRS.values(), strict=True):
        schema = t.tool_call_schema
        assert isinstance(schema, dict)
        assert t.description == pair.n.description
        assert {
            k: v for k, v in schema.items() if k != "description"
        } == pair.n.input_schema
    ref = tools[6]
    backend.execute.return_value = QueryResult(
        list(REFERENCE_COLUMNS), [[SET, "item", "{}"]], True, "private-id"
    )
    msg = call(ref, set_name=SET, key="item")
    sql = backend.execute.call_args.args[0]
    backend.execute.assert_called_once_with(
        sql, USER, ROW_LIMIT, TIMEOUT_S, parameters={"set_name": SET, "key": "item"}
    )
    graph.read.assert_not_called()
    assert sql not in msg.content
    assert json.loads(str(msg.content))["meta"] == {
        "sql": [{"sql": N_REFERENCE_SHOWN}],
        "truncated": True,
    }
    assert msg.artifact["statements"] == [
        {
            "sql": sql,
            "status": "success",
            "statement_id": "private-id",
            "rows_returned": 1,
            "started_at": msg.artifact["statements"][0]["started_at"],
        }
    ]
    assert msg.artifact["purposes"] == ["analysis"]
    graph.read.return_value = [
        {"keyValues": ["a"], "data": "{}"},
        {"keyValues": ["b"], "data": "{}"},
    ]
    msg = call(ref, set_name="lead_times", key="A")
    assert json.loads(str(msg.content))["result"]["rows"] == [
        {"set_name": "lead_times", "key_value": "a", "row_json": "{}"}
    ]
    assert msg.artifact["statements"] == []
    assert backend.execute.call_count == 1


def test_incorrect_arguments_never_reach_services() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    tools = neo4j_tools(backend, USER, graph=graph, as_of=DAY)
    bad: list[tuple[int, dict[str, object]]] = [
        (0, {"role": CTX.role, "question": "test", "focus": [1]}),
        (1, {"object": 1}),
        (
            2,
            {
                "metric": "x",
                "role": CTX.role,
                "filters": [{"column": "id", "op": "=", "value": True}],
            },
        ),
        (3, {"from_": "x", "to": "y"}),
        (4, {"supplier_id": "x", "material_id": False}),
        (5, {"material_id": "x"}),
        (6, {"set_name": "unknown-private-value"}),
        (6, {"set_name": SET, "principal": "unknown-private-value"}),
        (6, {"set_name": SET, "extra": None}),
        (7, {"role": CTX.role, "purpose": "analysis", "tables": [1]}),
    ]
    for ordinal, args in bad:
        result = call(tools[ordinal], **args)
        assert result.status == "error"
        assert result.artifact["status"] == "blocked"
        assert result.artifact["statements"] == []
        assert "unknown-private-value" not in str(result.content)
    graph.read.assert_not_called()
    backend.execute.assert_not_called()


def test_isolation() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.SNOWFLAKE)
    graph = Mock(spec=Graph)
    with pytest.raises(ValueError, match="Databricks"):
        neo4j_tools(backend, USER, graph=graph, as_of=DAY)
    backend.platform = Platform.DATABRICKS
    tools = neo4j_tools(backend, USER, graph=graph, as_of=DAY)
    for ctx in (
        replace(CTX, arm="W"),
        replace(CTX, warehouse="snowflake"),
        replace(CTX, role="COMP_ANALYST"),
        replace(CTX, principal="other"),
    ):
        with pytest.raises(ValueError, match=r"unsupported|invalid"):
            call(tools[6], ctx, set_name=SET)
        with pytest.raises(ValueError, match=r"unsupported|invalid"):
            call(tools[1], ctx, object="claims")
    graph.read.assert_not_called()
    backend.execute.assert_not_called()


def test_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "b3_data")
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    tools = neo4j_tools(backend, USER, graph=graph, as_of=DAY)
    graph.read.return_value = []
    ctx = call(tools[0], question="unmatched", role=CTX.role)
    assert json.loads(str(ctx.content))["result"]["concepts"] == []
    table = "b3_data.biz.claims"
    logical = "pharma_demo.biz.claims"
    call(tools[1], object=table)
    assert graph.read.call_args.args[1]["objectName"] == logical
    graph.read.return_value = [
        {"name": "path", "from_concept": logical, "to_concept": "other", "steps": []}
    ]
    msg = call(tools[3], **{"from": table, "to": "other"})
    assert json.loads(str(msg.content))["result"]["paths"][0]["from_concept"] == table
    graph.read.side_effect = [
        [{"role": CTX.role}],
        [{"table": None, "position": 0}],
        [],
    ]
    msg = call(tools[7], tables=[table], role=CTX.role, purpose="analysis")
    assert graph.read.call_args_list[-2].args[1]["names"] == [logical]
    assert json.loads(str(msg.content))["result"]["unknown_tables"] == [table]
    assert msg.artifact["statements"] == []
    backend.execute.assert_not_called()


def test_metric() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    metric = neo4j_tools(backend, USER, graph=graph, as_of=DAY)[2]
    graph.read.side_effect = [
        [{"role": "COMP_ANALYST"}],
        [
            {
                "name": "total",
                "dimensions": ["id"],
                "dimension_exprs": ["src.id"],
                "measure": "COUNT(*)",
                "source": "SELECT 1 AS id",
                "filter": None,
            }
        ],
    ]
    backend.execute.return_value = QueryResult(["total"], [[42]])
    msg = call(
        metric,
        metric="total",
        role="COMP_ANALYST",
        filters=[{"column": "id", "op": "=", "value": 55}],
    )
    assert backend.execute.call_args.args[1] == USER
    assert backend.execute.call_args.kwargs["parameters"] == {"f0": "55"}
    assert ":f0" in backend.execute.call_args.args[0]
    assert json.loads(str(msg.content))["result"]["rows"] == [{"total": 42}]
    assert msg.artifact["statements"][0]["statement_id"] is None


def test_certified() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    tools = neo4j_tools(backend, USER, graph=graph, as_of=DAY)
    graph.read.return_value = [
        {"inputs": ["material_id", "finished_good"], "text": "DELETE FROM items"}
    ]
    msg = call(tools[5], material_id="x", finished_good="y")
    assert (
        msg.artifact["status"] == msg.artifact["statements"][0]["status"] == "blocked"
    )
    backend.execute.assert_not_called()
    graph.read.return_value = [
        {
            "inputs": ["supplier_id", "material_id"],
            "text": "SELECT :supplier_id, :material_id",
        }
    ]
    backend.execute.return_value = QueryResult(["item"], [["a"]] * (ROW_LIMIT + 1))
    msg = call(tools[4], supplier_id="x'")
    assert backend.execute.call_args.kwargs["parameters"] == {
        "supplier_id": "x'",
        "material_id": None,
    }
    assert msg.artifact["truncated"]
    assert len(json.loads(str(msg.content))["result"]["rows"]) == ROW_LIMIT


def test_mirrored_semantic_limits_and_optional_parameters() -> None:
    """Omitted fields bind as SQL NULL. Only run_sql clips long cells."""
    db = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    sf = Mock(spec=SqlBackend, platform=Platform.SNOWFLAKE, layer_reader=True)
    graph = Mock(spec=Graph)
    graph.read.return_value = [
        {
            "inputs": ["supplier_id", "material_id"],
            "text": "SELECT :supplier_id, :material_id",
        }
    ]
    large = "a" * (RESULT_CHAR_LIMIT + 1)
    for tools, context, backend in (
        (databricks_tools(db, USER), replace(CTX, arm="D"), db),
        (neo4j_tools(db, USER, graph=graph, as_of=DAY), CTX, db),
        (
            snowflake_tools(sf, USER, names=SnowflakeNames(DEFAULT_NAMES, "DEMO")),
            replace(CTX, arm="S", warehouse="snowflake"),
            sf,
        ),
    ):
        backend.reset_mock()
        graph.reset_mock()
        for invalid in (
            call(tools[4], context, supplier_id="supplier", material_id=None),
            call(tools[6], context, set_name=SET, key=None),
        ):
            assert invalid.status == "error" and invalid.artifact["status"] == "blocked"
            assert invalid.artifact["statements"] == []
        backend.execute.assert_not_called()
        graph.read.assert_not_called()
        backend.execute.return_value = QueryResult(["item"], [[large]])
        exposure = call(tools[4], context, supplier_id="supplier")
        assert exposure.status == "success", context.arm
        assert not exposure.artifact["truncated"]
        assert json.loads(str(exposure.content))["result"]["rows"] == [{"item": large}]
        assert backend.execute.call_args.kwargs["parameters"] == {
            "supplier_id": "supplier",
            "material_id": None,
        }
        backend.execute.return_value = QueryResult(
            list(REFERENCE_COLUMNS), [[SET, "item", large]]
        )
        reference = call(tools[6], context, set_name=SET)
        assert reference.status == "success", context.arm
        assert not reference.artifact["truncated"]
        assert (
            json.loads(str(reference.content))["result"]["rows"][0]["row_json"] == large
        )
        assert backend.execute.call_args.kwargs["parameters"] == {
            "set_name": SET,
            "key": None,
        }


def test_failures() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    ref = neo4j_tools(backend, USER, graph=graph, as_of=DAY)[6]
    backend.execute.side_effect = SqlExecutionError(
        "private-detail", statement_id="private-id"
    )
    msg = call(ref, set_name=SET)
    assert msg.status == "error" and "private-detail" not in msg.content
    assert backend.execute.call_args.args[0] not in msg.content
    assert msg.artifact["statements"][0]["statement_id"] == "private-id"
    assert msg.artifact["status"] == "failed"
    backend.execute.side_effect = InfraError(
        "private-detail", statement_id="private-id"
    )
    with pytest.raises(ToolInfraError) as exc:
        call(ref, set_name=SET)
    assert exc.value.evidence["statements"][0]["statement_id"] == "private-id"
    assert exc.value.evidence["status"] == "failed"


def test_native_runtime() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    graph.read.return_value = []
    tools = neo4j_tools(backend, USER, graph=graph, as_of=DAY)
    builder = StateGraph(MessagesState, context_schema=AttemptContext)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "tools")
    request = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "join_path",
                "args": {"from": "alpha", "to": "beta"},
                "id": "join-1",
            },
            {
                "name": "get_reference",
                "args": {"set_name": "unknown-private-value"},
                "id": "ref-2",
            },
        ],
    )
    _, reply, invalid = builder.compile().invoke(
        {"messages": [request]}, context=CTX, config={"max_concurrency": 1}
    )["messages"]
    assert isinstance(reply, ToolMessage)
    assert reply.artifact["tool_call_id"] == "join-1"
    assert reply.artifact["question_id"] == CTX.question_id
    assert json.loads(str(reply.content))["error"] == "no approved join path"
    assert isinstance(invalid, ToolMessage)
    assert invalid.status == "error" and invalid.artifact["status"] == "blocked"
    assert invalid.artifact["tool_call_id"] == "ref-2"
    assert "unknown-private-value" not in invalid.content
    graph.read.assert_called_once()
    backend.execute.assert_not_called()


def test_reference_bindings() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    other = Principal(Role.COMP_ANALYST, "other-persona")
    first = neo4j_tools(backend, USER, graph=graph, as_of=DAY)[6]
    second = neo4j_tools(backend, other, graph=graph, as_of=DAY)[6]
    backend.execute.return_value = QueryResult(list(REFERENCE_COLUMNS), [])
    ctx = replace(CTX, role=other.role.value, principal=other.name)
    for ref, context in ((second, ctx), (first, CTX)):
        msg = call(ref, context, set_name=SET)
        assert msg.artifact["principal"] == context.principal
        assert msg.artifact["role"] == context.role
        assert context.principal not in msg.content
    assert [entry.args[1] for entry in backend.execute.call_args_list] == [other, USER]
    graph.read.assert_not_called()
