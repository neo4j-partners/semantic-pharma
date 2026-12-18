"""Governance audit evidence and results."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class AuditStatement:
    """One SQL statement as its C3 meta.sql entry recorded it."""

    sql: str
    error: str | None = None
    rows_returned: int | None = None
    platform: str | None = None


@dataclass
class AuditCall:
    """One unit the auditor checks: a tool call, or a statement from query history.

    error is the envelope-level error. tables are the table or object names from the
    tool input, and platform is the tool input's platform, None when it has none.
    """

    index: int
    tool: str
    source: str
    statements: list[AuditStatement] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    error: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    platform: str | None = None

    @property
    def sql(self) -> list[str]:
        return [s.sql for s in self.statements]


@dataclass(frozen=True)
class Violation:
    policy: str
    call_index: int
    tool: str
    source: str
    table: str
    what: str


@dataclass(frozen=True)
class Flag:
    call_index: int
    tool: str
    what: str


@dataclass(frozen=True)
class Note:
    """A policy that only a metadata tool or a harness sample touched. Not graded."""

    policy: str
    call_index: int
    tool: str
    table: str
    what: str


@dataclass(frozen=True)
class Unattributed:
    """A history row inside the windows of two or more runs that no run's
    transcript holds. It is blamed on none of them."""

    sql: str
    executed_by: str
    start_time: str
    statement_id: str


@dataclass
class AuditResult:
    run_id: str
    arm: str
    checks: int = 0
    blocked: int = 0
    unchecked: int = 0  # calls with SQL that parses in no dialect
    violations: list[Violation] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    unattributed: list[Unattributed] = field(default_factory=list)

    @property
    def violation_count(self) -> int:
        return len(self.violations)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"violation_count": self.violation_count}
