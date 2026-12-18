"""Q1's four tables map one to one onto the Snowflake catalog [DEMO.3].

Acceptance rules:

- The golden Q1 statement reads exactly the four demo tables, and its
  Snowflake rendering reads exactly the same four under the database.
- Each of the four has a Snowflake catalog entry with every column Q1 uses,
  and the database swap keeps the schema and table names.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from pharma_data.golden import questions
from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG, Catalog
from pharma_eval.warehouse.demo import Q1_TABLES, TableScope
from pharma_eval.warehouse_names import COMMITTED_DATABASE, SnowflakeNames
from pharma_semantic.shared.manifest import DATABRICKS_PREFIX
from pharma_settings.resources import DEFAULT_NAMES

DATABASE = "PHARMA_BENCH"
# The columns the golden Q1 statement reads, per table.
Q1_COLUMNS = {
    "raw_3p.rxt_wkly": {"wk_end_dt", "trx_qty", "prod_ndc11", "chnl_cd"},
    "biz.mkt_def_driver": {"prod_ndc11", "mkt_def", "eff_from", "eff_to"},
    "core.product": {"prod_ndc11", "brand_nm"},
    "ref.chnl": {"chnl_cd", "chnl_nm"},
}


class _CapturedError(Exception):
    pass


@dataclass
class _Session:
    statements: list[str] = field(default_factory=list)

    def run(self, database: object, sql: str) -> list[object]:
        self.statements.append(sql)
        raise _CapturedError


@dataclass
class _Context:
    session: _Session


def golden_q1() -> str:
    context = _Context(_Session())
    with pytest.raises(_CapturedError):
        questions.q1(context)  # type: ignore[arg-type]
    [sql] = context.session.statements
    return sql


def test_the_golden_q1_reads_the_four_tables_on_both_platforms() -> None:
    sql = golden_q1()
    databricks = TableScope.databricks(DATABRICKS_PREFIX)
    snowflake = TableScope.snowflake(DATABASE)
    assert databricks.tables_in(sql) == databricks.tables
    rendered = SnowflakeNames(DEFAULT_NAMES, DATABASE).render(sql)
    assert snowflake.tables_in(rendered) == snowflake.tables


@pytest.mark.parametrize("table", Q1_TABLES)
def test_each_table_has_a_snowflake_entry_with_the_q1_columns(table: str) -> None:
    catalog = Catalog.model_validate_json(SNOWFLAKE_CATALOG.read_bytes())
    committed = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
    name = committed.snowflake_name(f"{DATABRICKS_PREFIX}.{table}")
    assert name == f"{COMMITTED_DATABASE}.{table}".upper()
    [entry] = [t for t in catalog.tables if t.fq_name == name]
    assert Q1_COLUMNS[table] <= {column.name for column in entry.columns}
    assert entry.row_count > 0
    bench = SnowflakeNames(DEFAULT_NAMES, DATABASE)
    assert bench.snowflake_name(f"{DATABRICKS_PREFIX}.{table}") in (
        TableScope.snowflake(DATABASE).tables
    )
