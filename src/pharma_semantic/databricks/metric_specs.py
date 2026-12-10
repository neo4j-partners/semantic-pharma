"""The metric view format of each shared metric format.

The specs themselves are lane A's shared ``metric_specs.yaml``, read with
``pharma_semantic.shared.metric_specs.load_metric_specs`` (contract P3,
dbx-layer.md rule 3). D holds no spec of its own.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

from pharma_semantic.shared.metric_specs import MetricFormat

UC_FORMATS: MappingProxyType[MetricFormat, dict[str, Any]] = MappingProxyType(
    {
        MetricFormat.PERCENT: {
            "type": "percentage",
            "decimal_places": {"type": "exact", "places": 1},
        },
        MetricFormat.COUNT: {
            "type": "number",
            "decimal_places": {"type": "exact", "places": 0},
        },
        MetricFormat.DAYS: {
            "type": "number",
            "decimal_places": {"type": "exact", "places": 1},
        },
    }
)
"""The metric view ``format`` of each shared format."""

__all__ = ["UC_FORMATS"]
