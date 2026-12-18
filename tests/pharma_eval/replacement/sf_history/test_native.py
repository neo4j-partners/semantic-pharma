"""Synthetic R3-06 rehearsal against the two native S tool bindings."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage

from pharma_eval.evaluation.audit import audit_attempt
from pharma_eval.evaluation.snowflake_history import (
    HistoryRow,
    SnowflakeHistory,
    reconcile_snowflake_history,
)
from pharma_eval.tool_context import AttemptContext
from pharma_eval.tools.snowflake import snowflake_tools
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_eval.warehouse_names import USE_LAYER_READER, SnowflakeNames
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

# These independent templates model server binding. They are not captured rows.
_METRIC = """SELECT brand, paid_rate FROM SEMANTIC_VIEW(
 DEMO.PHARMA_SEMANTIC.PAID_RATE METRICS metric_rows.paid_rate
 DIMENSIONS metric_rows.brand WHERE metric_rows.brand = ?
) ORDER BY brand"""
_POLICY = (
    "SELECT decision, role, purpose, purpose_categories, finding, policy, table_name, "
    "columns, text, source_agreement, alternative "
    "FROM TABLE(DEMO.PHARMA_SEMANTIC.CHECK_POLICY("
    "PARSE_JSON(?)::ARRAY, ?, ?)) ORDER BY finding, policy, table_name"
)
_COLUMNS = _POLICY.removeprefix("SELECT ").partition(" FROM")[0]


def test_synthetic_filtered_metric_and_policy_audit_once_each() -> None:
    principal = Principal(Role.FIELD_SALES, "display-name")
    role = principal.role.value
    context = AttemptContext(
        "run", role, ("analysis",), "snowflake", principal.name, "attempt", "S", "q1"
    )
    names = SnowflakeNames(DEFAULT_NAMES, "DEMO")
    reader = Mock(platform=Platform.SNOWFLAKE, layer_reader=True)
    reader.execute.side_effect = [
        QueryResult(["brand", "paid_rate"], [], statement_id="p3"),
        QueryResult(
            _COLUMNS.split(", "),
            [
                [
                    "allow",
                    role,
                    "analysis",
                    "[]",
                    "summary",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                ]
            ],
            statement_id="p8",
        ),
    ]
    tools = {
        tool.name: tool for tool in snowflake_tools(reader, principal, names=names)
    }
    requests: dict[str, dict[str, object]] = {
        "sf_query_metric": {
            "metric": "paid_rate",
            "dimensions": ["brand"],
            "role": role,
            "filters": [{"column": "brand", "op": "=", "value": "synthetic-bind"}],
        },
        "sf_check_policy": {
            "tables": ["core.hcp"],
            "role": role,
            "purpose": "analysis",
        },
    }
    start = datetime.now(UTC) - timedelta(seconds=1)
    messages: list[ToolMessage] = []
    for name, args in requests.items():
        runtime: ToolRuntime[AttemptContext] = ToolRuntime(
            state={},
            context=context,
            config={},
            stream_writer=lambda _: None,
            tool_call_id=name,
            store=None,
        )
        message = tools[name].invoke({"runtime": runtime, **args})
        assert (
            isinstance(message, ToolMessage) and message.artifact["status"] == "success"
        )
        messages.append(message)
    evidence = [m.artifact for m in messages]
    assert reader.execute.call_count == 2 and "synthetic-bind" not in repr(evidence)
    audit = audit_attempt(
        context,
        evidence,
        expected_call_ids=list(requests),
        messages=messages,
        names=names,
    )
    assert not audit.missing and not audit.unchecked
    now = datetime.now(UTC)
    snapshot = SnowflakeHistory(
        "user",
        start,
        now,
        (
            HistoryRow("open", USE_LAYER_READER, "user", role, start, "SUCCESS", 7),
            HistoryRow("p3", _METRIC, "user", role, now, "SUCCESS", 7),
            HistoryRow("p8", _POLICY, "user", role, now, "SUCCESS", 7),
        ),
        True,
    )
    result = reconcile_snowflake_history(evidence, history=snapshot)
    assert result.complete and [m.query_id for m in result.matches] == ["p3", "p8"]
