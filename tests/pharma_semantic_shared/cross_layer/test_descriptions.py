"""Rule 8 of docs/b3/briefs/arms.md, contract S5: each pair's descriptions are
equal after the term map, the base tool descriptions are the same on every arm
that has them, and no description names ``MEASURE()`` or Cypher.

The pair tests check the schema text in tool_contract.py and the text the
arms serve, which tool_shape no longer suffixes (arms-wire rule 10).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import NamedTuple
from unittest.mock import Mock

import pytest
from langchain.tools import BaseTool
from pydantic import BaseModel

from pharma_eval.arms import compose_arm
from pharma_eval.tool_context import Arm
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    ARM_N_TOOL_SCHEMAS,
    BASE_TOOL_SCHEMAS,
    TOOL_PAIRS,
    Platform,
    ToolSchema,
    to_n_terms,
)
from pharma_settings.roles import Role

# Each pair's tool names, from the contract's pair table.
PAIR_TOOLS = {
    "P1": ("uc_get_context", "get_context"),
    "P2": ("uc_describe_object", "describe_object"),
    "P3": ("uc_query_metric", "query_metric"),
    "P4": ("uc_join_path", "join_path"),
    "P5": ("uc_trace_supply_exposure", "trace_supply_exposure"),
    "P6": ("uc_shortest_bom_path", "shortest_bom_path"),
    "P7": ("uc_get_reference", "get_reference"),
    "P8": ("uc_check_policy", "check_policy"),
}


class Served(NamedTuple):
    """One tool as an arm serves it to the model."""

    description: str
    input_schema: dict[str, object]


def _served(tool: BaseTool) -> Served:
    """The tool's description and call schema, less the schema's own title."""
    schema = tool.tool_call_schema
    if not isinstance(schema, dict):
        assert issubclass(schema, BaseModel)
        schema = schema.model_json_schema()
    shape = {k: v for k, v in schema.items() if k not in {"title", "description"}}
    return Served(tool.description, shape)


def _registries() -> dict[Arm, dict[str, Served]]:
    """Every Databricks arm's tools, as compose_arm builds them, by tool name."""
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS, layer_reader=False)
    principal = Principal(Role.FIELD_SALES, "sp-test")
    catalog = TableCatalog.model_validate(
        {"tables": ({"name": "t", "platform": Platform.DATABRICKS, "columns": ()},)}
    )
    arms: tuple[Arm, ...] = ("W", "K", "D", "N", "G")
    out = {}
    for arm in arms:
        composed = compose_arm(
            arm,
            backend=backend,
            principal=principal,
            as_of=date(2026, 9, 30),
            catalog=None if arm == "G" else catalog,
            graph=Mock() if arm == "N" else None,
            genie_client=Mock() if arm == "G" else None,
            space_id="space" if arm == "G" else None,
        )
        out[arm] = {t.name: _served(t) for t in composed.tools}
    backend.execute.assert_not_called()
    return out


def _contract_schemas() -> Iterator[tuple[str, ToolSchema]]:
    yield from BASE_TOOL_SCHEMAS.items()
    yield from ARM_N_TOOL_SCHEMAS.items()
    yield from ARM_D_FIXED_TOOL_SCHEMAS.items()
    for key, pair in TOOL_PAIRS.items():
        yield f"{key} {pair.d_tool}", pair.d
        yield f"{key} {pair.n_tool}", pair.n


def test_the_contract_holds_the_eight_pairs() -> None:
    assert {k: (p.d_tool, p.n_tool) for k, p in TOOL_PAIRS.items()} == PAIR_TOOLS


def test_each_pair_points_at_the_schemas_the_arms_serve() -> None:
    """A pair's schema is the one in the tool maps, not a second copy."""
    for key, pair in TOOL_PAIRS.items():
        if pair.d_tool in ARM_D_FIXED_TOOL_SCHEMAS:
            assert pair.d is ARM_D_FIXED_TOOL_SCHEMAS[pair.d_tool], key
        if pair.n_tool in ARM_N_TOOL_SCHEMAS:
            assert pair.n is ARM_N_TOOL_SCHEMAS[pair.n_tool], key


@pytest.mark.parametrize("pair", PAIR_TOOLS)
def test_pair_descriptions_are_equal_after_the_term_map(pair: str) -> None:
    d, n = TOOL_PAIRS[pair].d, TOOL_PAIRS[pair].n
    assert to_n_terms(d.description) == n.description
    assert d.input_schema == n.input_schema


def test_served_pair_descriptions_are_equal_after_the_term_map() -> None:
    """arms-wire rule 10, contract 3.8: the text D and N serve, not only the
    schema text, maps across, so tool_shape adds no suffix."""
    registries = _registries()
    for pair in TOOL_PAIRS.values():
        d = registries["D"][pair.d_tool]
        n = registries["N"][pair.n_tool]
        assert to_n_terms(d.description) == n.description, pair.d_tool
        assert d.input_schema == n.input_schema, pair.d_tool


def test_p1_d_text_is_lane_b_text() -> None:
    """arms-wire rule 8: D's P1 text maps to N's under 3.7's plural row."""
    expected = "Get the business context for a question: the entities, metrics, "
    expected += "tables, business rules and policies that apply, any related prior "
    expected += "decisions, and the Unity Catalog functions that read those tables."
    assert TOOL_PAIRS["P1"].d.description == expected


def test_p2_text_is_contract_revision_3_8() -> None:
    expected = "Describe a knowledge graph node in the semantic layer: a table, a "
    expected += "metric or a certified query. It returns the comment, columns, tags "
    expected += "and constraints. A metric adds its definition, and a certified "
    expected += "query adds its inputs and text."
    assert to_n_terms(TOOL_PAIRS["P2"].d.description) == expected


def test_base_descriptions_are_the_same_on_every_arm() -> None:
    registries = _registries()
    assert len(registries) > 1
    for arm, served in registries.items():
        for name, tool in served.items():
            if name in BASE_TOOL_SCHEMAS:
                base = BASE_TOOL_SCHEMAS[name]
                assert tool.description == base.description, (arm, name)
                assert tool.input_schema == base.input_schema, (arm, name)


def test_no_description_names_measure_or_cypher() -> None:
    served = [
        (f"{arm} {name}", tool.description)
        for arm, tools in _registries().items()
        for name, tool in tools.items()
    ]
    texts = [*((n, s.description) for n, s in _contract_schemas()), *served]
    assert texts
    for name, text in texts:
        assert "MEASURE(" not in text.upper(), name
        assert "CYPHER" not in text.upper(), name
