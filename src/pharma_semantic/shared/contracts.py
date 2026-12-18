"""Derive ``contracts/tables.json`` from the C1 manifest and the frozen metadata.

Names, types, paths, row counts and hashes come from the manifest. Table comments
and NOT NULL columns come from ``warehouse_metadata.yaml``, so ``describe_table``
serves the same metadata level as the original experiment. Column comments are
always null, as in the original. The ``governance`` block is for the layer
builders and the auditor. Base tools never return it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pharma_semantic.shared.knowledge import KnowledgeBase
from pharma_semantic.shared.manifest import Manifest, TableEntry
from pharma_settings import REPO_DIR

TABLES_CONTRACT = "tables.json"
_BUNDLED_TABLES = Path(__file__).with_name(TABLES_CONTRACT)
FROZEN_TABLES_PATH = (
    _BUNDLED_TABLES
    if _BUNDLED_TABLES.is_file()
    else REPO_DIR / "contracts" / TABLES_CONTRACT
)
CONTRACT_VERSION = 1


def _table(entry: TableEntry, kb: KnowledgeBase) -> dict[str, Any]:
    meta = kb.metadata_of(entry.fq_name)
    if meta is not None and meta.comment_recovered:
        comment = meta.comment
    else:
        comment = entry.comment or None
    not_null = set(meta.not_null) if meta else set()
    status = kb.status_of(entry.fq_name)
    return {
        "fq_name": entry.fq_name,
        "platform": entry.platform.value,
        "namespace": entry.namespace,
        "name": entry.name,
        "federated_name": entry.federated_name,
        "path": entry.path,
        "row_count": entry.row_count,
        "content_hash": entry.content_hash,
        "comment": comment,
        "columns": [
            {
                "name": c.name,
                "type": c.type,
                "nullable": "NO" if c.name in not_null else "YES",
                "comment": None,
            }
            for c in entry.columns
        ],
        "governance": {
            "status": status.status if status else "ratified",
            "replaced_by": status.replaced_by if status else None,
        },
    }


def build_tables_contract(manifest: Manifest, kb: KnowledgeBase) -> dict[str, Any]:
    return {
        "contract": "C1",
        "version": CONTRACT_VERSION,
        "manifest_hash": manifest.manifest_hash,
        "as_of": manifest.as_of,
        "seed": manifest.seed,
        "tables": [_table(t, kb) for t in manifest.tables],
    }


def write_tables_contract(manifest: Manifest, kb: KnowledgeBase, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / TABLES_CONTRACT
    payload = build_tables_contract(manifest, kb)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
