"""A loader refuses a parquet file whose data is not the manifest's data."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pharma_load.manifest import load_manifest
from pharma_load.report import LoadError, precheck_parquet

from ._fixture_data import write_fixture


def _manifest_path(tmp_path: Path) -> Path:
    return write_fixture(tmp_path)


def test_a_file_that_matches_its_hash_passes(tmp_path: Path) -> None:
    manifest = load_manifest(_manifest_path(tmp_path))
    precheck_parquet(list(manifest.tables))


def test_an_edited_value_with_the_same_shape_is_refused(tmp_path: Path) -> None:
    manifest = load_manifest(_manifest_path(tmp_path))
    table = manifest.tables[0]
    data = pq.read_table(table.path)
    for position, field in enumerate(data.schema):
        if pa.types.is_string(field.type):
            values = data.column(position).to_pylist()
            values[0] = "edited"
            column = pa.array(values, type=field.type)
            pq.write_table(data.set_column(position, field, column), table.path)
            break
    with pytest.raises(LoadError, match=rf"{table.qualified_name}: content hash"):
        precheck_parquet(list(manifest.tables))


def test_a_manifest_without_a_hash_is_refused(tmp_path: Path) -> None:
    manifest = load_manifest(_manifest_path(tmp_path))
    bare = replace(manifest.tables[0], content_hash="")
    with pytest.raises(LoadError, match="the manifest has no content hash"):
        precheck_parquet([bare])


def test_a_missing_hash_field_reads_as_an_empty_hash(tmp_path: Path) -> None:
    path = _manifest_path(tmp_path)
    document = json.loads(path.read_text())
    del document["tables"][0]["content_hash"]
    path.write_text(json.dumps(document))
    manifest = load_manifest(path)
    with pytest.raises(LoadError, match="the manifest has no content hash"):
        precheck_parquet(list(manifest.tables))
