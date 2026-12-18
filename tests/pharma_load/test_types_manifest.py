"""Type mapping and manifest parsing."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pytest

from pharma_load.fingerprint import (
    ColumnStats,
    TableFingerprint,
    diff_fingerprints,
    normalize_sum,
    normalize_value,
)
from pharma_load.manifest import ManifestError, load_manifest
from pharma_load.sqltypes import (
    SqlType,
    arrow_type,
    arrow_type_matches,
    check_parquet_schema,
    lakehouse_delta_type,
    parse_type,
    sql_endpoint_type,
)
from pharma_semantic.shared.tool_contract import Platform


@pytest.mark.parametrize(
    ("text", "arrow", "delta", "endpoint"),
    [
        ("STRING", pa.string(), "string", "varchar(8000)"),
        ("INT", pa.int32(), "int", "int"),
        ("BIGINT", pa.int64(), "bigint", "bigint"),
        ("DOUBLE", pa.float64(), "double", "float"),
        ("DECIMAL(18, 6)", pa.decimal128(18, 6), "decimal(18,6)", "decimal(18,6)"),
        ("DATE", pa.date32(), "date", "date"),
        ("TIMESTAMP", pa.timestamp("us", tz="UTC"), "timestamp", "datetime2(6)"),
        ("BOOLEAN", pa.bool_(), "boolean", "bit"),
    ],
)
def test_type_mapping(text: str, arrow: pa.DataType, delta: str, endpoint: str) -> None:
    sql_type = parse_type(text)
    assert arrow_type(sql_type) == arrow
    assert lakehouse_delta_type(sql_type) == delta
    assert sql_endpoint_type(sql_type) == endpoint
    assert arrow_type_matches(sql_type, arrow)


def test_parse_type() -> None:
    assert str(parse_type("decimal")) == "DECIMAL(10,0)"
    assert parse_type(" string ") == SqlType("STRING")
    with pytest.raises(ValueError, match="unsupported"):
        parse_type("VARIANT")


def test_arrow_type_matches_catches_lost_types() -> None:
    assert arrow_type_matches(SqlType("STRING"), pa.large_string())
    assert not arrow_type_matches(SqlType("STRING"), pa.int64())
    assert not arrow_type_matches(SqlType("DATE"), pa.timestamp("us"))
    assert arrow_type_matches(SqlType("TIMESTAMP"), pa.timestamp("ns", tz="UTC"))
    assert not arrow_type_matches(SqlType("DECIMAL", 18, 6), pa.decimal128(18, 2))


def test_check_parquet_schema() -> None:
    fields: list[tuple[str, pa.DataType]] = [("a", pa.string()), ("extra", pa.int32())]
    schema = pa.schema(fields)
    problems = check_parquet_schema(
        [("a", SqlType("STRING")), ("b", SqlType("DATE"))], schema
    )
    assert problems == [
        "column b is missing from the parquet file",
        "column extra is in the parquet file but not in the manifest",
    ]


def test_load_manifest(platforms) -> None:  # type: ignore[no-untyped-def]
    manifest = load_manifest(platforms.manifest_path)
    assert manifest.seed == 42
    assert manifest.as_of == "2026-09-30"
    assert len(manifest.for_platform(Platform.DATABRICKS)) == 3
    fabric = manifest.for_platform(Platform.FABRIC)
    assert [t.name for t in fabric] == ["MATERIAL_NDC_XREF", "DC_INV", "BOM"]
    xref = fabric[0]
    assert (xref.catalog, xref.schema) == ("SUPPLY_DEMO", "dbo")
    assert xref.path == platforms.manifest_path.parent.resolve() / xref.rel_path
    assert xref.rel_path == "fabric/dbo/MATERIAL_NDC_XREF.parquet"
    assert manifest.knowledge[0].name == "lead_times"


def _write(tmp_path: Path, raw: dict[str, object]) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(raw))
    return path


def _table(**overrides: object) -> dict[str, object]:
    table: dict[str, object] = {
        "platform": "databricks",
        "namespace": "pharma_demo.core",
        "name": "t",
        "path": "databricks/core/t.parquet",
        "row_count": 0,
        "columns": [{"name": "a", "type": "STRING", "comment": ""}],
    }
    return {**table, **overrides}


@pytest.mark.parametrize(
    ("tables", "message"),
    [
        ([_table(namespace="pharma_demo")], "namespace must be"),
        ([_table(platform="snowflake")], "snowflake"),
        ([_table(columns=[{"name": "a", "type": "VARIANT"}])], "unsupported"),
        ([_table(), _table()], "duplicate"),
        ([_table(columns=[])], "no columns"),
    ],
)
def test_manifest_errors(tmp_path: Path, tables: list[object], message: str) -> None:
    raw = {"seed": 42, "as_of": "2026-09-30", "manifest_hash": "h", "tables": tables}
    with pytest.raises(ManifestError, match=message):
        load_manifest(_write(tmp_path, raw))


def test_manifest_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="cannot read manifest"):
        load_manifest(tmp_path / "missing.json")


@pytest.mark.parametrize(
    ("value", "text", "expected"),
    [
        (date(9999, 12, 31), "DATE", "9999-12-31"),
        (datetime(2026, 9, 30, 0, 0), "DATE", "2026-09-30"),
        ("2026-09-30", "DATE", "2026-09-30"),
        (
            datetime(2026, 9, 30, 19, 0, tzinfo=timezone(timedelta(hours=-5))),
            "TIMESTAMP",
            "2026-10-01T00:00:00.000000",
        ),
        (datetime(2026, 10, 1, tzinfo=UTC), "TIMESTAMP", "2026-10-01T00:00:00.000000"),
        (datetime(2026, 10, 1), "TIMESTAMP", "2026-10-01T00:00:00.000000"),
        (Decimal("412.50"), "DECIMAL(12,2)", "412.5"),
        (Decimal("0.000000"), "DECIMAL(18,6)", "0"),
        (Decimal("1500.00"), "DECIMAL(12,2)", "1500"),
        (0.1, "DOUBLE", "0.1"),
        (True, "BOOLEAN", "1"),
        (4_000_000_000, "BIGINT", "4000000000"),
        ("00101-0101-05", "STRING", "00101-0101-05"),
        (None, "STRING", None),
    ],
)
def test_normalize_value(value: object, text: str, expected: str | None) -> None:
    assert normalize_value(value, parse_type(text)) == expected


def test_diff_fingerprints() -> None:
    want = TableFingerprint(
        3, (ColumnStats("NDC", 0, 3, "00002-3227-30", "99101-0101-05", 2, 3),)
    )
    got = TableFingerprint(
        3, (ColumnStats("ndc", 0, 3, "00002322730", "99101010105", 2, 0),)
    )
    assert diff_fingerprints(want, want) == []
    assert diff_fingerprints(want, got) == [
        "NDC.min expected '00002-3227-30', got '00002322730'",
        "NDC.max expected '99101-0101-05', got '99101010105'",
        "NDC.dash_count expected 3, got 0",
    ]
    assert want.digest() == TableFingerprint(3, want.columns).digest()
    assert want.digest() != got.digest()


@pytest.mark.parametrize(
    ("value", "text", "expected"),
    [
        (None, "INT", None),
        (4_000_001_030, "BIGINT", "4000001030"),
        (Decimal("1238.0000"), "DECIMAL(12,2)", "1238"),
        (2.0000000000004, "DOUBLE", "2"),  # float sums differ in the last digits
        (1.9731, "DOUBLE", "1.9731"),
    ],
)
def test_normalize_sum(value: object, text: str, expected: str | None) -> None:
    assert normalize_sum(value, parse_type(text)) == expected


def test_diff_fingerprints_reports_a_changed_sum() -> None:
    want = TableFingerprint(4, (ColumnStats("trx", 0, 4, "30", "400", total="1680"),))
    got = TableFingerprint(4, (ColumnStats("trx", 0, 4, "30", "400", total="1681"),))
    assert diff_fingerprints(want, want) == []
    assert diff_fingerprints(want, got) == ["trx.total expected '1680', got '1681'"]
    assert want.digest() != got.digest()
