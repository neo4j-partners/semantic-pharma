"""The lenient rule: a fact that fails the strict rule may still hold on format alone.

Acceptance rules:
- A rate holds within half a unit of the answer's last stated digit, never wider
  than 0.05 percentage points: 81.4% holds for 0.8142, and 81% does not.
- A numeric text reads its first number after a lead-in with no digit. A number
  glued to letters, as in "Q3", leaves the fact unparsed.
- A date key takes an ISO date or a day, month and year in words.
- A code and its name from the local DC, SUPPLIER and PLANT tables match each other.
  An ID in parentheses, a trailing note in parentheses or a leading ID is dropped.
- A key of digits only, such as an NDC, compares on digits only.
- A set still needs every member and no extra one, and a ranked list its order.
- Whatever the strict rule passes, the lenient rule passes too.
"""

from __future__ import annotations

from datetime import date
from functools import partial
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pharma_eval.scoring.answer_schema import AnswerSchema, Fact, KeyValue
from pharma_eval.scoring.compare import fact_holds, score_run
from pharma_eval.scoring.lenient import Aliases, lenient_holds, load_aliases
from pharma_eval.warehouse.config import ConfigError

ALIASES = Aliases.of(
    {
        "DC-EAST": "East Distribution Center",
        "S-201": "Meridian Emulsion Sciences",
        "S-104": "Delmar Specialty Chemicals",
    }
)


def _fact(kind: str, key: object, tol: object = "exact", **more: object) -> Fact:
    data = {"name": "f", "type": kind, "tolerance": tol, "key": key}
    data |= {"weight": "main", "key_source": "sql", "prompt": "Quote it."}
    return Fact.model_validate(data | more)


def _holds(fact: Fact, value: KeyValue | None) -> bool:
    return lenient_holds(fact, value, ALIASES)


RATE = _fact("value", 0.8142, {"abs": 0.0001}, unit="fraction")


@pytest.mark.parametrize(
    ("value", "held"),
    [
        ("81.4%", True),
        ("81.42%", True),
        (0.814, True),
        ("0.814", True),
        ("81%", False),
        ("82.4%", False),
        ("81.3%", False),
    ],
)
def test_a_rate_holds_at_the_precision_the_answer_gives(value: str, held: bool) -> None:
    assert _holds(RATE, value) is held


def test_a_rate_on_the_rounding_edge_holds_either_way() -> None:
    edge = _fact("value", 0.2175, {"abs": 0.0001}, unit="fraction")
    assert _holds(edge, "21.7%") and _holds(edge, "21.8%")
    assert not _holds(edge, "21.6%")


def test_a_count_keeps_its_own_tolerance() -> None:
    count = _fact("value", 1181, {"abs": 0})
    assert _holds(count, "1,181 TRx for fiscal quarter 2026Q3")
    assert _holds(count, "about 1,181")
    assert not _holds(count, "1,180")
    assert not _holds(count, "Q3: 1,181")


def test_a_direction_word_is_not_read_as_a_sign() -> None:
    assert not _holds(_fact("value", -3301, {"abs": 0}), "3,301 lower")


@pytest.mark.parametrize(
    "value", ["2026-10-07", "7 Oct 2026", "7 October 2026", "October 7, 2026"]
)
def test_a_date_reads_in_words(value: str) -> None:
    assert _holds(_fact("value", date(2026, 10, 7)), value)


def test_a_date_in_numbers_only_stays_unread() -> None:
    assert not _holds(_fact("value", date(2026, 10, 7)), "10/07/2026")


@pytest.mark.parametrize(
    "value",
    [
        "DC-EAST",
        "DC\N{NON-BREAKING HYPHEN}EAST",
        "East Distribution Center (DC-EAST)",
        "dc-east",
    ],
)
def test_a_code_matches_its_name(value: str) -> None:
    assert _holds(_fact("value", "East Distribution Center"), value)
    assert _holds(_fact("value", "DC-EAST"), "East Distribution Center")


def test_an_unknown_code_does_not_match() -> None:
    assert not _holds(_fact("value", "East Distribution Center"), "DC-WEST")


def test_a_set_drops_ids_and_notes_but_keeps_its_members() -> None:
    key = ["Meridian Emulsion Sciences", "Delmar Specialty Chemicals"]
    fact = _fact("set", key)
    assert _holds(fact, ["S-201 Meridian Emulsion Sciences (US)", "S-104"])
    assert _holds(fact, ["Delmar Specialty Chemicals (S-104)", "S-201"])
    assert not _holds(fact, ["S-201"])
    assert not _holds(fact, [*key, "Cascade Pharma Solutions"])


def test_a_digits_only_key_compares_digits() -> None:
    fact = _fact("set", ["99101010105", "99101010110"])
    assert _holds(fact, ["99101-0101-05", "99101-0101-10"])
    assert not _holds(fact, ["FG-1001", "FG-1002"])


def test_a_ranked_list_keeps_its_order() -> None:
    fact = _fact(
        "ranked_list", ["East Distribution Center", "Delmar Specialty Chemicals"]
    )
    assert _holds(fact, ["DC-EAST", "S-104"])
    assert not _holds(fact, ["S-104", "DC-EAST"])


@pytest.mark.parametrize(
    ("fact", "value"),
    [
        (RATE, "81.42%"),
        (_fact("value", "Plant A"), " plant a "),
        (_fact("set", [1, 2]), [2.0, 1]),
        (_fact("boolean", True, key_source="policy"), True),
    ],
)
def test_the_lenient_rule_passes_whatever_strict_passes(
    fact: Fact, value: KeyValue
) -> None:
    assert fact_holds(fact, value) and _holds(fact, value)


def test_score_run_takes_the_lenient_rule() -> None:
    schema = AnswerSchema(answer_schema=(RATE,), forbidden_tables=())
    assert score_run(schema, {"f": "81.4%"}, []).strict == 0
    lenient = partial(lenient_holds, aliases=ALIASES)
    assert score_run(schema, {"f": "81.4%"}, [], holds=lenient).strict == 1


def _table(path: Path, rows: dict[str, list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(rows), path)


def test_load_aliases_reads_codes_and_names(tmp_path: Path) -> None:
    dbo = tmp_path / "fabric/dbo"
    _table(dbo / "DC.parquet", {"DC_ID": ["DC-EAST"], "DC_NM": ["East DC"]})
    _table(dbo / "SUPPLIER.parquet", {"SUPPLIER_ID": ["S-1"], "SUPPLIER_NM": ["Acme"]})
    _table(dbo / "PLANT.parquet", {"PLANT_ID": ["PL-1"], "PLANT_NM": ["Mill"]})
    aliases = load_aliases(tmp_path)
    assert aliases == Aliases.of({"DC-EAST": "East DC", "S-1": "Acme", "PL-1": "Mill"})


def test_load_aliases_raises_on_a_missing_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"DC\.parquet"):
        load_aliases(tmp_path)
