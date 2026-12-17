"""verify on the OneLake foreign catalog and on governed Databricks tables."""

from __future__ import annotations

import logging
import shutil
from typing import TYPE_CHECKING

import pytest

from pharma_load.dialects import DatabricksDialect, Dialect
from pharma_load.engines import EngineError, Row
from pharma_load.manifest import load_manifest
from pharma_load.verify import (
    VerifyReport,
    describe_table_sql,
    parse_describe,
    parse_show_tables,
    run_verify,
    show_tables_sql,
)
from pharma_load.verify_catalog import GovernanceReadError

from .test_load_verify import failed, load_all, verify_all

if TYPE_CHECKING:
    from .conftest import LocalPlatforms

FILL_RATE = "pharma_demo.mart.dc_fill_rate"
PRODUCT = "pharma_demo.core.product"
VERIFY_LOGGER = "pharma_load.verify"


def skipped(report: VerifyReport) -> set[tuple[str, str, str, str | None]]:
    return {(c.target, c.table, c.name, c.skipped) for c in report.skipped()}


class DatabricksStatements:
    """An engine that only builds Databricks SQL."""

    @property
    def dialect(self) -> Dialect:
        return DatabricksDialect()

    def query(self, sql: str) -> list[Row]:
        raise AssertionError(sql)

    def execute(self, sql: str) -> None:
        raise AssertionError(sql)


# The foreign catalog is read with SHOW TABLES and DESCRIBE TABLE.


def test_foreign_catalog_statements() -> None:
    engine = DatabricksStatements()
    assert show_tables_sql(engine, "supply_demo", "dbo") == (
        "SHOW TABLES IN `supply_demo`.`dbo`"
    )
    assert describe_table_sql(engine, ("supply_demo", "dbo", "MATERIAL")) == (
        "DESCRIBE TABLE `supply_demo`.`dbo`.`material`"
    )


def test_parse_show_tables_lowercases_and_drops_temp_views() -> None:
    rows: list[Row] = [
        ("dbo", "bom", False),
        ("dbo", "Material_NDC_Xref", False),
        ("", "scratch_view", True),
    ]
    assert parse_show_tables(rows) == {"bom", "material_ndc_xref"}


def test_parse_describe_stops_at_metadata_rows() -> None:
    rows: list[Row] = [
        ("Material_ID", "string", None),
        ("qty_per", "decimal(18,6)", "Quantity per parent"),
        ("", "", ""),
        ("# Partition Information", "", ""),
        ("# col_name", "data_type", "comment"),
        ("Material_ID", "string", None),
    ]
    assert parse_describe(rows) == [
        ("Material_ID", "string", None, None, None),
        ("qty_per", "decimal(18,6)", None, None, "Quantity per parent"),
    ]
    no_blank: list[Row] = [
        ("eff_from", "date", None),
        ("# Detailed Table Information", "", ""),
        ("Catalog", "supply_demo", ""),
    ]
    assert parse_describe(no_blank) == [("eff_from", "date", None, None, None)]
    assert parse_describe([(None, None, None), ("x", "int", None)]) == []


def test_fake_foreign_catalog_has_no_information_schema(
    platforms: LocalPlatforms,
) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    with platforms.databricks_engine() as dbx:
        with pytest.raises(EngineError, match="TABLE_OR_VIEW_NOT_FOUND"):
            dbx.query(dbx.dialect.columns_sql("supply_demo", "dbo", "BOM"))
        with pytest.raises(EngineError, match="TABLE_OR_VIEW_NOT_FOUND"):
            dbx.query(dbx.dialect.list_tables_sql("supply_demo", "dbo"))


def test_foreign_catalog_verified_with_show_and_describe(
    platforms: LocalPlatforms,
) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    report = verify_all(platforms, manifest)
    assert report.ok, report.failures()
    foreign = {
        (c.table, c.name) for c in report.checks if c.target == "foreign_catalog"
    }
    assert ("SUPPLY_DEMO.dbo.MATERIAL_NDC_XREF", "types") in foreign
    assert ("supply_demo.dbo", "extra_tables") in foreign
    statements = platforms.engines[-1].statements
    assert 'SHOW TABLES IN "supply_demo"."dbo"' in statements
    assert 'DESCRIBE TABLE "supply_demo"."dbo"."BOM"' in statements


def test_foreign_catalog_extra_and_missing_tables(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    shutil.copyfile(platforms.fabric_db, platforms.root / "foreign.duckdb")
    platforms.run_sql(
        platforms.foreign_db,
        'DROP TABLE "dbo"."DC_INV"',
        'CREATE TABLE "dbo"."Scratch" (x INTEGER)',
    )
    report = verify_all(platforms, manifest)
    assert failed(report) == {
        ("foreign_catalog", "SUPPLY_DEMO.dbo.DC_INV", "exists"),
        ("foreign_catalog", "SUPPLY_DEMO.dbo.DC_INV", "matches_lakehouse"),
        ("foreign_catalog", "supply_demo.dbo", "extra_tables"),
    }
    extra = next(c for c in report.failures() if c.name == "extra_tables")
    assert extra.detail == "scratch"


# Row filters and column masks are reported as skipped, not failed.


def _govern_and_tamper(platforms: LocalPlatforms) -> None:
    """Make the data what the admin sees through the filter and the mask."""
    platforms.run_sql(
        platforms.dbx_db,
        f"DELETE FROM {FILL_RATE}",
        f"UPDATE {PRODUCT} SET ndc11 = '***MASKED***'",
    )


def test_row_filter_table_skipped(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.set_governance(row_filters=[("pharma_demo", "mart", "dc_fill_rate")])
    platforms.run_sql(platforms.dbx_db, f"DELETE FROM {FILL_RATE}")
    report = verify_all(platforms, manifest)
    assert report.ok, report.failures()
    assert skipped(report) == {
        ("databricks", FILL_RATE, "row_count", "governed: row filter"),
        ("databricks", FILL_RATE, "fingerprint", "governed: row filter"),
    }
    names = {c.name for c in report.checks if c.table == FILL_RATE}
    assert {"exists", "types"} <= names


def test_masked_column_only_that_column_skipped(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.set_governance(column_masks=[("PHARMA_DEMO", "core", "Product", "NDC11")])
    platforms.run_sql(platforms.dbx_db, f"UPDATE {PRODUCT} SET ndc11 = '***MASKED***'")
    report = verify_all(platforms, manifest)
    assert report.ok, report.failures()
    mask_skip = ("databricks", PRODUCT, "fingerprint.ndc11", "governed: column mask")
    assert skipped(report) == {mask_skip}

    platforms.run_sql(platforms.dbx_db, f"UPDATE {PRODUCT} SET list_price = 1")
    report = verify_all(platforms, manifest)
    assert failed(report) == {("databricks", PRODUCT, "fingerprint")}
    detail = report.failures()[0].detail
    assert "list_price" in detail
    assert "ndc11" not in detail
    assert skipped(report) == {mask_skip}


def test_a_failed_governance_read_raises(platforms: LocalPlatforms) -> None:
    """A lookup that fails, for a missing permission or an engine without the
    views, stops the verify. An empty governance would read as nothing governed."""
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    _govern_and_tamper(platforms)
    platforms.governance = None
    with pytest.raises(GovernanceReadError, match="pharma_demo") as raised:
        verify_all(platforms, manifest)
    assert isinstance(raised.value.__cause__, EngineError)


def test_governance_not_read_for_fabric(
    platforms: LocalPlatforms, caplog: pytest.LogCaptureFixture
) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    with (
        caplog.at_level(logging.WARNING, logger=VERIFY_LOGGER),
        platforms.fabric_engine() as fabric,
    ):
        report = run_verify(manifest, fabric=fabric)
    assert report.ok, report.failures()
    assert [r for r in caplog.records if r.name == VERIFY_LOGGER] == []


def test_skipped_field_in_report_dict(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.set_governance(
        row_filters=[("pharma_demo", "mart", "dc_fill_rate")],
        column_masks=[("pharma_demo", "core", "product", "ndc11")],
    )
    _govern_and_tamper(platforms)
    checks = verify_all(platforms, manifest).to_dict()["checks"]
    assert {c["skipped"] for c in checks} == {
        None,
        "governed: row filter",
        "governed: column mask",
    }
    assert all({"target", "table", "name", "ok", "detail"} <= set(c) for c in checks)
