"""The lenient rule: a fact that fails the strict rule may still hold on format alone.

A fact holds leniently when it holds strictly, or when one of these readings matches:

- A numeric text reads its first number after a lead-in with no digit. A lead-in
  that ends in a letter, as in "Q3", reads nothing.
- A rate, a fact with a ``unit``, also holds within half a unit of the last digit the
  answer gives, at most 0.05 percentage points.
- A text in a day, month and year form reads as its ISO date.
- A code from the local DC, SUPPLIER and PLANT tables reads as its name. A member
  also reads without its parentheses, as the text inside them, and without a
  leading code.
- A key member of digits only, such as an NDC, compares on the member's digits.

A set needs every key member and no member that matches none. A list and a single
value match member by member. The local tables come from ``load_aliases``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import pyarrow.parquet as pq

from pharma_eval.scoring.answer_schema import Abs, Fact, KeyValue, Rel
from pharma_eval.scoring.compare import GROUPING, PERCENT, fact_holds, fold
from pharma_eval.warehouse.config import ConfigError

ALIAS_TABLES = (
    ("DC", "DC_ID", "DC_NM"),
    ("SUPPLIER", "SUPPLIER_ID", "SUPPLIER_NM"),
    ("PLANT", "PLANT_ID", "PLANT_NM"),
)
DATE_FORMATS = ("%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y")
FIRST_NUMBER = re.compile(r"(\D*?)([-+]?(?:\d+(?:\.(\d+))?|\.(\d+)))\s*(%?)")
PARENS = re.compile(r"\(([^()]*)\)")
WIDEST_POINTS = 0.05
EPSILON = 1e-9


@dataclass(frozen=True)
class Aliases:
    """Each folded code and its folded name."""

    names: Mapping[str, str]

    @classmethod
    def of(cls, names: Mapping[str, str]) -> Aliases:
        return cls({_fold(code): _fold(name) for code, name in names.items()})

    def name(self, text: str) -> str | None:
        """The name for a code, or None when the text is no known code."""
        return self.names.get(_fold(text))


def load_aliases(data_dir: Path) -> Aliases:
    """The codes and names in data_dir/fabric/dbo. A missing table raises."""
    names: dict[str, str] = {}
    for table, code, name in ALIAS_TABLES:
        path = data_dir / "fabric" / "dbo" / f"{table}.parquet"
        if not path.is_file():
            raise ConfigError(f"alias table {path} is missing")
        rows = pq.read_table(path, columns=[code, name]).to_pylist()
        names |= {str(row[code]): str(row[name]) for row in rows}
    return Aliases.of(names)


def _fold(text: str) -> str:
    return fold(text).strip().casefold()


def _rate_number(fact: Fact, value: KeyValue) -> tuple[float, float] | None:
    """The first number in a value and how far it may sit from the key."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    text = GROUPING.sub("", fold(str(value)).strip())
    if not (found := FIRST_NUMBER.match(text)) or found[1][-1:].isalpha():
        return None
    scale = (PERCENT.get(fact.unit or "") if found[5] else 1.0) or 0.0
    if not scale:
        return None
    if fact.unit is None:
        return float(found[2]) * scale, 0.0
    decimals = len(found[3] or found[4] or "")
    widest = WIDEST_POINTS * PERCENT[fact.unit]
    return float(found[2]) * scale, min(0.5 * 10**-decimals * scale, widest)


def _number_holds(fact: Fact, key: KeyValue, value: KeyValue) -> bool:
    tolerance = fact.tolerance
    if not isinstance(key, int | float) or not isinstance(tolerance, Abs | Rel):
        return False
    if (read := _rate_number(fact, value)) is None:
        return False
    number, stated = read
    limit = tolerance.abs if isinstance(tolerance, Abs) else tolerance.rel * key
    return abs(number - key) <= max(abs(limit), stated) + EPSILON


def _date(text: str) -> str | None:
    for form in DATE_FORMATS:
        try:
            return datetime.strptime(text, form).replace(tzinfo=UTC).date().isoformat()
        except ValueError:
            continue
    return None


def _readings(item: object, aliases: Aliases) -> set[str | float]:
    """Every reading of one answer member."""
    if isinstance(item, int | float) and not isinstance(item, bool):
        return {float(item)}
    if isinstance(item, date):
        return {item.isoformat()}
    text = _fold(str(item))
    outer = " ".join(PARENS.sub(" ", text).split())
    texts = {text, outer, *(_fold(inner) for inner in PARENS.findall(text))}
    for whole in (text, outer):
        head, _, rest = whole.partition(" ")
        if rest and aliases.name(head):
            texts.add(rest.strip())
    texts |= {found for t in texts if (found := _date(t))}
    texts |= {name for t in texts if (name := aliases.name(t))}
    return set(texts)


def _key_reading(item: object, aliases: Aliases) -> str | float:
    if isinstance(item, int | float) and not isinstance(item, bool):
        return float(item)
    text = item.isoformat() if isinstance(item, date) else _fold(str(item))
    return aliases.name(text) or text


def _member_holds(key: str | float, item: object, aliases: Aliases) -> bool:
    readings = _readings(item, aliases)
    if key in readings:
        return True
    if isinstance(key, str) and key.isdigit():
        return any(re.sub(r"\D", "", str(r)) == key for r in readings)
    return False


def _items(value: KeyValue) -> list[object]:
    return list(value) if isinstance(value, list) else [value]


def _matches(fact: Fact, key: KeyValue, value: KeyValue, aliases: Aliases) -> bool:
    if isinstance(fact.tolerance, Abs | Rel):
        return _number_holds(fact, key, value)
    keys = [_key_reading(k, aliases) for k in _items(key)]
    items = _items(value)
    if fact.type != "set":
        pairs = zip(keys, items, strict=False)
        same = len(keys) == len(items)
        return same and all(_member_holds(k, i, aliases) for k, i in pairs)
    found = [
        next((k for k in keys if _member_holds(k, i, aliases)), None) for i in items
    ]
    return None not in found and set(found) == set(keys)


def lenient_holds(fact: Fact, value: KeyValue | None, aliases: Aliases) -> bool:
    """Whether a value holds strictly, or under the lenient readings above."""
    if fact_holds(fact, value):
        return True
    keys = [key for key in (fact.key, fact.also) if key is not None]
    return value is not None and any(_matches(fact, k, value, aliases) for k in keys)
