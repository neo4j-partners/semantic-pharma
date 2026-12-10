"""dry-run-n rules 1 to 4: the dry run wires arm N as open_runner does, offline."""

from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any, NoReturn

import pytest

from pharma_eval.agent import arm_adapters, cli
from pharma_eval.agent.cli import main as eval_main
from pharma_eval.agent.fakes import DryRunGraph, DryRunLLM, FakeSqlBackend
from pharma_eval.agent.registry import ToolContext
from pharma_eval.records import read_runs
from pharma_semantic.neo4j.config import Neo4jSettings
from pharma_semantic.shared.knowledge import load_knowledge

WAREHOUSE_SET = load_knowledge().warehouse_sets[0].name
UNWIRED = ("no Neo4j graph is configured", "no arm N tool by that name")


def _live(*args: object, **kwargs: object) -> NoReturn:
    raise AssertionError("the dry run opened a live connection")


def test_dry_run_n_reaches_a_fake_graph_and_the_fake_warehouse(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rules 2 [seq E1], 3: N reads the graph and the fake warehouse, all offline."""
    backends: list[FakeSqlBackend] = []
    configured: list[tuple[Any, Any]] = []
    real_configure = arm_adapters.configure_neo

    def new_backend(**kwargs: Any) -> FakeSqlBackend:  # noqa: ANN401
        backends.append(FakeSqlBackend(**kwargs))
        return backends[-1]

    def spy(graph: Any, as_of: Any = None, warehouse: Any = None) -> None:  # noqa: ANN401
        if graph is not None:
            configured.append((graph, warehouse))
        real_configure(graph, as_of, warehouse)

    monkeypatch.setattr(cli, "FakeSqlBackend", new_backend)
    monkeypatch.setattr(arm_adapters, "configure_neo", spy)
    for module, name in [(cli, "databricks_backend"), (cli, "neo_graph")]:
        monkeypatch.setattr(module, name, _live)
    monkeypatch.setattr(arm_adapters, "connect_graph", _live)
    monkeypatch.chdir(root)
    assert eval_main(["dry-run", "--arms", "N", "--results-dir", str(tmp_path)]) == 0
    [record] = read_runs(tmp_path / "runs.jsonl")
    calls = json.loads((tmp_path / record.transcript_path).read_text())["tool_calls"]
    n_calls = [c for c in calls if c["name"] not in DryRunLLM.BASE]
    errors = [c["envelope"].get("error") or "" for c in n_calls]
    assert n_calls and [e for e in errors if any(u in e for u in UNWIRED)] == []
    [(graph, warehouse)] = configured
    assert warehouse is not None and graph.reads
    reference = [c for c in n_calls if c["input"].get("set_name") == WAREHOUSE_SET]
    assert [c["envelope"].get("error") for c in reference] == [None]
    [backend] = backends
    assert {"set_name": WAREHOUSE_SET, "key": None} in backend.parameters


def test_neo_graph_configures_n_inside_the_block_and_clears_it_after(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review S1, N1: neo_graph wires N then clears it; DryRunGraph is read-only."""
    graph = DryRunGraph()
    monkeypatch.setattr(arm_adapters, "connect_graph", lambda _: nullcontext(graph))
    get_context = arm_adapters.neo_tool("get_context")
    args = {"question": "dry-run", "role": "dry-run"}
    with arm_adapters.neo_graph(Neo4jSettings("neo4j://offline", "user", "unused")):
        inside = get_context(args, ctx)
    after = get_context(args, ctx)
    assert graph.reads and UNWIRED[0] not in (inside.error or "")
    assert after.error == f"get_context: {UNWIRED[0]}"
    with pytest.raises(NotImplementedError, match="read-only"):
        graph.write("CREATE (:Probe)")
