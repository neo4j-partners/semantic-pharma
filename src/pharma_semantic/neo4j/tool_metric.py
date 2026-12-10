"""Arm N query_metric (contract P3): plain warehouse SQL from a shared metric spec.

The Metric node holds lane A's spec from ``metric_specs.yaml``: the source query
with the run's as-of date filled in, the measure, an optional filter and the
declared dimensions, as parallel name and expression lists. The SQL selects the
asked dimensions and the measure over the source, keeps the rows that the
spec's filter and the caller's filters keep, and groups and orders by the asked
dimensions. A caller may group or filter by declared dimensions only.

Each filter value goes to the runner as a named STRING parameter, a number as
its ``json.dumps`` text (revision 3.4), and never into the SQL text, the binding
rule of contract revision 3.1 for P5 and P6. Metric and dimension names match
with case.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pharma_semantic.neo4j.graph import Row


class MetricInputError(ValueError):
    """A query_metric input the tool or the metric's spec does not allow."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class MetricFilter(_Model):
    """One filter on a declared dimension. Its column is never empty and its
    value is never inf or NaN, as on D (lane B round 2 review N1 and N2)."""

    column: str = Field(min_length=1)
    op: Literal["=", "!=", "<", "<=", ">", ">="]
    value: str | int | Annotated[float, Field(allow_inf_nan=False)] = Field(
        union_mode="left_to_right"
    )


class MetricArgs(_Model):
    """The query_metric input object."""

    metric: str = Field(min_length=1)
    role: str = Field(min_length=1)
    dimensions: list[str] | None = None
    filters: list[MetricFilter] | None = None


def metric_args(args: Mapping[str, Any]) -> MetricArgs:
    """The validated input. A bool is not a number here, as in JSON."""
    try:
        return MetricArgs.model_validate(args)
    except ValidationError as exc:
        raise MetricInputError(
            "; ".join(
                f"input {'.'.join(map(str, e['loc']))!r}: {e['msg']}"
                for e in exc.errors()
            )
        ) from None


def metric_sql(spec: Row, args: MetricArgs) -> tuple[str, dict[str, str | None]]:
    """The SQL for one spec and its named parameters ``f0``, ``f1`` and so on,
    one per filter in input order."""
    declared = dict(zip(spec["dimensions"], spec["dimension_exprs"], strict=True))
    asked = list(dict.fromkeys(args.dimensions or ()))
    filters = args.filters or []
    if bad := [n for n in [*asked, *(f.column for f in filters)] if n not in declared]:
        named = (n or "an empty name" for n in dict.fromkeys(bad))
        raise MetricInputError(
            f"{spec['name']} does not declare {', '.join(named)}; "
            f"its dimensions are: {', '.join(declared)}"
        )
    select = [f"{declared[n]} AS `{n}`" for n in asked]
    select.append(f"{spec['measure']} AS `{spec['name']}`")
    where = [f"({spec['filter']})"] if spec["filter"] else []
    where += [f"{declared[f.column]} {f.op} :f{i}" for i, f in enumerate(filters)]
    lines = ["SELECT " + ", ".join(select), f"FROM (\n{spec['source']}\n) AS src"]
    if where:
        lines.append("WHERE " + " AND ".join(where))
    if asked:
        lines.append("GROUP BY " + ", ".join(declared[n] for n in asked))
        lines.append("ORDER BY " + ", ".join(f"`{n}`" for n in asked))
    return "\n".join(lines), {f"f{i}": _text(f.value) for i, f in enumerate(filters)}


def _text(value: str | int | float) -> str:
    """A filter value as its STRING parameter: a number's text is ``json.dumps``,
    so both sides send the same text (revision 3.4)."""
    return value if isinstance(value, str) else json.dumps(value)
