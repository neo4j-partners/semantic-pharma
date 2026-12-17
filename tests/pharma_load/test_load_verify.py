"""Load both platforms from the fixture, verify, load again and verify again."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest

from pharma_load.databricks_loader import DatabricksLoader
from pharma_load.engines import EngineError, Row, SqlEngine
from pharma_load.manifest import Manifest, load_manifest
from pharma_load.report import LoadError
from pharma_load.verify import VerifyReport, run_verify

if TYPE_CHECKING:
    from ._fixture_data import FixtureTable
    from .conftest import LocalPlatforms

PlatformFactory = Callable[..., "LocalPlatforms"]


def load_all(platforms: LocalPlatforms, manifest: Manifest) -> None:
    with platforms.databricks_engine(foreign=False) as engine:
        DatabricksLoader(
            platforms.volume, engine, "/Volumes/pharma_demo/staging/load"
        ).load(manifest)
    platforms.api_loader().load(manifest)


def verify_all(
    platforms: LocalPlatforms, manifest: Manifest, **kwargs: object
) -> VerifyReport:
    with platforms.databricks_engine() as dbx, platforms.fabric_engine() as fabric:
        return run_verify(manifest, databricks=dbx, fabric=fabric, **kwargs)  # type: ignore[arg-type]


def failed(report: VerifyReport) -> set[tuple[str, str, str]]:
    return {(c.target, c.table, c.name) for c in report.failures()}


def test_load_verify_twice(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)

    load_all(platforms, manifest)
    first = verify_all(platforms, manifest)
    assert first.ok, first.failures()

    load_all(platforms, manifest)
    second = verify_all(platforms, manifest)
    assert second.ok, second.failures()
    assert second.fingerprints == first.fingerprints

    targets = {check.target for check in second.checks}
    assert targets == {"manifest", "databricks", "fabric", "foreign_catalog"}
    assert second.fingerprints["foreign_catalog"] == second.fingerprints["fabric"]
    for platform in ("databricks", "fabric"):
        for table, digest in second.fingerprints[platform].items():
            assert digest == second.fingerprints["manifest"][table]


def test_databricks_types_and_comments(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    with platforms.databricks_engine(foreign=False) as engine:
        ndcs = engine.query("SELECT ndc11 FROM pharma_demo.core.product ORDER BY ndc11")
        comment = engine.query(
            "SELECT comment FROM duckdb_tables() WHERE table_name = 'product'"
        )
        dates = engine.query(
            "SELECT typeof(week_ending) FROM pharma_demo.raw_3p.rxt_wkly"
        )
        empty = engine.query(
            "SELECT comment FROM duckdb_tables() WHERE table_name = 'rxt_wkly'"
        )
    assert ndcs[0] == ("00002322730",)
    assert comment == [
        ("Product master. One row per NDC, including the client's own.",)
    ]
    assert {row[0] for row in dates} == {"DATE"}
    assert empty[0][0] in (None, "")


def test_fabric_keeps_dashes_and_dates(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    with platforms.fabric_engine() as engine:
        ndcs = engine.query('SELECT "NDC" FROM "dbo"."MATERIAL_NDC_XREF" ORDER BY 1')
        eff_to = engine.query(
            'SELECT max("EFF_TO"), typeof(max("EFF_TO")) FROM "dbo"."BOM"'
        )
    assert ndcs[0] == ("00002-3227-30",)
    assert str(eff_to[0][0]) == "9999-12-31"
    assert eff_to[0][1] == "DATE"


def test_staging_overwrites(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    load_all(platforms, manifest)
    assert all(overwrite for _, overwrite in platforms.volume.uploads)
    assert len(platforms.volume.uploads) == 6
    assert platforms.volume.uploads[0][0].startswith(
        "/Volumes/pharma_demo/staging/load/"
    )


# Verify catches every way the data can go wrong.


def test_leading_zeros_lost_on_databricks(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.run_sql(
        platforms.dbx_db,
        "UPDATE pharma_demo.core.product SET ndc11 = ltrim(ndc11, '0')",
    )
    report = verify_all(platforms, manifest)
    assert failed(report) == {("databricks", "pharma_demo.core.product", "fingerprint")}
    detail = next(c.detail for c in report.failures())
    assert "ndc11.leading_zero_count expected 2, got 0" in detail


@pytest.mark.parametrize(
    ("table", "statement", "column"),
    [
        # 1200 becomes 1201. The count, distinct count, min and max do not move.
        (
            "raw_3p.rxt_wkly",
            "UPDATE pharma_demo.raw_3p.rxt_wkly SET trx = 1201 WHERE trx = 1200",
            "trx",
        ),
        (
            "core.product",
            "UPDATE pharma_demo.core.product SET list_price = 413.50 "
            "WHERE list_price = 412.50",
            "list_price",
        ),
    ],
)
def test_one_changed_number_fails_verify(
    platforms: LocalPlatforms, table: str, statement: str, column: str
) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.run_sql(platforms.dbx_db, statement)
    report = verify_all(platforms, manifest)
    assert failed(report) == {("databricks", f"pharma_demo.{table}", "fingerprint")}
    detail = next(c.detail for c in report.failures())
    assert f"{column}.total expected" in detail
    assert ".min" not in detail
    assert ".max" not in detail


def test_ndc_as_number_on_databricks(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.run_sql(
        platforms.dbx_db,
        "CREATE OR REPLACE TABLE pharma_demo.raw_3p.rxt_wkly AS "
        "SELECT CAST(ndc11 AS BIGINT) AS ndc11, week_ending, trx, nrx "
        "FROM pharma_demo.raw_3p.rxt_wkly",
    )
    report = verify_all(platforms, manifest)
    assert ("databricks", "pharma_demo.raw_3p.rxt_wkly", "types") in failed(report)


def test_dashes_stripped_on_fabric(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.run_sql(
        platforms.fabric_db,
        """UPDATE "dbo"."MATERIAL_NDC_XREF" SET "NDC" = replace("NDC", '-', '')""",
    )
    report = verify_all(platforms, manifest)
    table = "SUPPLY_DEMO.dbo.MATERIAL_NDC_XREF"
    assert failed(report) == {
        ("fabric", table, "fingerprint"),
        ("foreign_catalog", table, "fingerprint"),
    }


def test_date_became_timestamp_on_fabric(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.run_sql(
        platforms.fabric_db,
        'CREATE OR REPLACE TABLE "dbo"."DC_INV" AS SELECT * REPLACE '
        '(CAST("SNAPSHOT_DATE" AS TIMESTAMP) AS "SNAPSHOT_DATE") FROM "dbo"."DC_INV"',
    )
    report = verify_all(platforms, manifest)
    assert ("fabric", "SUPPLY_DEMO.dbo.DC_INV", "types") in failed(report)


def test_changed_comments_do_not_fail_verify(platforms: LocalPlatforms) -> None:
    """The metadata deploy replaces the loader comments. Verify checks data only."""
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.run_sql(
        platforms.dbx_db,
        "COMMENT ON COLUMN pharma_demo.raw_3p.rxt_wkly.trx IS 'Total prescriptions'",
    )
    report = verify_all(platforms, manifest)
    assert report.ok, report.failures()
    assert not any(check.name == "comments" for check in report.checks)


def test_missing_and_extra_tables(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    platforms.run_sql(
        platforms.dbx_db,
        "DROP TABLE pharma_demo.mart.dc_fill_rate",
        "CREATE TABLE pharma_demo.core.scratch (x INTEGER)",
    )
    report = verify_all(platforms, manifest)
    assert failed(report) == {
        ("databricks", "pharma_demo.mart.dc_fill_rate", "exists"),
        ("databricks", "pharma_demo.core", "extra_tables"),
    }


def test_foreign_catalog_out_of_date(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    shutil.copyfile(
        platforms.fabric_db, platforms.foreign_db.with_name("foreign.duckdb")
    )
    platforms.run_sql(platforms.foreign_db, 'DELETE FROM "dbo"."BOM" WHERE "IS_ACTIVE"')
    report = verify_all(platforms, manifest)
    table = "SUPPLY_DEMO.dbo.BOM"
    assert failed(report) == {
        ("foreign_catalog", table, "row_count"),
        ("foreign_catalog", table, "fingerprint"),
        ("foreign_catalog", table, "matches_lakehouse"),
    }


def test_no_foreign_check(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    report = verify_all(platforms, manifest, check_foreign=False)
    assert report.ok
    assert "foreign_catalog" not in {check.target for check in report.checks}


def test_verify_before_load_fails(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    with platforms.databricks_engine() as dbx:
        report = run_verify(manifest, databricks=dbx)
    assert not report.ok
    assert {c.name for c in report.failures()} == {"exists"}


class LaggingEngine:
    """A Lakehouse SQL endpoint that has not synced the tables yet."""

    def __init__(self, inner: SqlEngine, hidden_attempts: int) -> None:
        self._inner = inner
        self.hidden_attempts = hidden_attempts

    @property
    def dialect(self):  # type: ignore[no-untyped-def]
        return self._inner.dialect

    def query(self, sql: str) -> list[Row]:
        if self.hidden_attempts > 0 and "duckdb_columns" in sql:
            raise EngineError("Invalid object name")
        return self._inner.query(sql)

    def execute(self, sql: str) -> None:
        self._inner.execute(sql)


def test_fabric_verify_waits_for_sync(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    now = [0.0]
    sleeps: list[float] = []
    with platforms.fabric_engine() as fabric:
        lagging = LaggingEngine(fabric, hidden_attempts=2)

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            now[0] += seconds
            lagging.hidden_attempts -= 1

        report = run_verify(
            manifest,
            fabric=lagging,
            wait_s=60,
            poll_s=15,
            sleep=sleep,
            clock=lambda: now[0],
        )
    assert report.ok, report.failures()
    assert sleeps == [15, 15]


def test_fabric_verify_gives_up(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    load_all(platforms, manifest)
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    with platforms.fabric_engine() as fabric:
        lagging = LaggingEngine(fabric, hidden_attempts=99)
        report = run_verify(
            manifest,
            fabric=lagging,
            wait_s=30,
            poll_s=15,
            sleep=sleep,
            clock=lambda: now[0],
        )
    assert not report.ok
    assert now[0] == 30


# The pre-check stops a bad parquet file before anything is uploaded.


def test_precheck_rejects_numeric_ndc(
    make_platforms: PlatformFactory, fixture_tables: list[FixtureTable]
) -> None:
    product = fixture_tables[0]
    product.data = product.data.set_column(
        0, "ndc11", pa.array([101010105, 99101010105, 2322730], pa.int64())
    )
    platforms = make_platforms(fixture_tables)
    manifest = load_manifest(platforms.manifest_path)
    with (
        platforms.databricks_engine(foreign=False) as engine,
        pytest.raises(
            LoadError, match="column ndc11 is int64 in parquet, manifest says STRING"
        ),
    ):
        DatabricksLoader(platforms.volume, engine, "/Volumes/a/b/c").load(manifest)
    assert platforms.volume.uploads == []
    report = run_verify(manifest)
    assert ("manifest", "pharma_demo.core.product", "types") in failed(report)


def test_precheck_rejects_timestamp_date(
    make_platforms: PlatformFactory, fixture_tables: list[FixtureTable]
) -> None:
    bom = fixture_tables[5]
    index = bom.data.schema.get_field_index("EFF_TO")
    bom.data = bom.data.set_column(
        index, "EFF_TO", bom.data["EFF_TO"].cast(pa.timestamp("us"))
    )
    platforms = make_platforms(fixture_tables)
    manifest = load_manifest(platforms.manifest_path)
    with pytest.raises(LoadError, match="EFF_TO is timestamp"):
        platforms.api_loader().load(manifest)
    assert platforms.http.requests == []


def test_precheck_rejects_row_count(platforms: LocalPlatforms) -> None:
    manifest = load_manifest(platforms.manifest_path)
    table = manifest.for_platform(manifest.tables[3].platform)[0]
    broken = Manifest(
        **{
            **manifest.__dict__,
            "tables": (type(table)(**{**table.__dict__, "row_count": 99}),),
        }
    )
    with pytest.raises(LoadError, match="parquet has 3 rows, manifest says 99"):
        platforms.api_loader().load(broken)
    assert platforms.http.requests == []
