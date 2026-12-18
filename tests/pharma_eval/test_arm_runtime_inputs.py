"""docs/b3/briefs/arm-runtime-inputs.md: each arm's setup, system prompt and tool
handlers read no repo file outside that arm's pins [seq M1, M2, S1].

Each trace loads the B3 plan and starts at the real ``cli.open_runner`` on fakes,
with the harness that plan names, so the setup's config reads are traced [seq S1,
review MUST-1]. Only the live seams are stubbed: credentials, the manifest check,
the UC governance check, the model client, and the SQL, Neo4j and Genie
connections. The deployed governance SQL and snapshot.json live under data/, which
``guard.require_data()`` covers. The stub for the first still reads the
hand-written governance SQL, as the live loader does (review SHOULD-1). Then it
builds the arm's system prompt as the runner does and calls every handler in the
arm's registry with an input that reaches its success path [seq M1]. N's graph is
``PairGraph`` over the load plan.

eval/config/arms.yaml is read too, but B3_ARM_PINS in test_tools.py already pins
it, so ``ALREADY_PINNED`` lets the trace read it and keeps it out of RUNTIME_LAYER
(rule 9).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharma_eval.agent.plan import load_plan
from pharma_eval.records import Arm

from .input_trace import traced
from .test_supply_demo_fence import (
    ALREADY_PINNED,
    B3_PLAN,
    RUNTIME_INPUTS,
    runtime_files,
)

TABLE = "pharma_demo.raw_3p.rxt_wkly"
ROLE = "MARKET_ACCESS"
ARGS: dict[str, dict[str, object]] = {
    "list_tables": {},
    "describe_table": {"table": TABLE},
    "run_sql": {"sql": "SELECT 1"},
    "genie_ask": {"question": "TRx by region", "role": ROLE},
    "get_context": {"question": "market share", "role": ROLE},
    "describe_object": {"object": TABLE},
    "query_metric": {"metric": "trx_share_by_market", "role": ROLE},
    "join_path": {"from": "Material", "to": "PackagedProduct"},
    "trace_supply_exposure": {"supplier_id": "SUP-0001"},
    "shortest_bom_path": {"material_id": "MAT-0001", "finished_good": "FG-0001"},
    "get_reference": {"set_name": "supply_contracts"},
    "check_policy": {"tables": [TABLE], "role": ROLE, "purpose": "market share"},
}
"""Each tool's input by its N name; a D tool takes its pair's N input."""
ARM_TRACE = """import dataclasses, sys, types
sys.path.insert(0, os.getcwd())
from pathlib import Path
from pharma_eval.agent import cli
from pharma_eval.warehouse import governance as governance_check
from pharma_eval.agent.arm_adapters import neo_configured
from pharma_eval.agent.config import HarnessConfig
from pharma_eval.agent.fakes import FakeGenieClient, FakeSqlBackend
from pharma_eval.agent.plan import load_plan
from pharma_eval.agent.prompts import system_prompt
from pharma_eval.agent.registry import ToolContext
from pharma_eval.warehouse.sql import QueryResult
from pharma_eval.records import Arm
from pharma_settings.roles import Role
from pharma_semantic.databricks import tools as dbx
from pharma_semantic.shared.tool_contract import TOOL_PAIRS, Platform
arm, args = Arm(sys.argv[1]), json.loads(sys.argv[2])
path = args["join_path"]
def answer(sql):
    if sql == dbx.context_sql():
        names = [t.rpartition(".")[2] for t in dbx.CONTEXT_STORE]
        return QueryResult(["name", "body"], [[n, "[]"] for n in names])
    if sql == dbx.join_paths_sql():
        row = ["p", path["from"], path["to"], "d", None, None, 1, "a.b.c.d"]
        return QueryResult(["path", "f", "t", "d", "x", "m", "o", "s"], [row])
    return QueryResult(["n"], [[1]])
graph = None
if arm is Arm.NEO4J:
    from pharma_semantic.neo4j.build import BuildInputs, build_plan
    from pharma_semantic.neo4j.catalog import ManifestCatalogReader
    from pharma_semantic.shared.knowledge import load_knowledge
    from pharma_semantic.shared.manifest import load_manifest
    from pharma_semantic.shared.reference import load_imported
    from tests.pharma_semantic_shared.cross_layer.sides import PairGraph
    m = load_manifest(Path("tests/pharma_semantic_shared/fixtures/manifest.json"))
    kb = load_knowledge()
    graph = PairGraph(build_plan(BuildInputs(m, kb, ManifestCatalogReader(m),
                                             load_imported(kb))))
backend = FakeSqlBackend(Platform.DATABRICKS, answer)
stubs = {"require_environment": lambda *a: None, "require_env": lambda n: "space",
         "check_manifest": lambda *a, **k: "hash", "model_client": lambda *a, **k: None,
         "resolve_application_ids": lambda p, roles: p, "neo4j_settings": lambda: None,
         "databricks_backend": lambda e: backend, "read_layer_snapshot": lambda *a: "",
         "neo_graph": lambda s, d, w: neo_configured(graph, d, w),
         "export_graph": lambda g: types.SimpleNamespace(sha256="0" * 64),
         "SdkGenieClient": types.SimpleNamespace(
             for_principal=lambda *a: FakeGenieClient())}
for name, stub in stubs.items():
    setattr(cli, name, stub)
def deployed(path):
    governance_check.default_row_filter_exclusions()
governance_check.load_deployed_governance = deployed
governance_check.check_governance = lambda *a: None
HarnessConfig.databricks_endpoint = lambda self: None
HarnessConfig.databricks_host = lambda self: "host"
plan = load_plan(Path(sys.argv[3]))
n_of = {p.d_tool: p.n_tool for p in TOOL_PAIRS.values()}
called, errors = [], {}
with cli.open_runner(plan, [arm], [], "2026-09-30") as runner:
    system_prompt(runner.arm_prompts[arm], runner.as_of, arms_config=runner.arms_config)
    registry = runner.registries[arm]
    for name, spec in registry.specs.items():
        def handler(i, c, spec=spec):
            called.append(spec.name)
            return spec.handler(i, c)
        registry.specs[name] = dataclasses.replace(spec, handler=handler)
    ctx = ToolContext("t", "Q", Role(ROLE), runner.principals[Role(ROLE)])
    for name in registry.names():
        out = registry.dispatch(name, args[n_of.get(name, name)], ctx)
        if out.error is not None:
            errors[name] = out.error
_out = {"names": registry.names(), "called": called, "errors": errors}
""".replace("ROLE", repr(ROLE))


def _inputs(opened: set[str]) -> set[str]:
    """The traced reads less code, the fakes under tests/ and data/."""
    skip = (".venv/", "tests/", "data/")
    return {
        p
        for p in opened
        if not p.startswith(skip)
        and not p.endswith((".py", ".pyc"))
        and "__pycache__" not in p.split("/")
    }


# Arm S runs on Snowflake only, and this trace runs the B3 plan on Databricks.
# Arm S has no runtime pin yet.
@pytest.mark.parametrize("arm", [a for a in Arm if a is not Arm.SNOWFLAKE])
def test_each_arm_reads_no_repo_file_outside_its_pins(root: Path, arm: Arm) -> None:
    """Rules 1, 3, 4, 8 and 9. Every handler the registry holds is called and
    returns no error, and every read falls inside the arm's pinned globs."""
    opened, out = traced(root, ARM_TRACE, arm.value, json.dumps(ARGS), B3_PLAN)
    assert isinstance(out, dict)
    assert out["names"] and sorted(out["called"]) == sorted(out["names"])
    assert out["errors"] == {}
    inputs = _inputs(opened)
    harness = load_plan(root / B3_PLAN).harness.as_posix()
    assert {"contracts/tables.json", B3_PLAN, harness} <= inputs
    allowed = set(runtime_files(root, RUNTIME_INPUTS[arm])) | ALREADY_PINNED
    assert sorted(inputs - allowed) == []
