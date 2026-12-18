"""Native role-bound Genie Chat tool for the G arm."""

from datetime import timedelta
from typing import TypedDict, cast

from databricks.sdk.errors import DatabricksError, OperationFailed
from databricks.sdk.service.dashboards import (
    GenieAPI,
    GenieMessage,
    GenieQueryAttachment,
    GenieStartConversationResponse,
    MessageStatus,
)
from databricks.sdk.service.sql import StatementState
from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from pydantic import BaseModel, JsonValue, ValidationError

from pharma_eval.tool_context import (
    AttemptContext,
    PublicMeta,
    PublicStatement,
    PublicToolResult,
    StatementEvidence,
    ToolEvidence,
    ToolInfraError,
    new_evidence,
)
from pharma_eval.warehouse.errors import InfraError, is_infra_failure
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.knowledge import (
    load_knowledge,
    role_names,
    unknown_role_error,
)
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    INPUT_WHITESPACE,
    Platform,
    trim_rows,
)

_WAIT = timedelta(seconds=180)


class _Input(BaseModel, strict=True, extra="forbid"):
    question: str
    role: str


class _UnansweredError(Exception):
    """A Genie message did not complete or its attachment could not be read."""


class _GenieDetails(TypedDict):
    space_id: str
    conversation_id: str | None
    message_id: str | None
    message_status: str | None
    attachment_ids: list[str | None]


class _GenieEvidence(ToolEvidence):
    genie: _GenieDetails


class _Conversation:
    def __init__(self, client: GenieAPI, space_id: str, evidence: ToolEvidence) -> None:
        self.client = client
        self.space_id = space_id
        self.details = _GenieDetails(
            space_id=space_id,
            conversation_id=None,
            message_id=None,
            message_status=None,
            attachment_ids=[],
        )
        self.evidence = _GenieEvidence(**evidence, genie=self.details)
        self.latest: GenieMessage | None = None

    def _observe(self, message: GenieMessage) -> None:
        self.latest = message
        if message.status is not None:
            self.details["message_status"] = message.status.value
            if message.status in {
                MessageStatus.FAILED,
                MessageStatus.CANCELLED,
                MessageStatus.QUERY_RESULT_EXPIRED,
            }:
                # The SDK waiter does not recognize cancellation or expiration.
                raise _UnansweredError(f"Genie {message.status.value.lower()}.")

    def _wait(self, question: str) -> GenieMessage:
        waiter = self.client.start_conversation(self.space_id, question)
        initial = cast("GenieStartConversationResponse", waiter.response)
        self.details["conversation_id"] = initial.conversation_id
        self.details["message_id"] = initial.message_id
        if initial.message is not None:
            self._observe(initial.message)
            if initial.message.status is MessageStatus.COMPLETED:
                return initial.message
        try:
            completed = waiter.result(timeout=_WAIT, callback=self._observe)
        except OperationFailed:
            raise _UnansweredError("Genie failed to complete the message.") from None
        except TimeoutError as exc:
            # The waiter emits this TimeoutError itself; transport timeouts retain the
            # SDK's failure classification.
            if str(exc).startswith("timed out after ") and exc.__cause__ is None:
                self.details["message_status"] = "TIMED_OUT"
                raise _UnansweredError("Genie did not finish within 180 s.") from None
            raise
        self._observe(completed)
        if completed.status is not MessageStatus.COMPLETED:
            raise _UnansweredError("Genie did not return a completed message.")
        return completed

    def _statement(
        self, query: GenieQueryAttachment, attachment_id: str | None
    ) -> None:
        self.details["attachment_ids"].append(attachment_id or query.id)
        self.evidence["statements"].append(
            StatementEvidence(
                sql=query.query,
                statement_id=query.statement_id,
                started_at=self.evidence["started_at"],
                status="missing",
            )
        )

    def _record(self, message: GenieMessage) -> None:
        for attachment in message.attachments or ():
            if attachment.query is not None:
                self._statement(attachment.query, attachment.attachment_id)

    def _unknown_execution(self, statement_id: str | None = None) -> None:
        if self.latest is not None:
            self._record(self.latest)
        statements = self.evidence["statements"]
        if not statements or (
            statement_id is not None
            and all(
                statement["statement_id"] != statement_id for statement in statements
            )
        ):
            self.evidence["statements"].append(
                StatementEvidence(
                    sql=None,
                    statement_id=statement_id,
                    started_at=self.evidence["started_at"],
                    status="missing",
                )
            )

    def _read(
        self, attachment_id: str | None, evidence: StatementEvidence
    ) -> tuple[list[str], list[list[str]], bool]:
        conversation_id, message_id = (
            self.details["conversation_id"],
            self.details["message_id"],
        )
        if not attachment_id or not conversation_id or not message_id:
            raise _UnansweredError("Genie returned an incomplete query attachment.")
        try:
            response = self.client.get_message_attachment_query_result(
                self.space_id, conversation_id, message_id, attachment_id
            )
        except DatabricksError as exc:
            if is_infra_failure(exc):
                raise
            evidence["error"] = type(exc).__name__
            raise _UnansweredError("Genie could not read the query result.") from None
        if (statement := response.statement_response) is None:
            raise _UnansweredError("Genie returned no statement for the query result.")
        returned_id = statement.statement_id
        if returned_id and evidence["statement_id"] not in {None, returned_id}:
            raise _UnansweredError(
                "Genie returned a different statement for the query result."
            )
        evidence["statement_id"] = returned_id or evidence["statement_id"]
        state = statement.status.state if statement.status else None
        if state is None:
            raise _UnansweredError("Genie returned no status for the query result.")
        if state is not StatementState.SUCCEEDED:
            evidence["status"] = "failed"
            evidence["error"] = state.value
            raise _UnansweredError(f"Genie statement {state.value}.")
        manifest = statement.manifest
        data = statement.result
        total = manifest.total_row_count if manifest else None
        if data is None or (data.data_array is None and total != 0):
            raise _UnansweredError(
                "Genie returned no inline rows for the query result."
            )
        columns = manifest.schema.columns if manifest and manifest.schema else []
        rows, cut = trim_rows(data.data_array or [])
        truncated = (
            cut
            or data.next_chunk_index is not None
            or (total is not None and total > len(rows))
            or bool(
                manifest
                and (manifest.truncated or (manifest.total_chunk_count or 0) > 1)
            )
        )
        evidence["status"] = "success"
        evidence["rows_returned"] = (
            total if total is not None else data.row_count or len(rows)
        )
        return [col.name or "" for col in columns or []], rows, truncated

    def ask(self, question: str) -> PublicToolResult:
        try:
            message = self._wait(question)
        except _UnansweredError as exc:
            self._unknown_execution()
            return self.reply(error=str(exc))
        except (DatabricksError, InfraError, OSError, RuntimeError) as exc:
            self._unknown_execution(
                exc.statement_id if isinstance(exc, InfraError) else None
            )
            if is_infra_failure(exc):
                raise ToolInfraError(self.evidence) from None
            return self.reply(error="Genie could not complete the request.")
        return self._results(message)

    def _results(self, message: GenieMessage) -> PublicToolResult:
        text = [
            a.text.content
            for a in message.attachments or []
            if a.text and a.text.content
        ]
        sample = None
        error = None
        self._record(message)
        statements = self.evidence["statements"]
        for evidence, attachment_id in zip(
            statements, self.details["attachment_ids"], strict=True
        ):
            try:
                out = self._read(attachment_id, evidence)
            except _UnansweredError as exc:
                evidence.setdefault("error", str(exc))
                error = error or str(exc)
                continue
            except (DatabricksError, InfraError, OSError, RuntimeError) as exc:
                evidence["error"] = type(exc).__name__
                if isinstance(exc, InfraError) and exc.statement_id is not None:
                    evidence["statement_id"] = exc.statement_id
                    evidence["status"] = "failed"
                if is_infra_failure(exc):
                    raise ToolInfraError(self.evidence) from None
                error = error or "Genie could not read the query result."
                continue
            if evidence["sql"] is None:
                evidence["status"] = "missing"
                evidence["error"] = "Genie returned no generated SQL."
                error = error or "Genie returned no generated SQL."
            if sample is None:
                sample = out
        if error:
            return self.reply(error=error)
        if not text and sample is None:
            return self.reply(error="Genie returned no answer or query result.")
        columns, rows, truncated = sample if sample is not None else ([], [], False)
        self.evidence["truncated"] = truncated
        return PublicToolResult(
            result={
                "text": "\n\n".join(text),
                "sql": [evidence["sql"] for evidence in statements],
                "columns": cast("list[JsonValue]", columns),
                "rows": cast("list[JsonValue]", rows),
                "truncated": truncated,
            },
            meta=self.public_meta(),
        )

    def public_meta(self) -> PublicMeta:
        return PublicMeta(
            truncated=self.evidence["truncated"],
            sql=[
                PublicStatement(sql=s["sql"])
                for s in self.evidence["statements"]
                if s["sql"] is not None
            ],
        )

    def reply(self, *, error: str) -> PublicToolResult:
        return PublicToolResult(result=None, meta=self.public_meta(), error=error)

    def message(self, public: PublicToolResult) -> ToolMessage:
        if public.error is not None and self.evidence["status"] != "blocked":
            self.evidence["status"] = "failed"
        return ToolMessage(
            name="genie_ask",
            tool_call_id=self.evidence["tool_call_id"],
            content=public.model_dump_json(exclude_unset=True),
            status="error" if public.error is not None else "success",
            artifact=self.evidence,
        )


def make_genie_ask(
    client: GenieAPI, principal: Principal, *, space_id: str
) -> BaseTool:
    """Bind a Genie Chat SDK client authenticated as this attempt's principal."""
    if not space_id.strip():
        raise ValueError("a Genie space is required")
    roles = role_names(load_knowledge())

    schema = ARM_D_FIXED_TOOL_SCHEMAS["genie_ask"]

    @tool(description=schema.description, args_schema=schema.input_schema)
    def genie_ask(runtime: ToolRuntime[AttemptContext], **args: object) -> ToolMessage:
        evidence = new_evidence(
            runtime.context,
            runtime.tool_call_id,
            arm="G",
            platform=Platform.DATABRICKS,
            principal=principal,
        )
        conversation = _Conversation(client, space_id, evidence)
        try:
            given = _Input.model_validate(args)
        except ValidationError:
            conversation.evidence["status"] = "blocked"
            return conversation.message(
                conversation.reply(error="Invalid Genie input.")
            )
        requester = given.role.strip(INPUT_WHITESPACE).upper()
        if requester not in roles:
            conversation.evidence["status"] = "blocked"
            return conversation.message(
                conversation.reply(error=unknown_role_error(given.role, roles))
            )
        # The hint informs Genie policy advice. Only the captured client's
        # credentials and the trusted runtime authorize the request.
        return conversation.message(
            conversation.ask(f"Requester role: {requester}\n\n{given.question}")
        )

    return genie_ask
