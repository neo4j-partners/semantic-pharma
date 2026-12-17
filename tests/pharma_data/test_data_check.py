"""A golden key is built only from data files that match their manifest."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pharma_data.golden.build import build_golden, build_holdout
from pharma_data.golden.data_check import DataMismatchError, check_data
from pharma_load.content_hash import file_problem
from pharma_semantic.shared.manifest import load_manifest

TABLE = "databricks/core/product.parquet"
KNOWLEDGE = "knowledge/lead_times.json"


@pytest.fixture
def copy(data_dir: Path, tmp_path: Path) -> Path:
    target = tmp_path / "data"
    shutil.copytree(data_dir, target)
    return target


def test_every_generated_file_holds_its_manifest_hash(data_dir: Path) -> None:
    manifest = load_manifest(data_dir / "manifest.json")
    check_data(data_dir, manifest)
    first = manifest.tables[0]
    columns = [(c.name, c.type) for c in first.columns]
    assert file_problem("t", data_dir / first.path, first.content_hash, columns) is None


def test_an_edited_table_value_stops_the_golden_build(
    copy: Path, tmp_path: Path
) -> None:
    path = copy / TABLE
    table = pq.read_table(path)
    position = len(table.schema.names) - 1
    values = table.column(position).to_pylist()
    values[0] = "edited"
    column = pa.array(values, type=table.schema.field(position).type)
    edited = table.set_column(position, table.schema.field(position), column)
    pq.write_table(edited, path)
    with pytest.raises(DataMismatchError, match=r"product: content hash"):
        build_golden(copy, tmp_path / "out")
    with pytest.raises(DataMismatchError, match=r"product: content hash"):
        build_holdout(copy, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_an_edited_knowledge_file_stops_the_golden_build(
    copy: Path, tmp_path: Path
) -> None:
    path = copy / KNOWLEDGE
    path.write_text(path.read_text() + " ")
    with pytest.raises(DataMismatchError, match="knowledge lead_times: content hash"):
        build_golden(copy, tmp_path / "out")


def test_a_missing_file_stops_the_golden_build(copy: Path, tmp_path: Path) -> None:
    (copy / TABLE).unlink()
    with pytest.raises(DataMismatchError, match=r"product: file .* not found"):
        build_golden(copy, tmp_path / "out")


def test_an_empty_hash_is_not_a_pass(copy: Path, tmp_path: Path) -> None:
    document = json.loads((copy / "manifest.json").read_text())
    document["tables"][0]["content_hash"] = ""
    (copy / "manifest.json").write_text(json.dumps(document))
    with pytest.raises(DataMismatchError, match="the manifest has no content hash"):
        build_golden(copy, tmp_path / "out")


def test_an_edited_manifest_hash_stops_the_golden_build(
    copy: Path, tmp_path: Path
) -> None:
    document = json.loads((copy / "manifest.json").read_text())
    document["manifest_hash"] = "0" * 64
    (copy / "manifest.json").write_text(json.dumps(document))
    with pytest.raises(DataMismatchError, match="does not cover them"):
        build_golden(copy, tmp_path / "out")


def test_a_table_the_golden_reads_but_the_manifest_omits_stops_the_build(
    copy: Path, tmp_path: Path
) -> None:
    document = json.loads((copy / "manifest.json").read_text())
    document["tables"] = [t for t in document["tables"] if t["name"] != "product"]
    (copy / "manifest.json").write_text(json.dumps(document))
    with pytest.raises(DataMismatchError, match="product: not in the manifest"):
        build_golden(copy, tmp_path / "out")


def test_a_knowledge_file_the_golden_reads_but_the_manifest_omits_stops_the_build(
    copy: Path, tmp_path: Path
) -> None:
    document = json.loads((copy / "manifest.json").read_text())
    document["knowledge"] = [
        k for k in document["knowledge"] if k["name"] != "lead_times"
    ]
    (copy / "manifest.json").write_text(json.dumps(document))
    with pytest.raises(
        DataMismatchError, match="knowledge lead_times: not in the manifest"
    ):
        build_golden(copy, tmp_path / "out")
