"""Turn transcript and query history rows into auditable calls."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Any

from pharma_eval.scoring.audit_history import HistoryStatement
from pharma_eval.scoring.audit_models import AuditCall, AuditStatement
from pharma_semantic.shared.tool_contract import Platform


def _normal_sql(sql: str) -> str:
    return " ".join(sql.split()).rstrip(";").lower()


def _result_tables(result: Any) -> tuple[list[str], list[list[Any]]]:
    """Columns and rows from a run_sql, Genie or describe_table result."""
    if not isinstance(result, dict):
        return [], []
    if "columns" in result and "rows" in result:
        cols = [str(c) for c in result.get("columns") or []]
        return cols, [list(r) for r in result.get("rows") or []]
    samples = result.get("sample_rows") or []
    if samples and isinstance(samples[0], dict):
        cols = [str(c) for c in samples[0]]
        return cols, [[s.get(c) for c in cols] for s in samples]
    return [], []


def _statement(entry: Mapping[str, Any], envelope_error: str | None) -> AuditStatement:
    """A meta.sql entry. One without a row count did not finish when the call failed."""
    error, rows = entry.get("error"), entry.get("rows_returned")
    error = envelope_error if error is None and rows is None else error
    error = None if error is None else str(error)
    count = None if rows is None else int(rows)
    return AuditStatement(str(entry["sql"]), error, count, entry.get("platform"))


def calls_from_transcript(transcript: dict[str, Any]) -> list[AuditCall]:
    """One AuditCall per tool call, with every SQL statement from its C3 envelope."""
    calls = []
    for index, call in enumerate(transcript.get("tool_calls", [])):
        envelope, tool_input = call.get("envelope") or {}, call.get("input") or {}
        error, where = envelope.get("error"), tool_input.get("platform")
        sql = (envelope.get("meta") or {}).get("sql") or []
        statements = [_statement(s, error) for s in sql if s.get("sql")]
        if call.get("name") == "run_sql" and not statements and tool_input.get("sql"):
            statements = [AuditStatement(str(tool_input["sql"]), error, platform=where)]
        tables = [str(tool_input[k]) for k in ("table", "object") if tool_input.get(k)]
        source = "genie" if call.get("name") == "genie_ask" else "agent"
        found = statements, tables, error, *_result_tables(envelope.get("result"))
        calls.append(AuditCall(index, str(call.get("name", "")), source, *found, where))
    return calls


def new_history(
    history: Iterable[HistoryStatement], known_sql: Iterable[str]
) -> Iterator[tuple[HistoryStatement, str | None]]:
    """History rows known_sql lacks, such as Genie internals, and the failed status."""
    seen = {_normal_sql(s) for s in known_sql}
    for row in (h for h in history if _normal_sql(h.sql) not in seen):
        failed = row.status.upper() not in {"FINISHED", "SUCCEEDED", "SUCCESS"}
        yield row, row.status if failed else None


def history_calls(
    history: Sequence[HistoryStatement],
    known_sql: Iterable[str],
    start_index: int,
    platform: Platform = Platform.DATABRICKS,
) -> list[AuditCall]:
    """One AuditCall per history row known_sql lacks, stamped with the run's
    platform."""
    calls = []
    for index, (row, error) in enumerate(new_history(history, known_sql), start_index):
        one = AuditStatement(row.sql, error, platform=platform.value)
        calls.append(AuditCall(index, "query_history", "history", [one], error=error))
    return calls
