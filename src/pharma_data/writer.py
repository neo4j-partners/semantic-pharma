"""Write generated tables to parquet, knowledge files to JSON, and the manifest.

Content hashes cover the data, not the parquet bytes. Each column is cast to
strings by arrow, then hashed together with its name and SQL type.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from pharma_data.master import Columns, Tables
from pharma_data.spec import AS_OF, TABLES, TableSpec
from pharma_load.content_hash import table_content_hash

MANIFEST_NAME = "manifest.json"
KNOWLEDGE_DIR = "knowledge"


def to_arrow(spec: TableSpec, columns: Columns) -> pa.Table:
    """Build an arrow table with exactly the spec's columns and types."""
    extra = set(columns) - set(spec.column_names)
    missing = set(spec.column_names) - set(columns)
    if extra or missing:
        raise ValueError(
            f"{spec.key}: extra {sorted(extra)}, missing {sorted(missing)}"
        )
    schema = spec.arrow_schema()
    arrays = [pa.array(columns[f.name], type=f.type) for f in schema]
    return pa.Table.from_arrays(arrays, schema=schema)


def table_hash(spec: TableSpec, table: pa.Table) -> str:
    return table_content_hash([(c.name, c.type) for c in spec.columns], table)


def knowledge_bytes(records: list[dict[str, object]]) -> bytes:
    return (json.dumps(records, sort_keys=True, indent=2) + "\n").encode()


def manifest_hash(hashes: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(hashes)).encode()).hexdigest()


def write_all(
    tables: Tables, knowledge: dict[str, list[dict[str, object]]], seed: int, out: Path
) -> dict[str, object]:
    """Write every table and knowledge file under out and return the manifest."""
    entries: list[dict[str, object]] = []
    hashes: list[str] = []
    for spec in TABLES:
        table = to_arrow(spec, tables[spec.key])
        path = out / spec.path
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, path)
        content_hash = table_hash(spec, table)
        hashes.append(content_hash)
        entries.append(
            {
                "platform": spec.platform,
                "namespace": spec.namespace,
                "name": spec.name,
                "path": spec.path,
                "row_count": table.num_rows,
                "content_hash": content_hash,
                "comment": spec.comment,
                "columns": [
                    {"name": c.name, "type": c.type, "comment": c.comment}
                    for c in spec.columns
                ],
            }
        )
    know_entries: list[dict[str, object]] = []
    (out / KNOWLEDGE_DIR).mkdir(parents=True, exist_ok=True)
    for name, records in knowledge.items():
        rel = f"{KNOWLEDGE_DIR}/{name}.json"
        data = knowledge_bytes(records)
        (out / rel).write_bytes(data)
        content_hash = hashlib.sha256(data).hexdigest()
        hashes.append(content_hash)
        know_entries.append({"name": name, "path": rel, "content_hash": content_hash})
    manifest: dict[str, object] = {
        "seed": seed,
        "as_of": AS_OF.isoformat(),
        "manifest_hash": manifest_hash(hashes),
        "tables": entries,
        "knowledge": know_entries,
    }
    (out / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
