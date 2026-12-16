"""The shared metric specs in ``metric_specs.yaml``, for both layers (contract P3).

Arm D compiles its metric views from them and arm N builds plain SQL from them,
so both compute a metric from the same source, measure and dimensions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path

from .graph_mapping import MetricMapping
from .knowledge import _read_yaml
from .knowledge_input import Input, Strs, parse
from .knowledge_model import MetricLinksFile, SemanticModelFile
from .knowledge_schema import (
    DATABASE_PLACEHOLDER,
    DEFAULT_KNOWLEDGE_DIR,
    KnowledgeError,
)

SPEC_FILE = "metric_specs.yaml"
AS_OF = "${AS_OF}"
"""The placeholder for the run's as-of date in a source, usage or note."""

_COMMENT = re.compile(r"--(.*)$", re.MULTILINE)
_WHERE = re.compile(r"^\s*WHERE\s+(.+?)\s*$", re.IGNORECASE)


def translate(expression: str, datasets: set[str]) -> tuple[str, str | None]:
    """Strip dataset prefixes from a knowledge expression.

    Returns the measure and, when the trailing comment is a plain ``WHERE``
    condition, that condition as a filter.
    """
    comments = [m.group(1).strip() for m in _COMMENT.finditer(expression)]
    measure = " ".join(_COMMENT.sub("", expression).split())
    prefix = re.compile(r"\b(?:" + "|".join(sorted(datasets)) + r")\.")
    measure = prefix.sub("", measure)
    condition = None
    for text in comments:
        if (m := _WHERE.match(text)) and "<" not in text:
            condition = prefix.sub("", m.group(1))
    return measure, condition


class MetricFormat(StrEnum):
    """How a metric's values are shown."""

    PERCENT = "percent"
    COUNT = "count"
    DAYS = "days"


@dataclass(frozen=True)
class SharedDimension:
    """A name a metric can be grouped or filtered by, over a source expression."""

    name: str
    expr: str
    display_name: str
    synonyms: tuple[str, ...] = ()
    comment: str = ""


@dataclass(frozen=True)
class SharedMetricSpec:
    """How one metric is computed over the warehouse."""

    name: str
    source: str
    """A query over the warehouse tables, with the run's as-of date filled in."""
    dimensions: tuple[SharedDimension, ...]
    display_name: str
    synonyms: tuple[str, ...]
    format: MetricFormat
    measure: str
    """The authored expression, or else the translated knowledge expression."""
    status: str
    """The metric_links status. Only ``ratified`` metrics are served as data."""
    filter: str | None = None
    usage: str = ""
    """Guidance for callers."""
    notes: tuple[str, ...] = ()
    """Why the measure or source differs from the knowledge expression."""
    graph_mapping: MetricMapping | None = None
    """The same facts for arm N's graph. Only the native Snowflake specs have it."""

    @property
    def filter_columns(self) -> tuple[str, ...]:
        """The columns a caller may filter on: the declared dimensions."""
        return tuple(d.name for d in self.dimensions)


class _DimensionIn(Input):
    name: str
    expr: str
    display_name: str
    synonyms: Strs = ()
    comment: str = ""

    def build(self) -> SharedDimension:
        return SharedDimension(**self.model_dump())


class _MetricSpecIn(Input):
    display_name: str
    synonyms: Strs
    format: MetricFormat
    source: str
    measure: str | None = None
    filter: str | None = None
    dimensions: tuple[_DimensionIn, ...]
    usage: str = ""
    notes: Strs = ()
    graph_mapping: MetricMapping | None = None

    def build(
        self, name: str, as_of: str, translated: tuple[str, str | None], status: str
    ) -> SharedMetricSpec:
        measure, condition = translated
        if self.measure is not None:
            measure, condition = self.measure, self.filter
        elif ":" in measure:
            raise KnowledgeError(f"{SPEC_FILE}: {name} needs an authored measure")
        return SharedMetricSpec(
            name=name,
            source=self.source.replace(AS_OF, as_of),
            dimensions=tuple(d.build() for d in self.dimensions),
            display_name=self.display_name,
            synonyms=self.synonyms,
            format=self.format,
            measure=measure,
            status=status,
            filter=condition,
            usage=self.usage.replace(AS_OF, as_of),
            notes=tuple(n.replace(AS_OF, as_of) for n in self.notes),
            graph_mapping=self.graph_mapping,
        )


class _MetricSpecsFile(Input):
    metrics: dict[str, _MetricSpecIn]


def load_metric_specs(
    as_of: str,
    root: Path = DEFAULT_KNOWLEDGE_DIR,
    *,
    database: str | None = None,
    links_root: Path | None = None,
) -> dict[str, SharedMetricSpec]:
    """Every metric's spec by metric name, for a run as of an ISO date.

    A spec without an authored measure takes its knowledge metric's expression
    and ``WHERE`` comment, translated as D's metric views translate them.

    The native Snowflake specs name their ``database`` and take the neutral
    ``metric_links.yaml`` from ``links_root``.
    """
    date.fromisoformat(as_of)
    fills = {AS_OF: as_of}
    if database:
        fills[DATABASE_PLACEHOLDER] = database
    raw = _read_yaml(root / SPEC_FILE, fills)
    data = parse(_MetricSpecsFile, raw, SPEC_FILE)
    links = _read_yaml((links_root or root) / "metric_links.yaml")
    links_in = parse(MetricLinksFile, links, "metric_links.yaml")
    status = {link.name: link.status for link in links_in.build()}
    models = _read_yaml(root / "semantic_model.yaml", fills)
    models_in = parse(SemanticModelFile, models, "semantic_model.yaml")
    translated: dict[str, tuple[str, str | None]] = {}
    for model in (m.build() for m in models_in.semantic_model):
        datasets = {d.name for d in model.datasets}
        translated |= {m.name: translate(m.expression, datasets) for m in model.metrics}
    if missing := sorted(set(data.metrics) - (set(translated) & set(status))):
        raise KnowledgeError(f"{SPEC_FILE}: no knowledge metric for {missing}")
    return {
        name: s.build(name, as_of, translated[name], status[name])
        for name, s in data.metrics.items()
    }
