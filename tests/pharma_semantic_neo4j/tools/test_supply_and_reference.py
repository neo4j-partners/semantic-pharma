"""Arm N reference sets: imported sets from the graph in D's envelope
[contract 3.9]. tests/pharma_semantic_shared/test_reference_sql.py checks the
warehouse sets against D."""

from __future__ import annotations

from typing import Any

from pharma_semantic.neo4j.tools import (
    NeoTools,
)
from pharma_semantic.shared.reference_sql import row_json, unknown_set_error
from pharma_semantic.shared.tool_contract import ROW_LIMIT, Platform
from pharma_settings.resources import DEFAULT_NAMES

from ..conftest import FakeGraph
from .conftest import (
    ok,
)

SUBSTITUTE = {"brand": "LACRIVIA", "substitute": "CYCLOSPORINE OS", "condition": "c"}
COLUMNS = ["set_name", "key_value", "row_json"]


def _row(*key: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"keyValues": list(key), "data": row_json(data or {"k": list(key)})}


def test_get_reference_by_set_kind() -> None:
    graph = FakeGraph({"reference_imported": [_row("LACRIVIA", data=SUBSTITUTE)]})
    out = NeoTools(graph).get_reference({"set_name": "approved_substitutes"})
    assert ok(out) == {
        "function": "get_reference",
        "columns": COLUMNS,
        "rows": [
            {
                "set_name": "approved_substitutes",
                "key_value": "LACRIVIA",
                "row_json": row_json(SUBSTITUTE),
            }
        ],
        "row_count": 1,
        "truncated": False,
    }
    assert out.meta.rows_returned == 1
    assert DEFAULT_NAMES.semantic_catalog not in str(out.to_dict())
    assert graph.called("reference_imported") == [{"setName": "approved_substitutes"}]

    # A warehouse set runs on the warehouse as the run's principal.
    out = NeoTools(graph).get_reference({"set_name": "channels"})
    assert out.meta.platform is Platform.DATABRICKS
    assert out.error == "get_reference: a warehouse set runs as the run's principal"
    out = NeoTools(graph).get_reference({"set_name": "nope"})
    assert out.error == unknown_set_error("nope")
    assert len(graph.calls) == 1


def test_get_reference_truncates_after_the_order() -> None:
    """Rule 4 [seq S1]: D's order by key value and row_json, then the cut."""
    rows = [_row(f"K{i:03}") for i in reversed(range(ROW_LIMIT + 1))]
    out = NeoTools(FakeGraph({"reference_imported": rows})).get_reference(
        {"set_name": "lead_times", "key": ""}
    )
    result = ok(out)
    keys = [r["key_value"] for r in result["rows"]]
    assert keys == [f"K{i:03}" for i in range(ROW_LIMIT)]
    assert (result["row_count"], result["truncated"]) == (ROW_LIMIT, True)
    assert out.meta.rows_returned == ROW_LIMIT
    assert out.to_dict()["meta"]["truncated"] is True

    graph = FakeGraph({"reference_imported": rows[:-1]})
    out = NeoTools(graph).get_reference({"set_name": "lead_times"})
    assert ok(out)["truncated"] is False
    assert out.meta.truncated is False


def test_get_reference_filters_the_key_before_the_cut() -> None:
    """Rule 23, mutant N4: of ROW_LIMIT + 1 rows the key matches only the one
    that sorts last. D filters first, so it returns that row, uncut."""
    rows = [_row(f"K{i:03}") for i in range(ROW_LIMIT)] + [_row("ZZZ")]
    out = NeoTools(FakeGraph({"reference_imported": rows})).get_reference(
        {"set_name": "lead_times", "key": "zzz"}
    )
    result = ok(out)
    assert [r["key_value"] for r in result["rows"]] == ["ZZZ"]
    assert (result["row_count"], result["truncated"]) == (1, False)


def test_get_reference_orders_by_key_then_row_json() -> None:
    """Rule 23, mutant N10: D orders by key value before row_json, and row_json
    only breaks a tie within one key."""
    rows = [
        _row("C", data={"b": 2}),
        _row("B", data={"a": 1}),
        _row("C", data={"b": 1}),
        _row("A", data={"z": 1}),
    ]
    out = NeoTools(FakeGraph({"reference_imported": rows})).get_reference(
        {"set_name": "lead_times"}
    )
    assert [(r["key_value"], r["row_json"]) for r in ok(out)["rows"]] == [
        ("A", row_json({"z": 1})),
        ("B", row_json({"a": 1})),
        ("C", row_json({"b": 1})),
        ("C", row_json({"b": 2})),
    ]


def test_get_reference_keys_match_the_joined_key_without_case() -> None:
    """D matches ``LOWER(key_value) = LOWER(key)`` on the parts joined by ``|``."""
    rows = [_row("MAT-1", "DC-1"), _row("LACRIVIA"), _row("MAT-1")]
    tools = NeoTools(FakeGraph({"reference_imported": rows}))
    for key, found in [
        ("lacrivia", ["LACRIVIA"]),
        ("mat-1|dc-1", ["MAT-1|DC-1"]),
        ("mat-1", ["MAT-1"]),
        ("dc-1", []),
    ]:
        out = tools.get_reference({"set_name": "lead_times", "key": key})
        assert [r["key_value"] for r in ok(out)["rows"]] == found, key
