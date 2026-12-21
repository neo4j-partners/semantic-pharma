"""The native Snowflake knowledge and its graph mappings [snowflake.md step 6.1].

The SQL is checked against ``eval/config/tables.snowflake.json``. Nothing here has run
on a Snowflake account.
"""

from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest
from sqlglot import exp, parse_one
from sqlglot.lineage import lineage
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope
from sqlglot.schema import MappingSchema

from pharma_eval import prompts
from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG, Catalog
from pharma_eval.warehouse_names import COMMITTED_DATABASE
from pharma_semantic.shared.knowledge import REPO_KNOWLEDGE_DIR, KnowledgeError
from pharma_semantic.shared.manifest import Manifest
from pharma_semantic.shared.metric_specs import SharedMetricSpec
from pharma_semantic.shared.native import (
    NATIVE_DIR,
    NativeKnowledge,
    load_native,
    validate_native,
)
from pharma_settings.resources import ResourceNames

AS_OF = "2026-09-30"
# The Databricks K text before this task, so the neutral files and the serving
# code cannot change it unnoticed.
DATABRICKS_K_SHA256 = "151faf4ef2b74a3535a222f0a1fb198158da055a5512507cb4de3860cc1682df"
METRICS = {
    "trx_share_by_market",
    "paid_rate",
    "paid_rate_rep_v1",
    "rejection_rate",
    "rejection_rate_by_group",
    "abandonment_after_rejection",
    "ic_attainment",
    "call_plan_adherence",
    "late_ship_rate",
    "days_of_supply",
    "qualified_supplier_count",
}
TRACES = {"trace_supply_exposure", "shortest_bom_path"}

Reads = dict[str, set[str]]


@pytest.fixture(scope="module")
def native() -> NativeKnowledge:
    return load_native(COMMITTED_DATABASE, AS_OF)


@pytest.fixture(scope="module")
def columns() -> Reads:
    """The catalog's columns by table, upper case as Snowflake shows them."""
    catalog = Catalog.model_validate_json(SNOWFLAKE_CATALOG.read_bytes())
    return {t.fq_name: {c.name.upper() for c in t.columns} for t in catalog.tables}


def _schema(columns: Reads) -> MappingSchema:
    schema = MappingSchema(dialect="snowflake")
    for fq_name, names in columns.items():
        schema.add_table(fq_name, dict.fromkeys(names, "VARCHAR"))
    return schema


def _reads(sql: str, columns: Reads) -> Reads:
    """The tables a query reads, and the columns it reads from each."""
    tree = qualify(
        parse_one(sql, read="snowflake"),
        schema=_schema(columns),
        dialect="snowflake",
    )
    ctes = {cte.alias for cte in tree.find_all(exp.CTE)}
    bare = [t.name for t in tree.find_all(exp.Table) if not t.db and t.name not in ctes]
    assert not bare, f"tables without a schema: {bare}"

    def fq(table: exp.Table) -> str:
        return f"{table.catalog}.{table.db}.{table.name}"

    reads: Reads = {fq(t): set() for t in tree.find_all(exp.Table) if t.db}
    for scope in traverse_scope(tree):
        for column in scope.columns:
            source = scope.sources.get(column.table)
            if isinstance(source, exp.Table) and source.db:
                reads[fq(source)].add(column.name)
    return reads


def _sql(native: NativeKnowledge) -> dict[str, str]:
    sources = {name: spec.source for name, spec in native.metrics.items()}
    return sources | {query.name: query.text for query in native.certified}


def _mapped(native: NativeKnowledge) -> dict[str, Reads]:
    metrics = {
        name: spec.graph_mapping
        for name, spec in native.metrics.items()
        if spec.graph_mapping is not None
    }
    return {
        name: {table: set(names) for table, names in mapping.tables.items()}
        for name, mapping in (metrics | native.traces).items()
    }


def test_every_metric_and_trace_is_there_with_a_mapping(
    native: NativeKnowledge,
) -> None:
    assert set(native.metrics) == METRICS
    assert {q.name for q in native.certified} == TRACES
    assert set(_mapped(native)) == METRICS | TRACES
    for spec in native.metrics.values():
        assert spec.graph_mapping is not None
        assert set(spec.graph_mapping.dimensions) == set(spec.filter_columns)
    status = {name: spec.status for name, spec in native.metrics.items()}
    assert [n for n, s in status.items() if s != "ratified"] == ["paid_rate_rep_v1"]


@pytest.mark.parametrize("name", sorted(METRICS | TRACES))
def test_sql_reads_catalog_tables_and_mapping_matches(
    name: str, native: NativeKnowledge, columns: Reads
) -> None:
    reads = _reads(_sql(native)[name], columns)
    assert reads
    assert {t: c - columns[t] for t, c in reads.items() if c - columns[t]} == {}
    assert _mapped(native)[name] == reads


def test_a_query_cannot_read_a_table_named_without_its_schema(columns: Reads) -> None:
    sql = "SELECT 1 FROM DB.CORE.PRODUCT WHERE EXISTS (SELECT 1 FROM SECRET_TABLE)"
    with pytest.raises(AssertionError, match="SECRET_TABLE"):
        _reads(sql, columns)


def _source_columns(sql: str, output: str, columns: Reads) -> set[str]:
    """The catalog columns one output column of a query comes from."""
    root = lineage(output, sql, schema=_schema(columns), dialect="snowflake")
    return {
        f"{t.catalog}.{t.db}.{t.name}.{node.name.split('.')[-1]}"
        for node in root.walk()
        if isinstance(t := node.source, exp.Table) and t.db
    }


def _period(expr: exp.Expr) -> str | None:
    """The period a dimension expression takes from a date."""
    if expr.find(exp.Quarter):
        return "quarter"
    trunc = expr.find(exp.DateTrunc, exp.TimestampTrunc)
    if trunc is not None and trunc.text("unit").upper() == "MONTH":
        return "month"
    assert isinstance(expr, exp.Column), f"a new derivation: {expr.sql()}"
    return None


def _wrong_dimensions(spec: SharedMetricSpec, columns: Reads) -> list[str]:
    """The dimensions whose mapping differs from what the source SQL uses."""
    assert spec.graph_mapping is not None
    wrong = []
    for dimension in spec.dimensions:
        expr = parse_one(dimension.expr, read="snowflake")
        used = {
            source
            for column in expr.find_all(exp.Column)
            for source in _source_columns(spec.source, column.name, columns)
        }
        mapped = spec.graph_mapping.dimensions[dimension.name]
        if mapped.column not in used or mapped.period != _period(expr):
            wrong.append(dimension.name)
    return wrong


@pytest.mark.parametrize("name", sorted(METRICS))
def test_dimension_mapping_matches_the_source_sql(
    name: str, native: NativeKnowledge, columns: Reads
) -> None:
    assert _wrong_dimensions(native.metrics[name], columns) == []


@pytest.mark.parametrize(
    ("dimension", "change"),
    [
        ("claim_date", {"column": f"{COMMITTED_DATABASE}.RAW_3P.CLMLNS_ADJ.CLM_ID"}),
        ("claim_date", {"period": "month"}),
        ("claim_quarter", {"period": "month"}),
        ("claim_month", {"period": None}),
    ],
)
def test_a_wrong_dimension_mapping_is_found(
    dimension: str,
    change: dict[str, str | None],
    native: NativeKnowledge,
    columns: Reads,
) -> None:
    spec = native.metrics["paid_rate"]
    mapping = spec.graph_mapping
    assert mapping is not None
    moved = mapping.dimensions[dimension].model_copy(update=change)
    dimensions = mapping.dimensions | {dimension: moved}
    changed = mapping.model_copy(update={"dimensions": dimensions})
    wrong = _wrong_dimensions(replace(spec, graph_mapping=changed), columns)
    assert wrong == [dimension]


def test_validator_passes_against_the_manifest(
    native: NativeKnowledge, manifest: Manifest
) -> None:
    report = validate_native(native, manifest)
    assert report.errors == []
    assert report.refs_checked > 300


def _copy_with(tmp_path: Path, file: str, old: str, new: str) -> NativeKnowledge:
    root = Path(shutil.copytree(NATIVE_DIR, tmp_path / "native"))
    text = (root / file).read_text(encoding="utf-8")
    assert old in text
    (root / file).write_text(text.replace(old, new, 1), encoding="utf-8")
    return load_native(COMMITTED_DATABASE, AS_OF, root=root)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (
            ("domain.yaml", "[BRAND_NM, MOLECULE,", "[BRAND_NAME, MOLECULE,"),
            "BRAND_NAME",
        ),
        (
            ("join_paths.yaml", "platforms: [snowflake]", "platforms: [fabric]"),
            "fabric",
        ),
    ],
)
def test_validator_rejects_a_wrong_native_name(
    tmp_path: Path, manifest: Manifest, change: tuple[str, str, str], error: str
) -> None:
    report = validate_native(_copy_with(tmp_path, *change), manifest)
    assert any(error in line for line in report.errors), report.errors


def test_a_mapping_cannot_name_a_column_its_tables_do_not_list(
    tmp_path: Path,
) -> None:
    with pytest.raises(KnowledgeError, match="NOPE is not listed in tables"):
        _copy_with(
            tmp_path,
            "metric_specs.yaml",
            'CLMLNS_ADJ.ADJ_STAT", operator: in',
            'CLMLNS_ADJ.NOPE", operator: in',
        )


@pytest.mark.parametrize(
    "bad",
    [
        "operator: equals, values: [P, R]",
        "operator: in, values: []",
        "operator: latest, values: [P]",
        "operator: within_days, values: [P]",
    ],
)
def test_a_filter_has_the_values_its_operator_needs(tmp_path: Path, bad: str) -> None:
    with pytest.raises(KnowledgeError, match="operator"):
        _copy_with(tmp_path, "metric_specs.yaml", "operator: in, values: [P, R]", bad)


def test_k_text_never_holds_a_mapping(
    native: NativeKnowledge, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Serve this folder as K's knowledge folder. K text needs reference files,
    # which this folder lacks, so the shared ones go beside it.
    folder = Path(shutil.copytree(NATIVE_DIR, tmp_path / "knowledge"))
    shutil.copytree(REPO_KNOWLEDGE_DIR / "reference", folder / "reference")
    monkeypatch.setattr(prompts, "REPO_KNOWLEDGE_DIR", folder)
    text = prompts.knowledge_text(date.fromisoformat(AS_OF), ResourceNames.from_env())
    assert "# metric_specs.yaml" in text
    assert "graph_mapping" not in text
    meanings = [
        spec.graph_mapping.meaning
        for spec in native.metrics.values()
        if spec.graph_mapping is not None
    ]
    assert [m for m in meanings if m in text] == []


def test_databricks_k_text_is_byte_identical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "PHARMA_DBX_DATA_CATALOG",
        "PHARMA_DBX_SEMANTIC_CATALOG",
        "PHARMA_DBX_FOREIGN_CATALOG",
        "FABRIC_LAKEHOUSE_NAME",
    ):
        monkeypatch.delenv(name, raising=False)
    text = prompts.knowledge_text(date.fromisoformat(AS_OF), ResourceNames.from_env())
    assert sha256(text.encode()).hexdigest() == DATABRICKS_K_SHA256
