"""Metric views compiled from the shared semantic model metrics.

Each knowledge metric becomes one metric view in ``pharma_semantic.metrics``,
built from lane A's shared spec in ``metric_specs.yaml``. The spec's source
flattens the joins the metric needs, so the measure can use the knowledge
expression with its dataset prefixes removed. Five metrics need an authored
measure, because their knowledge expression uses a ``:parameter`` or
aggregates across sources. The compile report lists each one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import yaml

from pharma_semantic.databricks.common import (
    METRICS_SCHEMA,
    CompileError,
    Statement,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.shared.metric_specs import load_metric_specs

from .metric_specs import UC_FORMATS

MV_VERSION = "1.1"


@dataclass(frozen=True)
class MetricView:
    name: str
    fq_name: str
    ratified: bool
    yaml_text: str
    definition: dict[str, Any]
    notes: tuple[str, ...]

    def create_sql(self) -> str:
        return (
            f"CREATE OR REPLACE VIEW {self.fq_name}\n"
            f"WITH METRICS\nLANGUAGE YAML\nAS $$\n{self.yaml_text}$$"
        )


class _Dumper(yaml.SafeDumper):
    pass


def _str_presenter(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_presenter)


def dump_yaml(data: dict[str, Any]) -> str:
    return yaml.dump(
        data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=1000
    )


def compile_metric_views(ctx: BuildContext) -> list[MetricView]:
    """One metric view per knowledge metric, in knowledge order, from its
    shared spec (contract P3, dbx-layer.md rule 3).

    Raises ``CompileError`` when a metric has no shared spec. The shared
    loader raises when a translated expression still holds a parameter.
    """
    specs = load_metric_specs(ctx.as_of, ctx.kb.root)
    links = {link.name: link for link in ctx.kb.metric_links}
    views = []
    for model in ctx.kb.semantic_models:
        for metric in model.metrics:
            spec = specs.get(metric.name)
            if spec is None:
                raise CompileError(f"metric {metric.name} has no shared spec")
            link = links.get(metric.name)
            ratified = link is not None and link.status == "ratified"
            comment_parts = [metric.description.strip()]
            if link is not None:
                status = "Ratified" if ratified else "Unratified"
                comment_parts.append(f"{status} by {link.ratified_by}.")
                if link.variant_of:
                    comment_parts.append(f"Variant of {link.variant_of}.")
            if spec.usage:
                comment_parts.append(spec.usage)
            definition: dict[str, Any] = {
                "version": MV_VERSION,
                "comment": " ".join(p for p in comment_parts if p),
                "source": spec.source,
            }
            if spec.filter:
                definition["filter"] = spec.filter
            definition["fields"] = [
                {
                    "name": d.name,
                    "expr": d.expr,
                    **({"comment": d.comment} if d.comment else {}),
                    "display_name": d.display_name,
                    **({"synonyms": list(d.synonyms)} if d.synonyms else {}),
                }
                for d in spec.dimensions
            ]
            measure_def: dict[str, Any] = {
                "name": metric.name,
                "expr": spec.measure,
                "comment": metric.description.strip(),
                "display_name": spec.display_name,
                "format": UC_FORMATS[spec.format],
            }
            if spec.synonyms:
                measure_def["synonyms"] = list(spec.synonyms)
            definition["measures"] = [measure_def]
            _check_limits(metric.name, definition)
            views.append(
                MetricView(
                    metric.name,
                    f"{METRICS_SCHEMA}.{metric.name}",
                    ratified,
                    dump_yaml(definition),
                    definition,
                    spec.notes,
                )
            )
    return views


def _check_limits(name: str, definition: dict[str, Any]) -> None:
    for item in [*definition["fields"], *definition["measures"]]:
        if len(item.get("synonyms", [])) > 10:
            raise CompileError(f"{name}.{item['name']}: more than 10 synonyms")
        if len(item.get("display_name", "")) > 255:
            raise CompileError(f"{name}.{item['name']}: display_name over 255")


def metric_view_statements(views: list[MetricView]) -> list[Statement]:
    return [Statement("metric_views", v.create_sql()) for v in views]


__all__ = [
    "MV_VERSION",
    "MetricView",
    "compile_metric_views",
    "dump_yaml",
    "metric_view_statements",
]
