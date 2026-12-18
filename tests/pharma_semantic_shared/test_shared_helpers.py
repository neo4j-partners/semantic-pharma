"""The shared config error base and the C3 statement and row helpers."""

from __future__ import annotations

import pytest

from pharma_eval.warehouse import config as eval_config
from pharma_load import config as load_config
from pharma_semantic.neo4j.config import SettingsError
from pharma_semantic.shared import errors
from pharma_semantic.shared.tool_contract import (
    Platform,
    SqlStatement,
    StatementStamp,
    ToolMeta,
    ToolResult,
    trim_rows,
)


@pytest.mark.parametrize(
    "error_type",
    [load_config.ConfigError, eval_config.ConfigError, SettingsError],
)
def test_config_errors_share_one_base(error_type: type[Exception]) -> None:
    with pytest.raises(errors.ConfigError):
        raise error_type("missing")
    assert issubclass(error_type, ValueError)


def test_statement_stamp_keeps_its_start_time() -> None:
    stamp = StatementStamp(Platform.FABRIC, "SELECT 1", "sp-x", "2026-01-01T00:00")
    assert stamp.ok(3) == SqlStatement(
        Platform.FABRIC,
        "SELECT 1",
        rows_returned=3,
        principal="sp-x",
        started_at="2026-01-01T00:00",
    )
    assert stamp.failed("boom") == SqlStatement(
        Platform.FABRIC,
        "SELECT 1",
        error="boom",
        principal="sp-x",
        started_at="2026-01-01T00:00",
    )


def test_a_shown_statement_reaches_the_model_and_the_audit_keeps_both() -> None:
    """neo-layer-9 rule 22 R2 [seq C1]: ``model_view`` swaps a statement's SQL
    for its ``shown`` text and drops ``shown``. ``to_dict`` keeps both."""
    shown = StatementStamp(
        Platform.DATABRICKS, "SELECT a JOIN b", "sp", "t", shown="f()"
    )
    plain = StatementStamp(Platform.DATABRICKS, "SELECT 2", "sp", "t")
    assert shown.ok(1).shown == shown.failed("x").shown == "f()"
    assert plain.ok(1).shown is None
    out = ToolResult(result={"n": 1}, meta=ToolMeta(sql=[shown.ok(1), plain.ok(0)]))
    full = out.to_dict()
    assert [(s["sql"], s["shown"]) for s in full["meta"]["sql"]] == [
        ("SELECT a JOIN b", "f()"),
        ("SELECT 2", None),
    ]
    view = out.model_view()
    assert [s["sql"] for s in view["meta"]["sql"]] == ["f()", "SELECT 2"]
    assert all("shown" not in s for s in view["meta"]["sql"])
    assert view["result"] == full["result"]
    assert out.to_dict() == full


@pytest.mark.parametrize(
    ("rows", "limit", "expected"),
    [([1, 2, 3], 3, ([1, 2, 3], False)), ([1, 2, 3, 4], 3, ([1, 2, 3], True))],
)
def test_trim_rows(
    rows: list[int], limit: int, expected: tuple[list[int], bool]
) -> None:
    assert trim_rows(rows, limit) == expected
