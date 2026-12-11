"""The Snowflake table catalog [snowflake.md step 3.2].

eval/config/tables.snowflake.json is built from contracts/tables.json through the
name map and a type map. The committed file matches a fresh build, every column
has the type Snowflake's INFORMATION_SCHEMA.COLUMNS.DATA_TYPE reports, and the
comments and column names stay word for word the same.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.snowflake_catalog import (
    SNOWFLAKE_CATALOG,
    build_snowflake_catalog,
    main,
    snowflake_type,
)
from pharma_eval.warehouse_names import TABLES_CONTRACT

SOURCE: dict[str, Any] = json.loads(TABLES_CONTRACT.read_text("utf-8"))
BUILT: dict[str, Any] = json.loads(build_snowflake_catalog())


def test_the_committed_file_matches_a_fresh_build() -> None:
    assert SNOWFLAKE_CATALOG.read_text("utf-8") == build_snowflake_catalog()


def test_main_writes_the_fresh_build(tmp_path: Path) -> None:
    out = tmp_path / "tables.snowflake.json"
    assert main(["--out", str(out)]) == 0
    assert out.read_text("utf-8") == build_snowflake_catalog()


def test_the_header_is_copied() -> None:
    for key in ("contract", "version", "manifest_hash", "as_of", "seed"):
        assert BUILT[key] == SOURCE[key]


def test_each_table_is_named_in_snowflake() -> None:
    built = {t["fq_name"]: t for t in BUILT["tables"]}
    product = built["NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT"]
    assert product["namespace"] == "NEO4J_FIELD_SEMANTIC_PHARMA.CORE"
    assert product["name"] == "PRODUCT"
    assert product["platform"] == "snowflake"
    assert product["federated_name"] is None
    archive = built["NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD_ARCHIVE"]
    assert archive["namespace"] == "NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY"
    assert archive["governance"] == {
        "status": "deprecated",
        "replaced_by": "NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD",
    }
    old = built["NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK_OLD"]
    assert (
        old["governance"]["replaced_by"]
        == "NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK"
    )


def test_the_source_data_and_text_stay_the_same() -> None:
    assert len(BUILT["tables"]) == len(SOURCE["tables"])
    for source, built in zip(SOURCE["tables"], BUILT["tables"], strict=True):
        for key in ("path", "row_count", "content_hash", "comment"):
            assert built[key] == source[key]
        assert built["governance"]["status"] == source["governance"]["status"]
        assert [(c["name"], c["nullable"], c["comment"]) for c in built["columns"]] == [
            (c["name"], c["nullable"], c["comment"]) for c in source["columns"]
        ]


def test_every_column_has_a_snowflake_type() -> None:
    types = {c["type"] for t in BUILT["tables"] for c in t["columns"]}
    assert types == {"TEXT", "NUMBER", "FLOAT", "DATE"}


def test_the_file_holds_no_databricks_or_fabric_table_names() -> None:
    text = build_snowflake_catalog()
    for name in ("pharma_demo.", "supply_demo.", "SUPPLY_DEMO.", '"databricks"'):
        assert name not in text
    assert '"fabric"' not in text


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("STRING", "TEXT"),
        ("int", "NUMBER"),
        ("BIGINT", "NUMBER"),
        ("DECIMAL(18,6)", "NUMBER"),
        ("DOUBLE", "FLOAT"),
        ("DATE", "DATE"),
    ],
)
def test_the_type_map(given: str, expected: str) -> None:
    assert snowflake_type(given) == expected


@pytest.mark.parametrize("given", ["STRUCT<a:INT>", "ARRAY<STRING>", "VARIANT", ""])
def test_an_unknown_type_raises(given: str) -> None:
    with pytest.raises(ValueError, match="Snowflake type"):
        snowflake_type(given)
