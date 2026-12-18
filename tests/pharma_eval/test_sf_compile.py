"""pharma-sf compile: the Snowflake semantic layer [snowflake.md step 7.1].

The committed copy in semantic/snowflake/compiled is built from the shared manifest
fixture and a catalog frozen from the SF-031 fixtures. Nothing connects to Snowflake.
"""

# ruff: noqa: S608  (the test builds SELECTs from the layer to check them)

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import duckdb
import pytest
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify

from pharma_eval.sf import cli
from pharma_eval.sf.catalog import freeze_catalog
from pharma_eval.sf.compile import (
    COMPILED_DIR,
    CompiledLayer,
    CompileError,
    compile_layer,
    write_layer,
)
from pharma_eval.sf.layer_names import SCHEMA
from pharma_eval.sf.plan import load_plan
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql_guard import semantic_fence
from pharma_infra.core.context import subprocess_shell
from pharma_semantic.neo4j.tool_policy import normalize_table_name
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import REPO_DIR

from .test_sf_catalog import DATABASE, _backend

MANIFEST = REPO_DIR / "tests/pharma_semantic_shared/fixtures/manifest.json"
LAYER = f"{DATABASE}.{SCHEMA}"
NAME = re.compile(rf"{DATABASE}\.([A-Z0-9_]+)\.([A-Za-z0-9_]+)")
UNRATIFIED = "PAID_RATE_REP_V1"


@pytest.fixture
def catalog(tmp_path: Path, principal: Principal) -> Path:
    path = tmp_path / "tables.snowflake.native.json"
    path.write_text(freeze_catalog(_backend(), principal, DATABASE).text, "utf-8")
    return path


@pytest.fixture
def layer(catalog: Path) -> CompiledLayer:
    return compile_layer(MANIFEST, catalog, DATABASE)


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_two_compiles_write_the_same_bytes(catalog: Path, tmp_path: Path) -> None:
    for out in ("first", "second"):
        argv = ["compile", "--manifest", str(MANIFEST), "--catalog", str(catalog)]
        assert cli.main([*argv, "--out", str(tmp_path / out)]) == 0
    assert _tree(tmp_path / "first") == _tree(tmp_path / "second")


def test_compile_without_agent_or_evaluator(catalog: Path, tmp_path: Path) -> None:
    """Compile through the public CLI in a fresh interpreter with no credentials."""
    empty = tmp_path / "empty.env"
    empty.touch()
    out = tmp_path / "isolated"
    script = """
import sys
for package in ("agent", "scoring", "records", "evaluation", "graph"):
    sys.modules["pharma_eval." + package] = None
from pharma_eval.sf.cli import main
from pharma_eval.sf.deploy import prepare
from pharma_eval.sf.preflight import layer_objects
from pharma_eval.warehouse_names import COMMITTED_DATABASE
from pharma_eval.questions import Question
from pharma_settings.roles import Role
from pathlib import Path
from typing import get_type_hints
assert get_type_hints(Question)["role"] is Role
assert main(sys.argv[1:]) == 0
out = Path(sys.argv[-1])
assert prepare(out, COMMITTED_DATABASE).plan.statements
assert layer_objects(out, COMMITTED_DATABASE).functions
"""
    result = subprocess_shell(
        [
            sys.executable,
            "-c",
            script,
            "compile",
            "--manifest",
            str(MANIFEST),
            "--catalog",
            str(catalog),
            "--out",
            str(out),
        ],
        {"PHARMA_ENV_FILE": str(empty), "HOME": str(tmp_path)},
        capture=True,
    )
    assert result.returncode == 0, result.stderr
    assert (out / "deploy_plan.json").read_bytes() == (
        COMPILED_DIR / "deploy_plan.json"
    ).read_bytes()


def test_a_plan_for_another_database_never_names_the_committed_one(
    catalog: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The committed name is another user's database [scripts/snowflake_setup.py]."""
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "PHARMA_BENCH")
    argv = ["compile", "--manifest", str(MANIFEST), "--catalog", str(catalog)]

    assert cli.main([*argv, "--out", str(tmp_path / "out")]) == 0

    files = _tree(tmp_path / "out")
    assert b"PHARMA_BENCH." in files["deploy_plan.json"]
    assert [n for n, d in files.items() if DATABASE.encode() in d.upper()] == []


def test_the_committed_copy_is_a_fresh_build(
    layer: CompiledLayer, tmp_path: Path
) -> None:
    write_layer(layer, tmp_path / "out")
    committed = _tree(COMPILED_DIR)
    committed.pop("snapshot.json", None)  # a deploy of this copy writes it
    assert _tree(tmp_path / "out") == committed


def test_a_recompile_removes_an_old_snapshot(
    layer: CompiledLayer, tmp_path: Path
) -> None:
    (tmp_path / "snapshot.json").write_text("{}")
    write_layer(layer, tmp_path)
    assert not (tmp_path / "snapshot.json").exists()


def test_the_plan_loads_and_runs_in_phase_order(
    layer: CompiledLayer, tmp_path: Path
) -> None:
    write_layer(layer, tmp_path)
    plan = load_plan(tmp_path / "deploy_plan.json")
    assert plan == layer.plan
    order = ["build", "metadata", "governance"]
    phases = [order.index(s.phase) for s in plan.statements]
    assert phases == sorted(phases) and set(phases) == {0, 1, 2}
    for statement in plan.statements:
        assert statement.sql + ";\n" in layer.files[statement.file]


def _catalog_schema(catalog: Path) -> dict[str, dict[str, str]]:
    tables: list[dict[str, Any]] = json.loads(catalog.read_text("utf-8"))["tables"]
    return {t["fq_name"]: {c["name"]: c["type"] for c in t["columns"]} for t in tables}


def _check(query: exp.Expr, schema: dict[str, dict[str, str]]) -> exp.Expr:
    """Raise if query names a column that no table in schema has."""
    nested: dict[str, Any] = {}
    for name, columns in schema.items():
        db, namespace, table = name.split(".")
        nested.setdefault(db, {}).setdefault(namespace, {})[table] = columns
    for used in query.find_all(exp.Table):
        if used.db:
            assert f"{used.catalog}.{used.db}.{used.name}".upper() in schema
    return qualify(query.copy(), schema=nested, dialect="snowflake", identify=False)


def _check_statement(sql: str, schema: dict[str, dict[str, str]]) -> None:
    """Check the columns sql reads, and add the table or view it makes to schema."""
    if found := re.match(r"CREATE OR REPLACE VIEW (\S+) COMMENT.*?\nAS\n", sql):
        query = sqlglot.parse_one(sql[found.end() :], read="snowflake")
        query = _check(query, schema)  # expands the star of a filtered view
        assert isinstance(query, exp.Query)
        schema[found[1]] = {n.upper(): "TEXT" for n in query.named_selects}
    elif found := re.match(r"CREATE OR REPLACE TABLE (\S+) \((.*)\)", sql):
        schema[found[1]] = dict(re.findall(r'"(\w+)" (\w+)', found[2]))
    elif sql.startswith("CREATE OR REPLACE SEMANTIC VIEW"):
        base = re.search(r"metric_rows AS ([A-Z0-9_.]+)", sql)
        assert base
        clause = r"^  metric_rows\.\w+ AS (.+?) (?:WITH SYNONYMS|COMMENT) = "
        for expr in re.findall(clause, sql, re.M | re.S):
            select = f"SELECT {expr} FROM {base[1]} AS metric_rows"
            _check(sqlglot.parse_one(select, read="snowflake"), schema)
    elif "\nAS\n$$\n" in sql:
        body = sql.split("\nAS\n$$\n")[1].split("\n$$", maxsplit=1)[0]
        body = re.sub(r"\bp_[a-z_]+\b", "NULL", body)
        _check(sqlglot.parse_one(body, read="snowflake"), schema)


def test_every_table_and_column_exists(layer: CompiledLayer, catalog: Path) -> None:
    schema = _catalog_schema(catalog)
    created: set[str] = set()
    made = r"CREATE [A-Z ]*?(?:TABLE|VIEW|FUNCTION|TAG|SCHEMA) (?:IF NOT EXISTS )?"
    for statement in layer.plan.statements:
        _check_statement(statement.sql, schema)
        if found := re.match(made + r"([A-Z0-9_.]+)", statement.sql):
            created.add(found[1])

    # Every three or four part name, in any statement, is in the catalog or created.
    for statement in layer.plan.statements:
        for schema_name, table in NAME.findall(statement.sql):
            fq = f"{DATABASE}.{schema_name}.{table}"
            assert fq in schema or fq in created, (fq, statement.name)
        if found := re.match(r"COMMENT ON COLUMN (\S+)\.(\w+) IS", statement.sql):
            assert found[2] in schema[found[1]], statement.name
        column = r"ALTER (?:TABLE|VIEW) (\S+) ALTER COLUMN (\w+) "
        if found := re.match(column, statement.sql):
            assert found[2] in schema[found[1]], statement.name


def test_the_two_secure_views_get_view_statements(layer: CompiledLayer) -> None:
    """Snowflake refuses the TABLE forms on a view."""
    sql = [s.sql for s in layer.plan.statements if s.phase == "metadata"]
    for name in ("CORE.IC_GOAL", "RAW_3P.PATHPT_LVL"):
        view = re.escape(f"{DATABASE}.{name}")
        refused = rf"(COMMENT ON TABLE|COMMENT ON COLUMN|ALTER TABLE) {view}\b"
        assert [s for s in sql if re.match(refused, s)] == []
        assert [s for s in sql if re.match(rf"COMMENT ON VIEW {view} IS ", s)]
        column = rf"ALTER VIEW {view} ALTER COLUMN \w+ "
        assert [s for s in sql if re.match(column + "COMMENT ", s)]
        assert [s for s in sql if re.match(rf"ALTER VIEW {view} SET TAG ", s)]
    policy = r"(MASKING|ROW ACCESS) POLIC|GOV_MASK|GOV_FILTER"
    assert [s.sql for s in layer.plan.statements if re.search(policy, s.sql)] == []


def test_no_databricks_or_fabric_name_is_left(layer: CompiledLayer) -> None:
    words = ("pharma_demo", "databricks", "fabric", "lakehouse", "dbo.", "unity cat")
    for path, text in layer.files.items():
        assert [w for w in words if w in text.lower()] == [], path


def test_the_layer_serves_the_shared_tools(layer: CompiledLayer) -> None:
    sql = {s.name: s.sql for s in layer.plan.statements if s.phase == "build"}
    for signature in (
        "TRACE_SUPPLY_EXPOSURE(p_supplier_id VARCHAR, "
        "p_material_id VARCHAR DEFAULT NULL)",
        "SHORTEST_BOM_PATH(p_material_id VARCHAR, p_finished_good VARCHAR)",
        "GET_REFERENCE(p_set_name VARCHAR, p_key VARCHAR DEFAULT NULL)",
        "CHECK_POLICY(p_tables ARRAY, p_role VARCHAR, p_purpose VARCHAR)",
        "TABLE_DOCS(p_object_name VARCHAR)",
        "CONTEXT_STORE()",
        "JOIN_PATHS()",
    ):
        name = f"{LAYER}.{signature.split('(')[0]}"
        assert f"CREATE OR REPLACE FUNCTION {LAYER}.{signature}" in sql[name]
    grants = "\n".join(s.sql for s in layer.plan.statements if s.phase == "governance")
    assert f"SEMANTIC VIEW {LAYER}.PAID_RATE TO" in grants
    assert f"{LAYER}.{UNRATIFIED}" in sql and UNRATIFIED not in grants
    assert f"{LAYER}.PRIOR_DECISIONS" in sql


POLICY_TABLE_NAMES = (
    "raw_3p.pathpt_lvl",
    " `raw_3p`.`pathpt_lvl` ",
    '"SUPPLY_DEMO"."dbo"."BOM"',
    "[dbo].[SUPPLIER]",
    "raw_3p . pathpt_lvl",
    "raw_3p\t.\r\npathpt_lvl\n",
    "supply_demo . dbo . bom",
    "\traw_3p.pathpt_lvl\r",
    "\u00a0raw_3p.pathpt_lvl",
    "raw_3p.pathpt_lvl\u2003",
    "raw_3p.\u3000pathpt_lvl",
    "a..b",
    "",
)


def test_check_policy_reads_a_table_name_as_arm_n_does() -> None:
    """The committed CHECK_POLICY join, run in DuckDB, gives normalize_table_name."""
    # The SQL holds a raw carriage return, which read_text reads as a line end.
    text = (COMPILED_DIR / "30_functions.sql").read_bytes().decode("utf-8")
    [join] = re.findall(r"kt\.alias = (.+)$", text, re.MULTILINE)
    select = f"SELECT {join} FROM (SELECT CAST(? AS VARCHAR) AS requested) AS r"
    sql = sqlglot.transpile(select, read="snowflake", write="duckdb")[0]
    with duckdb.connect() as con:
        for name in POLICY_TABLE_NAMES:
            [(got,)] = con.execute(sql, [name]).fetchall()
            assert got == normalize_table_name(name), repr(name)


def test_the_layer_is_granted_to_the_layer_reader_alone(
    layer: CompiledLayer,
) -> None:
    """Arms W, K and N hold PHARMA_DATA_READER, so it reaches nothing here."""
    sql = [s.sql for s in layer.plan.statements]
    granted = [s for s in sql if s.startswith("GRANT ")]
    assert granted
    assert all(s.endswith(" TO ROLE PHARMA_LAYER_READER") for s in granted)
    # An account deployed before this has the old usage grant on the schema.
    revoke = f"REVOKE USAGE ON SCHEMA {LAYER} FROM ROLE PHARMA_DATA_READER"
    assert [s for s in sql if s.startswith("REVOKE ")] == [revoke]


def test_the_fence_refuses_the_layer_schema() -> None:
    """Arms W and N may not read the layer. The fence knows the schema by name."""
    fence = semantic_fence(platform=Platform.SNOWFLAKE)
    assert fence.refusal(f"SELECT * FROM TABLE({LAYER}.CONTEXT_STORE())") is not None


def test_a_table_the_catalog_lacks_stops_the_compile(catalog: Path) -> None:
    data = json.loads(catalog.read_text("utf-8"))
    data["tables"] = [t for t in data["tables"] if t["name"] != "PRODUCT"]
    catalog.write_text(json.dumps(data), "utf-8")
    with pytest.raises(CompileError, match=r"CORE\.PRODUCT"):
        compile_layer(MANIFEST, catalog, DATABASE)
