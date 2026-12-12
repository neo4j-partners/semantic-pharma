"""The graph mapping of a metric or a trace, hand-written beside its native SQL.

Arm N's graph holds these facts in place of SQL [snowflake.md step 10.1], so no
parser reads the SQL. A table is ``DATABASE.SCHEMA.TABLE`` and a column reference
adds ``.COLUMN``. Every column a mapping refers to is listed in its ``tables``.
A mapping states facts only: no SQL and no advice on how to answer.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal, Self

from pydantic import model_validator

from .knowledge_input import Input, Strs

MAPPING_KEY = "graph_mapping"
"""The knowledge key that holds a mapping. Arm K never sees it."""


class Condition(Input):
    """A rule on the values of one column."""

    column: str
    operator: Literal["equals", "in", "latest", "within_days"]
    values: Strs = ()
    """The values matched, or the number of days of a ``within_days`` window."""
    to: str = ""
    """The last date of a ``within_days`` window."""

    @model_validator(mode="after")
    def _values_suit_the_operator(self) -> Self:
        count = len(self.values)
        fits = {
            "equals": count == 1,
            "in": count >= 1,
            "latest": count == 0,
            "within_days": count == 1 and self.values[0].isdigit() and bool(self.to),
        }[self.operator]
        if not fits or (self.to and self.operator != "within_days"):
            raise ValueError(f"operator {self.operator} does not take these values")
        return self


class ColumnJoin(Input):
    """Two columns that match, read from ``from_column`` to ``to_column``."""

    from_column: str
    to_column: str
    when: Condition | None = None
    """The rows the match holds for, or None for every row."""
    note: str = ""
    """A fact about the two columns, such as how their values differ."""


class Dimension(Input):
    """The column behind a dimension, and the period taken from it."""

    column: str
    period: Literal["month", "quarter"] | None = None
    """The calendar period of the column's date, or None for the value as it is."""


class EffectiveDates(Input):
    """A row counts when it starts on or before ``at`` and has not ended before it.

    An empty end is a row that has not ended.
    """

    start_column: str
    end_column: str
    at: str
    """A date, or the column that holds it."""


class _Mapping(Input):
    meaning: str
    tables: dict[str, Strs]
    """The source tables, each with the columns read from it."""
    joins: tuple[ColumnJoin, ...] = ()
    filters: tuple[Condition, ...] = ()
    """The rows that count."""

    def column_refs(self) -> Iterator[str]:
        """Every column reference outside ``tables``."""
        conditions = [*self.filters, *(j.when for j in self.joins if j.when)]
        yield from (c.column for c in conditions)
        for join in self.joins:
            yield from (join.from_column, join.to_column)

    @model_validator(mode="after")
    def _columns_are_listed(self) -> Self:
        listed = {f"{t}.{c}" for t, columns in self.tables.items() for c in columns}
        if unlisted := sorted(set(self.column_refs()) - listed):
            raise ValueError(f"{unlisted[0]} is not listed in tables")
        return self


def _date_columns(rule: EffectiveDates) -> Iterator[str]:
    yield from (rule.start_column, rule.end_column)
    if rule.at.count(".") == 3:
        yield rule.at


class MetricMapping(_Mapping):
    grain: str
    """What one row is that the metric is computed over."""
    current_rows: tuple[EffectiveDates, ...] = ()
    dimensions: dict[str, Dimension]
    """Each dimension of the metric spec, by dimension name."""

    def column_refs(self) -> Iterator[str]:
        yield from super().column_refs()
        for rule in self.current_rows:
            yield from _date_columns(rule)
        yield from (d.column for d in self.dimensions.values())


class TraceMapping(_Mapping):
    edge: ColumnJoin
    """One step of the walk, from the node it is on to the next node."""
    current_rows: EffectiveDates
    """Which edge rows exist."""
    depth_limit: int
    stop: Condition
    """A node that meets this is an end of the walk."""

    def column_refs(self) -> Iterator[str]:
        yield from super().column_refs()
        yield from (self.edge.from_column, self.edge.to_column, self.stop.column)
        yield from _date_columns(self.current_rows)


class TraceMappingsFile(Input):
    """``certified/graph_mapping.yaml``: one mapping by certified query name."""

    graph_mapping: dict[str, TraceMapping]
