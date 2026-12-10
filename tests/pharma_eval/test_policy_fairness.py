"""Fairness: the policy text that reaches the arms names no arm's tool.

Both arms return the same policy fields, so a field that names one arm's tool
points the other arm at a tool it does not have. The tool names come from the
harness registry of every arm and from the C3 tool contract.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from pharma_eval.agent.arm_tools import ArmDeps, build_registry
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.fakes import FakeGenieClient, FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.genie import GenieAdapter
from pharma_eval.records import Arm
from pharma_semantic.databricks.tools import TOOL_NAMES as ARM_D_UC_TOOLS
from pharma_semantic.shared.knowledge import Policy, load_knowledge
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOLS,
    ARM_N_TOOLS,
    BASE_TOOLS,
    Platform,
)

NOT_ARM_FACING = frozenset({"implementation_note", "auditor_flags"})
"""Policy fields that neither arm compiles or returns. The notes are for people
and the auditor flags are for the auditor."""


def _tool_names(root: Path) -> frozenset[str]:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    backend = FakeSqlBackend(platform=Platform.DATABRICKS)
    adapter = GenieAdapter("space", lambda p: FakeGenieClient(), sleep=lambda s: None)
    deps = ArmDeps(
        base=BaseTools(dry_run_catalog(), backend, 3), genie_handler=adapter.handler
    )
    registered = {
        name for arm in Arm for name in build_registry(arms[arm], deps).names()
    }
    contract = {*BASE_TOOLS, *ARM_N_TOOLS, *ARM_D_FIXED_TOOLS, *ARM_D_UC_TOOLS}
    return frozenset(registered | contract)


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, tuple | list):
        for item in value:
            yield from _strings(item)
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        for f in dataclasses.fields(value):
            yield from _strings(getattr(value, f.name))


def _arm_facing(policy: Policy) -> Iterator[tuple[str, str]]:
    """``(field, text)`` for every string in a field that reaches an arm."""
    for f in dataclasses.fields(policy):
        if f.name not in NOT_ARM_FACING:
            for text in _strings(getattr(policy, f.name)):
                yield f.name, text


def _mentions(text: str, tools: frozenset[str]) -> set[str]:
    return {
        tool
        for tool in tools
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(tool)}(?![A-Za-z0-9_])", text)
    }


@pytest.fixture
def tools(root: Path) -> frozenset[str]:
    return _tool_names(root)


def test_tool_list_covers_every_arm(tools: frozenset[str]) -> None:
    assert {"run_sql", "get_context", "check_policy", "genie_ask"} <= tools
    assert {"uc_describe_object", "uc_check_policy"} <= tools


def test_mentions_finds_a_tool_name_as_a_whole_word(tools: frozenset[str]) -> None:
    old = "with its ratified replacement (get_context, list_deprecated_tables)."
    assert _mentions(old, tools) == {"get_context"}
    assert _mentions("the context table", tools) == set()


def test_arm_facing_policy_text_names_no_arm_tool(
    root: Path, tools: frozenset[str]
) -> None:
    kb = load_knowledge(root / "semantic" / "shared" / "knowledge")
    found = [
        (policy.id, field, sorted(hits))
        for policy in kb.policies
        for field, text in _arm_facing(policy)
        if (hits := _mentions(text, tools))
    ]
    assert found == []
