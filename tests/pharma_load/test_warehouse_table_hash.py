"""A warehouse table and its parquet file hash the same when they hold the same rows.

Acceptance rules for ``warehouse_table_hash`` and ``arrow_table_hash``:

- The hash covers the contract's column names and types, the row count and
  every row. The column order is the contract's, never the parquet schema's or
  the cursor's.
- Row order does not matter: rows are sorted on their encoded bytes.
- One cast rule serves both sides. It is chosen by the contract type and
  accepts only the Python types a connector or pyarrow returns for it:
  STRING is str, INT and BIGINT are int, DATE is a date, DECIMAL(p,s) is
  written at scale s, DOUBLE is written with repr, BOOLEAN is true or false,
  and TIMESTAMP is ISO in UTC. Any other value or type raises.
- NULL differs from the empty string, and the encoding is unambiguous:
  ("a,b", "c") and ("a", "b,c") hash differently.
- Each of the four Q1 tables hashes the same from parquet as from the rows a
  connector returns for it: dates, integers and product codes with leading
  zeros.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pytest

from pharma_eval.q1_slice import SLICE_TABLES
from pharma_load.content_hash import (
    RowHashError,
    TableHash,
    arrow_table_hash,
    warehouse_table_hash,
)

ALL_TYPES = (
    ("code", "STRING"),
    ("week", "DATE"),
    ("qty", "INT"),
    ("big", "BIGINT"),
    ("amount", "DECIMAL(18,6)"),
    ("share", "DOUBLE"),
    ("flag", "BOOLEAN"),
    ("seen", "TIMESTAMP"),
)
SEEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
ROWS: list[tuple[object, ...]] = [
    ("00002", date(2026, 1, 3), 7, 9_000_000_000, Decimal("1.5"), 0.1, True, SEEN),
    ("0", date(2026, 1, 10), 0, 0, Decimal("0"), 2.5, False, SEEN),
    (None, None, None, None, None, None, None, None),
]
ARROW_TYPES = {
    "STRING": pa.string(),
    "DATE": pa.date32(),
    "INT": pa.int32(),
    "BIGINT": pa.int64(),
    "DECIMAL(18,6)": pa.decimal128(18, 6),
    "DOUBLE": pa.float64(),
    "BOOLEAN": pa.bool_(),
    "TIMESTAMP": pa.timestamp("us", tz="UTC"),
}


def arrow(
    columns: Sequence[tuple[str, str]], rows: Sequence[Sequence[object]]
) -> pa.Table:
    return pa.table(
        {
            name: pa.array([row[i] for row in rows], type=ARROW_TYPES[sql_type])
            for i, (name, sql_type) in enumerate(columns)
        }
    )


def digest(
    rows: Sequence[Sequence[object]],
    columns: Sequence[tuple[str, str]] = ALL_TYPES,
) -> str:
    return warehouse_table_hash(columns, rows).digest


def test_the_result_carries_the_columns_and_the_row_count() -> None:
    result = warehouse_table_hash(ALL_TYPES, ROWS)
    assert result == TableHash(columns=ALL_TYPES, row_count=3, digest=result.digest)
    assert len(result.digest) == 64


def test_parquet_and_cursor_rows_in_another_order_hash_the_same() -> None:
    table = arrow(ALL_TYPES, ROWS)
    cursor_rows = [
        ("0", date(2026, 1, 10), 0, 0, Decimal("0.000000"), 2.5, False, SEEN),
        (None, None, None, None, None, None, None, None),
        (
            "00002",
            date(2026, 1, 3),
            7,
            9_000_000_000,
            Decimal("1.500000"),
            0.1,
            True,
            SEEN.astimezone(timezone(timedelta(hours=-7))),
        ),
    ]
    assert arrow_table_hash(ALL_TYPES, table) == warehouse_table_hash(
        ALL_TYPES, cursor_rows
    )


def test_the_parquet_column_order_does_not_matter() -> None:
    table = arrow(ALL_TYPES, ROWS)
    reordered = table.select(list(reversed(table.column_names)))
    assert arrow_table_hash(ALL_TYPES, reordered) == arrow_table_hash(ALL_TYPES, table)


def test_an_integral_decimal_from_a_connector_counts_as_an_int() -> None:
    columns = (("qty", "INT"),)
    assert digest([(Decimal(7),)], columns) == digest([(7,)], columns)


@pytest.mark.parametrize(
    ("row", "column"),
    [
        (("00003",), 0),
        ((date(2026, 1, 4),), 1),
        ((8,), 2),
        ((9_000_000_001,), 3),
        ((Decimal("1.500001"),), 4),
        ((0.10000000000000002,), 5),
        ((False,), 6),
        ((SEEN + timedelta(microseconds=1),), 7),
    ],
)
def test_one_changed_cell_changes_the_hash(row: tuple[object], column: int) -> None:
    changed = list(ROWS)
    changed[0] = ROWS[0][:column] + row + ROWS[0][column + 1 :]
    assert digest(changed) != digest(ROWS)


def test_null_differs_from_the_empty_string() -> None:
    columns = (("code", "STRING"),)
    assert digest([(None,)], columns) != digest([("",)], columns)


def test_the_field_encoding_is_unambiguous() -> None:
    columns = (("a", "STRING"), ("b", "STRING"))
    assert digest([("a,b", "c")], columns) != digest([("a", "b,c")], columns)
    assert digest([("a", "")], columns) != digest([("", "a")], columns)


def test_strings_are_not_trimmed() -> None:
    columns = (("code", "STRING"),)
    assert digest([("00002 ",)], columns) != digest([("00002",)], columns)


def test_a_decimal_scale_change_in_the_contract_changes_the_hash() -> None:
    six = (("amount", "DECIMAL(18,6)"),)
    two = (("amount", "DECIMAL(18,2)"),)
    assert digest([(Decimal("1.5"),)], six) != digest([(Decimal("1.5"),)], two)


def test_a_renamed_or_retyped_column_changes_the_hash() -> None:
    assert digest([(1,)], (("a", "INT"),)) != digest([(1,)], (("b", "INT"),))
    assert digest([(1,)], (("a", "INT"),)) != digest([(1,)], (("a", "BIGINT"),))


def test_the_row_count_counts_duplicates() -> None:
    columns = (("code", "STRING"),)
    once = warehouse_table_hash(columns, [("x",)])
    twice = warehouse_table_hash(columns, [("x",), ("x",)])
    assert (once.row_count, twice.row_count) == (1, 2)
    assert once.digest != twice.digest


@pytest.mark.parametrize(
    ("sql_type", "value", "message"),
    [
        ("STRING", 5, "STRING"),
        ("INT", "5", "INT"),
        ("INT", True, "INT"),
        ("INT", 5.0, "INT"),
        ("INT", Decimal("5.5"), "INT"),
        ("DATE", datetime(2026, 1, 3, tzinfo=UTC), "DATE"),
        ("DATE", "2026-01-03", "DATE"),
        ("DECIMAL(18,6)", 1.5, "DECIMAL"),
        ("DECIMAL(18,6)", Decimal("1.0000001"), "scale 6"),
        ("DECIMAL(18,6)", Decimal("NaN"), "finite"),
        ("INT", Decimal("Infinity"), "INT"),
        ("DOUBLE", Decimal("1.5"), "DOUBLE"),
        ("BOOLEAN", 1, "BOOLEAN"),
        ("TIMESTAMP", datetime(2026, 1, 3), "time zone"),  # noqa: DTZ001
        ("TIMESTAMP", date(2026, 1, 3), "TIMESTAMP"),
        ("VARIANT", "x", "no cast rule"),
    ],
)
def test_a_value_its_type_does_not_allow_raises(
    sql_type: str, value: object, message: str
) -> None:
    with pytest.raises(RowHashError, match=message):
        warehouse_table_hash((("c", sql_type),), [(value,)])


def test_a_row_of_the_wrong_width_raises() -> None:
    with pytest.raises(RowHashError, match="2 values for 1 columns"):
        warehouse_table_hash((("c", "STRING"),), [("a", "b")])


def test_a_parquet_file_without_a_contract_column_raises() -> None:
    table = arrow((("code", "STRING"),), [("x",)])
    with pytest.raises(RowHashError, match="qty"):
        arrow_table_hash((("code", "STRING"), ("qty", "INT")), table)


def _contract_columns(fq_name: str) -> tuple[tuple[str, str], ...]:
    contract = json.loads(Path("contracts/tables.json").read_text())
    tables = contract["tables"] if isinstance(contract, dict) else contract
    (table,) = [t for t in tables if t["fq_name"] == fq_name]
    return tuple((c["name"], c["type"]) for c in table["columns"])


def _sample(sql_type: str, i: int) -> object:
    if sql_type == "STRING":
        return f"{i:011d}"
    if sql_type == "DATE":
        return date(2026, 1, 3) + timedelta(days=7 * i)
    return i * 3


@pytest.mark.parametrize("fq_name", SLICE_TABLES)
def test_each_q1_table_hashes_the_same_from_parquet_and_a_connector(
    fq_name: str,
) -> None:
    columns = _contract_columns(fq_name)
    assert {t for _, t in columns} <= {"STRING", "DATE", "INT"}
    rows = [tuple(_sample(t, i) for _, t in columns) for i in range(5)]
    rows.append(tuple(None for _ in columns))
    table = arrow(columns, rows)
    # A connector returns dates, ints and leading-zero strings, in any order.
    cursor = list(reversed(rows))
    assert any(isinstance(v, str) and v.startswith("0") for row in cursor for v in row)
    assert arrow_table_hash(columns, table) == warehouse_table_hash(columns, cursor)
