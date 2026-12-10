"""The Snowflake name map [snowflake.md step 3.1].

Every table in contracts/tables.json maps to exactly one Snowflake table and back.
Databricks tables keep their schema, and the Fabric supply tables, in both the
lakehouse and the federated form, land in the SUPPLY schema. An unknown name
raises. render rewrites three- and four-part names under the Databricks catalogs,
the federated catalog and the Fabric lakehouse, and leaves other text as written.
"""

from __future__ import annotations

import json

import pytest

from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    SNOWFLAKE_DATABASE_ENV,
    SnowflakeNames,
    UnknownTableError,
)
from pharma_settings import REPO_DIR, EnvFileError
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

NAMES = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
CONTRACT = json.loads((REPO_DIR / "contracts" / "tables.json").read_text("utf-8"))


def test_every_contract_table_maps_to_one_snowflake_table_and_back() -> None:
    tables = CONTRACT["tables"]
    targets = {NAMES.snowflake_name(t["fq_name"]) for t in tables}
    assert len(targets) == len(tables)
    for table in tables:
        back = table["federated_name"] or table["fq_name"]
        assert NAMES.databricks_name(NAMES.snowflake_name(table["fq_name"])) == back


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("pharma_demo.core.product", "NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT"),
        ("PHARMA_DEMO.Raw_3p.RXT_WKLY", "NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY"),
        ("SUPPLY_DEMO.dbo.MATERIAL", "NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL"),
        ("supply_demo.dbo.material", "NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL"),
        ("core.ic_goal", "NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL"),
        ("dbo.BOM", "NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM"),
    ],
)
def test_snowflake_name(given: str, expected: str) -> None:
    assert NAMES.snowflake_name(given) == expected


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT", "pharma_demo.core.product"),
        ("neo4j_field_semantic_pharma.supply.bom", "supply_demo.dbo.bom"),
        ("CORE.IC_GOAL", "pharma_demo.core.ic_goal"),
        ("supply.Whslr_Ship", "supply_demo.dbo.whslr_ship"),
        ("SUPPLY_DEMO.dbo.BOM", "supply_demo.dbo.bom"),
        ("supply_demo.dbo.bom", "supply_demo.dbo.bom"),
    ],
)
def test_databricks_name(given: str, expected: str) -> None:
    assert NAMES.databricks_name(given) == expected


@pytest.mark.parametrize(
    "name",
    [
        "pharma_demo.core.nope",
        "NEO4J_FIELD_SEMANTIC_PHARMA.CORE.NOPE",
        "OTHER_DB.CORE.PRODUCT",
        "product",
        "a.b.c.d",
        "",
    ],
)
def test_an_unknown_name_raises(name: str) -> None:
    assert not NAMES.knows(name)
    with pytest.raises(UnknownTableError):
        NAMES.snowflake_name(name)
    with pytest.raises(UnknownTableError):
        NAMES.databricks_name(name)


def test_knows_a_name_in_every_form() -> None:
    for name in (
        "pharma_demo.core.product",
        "core.product",
        "SUPPLY_DEMO.dbo.BOM",
        "supply_demo.dbo.bom",
        "NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM",
    ):
        assert NAMES.knows(name)


def test_the_map_starts_from_physical_names() -> None:
    renamed = ResourceNames(
        data_catalog="dev_demo", foreign_catalog="dev_supply", lakehouse="DEV_LH"
    )
    names = SnowflakeNames(renamed, "OTHER_DB")
    assert names.snowflake_name("dev_demo.core.product") == "OTHER_DB.CORE.PRODUCT"
    assert names.snowflake_name("DEV_LH.dbo.BOM") == "OTHER_DB.SUPPLY.BOM"
    assert names.databricks_name("other_db.core.product") == "dev_demo.core.product"
    assert names.databricks_name("OTHER_DB.SUPPLY.BOM") == "dev_supply.dbo.bom"
    assert not names.knows("pharma_demo.core.product")
    assert names.render("pharma_demo.core.product") == "other_db.core.product"


def test_from_env_reads_the_database() -> None:
    names = SnowflakeNames.from_env({SNOWFLAKE_DATABASE_ENV: "my_db"})
    assert names.database == "MY_DB"
    assert names.snowflake_name("core.product") == "MY_DB.CORE.PRODUCT"


@pytest.mark.parametrize("env", [{}, {SNOWFLAKE_DATABASE_ENV: ""}])
def test_from_env_raises_when_the_database_is_unset(env: dict[str, str]) -> None:
    with pytest.raises(EnvFileError, match=SNOWFLAKE_DATABASE_ENV):
        SnowflakeNames.from_env(env)


def test_a_database_that_is_not_an_identifier_raises() -> None:
    with pytest.raises(EnvFileError, match=SNOWFLAKE_DATABASE_ENV):
        SnowflakeNames.from_env({SNOWFLAKE_DATABASE_ENV: "db; drop"})


def test_render_rewrites_three_part_names_in_lower_case() -> None:
    sql = (
        "SELECT p.brand_nm FROM pharma_demo.core.product p "
        "JOIN SUPPLY_DEMO.dbo.MATERIAL_NDC_XREF x ON x.NDC11 = p.prod_ndc11 "
        "JOIN supply_demo.dbo.material m USING (MATERIAL_ID)"
    )
    assert NAMES.render(sql) == (
        "SELECT p.brand_nm FROM neo4j_field_semantic_pharma.core.product p "
        "JOIN neo4j_field_semantic_pharma.supply.material_ndc_xref x "
        "ON x.NDC11 = p.prod_ndc11 "
        "JOIN neo4j_field_semantic_pharma.supply.material m USING (MATERIAL_ID)"
    )


def test_render_rewrites_the_table_of_a_four_part_name_and_keeps_the_column() -> None:
    text = (
        "Join on pharma_demo.core.product.prod_ndc11 and SUPPLY_DEMO.dbo.BOM.QTY_PER."
    )
    assert NAMES.render(text) == (
        "Join on neo4j_field_semantic_pharma.core.product.prod_ndc11 "
        "and neo4j_field_semantic_pharma.supply.bom.QTY_PER."
    )


@pytest.mark.parametrize(
    "text",
    [
        "SELECT * FROM pharma_demo.core.nope",
        "pharma_demo.core.nope.col is gone",
        "SUPPLY_DEMO.dbo.NOPE.COL",
        "pharma_semantic.metrics.paid_rate",
    ],
)
def test_render_raises_on_an_unknown_table(text: str) -> None:
    with pytest.raises(UnknownTableError):
        NAMES.render(text)


@pytest.mark.parametrize(
    "text",
    [
        "pharma_semantic.metrics",
        "See pharma_demo.core and supply_demo.dbo.",
        "core.product and core.product.prod_ndc11",
        "main.core.product and x.pharma_demo.core.product",
        "version 1.2.3 of a.b.c.d",
        "pharma_demo",
    ],
)
def test_render_leaves_other_text_as_written(text: str) -> None:
    assert NAMES.render(text) == text
