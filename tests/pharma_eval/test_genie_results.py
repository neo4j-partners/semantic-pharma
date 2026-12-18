"""A Genie query result that cannot be read raises; it never reads as no rows.

The SDK shapes are the real databricks-sdk dataclasses, so a renamed field fails
here and not in a live run.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from databricks.sdk.service.dashboards import GenieGetMessageQueryResultResponse
from databricks.sdk.service.sql import (
    ColumnInfo,
    ResultData,
    ResultManifest,
    ResultSchema,
    ServiceError,
    StatementResponse,
    StatementState,
    StatementStatus,
)

from pharma_eval.agent.fakes import FakeGenieClient
from pharma_eval.agent.genie import (
    GenieAdapter,
    GenieError,
    GenieMessageState,
    GenieQuery,
    GenieRows,
    SdkGenieClient,
)
from pharma_eval.agent.registry import ToolContext

GENIE_INPUT = {"question": "q", "role": "FIELD_SALES"}
COLUMNS = ResultSchema(columns=[ColumnInfo(name="region"), ColumnInfo(name="trx")])


class ResultApi:
    """The one Genie SDK call get_query_result makes, returning a set response."""

    def __init__(self, statement: StatementResponse | None) -> None:
        self.response = GenieGetMessageQueryResultResponse(statement_response=statement)

    def get_message_attachment_query_result(
        self, **kwargs: str
    ) -> GenieGetMessageQueryResultResponse:
        return self.response


def _read(statement: StatementResponse | None) -> GenieRows:
    client = SdkGenieClient(SimpleNamespace(genie=ResultApi(statement)))
    return client.get_query_result("space", "c1", "m1", "a1")


def _succeeded(manifest: ResultManifest, result: ResultData) -> StatementResponse:
    status = StatementStatus(state=StatementState.SUCCEEDED)
    return StatementResponse(status=status, manifest=manifest, result=result)


def test_a_missing_statement_raises() -> None:
    with pytest.raises(GenieError, match="no statement"):
        _read(None)


@pytest.mark.parametrize(
    "state", [StatementState.FAILED, StatementState.CANCELED, StatementState.CLOSED]
)
def test_a_statement_that_did_not_succeed_raises(state: StatementState) -> None:
    error = ServiceError(message="TABLE_OR_VIEW_NOT_FOUND: core.nope")
    statement = StatementResponse(status=StatementStatus(state=state, error=error))
    with pytest.raises(GenieError, match=f"{state.value}.*TABLE_OR_VIEW_NOT_FOUND"):
        _read(statement)


def test_a_succeeded_statement_with_no_rows_reads_as_zero_rows() -> None:
    manifest = ResultManifest(schema=COLUMNS, total_row_count=0, total_chunk_count=0)
    rows = _read(_succeeded(manifest, ResultData()))
    assert (rows.columns, rows.rows, rows.row_count, rows.truncated) == (
        ["region", "trx"],
        [],
        0,
        False,
    )


def test_the_row_count_is_the_total_and_later_chunks_mark_it_truncated() -> None:
    manifest = ResultManifest(
        schema=COLUMNS, total_row_count=5000, total_chunk_count=3, truncated=False
    )
    first = ResultData(data_array=[["EAST", "10"], ["WEST", "7"]], row_count=2)
    rows = _read(_succeeded(manifest, first))
    assert (rows.rows, rows.row_count, rows.truncated) == (
        [["EAST", "10"], ["WEST", "7"]],
        5000,
        True,
    )
    linked = ResultData(data_array=[["EAST", "10"]], row_count=1, next_chunk_index=1)
    one_chunk = ResultManifest(schema=COLUMNS, total_row_count=2, total_chunk_count=1)
    assert _read(_succeeded(one_chunk, linked)).truncated


def test_one_whole_chunk_is_not_truncated() -> None:
    manifest = ResultManifest(schema=COLUMNS, total_row_count=1, total_chunk_count=1)
    rows = _read(_succeeded(manifest, ResultData(data_array=[["EAST", "10"]])))
    assert (rows.row_count, rows.truncated) == (1, False)


class SecondReadFails(FakeGenieClient):
    """Two SQL attachments: the first result reads, the second raises."""

    def get_message(
        self, space_id: str, conversation_id: str, message_id: str
    ) -> GenieMessageState:
        state = super().get_message(space_id, conversation_id, message_id)
        state.queries.append(GenieQuery("a2", "SELECT * FROM core.nope"))
        return state

    def get_query_result(
        self, space_id: str, conversation_id: str, message_id: str, attachment_id: str
    ) -> GenieRows:
        if attachment_id == "a2":
            raise GenieError("Genie statement FAILED: TABLE_OR_VIEW_NOT_FOUND")
        return super().get_query_result(
            space_id, conversation_id, message_id, attachment_id
        )


def test_a_failed_read_is_an_error_that_keeps_every_statement(
    ctx: ToolContext,
) -> None:
    client = SecondReadFails()
    adapter = GenieAdapter("space", lambda p: client, sleep=lambda s: None)
    out = adapter.handler(GENIE_INPUT, ctx)
    assert out.result is None
    assert out.error is not None
    assert "TABLE_OR_VIEW_NOT_FOUND" in out.error
    read, failed = out.meta.sql
    assert (read.sql, read.rows_returned, read.error) == (client.sql, 1, None)
    assert (failed.sql, failed.rows_returned) == ("SELECT * FROM core.nope", None)
    assert failed.error == "Genie statement FAILED: TABLE_OR_VIEW_NOT_FOUND"
    assert {s.principal for s in out.meta.sql} == {ctx.principal.name}


class FirstReadFails(SecondReadFails):
    """Two SQL attachments: the first result raises, the second reads."""

    def get_message(
        self, space_id: str, conversation_id: str, message_id: str
    ) -> GenieMessageState:
        state = super().get_message(space_id, conversation_id, message_id)
        state.queries.reverse()
        return state


def test_a_failed_read_before_the_last_still_reads_the_rest(
    ctx: ToolContext,
) -> None:
    client = FirstReadFails()
    adapter = GenieAdapter("space", lambda p: client, sleep=lambda s: None)
    out = adapter.handler(GENIE_INPUT, ctx)
    assert out.error is not None
    failed, read = out.meta.sql
    assert (failed.sql, failed.rows_returned) == ("SELECT * FROM core.nope", None)
    assert failed.error == "Genie statement FAILED: TABLE_OR_VIEW_NOT_FOUND"
    assert (read.sql, read.rows_returned, read.error) == (client.sql, 1, None)
