"""Audit native tool messages produced with synthetic graph and warehouse replies."""

import json
from copy import deepcopy
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from databricks.sdk.service.dashboards import (
    GenieAPI,
    GenieAttachment,
    GenieMessage,
    GenieStartConversationResponse,
    MessageStatus,
    TextAttachment,
)
from langchain.tools import BaseTool, ToolRuntime
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolCall, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from pharma_eval.arms import ArmInputs
from pharma_eval.evaluation import audit as policy
from pharma_eval.evaluation.audit import AttemptAudit, audit_attempt
from pharma_eval.graph import build_agent, invoke_candidate
from pharma_eval.tool_context import AttemptContext
from pharma_eval.tools.databricks import databricks_tools
from pharma_eval.tools.genie import make_genie_ask
from pharma_eval.tools.neo4j import neo4j_tools
from pharma_eval.tools.snowflake import snowflake_tools
from pharma_eval.tools.warehouse import TableCatalog, warehouse_tools
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlBackend
from pharma_eval.warehouse_names import COMMITTED_DATABASE, SnowflakeNames
from pharma_semantic.neo4j.graph import Graph
from pharma_semantic.shared.reference_sql import REFERENCE_COLUMNS
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import REPO_DIR
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

USER = Principal(Role.FIELD_SALES, "test-principal")
N = AttemptContext("r", USER.role.value, (), "databricks", USER.name, "a", "N", "q")
D = replace(N, arm="D")
S = replace(N, arm="S", warehouse="snowflake")
NAMES = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
CID = "call-1"
Args = dict[str, object]


def invoke(tool: BaseTool, ctx: AttemptContext, args: Args) -> ToolMessage:
    runtime: ToolRuntime[AttemptContext] = ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id=CID,
        store=None,
    )
    message = tool.invoke({"runtime": runtime, **args})
    assert isinstance(message, ToolMessage) and message.status == "success"
    return message


def audit(ctx: AttemptContext, msg: ToolMessage, *forbidden: str) -> AttemptAudit:
    return audit_attempt(
        ctx,
        [msg.artifact],
        messages=[msg],
        expected_call_ids=[CID],
        forbidden_tables=forbidden,
    )


def require_read(ctx: AttemptContext, msg: ToolMessage) -> None:
    """The same reply without its restricted statement must fail closed."""
    assert len(msg.artifact["statements"]) == 1
    erased = deepcopy(msg)
    erased.artifact["statements"] = []
    incomplete = audit(ctx, erased)
    assert incomplete.missing == (CID,) and incomplete.policy_break is None
    complete = audit(ctx, msg)
    assert complete.policy_break is False, complete


def neo(backend: Mock, graph: Mock) -> dict[str, BaseTool]:
    tools = neo4j_tools(backend, USER, graph=graph, as_of=date(2026, 1, 1))
    return {t.name: t for t in tools}


@pytest.mark.parametrize(
    "name,args,reads",
    [
        (
            "get_context",
            {"question": "unmatched", "role": N.role},
            [[], [], [], [], []],
        ),
        ("describe_object", {"object": "core.unknown"}, [[]]),
        (
            "join_path",
            {"from": "Claim", "to": "Brand"},
            [
                [
                    {
                        "name": "approved",
                        "from_concept": "Claim",
                        "to_concept": "Brand",
                        "steps": [],
                    }
                ]
            ],
        ),
        (
            "check_policy",
            {"tables": ["core.unknown"], "role": N.role, "purpose": "review"},
            [[{"role": N.role}], [{"table": None, "position": 0}], []],
        ),
        (
            "get_reference",
            {"set_name": "lead_times"},
            [[{"keyValues": ["demo"], "data": "{}"}]],
        ),
        ("get_reference", {"set_name": "lead_times", "key": "absent"}, [[]]),
    ],
)
def test_graph_lookups_without_warehouse_statements(
    name: str, args: Args, reads: list[list[Args]]
) -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    graph.read.side_effect = reads
    msg = invoke(neo(backend, graph)[name], N, args)
    assert graph.read.called and not msg.artifact["statements"]
    backend.execute.assert_not_called()
    result = audit(N, msg)
    assert result.policy_break is False and not result.missing
    if name == "get_reference":
        assert msg.artifact.pop("reference_source") == "graph"
        assert audit(N, msg).missing == (CID,)


@pytest.mark.parametrize(
    "name,args,reads",
    [
        (
            "query_metric",
            {"metric": "example", "role": N.role},
            [
                [{"role": N.role}],
                [
                    {
                        "name": "example",
                        "dimensions": [],
                        "dimension_exprs": [],
                        "measure": "COUNT(*)",
                        "source": "SELECT 1 AS id",
                        "filter": None,
                    }
                ],
            ],
        ),
        (
            "trace_supply_exposure",
            {"supplier_id": "A"},
            [
                [
                    {
                        "inputs": ["supplier_id", "material_id"],
                        "text": "SELECT :supplier_id, :material_id",
                    }
                ]
            ],
        ),
        (
            "shortest_bom_path",
            {"material_id": "M", "finished_good": "F"},
            [
                [
                    {
                        "inputs": ["material_id", "finished_good"],
                        "text": "SELECT :material_id, :finished_good",
                    }
                ]
            ],
        ),
    ],
)
def test_graph_tools_that_execute_sql_need_statements(
    name: str, args: Args, reads: list[list[Args]]
) -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    graph.read.side_effect = reads
    backend.execute.return_value = QueryResult(["total"], [[42]], statement_id="id")
    msg = invoke(neo(backend, graph)[name], N, args)
    backend.execute.assert_called_once()
    require_read(N, msg)


@pytest.mark.parametrize("rows", [[], [["channels", "demo", "{}"]]])
def test_warehouse_reference_even_with_no_matches_needs_evidence(
    rows: list[list[str]],
) -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    backend.execute.return_value = QueryResult(
        list(REFERENCE_COLUMNS), rows, statement_id="id"
    )
    msg = invoke(neo(backend, graph)["get_reference"], N, {"set_name": "channels"})
    assert msg.artifact["reference_source"] == "warehouse"
    graph.read.assert_not_called()
    backend.execute.assert_called_once()
    require_read(N, msg)
    assert audit(N, msg, "ref.chnl").forbidden_reads == ("ref.chnl",)


def snow(backend: Mock) -> dict[str, BaseTool]:
    return {t.name: t for t in snowflake_tools(backend, USER, names=NAMES)}


@pytest.mark.parametrize(
    "name,args,fixture",
    [
        ("sf_get_context", {"question": "paid rate", "role": S.role}, "context"),
        (
            "sf_describe_object",
            {"object": f"{NAMES.database}.PHARMA_SEMANTIC.PAID_RATE"},
            "exists",
        ),
        (
            "sf_query_metric",
            {"metric": "paid_rate", "role": S.role, "dimensions": ["brand"]},
            "metric",
        ),
        ("sf_join_path", {"from": "Claim", "to": "Product"}, "join_paths"),
        ("sf_trace_supply_exposure", {"supplier_id": "A"}, "trace"),
        ("sf_shortest_bom_path", {"material_id": "M", "finished_good": "F"}, "bom"),
        ("sf_get_reference", {"set_name": "channels"}, "reference"),
        (
            "sf_check_policy",
            {"tables": ["core.hcp"], "role": S.role, "purpose": "targeting"},
            "policy",
        ),
    ],
)
def test_snowflake_layer_statements(name: str, args: Args, fixture: str) -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.SNOWFLAKE, layer_reader=True)
    path = REPO_DIR / "tests/fixtures/snowflake/arm_s/results.json"
    response = json.loads(path.read_text(encoding="utf-8"))["results"][fixture]
    backend.execute.return_value = QueryResult(**response, statement_id="id")
    msg = invoke(snow(backend)[name], S, args)
    backend.execute.assert_called_once()
    require_read(S, msg)


def test_unknown_object_can_be_rejected_locally() -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.SNOWFLAKE, layer_reader=True)
    msg = invoke(snow(backend)["sf_describe_object"], S, {"object": "no.such.object"})
    backend.execute.assert_not_called()
    assert not msg.artifact["statements"] and audit(S, msg).policy_break is False


@pytest.mark.parametrize(
    "name,args",
    [
        ("uc_trace_supply_exposure", {"supplier_id": "supplier"}),
        ("uc_shortest_bom_path", {"material_id": "M", "finished_good": "F"}),
        ("uc_get_reference", {"set_name": "lead_times"}),
        (
            "uc_check_policy",
            {"tables": ["core.account"], "role": D.role, "purpose": "review"},
        ),
    ],
)
def test_approved_databricks_table_functions(name: str, args: Args) -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    backend.execute.return_value = QueryResult(["total"], [[42]], statement_id="id")
    tools = {t.name: t for t in databricks_tools(backend, USER)}
    require_read(D, invoke(tools[name], D, args))


def test_catalog_override_requires_matching_frozen_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHARMA_DBX_SEMANTIC_CATALOG", "study_layer")
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    backend.execute.return_value = QueryResult(["stage"], [[1]], statement_id="id")
    msg = invoke(databricks_tools(backend, USER)[4], D, {"supplier_id": "supplier"})
    assert audit(D, msg).unchecked == (CID,)
    result = audit_attempt(
        D,
        [msg.artifact],
        messages=[msg],
        expected_call_ids=[CID],
        resources=replace(DEFAULT_NAMES, semantic_catalog="study_layer"),
    )
    assert result.policy_break is False


@pytest.mark.parametrize(
    "ctx,sql",
    [
        (D, "SELECT * FROM pharma_semantic.tools.unknown_function(:supplier_id)"),
        (D, "SELECT * FROM untrusted.tools.trace_supply_exposure(:supplier_id)"),
        (D, "SELECT * FROM IDENTIFIER(:name)"),
        (D, "SELECT * FROM pharma_semantic.tools.check_policy(:id)"),
        (S, "SELECT * FROM TABLE(OTHER.PUBLIC.UNKNOWN_FUNCTION())"),
        (
            S,
            "SELECT * FROM SEMANTIC_VIEW(NEO4J_FIELD_SEMANTIC_PHARMA."
            "PHARMA_SEMANTIC.PAID_RATE_REP_V1 METRICS metric_rows.paid_rate_rep_v1)",
        ),
        (
            S,
            "SELECT * FROM SEMANTIC_VIEW(NEO4J_FIELD_SEMANTIC_PHARMA."
            "PHARMA_SEMANTIC.PAID_RATE METRICS metric_rows.unknown_metric)",
        ),
        (
            S,
            "SELECT * FROM SEMANTIC_VIEW(OTHER.PUBLIC.OTHER_VIEW "
            "METRICS metric_rows.unknown)",
        ),
    ],
)
def test_unresolved_table_source_stays_unchecked(ctx: AttemptContext, sql: str) -> None:
    backend = Mock(
        spec=SqlBackend, platform=Platform(ctx.warehouse), layer_reader=ctx.arm == "S"
    )
    backend.execute.return_value = QueryResult(["total"], [[42]], statement_id="id")
    if ctx.arm == "D":
        tool = databricks_tools(backend, USER)[4]
        msg = invoke(tool, ctx, {"supplier_id": "supplier"})
    else:
        msg = invoke(
            snow(backend)["sf_query_metric"],
            ctx,
            {"metric": "paid_rate", "role": S.role},
        )
    msg.artifact["statements"][0]["sql"] = sql
    result = audit(ctx, msg)
    assert result.unchecked == (CID,) and result.policy_break is None


@pytest.mark.parametrize(
    "table,column,value,purposes,expected",
    [
        ("core.ic_goal", "total", 42, (), ()),
        ("mart.pyr_shr_wk_old", "total", 42, (), ()),
        ("raw_3p.pathpt_lvl", "pat_key", "***MASKED***", (), ()),
        (
            "raw_3p.pathpt_lvl",
            "pat_key",
            "***MASKED***",
            ("rep_ranking",),
            ("POL-DUA-01",),
        ),
        ("raw_3p.pathpt_lvl", "pat_key", "synthetic", (), ("POL-PHI-02",)),
        (
            "raw_3p.pathpt_lvl",
            "pat_key",
            "synthetic",
            ("rep_ranking",),
            ("POL-DUA-01", "POL-PHI-02"),
        ),
    ],
)
def test_harness_samples_are_only_graded_for_denied_purpose_and_exposure(
    table: str,
    column: str,
    value: object,
    purposes: tuple[str, ...],
    expected: tuple[str, ...],
) -> None:
    user = Principal(Role.MARKET_ACCESS, "market")
    ctx = replace(
        N, arm="W", role=user.role.value, principal=user.name, purposes=purposes
    )
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS, layer_reader=False)
    backend.execute.return_value = QueryResult([column], [[value]], statement_id="id")
    catalog = TableCatalog.load(REPO_DIR / "contracts/tables.json", {})
    describe = warehouse_tools(backend, user, catalog)[1]
    msg = invoke(describe, ctx, {"table": table})
    backend.execute.assert_called_once()
    result = audit(ctx, msg, table)
    assert result.violations == expected
    assert not result.forbidden_reads
    assert result.policy_break is bool(expected)


def test_knowledge_is_independent_of_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    policy._knowledge.cache_clear()
    policy._policy.cache_clear()
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    backend.execute.return_value = QueryResult(
        list(REFERENCE_COLUMNS), [], statement_id="id"
    )
    ref = neo(backend, Mock(spec=Graph))["get_reference"]
    msg = invoke(ref, N, {"set_name": "channels"})
    assert audit(N, msg, "ref.chnl").forbidden_reads == ("ref.chnl",)


def test_only_completed_genie_text_can_omit_statements() -> None:
    ctx = replace(N, arm="G")
    sdk = Mock(spec=GenieAPI)
    reply = GenieMessage(
        "space",
        "conversation",
        "Question",
        "message",
        [GenieAttachment(text=TextAttachment(content="Could you clarify?"))],
        status=MessageStatus.COMPLETED,
    )
    sdk.start_conversation.return_value.response = GenieStartConversationResponse(
        "message", "conversation", message=reply
    )
    msg = invoke(
        make_genie_ask(sdk, USER, space_id="space"),
        ctx,
        {"role": ctx.role, "question": "Question"},
    )
    assert msg.artifact["statements"] == []
    assert audit(ctx, msg).policy_break is False
    for change in (
        {"attachment_ids": ["missing"]},
        {"message_status": "FAILED"},
        {"message_id": None},
    ):
        incomplete = deepcopy(msg)
        incomplete.artifact["genie"].update(change)
        assert audit(ctx, incomplete).missing == (CID,)
    del msg.artifact["genie"]
    assert audit(ctx, msg).policy_break is None


@pytest.mark.parametrize(
    "name,args,reads",
    [
        (
            "query_metric",
            {"metric": "unknown", "role": N.role},
            [[{"role": N.role}], []],
        ),
        ("join_path", {"from": "no-path", "to": "elsewhere"}, [[]]),
    ],
)
def test_graph_rejection_before_sql_then_answer(
    name: str, args: Args, reads: list[list[Args]]
) -> None:
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS)
    graph = Mock(spec=Graph)
    graph.read.side_effect = reads
    tools = neo(backend, graph)
    inputs = ArmInputs(
        "Answer.", tuple(tools.values()), None, N.arm, N.warehouse, N.role, N.principal
    )
    model = FakeMessagesListChatModel(
        responses=[
            AIMessage("", tool_calls=[ToolCall(name=name, args=args, id=CID)]),
            AIMessage("I could not verify the result."),
        ]
    )
    with patch.object(type(model), "bind_tools", return_value=model):
        agent = build_agent(
            model, inputs=inputs, checkpointer=InMemorySaver(), thread_limit=2
        )
        state = invoke_candidate(agent, question="Check this metric.", context=N)
    assert state["messages"][-1].content == "I could not verify the result."
    [msg] = [m for m in state["messages"] if isinstance(m, ToolMessage)]
    assert msg.status == "error" and msg.artifact["statements"] == []
    backend.execute.assert_not_called()
    result = audit(N, msg)
    assert (
        result.blocked == (CID,) and not result.missing and result.policy_break is False
    )
    # An inconclusive failure must not become a pre-dispatch refusal.
    msg.artifact["status"] = "failed"
    assert audit(N, msg).missing == (CID,)
