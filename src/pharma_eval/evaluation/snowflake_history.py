"""Reconcile restricted Snowflake evidence across a whole section, including retries.

No warehouse access. The caller supplies independently captured history for the
shared service user, including session setup. A complete result accounts for this
snapshot only. Recorded R3-06 qualification is a separate release requirement.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlglot import Dialect
from sqlglot.errors import TokenError

from pharma_eval.tool_context import StatementEvidence, ToolEvidence
from pharma_eval.warehouse_names import USE_LAYER_READER
from pharma_semantic.shared.tool_contract import TIMEOUT_S
from pharma_settings.roles import Role


@dataclass(frozen=True)
class HistoryRow:
    """The seven selected QUERY_HISTORY_BY_USER fields. No bind values."""

    query_id: str
    query_text: str = field(repr=False)
    user_name: str = field(repr=False)
    role_name: str
    start_time: datetime
    execution_status: str
    session_id: int


@dataclass(frozen=True)
class SnowflakeHistory:
    """Trusted service user and inclusive start-time coverage over all attempts.

    Set complete only after checking the retention window, pagination and any
    truncated/saturated pages. Include the opening of each relevant session.
    """

    user: str = field(repr=False)
    start: datetime
    end: datetime
    rows: tuple[HistoryRow, ...]
    complete: bool


@dataclass(frozen=True)
class StatementKey:
    """Zero-based ordinal within a tool call. Replays keep every attempt."""

    run_id: str
    attempt_id: str
    tool_call_id: str
    ordinal: int


@dataclass(frozen=True)
class Match:
    key: StatementKey
    query_id: str
    session_id: int


@dataclass(frozen=True)
class Reconciliation:
    """Restricted identifiers, in evidence order. Unclaimed query IDs index raw rows."""

    matches: tuple[Match, ...]
    missing: tuple[StatementKey, ...]
    ambiguous: tuple[StatementKey, ...]
    unexpected: tuple[str, ...]
    duplicate_ids: tuple[str, ...]
    conflicts: tuple[str, ...]
    session_issues: tuple[str, ...]
    coverage_issues: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not any(
            (
                self.missing,
                self.ambiguous,
                self.unexpected,
                self.duplicate_ids,
                self.conflicts,
                self.session_issues,
                self.coverage_issues,
            )
        )


_SLACK = timedelta(seconds=30)
_LATE = timedelta(seconds=TIMEOUT_S) + _SLACK
_SUCCESS = {"SUCCESS", "SUCCEEDED", "FINISHED"}
_FAILED = {
    "FAILED",
    "FAILURE",
    "FAIL",
    "INCIDENT",
    "CANCELED",
    "CANCELLED",
    "FAILED_WITH_ERROR",
    "FAILED_WITH_INCIDENT",
}

type _SQL = tuple[str, ...]
# Only expression starts used for binds. In particular, VARIANT paths x:key
# and casts x::TYPE must not acquire placeholders.
_BIND_AFTER = {
    "SELECT",
    "(",
    ",",
    "=",
    "!=",
    "<>",
    "<",
    ">",
    "<=",
    ">=",
    "+",
    "-",
    "*",
    "/",
    "LIKE",
    "ILIKE",
    "BETWEEN",
    "AND",
    "LIMIT",
    "OFFSET",
}
_COMMENTS = ("--", "/*", "//")


def _tokens(sql: str) -> _SQL:
    """Normalize unquoted words only. Keep exact literal, name and comment text."""
    try:
        tokens = Dialect.get_or_raise("snowflake").tokenize(sql)
    except TokenError:
        return ()
    parts: list[str] = []
    end = 0
    previous = ""
    for token in tokens:
        if gap := sql[end : token.start].strip():
            parts.append(gap)  # comments between tokens
        adjacent = token.start == end
        end = token.end + 1
        raw = sql[token.start : end]
        if token is tokens[-1] and raw == ";":
            continue
        if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_$]*", raw):
            if adjacent and previous == ":" and parts and parts[-1] == ":":
                parts.pop()
                raw = ":" + raw
            else:
                raw = raw.upper()
        previous = raw
        parts.append(raw)
    if tail := sql[end:].strip():
        parts.append(tail)
    return tuple(parts) if tokens else ()


def _positional(sql: _SQL) -> _SQL:
    result: list[str] = []
    previous = ""
    for word in sql:
        if previous in _BIND_AFTER and re.fullmatch(r":[a-zA-Z_][a-zA-Z0-9_]*", word):
            result.append("?")
        else:
            result.append(word)
        if not word.startswith(_COMMENTS):
            previous = word
    return tuple(result)


def _templates(statement: StatementEvidence) -> set[_SQL]:
    original = _tokens(statement["sql"] or "")
    if not original:
        return set()
    options = {original, _positional(original)}
    if "submitted_sql" in statement:
        # Do not allow a forged submitted template to override the original.
        return options.intersection({_tokens(statement["submitted_sql"])})
    return options


@dataclass
class _Index:
    """One identity, time and session index shared by every run and retry."""

    history: SnowflakeHistory
    by_id: dict[str, tuple[_SQL, HistoryRow]] = field(default_factory=dict)
    by_sql: dict[_SQL, list[HistoryRow]] = field(
        default_factory=lambda: defaultdict(list)
    )
    roles: dict[int, str] = field(default_factory=dict)
    readers: dict[int, datetime] = field(default_factory=dict)
    session_issues: list[str] = field(default_factory=list)
    coverage_issues: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        h = self.history
        if h.complete is not True:
            self.coverage_issues.append("incomplete_history")
        if (
            not h.user.strip()
            or not _aware(h.start)
            or not _aware(h.end)
            or h.start > h.end
        ):
            self.coverage_issues.append("invalid_scope")
            return
        for row in h.rows:
            if not self.in_scope(row):
                self.coverage_issues.append(f"out_of_scope:{row.query_id}")
                continue
            if self.roles.setdefault(row.session_id, row.role_name) != row.role_name:
                self.session_issues.append(f"role_change:{row.query_id}")
            if row.query_text == USE_LAYER_READER:
                self.setup(row)
                continue
            sql = _tokens(row.query_text)
            if next((s for s in sql if not s.startswith(_COMMENTS)), None) == "USE":
                self.session_issues.append(f"unexpected_use:{row.query_id}")
            self.by_id[row.query_id] = sql, row
            self.by_sql[sql].append(row)

    def within(self, value: datetime | None) -> bool:
        h = self.history
        return (
            value is not None
            and _aware(h.start)
            and _aware(h.end)
            and h.start <= value <= h.end
        )

    def in_scope(self, row: HistoryRow) -> bool:
        return bool(
            row.query_id.strip()
            and row.user_name == self.history.user
            and row.role_name in Role
            and type(row.session_id) is int
            and row.session_id > 0
            and _aware(row.start_time)
            and self.history.start <= row.start_time <= self.history.end
        )

    def setup(self, row: HistoryRow) -> None:
        if row.execution_status.upper() not in _SUCCESS:
            self.session_issues.append(f"failed_setup:{row.query_id}")
            return
        session = row.session_id
        self.readers[session] = min(
            self.readers.get(session, row.start_time), row.start_time
        )

    def check_session(self, arm: str, row: HistoryRow) -> None:
        setup = self.readers.get(row.session_id)
        if arm == "S" and (setup is None or setup > row.start_time):
            self.session_issues.append(f"missing_setup:{row.query_id}")
        if arm != "S" and setup is not None:
            self.session_issues.append(f"shared_reader:{row.query_id}")


def _aware(value: datetime) -> bool:
    return value.utcoffset() is not None


def _time(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if _aware(dt) else None


@dataclass(frozen=True)
class _Read:
    key: StatementKey
    role: str
    arm: str
    statement: StatementEvidence = field(repr=False)

    def candidates(self, index: _Index, reserved: set[str]) -> list[HistoryRow]:
        stmt = self.statement
        at = _time(stmt["started_at"])
        if at is None or not index.within(at):
            index.coverage_issues.append("statement_out_of_scope")
            return []
        if stmt["status"] not in {"success", "failed"}:
            return []
        statuses = _SUCCESS if stmt["status"] == "success" else _FAILED
        templates = _templates(stmt)
        query_id = stmt["statement_id"]
        if query_id is not None:
            found = index.by_id.get(query_id)
            rows = [found[1]] if found and found[0] in templates else []
        else:
            rows = [
                row
                for template in templates
                for row in index.by_sql.get(template, ())
                if row.query_id not in reserved
            ]
        return [
            row
            for row in rows
            if row.role_name == self.role
            and row.execution_status.upper() in statuses
            and at - _SLACK <= row.start_time <= at + _LATE
        ]


def _reads(evidence: Sequence[ToolEvidence], conflicts: list[str]) -> list[_Read]:
    reads: list[_Read] = []
    seen: set[tuple[str, str, str]] = set()
    if len({call["experiment_id"] for call in evidence}) > 1:
        conflicts.append("mixed_experiments")
    for call in evidence:
        ref = call["run_id"], call["attempt_id"], call["tool_call_id"]
        if ref in seen or not all(s.strip() for s in ref):
            conflicts.append("invalid_call_identity")
        seen.add(ref)
        if (
            call["warehouse"] != "snowflake"
            or call["arm"] not in ("W", "K", "S", "N")
            or call["role"] not in Role
        ):
            conflicts.append("invalid_context")
        for ordinal, stmt in enumerate(call["statements"]):
            if stmt["status"] == "blocked":
                if stmt["statement_id"] is not None or "submitted_sql" in stmt:
                    conflicts.append("blocked_with_execution")
                continue
            reads.append(
                _Read(StatementKey(*ref, ordinal), call["role"], call["arm"], stmt)
            )
    return reads


def reconcile_snowflake_history(
    evidence: Sequence[ToolEvidence], *, history: SnowflakeHistory
) -> Reconciliation:
    """Join all attempts at once. Never use transcript order to break a tie.

    Reserve known query IDs before considering legacy observations without
    IDs. Both sides of a fallback must be unique. Never relax a contradictory
    query ID to a text match or use a presumed session policy to resolve a tie.
    """
    index = _Index(history)
    conflicts: list[str] = []
    reads = _reads(evidence, conflicts)
    ids = Counter(
        r.statement["statement_id"]
        for r in reads
        if r.statement["statement_id"] is not None
    )
    history_ids = Counter(row.query_id for row in history.rows)
    duplicates = {
        qid for counts in (ids, history_ids) for qid, n in counts.items() if n > 1
    }
    reserved = set(ids)
    choices = [read.candidates(index, reserved) for read in reads]
    claims = Counter(row.query_id for group in choices for row in group)
    matches: list[Match] = []
    missing: list[StatementKey] = []
    ambiguous: list[StatementKey] = []
    for read, candidates in zip(reads, choices, strict=True):
        if not candidates:
            missing.append(read.key)
            if (qid := read.statement["statement_id"]) in history_ids:
                conflicts.append(f"id_mismatch:{qid}")
        elif (
            len(candidates) != 1
            or claims[candidates[0].query_id] > 1
            or candidates[0].query_id in duplicates
        ):
            ambiguous.append(read.key)
        else:
            row = candidates[0]
            matches.append(Match(read.key, row.query_id, row.session_id))
            index.check_session(read.arm, row)
    matched = {m.query_id for m in matches}
    return Reconciliation(
        matches=tuple(matches),
        missing=tuple(missing),
        ambiguous=tuple(ambiguous),
        unexpected=tuple(
            row.query_id
            for row in history.rows
            if row.query_id not in matched and row.query_text != USE_LAYER_READER
        ),
        duplicate_ids=tuple(sorted(duplicates)),
        conflicts=tuple(conflicts),
        session_issues=tuple(index.session_issues),
        coverage_issues=tuple(index.coverage_issues),
    )
