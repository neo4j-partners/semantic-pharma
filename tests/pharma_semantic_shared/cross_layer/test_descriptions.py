"""Rule 8 of docs/b3/briefs/arms.md, contract S5: each pair's descriptions are
equal after the term map, the base tool descriptions are the same on every arm
that has them, and no description names ``MEASURE()`` or Cypher.

The pair tests check the schema text in tool_contract.py and the text the
arms serve, which tool_shape no longer suffixes (arms-wire rule 10).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from pharma_eval.agent.arm_tools import ArmDeps, build_registry
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.fakes import FakeGenieClient, FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.genie import GenieAdapter
from pharma_eval.records import Arm
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    ARM_N_TOOL_SCHEMAS,
    BASE_TOOL_SCHEMAS,
    TOOL_PAIRS,
    Platform,
    ToolSchema,
    to_n_terms,
)

ROOT = Path(__file__).resolve().parents[3]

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


def _registries() -> dict[Arm, list[dict[str, object]]]:
    """Every arm's tool definitions, as the harness registers them."""
    arms = load_arms_config(ROOT / "eval/config/arms.yaml")
    backend = FakeSqlBackend(platform=Platform.DATABRICKS)
    adapter = GenieAdapter("space", lambda p: FakeGenieClient(), sleep=lambda s: None)
    deps = ArmDeps(
        base=BaseTools(dry_run_catalog(), backend, 3), genie_handler=adapter.handler
    )
    return {
        arm: build_registry(arms[arm], deps).definitions() for arm in Arm if arm in arms
    }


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
    served = {
        arm: {str(d["name"]): d for d in registries[arm]}
        for arm in (Arm.DATABRICKS, Arm.NEO4J)
    }
    for pair in TOOL_PAIRS.values():
        d = served[Arm.DATABRICKS][pair.d_tool]
        n = served[Arm.NEO4J][pair.n_tool]
        assert to_n_terms(str(d["description"])) == n["description"], pair.d_tool
        assert d["input_schema"] == n["input_schema"], pair.d_tool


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
    for arm, definitions in registries.items():
        for d in definitions:
            if d["name"] in BASE_TOOL_SCHEMAS:
                base = BASE_TOOL_SCHEMAS[str(d["name"])]
                assert d["description"] == base.description, (arm, d["name"])
                assert d["input_schema"] == base.input_schema, (arm, d["name"])


def test_no_description_names_measure_or_cypher() -> None:
    served = [
        (f"{arm} {d['name']}", str(d["description"]))
        for arm, definitions in _registries().items()
        for d in definitions
    ]
    texts = [*((n, s.description) for n, s in _contract_schemas()), *served]
    assert texts
    for name, text in texts:
        assert "MEASURE(" not in text.upper(), name
        assert "CYPHER" not in text.upper(), name
