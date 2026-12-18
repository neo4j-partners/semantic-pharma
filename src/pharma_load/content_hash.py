"""Recompute a data file's content hash, as the generator wrote it into the manifest.

A table's hash covers each column's name, type and values, read back from the
parquet file. A knowledge file's hash is the sha256 of its bytes. The loaders and
the golden build compare these with the manifest before they use a file.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ColumnTypes = Sequence[tuple[str, str]]


def table_content_hash(columns: ColumnTypes, table: pa.Table) -> str:
    """The hash of ``table`` over its ``columns``, each a name and a SQL type."""
    digest = hashlib.sha256()
    for name, sql_type in columns:
        values = table.column(name).cast(pa.string()).to_pylist()
        payload = json.dumps([name, sql_type, values], separators=(",", ":"))
        digest.update(payload.encode())
    return digest.hexdigest()


def file_problem(
    label: str, path: Path, expected: str, columns: ColumnTypes | None = None
) -> str | None:
    """Why the file at ``path`` does not hold ``expected``, or None when it does.

    A table file passes its ``columns``. A knowledge file passes none. An empty
    ``expected`` is a problem, since there is nothing to compare with.
    """
    if not expected:
        return f"{label}: the manifest has no content hash"
    if not path.is_file():
        return f"{label}: file {path} not found"
    if columns is None:
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        actual = table_content_hash(columns, pq.read_table(path))
    if actual != expected:
        return f"{label}: content hash {actual} does not match manifest {expected}"
    return None
