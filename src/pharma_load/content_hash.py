"""Recompute a data file's content hash, as the generator wrote it into the manifest.

A table's hash covers each column's name, type and values, read back from the
parquet file. A knowledge file's hash is the sha256 of its bytes. The loaders and
the golden build compare these with the manifest before they use a file.

A warehouse keeps no row order, so ``warehouse_table_hash`` hashes the rows
sorted, with one cast rule per contract type. ``arrow_table_hash`` computes the
same value from a parquet file, so a reuse check can compare a warehouse table
with its source file.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ColumnTypes = Sequence[tuple[str, str]]


def table_content_hash(columns: ColumnTypes, table: pa.Table) -> str:
    """The hash of ``table`` over its ``columns``, each a name and a SQL type."""
    digest = hashlib.sha256()
    for name, sql_type in columns:
        values = table.column(name).cast(pa.string()).to_pylist()
        payload = json.dumps([name, sql_type, values], separators=(",", ":"))
        digest.update(payload.encode())
    return digest.hexdigest()


def file_problem(
    label: str, path: Path, expected: str, columns: ColumnTypes | None = None
) -> str | None:
    """Why the file at ``path`` does not hold ``expected``, or None when it does.

    A table file passes its ``columns``. A knowledge file passes none. An empty
    ``expected`` is a problem, since there is nothing to compare with.
    """
    if not expected:
        return f"{label}: the manifest has no content hash"
    if not path.is_file():
        return f"{label}: file {path} not found"
    if columns is None:
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        actual = table_content_hash(columns, pq.read_table(path))
    if actual != expected:
        return f"{label}: content hash {actual} does not match manifest {expected}"
    return None


class RowHashError(ValueError):
    """A row does not fit the contract columns it is hashed against."""


@dataclass(frozen=True)
class TableHash:
    """A table's sorted-row hash, with the columns and row count it covers."""

    columns: tuple[tuple[str, str], ...]
    row_count: int
    digest: str


_DECIMAL = re.compile(r"DECIMAL\((\d+),(\d+)\)")
_INT_TYPES = frozenset({"INT", "BIGINT"})


def _string(value: object) -> str:
    if not isinstance(value, str):
        raise RowHashError(f"STRING needs a str, not {type(value).__name__}")
    return value


def _integer(sql_type: str, value: object) -> str:
    if (
        isinstance(value, Decimal)
        and value.is_finite()
        and value == value.to_integral_value()
    ):
        return str(int(value))
    if isinstance(value, bool) or not isinstance(value, int):
        raise RowHashError(f"{sql_type} needs an int, not {value!r}")
    return str(value)


def _date(value: object) -> str:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise RowHashError(f"DATE needs a date, not {value!r}")
    return value.isoformat()


def _decimal(sql_type: str, scale: int, value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise RowHashError(f"{sql_type} needs a Decimal or int, not {value!r}")
    exact = Decimal(value)
    if not exact.is_finite():
        raise RowHashError(f"{sql_type} needs a finite value, not {value}")
    fixed = exact.quantize(Decimal(1).scaleb(-scale))
    if fixed != exact:
        raise RowHashError(f"{sql_type}: {value} has more digits than scale {scale}")
    return format(fixed, "f")


def _double(value: object) -> str:
    if not isinstance(value, float):
        raise RowHashError(f"DOUBLE needs a float, not {value!r}")
    return repr(value)


def _boolean(value: object) -> str:
    if not isinstance(value, bool):
        raise RowHashError(f"BOOLEAN needs a bool, not {value!r}")
    return "true" if value else "false"


def _timestamp(value: object) -> str:
    if not isinstance(value, datetime):
        raise RowHashError(f"TIMESTAMP needs a datetime, not {value!r}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise RowHashError(f"TIMESTAMP {value} has no time zone")
    return value.astimezone(UTC).isoformat()


def _cast_rule(sql_type: str) -> Callable[[object], str]:
    """The one cast both sides use for a contract type."""
    kind = sql_type.upper()
    simple: dict[str, Callable[[object], str]] = {
        "STRING": _string,
        "DATE": _date,
        "DOUBLE": _double,
        "BOOLEAN": _boolean,
        "TIMESTAMP": _timestamp,
    }
    if kind in simple:
        return simple[kind]
    if kind in _INT_TYPES:
        return lambda value: _integer(kind, value)
    match = _DECIMAL.fullmatch(kind.replace(" ", ""))
    if match:
        scale = int(match.group(2))
        return lambda value: _decimal(kind, scale, value)
    raise RowHashError(f"no cast rule for type {sql_type}")


def _field(text: str | None) -> bytes:
    """NULL is one byte; a value is a marker, its length and its UTF-8 bytes."""
    if text is None:
        return b"\x00"
    data = text.encode()
    return b"\x01" + len(data).to_bytes(8, "big") + data


def warehouse_table_hash(
    columns: ColumnTypes, rows: Iterable[Sequence[object]]
) -> TableHash:
    """The sorted-row hash of ``rows``, each in the contract's column order.

    Each value is cast by its column's contract type, so a connector's rows and
    a parquet file's rows hash the same when they hold the same data.
    """
    pinned = tuple((name, sql_type) for name, sql_type in columns)
    casts = [_cast_rule(sql_type) for _, sql_type in pinned]
    encoded: list[bytes] = []
    for row in rows:
        if len(row) != len(casts):
            raise RowHashError(f"{len(row)} values for {len(casts)} columns")
        encoded.append(
            b"".join(
                _field(None if value is None else cast(value))
                for cast, value in zip(casts, row, strict=True)
            )
        )
    encoded.sort()
    digest = hashlib.sha256()
    header = json.dumps(pinned, separators=(",", ":")).encode()
    digest.update(len(header).to_bytes(8, "big") + header)
    digest.update(len(encoded).to_bytes(8, "big"))
    for row_bytes in encoded:
        digest.update(len(row_bytes).to_bytes(8, "big") + row_bytes)
    return TableHash(columns=pinned, row_count=len(encoded), digest=digest.hexdigest())


def arrow_table_hash(columns: ColumnTypes, table: pa.Table) -> TableHash:
    """``warehouse_table_hash`` of a parquet table, read by contract column name."""
    missing = [name for name, _ in columns if name not in table.column_names]
    if missing:
        raise RowHashError(f"the table has no column {', '.join(missing)}")
    values = [table.column(name).to_pylist() for name, _ in columns]
    return warehouse_table_hash(columns, list(zip(*values, strict=True)))
