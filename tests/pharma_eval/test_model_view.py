"""arms-wire rules 12 and 13: N's warehouse tools reach the run's warehouse
through the real ``cli._registries`` [seq M1 on neo-layer-9], and the loop
sends the model ``ToolResult.model_view()`` while ``ToolCallLog.envelope``
keeps ``to_dict()`` [neo-layer-9 rule 22 R3, rule 31, seq C1 to C3]."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from neo4j.exceptions import Neo4jError

from pharma_eval.agent import arm_adapters, cli, loop, sf_tools
from pharma_eval.agent.arm_tools import STUB_ERROR
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import HarnessConfig, load_arms_config
from pharma_eval.agent.fakes import FakeGenieClient, FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.genie import GenieAdapter
from pharma_eval.agent.plan import Plan
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.records import Arm
from pharma_eval.warehouse import governance as governance_check
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlExecutionError
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.databricks import tools as dbx_tools
from pharma_semantic.neo4j.snapshot import Snapshot
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.reference_sql import N_REFERENCE_SHOWN
from pharma_semantic.shared.tool_contract import TOOL_PAIRS, Platform
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

ARMS = load_arms_config(Path(__file__).resolve().parents[2] / "eval/config/arms.yaml")
PRINCIPAL = Principal(role=Role.SUPPLY_PLANNER, name="sp-test-supply-planner")
CTX = ToolContext("t_N_Q1_r1", "Q1", Role.SUPPLY_PLANNER, PRINCIPAL)
WAREHOUSE_SET = load_knowledge().warehouse_sets[0].name
SAMPLE = {"string": "x", "array": ["x"], "number": 1, "integer": 1, "object": {}}
# Rule 4 [arms-wire S1, arms-wire-2 N1]: a tool did not reach its handler when its
# error is neo_tool's "no arm N tool by that name", a "no ... is configured" seam,
# the registry's "unknown tool", or an impl: stub tool's STUB_ERROR.
UNREACHED = ("tool by that name", "is configured", "unknown tool", STUB_ERROR)


class NoGraph:
    """A graph whose every read fails, as a lost database would."""

    def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        raise Neo4jError("no graph in this test")

    def write(self, query: str, params: Mapping[str, Any] | None = None) -> None:
        raise Neo4jError("no graph in this test")


@pytest.fixture
def backend() -> Iterator[FakeSqlBackend]:
    """The run's warehouse, shared by the base tools, D and N's warehouse tools."""
    backend = FakeSqlBackend(Platform.DATABRICKS, lambda sql: QueryResult([], []))
    arm_adapters.configure_arm_d(backend)
    names = SnowflakeNames(DEFAULT_NAMES, "NEO4J_FIELD_SEMANTIC_PHARMA")
    arm_adapters.configure_arm_s(backend, names)
    warehouse = arm_adapters.neo_warehouse(backend)
    arm_adapters.configure_neo(NoGraph(), None, warehouse)
    try:
        yield backend
    finally:
        arm_adapters.configure_neo(None)
        dbx_tools._configured = None
        sf_tools._configured = None


def _registry(backend: FakeSqlBackend, arms: list[Arm]) -> dict[Arm, ToolRegistry]:
    adapter = GenieAdapter("space", lambda p: FakeGenieClient(), sleep=lambda s: None)
    base = BaseTools(dry_run_catalog(), backend, 3)
    return _registries(ARMS, arms, base, adapter.handler)


def _sample(schema: Mapping[str, Any]) -> dict[str, Any]:
    """A valid input: each required field's first enum value, or a placeholder."""
    props = schema["properties"]
    out: dict[str, Any] = {}
    for name in schema.get("required", []):
        kind = props[name]["type"]
        first = kind[0] if isinstance(kind, list) else kind
        out[name] = props[name].get("enum", [SAMPLE[first]])[0]
    return out


def _no_shown(payload: dict[str, Any]) -> dict[str, Any]:
    for entry in payload["meta"]["sql"]:
        entry.pop("shown")
    return payload


def _unreached(registries: dict[Arm, ToolRegistry]) -> list[str]:
    """Each offered tool whose call never reached a working handler."""
    out = []
    for arm, registry in registries.items():
        for d in registry.definitions():
            name = str(d["name"])
            sample = _sample(d["input_schema"])
            tool_input = {"sql": "SELECT 1"} if name == "run_sql" else sample
            error = registry.dispatch(name, tool_input, CTX).error or ""
            if any(text in error for text in UNREACHED):
                out.append(f"{arm.value} {name}: {error}")
    return out


def test_every_offered_tool_reaches_its_handler(backend: FakeSqlBackend) -> None:
    """arms-wire-2 rule 4 [seq M1]: every arm's model-facing tools run on a fake
    runner; N and D offer the contract's columns, P1 to P8; G offers genie_ask."""
    registries = _registry(backend, list(ARMS))
    assert set(registries) == set(Arm)
    assert _unreached(registries) == []
    names = {arm: set(registry.specs) for arm, registry in registries.items()}
    base = names[Arm.WAREHOUSE]
    assert sorted(TOOL_PAIRS) == [f"P{i}" for i in range(1, 9)]
    assert names[Arm.NEO4J] == base | {p.n_tool for p in TOOL_PAIRS.values()}
    assert names[Arm.DATABRICKS] == base | {p.d_tool for p in TOOL_PAIRS.values()}
    assert names[Arm.GENIE] == {"genie_ask"}
    sf_names = {f"sf_{p.n_tool}" for p in TOOL_PAIRS.values()}
    assert names[Arm.SNOWFLAKE] == base | sf_names


def test_a_removed_handler_is_caught(
    backend: FakeSqlBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 4's check fails when one offered tool has no handler."""
    tools = dict(arm_adapters._neo_tools or {})
    del tools["query_metric"]
    monkeypatch.setattr(arm_adapters, "_neo_tools", tools)
    unreached = _unreached(_registry(backend, [Arm.NEO4J]))
    assert unreached == ["N query_metric: query_metric: no arm N tool by that name"]


def test_n_reference_on_a_warehouse_set_reaches_the_runner(
    backend: FakeSqlBackend,
) -> None:
    """Rule 12, seq M1: built through cli._registries, N's get_reference on a
    warehouse set runs on the run's warehouse as the run's principal."""
    registry = _registry(backend, [Arm.NEO4J])[Arm.NEO4J]
    out = registry.dispatch("get_reference", {"set_name": WAREHOUSE_SET}, CTX)
    assert out.error is None
    assert [name for name, _ in backend.calls] == [PRINCIPAL.name]
    assert [s.principal for s in out.meta.sql] == [PRINCIPAL.name]


def test_open_runner_gives_n_the_run_warehouse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 4 (d) [seq M1]: the real open_runner hands neo_graph a warehouse on its
    own dbx backend, and N's get_reference reaches it as the principal. Each
    databricks_backend call makes a new backend, so a second one fails [review S1]."""
    made: list[FakeSqlBackend] = []

    def new_backend(endpoint: object) -> FakeSqlBackend:
        made.append(FakeSqlBackend(Platform.DATABRICKS, lambda _: QueryResult([], [])))
        return made[-1]

    seen: list[Warehouse | None] = []

    @contextmanager
    def graph(
        _: object, as_of: date | None, wh: Warehouse | None = None
    ) -> Iterator[None]:
        seen.append(wh)
        arm_adapters.configure_neo(NoGraph(), as_of, wh)
        yield
        arm_adapters.configure_neo(None)

    stubs: dict[str, Any] = {
        "require_environment": lambda *a: None,
        "require_env": lambda name: "space",
        "check_manifest": lambda *a, **k: "hash",
        "resolve_application_ids": lambda p, roles: p,
        "databricks_backend": new_backend,
        "model_client": lambda *a, **k: None,
        "neo4j_settings": lambda: None,
        "neo_graph": graph,
    }
    for name, stub in stubs.items():
        monkeypatch.setattr(cli, name, stub)
    monkeypatch.setattr(HarnessConfig, "databricks_endpoint", lambda self: None)
    plan = Plan.model_construct(manifest=tmp_path, holdout_dir=tmp_path)
    with cli.open_runner(plan, [Arm.NEO4J], [], "") as runner:
        assert len(seen) == 1 and seen[0] is not None
        n = runner.registries[Arm.NEO4J]
        out = n.dispatch("get_reference", {"set_name": WAREHOUSE_SET}, CTX)
    assert out.error is None
    assert [name for name, _ in made[0].calls] == [PRINCIPAL.name]


@pytest.mark.parametrize(
    ("arms", "recorded"),
    [([Arm.NEO4J], f"sha256:{'ab' * 32}"), ([Arm.WAREHOUSE], "none")],
)
def test_open_runner_records_the_graph_hash_for_arm_n_only(
    arms: list[Arm], recorded: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Arm N's records carry the hash of the graph's Cypher export, read once when
    the run opens. A run without arm N records "none" and reads no graph."""
    exported: list[object] = []
    live = NoGraph()

    def export(graph: object) -> Snapshot:
        exported.append(graph)
        return Snapshot("text", "ab" * 32)

    @contextmanager
    def graph(
        _: object, as_of: date | None, wh: Warehouse | None = None
    ) -> Iterator[Any]:
        arm_adapters.configure_neo(live, as_of, wh)
        yield live
        arm_adapters.configure_neo(None)

    stubs: dict[str, Any] = {
        "require_environment": lambda *a: None,
        "require_env": lambda name: "space",
        "check_manifest": lambda *a, **k: "hash",
        "resolve_application_ids": lambda p, roles: p,
        "databricks_backend": lambda endpoint: FakeSqlBackend(Platform.DATABRICKS),
        "model_client": lambda *a, **k: None,
        "neo4j_settings": lambda: None,
        "neo_graph": graph,
        "export_graph": export,
    }
    for name, stub in stubs.items():
        monkeypatch.setattr(cli, name, stub)
    monkeypatch.setattr(HarnessConfig, "databricks_endpoint", lambda self: None)
    plan = Plan.model_construct(manifest=tmp_path, holdout_dir=tmp_path)
    with cli.open_runner(plan, arms, [], "") as runner:
        assert runner.graph_snapshot == recorded
        assert runner.layer_snapshot == "none"
    assert exported == ([live] if Arm.NEO4J in arms else [])


@pytest.fixture(autouse=True)
def governance_guard(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Path | int]]:
    """The reload guard on fakes. Each entry is a load of the deployed governance,
    with its path, or a check, with the number of principals it read as."""
    calls: list[tuple[str, Path | int]] = []

    def load(path: Path) -> governance_check.Governance:
        calls.append(("load", path))
        return governance_check.Governance(masks=(), row_filters=())

    def check(
        backend: object, principals: Iterable[Principal], expected: object
    ) -> None:
        calls.append(("check", len(list(principals))))

    monkeypatch.setattr(governance_check, "load_deployed_governance", load)
    monkeypatch.setattr(governance_check, "check_governance", check)
    return calls


def _open_stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    stubs: dict[str, Any] = {
        "require_environment": lambda *a: None,
        "require_env": lambda name: "space",
        "check_manifest": lambda *a, **k: "hash",
        "resolve_application_ids": lambda p, roles: p,
        "databricks_backend": lambda endpoint: FakeSqlBackend(Platform.DATABRICKS),
        "model_client": lambda *a, **k: None,
        "neo4j_settings": lambda: None,
    }
    for name, stub in stubs.items():
        monkeypatch.setattr(cli, name, stub)
    monkeypatch.setattr(HarnessConfig, "databricks_endpoint", lambda self: None)
    monkeypatch.setattr(HarnessConfig, "databricks_host", lambda self: "test-host")


@pytest.mark.parametrize("arm", [Arm.WAREHOUSE, Arm.GENIE])
def test_open_runner_checks_governance_before_constructing_the_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    governance_guard: list[tuple[str, Path | int]],
    arm: Arm,
) -> None:
    """Both base SQL and Genie-only runs verify governance as every role."""
    _open_stubs(monkeypatch)

    def model(*args: object, **kwargs: object) -> None:
        assert governance_guard == [
            ("load", Path(HarnessConfig().governance_sql)),
            ("check", len(Role)),
        ]

    monkeypatch.setattr(cli, "model_client", model)
    plan = Plan.model_construct(manifest=tmp_path, holdout_dir=tmp_path)
    with cli.open_runner(plan, [arm], [], ""):
        pass
    assert governance_guard == [
        ("load", Path(HarnessConfig().governance_sql)),
        ("check", len(Role)),
    ]


def test_open_runner_stops_when_governance_is_gone_on_a_warehouse_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _open_stubs(monkeypatch)

    def gone(path: Path) -> governance_check.Governance:
        raise ConfigError("the deployed governance is missing")

    monkeypatch.setattr(governance_check, "load_deployed_governance", gone)
    monkeypatch.setattr(
        cli, "model_client", lambda *a, **k: pytest.fail("model started")
    )
    plan = Plan.model_construct(manifest=tmp_path, holdout_dir=tmp_path)
    with (
        pytest.raises(ConfigError, match="deployed governance is missing"),
        cli.open_runner(plan, [Arm.WAREHOUSE], [], ""),
    ):
        pass


def test_the_model_sees_shown_and_the_log_keeps_both(backend: FakeSqlBackend) -> None:
    """Rule 13 test 1: N's P7 warehouse call logs sql and shown; the model's
    content holds only the shown text."""
    registry = _registry(backend, [Arm.NEO4J])[Arm.NEO4J]
    run = loop.AgentRun()
    use = {"id": "u1", "name": "get_reference", "input": {"set_name": WAREHOUSE_SET}}
    block = loop._call(registry, CTX, run, use, lambda: 0.0)
    [logged] = run.tool_calls[0].envelope["meta"]["sql"]
    [sent_sql] = backend.calls
    assert (logged["sql"], logged["shown"]) == (sent_sql[1], N_REFERENCE_SHOWN)
    [seen] = json.loads(block["content"])["meta"]["sql"]
    assert seen["sql"] == N_REFERENCE_SHOWN
    assert "shown" not in seen
    assert sent_sql[1] not in block["content"]


def test_n_warehouse_refuses_a_write_before_the_backend(
    backend: FakeSqlBackend,
) -> None:
    """Review S1 (a): N's warehouse runs the same read-only guard as D."""
    runner = arm_adapters.neo_warehouse(backend).runner
    with pytest.raises(SqlExecutionError):
        runner.execute("DELETE FROM x", PRINCIPAL, 1, 1)
    assert backend.calls == []


def test_model_view_is_to_dict_less_shown_on_every_arm_tool(
    backend: FakeSqlBackend,
) -> None:
    """Rule 13 test 2 and seq C2: over every tool of every arm's real registry,
    model_view() is to_dict() less shown, and shown is None, except N's
    get_reference on a warehouse set."""
    registries = _registry(backend, list(ARMS))
    assert set(registries) == set(Arm)
    stamped = 0
    for arm, registry in registries.items():
        for d in registry.definitions():
            name = str(d["name"])
            sample = _sample(d["input_schema"])
            tool_input = {"sql": "SELECT 1"} if name == "run_sql" else sample
            out = registry.dispatch(name, tool_input, CTX)
            unreached = [t for t in UNREACHED if t in (out.error or "")]
            assert unreached == [], (arm, name, out.error)
            stamped += bool(out.meta.sql)
            assert all(s.shown is None for s in out.meta.sql), (arm, name)
            assert out.model_view() == _no_shown(out.to_dict()), (arm, name)
    assert stamped > len(ARMS), "too few tools ran a statement to test"
    n = registries[Arm.NEO4J]
    out = n.dispatch("get_reference", {"set_name": WAREHOUSE_SET}, CTX)
    assert [s.shown for s in out.meta.sql] == [N_REFERENCE_SHOWN]
