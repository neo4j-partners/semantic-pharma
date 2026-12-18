"""Benchmark personas shared by questions, provisioning and execution."""

from enum import StrEnum


class Role(StrEnum):
    FIELD_SALES = "FIELD_SALES"
    COMP_ANALYST = "COMP_ANALYST"
    MARKET_ACCESS = "MARKET_ACCESS"
    SUPPLY_PLANNER = "SUPPLY_PLANNER"
