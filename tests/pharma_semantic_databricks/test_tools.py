"""Arm D tools: input shapes, the C3 envelope and the SQL they run."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.prompts import system_prompt
from pharma_eval.records import Arm
from pharma_eval.warehouse.sql_guard import check_read_only, semantic_fence
from pharma_semantic.databricks import tools
from pharma_semantic.databricks.common import (
    CERTIFICATION_TAG,
    JOIN_PATHS_FUNCTION,
    METRICS_SCHEMA,
    TOOLS_SCHEMA,
    uc_table,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.functions import compile_functions
from pharma_semantic.databricks.joins import join_edges
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.knowledge_schema import ColumnFacts
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.tags_constraints import FACTS
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    ARM_N_TOOL_SCHEMAS,
    ROW_LIMIT,
    TIMEOUT_S,
    TOOL_PAIRS,
    Platform,
)
from pharma_settings.resources import DEFAULT_NAMES

REPO = Path(__file__).resolve().parents[2]
ARMS = REPO / "eval" / "config" / "arms.yaml"
# The arms B2 ran: the sha256 of each system prompt and of each arms.yaml entry
# as canonical JSON, taken before the B3 arms were added.
B2_ARM_PINS = {
    Arm.WAREHOUSE: (
        "2bd16ce315b7831784a05ef1b9115cfdf5fda5faad6b3adb9fe9921c8684ab61",
        "13e0c9806492431478c648d0a468c2e581e800376ea6ad609786ac394291cf5c",
    ),
}
# Contract 3.9 drops D and N from the pins: B3 changes their served text. B2's
# hashes were D (3d9e302e4d927badd0568d0320c960222bfe90ac8718a9914614337b743c37fb,
# 3bf39611b45025ee8a818cc89a20227c5d597879016be2aa3d700d6317dc5437) and N
# (d72e1a71c02cbd5bf8f6461d2547c4b35db70b51f487db271ed9fad33744131f,
# cfc173b3bbbd9e78bec51e384e44ea31467f0f96204a7820ff66edf90fd125a7).
# B3's arms, taken at b3 ba63b9bf per docs/b3/briefs/arm-pins.md. H-07 moved K's
# prompt pin (was a4f3e06f...): its K text holds the metric specs.
B3_ARM_PINS = {
    Arm.WAREHOUSE: (
        "2bd16ce315b7831784a05ef1b9115cfdf5fda5faad6b3adb9fe9921c8684ab61",
        "13e0c9806492431478c648d0a468c2e581e800376ea6ad609786ac394291cf5c",
    ),
    Arm.KNOWLEDGE: (
        "3b986aa9865508cb3f48bd4b9348c33bc2b59f0a58a981b74479fa549250f49c",
        "649759f15a446eb55a64a5545a6c552d25d303001d09cc263d6e32d43b1e22bf",
    ),
    Arm.DATABRICKS: (
        "e9cc53ecc91401bfc48dfe6f0510aefe35d8c59485beeea0fa8b093de2f241f9",
        "31b1ac3573de65fb7288350b4a2af128d587d58ac5cb17d318ca2801ebe179de",
    ),
    Arm.NEO4J: (
        "86c544e9b1238f6433396773d91b05c995de19ac7e937bc8b313d8dd08831c3a",
        "aeb2c626671bda694883fe75a703611d4861c90ec22f1e804c3d06834835a96b",
    ),
    Arm.GENIE: (
        "c3b5a3610fdd65df017e262a7e4dbc28c9b311a37f1c2fbb93f1cf026ef7b335",
        "4596b3746ac10d37dab98ab71a361670f10216aaaac68069e917c175391f4c6b",
    ),
}

ACCOUNT = "pharma_demo.core.account"
PRESCRIBER = "pharma_demo.core.prescriber"
TERRITORY = "pharma_demo.core.territory"
METRIC = f"{METRICS_SCHEMA}.paid_rate"
CERTIFIED = f"{TOOLS_SCHEMA}.trace_supply_exposure"
P2_KEYS = (
    *("object", "type", "comment", "warehouse_comment", "tags", "columns"),
    *("constraints", "definition", "parameters", "found", "truncated"),
)
"""Contract revision 3, "P2"."""
UC_VALUES = ("MANAGED", "FOREIGN", "METRIC_VIEW", "STRING", "YES")
MANAGED, FOREIGN, METRIC_VIEW, STRING, YES = UC_VALUES

_REL = "table_catalog table_schema table_name"
_TAG = "catalog_name schema_name table_name"
_FN = "specific_catalog specific_schema specific_name"
_CON = "constraint_catalog constraint_schema constraint_name"
UC_SCHEMA = {
    "tables": f"{_REL} table_type comment",
    "columns": f"{_REL} column_name full_data_type comment is_nullable "
    "ordinal_position",
    "table_tags": f"{_TAG} tag_name tag_value",
    "column_tags": f"{_TAG} column_name tag_name tag_value",
    "table_constraints": f"{_REL} constraint_name constraint_type",
    "views": f"{_REL} view_definition",
    "routines": f"{_FN} routine_name full_data_type comment routine_definition",
    "parameters": f"{_FN} parameter_name full_data_type comment parameter_default "
    "ordinal_position",
    "referential_constraints": f"{_CON} unique_constraint_catalog "
    "unique_constraint_schema unique_constraint_name",
    "key_column_usage": f"{_CON} {_REL} column_name ordinal_position "
    "position_in_unique_constraint",
}
CONSTRAINT = re.compile(
    r"ALTER TABLE (\S+) ADD CONSTRAINT (\w+) (PRIMARY KEY|FOREIGN KEY) "
    r"\(`(\w+)`\)(?: REFERENCES (\S+))?;"
)


class FakeError(Exception):
    pass


@dataclass
class Rows:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False


@dataclass
class Principal:
    name: str


@dataclass
class Ctx:
    principal: Principal = field(default_factory=lambda: Principal("sp-supply-planner"))


@dataclass
class FakeExecutor:
    result: Rows = field(default_factory=lambda: Rows(["a"], [[1]]))
    fail: str | None = None
    calls: list[tuple[str, Any, int, int]] = field(default_factory=list)
    parameters: list[Mapping[str, object] | None] = field(default_factory=list)
    """The ``parameters`` of each call, beside ``calls``."""

    def execute(
        self,
        sql: str,
        principal: Any,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        self.calls.append((sql, principal, max_rows, timeout_s))
        self.parameters.append(parameters)
        if self.fail:
            raise FakeError(self.fail)
        return self.result


@dataclass
class UcExecutor:
    con: duckdb.DuckDBPyConnection
    calls: list[str] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: Any,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> Rows:
        self.calls.append(sql)
        cur = self.con.execute(sql.replace("system.information_schema.", "uc."))
        return Rows([d[0] for d in cur.description], [list(r) for r in cur.fetchall()])


@pytest.fixture(scope="module")
def uc(compiled: Path) -> UcExecutor:
    meta = json.loads((compiled / "uc_metadata.json").read_text())
    rows: dict[str, list[tuple[Any, ...]]] = {table: [] for table in UC_SCHEMA}
    for t in meta["tables"]:
        parts = t["uc_name"].split(".")
        foreign = parts[0] == DEFAULT_NAMES.foreign_catalog
        kind, comment = (FOREIGN, None) if foreign else (MANAGED, t["comment"])
        rows["tables"].append((*parts, kind, comment))
        for i, (col, text) in enumerate(t["columns"].items(), 1):
            col_comment = None if foreign else text
            rows["columns"].append((*parts, col, STRING, col_comment, YES, i))
    for q in tools.certified_queries().values():  # dbx-layer-11 rule 8
        routine = (*TOOLS_SCHEMA.split("."), q.name, q.name, "TABLE", None, q.text)
        rows["routines"].append(routine)
    for path in sorted((compiled / "metric_views").glob("*.yaml")):
        view = (*METRICS_SCHEMA.split("."), path.stem)
        text = path.read_text()
        rows["tables"].append((*view, METRIC_VIEW, yaml.safe_load(text)["comment"]))
        rows["views"].append((*view, text))
    tags = [(n, CERTIFICATION_TAG, v) for n, v in meta["certification"].items()]
    tags += [(n, k, v) for n, kv in meta["policy_tags"].items() for k, v in kv.items()]
    domains = meta["domains"]
    tags += [(n, d["tag_key"], None) for d in domains for n in _domain_objects(d)]
    for name, key, value in tags:
        table = "table_tags" if name.count(".") == 2 else "column_tags"
        rows[table].append((*name.split("."), key, value))
    pks: dict[str, tuple[str, ...]] = {}
    sql = (compiled / "sql" / "20_constraints.sql").read_text()
    for table, name, kind, col, ref in CONSTRAINT.findall(sql):
        parts = table.split(".")
        rows["table_constraints"].append((*parts, name, kind))
        usage = (*parts[:2], name, *parts, col, 1, 1 if ref else None)
        rows["key_column_usage"].append(usage)
        if ref:
            rows["referential_constraints"].append((*parts[:2], name, *pks[ref]))
        else:
            pks[table] = (*parts[:2], name)
    con = duckdb.connect()
    con.execute("CREATE SCHEMA uc")
    for table, cols in UC_SCHEMA.items():
        types = [f"{c} {'INT' if 'position' in c else 'VARCHAR'}" for c in cols.split()]
        con.execute(f"CREATE TABLE uc.{table} ({', '.join(types)})")
        insert = f"INSERT INTO uc.{table} VALUES ({', '.join('?' * len(types))})"  # noqa: S608 - names from UC_SCHEMA
        if rows[table]:
            con.executemany(insert, rows[table])
    return UcExecutor(con)


def _domain_objects(domain: dict[str, Any]) -> list[str]:
    return [*domain["tables"], *domain["metric_views"]]


def _arm_d_tools() -> dict[str, str | None]:
    arms = yaml.safe_load(ARMS.read_text())["arms"]["D"]["tools"]
    return {t["name"]: t.get("mirrors") for t in arms}


def test_tool_names_are_the_contract_pairs() -> None:
    """arms-wire rule 6: every pair's D tool, P3 and P4 included, has a handler."""
    pairs = [p.d_tool for p in TOOL_PAIRS.values()]
    handlers = tools.DatabricksTools(FakeExecutor()).handlers()
    assert sorted(tools.TOOL_NAMES) == sorted(handlers)
    assert sorted(tools.TOOL_NAMES) == sorted(pairs)


@pytest.mark.parametrize(
    ("name", "tool_input", "error"),
    [
        ("uc_join_path", {"from": "a"}, "to is required"),
        ("uc_join_path", {"from": "a", "to": "b", "x": 1}, "unknown input fields: x"),
        ("uc_query_metric", {"metric": "m"}, "role"),
    ],
)
def test_p3_and_p4_handlers_check_the_contract_inputs(
    name: str, tool_input: dict[str, Any], error: str
) -> None:
    """arms-wire rule 6: tool_handler serves P3 and P4, and an input error runs
    nothing."""
    executor = FakeExecutor()
    tools.configure(executor, (FakeError,))
    try:
        out = tools.tool_handler(name)(tool_input, Ctx())
    finally:
        tools._configured = None
    assert error in str(out.error)
    assert executor.calls == []


def test_tool_names_match_the_harness_arm_d_tools() -> None:
    for tool in tools.MIRRORED:
        assert _arm_d_tools()[tool.tool] == tool.function


@pytest.mark.parametrize("pair", ["P5", "P6"])
def test_p5_and_p6_call_sql_the_certified_query_text(pair: str) -> None:
    """arms-wire rule 7, contract 3.1 "P5 and P6 sql" [seq 3.1 S1]."""
    for shape in (TOOL_PAIRS[pair].d, TOOL_PAIRS[pair].n):
        assert shape.description.endswith(" and sql, the certified query text.")


@pytest.mark.parametrize("tool", tools.MIRRORED, ids=lambda t: t.tool)
def test_mirrored_inputs_match_the_tool_schema(tool: tools.MirroredTool) -> None:
    shape = ARM_D_FIXED_TOOL_SCHEMAS.get(tool.tool) or ARM_N_TOOL_SCHEMAS[tool.function]
    schema = shape.input_schema
    assert [p.name for p in tool.params] == list(schema["properties"])
    assert {p.name for p in tool.params if p.required} == set(schema["required"])
    for p in tool.params:
        assert p.json_type == schema["properties"][p.name]["type"]


def test_mirrored_tools_match_the_compiled_functions(ctx: BuildContext) -> None:
    compiled = {
        f.name: f for f in compile_functions(ctx, join_edges(ctx.kb, ctx.catalog))
    }
    assert {t.function for t in tools.MIRRORED} == set(compiled)
    for tool in tools.MIRRORED:
        fn = compiled[tool.function]
        assert fn.fq_name == tool.fq_function
        assert [(p.name, p.required, p.json_type) for p in fn.params] == [
            (p.name, p.required, p.json_type) for p in tool.params
        ]


def test_mirrored_call_records_principal_and_start_time() -> None:
    executor = FakeExecutor(Rows(["finding", "decision"], [["summary", "allow"]], True))
    handlers = tools.DatabricksTools(executor, (FakeError,)).handlers()
    out = handlers["uc_check_policy"](
        {
            "tables": ["pharma_demo.raw_3p.pathpt_lvl"],
            "role": "MARKET_ACCESS",
            "purpose": "x",
        },
        Ctx(),
    )
    assert out.error is None
    sql, principal, max_rows, timeout_s = executor.calls[0]
    assert sql == (
        "SELECT * FROM pharma_semantic.tools.check_policy("
        "ARRAY('pharma_demo.raw_3p.pathpt_lvl'), 'MARKET_ACCESS', 'x')"
    )
    assert principal.name == "sp-supply-planner"
    assert (max_rows, timeout_s) == (ROW_LIMIT, TIMEOUT_S)
    assert out.result["rows"] == [{"finding": "summary", "decision": "allow"}]
    assert out.meta.platform == Platform.DATABRICKS
    assert out.meta.truncated is True
    assert out.meta.rows_returned == 1
    [stmt] = out.meta.sql
    assert stmt.principal == "sp-supply-planner"
    assert stmt.started_at and stmt.started_at.endswith("+00:00")
    assert stmt.sql == sql
    assert stmt.rows_returned == 1


def test_optional_inputs_become_null() -> None:
    """Revision 3.1, "P5 and P6 inputs": a typed NULL parameter."""
    executor = FakeExecutor()
    handlers = tools.DatabricksTools(executor).handlers()
    handlers["uc_trace_supply_exposure"]({"supplier_id": "SUP-014"}, Ctx())
    assert executor.calls[0][0].endswith(
        "trace_supply_exposure("
        "CAST(:supplier_id AS STRING), CAST(:material_id AS STRING))"
    )
    assert executor.parameters == [{"supplier_id": "SUP-014", "material_id": None}]


def test_reference_inputs_never_enter_the_sql() -> None:
    """Contract 3.1 and 3.8 [seq 3.1 M1, seq S1]: an unknown set runs no SQL,
    and a known set and its key go as named parameters."""
    executor = FakeExecutor()
    handlers = tools.DatabricksTools(executor).handlers()
    out = handlers["uc_get_reference"]({"set_name": "x' OR 1=1 --"}, Ctx())
    assert out.error is not None and out.error.startswith("unknown reference set")
    assert not executor.calls
    key = "x' OR 1=1 --"
    handlers["uc_get_reference"]({"set_name": "lead_times", "key": key}, Ctx())
    [(sql, *_)] = executor.calls
    check_read_only(sql)
    assert "OR 1=1" not in sql
    assert sql.endswith(
        "get_reference(CAST(:set_name AS STRING), CAST(:key AS STRING))"
    )
    assert executor.parameters == [{"set_name": "lead_times", "key": key}]


def test_failed_statement_is_recorded() -> None:
    executor = FakeExecutor(fail="PERMISSION_DENIED")
    handlers = tools.DatabricksTools(executor, (FakeError,)).handlers()
    out = handlers["uc_shortest_bom_path"](
        {"material_id": "RM-221", "finished_good": "FG-1001"}, Ctx()
    )
    assert out.result is None
    assert out.error == "PERMISSION_DENIED"
    [stmt] = out.meta.sql
    assert stmt.error == "PERMISSION_DENIED"
    assert stmt.principal == "sp-supply-planner"
    assert stmt.started_at
    assert "error" in out.to_dict()


@pytest.mark.parametrize(
    ("name", "tool_input", "match"),
    [
        ("uc_shortest_bom_path", {"material_id": "RM-221"}, ""),
        ("uc_shortest_bom_path", {"material_id": "", "finished_good": "F"}, "required"),
        ("uc_trace_supply_exposure", {"supplier_id": ""}, "supplier_id is required"),
        ("uc_get_reference", {"set_name": 3}, "input 'set_name' must be a string"),
        ("uc_get_reference", {"set_name": "lead_times", "x": 1}, "unknown input"),
        ("uc_check_policy", {"tables": "t", "role": "r", "purpose": "p"}, ""),
        ("uc_trace_supply_exposure", {"supplier_id": "S", "extra": 1}, ""),
        ("uc_describe_object", {"object": " "}, "object is required"),
        ("uc_describe_object", {"object": 3}, "object must be a string"),
        ("uc_get_context", {"role": "R"}, "question is required"),
        ("uc_get_context", {"question": "", "role": "R"}, "question is required"),
        ("uc_get_context", {"question": "Q"}, "role is required"),
        ("uc_get_context", {"question": "Q", "role": "R", "focus": "F"}, "strings"),
        ("uc_get_context", {"objects": [ACCOUNT]}, "unknown input fields: objects"),
    ],
)
def test_bad_input_returns_an_error_without_sql(
    name: str, tool_input: dict[str, Any], match: str
) -> None:
    executor = FakeExecutor()
    out = tools.DatabricksTools(executor).handlers()[name](tool_input, Ctx())
    assert out.error is not None and match in out.error, out.error
    assert out.result is None
    assert not executor.calls
    assert out.meta.sql == []


def test_every_tool_sql_passes_the_harness_guard() -> None:
    executor = FakeExecutor(Rows(["table_type"], []))
    handlers = tools.DatabricksTools(executor).handlers()
    for obj in (METRIC, "supply_demo.dbo.bom", CERTIFIED):
        handlers["uc_describe_object"]({"object": obj}, Ctx())
    handlers["uc_trace_supply_exposure"]({"supplier_id": "SUP-014"}, Ctx())
    handlers["uc_shortest_bom_path"]({"material_id": "a", "finished_good": "b"}, Ctx())
    handlers["uc_get_reference"]({"set_name": "lead_times", "key": "API"}, Ctx())
    handlers["uc_check_policy"]({"tables": [], "role": "r", "purpose": "p"}, Ctx())
    assert len(executor.calls) == 7
    for sql, *_ in executor.calls:
        check_read_only(sql)


def _describe(executor: Any, obj: str) -> dict[str, Any]:
    out = tools.DatabricksTools(executor).uc_describe_object({"object": obj}, Ctx())
    assert out.error is None, out.error
    result: dict[str, Any] = out.result
    return result


@pytest.mark.parametrize(
    ("obj", "kind"),
    [
        ("PHARMA_DEMO.Core.Prescriber", "TABLE"),
        ("supply_demo.dbo.BOM", "TABLE"),
        (METRIC.upper(), "METRIC"),
        (CERTIFIED, "CERTIFIED_QUERY"),
    ],
)
def test_p2_has_the_revision_3_keys_and_types(
    uc: UcExecutor, obj: str, kind: str
) -> None:
    """Contract revision 3, "P2": the eleven keys, found without regard to case.
    Revision 3.1: no ``docs_unavailable`` or ``return_type``, and D's UC types
    map to TABLE, METRIC or CERTIFIED_QUERY."""
    result = _describe(uc, obj)
    assert tuple(result) == P2_KEYS
    assert (result["found"], result["type"]) == (True, kind)
    assert result["object"] == obj.lower()


@pytest.mark.parametrize(
    "obj",
    [
        f"{METRICS_SCHEMA}.paid_rate_rep_v1",
        "pharma_demo.core.not_in_knowledge",
        "core.account",
        "a.b.c; DROP TABLE x",
    ],
)
def test_p2_of_an_unknown_name_is_not_found_and_runs_no_sql(obj: str) -> None:
    """Contract revision 3, "P2": an unknown name gives ``found: false``, not an
    error. "Unratified metrics": no tool serves ``paid_rate_rep_v1``."""
    executor = FakeExecutor()
    assert _describe(executor, obj) == {
        **dict.fromkeys(P2_KEYS),
        **{"object": obj, "tags": {}, "columns": [], "constraints": []},
        **{"parameters": [], "found": False, "truncated": False},
    }
    assert executor.calls == []


@pytest.mark.parametrize(
    ("obj", "rows"), [(PRESCRIBER, []), (METRIC, [[MANAGED]]), (CERTIFIED, [])]
)
def test_p2_of_a_name_uc_does_not_hold_as_that_type_is_not_found(
    obj: str, rows: list[list[Any]]
) -> None:
    """Contract revision 3.1, "P2 type": D reads only the object's UC type, never
    a live UC comment [revision 3, seq S1]. A missing object, or one of another
    type, is not found."""
    executor = FakeExecutor(Rows(["table_type"], rows))
    result = _describe(executor, obj)
    assert (result["found"], result["object"]) == (False, obj)
    [(sql, *_)] = executor.calls
    assert f"= '{obj.rpartition('.')[2]}'" in sql and "comment" not in sql
    check_read_only(sql)


def test_p2_of_every_table_is_n_s_p2(uc: UcExecutor, arm_n: NeoTools) -> None:
    """Contract revisions 3, 3.1, 3.6 and 3.8: a table's and a column's
    ``comment`` is the curated description, else the frozen ``tables.json``
    comment, ``warehouse_comment`` is the ``warehouse_metadata.yaml`` comment
    when it differs, the columns follow ``tables.json`` with lane A's facts,
    and the tags and constraints are the shared ones. N's ``describe_object``
    gives the same after the name mapping. The fixture manifest N reads holds
    other column types, so the types are checked against ``tables.json``."""
    frozen = json.loads((REPO / "contracts" / "tables.json").read_text())
    for table in frozen["tables"]:
        d = _describe(uc, uc_table(table["fq_name"]))
        n = arm_n.describe_object({"object": table["fq_name"]}).result
        want = [(c["name"], c["type"], c["nullable"]) for c in table["columns"]]
        assert [(c["name"], c.pop("type"), c["nullable"]) for c in d["columns"]] == want
        for c in n["columns"]:
            del c["type"]
        for key in n["constraints"]:
            key["references"] = key["references"] and uc_table(key["references"])
        assert d == n | {"object": uc_table(n["object"])}, table["fq_name"]
    account = _describe(uc, ACCOUNT)
    assert account["warehouse_comment"] not in (None, account["comment"])


def test_p2_serves_a_column_s_lane_a_facts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Contract revision 3, "Output shapes": a column has lane A's
    ``allowed_values``, ``unit`` and ``status`` when the shared knowledge
    declares them, and not otherwise (dbx-layer-11 review SHOULD 1). No
    committed table declares a fact yet, so the knowledge is patched."""
    kb = load_knowledge()
    facts = ColumnFacts(allowed_values=("A", "B"), unit="USD", status="certified")
    patched = tuple(
        replace(d, facts={"account_id": facts}) if d.table == ACCOUNT else d
        for d in kb.table_descriptions
    )
    monkeypatch.setattr(
        tools, "load_knowledge", lambda: replace(kb, table_descriptions=patched)
    )
    result = _describe(FakeExecutor(Rows(["table_type"], [[MANAGED]])), ACCOUNT)
    by_name = {c["name"]: c for c in result["columns"]}
    served = {k: by_name["account_id"].get(k) for k in FACTS}
    assert served == {
        "allowed_values": ["A", "B"],
        "unit": "USD",
        "status": "certified",
    }
    assert not set(FACTS) & set(by_name["account_nm"])


def test_p2_of_a_metric_or_certified_query_is_its_shared_spec(uc: UcExecutor) -> None:
    """Contract revisions 3 and 3.1: a metric's ``definition`` is its shared
    spec's measure, not its metric view YAML, with its certification tag. A
    certified query's ``definition`` is its shared SQL text and ``parameters``
    holds ``{name, type, required}`` from the shared input schema."""
    metric = _describe(uc, METRIC)
    assert metric["comment"] == load_knowledge().metrics()["paid_rate"].description
    assert metric["definition"] == load_metric_specs("2024-06-01")["paid_rate"].measure
    assert metric["tags"] == {CERTIFICATION_TAG: "certified"}
    query = tools.certified_query("trace_supply_exposure")
    certified = _describe(uc, CERTIFIED)
    assert certified["comment"] == query.description
    assert certified["definition"] == query.text
    assert certified["parameters"] == [
        {"name": "supplier_id", "type": "string", "required": True},
        {"name": "material_id", "type": "string", "required": False},
    ]
    assert (metric["parameters"], certified["tags"]) == ([], {})
    for result in (metric, certified):
        assert (result["columns"], result["constraints"]) == ([], [])
        assert result["warehouse_comment"] is None


def test_p2_tags_and_constraints_are_the_shared_ones(uc: UcExecutor) -> None:
    """Contract revision 3.1, "P2 tags and constraints", in N's shape (b3
    c36fbb16): the exact knowledge name, found case-free, gives the shared
    tags and keys. ``object`` and each ``references`` are D's UC names
    through ``uc_table`` (steps.md "Lane C round 4 review")."""
    result = _describe(uc, "PHARMA_DEMO.Core.Prescriber")
    assert result["object"] == PRESCRIBER
    assert result["tags"] == {CERTIFICATION_TAG: "certified"}
    assert result["constraints"] == [
        {"type": "PRIMARY KEY", "columns": ["prscrbr_me"], "references": None},
        {"type": "FOREIGN KEY", "columns": ["account_id"], "references": ACCOUNT},
        {"type": "FOREIGN KEY", "columns": ["terr_id"], "references": TERRITORY},
    ]
    patients = _describe(uc, "pharma_demo.raw_3p.pathpt_lvl")
    assert patients["tags"] == {
        "pharma_policy_pol_dua_01": "deny",
        "pharma_policy_pol_phi_02": "mask",
    }
    tagged = {c["name"]: c["tags"] for c in patients["columns"] if c["tags"]}
    assert tagged == {"pat_key": {"pharma_policy_pol_phi_02": "mask"}}
    assert patients["constraints"] == []


def test_p2_names_are_the_run_s_uc_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """steps.md "Lane C round 4 review": D names ``object`` and each
    ``references`` in the run's UC catalogs."""
    monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "bench_data")
    executor = FakeExecutor(Rows(["table_type"], [[MANAGED]]))
    result = _describe(executor, "bench_data.core.prescriber")
    assert "table_catalog = 'bench_data'" in executor.calls[0][0]
    assert result["object"] == "bench_data.core.prescriber"
    references = [c["references"] for c in result["constraints"]]
    assert references == [None, "bench_data.core.account", "bench_data.core.territory"]


def test_p2_lookup_lets_a_table_win_and_refuses_a_case_clash() -> None:
    """Contract revision 3, "P2": a table wins a tie. dbx-layer-4 review NIT 2:
    two names of one kind that differ only in case raise, so neither hides
    the other."""
    named = [(0, "c.s.Account", "c.s.Account"), (1, "C.S.account", "account")]
    assert tools.p2_lookup(named) == {"c.s.account": (0, "c.s.Account", "c.s.Account")}
    clash = [(1, "m.s.paid_rate", "paid_rate"), (1, "m.s.Paid_Rate", "Paid_Rate")]
    with pytest.raises(ValueError, match="differ only in case: paid_rate, Paid_Rate"):
        tools.p2_lookup(clash)


def _linked(paths: list[set[str]], start: str, end: str) -> bool:
    """Whether approved paths, each given as the tables its steps read, link
    ``start`` to ``end`` alone or in a chain without a repeat: consecutive
    paths share a table. The walk reads only the YAML, never P4."""
    seen, todo = {start}, [start]
    while todo:
        table = todo.pop()
        for tables in paths:
            if table in tables and (new := tables - seen):
                seen |= new
                todo.extend(new)
    return end in seen


def test_linked_walks_a_chain_and_refuses_unlinked_tables() -> None:
    """The chain step decides: ``a`` reaches ``c`` only through ``b``."""
    paths = [{"a", "b"}, {"b", "c"}, {"x", "y"}]
    assert _linked(paths, "a", "c") and _linked(paths, "c", "a")
    assert not _linked(paths, "a", "x")
    assert not _linked(paths, "a", "lonely") and not _linked(paths, "lonely", "a")


def test_p2_names_are_usable_by_run_sql_uc_describe_and_uc_join_path(
    uc: UcExecutor, compiled: Path, plan: dict[str, Any], ctx: BuildContext
) -> None:
    """Contract revision 3.6, "P2 names usable": for every FK in the plan, each
    ``object`` and ``references`` name D's P2 gives is a table name D's
    ``run_sql`` accepts and ``uc_describe_object`` finds under the same name, and
    ``uc_join_path`` links the two. P4 is skipped only for an FK whose tables
    no approved path in ``join_paths.yaml`` links, alone or in a chain, and
    that skip set is exactly the four FKs N's test asserts (steps.md "P4 skip
    set"). When single approved paths read both tables, P4 finds them
    directly: ``chained`` is false and every such path is among the results
    (contract 3.6, seq's SHOULD)."""
    from .test_join_path import DuckExecutor  # noqa: PLC0415 - it imports this module

    meta = json.loads((compiled / "uc_metadata.json").read_text())
    fks = meta["constraints"]["foreign_keys"]
    steps = [s["sql"] for s in plan["steps"] if s["section"] == "constraints"]
    assert fks and len(fks) == sum(" FOREIGN KEY (" in s for s in steps)
    fence = semantic_fence()
    functions = (compiled / "sql" / "60_functions.sql").read_text(encoding="utf-8")
    head = f"CREATE OR REPLACE FUNCTION {JOIN_PATHS_FUNCTION}("
    [create] = [s for s in functions.split(";\n") if head in s]
    body = create.split("\nRETURN\n", 1)[1].rstrip().rstrip(";")
    p4 = tools.DatabricksTools(DuckExecutor(body))
    paths = ctx.kb.join_paths
    reads = [{s.rpartition(".")[0].casefold() for s in p.steps} for p in paths]
    skipped = set()
    for fk in fks:
        p2 = _describe(uc, fk["table"])
        refs = [c["references"] for c in p2["constraints"] if c["references"]]
        assert fk["references"] in refs, fk
        for name in [p2["object"], *refs]:
            sql = f"SELECT * FROM {name} LIMIT 1"  # noqa: S608 - names from D's P2
            check_read_only(sql)
            assert fence.refusal(sql) is None, name
            again = _describe(uc, name)
            assert again["found"] and again["object"] == name, name
        if not _linked(reads, fk["table"].casefold(), fk["references"].casefold()):
            short = [n.split(".", 1)[1] for n in (fk["table"], fk["references"])]
            skipped.add(f"{short[0]}.{fk['column']} -> {short[1]}")
            continue
        tool_input = {"from": p2["object"], "to": fk["references"]}
        out = p4.uc_join_path(tool_input, Ctx())
        assert out.error is None and out.result["paths"], (tool_input, out.error)
        ends = {fk["table"].casefold(), fk["references"].casefold()}
        if direct := {p.name for p, t in zip(paths, reads, strict=True) if ends <= t}:
            found = {p["name"] for p in out.result["paths"]}
            assert out.result["chained"] is False and direct <= found, tool_input
    assert skipped == {
        "core.prescriber.terr_id -> core.territory",
        "raw_3p.clmlns_adj.plan_id -> core.payer_spine",
        "raw_3p.clmlns_adj.prod_ndc11 -> core.product",
        "raw_3p.rxt_wkly.prod_ndc11 -> core.product",
    }


def test_factory_without_executor_returns_an_error() -> None:
    tools._configured = None
    out = tools.tool_handler("uc_describe_object")({"object": "a.b.c"}, Ctx())
    assert out.error and "no Databricks executor" in out.error


def test_factory_uses_the_configured_executor() -> None:
    executor = FakeExecutor()
    tools.configure(executor, (FakeError,))
    try:
        out = tools.tool_handler("uc_get_reference")({"set_name": "lead_times"}, Ctx())
    finally:
        tools._configured = None
    assert out.error is None
    assert executor.calls


def test_factory_rejects_unknown_names() -> None:
    with pytest.raises(KeyError):
        tools.tool_handler("genie_ask")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _unplatformed(entry: dict[str, Any]) -> dict[str, Any]:
    """An arms.yaml entry without platforms, which SF-002 added after the pins."""
    return {k: v for k, v in entry.items() if k != "platforms"}


def test_the_b2_arms_are_pinned() -> None:
    arms, entries = load_arms_config(ARMS), yaml.safe_load(ARMS.read_text())["arms"]
    pins = {
        arm: (
            _sha256(system_prompt(arms[arm].prompt)),
            _sha256(json.dumps(_unplatformed(entries[arm]), sort_keys=True)),
        )
        for arm in B2_ARM_PINS
    }
    assert pins == B2_ARM_PINS


def test_the_b3_arms_are_pinned() -> None:
    arms, entries = load_arms_config(ARMS), yaml.safe_load(ARMS.read_text())["arms"]
    pins = {
        arm: (
            _sha256(system_prompt(arms[arm].prompt)),
            _sha256(json.dumps(_unplatformed(entries[arm]), sort_keys=True)),
        )
        for arm in B3_ARM_PINS
    }
    assert pins == B3_ARM_PINS
    assert set(entries) == set(arms)
    assert set(B3_ARM_PINS) == set(arms) - {Arm.SNOWFLAKE}  # S is not in B3
