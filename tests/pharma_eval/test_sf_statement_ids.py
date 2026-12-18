"""Snowflake statement attribution at the DB-API boundary, without a driver session."""

from unittest.mock import Mock

import pytest
from snowflake.connector.errors import ProgrammingError

from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import DbApiBackend, SqlExecutionError, SqlTimeoutError
from pharma_semantic.shared.tool_contract import Platform


def _backend(cursor: Mock) -> DbApiBackend:
    connection = Mock()
    connection.cursor.return_value = cursor
    return DbApiBackend(
        platform=Platform.SNOWFLAKE,
        connect=lambda *_: connection,
        driver_errors=(ProgrammingError,),
    )


@pytest.mark.parametrize("attribute", ["sfqid", "query_id"])
@pytest.mark.parametrize("query_id", ["test-query", None])
def test_query_id_on_success(
    principal: Principal, attribute: str, query_id: str | None
) -> None:
    cursor = Mock(description=[("answer",)])
    setattr(cursor, attribute, query_id)
    cursor.fetchmany.return_value = [(42,)]
    result = _backend(cursor).execute("SELECT 42", principal, 1, 60)
    assert result.statement_id == query_id
    assert result.rows == [[42]]
    cursor.close.assert_called_once()


@pytest.mark.parametrize(
    ("error_id", "cursor_id", "expected"),
    [
        ("failed-id", None, "failed-id"),
        ("failed-id", "cursor-id", "failed-id"),
        (None, "cursor-id", "cursor-id"),
        (None, None, None),
    ],
)
def test_failed_statement_identity(
    principal: Principal,
    error_id: str | None,
    cursor_id: str | None,
    expected: str | None,
) -> None:
    cursor = Mock(sfqid=cursor_id)
    cursor.close.side_effect = lambda: setattr(cursor, "sfqid", None)
    cursor.execute.side_effect = ProgrammingError(
        "timed out", errno=630, sfqid=error_id
    )
    with pytest.raises(SqlTimeoutError) as failed:
        _backend(cursor).execute("SELECT 42", principal, 1, 60)
    assert isinstance(failed.value, SqlExecutionError)
    assert failed.value.statement_id == expected
    assert str(failed.value) == "query timed out after 60 s"
    cursor.close.assert_called_once()
