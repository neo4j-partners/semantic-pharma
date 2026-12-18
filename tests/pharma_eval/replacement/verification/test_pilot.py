"""Exercise pilot controls with synthetic sends and immediate fake receipts.

This tests one conversation only. No preflight, pricing, connector retry
policy, warehouse lifecycle or production billing source is simulated here.
"""

import hashlib
import json
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from databricks.sdk.config import Config
from databricks.sdk.oauth import Token
from langchain.agents.middleware import ModelRequest
from langgraph.checkpoint.sqlite import SqliteSaver

from pharma_eval import budget, candidate
from pharma_eval.arms import compose_arm
from pharma_eval.budget import Service
from pharma_eval.evaluation.extract import extract
from pharma_eval.experiment import Item
from pharma_eval.gateway import (
    GatewayCall,
    GatewayModelSettings,
    bind_gateway_model,
    gateway_correlation,
)
from pharma_eval.graph import build_agent, invoke_candidate
from pharma_eval.tool_context import AttemptContext
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlBackend
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

FAKE_VALUE = "synthetic"
AUTH_SCHEME = "Bearer"


def _gateway() -> tuple[Mock, GatewayModelSettings]:
    auth = Mock(
        spec=Config,
        host="https://workspace.invalid",
        profile="test",
        auth_type="databricks-cli",
    )
    auth.oauth_token.return_value = Token(
        access_token=FAKE_VALUE, token_type=AUTH_SCHEME
    )
    settings = GatewayModelSettings(
        auth.host + "/ai-gateway/mlflow/v1", "gpt-4o", 512, 5
    )
    return auth, settings


@pytest.mark.parametrize("platform", [Platform.DATABRICKS, Platform.SNOWFLAKE])
@pytest.mark.parametrize("unsettled", [False, True])
def test_one_tool_and_three_gateway_sends(
    tmp_path: Path, platform: Platform, unsettled: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "SYNTHETIC")
    ledger = budget.initialize(tmp_path / "charges.db")
    principal = Principal(Role.MARKET_ACCESS, "synthetic-reader")
    context = AttemptContext(
        "pilot_W_sample_r1",
        principal.role.value,
        (),
        platform.value,
        principal.name,
        "attempt-1",
        "W",
        "sample",
    )
    service = (
        Service.DATABRICKS_SQL
        if platform is Platform.DATABRICKS
        else Service.SNOWFLAKE_SQL
    )
    sent: list[str] = []

    def execute(sql: str, user: Principal, *_: int) -> QueryResult:
        assert sql == candidate.SQL and user == principal
        budget.reserve(ledger, "task-sql", service, 10)
        sent.append("task-sql")
        if not unsettled:
            budget.settle(ledger, "task-sql", 7)
        return QueryResult(["total"], [[42]], statement_id="stmt-1")

    backend = Mock(spec=SqlBackend, platform=platform, layer_reader=False)
    backend.execute.side_effect = execute
    inputs = compose_arm(
        "W",
        backend=backend,
        principal=principal,
        catalog=TableCatalog(tables=()),
        as_of=date(2026, 9, 30),
    )
    auth, settings = _gateway()

    def answer(request: ModelRequest[AttemptContext]) -> GatewayCall:
        assert request.runtime.context == context
        operation = "agent-1" if not sent else "agent-2"
        budget.reserve(ledger, operation, Service.GATEWAY, 10)
        return GatewayCall(context.run_id, context.attempt_id, "W", "agent", operation)

    def blind(_: ModelRequest[None]) -> GatewayCall:
        budget.reserve(ledger, "extract-1", Service.GATEWAY, 10)
        return GatewayCall(
            context.run_id, context.attempt_id, "W", "extraction", "extract-1"
        )

    def respond(request: httpx.Request) -> httpx.Response:
        tags = json.loads(request.headers["Databricks-Ai-Gateway-Request-Tags"])
        op = tags["logical_call_id"]
        assert (
            tags["attempt_id"] == context.attempt_id
            and tags["run_id"] == context.run_id
        )
        assert tags["operation"] == ("extraction" if op == "extract-1" else "agent")
        sent.append(op)
        response = candidate._simulate(request)
        budget.settle(ledger, op, 9)
        return response

    with (
        httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as client,
        SqliteSaver.from_conn_string(str(tmp_path / "thread.db")) as saver,
    ):
        model = bind_gateway_model(settings, auth=auth, http_client=client)
        graph = build_agent(
            model,
            inputs=inputs,
            checkpointer=saver,
            thread_limit=2,
            single_tool=True,
            model_middleware=gateway_correlation(answer),
            middleware_digest=hashlib.sha256(b"synthetic-admission-v1").hexdigest(),
        )
        if unsettled:
            with pytest.raises(budget.BudgetStopError, match="unsettled"):
                invoke_candidate(graph, question="Total?", context=context)
            assert sent == ["agent-1", "task-sql"]
            assert auth.oauth_token.call_count == 1
            return
        result = invoke_candidate(graph, question="Total?", context=context)
        items = (Item(prompt="What total is stated?", type="number"),)
        extracted = extract(
            model,
            result["messages"][-1].text,
            items,
            strategy="native",
            revision="synthetic-single-pass",
            single_pass=True,
            model_middleware=gateway_correlation(blind),
        )
        extracted.verify(items)
        assert extracted.values == (42,) and extracted.calls == 1
        assert sent == ["agent-1", "task-sql", "agent-2", "extract-1"]
        assert auth.oauth_token.call_count == 3
    # Each model call costs nine synthetic microdollars on the Databricks cap.
    spent = 27 + (7 if platform is Platform.DATABRICKS else 0)
    with pytest.raises(budget.BudgetStopError, match="cap"):
        budget.reserve(ledger, "extra", Service.GATEWAY, budget.CAP_MICROS - spent + 1)
    budget.reserve(ledger, "exact", Service.GATEWAY, budget.CAP_MICROS - spent)
