"""Per-table fingerprints that every engine computes with the same SQL.

A fingerprint is the row count plus, for each column:

- ``null_count``: ``COUNT(*) - COUNT(col)``
- ``distinct_count``: ``COUNT(DISTINCT col)``
- ``min`` and ``max``: ``MIN(col)`` and ``MAX(col)``
- for STRING columns, ``leading_zero_count``: rows where ``col LIKE '0%'``
- for STRING columns, ``dash_count``: rows where ``col LIKE '%-%'``
- for INT, BIGINT, DECIMAL and DOUBLE columns, ``total``: ``SUM(col)``. A
  changed number moves the sum even when the counts, minimum and maximum stay
  put. INT is summed as BIGINT because T-SQL overflows an INT sum.

BOOLEAN columns are aggregated as ``CAST(col AS INT)`` because T-SQL cannot
take MIN or MAX of a ``bit``. The SQL uses only these portable constructs, so
it runs unchanged on Databricks SQL, T-SQL and DuckDB apart from identifier
quoting. The two string counts catch an NDC that lost its leading zeros or a
Fabric NDC that lost its dashes, even when MIN and MAX happen to survive.

Each engine returns its own Python types, so values are normalized by the
manifest type before comparison: dates and timestamps to ISO strings in UTC,
decimals to plain strings without trailing zeros and doubles to ``repr``. A
DOUBLE sum depends on the order of addition, so it is rounded to 12 significant
digits.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from pharma_load.dialects import Dialect
from pharma_load.manifest import ColumnSpec
from pharma_load.sqltypes import SqlType


@dataclass(frozen=True)
class ColumnStats:
    name: str
    null_count: int
    distinct_count: int
    min: str | None
    max: str | None
    leading_zero_count: int | None = None
    dash_count: int | None = None
    total: str | None = None


@dataclass(frozen=True)
class TableFingerprint:
    row_count: int
    columns: tuple[ColumnStats, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_count": self.row_count,
            "columns": [asdict(column) for column in self.columns],
        }

    def digest(self) -> str:
        """A sha256 over the canonical JSON form, for run logs."""
        payload = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


SUMMED = frozenset({"INT", "BIGINT", "DECIMAL", "DOUBLE"})


def _value_expr(column: ColumnSpec, dialect: Dialect) -> str:
    quoted = dialect.quote(column.name)
    if column.type.name == "BOOLEAN":
        return f"CAST({quoted} AS INT)"
    return quoted


def _sum_expr(column: ColumnSpec, dialect: Dialect) -> str:
    quoted = dialect.quote(column.name)
    if column.type.name in ("INT", "BIGINT"):
        return f"CAST({quoted} AS BIGINT)"
    return quoted


def fingerprint_sql(
    source: str, columns: tuple[ColumnSpec, ...], dialect: Dialect
) -> str:
    """One SELECT that returns the whole fingerprint as a single row.

    ``source`` is a table reference or, for DuckDB, a ``read_parquet(...)``
    call.
    """
    parts = ["COUNT(*) AS row_count"]
    for index, column in enumerate(columns):
        value = _value_expr(column, dialect)
        parts += [
            f"COUNT(*) - COUNT({value}) AS n{index}",
            f"COUNT(DISTINCT {value}) AS d{index}",
            f"MIN({value}) AS lo{index}",
            f"MAX({value}) AS hi{index}",
        ]
        if column.type.name == "STRING":
            quoted = dialect.quote(column.name)
            parts += [
                f"SUM(CASE WHEN {quoted} LIKE '0%' THEN 1 ELSE 0 END) AS z{index}",
                f"SUM(CASE WHEN {quoted} LIKE '%-%' THEN 1 ELSE 0 END) AS h{index}",
            ]
        if column.type.name in SUMMED:
            parts.append(f"SUM({_sum_expr(column, dialect)}) AS s{index}")
    return "SELECT\n  " + ",\n  ".join(parts) + f"\nFROM {source}"


def normalize_value(value: Any, sql_type: SqlType) -> str | None:
    """Render one MIN or MAX value the same way for every engine."""
    if value is None:
        return None
    match sql_type.name:
        case "DATE":
            if isinstance(value, datetime):
                return value.date().isoformat()
            if isinstance(value, date):
                return value.isoformat()
            return date.fromisoformat(str(value)[:10]).isoformat()
        case "TIMESTAMP":
            stamp = (
                value
                if isinstance(value, datetime)
                else datetime.fromisoformat(str(value))
            )
            if stamp.tzinfo is not None:
                stamp = stamp.astimezone(UTC).replace(tzinfo=None)
            return stamp.isoformat(timespec="microseconds")
        case "DECIMAL":
            number = Decimal(str(value))
            text = format(number.normalize(), "f")
            return "0" if number.is_zero() else text
        case "DOUBLE":
            return repr(float(value))
        case "INT" | "BIGINT" | "BOOLEAN":
            return str(int(value))
    return str(value)


def normalize_sum(value: Any, sql_type: SqlType) -> str | None:
    """Render one SUM value the same way for every engine."""
    if value is None:
        return None
    if sql_type.name == "DOUBLE":
        return format(float(value), ".12g")
    return normalize_value(value, sql_type)


def _count(value: Any) -> int:
    return 0 if value is None else int(value)


def parse_fingerprint(
    row: tuple[Any, ...], columns: tuple[ColumnSpec, ...]
) -> TableFingerprint:
    """Turn the single row from ``fingerprint_sql`` into a fingerprint."""
    values = iter(row)
    row_count = _count(next(values))
    stats = []
    for column in columns:
        null_count = _count(next(values))
        distinct_count = _count(next(values))
        low = normalize_value(next(values), column.type)
        high = normalize_value(next(values), column.type)
        zeros = dashes = None
        if column.type.name == "STRING":
            zeros = _count(next(values))
            dashes = _count(next(values))
        total = None
        if column.type.name in SUMMED:
            total = normalize_sum(next(values), column.type)
        stats.append(
            ColumnStats(
                name=column.name,
                null_count=null_count,
                distinct_count=distinct_count,
                min=low,
                max=high,
                leading_zero_count=zeros,
                dash_count=dashes,
                total=total,
            )
        )
    return TableFingerprint(row_count=row_count, columns=tuple(stats))


def diff_fingerprints(
    expected: TableFingerprint, actual: TableFingerprint
) -> list[str]:
    """Describe every stat that differs. An empty list means they match."""
    problems = []
    if expected.row_count != actual.row_count:
        problems.append(
            f"row_count expected {expected.row_count}, got {actual.row_count}"
        )
    actual_columns = {column.name.lower(): column for column in actual.columns}
    for want in expected.columns:
        got = actual_columns.get(want.name.lower())
        if got is None:
            problems.append(f"{want.name} missing")
            continue
        for field_name, want_value in asdict(want).items():
            if field_name == "name":
                continue
            got_value = getattr(got, field_name)
            if want_value != got_value:
                problems.append(
                    f"{want.name}.{field_name} expected {want_value!r}, "
                    f"got {got_value!r}"
                )
    return problems
