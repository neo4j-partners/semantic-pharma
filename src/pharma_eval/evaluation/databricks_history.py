"""Reconcile restricted Databricks attempt artifacts against independent history."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Literal

from pharma_eval.tool_context import AttemptContext, StatementEvidence, ToolEvidence
from pharma_semantic.shared.tool_contract import Platform

_TERMINAL = frozenset({"FINISHED", "FAILED", "CANCELED"})
type _Method = Literal["id", "tags", "scope"]


@dataclass(frozen=True)
class DatabricksStatementTags:
    """Independent query tags with a zero-based statement ordinal."""

    run_id: str
    attempt_id: str
    tool_call_id: str
    statement_ordinal: int


@dataclass(frozen=True)
class DatabricksHistoryRow:
    """Restricted system.query.history row. Normalize masked fields to None."""

    workspace_id: str
    warehouse_id: str | None
    statement_id: str | None
    executed_by: str | None
    executed_as: str | None
    started_at: datetime
    status: str
    sql: str | None = field(repr=False)
    genie_space_id: str | None = None
    tags: DatabricksStatementTags | None = None


@dataclass(frozen=True)
class DatabricksHistoryScope:
    """Trusted attempt window and identity binding, using comparable history IDs."""

    workspace_id: str
    warehouse_id: str
    principal: str
    executed_by: str
    executed_as: str
    start: datetime
    end: datetime
    genie_space_id: str | None = None
    # Set only when the attempt controlled this principal and source in the window.
    exclusive: bool = False


@dataclass(frozen=True)
class DatabricksHistorySnapshot:
    """Independent history for all supplied scopes in the half-open interval.

    Mark complete only after visibility, lag, and pagination are accounted for.
    Include rows for the scope even if they have no tags or are unsuccessful.
    """

    rows: tuple[DatabricksHistoryRow, ...]
    start: datetime
    end: datetime
    complete: bool


@dataclass(frozen=True)
class StatementRef:
    run_id: str
    attempt_id: str
    tool_call_id: str
    ordinal: int


@dataclass(frozen=True)
class DatabricksHistoryMatch:
    ref: StatementRef
    row: DatabricksHistoryRow
    method: _Method
    attachment_id: str | None


@dataclass(frozen=True)
class DatabricksHistoryConflict:
    reason: str
    run_id: str
    attempt_id: str
    tool_call_id: str
    ordinal: int | None


@dataclass(frozen=True)
class DatabricksHistoryResult:
    """Restricted result for the replay gate and independent policy inspection."""

    matches: tuple[DatabricksHistoryMatch, ...]
    missing: tuple[StatementRef, ...]
    ambiguous: tuple[StatementRef, ...]
    unexpected: tuple[DatabricksHistoryRow, ...]
    conflicts: tuple[DatabricksHistoryConflict, ...]
    duplicate_ids: tuple[str, ...]
    coverage_complete: bool

    @property
    def complete(self) -> bool:
        return self.coverage_complete and not any(
            (
                self.missing,
                self.ambiguous,
                self.unexpected,
                self.conflicts,
                self.duplicate_ids,
            )
        )


@dataclass(frozen=True)
class _Observation:
    ref: StatementRef
    scope: DatabricksHistoryScope
    statement: StatementEvidence
    attachment_id: str | None

    @property
    def tags(self) -> DatabricksStatementTags:
        ref = self.ref
        return DatabricksStatementTags(
            ref.run_id, ref.attempt_id, ref.tool_call_id, ref.ordinal
        )


def _aware(value: datetime) -> bool:
    return value.utcoffset() is not None


def _valid_window(start: datetime, end: datetime) -> bool:
    return _aware(start) and _aware(end) and start < end


def _validate_scopes(
    contexts: Sequence[AttemptContext],
    scopes: Mapping[str, DatabricksHistoryScope],
    snapshot: DatabricksHistorySnapshot,
) -> dict[str, AttemptContext]:
    by_attempt = {context.attempt_id: context for context in contexts}
    if len(by_attempt) != len(contexts) or by_attempt.keys() != scopes.keys():
        raise ValueError("Databricks history requires one scope per distinct attempt")
    if not _valid_window(snapshot.start, snapshot.end) or any(
        not _aware(row.started_at) for row in snapshot.rows
    ):
        raise ValueError("Invalid Databricks history capture times")
    for context in contexts:
        context.validate()
        scope = scopes[context.attempt_id]
        if (
            context.warehouse != Platform.DATABRICKS
            or scope.principal != context.principal
            or (context.arm == "G") != bool(scope.genie_space_id)
            or not _valid_window(scope.start, scope.end)
            or not all(
                value.strip()
                for value in (
                    scope.workspace_id,
                    scope.warehouse_id,
                    scope.executed_by,
                    scope.executed_as,
                )
            )
        ):
            raise ValueError("Invalid Databricks attempt history scope")
    return by_attempt


def _observations(
    contexts: Mapping[str, AttemptContext],
    scopes: Mapping[str, DatabricksHistoryScope],
    evidence: Sequence[ToolEvidence],
) -> tuple[list[_Observation], list[DatabricksHistoryConflict]]:
    trusted = {
        attempt: {**asdict(ctx), "purposes": list(ctx.purposes)}
        for attempt, ctx in contexts.items()
    }
    observations: list[_Observation] = []
    conflicts: list[DatabricksHistoryConflict] = []
    seen: set[tuple[str, str]] = set()
    for call in evidence:
        attempt, call_id = call["attempt_id"], call["tool_call_id"]
        if (
            attempt not in trusted
            or not trusted[attempt].items() <= call.items()
            or not call_id.strip()
            or (attempt, call_id) in seen
        ):
            raise ValueError(
                "Databricks tool evidence does not match a distinct scoped call"
            )
        seen.add((attempt, call_id))
        scope = scopes[attempt]
        genie = call.get("genie")
        attachments = genie["attachment_ids"] if genie else ()
        if (genie and genie["space_id"] != scope.genie_space_id) or (
            scope.genie_space_id and not genie and call["status"] != "blocked"
        ):
            conflicts.append(
                DatabricksHistoryConflict(
                    "genie_space", call["run_id"], attempt, call_id, None
                )
            )
        for ordinal, statement in enumerate(call["statements"]):
            ref = StatementRef(call["run_id"], attempt, call_id, ordinal)
            if statement["status"] == "blocked":
                if statement["statement_id"]:
                    conflicts.append(_conflict(ref, "blocked_with_id"))
                continue
            attachment = attachments[ordinal] if ordinal < len(attachments) else None
            observations.append(_Observation(ref, scope, statement, attachment))
    return observations, conflicts


def _conflict(ref: StatementRef, reason: str) -> DatabricksHistoryConflict:
    return DatabricksHistoryConflict(
        reason, ref.run_id, ref.attempt_id, ref.tool_call_id, ref.ordinal
    )


def _in_window(row: DatabricksHistoryRow, scope: DatabricksHistoryScope) -> bool:
    return (
        row.workspace_id == scope.workspace_id
        and scope.start <= row.started_at < scope.end
    )


def _same_source(row: DatabricksHistoryRow, scope: DatabricksHistoryScope) -> bool:
    return row.genie_space_id == scope.genie_space_id


def _same_identity(row: DatabricksHistoryRow, scope: DatabricksHistoryScope) -> bool:
    return row.executed_by == scope.executed_by and row.executed_as == scope.executed_as


def _sql(value: str | None) -> str:
    # Preserve spaces, comments and case inside SQL. Strip one trailing delimiter.
    return value.strip().removesuffix(";").rstrip() if value else ""


def _sent_sql(observation: _Observation) -> str:
    statement = observation.statement
    return _sql(statement.get("submitted_sql", statement["sql"]))


def _match_issues(observation: _Observation, row: DatabricksHistoryRow) -> list[str]:
    scope = observation.scope
    issues = []
    if not _in_window(row, scope) or row.warehouse_id != scope.warehouse_id:
        issues.append("scope")
    if not _same_source(row, scope):
        issues.append("genie_space")
    if not _same_identity(row, scope):
        issues.append("principal")
    if row.tags is not None and row.tags != observation.tags:
        issues.append("tags")
    if not row.statement_id:
        issues.append("statement_id_unavailable")
    recorded = _sql(row.sql)
    sent = _sent_sql(observation)
    if not recorded:
        issues.append("sql_unavailable")
    elif sent and sent != recorded:
        issues.append("sql_mismatch")
    if row.status not in _TERMINAL:
        issues.append("nonterminal")
    elif (expected := observation.statement["status"]) in ("success", "failed") and (
        (row.status == "FINISHED") != (expected == "success")
    ):
        issues.append("status_mismatch")
    return issues


def _could_belong(row: DatabricksHistoryRow, scope: DatabricksHistoryScope) -> bool:
    return (
        _in_window(row, scope)
        and _same_source(row, scope)
        and row.warehouse_id in (None, scope.warehouse_id)
        and (
            scope.genie_space_id is not None
            or row.executed_by in (None, scope.executed_by)
            or row.executed_as in (None, scope.executed_as)
        )
    )


def _after_dispatch(row: DatabricksHistoryRow, statement: StatementEvidence) -> bool:
    try:
        started = datetime.fromisoformat(statement["started_at"])
    except ValueError:
        return False
    return _aware(started) and row.started_at >= started


@dataclass
class _Allocation:
    matches: dict[StatementRef, DatabricksHistoryMatch] = field(default_factory=dict)
    matched_rows: set[int] = field(default_factory=set)
    reserved_rows: set[int] = field(default_factory=set)
    missing: set[StatementRef] = field(default_factory=set)
    ambiguous: set[StatementRef] = field(default_factory=set)

    def claim(
        self,
        method: _Method,
        candidates: Sequence[tuple[_Observation, Sequence[int]]],
        rows: Sequence[DatabricksHistoryRow],
        *,
        overlaps: set[int] | None = None,
    ) -> None:
        counts = Counter(index for _, indexes in candidates for index in indexes)
        for observation, indexes in candidates:
            ref = observation.ref
            if not indexes:
                self.missing.add(ref)
            elif (
                len(indexes) != 1
                or counts[indexes[0]] != 1
                or indexes[0] in self.reserved_rows
                or (overlaps is not None and indexes[0] in overlaps)
            ):
                self.ambiguous.add(ref)
            else:
                index = indexes[0]
                self.matches[ref] = DatabricksHistoryMatch(
                    ref, rows[index], method, observation.attachment_id
                )
                self.matched_rows.add(index)
        self.reserved_rows.update(counts)


def _scope_candidates(
    observation: _Observation,
    rows: Sequence[DatabricksHistoryRow],
    indexes: Sequence[int],
) -> list[int]:
    scope = observation.scope
    sent = _sent_sql(observation)
    if not scope.exclusive or not sent:
        return []
    return [
        index
        for index in indexes
        if _in_window(rows[index], scope)
        and rows[index].warehouse_id == scope.warehouse_id
        and _same_source(rows[index], scope)
        and _same_identity(rows[index], scope)
        and _after_dispatch(rows[index], observation.statement)
        and _sql(rows[index].sql) == sent
    ]


def _allocate(
    observations: Sequence[_Observation],
    scopes: Mapping[str, DatabricksHistoryScope],
    rows: Sequence[DatabricksHistoryRow],
    run_ids: set[str],
) -> tuple[_Allocation, tuple[DatabricksHistoryRow, ...], tuple[str, ...]]:
    by_id: dict[tuple[str, str], list[int]] = defaultdict(list)
    by_tags: dict[tuple[str, DatabricksStatementTags], list[int]] = defaultdict(list)
    relevant: set[int] = set()
    overlaps: set[int] = set()
    workspaces = {scope.workspace_id for scope in scopes.values()}
    for index, row in enumerate(rows):
        if row.statement_id:
            by_id[row.workspace_id, row.statement_id].append(index)
        if row.tags:
            by_tags[row.workspace_id, row.tags].append(index)
            if row.tags.run_id in run_ids and row.workspace_id in workspaces:
                relevant.add(index)
        else:
            possible = [scope for scope in scopes.values() if _could_belong(row, scope)]
            if possible:
                relevant.add(index)
            if sum(_same_identity(row, scope) for scope in possible) > 1:
                overlaps.add(index)

    id_claims = []
    tag_claims = []
    needs_scope = []
    for observation in observations:
        workspace = observation.scope.workspace_id
        statement_id = observation.statement["statement_id"]
        if statement_id:
            id_claims.append((observation, by_id.get((workspace, statement_id), [])))
        elif indexes := by_tags.get((workspace, observation.tags)):
            tag_claims.append((observation, indexes))
        else:
            needs_scope.append(observation)

    allocation = _Allocation()
    allocation.claim("id", id_claims, rows)
    allocation.claim("tags", tag_claims, rows)
    untagged = [
        index
        for index in sorted(relevant - allocation.reserved_rows)
        if rows[index].tags is None
    ]
    allocation.claim(
        "scope",
        [(o, _scope_candidates(o, rows, untagged)) for o in needs_scope],
        rows,
        overlaps=overlaps,
    )
    related = relevant | allocation.reserved_rows
    duplicates = tuple(
        sorted(
            {
                statement_id
                for (_, statement_id), indexes in by_id.items()
                if len(indexes) > 1 and related.intersection(indexes)
            }
        )
    )
    unexpected = tuple(
        rows[index] for index in sorted(related - allocation.matched_rows)
    )
    return allocation, unexpected, duplicates


def reconcile_databricks_history(
    contexts: Sequence[AttemptContext],
    evidence: Sequence[ToolEvidence],
    *,
    scopes: Mapping[str, DatabricksHistoryScope],
    snapshot: DatabricksHistorySnapshot,
) -> DatabricksHistoryResult:
    """Allocate distinct observed executions globally, then check scope and coverage."""
    by_attempt = _validate_scopes(contexts, scopes, snapshot)
    observations, conflicts = _observations(by_attempt, scopes, evidence)
    allocation, unexpected, duplicates = _allocate(
        observations, scopes, snapshot.rows, {context.run_id for context in contexts}
    )
    ordered_matches = []
    for observation in observations:
        match = allocation.matches.get(observation.ref)
        if match is not None:
            ordered_matches.append(match)
            conflicts.extend(
                _conflict(observation.ref, reason)
                for reason in _match_issues(observation, match.row)
            )
    return DatabricksHistoryResult(
        matches=tuple(ordered_matches),
        missing=tuple(o.ref for o in observations if o.ref in allocation.missing),
        ambiguous=tuple(o.ref for o in observations if o.ref in allocation.ambiguous),
        unexpected=unexpected,
        conflicts=tuple(conflicts),
        duplicate_ids=duplicates,
        coverage_complete=snapshot.complete
        and all(
            snapshot.start <= s.start and snapshot.end >= s.end for s in scopes.values()
        ),
    )
