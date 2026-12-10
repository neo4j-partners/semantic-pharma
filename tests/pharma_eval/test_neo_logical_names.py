"""arms-wire-2 rule 2 (arms-wire rule 5): neo_tool maps join_path's from and
to and describe_object's object to logical names, as it maps check_policy's
tables, under bench ResourceNames and under the defaults [lane C review]."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from pharma_eval.agent import arm_adapters
from pharma_eval.agent.registry import ToolContext
from pharma_semantic.shared.tool_contract import ToolResult

BENCH = {
    "PHARMA_DBX_DATA_CATALOG": "b3_data",
    "PHARMA_DBX_FOREIGN_CATALOG": "b3_sd",
    "PHARMA_DBX_SEMANTIC_CATALOG": "b3_sem",  # review N2: P2 object
}
DEFAULTS = ("pharma_demo", "supply_demo", "pharma_semantic")
CALLS: dict[str, tuple[dict[str, Any], tuple[str, ...]]] = {
    "join_path": ({"from": "{d}.biz.claims", "to": "{f}.erp.supplier"}, ("from", "to")),
    "describe_object": ({"object": "{s}.metrics.claims"}, ("object",)),
    "check_policy": ({"tables": ["{d}.biz.claims"], "role": "R"}, ("tables",)),
}


def _fill(value: Any, d: str, f: str, s: str) -> Any:  # noqa: ANN401
    if isinstance(value, dict):
        return {k: _fill(v, d, f, s) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, d, f, s) for v in value]
    return value.format(d=d, f=f, s=s) if isinstance(value, str) else value


@pytest.mark.parametrize("bench", [True, False], ids=["bench", "defaults"])
@pytest.mark.parametrize("name", CALLS)
def test_n_name_inputs_reach_the_graph_as_logical_names(
    name: str, bench: bool, ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in BENCH:
        monkeypatch.delenv(var, raising=False)
    if bench:
        for var, value in BENCH.items():
            monkeypatch.setenv(var, value)
    seen: list[Mapping[str, Any]] = []

    def record(args: Mapping[str, Any], _: ToolContext) -> ToolResult:
        seen.append(args)
        return ToolResult(result=None)

    monkeypatch.setattr(arm_adapters, "_neo_tools", {name: record})
    template, keys = CALLS[name]
    physical = BENCH.values() if bench else DEFAULTS
    arm_adapters.neo_tool(name)(_fill(template, *physical), ctx)
    logical = _fill(template, *DEFAULTS)
    assert [{k: seen[0][k] for k in keys}] == [{k: logical[k] for k in keys}]
