"""Benchmark personas shared by questions, provisioning and execution."""

from enum import StrEnum


class Role(StrEnum):
    FIELD_SALES = "FIELD_SALES"
    COMP_ANALYST = "COMP_ANALYST"
    MARKET_ACCESS = "MARKET_ACCESS"
    SUPPLY_PLANNER = "SUPPLY_PLANNER"


def expected_run_roles(persona: Role) -> frozenset[str]:
    """The Snowflake roles persona may run as: its own name, or its own
    four-table reader PHARMA_Q1_<name>. Exact, upper-case role names only."""
    return frozenset({persona.value, f"PHARMA_Q1_{persona.value}"})
