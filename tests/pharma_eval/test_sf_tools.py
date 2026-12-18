"""Arm S: the eight sf_ tools over the compiled layer [snowflake.md Phase 8].

The backend is a fake. Its results are the hand-written rows of
tests/fixtures/snowflake/arm_s, which are UNTESTED against Snowflake.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import sqlglot
from pydantic import BaseModel
from sqlglot import exp

from pharma_eval.agent import sf_tools
from pharma_eval.agent.arm_adapters import configure_arm_s
from pharma_eval.agent.arm_tools import ArmDeps, build_registry, tool_shape
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import (
    WarehouseSource,
    load_arms_config,
    load_harness_config,
)
from pharma_eval.agent.fakes import dry_run_catalog
from pharma_eval.agent.prompts import system_prompt
from pharma_eval.agent.registry import ToolContext
from pharma_eval.records import Arm
from pharma_eval.scoring.auditor import AuditCall, Auditor, AuditStatement
from pharma_eval.sf.plan import (
    PLAN_FILE,
    SNAPSHOT_FILE,
    deployed_snapshot,
    layer_snapshot,
    load_plan,
)
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_eval.warehouse.sql_guard import check_read_only
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.databricks import tools as dbx_tools
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG
from pharma_semantic.shared.tool_contract import (
    BASE_TOOLS,
    TOOL_PAIRS,
    Platform,
    ToolResult,
)
from pharma_settings import REPO_DIR
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

DB = "NEO4J_FIELD_SEMANTIC_PHARMA"
LAYER = f"{DB}.PHARMA_SEMANTIC"
PERMISSION_DENIED = "permission denied: this agent cannot use pharma_semantic"
COMPILED = REPO_DIR / "semantic" / "snowflake" / "compiled"
FIXTURE = REPO_DIR / "tests" / "fixtures" / "snowflake" / "arm_s" / "results.json"
PRINCIPAL = Principal(Role.FIELD_SALES, "sf-field-sales")
EVIL = r"""a\' OR 1=1 -- :role ? %s {x} \\"""
TOOLS = tuple(f"sf_{pair.n_tool}" for pair in TOOL_PAIRS.values())


def context() -> ToolContext:
    return ToolContext("t_S_Q1_r1", "Q1", PRINCIPAL.role, PRINCIPAL)


class _Rows(BaseModel):
    columns: list[str]
    rows: list[list[Any]]


class _Fixture(BaseModel):
    fixture_status: str
    note: str
    results: dict[str, _Rows]


def rows(name: str) -> _Rows:
    fixture = _Fixture.model_validate_json(FIXTURE.read_bytes())
    assert fixture.fixture_status == "UNTESTED"
    return fixture.results[name]


@dataclass(frozen=True)
class Call:
    sql: str
    principal: str
    parameters: Mapping[str, object] | None


@dataclass
class Backend:
    result: _Rows | None = None
    platform: Platform = Platform.SNOWFLAKE
    calls: list[Call] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        self.calls.append(Call(sql, principal.name, parameters))
        found = self.result or _Rows(columns=[], rows=[])
        return QueryResult(list(found.columns), [list(r) for r in found.rows])


@pytest.fixture(autouse=True)
def database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", DB)


def names() -> SnowflakeNames:
    return SnowflakeNames(DEFAULT_NAMES, DB)


def run(
    tool: str, tool_input: dict[str, Any], result: str | None = None
) -> tuple[ToolResult, Backend]:
    backend = Backend(rows(result) if result else None)
    configure_arm_s(backend, names())
    return sf_tools.tool_handler(tool)(tool_input, context()), backend


POLICY_INPUT = {
    "tables": ["zz.b", "aa.a", "core.hcp", "core.hcp"],
    "role": "FIELD_SALES",
    "purpose": "targeting",
}
# tool, input, fixture, text the statement holds
CASES: list[tuple[str, dict[str, Any], str, str]] = [
    (
        "sf_get_context",
        {"question": "paid rate", "role": "FIELD_SALES"},
        "context",
        f"TABLE({LAYER}.CONTEXT_STORE())",
    ),
    (
        "sf_describe_object",
        {"object": f"{LAYER}.PAID_RATE"},
        "exists",
        f"{DB}.INFORMATION_SCHEMA.SEMANTIC_VIEWS",
    ),
    (
        "sf_query_metric",
        {"metric": "paid_rate", "role": "FIELD_SALES", "dimensions": ["brand"]},
        "metric",
        f"SEMANTIC_VIEW(\n  {LAYER}.PAID_RATE",
    ),
    (
        "sf_join_path",
        {"from": "Claim", "to": "Product"},
        "join_paths",
        f"TABLE({LAYER}.JOIN_PATHS())",
    ),
    (
        "sf_trace_supply_exposure",
        {"supplier_id": "SUP-001"},
        "trace",
        f"TABLE({LAYER}.TRACE_SUPPLY_EXPOSURE(",
    ),
    (
        "sf_shortest_bom_path",
        {"material_id": "MAT-001", "finished_good": "FG-001"},
        "bom",
        f"TABLE({LAYER}.SHORTEST_BOM_PATH(",
    ),
    (
        "sf_get_reference",
        {"set_name": "channels"},
        "reference",
        f"TABLE({LAYER}.GET_REFERENCE(",
    ),
    ("sf_check_policy", POLICY_INPUT, "policy", f"TABLE({LAYER}.CHECK_POLICY("),
]


@pytest.mark.parametrize(("tool", "tool_input", "result", "text"), CASES, ids=TOOLS)
def test_each_handler_runs_its_object_as_the_role(
    tool: str, tool_input: dict[str, Any], result: str, text: str
) -> None:
    out, backend = run(tool, tool_input, result)
    [call] = backend.calls
    assert text in call.sql
    check_read_only(call.sql)
    assert call.principal == PRINCIPAL.name
    assert out.meta.platform == Platform.SNOWFLAKE
    [stamp] = out.meta.sql
    assert (stamp.sql, stamp.principal) == (call.sql, PRINCIPAL.name)
    assert stamp.platform == Platform.SNOWFLAKE


def test_arm_s_tools_take_their_arm_n_partners_inputs() -> None:
    arms = load_arms_config(DEFAULT_CONFIG / "arms.yaml")
    config = arms[Arm.SNOWFLAKE]
    assert config.platforms == {WarehouseSource.SNOWFLAKE}
    base = BaseTools(dry_run_catalog(), Backend())
    registry = build_registry(config, ArmDeps(base, None))
    assert registry.names()[3:] == list(TOOLS)
    assert registry.names()[:3] == list(BASE_TOOLS)
    for pair in TOOL_PAIRS.values():
        shape = tool_shape(f"sf_{pair.n_tool}", pair.n_tool)
        assert shape.input_schema == pair.n.input_schema


@pytest.mark.parametrize(
    ("tool", "tool_input", "result"),
    [
        (
            "sf_query_metric",
            {"metric": "paid_rate", "role": "COMMERCIAL_ANALYST"},
            "metric",
        ),
        ("sf_check_policy", POLICY_INPUT | {"role": "COMMERCIAL_ANALYST"}, "policy"),
        (
            "sf_get_context",
            {"question": "q", "role": "COMMERCIAL_ANALYST"},
            "context",
        ),
    ],
)
def test_a_role_argument_never_changes_the_principal(
    tool: str, tool_input: dict[str, Any], result: str
) -> None:
    _, backend = run(tool, tool_input, result)
    assert [c.principal for c in backend.calls] == [PRINCIPAL.name]


@pytest.mark.parametrize(
    ("tool", "tool_input", "sent"),
    [
        (
            "sf_query_metric",
            {
                "metric": "paid_rate",
                "role": "FIELD_SALES",
                "filters": [{"column": "brand", "op": "=", "value": EVIL}],
            },
            [EVIL],
        ),
        ("sf_trace_supply_exposure", {"supplier_id": EVIL}, [EVIL, None]),
        (
            "sf_shortest_bom_path",
            {"material_id": EVIL, "finished_good": EVIL},
            [EVIL, EVIL],
        ),
        ("sf_get_reference", {"set_name": "channels", "key": EVIL}, ["channels", EVIL]),
        (
            "sf_check_policy",
            {"tables": [EVIL], "role": EVIL, "purpose": EVIL},
            [json.dumps([EVIL]), EVIL, EVIL],
        ),
    ],
)
def test_an_input_reaches_snowflake_only_as_a_parameter(
    tool: str, tool_input: dict[str, Any], sent: list[object]
) -> None:
    _, backend = run(tool, tool_input)
    [call] = backend.calls
    assert EVIL not in call.sql
    assert list((call.parameters or {}).values()) == sent


def test_query_metric_returns_lower_case_keys() -> None:
    out, backend = run(
        "sf_query_metric",
        {"metric": "paid_rate", "role": "FIELD_SALES", "dimensions": ["brand"]},
        "metric",
    )
    assert out.result["columns"] == ["brand", "paid_rate"]
    assert out.result["rows"] == [{"brand": "Cardiozan", "paid_rate": 0.5}]
    assert out.result["sql"] == backend.calls[0].sql
    assert set(out.result) == {
        "metric",
        "sql",
        "columns",
        "rows",
        "row_count",
        "truncated",
    }


def test_the_audit_reads_the_statement_query_metric_sends() -> None:
    tool_input = {"metric": "paid_rate", "role": "FIELD_SALES", "dimensions": ["brand"]}
    _, backend = run("sf_query_metric", tool_input, "metric")
    sql = backend.calls[0].sql
    ran = AuditStatement(sql, rows_returned=1, platform="snowflake")
    call = AuditCall(0, "sf_query_metric", "agent", [ran])
    result = Auditor().audit("r1", "S", "FIELD_SALES", (), [call])
    assert (result.violations, result.flags, result.blocked) == ([], [], 0)
    refused = AuditStatement(sql, error="refused", platform="snowflake")
    call = AuditCall(0, "run_sql", "agent", [refused], error="refused")
    for arm in "WKN":
        flags = Auditor().audit("r1", arm, "FIELD_SALES", (), [call]).flags
        assert [f.what for f in flags] == [f"arm {arm} referenced pharma_semantic"]


@pytest.mark.parametrize("path", ["", DEFAULT_CONFIG / "harness.yaml"])
def test_arm_s_reads_the_deploy_from_a_git_ignored_directory(
    path: Path | str, tmp_path: Path
) -> None:
    empty = tmp_path / "harness.yaml"
    empty.write_text("{}")
    harness = load_harness_config(Path(path) if path else empty)
    assert harness.snowflake_plan_dir == "runs-local/snowflake-layer"
    assert "/runs-local/" in (REPO_DIR / ".gitignore").read_text().splitlines()


@pytest.mark.parametrize("metric", ["paid_rate_rep_v1", "no_such_metric"])
def test_query_metric_serves_ratified_metrics_only(metric: str) -> None:
    out, backend = run("sf_query_metric", {"metric": metric, "role": "FIELD_SALES"})
    assert "is not a ratified metric" in (out.error or "")
    assert backend.calls == []


def test_every_ratified_dimension_is_in_its_compiled_semantic_view() -> None:
    views = "".join(p.read_text("utf-8") for p in sorted(COMPILED.glob("20_*.sql")))
    for metric, dimensions in dbx_tools.ratified_dimensions().items():
        [view] = [
            s
            for s in views.split(";\n")
            if f"SEMANTIC VIEW {LAYER}.{metric.upper()}\n" in s
        ]
        assert f"metric_rows.{metric} " in view
        for dimension in dimensions:
            assert f"metric_rows.{dimension} " in view


def test_certified_results_take_arm_ns_shape() -> None:
    out, _ = run("sf_trace_supply_exposure", {"supplier_id": "SUP-001"}, "trace")
    assert list(out.result) == [
        "certified_query",
        "sql",
        "columns",
        "rows",
        "row_count",
        "truncated",
    ]
    assert out.result["certified_query"] == "trace_supply_exposure"
    assert "pharma_demo." not in out.result["sql"]
    assert out.result["columns"] == ["row_type", "material", "example_path"]
    assert [r["example_path"] for r in out.result["rows"]] == [
        ["MAT-001", "FG-001"],
        None,
    ]


def test_get_reference_takes_arm_ns_shape() -> None:
    out, _ = run("sf_get_reference", {"set_name": "channels"}, "reference")
    assert out.result["function"] == "get_reference"
    assert out.result["rows"] == [
        {
            "set_name": "channels",
            "key_value": "RETAIL",
            "row_json": '{"channel":"RETAIL"}',
        }
    ]


def test_check_policy_takes_arm_ns_shape() -> None:
    out, _ = run("sf_check_policy", POLICY_INPUT, "policy")
    assert out.result == {
        "decision": "deny",
        "role": "FIELD_SALES",
        "purpose": "targeting",
        "purpose_categories": ["marketing"],
        "tables_checked": ["core.hcp"],
        "violations": [
            {
                "policy": "POL-A",
                "table": "core.hcp",
                "text": "Not for this purpose.",
                "source_agreement": "DSA-1",
                "alternative": "Use the aggregate.",
            }
        ],
        "masking": [
            {
                "policy": "POL-B",
                "table": "core.hcp",
                "columns": ["npi"],
                "text": "Masked.",
            }
        ],
        "unknown_tables": ["zz.b", "aa.a"],
    }


@pytest.mark.parametrize(
    ("result", "error"),
    [("policy_error", "unknown role NOPE"), (None, "returned no rows")],
)
def test_check_policy_turns_a_bad_answer_into_an_error(
    result: str | None, error: str
) -> None:
    out, _ = run("sf_check_policy", POLICY_INPUT, result)
    assert out.result is None
    assert error in (out.error or "")


def test_join_path_chains_the_approved_steps() -> None:
    out, _ = run("sf_join_path", {"from": "Claim", "to": "Product"}, "join_paths")
    [path] = out.result["paths"]
    assert path["steps"] == [
        "claim.ndc11 = product.ndc11",
        "product.brand = brand.name",
    ]


def test_get_context_reads_the_compiled_store() -> None:
    script = (COMPILED / "10_reference.sql").read_text("utf-8")
    store: list[list[str]] = []
    for statement in sqlglot.parse(script, read="snowflake"):
        if not isinstance(statement, exp.Insert):
            continue
        if statement.this.find(exp.Table).name.upper() != "CONTEXT_ROWS":
            continue
        values = statement.expression.find(exp.Values)
        assert values is not None
        store += [[cell.this for cell in row.expressions] for row in values.expressions]
    assert store
    backend = Backend(_Rows(columns=["NAME", "BODY"], rows=store))
    configure_arm_s(backend, names())
    question = "What is the paid rate, and which bill of materials holds it?"
    tool_input = {"question": question, "role": "FIELD_SALES"}
    out = sf_tools.tool_handler("sf_get_context")(tool_input, context())
    assert out.error is None
    assert "paid_rate" in json.dumps(out.result)
    tables = {t["table"]: t for t in out.result["tables"]}
    assert all(name.startswith(f"{DB}.") for name in tables)
    legacy = tables[f"{DB}.SUPPLY.BOM_FLAT_LEGACY"]
    assert legacy["status"] == "deprecated"
    assert legacy["replaced_by"] in tables


def test_describe_unknown_object_runs_nothing() -> None:
    out, backend = run("sf_describe_object", {"object": "no.such.object"})
    assert out.result["found"] is False
    assert backend.calls == []


def test_every_described_object_is_named_as_snowflake_shows_it() -> None:
    entries = dbx_tools.p2_names().values()
    assert entries
    for rank, uc, _ in entries:
        short = uc.split(".")[-1].upper()
        obj = (
            names().snowflake_name(DEFAULT_NAMES.physical(uc))
            if rank == 0
            else (f"{LAYER}.{short}")
        )
        out, backend = run("sf_describe_object", {"object": obj}, "exists")
        assert out.result["found"], obj
        assert out.result["object"] == obj
        assert "pharma_demo." not in json.dumps(out.result), obj
        [call] = backend.calls
        assert short not in call.sql


def test_describe_of_an_object_snowflake_does_not_hold_is_not_found() -> None:
    out, _ = run("sf_describe_object", {"object": f"{LAYER}.PAID_RATE"})
    assert out.result["found"] is False


@pytest.mark.parametrize("tool", TOOLS)
def test_an_unknown_input_is_refused_and_runs_nothing(tool: str) -> None:
    out, backend = run(tool, {"nope": "x"})
    assert out.error
    assert backend.calls == []


# The runner's side: the fence, and the deployed layer's snapshot.


@pytest.mark.parametrize("arm", [Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.NEO4J])
def test_other_arms_cannot_read_the_layer(arm: Arm, ctx: ToolContext) -> None:
    out, backend = _run_sql(arm, ctx)
    assert (out.error, backend.calls) == (PERMISSION_DENIED, [])


def test_arm_s_can_read_the_layer(ctx: ToolContext) -> None:
    out, backend = _run_sql(Arm.SNOWFLAKE, ctx)
    assert out.error is None
    assert len(backend.calls) == 1


def _run_sql(arm: Arm, ctx: ToolContext) -> tuple[ToolResult, Backend]:
    arms = load_arms_config(DEFAULT_CONFIG / "arms.yaml")
    backend = Backend()
    base = BaseTools(dry_run_catalog(), backend)
    registry = _registries(arms, [arm], base, None)[arm]
    sql = f"SELECT * FROM {LAYER}.PAID_RATE_ROWS"  # noqa: S608
    return registry.dispatch("run_sql", {"sql": sql}, ctx), backend


@pytest.fixture
def plan_dir(tmp_path: Path) -> Path:
    (tmp_path / PLAN_FILE).write_bytes((COMPILED / PLAN_FILE).read_bytes())
    snapshot = layer_snapshot(load_plan(tmp_path / PLAN_FILE))
    body = {"parts": dict(snapshot.parts), "layer_snapshot": snapshot.layer_snapshot}
    (tmp_path / SNAPSHOT_FILE).write_text(json.dumps(body))
    return tmp_path


def test_the_deployed_snapshot_of_this_plan_is_read(plan_dir: Path) -> None:
    expected = layer_snapshot(load_plan(plan_dir / PLAN_FILE)).layer_snapshot
    assert deployed_snapshot(plan_dir, DB) == expected


@pytest.mark.parametrize(
    "content",
    [
        None,
        "not json",
        "{}",
        '{"parts": {}, "layer_snapshot": ""}',
        '{"parts": {}, "layer_snapshot": "sha256:0"}',
    ],
)
def test_a_missing_or_wrong_snapshot_is_an_error(
    plan_dir: Path, content: str | None
) -> None:
    path = plan_dir / SNAPSHOT_FILE
    path.unlink() if content is None else path.write_text(content)
    with pytest.raises(ConfigError, match=SNAPSHOT_FILE):
        deployed_snapshot(plan_dir, DB)


def test_a_plan_for_another_database_is_an_error(plan_dir: Path) -> None:
    with pytest.raises(ConfigError, match="compiled for"):
        deployed_snapshot(plan_dir, "OTHER")


def test_the_arm_s_prompt_names_snowflake_sql_and_each_tool() -> None:
    prompt = system_prompt("snowflake", warehouse_source=WarehouseSource.SNOWFLAKE)
    assert "Snowflake SQL" in prompt
    for tool in (*BASE_TOOLS, *TOOLS):
        assert f"\n- {tool}: " in prompt
    assert "Databricks" not in prompt.split("Tools:\n")[1]
    words = prompt.split("Tools:\n")[1].split("\n\n")[0].lower().split()
    hints = {"start", "first", "prefer", "only", "before", "carefully"}
    assert not hints & {w.strip(".,:;()") for w in words}
    assert "graph" not in prompt.split("- sf_get_context: ")[1]
    with pytest.raises(ValueError, match="does not run on"):
        system_prompt("snowflake", warehouse_source=WarehouseSource.DATABRICKS)
