"""certified-tiebreak rules 1 to 4 [seq M1 to M3, S1]: on the DuckDB stand-in,
the certified queries pick the same row whatever order tied rows load in."""

from __future__ import annotations

from datetime import date
from typing import Any

import duckdb
import pytest

from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.tool_contract import ROW_LIMIT, TIMEOUT_S

from .sides import StoreRunner

TEXT = {q.name: q.text for q in load_certified()}
SMALLEST = ["RM-A", "IN-X", "FG-1"]
"""Three paths reach FG-1 at depth 2. This one is the smallest."""
SHORTEST = ["RM-A", "IN-Z", "FG-2"]
"""FG-2's depth-2 path sorts after its depth-3 path RM-A, IN-P, IN-Q, FG-2."""
ENDED = [2023, 2025, 2021, 2024, 2022]
"""Years old IN-X to FG-OLD edges ended. Only ended orders their rows."""
TABLES: dict[str, list[tuple[object, ...]]] = {
    "supply_demo.dbo.material": [
        ("RM-A", "ROH", "a"), ("RM-B", "ROH", "b"), ("IN-X", "HALB", "x"),
        ("IN-Y", "HALB", "y"), ("FG-1", "FG", "f"), ("IN-P", "HALB", "p"),
        ("IN-Q", "HALB", "q"), ("IN-Z", "HALB", "z"), ("FG-2", "FG", "g"),
    ],
    "supply_demo.dbo.bom": [
        ("RM-A", "IN-X", date(2020, 1, 1), None),
        ("RM-A", "IN-Y", date(2020, 1, 1), None),
        ("RM-B", "IN-X", date(2020, 1, 1), None),
        ("IN-X", "FG-1", date(2020, 1, 1), None),
        ("IN-Y", "FG-1", date(2020, 1, 1), None),
        *[("IN-X", "FG-OLD", date(2020, 1, 1), date(y, 1, 1)) for y in ENDED],
        ("RM-A", "IN-P", date(2020, 1, 1), None),
        ("IN-P", "IN-Q", date(2020, 1, 1), None),
        ("IN-Q", "FG-2", date(2020, 1, 1), None),
        ("RM-A", "IN-Z", date(2020, 1, 1), None),
        ("IN-Z", "FG-2", date(2020, 1, 1), None),
    ],
    "supply_demo.dbo.supplier_material": [
        ("SUP-1", "RM-A", "Y"), ("SUP-1", "RM-B", "Y"), ("SUP-1", "RM-A", "N"),
    ],
    "supply_demo.dbo.material_ndc_xref": [
        ("FG-1", "12-9"), ("FG-1", "1-29"), ("FG-1", "123-1"),
    ],
    "pharma_demo.core.product": [],
}  # fmt: skip
"""Tied rows for every pick and every order column: old FG-OLD edges, NDCs
where ndc11 and ndc_dashed sort apart and two share an ndc11, and RM-A listed
twice for SUP-1 with different qualified flags."""
COLUMNS = {
    "supply_demo.dbo.material": "material_id VARCHAR, material_typ VARCHAR, "
    "material_desc VARCHAR",
    "supply_demo.dbo.bom": "child_material_id VARCHAR, parent_material_id VARCHAR, "
    "eff_from DATE, eff_to DATE",
    "supply_demo.dbo.supplier_material": "supplier_id VARCHAR, material_id VARCHAR, "
    "qualified_flg VARCHAR",
    "supply_demo.dbo.material_ndc_xref": "material_id VARCHAR, ndc VARCHAR",
    "pharma_demo.core.product": "prod_ndc11 VARCHAR, brand_nm VARCHAR",
}


def _run(name: str, parameters: dict[str, Any], reverse: bool) -> list[dict[str, Any]]:
    """The certified text on a fresh store, its rows loaded forward or reversed."""
    store = duckdb.connect()
    for db, schema in [("supply_demo", "dbo"), ("pharma_demo", "core")]:
        store.execute(f"ATTACH ':memory:' AS {db}")
        store.execute(f"CREATE SCHEMA {db}.{schema}")
    for table, rows in TABLES.items():
        store.execute(f"CREATE TABLE {table} ({COLUMNS[table]})")
        for row in reversed(rows) if reverse else rows:
            marks = ", ".join("?" * len(row))
            store.execute(f"INSERT INTO {table} VALUES ({marks})", row)  # noqa: S608 - fixed names.
    out = StoreRunner(store).execute(
        TEXT[name], None, ROW_LIMIT, TIMEOUT_S, parameters=parameters
    )
    return [dict(zip(out.columns, row, strict=True)) for row in out.rows]


def test_trace_supply_exposure_is_the_same_in_both_load_orders() -> None:
    """Rules 1 to 4: the smallest tied path, via_material from that path, and a
    total row order, whichever order the rows load in."""
    args = {"supplier_id": "SUP-1", "material_id": None}
    forward, reverse = (_run("trace_supply_exposure", args, r) for r in (False, True))
    assert forward == reverse
    goods = [r for r in forward if r["row_type"] == "finished_good"]
    assert [r["example_path"] for r in goods] == [SMALLEST] * 3 + [SHORTEST]
    assert all(len(r["example_path"]) == r["depth"] + 1 for r in goods)
    assert all(r["via_material"] == r["example_path"][0] for r in goods)
    ndcs = [(r["ndc11"], r["ndc_dashed"]) for r in goods]
    assert ndcs == [("1231", "123-1"), ("129", "1-29"), ("129", "12-9"), (None, None)]
    starts = [r for r in forward if r["row_type"] == "starting_material"]
    pairs = [(r["material"], r["qualified"]) for r in starts]
    assert pairs == [("RM-A", "N"), ("RM-A", "Y"), ("RM-B", "Y")]
    ended = [r["ended"] for r in forward if r["row_type"] == "expired_edge"]
    assert ended == [date(y, 1, 1) for y in sorted(ENDED)]


@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reverse"])
@pytest.mark.parametrize("path", [SMALLEST, SHORTEST], ids=["FG-1", "FG-2"])
def test_shortest_bom_path_is_the_smallest_tied_path(
    path: list[str], reverse: bool
) -> None:
    """Rules 1 and 4: depth first, then the path itself, on both load orders."""
    args = {"material_id": "RM-A", "finished_good": path[-1]}
    rows = _run("shortest_bom_path", args, reverse)
    assert [r["material"] for r in rows] == path
    assert [r["step"] for r in rows] == list(range(len(path)))
