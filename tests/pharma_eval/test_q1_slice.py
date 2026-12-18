"""SLICE.1: freeze the four Q1 source files and refuse any other selection.

The seed-42 data set is generated once for this module, as the generator writes
it for every run. The frozen slice must match both committed catalogs and
reproduce the committed DuckDB Q1 answer and its SQL from the four tables alone.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pharma_data.generate import generate
from pharma_data.golden.db import Session
from pharma_data.golden.question_context import Context
from pharma_data.golden.questions import q1
from pharma_eval.q1_slice import (
    SLICE_MANIFEST,
    SLICE_TABLES,
    SliceError,
    VerifiedSlice,
    freeze,
    load_catalog,
    select,
    verify,
)
from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG
from pharma_eval.warehouse_names import TABLES_CONTRACT
from pharma_semantic.shared.manifest import load_manifest
from pharma_settings import REPO_DIR

GOLDEN = REPO_DIR / "eval" / "golden" / "golden_answers.json"
PATHS = {
    "pharma_demo.raw_3p.rxt_wkly": ("databricks/raw_3p/rxt_wkly.parquet", 259_059),
    "pharma_demo.biz.mkt_def_driver": ("databricks/biz/mkt_def_driver.parquet", 12),
    "pharma_demo.core.product": ("databricks/core/product.parquet", 12),
    "pharma_demo.ref.chnl": ("databricks/ref/chnl.parquet", 6),
}


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("seed42")
    generate(42, out)
    return out


@pytest.fixture(scope="module")
def frozen(data: Path, tmp_path_factory: pytest.TempPathFactory) -> VerifiedSlice:
    return freeze(data, tmp_path_factory.mktemp("frozen") / "q1")


@pytest.fixture
def staged(frozen: VerifiedSlice, tmp_path: Path) -> Path:
    """A private copy of the frozen slice that a test may damage."""
    copy = tmp_path / "q1"
    shutil.copytree(frozen.root, copy)
    return copy


def test_selection_holds_exactly_the_four_tables(frozen: VerifiedSlice) -> None:
    manifest = frozen.manifest
    assert tuple(t.fq_name for t in manifest.tables) == SLICE_TABLES
    assert {t.fq_name: (t.path, t.row_count) for t in manifest.tables} == PATHS
    assert sum(t.row_count for t in manifest.tables) == 259_089
    files = sorted(
        p.relative_to(frozen.root).as_posix()
        for p in frozen.root.rglob("*")
        if p.is_file()
    )
    assert files == sorted([SLICE_MANIFEST, *(path for path, _ in PATHS.values())])


def test_manifest_matches_both_catalogs(frozen: VerifiedSlice) -> None:
    contract = load_catalog(TABLES_CONTRACT)
    snowflake = load_catalog(SNOWFLAKE_CATALOG)
    manifest = frozen.manifest
    assert manifest.parent_manifest_hash == contract.manifest_hash
    assert manifest.parent_manifest_hash == snowflake.manifest_hash
    assert (manifest.as_of, manifest.seed) == ("2026-09-30", 42)
    by_name = {t.fq_name: t for t in contract.tables}
    by_path = {t.path: t for t in snowflake.tables}
    for table in manifest.tables:
        source = by_name[table.fq_name]
        target = by_path[table.path]
        assert table.content_hash == source.content_hash == target.content_hash
        assert table.row_count == source.row_count == target.row_count
        assert [(c.name, c.type) for c in table.columns] == [
            (c.name, c.type) for c in source.columns
        ]
        assert table.snowflake_name == target.fq_name


def test_written_manifest_reads_back(frozen: VerifiedSlice) -> None:
    written = json.loads((frozen.root / SLICE_MANIFEST).read_text())
    assert written == frozen.manifest.model_dump(mode="json")
    assert verify(frozen.root).manifest == frozen.manifest
    assert len(frozen.manifest.digest) == 64


def test_freeze_is_repeatable(
    data: Path, frozen: VerifiedSlice, tmp_path: Path
) -> None:
    again = freeze(data, tmp_path / "q1")
    assert again.manifest == frozen.manifest
    for table in again.manifest.tables:
        assert (again.root / table.path).read_bytes() == (
            frozen.root / table.path
        ).read_bytes()


def test_four_tables_reproduce_golden_q1(frozen: VerifiedSlice) -> None:
    golden = json.loads(GOLDEN.read_text())
    assert golden["manifest_hash"] == frozen.manifest.parent_manifest_hash
    con = frozen.connect()
    try:
        session = Session(con)
        answer = q1(Context(session, {}))
        sql = session.take()
    finally:
        con.close()
    assert answer == golden["answers"]["Q1"]["answer"]
    assert sql == golden["answers"]["Q1"]["golden_sql"]


def test_latest_week_is_the_last_week_in_the_frozen_data(
    frozen: VerifiedSlice,
) -> None:
    weeks = pq.read_table(
        frozen.root / "databricks/raw_3p/rxt_wkly.parquet", columns=["wk_end_dt"]
    )
    last = max(d for d in weeks.column("wk_end_dt").to_pylist() if d is not None)
    assert frozen.latest_week() == last == date(2026, 9, 25)
    # The snapshot date is later than the last week the data holds.
    assert frozen.latest_week() < date.fromisoformat(frozen.manifest.as_of)


def test_connection_exposes_only_the_four_tables(frozen: VerifiedSlice) -> None:
    con = frozen.connect()
    try:
        rows = con.execute(
            "SELECT table_catalog, table_schema, table_name "
            "FROM information_schema.tables ORDER BY 1, 2, 3"
        ).fetchall()
    finally:
        con.close()
    assert sorted(".".join(r) for r in rows) == sorted(SLICE_TABLES)


def test_refuses_missing_input(staged: Path) -> None:
    (staged / "databricks/ref/chnl.parquet").unlink()
    with pytest.raises(SliceError, match=re.escape("ref/chnl.parquet")):
        verify(staged)


def test_refuses_unreadable_input(staged: Path) -> None:
    (staged / "databricks/ref/chnl.parquet").write_bytes(b"not parquet")
    with pytest.raises(
        SliceError, match=re.escape("pharma_demo.ref.chnl: unreadable Parquet file")
    ):
        verify(staged)


def test_refuses_altered_input(staged: Path) -> None:
    path = staged / "databricks/core/product.parquet"
    table = pq.read_table(path)
    brands = table.column("brand_nm").to_pylist()
    changed = pa.array([f"{b}2" if b == "LACRIVIA" else b for b in brands])
    pq.write_table(table.set_column(1, "brand_nm", changed), path)
    with pytest.raises(
        SliceError, match=re.escape("pharma_demo.core.product: content hash")
    ):
        verify(staged)


def test_refuses_altered_row_count(staged: Path) -> None:
    path = staged / "databricks/ref/chnl.parquet"
    pq.write_table(pq.read_table(path).slice(0, 5), path)
    with pytest.raises(
        SliceError, match=re.escape("pharma_demo.ref.chnl: 5 rows, expected 6")
    ):
        verify(staged)


def test_refuses_extra_input(staged: Path, data: Path) -> None:
    extra = staged / "databricks/core/account.parquet"
    shutil.copy2(data / "databricks/core/account.parquet", extra)
    with pytest.raises(
        SliceError, match=re.escape("extra file databricks/core/account.parquet")
    ):
        verify(staged)


def test_refuses_edited_slice_manifest(staged: Path) -> None:
    path = staged / SLICE_MANIFEST
    record = json.loads(path.read_text())
    record["tables"][3]["content_hash"] = "0" * 64
    path.write_text(json.dumps(record))
    with pytest.raises(
        SliceError, match=re.escape("pharma_demo.ref.chnl: content hash")
    ):
        verify(staged)


def test_refuses_missing_slice_manifest(staged: Path) -> None:
    (staged / SLICE_MANIFEST).unlink()
    with pytest.raises(SliceError, match=SLICE_MANIFEST):
        verify(staged)


def test_freeze_refuses_missing_source(data: Path, tmp_path: Path) -> None:
    source = tmp_path / "data"
    shutil.copytree(data, source)
    (source / "databricks/biz/mkt_def_driver.parquet").unlink()
    with pytest.raises(SliceError, match="mkt_def_driver"):
        freeze(source, tmp_path / "q1")
    assert not (tmp_path / "q1").exists()


def test_freeze_refuses_used_output(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "q1"
    out.mkdir()
    (out / "left_over.txt").write_text("x")
    with pytest.raises(SliceError, match="not empty"):
        freeze(data, out)


def test_select_refuses_catalog_drift(data: Path) -> None:
    manifest = load_manifest(data / "manifest.json")
    contract = load_catalog(TABLES_CONTRACT)
    snowflake = load_catalog(SNOWFLAKE_CATALOG)
    drifted = snowflake.model_copy(
        update={
            "tables": tuple(
                t.model_copy(update={"row_count": t.row_count + 1})
                if t.path == "databricks/core/product.parquet"
                else t
                for t in snowflake.tables
            )
        }
    )
    assert select(manifest, contract, snowflake).tables
    with pytest.raises(SliceError, match=r"Snowflake catalog .*row count 13"):
        select(manifest, contract, drifted)
