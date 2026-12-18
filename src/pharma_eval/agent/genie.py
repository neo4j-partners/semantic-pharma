"""Genie adapter for arm G's genie_ask tool.

The adapter starts a conversation in the Genie space as the run's principal, polls
the message with exponential backoff until it reaches a terminal state or the overall
timeout, and returns the answer text, the generated SQL and a row sample.

The tool takes the requester role. The adapter checks it against the roles in
org.yaml and puts it on the first line of the question, so Genie can apply the
policies for that role. It accepts the same roles and gives the same error text as
arm N's check_policy and arm D's uc_check_policy. Masks and row filters do not
depend on the role: they come from the run's principal, which is the role's
service principal.

GenieClient is the seam. SdkGenieClient wraps the Databricks SDK Genie API. A client
for Genie One MCP or the Genie Agents API can implement the same three methods.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Any, Protocol

from pharma_eval.agent.config import GenieSettings
from pharma_eval.agent.registry import ToolContext, ToolError
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import error_text, infra_error, is_infra_failure
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.knowledge import (
    REPO_KNOWLEDGE_DIR,
    load_knowledge,
    role_names,
    unknown_role_error,
)
from pharma_semantic.shared.tool_contract import (
    INPUT_WHITESPACE,
    Platform,
    SqlStatement,
    StatementStamp,
    ToolMeta,
    ToolResult,
    trim_rows,
    utc_timestamp,
)

TERMINAL_OK = frozenset({"COMPLETED"})
TERMINAL_FAILED = frozenset({"FAILED", "CANCELLED", "QUERY_RESULT_EXPIRED"})


@cache
def org_roles() -> tuple[str, ...]:
    """The requester roles in org.yaml, sorted by name."""
    return tuple(role_names(load_knowledge(REPO_KNOWLEDGE_DIR)))


def requester_role(requested: str, roles: Sequence[str]) -> str:
    """The role in ``roles`` named by ``requested``, trimmed and matched without
    regard to case, as arm N's check_policy matches it."""
    wanted = requested.strip(INPUT_WHITESPACE).upper()
    for role in roles:
        if role.upper() == wanted:
            return role
    raise ToolError(unknown_role_error(requested, roles))


def genie_question(question: str, role: str) -> str:
    """The message sent to Genie: the requester role, a blank line, the question."""
    return f"Requester role: {role}\n\n{question}"


class GenieError(Exception):
    """Genie failed or did not answer in time. The model sees the message.

    A network failure, an HTTP 5xx or a 429 after the SDK's retries raises
    InfraError instead and ends the run. ``statements`` holds the SQL Genie ran
    before the failure, each read result as ok and each unread one as failed.
    """

    def __init__(self, message: str, statements: Sequence[SqlStatement] = ()) -> None:
        super().__init__(message)
        self.statements = tuple(statements)


@dataclass
class GenieQuery:
    """The SQL attachment of a Genie message."""

    attachment_id: str
    sql: str


@dataclass
class GenieMessageState:
    """A transport-neutral view of one Genie message."""

    conversation_id: str
    message_id: str
    status: str
    text: str = ""
    queries: list[GenieQuery] = field(default_factory=list)
    error: str | None = None


@dataclass
class GenieRows:
    columns: list[str]
    rows: list[list[Any]]
    row_count: int | None = None
    truncated: bool = False


class GenieClient(Protocol):
    def start_conversation(self, space_id: str, content: str) -> GenieMessageState: ...

    def get_message(
        self, space_id: str, conversation_id: str, message_id: str
    ) -> GenieMessageState: ...

    def get_query_result(
        self, space_id: str, conversation_id: str, message_id: str, attachment_id: str
    ) -> GenieRows: ...


def _state_from_sdk(message: Any) -> GenieMessageState:
    text_parts: list[str] = []
    queries: list[GenieQuery] = []
    for attachment in message.attachments or ():
        if attachment.text is not None and attachment.text.content:
            text_parts.append(attachment.text.content)
        if attachment.query is not None and attachment.query.query:
            query_id = attachment.attachment_id or attachment.query.id or ""
            queries.append(GenieQuery(query_id, attachment.query.query))
    status = message.status.value if message.status is not None else "SUBMITTED"
    error = message.error.error if message.error is not None else None
    return GenieMessageState(
        conversation_id=message.conversation_id,
        message_id=message.message_id or message.id,
        status=status,
        text="\n\n".join(text_parts),
        queries=queries,
        error=error,
    )


@contextlib.contextmanager
def _sdk_errors() -> Iterator[None]:
    from databricks.sdk.errors import DatabricksError

    try:
        yield
    except (DatabricksError, OSError, RuntimeError) as exc:
        # The SDK raises TimeoutError or RuntimeError when its retries run out.
        if is_infra_failure(exc):
            raise infra_error("genie", exc) from exc
        if isinstance(exc, DatabricksError):
            raise GenieError(f"Genie request failed: {error_text(exc)}") from exc
        raise


class SdkGenieClient:
    """GenieClient over databricks-sdk WorkspaceClient.genie, one per principal."""

    def __init__(self, workspace_client: Any) -> None:
        self._genie = workspace_client.genie

    @classmethod
    def for_principal(cls, host_url: str, principal: Principal) -> SdkGenieClient:
        """A client that authenticates with the principal's Databricks profile."""
        from databricks.sdk import WorkspaceClient
        from databricks.sdk.errors import DatabricksError

        if (profile := principal.databricks) is None:
            raise ConfigError(f"principal {principal.name} has no Databricks profile")
        try:
            client = WorkspaceClient(config=profile.sdk_config(host_url))
        except (ConfigError, DatabricksError, ValueError) as exc:
            if is_infra_failure(exc):
                raise infra_error("genie connect", exc) from exc
            raise GenieError(
                f"could not connect to Genie as {principal.name}: {error_text(exc)}"
            ) from exc
        return cls(client)

    def start_conversation(self, space_id: str, content: str) -> GenieMessageState:
        with _sdk_errors():
            waiter = self._genie.start_conversation(space_id=space_id, content=content)
        reply = waiter.response
        return GenieMessageState(reply.conversation_id, reply.message_id, "SUBMITTED")

    def get_message(
        self, space_id: str, conversation_id: str, message_id: str
    ) -> GenieMessageState:
        with _sdk_errors():
            message = self._genie.get_message(
                space_id=space_id,
                conversation_id=conversation_id,
                message_id=message_id,
            )
        return _state_from_sdk(message)

    def get_query_result(
        self, space_id: str, conversation_id: str, message_id: str, attachment_id: str
    ) -> GenieRows:
        with _sdk_errors():
            response = self._genie.get_message_attachment_query_result(
                space_id=space_id,
                conversation_id=conversation_id,
                message_id=message_id,
                attachment_id=attachment_id,
            )
        if (statement := response.statement_response) is None:
            raise GenieError("Genie returned no statement for the query result")
        status = statement.status
        state = status.state if status is not None else None
        if status is not None and state is not None and state.value != "SUCCEEDED":
            detail = status.error.message if status.error is not None else None
            raise GenieError(f"Genie statement {state.value}: {detail or 'no detail'}")
        manifest = statement.manifest
        columns = (
            [col.name for col in manifest.schema.columns or ()]
            if manifest is not None and manifest.schema is not None
            else []
        )
        result = statement.result
        rows = [list(r) for r in (result.data_array or ())] if result else []
        chunk_rows = result.row_count if result else None
        total = manifest.total_row_count if manifest is not None else None
        # Only the first chunk is read, so a later chunk means rows were left out.
        chunks = (manifest.total_chunk_count or 0) if manifest is not None else 0
        more = chunks > 1 or (
            result is not None and result.next_chunk_index is not None
        )
        return GenieRows(
            columns=columns,
            rows=rows,
            row_count=total if total is not None else chunk_rows,
            truncated=bool(manifest is not None and manifest.truncated) or more,
        )


@dataclass
class GenieAdapter:
    """Ask Genie one question and wait for the answer, with backoff and a timeout."""

    space_id: str
    client_for: Callable[[Principal], GenieClient]
    settings: GenieSettings = field(default_factory=GenieSettings)
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    roles: tuple[str, ...] = field(default_factory=org_roles)
    """The requester roles genie_ask accepts."""
    _clients: dict[str, GenieClient] = field(default_factory=dict)

    def _client(self, principal: Principal) -> GenieClient:
        if principal.name not in self._clients:
            try:
                self._clients[principal.name] = self.client_for(principal)
            except ConfigError as exc:
                raise GenieError(
                    f"could not connect to Genie as {principal.name}: {error_text(exc)}"
                ) from exc
        return self._clients[principal.name]

    def wait(self, client: GenieClient, state: GenieMessageState) -> GenieMessageState:
        deadline = self.clock() + self.settings.timeout_s
        delay = self.settings.poll_initial_s
        while state.status not in TERMINAL_OK | TERMINAL_FAILED:
            if self.clock() + delay > deadline:
                raise GenieError(
                    f"Genie did not finish within {self.settings.timeout_s:g} s"
                )
            self.sleep(delay)
            delay = min(delay * self.settings.poll_backoff, self.settings.poll_max_s)
            state = client.get_message(
                self.space_id, state.conversation_id, state.message_id
            )
        if state.status in TERMINAL_FAILED:
            raise GenieError(
                f"Genie {state.status.lower()}: {state.error or 'no detail'}"
            )
        return state

    def ask(self, question: str, principal: Principal) -> ToolResult:
        client = self._client(principal)
        started_at = utc_timestamp()
        state = self.wait(client, client.start_conversation(self.space_id, question))
        statements: list[SqlStatement] = []
        sample: GenieRows | None = None
        unread: GenieError | None = None
        for query in state.queries:
            stamp = StatementStamp(
                Platform.DATABRICKS, query.sql, principal.name, started_at
            )
            try:
                rows = client.get_query_result(
                    self.space_id,
                    state.conversation_id,
                    state.message_id,
                    query.attachment_id,
                )
            except GenieError as exc:
                statements.append(stamp.failed(str(exc)))
                unread = unread or exc
                continue
            count = rows.row_count if rows.row_count is not None else len(rows.rows)
            statements.append(stamp.ok(count))
            if sample is None:
                sample = rows
        if unread is not None:
            raise GenieError(str(unread), statements)
        kept, cut = trim_rows(sample.rows) if sample else ([], False)
        result = {
            "text": state.text,
            "sql": [q.sql for q in state.queries],
            "columns": sample.columns if sample else [],
            "rows": kept,
            "truncated": bool(sample and (sample.truncated or cut)),
            "conversation_id": state.conversation_id,
            "message_id": state.message_id,
        }
        meta = ToolMeta(
            platform=Platform.DATABRICKS, rows_returned=len(kept), sql=statements
        )
        return ToolResult(result=result, meta=meta)

    def handler(self, tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        role = requester_role(str(tool_input["role"]), self.roles)
        question = genie_question(str(tool_input["question"]), role)
        try:
            return self.ask(question, ctx.principal)
        except GenieError as exc:
            if not exc.statements:
                raise ToolError(str(exc)) from exc
            meta = ToolMeta(platform=Platform.DATABRICKS, sql=list(exc.statements))
            return ToolResult(result=None, meta=meta, error=str(exc))
