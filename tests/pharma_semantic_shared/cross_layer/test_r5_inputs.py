"""r5-inputs rules 2 to 4: D's and N's handlers reach the same input on every
R5 call [seq M3], P5 and P6 give the same rows over DuckDB [seq S1], and no
arm reads the values file."""

from __future__ import annotations

import json
import subprocess  # noqa: TID251 - rule 4 probes a fresh interpreter
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp

from pharma_semantic.databricks import tools
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.tool_contract import ToolResult

from ...pharma_semantic_databricks.test_tools import Ctx, Rows
from ...scripts.test_r5_calls import Call, Values, r5, values  # noqa: F401
from .sides import ROLE, NSide, _function_body, _run_cut

ROOT = Path(__file__).resolve().parents[3]
OPS = {exp.EQ: "=", exp.NEQ: "!=", exp.LT: "<", exp.LTE: "<=", exp.GT: ">"}
OPS[exp.GTE] = ">="
Filter = tuple[str, str, object]
Reached = dict[str, object] | tuple[str, list[str], list[Filter]]


@dataclass
class Backend:
    """A side's warehouse: keeps each statement and its parameters, and with a
    store runs D's compiled function ``body``, or the statement, on it.
    sides.StoreRunner keeps no parameters and runs only the statement given."""

    store: duckdb.DuckDBPyConnection | None = None
    body: str | None = None
    ran: list[tuple[str, dict[str, object]]] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: object,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        self.ran.append((sql, dict(parameters or {})))
        if self.store is None:
            return Rows([], [])
        return _run_cut(self.store, self.body or sql, parameters or {}, max_rows)


def _p3(sql: str, bound: Mapping[str, object], exprs: Mapping[str, str]) -> Reached:
    """A P3 statement as its metric, dimensions and filters, each filter's
    expression mapped back to the dimension that declares it."""
    tree = sqlglot.parse_one(sql, read="databricks")
    *dims, metric = (e.alias_or_name for e in tree.expressions)
    where = tree.args.get("where")
    filters: list[Filter] = [
        (exprs.get(t.this.sql(), t.this.name), OPS[type(t)], bound[p.name])
        for t in (where.find_all(*OPS) if where else ())
        if isinstance(p := t.expression, exp.Placeholder)
    ]
    return metric, dims, filters


def _expected(call: Call) -> Reached:
    given = call.input
    if call.pair != "P3":
        inputs = tools.certified_query(call.n_tool).inputs
        return {k: given.get(k) or None for k in inputs}
    filters: list[Filter] = [
        (f["column"], f["op"], v if isinstance(v := f["value"], str) else json.dumps(v))
        for f in given.get("filters", [])
    ]
    return given["metric"], given.get("dimensions", []), filters


def _reached(call: Call, ran: Backend, out: ToolResult) -> Reached:
    assert out.error is None, (call.id, out.error)
    [(sql, bound)] = ran.ran
    if call.pair != "P3":
        return bound
    dims = load_metric_specs("2000-01-01")[call.input["metric"]].dimensions
    exprs = {sqlglot.parse_one(d.expr, read="databricks").sql(): d.name for d in dims}
    return _p3(sql, bound, exprs)


def _calls(picked: Values) -> list[Call]:
    """The generated calls, then P5 with its optional input empty and missing."""
    calls: list[Call] = r5.r5_calls(
        load_metric_specs("2000-01-01"), load_certified(), picked
    )
    p5 = next(c for c in calls if c.pair == "P5")
    blank = p5.input | {"material_id": ""}
    missing = {"supplier_id": p5.input["supplier_id"]}
    for name, given in (("blank", blank), ("missing", missing)):
        calls.append(r5.R5Call(f"P5 {name}", "P5", p5.d_tool, p5.n_tool, given))
    return calls


def test_d_and_n_reach_the_same_input_on_every_call(
    values: Values,  # noqa: F811
    n_side: NSide,
) -> None:
    """seq M3: on recording fakes, each of the 32 calls reaches the same
    normalised input on both sides, the call's own. An empty and a missing
    optional P5 input are both a NULL on both sides."""
    calls = _calls(values)
    assert len(calls) == 32 + 2
    for call in calls:
        given = call.input | ({"role": ROLE} if call.pair == "P3" else {})
        d_ran, n_ran = Backend(), Backend()
        d = tools.DatabricksTools(d_ran).handlers()[call.d_tool](dict(given), Ctx())
        neo = NeoTools(n_side.graph, warehouse=Warehouse(n_ran, ()))
        n = neo.warehouse_registry()[call.n_tool](dict(given), Ctx())
        reached = _reached(call, d_ran, d), _reached(call, n_ran, n)
        assert reached[0] == reached[1] == _expected(call), call.id


def test_p5_p6_rows_are_equal_over_duckdb(
    values: Values,  # noqa: F811
    data_dir: Path,
    compiled: Path,
    n_side: NSide,
) -> None:
    """seq S1, should: the generated P5 and P6 calls on the seed-42 data in
    DuckDB give the same, non-empty rows through D's compiled function and N's
    node text. P5 without a material is left out: its example_path and
    via_material differ between two runs of the same side."""
    store = r5.seeded(data_dir)
    generated: list[Call] = r5.r5_calls({}, load_certified(), values)
    assert [c.pair for c in generated] == ["P5", "P6"]
    for call in generated:
        body = _function_body(compiled, call.n_tool)
        [tool] = [t for t in tools.MIRRORED if t.tool == call.d_tool]
        d = tools.DatabricksTools(Backend(store, body)).mirrored(tool)
        n = replace(n_side, store=store).tools.warehouse_registry()[call.n_tool]
        d_out, n_out = d(dict(call.input), Ctx()), n(dict(call.input), Ctx())
        assert d_out.error is None, (call.id, d_out.error)
        assert n_out.error is None, (call.id, n_out.error)
        assert d_out.result["rows"] == n_out.result["rows"] != [], call.id


PROBE = """
import json, os, sys
opened = []
sys.addaudithook(lambda e, a: opened.append(str(a[0])) if e == "open" else None)
from pathlib import Path
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.fakes import FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.prompts import system_prompt
from pharma_semantic.shared.tool_contract import Platform
arms = load_arms_config(Path("eval/config/arms.yaml"))
base = BaseTools(dry_run_catalog(), FakeSqlBackend(Platform.DATABRICKS))
for registry in _registries(arms, list(arms), base, lambda i, c: None).values():
    json.dumps(registry.definitions())
os.environ["SNOWFLAKE_DATABASE"] = "NEO4J_FIELD_SEMANTIC_PHARMA"
for arm in arms.values():  # min picks Databricks where an arm lists both
    system_prompt(arm.prompt, warehouse_source=min(arm.platforms))
files = [getattr(m, "__file__", None) or "" for m in list(sys.modules.values())]
print(json.dumps({"opened": opened, "modules": files}))
"""


def test_no_arm_registry_prompt_or_description_reads_the_values_file() -> None:
    """Rule 4: building every arm's registry, tool descriptions and system prompt
    opens nothing under runs-local/ and imports no r5_calls; no source file or
    arms.yaml names either."""
    run = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROBE],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    seen = json.loads(run.stdout)
    assert any(p.endswith("arms.yaml") for p in seen["opened"])
    assert not [p for p in seen["opened"] if "runs-local" in p or "r5-values" in p]
    assert not [f for f in seen["modules"] if f.endswith("r5_calls.py")]
    sources = [*(ROOT / "src").rglob("*.py"), ROOT / "eval/config/arms.yaml"]
    text = {p: p.read_text(encoding="utf-8") for p in sources}
    assert not [p for p, t in text.items() if "r5_calls" in t or "r5-values" in t]
