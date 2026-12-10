"""Array cells reach the model as JSON lists [seq array-harness ruling].

databricks-sql-connector turns each ARRAY cell into a numpy array, and
``to_json`` used to print that as its repr string. ``fetch_limited`` now passes
every cell through ``plain_value``, which turns numpy types into plain Python and
leaves every other value exactly as it is.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import numpy as np

from pharma_eval.agent.loop import to_json
from pharma_eval.agent.sql_backends import fetch_limited, plain_value


def test_an_array_becomes_a_json_list() -> None:
    cell = np.array(["x", "y"], dtype=object)
    assert to_json(plain_value(cell)) == '["x", "y"]'
    assert to_json(cell) != '["x", "y"]'


def test_a_nested_array_in_a_struct_becomes_a_nested_list() -> None:
    inner = np.array([np.array([1, 2]), np.array([3])], dtype=object)
    cell = {"ids": inner, "parts": [{"tags": np.array(["a"])}], "pair": ("p", inner)}
    assert json.loads(to_json(plain_value(cell))) == {
        "ids": [[1, 2], [3]],
        "parts": [{"tags": ["a"]}],
        "pair": ["p", [[1, 2], [3]]],
    }


def test_numpy_numbers_become_python_numbers() -> None:
    whole, real = plain_value(np.int64(7)), plain_value(np.float64(0.5))
    assert (type(whole), whole) == (int, 7)
    assert (type(real), real) == (float, 0.5)


SCALARS: list[Any] = [
    "text",
    7,
    0.25,
    Decimal("1.10"),
    date(2026, 1, 2),
    datetime(2026, 1, 2, 3, 4, tzinfo=UTC),
    None,
    True,
]


def test_scalar_cells_are_left_exactly_as_they_are() -> None:
    plain = [plain_value(cell) for cell in SCALARS]
    assert all(a is b for a, b in zip(plain, SCALARS, strict=True))
    assert to_json([SCALARS]) == to_json([plain])


@dataclass
class Cursor:
    row: tuple[object, ...]
    description: tuple[tuple[str], ...] = (("a",), ("b",))

    def execute(self, *args: object) -> None:
        return None

    def fetchmany(self, size: int) -> list[tuple[object, ...]]:
        return [self.row]

    def close(self) -> None:
        return None


def test_fetch_limited_makes_every_cell_plain() -> None:
    result = fetch_limited(Cursor((np.array(["x"]), np.int32(3))), "SELECT 1", 5)
    assert result.rows == [[["x"], 3]]
    assert type(result.rows[0][1]) is int
