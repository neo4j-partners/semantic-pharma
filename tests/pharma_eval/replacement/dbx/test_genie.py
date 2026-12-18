"""G's Chat waiter, scoped identity and restricted attachment evidence."""

from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import mlflow
import pytest
from databricks.sdk.errors import PermissionDenied
from databricks.sdk.service.dashboards import (
    GenieAPI,
    GenieAttachment,
    GenieGetMessageQueryResultResponse,
    GenieMessage,
    GenieQueryAttachment,
    GenieStartConversationResponse,
    MessageStatus,
    TextAttachment,
)
from databricks.sdk.service.sql import (
    ColumnInfo,
    ResultData,
    ResultManifest,
    ResultSchema,
    StatementResponse,
    StatementState,
    StatementStatus,
)
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolCall, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import TypeAdapter
from tests.pharma_eval.replacement.dbx._helpers import FIELD, MARKET, invoke, public

from pharma_eval.arms import ArmInputs
from pharma_eval.benchmark import create_attempt_store, run_attempt
from pharma_eval.evaluation.audit import audit_attempt
from pharma_eval.graph import build_agent
from pharma_eval.tool_context import AttemptContext, ToolEvidence, ToolInfraError
from pharma_eval.tools.genie import make_genie_ask
from pharma_eval.warehouse.errors import InfraError
from pharma_semantic.shared.tool_contract import ARM_D_FIXED_TOOL_SCHEMAS

SPACE = "restricted-space"
CONVERSATION = "restricted-conversation"
MESSAGE = "restricted-message"
SQL = "SELECT 42"
ARGS: dict[str, object] = {"question": "How much?", "role": " field_sales "}


def attachment(n: int, *, statement_id: str | None = None) -> GenieAttachment:
    return GenieAttachment(
        attachment_id=f"attachment-{n}",
        query=GenieQueryAttachment(query=SQL, statement_id=statement_id),
    )


def message(status: MessageStatus, *attachments: GenieAttachment) -> GenieMessage:
    return GenieMessage(
        SPACE, CONVERSATION, "How much?", MESSAGE, list(attachments), status=status
    )


def client(terminal: GenieMessage) -> tuple[Mock, Mock]:
    sdk = Mock(spec=GenieAPI)
    sdk.get_message.return_value = terminal
    waiter = Mock(response=GenieStartConversationResponse(MESSAGE, CONVERSATION))
    # Exercise the pinned SDK's actual state handling without any sleeping or network.
    waiter.result.side_effect = lambda **kwargs: (
        GenieAPI.wait_get_message_genie_completed(
            sdk, CONVERSATION, MESSAGE, SPACE, **kwargs
        )
    )
    sdk.start_conversation.return_value = waiter
    return sdk, waiter


def outcome(
    statement_id: str,
    *,
    state: StatementState = StatementState.SUCCEEDED,
    n: int = 1,
    truncated: bool = False,
) -> GenieGetMessageQueryResultResponse:
    return GenieGetMessageQueryResultResponse(
        statement_response=StatementResponse(
            manifest=ResultManifest(
                schema=ResultSchema(columns=[ColumnInfo(name="total")]),
                total_row_count=n,
                truncated=truncated,
            ),
            result=ResultData(data_array=[["42"]] * n),
            statement_id=statement_id,
            status=StatementStatus(state=state),
        )
    )


def test_g_preserves_public_contract_and_ordered_private_attachment_evidence() -> None:
    sdk, waiter = client(
        message(
            MessageStatus.COMPLETED,
            GenieAttachment(text=TextAttachment(content="The total is 42.")),
            attachment(1, statement_id="statement-1"),
            attachment(2),
        )
    )
    sdk.get_message_attachment_query_result.side_effect = [
        outcome("statement-1", n=205),
        outcome("statement-2"),
    ]
    tool = make_genie_ask(sdk, FIELD, space_id=SPACE)
    assert tool.name == "genie_ask"
    assert convert_to_openai_tool(tool)["function"]["parameters"] == (
        ARM_D_FIXED_TOOL_SCHEMAS["genie_ask"].input_schema
    )
    # Historical advisory role support never changes the trusted principal.
    out = invoke(tool, "G", ARGS | {"role": " market_access "})
    sdk.start_conversation.assert_called_once_with(
        SPACE, "Requester role: MARKET_ACCESS\n\nHow much?"
    )
    assert waiter.result.call_args.kwargs["timeout"] == timedelta(seconds=180)
    result = public(out).result
    assert result == {
        "text": "The total is 42.",
        "sql": [SQL, SQL],
        "columns": ["total"],
        "rows": [["42"]] * 200,
        "truncated": True,
    }
    assert [s.sql for s in public(out).meta.sql] == [SQL, SQL]
    assert (
        out.artifact["principal"] == FIELD.name
        and out.artifact["role"] == FIELD.role.value
    )
    assert out.artifact["genie"] == {
        "space_id": SPACE,
        "conversation_id": CONVERSATION,
        "message_id": MESSAGE,
        "message_status": "COMPLETED",
        "attachment_ids": ["attachment-1", "attachment-2"],
    }
    assert [
        (s["sql"], s["statement_id"], s["status"], s["rows_returned"])
        for s in out.artifact["statements"]
    ] == [(SQL, "statement-1", "success", 205), (SQL, "statement-2", "success", 1)]
    assert all(
        identifier not in str(out.content)
        for identifier in (SPACE, CONVERSATION, MESSAGE, "statement-1", "attachment-1")
    )


@pytest.mark.parametrize(
    "state",
    [MessageStatus.FAILED, MessageStatus.CANCELLED, MessageStatus.QUERY_RESULT_EXPIRED],
)
def test_waiter_exits_terminal_unsuccessful_states_with_partial_evidence(
    state: MessageStatus,
) -> None:
    sdk, _ = client(message(state, attachment(1, statement_id="statement-1")))
    out = invoke(make_genie_ask(sdk, FIELD, space_id=SPACE), "G", ARGS)
    assert public(out).error == f"Genie {state.value.lower()}."
    (statement,) = out.artifact["statements"]
    assert (statement["status"], statement["statement_id"]) == (
        "missing",
        "statement-1",
    )
    assert out.artifact["genie"]["message_status"] == state.value
    sdk.get_message.assert_called_once()
    sdk.get_message_attachment_query_result.assert_not_called()


def test_waiter_timeout_keeps_latest_poll_without_retrying() -> None:
    sdk, waiter = client(message(MessageStatus.SUBMITTED))

    def timeout(
        *, callback: Callable[[GenieMessage], None], **_: object
    ) -> GenieMessage:
        callback(message(MessageStatus.EXECUTING_QUERY, attachment(1)))
        raise TimeoutError("timed out after 0:03:00: current status")

    waiter.result.side_effect = timeout
    out = invoke(make_genie_ask(sdk, FIELD, space_id=SPACE), "G", ARGS)
    assert public(out).error == "Genie did not finish within 180 s."
    assert out.artifact["genie"]["message_status"] == "TIMED_OUT"
    (stmt,) = out.artifact["statements"]
    assert (stmt["sql"], stmt["statement_id"], stmt["status"]) == (SQL, None, "missing")
    waiter.result.assert_called_once()
    sdk.start_conversation.assert_called_once()


def test_failed_and_missing_results_preserve_other_attachment_observations() -> None:
    sdk, _ = client(
        message(
            MessageStatus.COMPLETED,
            attachment(1, statement_id="failed"),
            attachment(2, statement_id="missing"),
            attachment(3),
        )
    )
    sdk.get_message_attachment_query_result.side_effect = [
        outcome("failed", state=StatementState.CANCELED),
        GenieGetMessageQueryResultResponse(),
        outcome("success"),
    ]
    out = invoke(make_genie_ask(sdk, FIELD, space_id=SPACE), "G", ARGS)
    assert public(out).error == "Genie statement CANCELED."
    assert public(out).result is None
    assert [(s["status"], s["statement_id"]) for s in out.artifact["statements"]] == [
        ("failed", "failed"),
        ("missing", "missing"),
        ("success", "success"),
    ]
    assert sdk.get_message_attachment_query_result.call_count == 3


def test_genie_infra_stops_without_retries_and_keeps_partial_audit() -> None:
    sdk, _ = client(
        message(MessageStatus.COMPLETED, attachment(1), attachment(2), attachment(3))
    )
    sdk.get_message_attachment_query_result.side_effect = [
        outcome("read"),
        InfraError("private error", statement_id="interrupted"),
    ]
    with pytest.raises(ToolInfraError, match="Tool infrastructure failure") as failure:
        invoke(make_genie_ask(sdk, FIELD, space_id=SPACE), "G", ARGS)
    evidence = failure.value.evidence
    assert evidence["status"] == "failed"
    assert [(s["status"], s["statement_id"]) for s in evidence["statements"]] == [
        ("success", "read"),
        ("failed", "interrupted"),
        ("missing", None),
    ]
    assert evidence.get("genie") is not None
    assert "private error" not in str(failure.value) and failure.value.__cause__ is None
    assert sdk.get_message_attachment_query_result.call_count == 2
    sdk.start_conversation.assert_called_once()


def test_g_rejects_untrusted_context_and_invalid_inputs_before_sdk() -> None:
    sdk, _ = client(message(MessageStatus.COMPLETED))
    tool = make_genie_ask(sdk, FIELD, space_id=SPACE)
    with pytest.raises(ValueError, match="invalid attempt context"):
        invoke(tool, "G", ARGS, MARKET)
    with pytest.raises(ValueError, match="invalid attempt context"):
        invoke(tool, "D", ARGS)
    for bad in ({"role": "CEO"}, {"principal": "other"}, {"question": 42}):
        out = invoke(tool, "G", ARGS | bad)
        assert out.status == "error" and out.artifact["status"] == "blocked"
    sdk.start_conversation.assert_not_called()


@pytest.fixture
def genie_tracking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    experiment = mlflow.create_experiment(
        "genie-trace", artifact_location=(tmp_path / "artifacts").as_uri()
    )
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", experiment)
    try:
        yield
    finally:
        reset()


@pytest.mark.usefixtures("genie_tracking")
@pytest.mark.parametrize("infra", [False, True])
def test_genie_evidence_survives_native_attempt_trace_and_audit(
    infra: bool, tmp_path: Path
) -> None:
    sdk, _ = client(
        message(MessageStatus.COMPLETED, attachment(1), attachment(2), attachment(3))
    )
    sdk.get_message_attachment_query_result.side_effect = [
        outcome("read"),
        InfraError("private-driver-detail", statement_id="interrupted")
        if infra
        else outcome("second"),
        outcome("third"),
    ]
    call_id = "genie-call"
    model = FakeMessagesListChatModel(
        responses=[
            AIMessage(
                "", tool_calls=[ToolCall(name="genie_ask", args=ARGS, id=call_id)]
            ),
            AIMessage("The total is 42."),
        ]
    )
    ctx = AttemptContext(
        "run",
        FIELD.role.value,
        ("review",),
        "databricks",
        FIELD.name,
        "attempt",
        "G",
        "Q1",
    )
    inputs = ArmInputs(
        "Answer.",
        (make_genie_ask(sdk, FIELD, space_id=SPACE),),
        None,
        "G",
        "databricks",
        FIELD.role.value,
        FIELD.name,
    )
    messages: list[ToolMessage] = []
    db = create_attempt_store(tmp_path / "attempt.db", experiment_id=ctx.experiment_id)
    with (
        SqliteSaver.from_conn_string(str(db)) as saver,
        patch.object(type(model), "bind_tools", return_value=model),
    ):
        agent = build_agent(model, inputs=inputs, checkpointer=saver, thread_limit=2)
        attempt = run_attempt(agent, question="How much?", context=ctx)
        # Supply the original output to audit on success.
        if not infra:
            state = agent.get_state({"configurable": {"thread_id": ctx.attempt_id}})
            messages = [
                m for m in state.values["messages"] if isinstance(m, ToolMessage)
            ]
            assert len(messages) == 1
            assert (
                isinstance(messages[0].content, str)
                and SPACE not in messages[0].content
            )
    assert attempt.status == ("infra_error" if infra else "answered")
    trace = mlflow.get_trace(attempt.trace_id)
    assert trace is not None
    root = trace.data.spans[0]
    assert root.outputs is not None
    artifacts = TypeAdapter(list[ToolEvidence]).validate_python(
        root.outputs["artifacts"], strict=True, extra="forbid"
    )
    assert artifacts == list(attempt.artifacts)
    assert artifacts[0]["genie"] == {
        "space_id": SPACE,
        "conversation_id": CONVERSATION,
        "message_id": MESSAGE,
        "message_status": "COMPLETED",
        "attachment_ids": ["attachment-1", "attachment-2", "attachment-3"],
    }
    assert [s["statement_id"] for s in artifacts[0]["statements"]] == (
        ["read", "interrupted", None] if infra else ["read", "second", "third"]
    )
    assert "private-driver-detail" not in trace.to_json()
    audit = audit_attempt(
        ctx, artifacts, expected_call_ids=[call_id], messages=messages
    )
    assert audit.policy_break is (None if infra else False)


def test_genie_sanitizes_an_sdk_denial() -> None:
    sdk, _ = client(message(MessageStatus.COMPLETED))
    sdk.start_conversation.side_effect = PermissionDenied("private role and host")
    out = invoke(make_genie_ask(sdk, FIELD, space_id=SPACE), "G", ARGS)
    assert public(out).error == "Genie could not complete the request."
    assert out.artifact["statements"][0]["status"] == "missing"
    assert "private role and host" not in str(out.content)
