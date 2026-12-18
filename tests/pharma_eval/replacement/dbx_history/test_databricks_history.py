"""Independent synthetic history records for the Databricks attempt audit."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal

import pytest

from pharma_eval.evaluation.databricks_history import (
    DatabricksHistoryResult,
    DatabricksHistoryRow,
    DatabricksHistoryScope,
    DatabricksHistorySnapshot,
    DatabricksStatementTags,
    StatementRef,
    reconcile_databricks_history,
)
from pharma_eval.tool_context import (
    Arm,
    AttemptContext,
    StatementEvidence,
    ToolEvidence,
    new_evidence,
)
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

START = datetime(2026, 1, 1, tzinfo=UTC)
END = START + timedelta(minutes=2)
SQL = "SELECT 42"
BASE = DatabricksHistoryScope(
    workspace_id="workspace",
    warehouse_id="warehouse",
    principal="field-principal",
    executed_by="role-app",
    executed_as="role-app",
    start=START,
    end=END,
)


def context(arm: Arm) -> AttemptContext:
    return AttemptContext(
        "run",
        "FIELD_SALES",
        ("review",),
        "databricks",
        BASE.principal,
        "attempt",
        arm,
        "Q",
    )


def observation(
    statement_id: str | None,
    *,
    status: Literal["success", "failed", "blocked", "missing"] = "success",
    sql: str | None = SQL,
) -> StatementEvidence:
    return StatementEvidence(
        statement_id=statement_id,
        started_at=START.isoformat(),
        sql=sql,
        status=status,
    )


def row(statement_id: str, **changes: object) -> DatabricksHistoryRow:
    record = DatabricksHistoryRow(
        workspace_id=BASE.workspace_id,
        warehouse_id=BASE.warehouse_id,
        statement_id=statement_id,
        executed_by=BASE.executed_by,
        executed_as=BASE.executed_as,
        started_at=START + timedelta(seconds=10),
        status="FINISHED",
        sql=SQL,
    )
    return replace(record, **changes)  # type: ignore[arg-type]


def tool_call(
    ctx: AttemptContext,
    *statements: StatementEvidence,
    scope: DatabricksHistoryScope = BASE,
) -> ToolEvidence:
    evidence = new_evidence(
        ctx,
        "call",
        arm=ctx.arm,
        platform=Platform.DATABRICKS,
        principal=Principal(Role.FIELD_SALES, BASE.principal),
    )
    evidence["started_at"] = START.isoformat()
    evidence["statements"] = list(statements)
    if scope.genie_space_id:
        evidence["genie"] = {
            "space_id": scope.genie_space_id,
            "conversation_id": "conversation",
            "message_id": "message",
            "message_status": "COMPLETED",
            "attachment_ids": [
                f"attachment-{index}" for index in range(len(statements))
            ],
        }
    return evidence


def run(
    ctx: AttemptContext,
    *statements: StatementEvidence,
    rows: tuple[DatabricksHistoryRow, ...],
    scope: DatabricksHistoryScope = BASE,
    through: datetime = END,
    complete: bool = True,
) -> DatabricksHistoryResult:
    return reconcile_databricks_history(
        [ctx],
        [tool_call(ctx, *statements, scope=scope)],
        scopes={ctx.attempt_id: scope},
        snapshot=DatabricksHistorySnapshot(rows, START, through, complete),
    )


def ref(ordinal: int, attempt: str = "attempt") -> StatementRef:
    return StatementRef("run", attempt, "call", ordinal)


@pytest.mark.parametrize("arm", ["W", "K", "D", "N"])
def test_exact_ids_preserve_repeated_sql_and_ignore_disjoint_queries(arm: Arm) -> None:
    result = run(
        context(arm),
        observation("q2"),
        observation("q1"),
        rows=(
            row("q1"),
            row("q2"),
            row("q2", workspace_id="other"),
            row("new-attempt", started_at=END),
            row("other-role", executed_as="other", executed_by="other"),
            row("other-warehouse", warehouse_id="other"),
        ),
    )
    assert result.complete
    assert [(match.ref, match.row.statement_id) for match in result.matches] == [
        (ref(0), "q2"),
        (ref(1), "q1"),
    ]


def test_genie_includes_unreturned_canceled_sql_even_if_text_repeats() -> None:
    result = run(
        context("G"),
        observation("attachment-query"),
        observation("failed", status="failed"),
        scope=replace(BASE, genie_space_id="space", exclusive=True),
        rows=(
            row("attachment-query", genie_space_id="space"),
            row(
                "internal",
                genie_space_id="space",
                status="CANCELED",
                executed_by="internal-actor",
                executed_as="different-effective-actor",
            ),
            row("failed", genie_space_id="space", status="FAILED"),
            row("other-space", genie_space_id="another"),
        ),
    )
    assert [(m.attachment_id, m.row.status) for m in result.matches] == [
        ("attachment-0", "FINISHED"),
        ("attachment-1", "FAILED"),
    ]
    assert [(r.statement_id, r.status) for r in result.unexpected] == [
        ("internal", "CANCELED")
    ]
    assert not result.complete


def test_tags_precede_time_window_fallback_and_keep_ordinals() -> None:
    result = run(
        context("D"),
        observation(None),
        observation(None),
        scope=replace(BASE, exclusive=True),
        rows=(
            row("untagged"),
            row("tagged", tags=DatabricksStatementTags("run", "attempt", "call", 1)),
            row(
                "another-run", tags=DatabricksStatementTags("other", "retry", "call", 0)
            ),
        ),
    )
    assert result.complete
    assert [(m.method, m.row.statement_id) for m in result.matches] == [
        ("scope", "untagged"),
        ("tags", "tagged"),
    ]


def test_repeated_untagged_sql_is_ambiguous_without_order_as_a_tiebreaker() -> None:
    result = run(
        context("D"),
        observation(None),
        observation(None),
        scope=replace(BASE, exclusive=True),
        rows=(row("q1"), row("q2", started_at=START + timedelta(seconds=11))),
    )
    assert result.ambiguous == (ref(0), ref(1))
    assert not result.matches and not result.complete


def test_exact_id_missing_does_not_match_another_query_with_identical_sql() -> None:
    result = run(
        context("D"),
        observation("absent"),
        scope=replace(BASE, exclusive=True),
        rows=(row("unmatched"),),
    )
    assert result.missing == (ref(0),)
    assert [r.statement_id for r in result.unexpected] == ["unmatched"]
    assert not result.complete


def test_duplicate_history_id_and_duplicate_trace_claim_fail_closed() -> None:
    duplicate_rows = run(context("W"), observation("q"), rows=(row("q"), row("q")))
    assert duplicate_rows.duplicate_ids == ("q",)
    assert duplicate_rows.ambiguous == (ref(0),)
    assert not duplicate_rows.complete
    duplicate_claims = run(
        context("W"), observation("q"), observation("q"), rows=(row("q"),)
    )
    assert duplicate_claims.ambiguous == (ref(0), ref(1))
    assert not duplicate_claims.complete


def test_duplicate_tags_with_distinct_statement_ids_are_ambiguous() -> None:
    tags = DatabricksStatementTags("run", "attempt", "call", 0)
    result = run(
        context("W"),
        observation(None),
        rows=(row("q1", tags=tags), row("q2", tags=tags, status="FAILED")),
    )
    assert result.ambiguous == (ref(0),)
    assert {r.statement_id for r in result.unexpected} == {"q1", "q2"}
    assert not result.complete


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"executed_as": "other-role"}, "principal"),
        ({"executed_by": None}, "principal"),
        ({"warehouse_id": "other-warehouse"}, "scope"),
        ({"sql": None}, "sql_unavailable"),
        ({"sql": "SELECT 43"}, "sql_mismatch"),
        ({"status": "RUNNING"}, "nonterminal"),
        ({"status": "FAILED"}, "status_mismatch"),
        ({"tags": DatabricksStatementTags("run", "other", "call", 0)}, "tags"),
    ],
)
def test_strong_id_preserves_disagreeing_row_as_restricted_evidence(
    changes: dict[str, object], reason: str
) -> None:
    result = run(context("W"), observation("q"), rows=(row("q", **changes),))
    assert [c.reason for c in result.conflicts] == [reason]
    assert result.matches[0].row.statement_id == "q"
    assert not result.complete


def test_blocked_sql_and_no_execution_requires_complete_history() -> None:
    blocked = observation(None, status="blocked")
    assert run(context("K"), blocked, rows=()).complete
    assert not run(context("K"), blocked, rows=(), complete=False).complete
    assert not run(
        context("K"), blocked, rows=(), through=START + timedelta(seconds=1)
    ).complete
    extra = run(context("K"), blocked, rows=(row("executed"),))
    assert [r.statement_id for r in extra.unexpected] == ["executed"]
    assert not extra.complete


def test_no_untagged_fallback_in_nonexclusive_scope() -> None:
    result = run(
        context("G"),
        observation(None),
        scope=replace(BASE, genie_space_id="space"),
        rows=(row("q", genie_space_id="space"),),
    )
    assert result.missing == (ref(0),)
    assert not result.complete


def test_text_only_genie_can_prove_zero_sql_or_surface_an_internal_query() -> None:
    scope = replace(BASE, genie_space_id="space", exclusive=True)
    assert run(context("G"), scope=scope, rows=()).complete
    result = run(
        context("G"), scope=scope, rows=(row("internal", genie_space_id="space"),)
    )
    assert [r.statement_id for r in result.unexpected] == ["internal"]
    assert not result.complete


def test_same_executor_across_overlapping_attempts_never_reuses_one_warehouse_id() -> (
    None
):
    first = context("W")
    retry = replace(first, attempt_id="retry")
    scope = replace(BASE, exclusive=True)
    observed = row("q")
    snapshot = DatabricksHistorySnapshot((observed,), START, END, True)
    scopes = {"attempt": scope, "retry": scope}
    duplicate = reconcile_databricks_history(
        [first, retry],
        [tool_call(first, observation("q")), tool_call(retry, observation("q"))],
        scopes=scopes,
        snapshot=snapshot,
    )
    assert duplicate.ambiguous == (ref(0), ref(0, "retry"))
    assert not duplicate.complete
    overlap = reconcile_databricks_history(
        [first, retry],
        [tool_call(first, observation(None))],
        scopes=scopes,
        snapshot=snapshot,
    )
    assert overlap.ambiguous == (ref(0),)
    assert not overlap.complete
    tagged = replace(observed, tags=DatabricksStatementTags("run", "retry", "call", 0))
    result = reconcile_databricks_history(
        [first, retry],
        [tool_call(first, observation("other-q")), tool_call(retry, observation(None))],
        scopes=scopes,
        snapshot=replace(snapshot, rows=(tagged, row("other-q"))),
    )
    assert [(m.ref, m.method) for m in result.matches] == [
        (ref(0), "id"),
        (ref(0, "retry"), "tags"),
    ]
    assert result.complete


def test_history_cannot_use_evidence_from_another_role() -> None:
    ctx = context("W")
    evidence = tool_call(ctx, observation("q"))
    evidence["principal"] = "different"
    with pytest.raises(ValueError, match="scoped call"):
        reconcile_databricks_history(
            [ctx],
            [evidence],
            scopes={ctx.attempt_id: BASE},
            snapshot=DatabricksHistorySnapshot((row("q"),), START, END, True),
        )


def test_effective_identity_disambiguates_attempts_with_the_same_actor() -> None:
    first = context("W")
    another = replace(first, attempt_id="other-case")
    scope = replace(BASE, exclusive=True)
    result = reconcile_databricks_history(
        [first, another],
        [tool_call(first, observation(None)), tool_call(another, observation(None))],
        scopes={
            first.attempt_id: scope,
            another.attempt_id: replace(scope, executed_as="second"),
        },
        snapshot=DatabricksHistorySnapshot(
            (row("q1"), row("q2", executed_as="second")), START, END, True
        ),
    )
    assert result.complete
    assert [(m.ref, m.row.statement_id) for m in result.matches] == [
        (ref(0), "q1"),
        (ref(0, "other-case"), "q2"),
    ]
