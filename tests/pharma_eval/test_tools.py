from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent.arm_tools import STUB_ERROR, ArmDeps, build_registry
from pharma_eval.agent.base_tools import BaseTools, TableCatalog
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import (
    ArmConfig,
    ArmToolConfig,
    GenieSettings,
    load_arms_config,
)
from pharma_eval.agent.fakes import (
    FakeClock,
    FakeGenieClient,
    FakeSqlBackend,
    dry_run_catalog,
)
from pharma_eval.agent.genie import GenieAdapter, GenieMessageState
from pharma_eval.agent.registry import ToolContext, ToolError, ToolRegistry, ToolSpec
from pharma_eval.records import Arm
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.sql import QueryResult
from pharma_eval.warehouse.sql_guard import semantic_fence
from pharma_semantic.shared.knowledge import load_knowledge, role_names
from pharma_semantic.shared.knowledge_schema import ImportedSet, WarehouseSet
from pharma_semantic.shared.tool_contract import (
    BASE_TOOL_SCHEMAS,
    BASE_TOOLS,
    REFERENCE_SETS,
    RESULT_CHAR_LIMIT,
    ROW_LIMIT,
    TOOL_PAIRS,
    Platform,
    ToolResult,
)

GENIE_INPUT = {"question": "q", "role": "FIELD_SALES"}


def _base(**kwargs: Any) -> BaseTools:
    return BaseTools(dry_run_catalog(), FakeSqlBackend(Platform.DATABRICKS, **kwargs))


def _registry(base: BaseTools) -> ToolRegistry:
    registry = ToolRegistry()
    base.register(registry)
    return registry


def test_registry_dispatches_and_wraps_errors(ctx: ToolContext) -> None:
    registry = ToolRegistry()

    def ok(tool_input: dict[str, Any], c: ToolContext) -> ToolResult:
        return ToolResult(result={"echo": tool_input["x"]})

    def broken(tool_input: dict[str, Any], c: ToolContext) -> ToolResult:
        raise ToolError("nope")

    schema = {
        "type": "object",
        "properties": {"x": {"type": "string"}},
        "required": ["x"],
    }
    registry.register(ToolSpec("ok", "d", schema, ok))
    registry.register(ToolSpec("broken", "d", schema, broken))
    with pytest.raises(ValueError):
        registry.register(ToolSpec("ok", "d", schema, ok))
    assert registry.dispatch("ok", {"x": "a"}, ctx).result == {"echo": "a"}
    assert registry.dispatch("broken", {"x": "a"}, ctx).error == "nope"
    assert "unknown tool" in str(registry.dispatch("nope", {}, ctx).error)
    assert "invalid input" in str(registry.dispatch("ok", {"x": 1}, ctx).error)
    assert "JSON object" in str(registry.dispatch("ok", "text", ctx).error)
    envelope = registry.dispatch("ok", {"x": "a"}, ctx).to_dict()
    assert set(envelope) == {"result", "meta"}


def test_run_sql_cuts_rows_past_the_character_limit(ctx: ToolContext) -> None:
    # Each row is ["xxx..."], 1,004 characters of JSON, under the row limit.
    rows = [["x" * 1000] for _ in range(ROW_LIMIT)]
    base = _base(responder=lambda sql: QueryResult(columns=["s"], rows=rows))
    out = _registry(base).dispatch("run_sql", {"sql": "SELECT s"}, ctx)
    kept = RESULT_CHAR_LIMIT // 1004
    assert out.error is None
    assert (out.result["row_count"], out.result["truncated"]) == (kept, True)
    assert out.result["rows"] == rows[:kept]
    assert (out.meta.rows_returned, out.meta.truncated) == (kept, True)
    assert out.meta.sql[0].rows_returned == kept


def test_run_sql_cuts_one_cell_past_the_character_limit(ctx: ToolContext) -> None:
    rows = [["x" * RESULT_CHAR_LIMIT]]
    base = _base(responder=lambda sql: QueryResult(columns=["s"], rows=rows))
    out = _registry(base).dispatch("run_sql", {"sql": "SELECT s"}, ctx)
    assert (out.result["rows"], out.result["truncated"]) == ([], True)


def test_run_sql_keeps_a_result_at_the_character_limit(ctx: ToolContext) -> None:
    rows = [["x" * (RESULT_CHAR_LIMIT - 4)]]
    base = _base(responder=lambda sql: QueryResult(columns=["s"], rows=rows))
    out = _registry(base).dispatch("run_sql", {"sql": "SELECT s"}, ctx)
    assert (out.result["rows"], out.result["truncated"]) == (rows, False)


def test_run_sql_enforces_read_only_and_row_limit(ctx: ToolContext) -> None:
    rows = [[i] for i in range(ROW_LIMIT + 50)]
    base = _base(responder=lambda sql: QueryResult(columns=["n"], rows=rows))
    registry = _registry(base)
    out = registry.dispatch("run_sql", {"sql": "SELECT n"}, ctx)
    assert out.error is None
    assert out.result["row_count"] == ROW_LIMIT
    assert out.result["truncated"] is True
    assert out.meta.rows_returned == ROW_LIMIT
    assert out.meta.truncated is True
    assert out.meta.sql[0].sql == "SELECT n"
    assert out.meta.sql[0].principal == ctx.principal.name
    assert out.meta.sql[0].started_at is not None
    denied = registry.dispatch("run_sql", {"sql": "DROP TABLE x"}, ctx)
    assert denied.error is not None
    assert "only SELECT" in denied.error
    backend = base.backend
    assert isinstance(backend, FakeSqlBackend)
    assert [sql for _, sql in backend.calls] == ["SELECT n"]
    assert backend.calls[0][0] == ctx.principal.name


def test_run_sql_reports_platform_errors(ctx: ToolContext) -> None:
    registry = _registry(_base(fail_with="PERMISSION_DENIED on ic_goal"))
    out = registry.dispatch("run_sql", {"sql": "SELECT * FROM ic_goal"}, ctx)
    assert out.error == "PERMISSION_DENIED on ic_goal"
    assert out.meta.sql[0].error == out.error


def test_list_and_describe(ctx: ToolContext) -> None:
    registry = _registry(_base())
    tables = registry.dispatch("list_tables", {}, ctx).result
    names = [t["table_name"] for t in tables]
    assert names == ["pharma_demo.raw_3p.rxt_wkly", "supply_demo.dbo.bom"]
    out = registry.dispatch("describe_table", {"table": "supply_demo.dbo.bom"}, ctx)
    assert out.error is None
    assert out.result["columns"][0]["column_name"] == "PARENT_MATERIAL_ID"
    assert out.meta.sql[0].sql == "SELECT * FROM supply_demo.dbo.bom LIMIT 3"
    missing = registry.dispatch("describe_table", {"table": "nope"}, ctx)
    assert missing.error is not None


def test_base_tools_take_no_platform_and_keep_their_names() -> None:
    assert list(BASE_TOOL_SCHEMAS) == ["list_tables", "describe_table", "run_sql"]
    for name, (_, schema) in BASE_TOOL_SCHEMAS.items():
        assert "platform" not in schema["properties"], name
        assert "platform" not in schema["required"], name
    assert set(BASE_TOOL_SCHEMAS["run_sql"].input_schema["properties"]) == {"sql"}


def test_both_catalogs_are_listed_and_described_by_their_lower_case_names(
    root: Path, ctx: ToolContext
) -> None:
    path = root / "contracts/tables.json"
    entries = json.loads(path.read_text())["tables"]
    expected = {(e.get("federated_name") or e["fq_name"]).lower(): e for e in entries}
    base = BaseTools(TableCatalog.load(path), FakeSqlBackend(Platform.DATABRICKS))
    listed = [t["table_name"] for t in base.list_tables({}, ctx).result]
    assert listed == sorted(expected)
    assert {n.split(".")[0] for n in listed} == {"pharma_demo", "supply_demo"}
    assert all(n.startswith(("pharma_demo.", "supply_demo.dbo.")) for n in listed)
    for name, entry in expected.items():
        out = base.describe_table({"table": name}, ctx)
        assert out.error is None, name
        assert out.result["table"] == name
        assert out.result["comment"] == entry.get("comment"), name
        columns = [(c["column_name"], c["comment"]) for c in out.result["columns"]]
        assert columns == [(c["name"], c.get("comment")) for c in entry["columns"]]
    arms = load_arms_config(root / "eval/config/arms.yaml")
    adapter = GenieAdapter("space", lambda p: FakeGenieClient(), sleep=lambda s: None)
    product = {"table": "pharma_demo.core.product"}
    with_base = [a for a in Arm if arms[a].base_tools]  # G has no base tools
    comments = {
        arm: registry.dispatch("describe_table", product, ctx).result["comment"]
        for arm, registry in _registries(arms, with_base, base, adapter.handler).items()
    }
    frozen = "Product master, one row per 11-digit NDC (no dashes)."
    assert comments == dict.fromkeys(with_base, frozen)


def test_arm_registries_from_config(root: Path, ctx: ToolContext) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    adapter = GenieAdapter("space", lambda p: FakeGenieClient(), sleep=lambda s: None)
    deps = ArmDeps(base=_base(), genie_handler=adapter.handler)
    names = {arm: build_registry(arms[arm], deps).names() for arm in Arm}
    assert names[Arm.WAREHOUSE] == list(BASE_TOOLS)
    n_tools = {p.n_tool for p in TOOL_PAIRS.values()}
    assert set(names[Arm.NEO4J]) == set(BASE_TOOLS) | n_tools
    assert {p.d_tool for p in TOOL_PAIRS.values()} <= set(names[Arm.DATABRICKS])
    n_registry = build_registry(arms[Arm.NEO4J], deps)
    stub = n_registry.dispatch("check_policy", {}, ctx)
    assert stub.error is not None


SEMANTIC_SQL = "SELECT pharma_semantic.tools.check_policy('MARKET_ACCESS', 'x')"


def test_fenced_run_sql_refuses_the_semantic_layer(ctx: ToolContext) -> None:
    databricks = FakeSqlBackend(platform=Platform.DATABRICKS)
    base = BaseTools(dry_run_catalog(), databricks, 3, fence=semantic_fence())
    out = base.run_sql({"sql": SEMANTIC_SQL}, ctx)
    assert out.error == "permission denied: this agent cannot use pharma_semantic"
    assert [(s.sql, s.error) for s in out.meta.sql] == [(SEMANTIC_SQL, out.error)]
    allowed = base.run_sql({"sql": "SELECT 1"}, ctx)
    assert allowed.error is None
    assert databricks.calls == [(ctx.principal.name, "SELECT 1")]


def test_arms_w_n_and_d_get_the_fence(root: Path, ctx: ToolContext) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    adapter = GenieAdapter("space", lambda p: FakeGenieClient(), sleep=lambda s: None)
    registries = _registries(arms, list(Arm), _base(), adapter.handler)
    tool_input = {"sql": SEMANTIC_SQL}
    errors = {
        arm: registry.dispatch("run_sql", tool_input, ctx).error
        for arm, registry in registries.items()
    }
    assert errors[Arm.WAREHOUSE] is not None
    assert errors[Arm.NEO4J] is not None
    assert errors[Arm.DATABRICKS] is not None


def test_stub_returns_c3_error(ctx: ToolContext) -> None:
    arm = ArmConfig(Arm.NEO4J, "neo4j", (ArmToolConfig("get_reference", "stub"),))
    registry = build_registry(arm, ArmDeps(base=_base()))
    spec = registry.specs["get_reference"]
    out = spec.handler({}, ctx)
    assert out.error is not None
    assert STUB_ERROR in out.error


def test_arm_d_without_genie_is_a_config_error() -> None:
    arm = ArmConfig(
        Arm.DATABRICKS, "databricks", (ArmToolConfig("genie_ask", "genie"),)
    )
    with pytest.raises(ConfigError):
        build_registry(arm, ArmDeps(base=_base()))


def test_py_factory_is_loaded() -> None:
    arm = ArmConfig(
        Arm.NEO4J,
        "neo4j",
        (ArmToolConfig("check_policy", "py:pharma_eval.agent.arm_tools:stub_handler"),),
    )
    registry = build_registry(arm, ArmDeps(base=_base()))
    assert "check_policy" in registry.names()


def test_genie_polls_with_backoff_and_returns_sql(ctx: ToolContext) -> None:
    clock = FakeClock()
    client = FakeGenieClient(polls_until_done=4)
    adapter = GenieAdapter(
        "space",
        lambda p: client,
        GenieSettings(timeout_s=60, poll_initial_s=1, poll_max_s=3, poll_backoff=2),
        sleep=clock.sleep,
        clock=clock,
    )
    out = adapter.handler({"question": "TRx by region?", "role": "FIELD_SALES"}, ctx)
    assert out.error is None
    assert clock.sleeps == [1, 2, 3, 3]
    assert out.result["sql"] == [client.sql]
    assert out.meta.sql[0].sql == client.sql
    assert out.meta.sql[0].principal == ctx.principal.name
    assert out.result["rows"] == [["EAST", 10]]


def test_genie_timeout_and_failure_become_tool_errors(ctx: ToolContext) -> None:
    clock = FakeClock()
    slow = GenieAdapter(
        "space",
        lambda p: FakeGenieClient(polls_until_done=1000),
        GenieSettings(timeout_s=5, poll_initial_s=1, poll_max_s=2, poll_backoff=2),
        sleep=clock.sleep,
        clock=clock,
    )
    with pytest.raises(ToolError, match="did not finish"):
        slow.handler(GENIE_INPUT, ctx)
    failed = GenieAdapter(
        "space",
        lambda p: FakeGenieClient(final_status="FAILED"),
        sleep=clock.sleep,
        clock=clock,
    )
    with pytest.raises(ToolError, match="failed"):
        failed.handler(GENIE_INPUT, ctx)


class RecordingGenieClient(FakeGenieClient):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[str] = []

    def start_conversation(self, space_id: str, content: str) -> GenieMessageState:
        self.sent.append(content)
        return super().start_conversation(space_id, content)


def _recording_adapter() -> tuple[GenieAdapter, RecordingGenieClient]:
    client = RecordingGenieClient()
    return GenieAdapter("space", lambda p: client, sleep=lambda s: None), client


def test_genie_ask_puts_the_requester_role_before_the_question(
    ctx: ToolContext,
) -> None:
    adapter, client = _recording_adapter()
    out = adapter.handler(
        {"question": "Which territories grew TRx?", "role": "comp_analyst"}, ctx
    )
    assert out.error is None
    assert client.sent == [
        "Requester role: COMP_ANALYST\n\nWhich territories grew TRx?"
    ]
    assert out.meta.sql[0].principal == ctx.principal.name


def test_genie_ask_rejects_an_unknown_role(ctx: ToolContext) -> None:
    adapter, client = _recording_adapter()
    with pytest.raises(ToolError) as raised:
        adapter.handler({"question": "q", "role": "CEO"}, ctx)
    assert str(raised.value) == (
        "unknown role CEO; known roles: COMMERCIAL_ANALYST, COMP_ANALYST, "
        "FIELD_SALES, MARKET_ACCESS, SUPPLY_PLANNER"
    )
    assert client.sent == []


def test_genie_ask_accepts_the_roles_check_policy_accepts(ctx: ToolContext) -> None:
    adapter, client = _recording_adapter()
    assert list(adapter.roles) == role_names(load_knowledge())
    out = adapter.handler({"question": "q", "role": " commercial_analyst\n"}, ctx)
    assert out.error is None
    assert client.sent == ["Requester role: COMMERCIAL_ANALYST\n\nq"]


def test_genie_ask_requires_a_role(root: Path, ctx: ToolContext) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    adapter, client = _recording_adapter()
    registry = build_registry(
        arms[Arm.GENIE], ArmDeps(base=_base(), genie_handler=adapter.handler)
    )
    schema = registry.specs["genie_ask"].input_schema
    assert schema["required"] == ["question", "role"]
    out = registry.dispatch("genie_ask", {"question": "q"}, ctx)
    assert out.error == "invalid input: 'role' is a required property"
    bad = registry.dispatch("genie_ask", {"question": "q", "role": "CEO"}, ctx)
    assert bad.error is not None
    assert bad.error.startswith("unknown role CEO; known roles: ")
    assert client.sent == []


def test_reference_sets_match_the_knowledge_layer() -> None:
    kb = load_knowledge()
    sets: tuple[ImportedSet | WarehouseSet, ...] = (
        *kb.imported_sets,
        *kb.warehouse_sets,
    )
    names = [s.name for s in sets]
    assert sorted(REFERENCE_SETS) == sorted(names)
    assert len(REFERENCE_SETS) == 11
