"""Contract C1: the generator's ``data/manifest.json`` and name resolution against it.

A table reference is ``<namespace>.<table>`` and a column reference adds
``.<column>``. Namespaces always have two parts: ``pharma_demo.<schema>`` for
Databricks, ``SUPPLY_DEMO.dbo`` for Fabric and ``supply_demo.dbo`` for the
federated view of the Fabric tables in Unity Catalog.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.resources import DEFAULT_NAMES

DATABRICKS_PREFIX = DEFAULT_NAMES.data_catalog
FABRIC_NAMESPACE = f"{DEFAULT_NAMES.lakehouse}.dbo"
FEDERATED_CATALOG = DEFAULT_NAMES.foreign_catalog
FEDERATED_NAMESPACE = f"{FEDERATED_CATALOG}.dbo"
SOURCE_PLATFORMS = (Platform.DATABRICKS, Platform.FABRIC)
"""The platforms the source data lives on. Snowflake is a query target, not one."""


@dataclass(frozen=True)
class ColumnEntry:
    name: str
    type: str
    comment: str = ""


@dataclass(frozen=True)
class TableEntry:
    platform: Platform
    namespace: str
    name: str
    path: str
    row_count: int
    content_hash: str
    comment: str
    columns: tuple[ColumnEntry, ...]

    @property
    def fq_name(self) -> str:
        return f"{self.namespace}.{self.name}"

    @property
    def federated_name(self) -> str | None:
        if self.platform is Platform.FABRIC:
            return f"{FEDERATED_NAMESPACE}.{self.name.lower()}"
        return None

    def column(self, name: str) -> ColumnEntry | None:
        return next((c for c in self.columns if c.name == name), None)


@dataclass(frozen=True)
class KnowledgeEntry:
    name: str
    path: str
    content_hash: str


@dataclass(frozen=True)
class Manifest:
    seed: int
    as_of: str
    manifest_hash: str
    tables: tuple[TableEntry, ...]
    knowledge: tuple[KnowledgeEntry, ...]

    def knowledge_entry(self, name: str) -> KnowledgeEntry | None:
        return next((k for k in self.knowledge if k.name == name), None)


class ManifestError(ValueError):
    """The manifest file is missing a field or has a malformed entry."""


def _field(raw: dict[str, Any], key: str, where: str) -> Any:
    if key not in raw:
        raise ManifestError(f"{where} has no {key!r} field")
    return raw[key]


def _hash(raw: dict[str, Any], where: str, *, required: bool) -> Any:
    if required:
        return _field(raw, "content_hash", where)
    return raw.get("content_hash", "")


def _table(raw: dict[str, Any], *, require_hashes: bool) -> TableEntry:
    where = f"table {raw.get('namespace')}.{raw.get('name')}"
    platform_name = _field(raw, "platform", where)
    try:
        platform = Platform(platform_name)
    except ValueError as exc:
        raise ManifestError(f"{where}: {exc}") from exc
    if platform not in SOURCE_PLATFORMS:
        allowed = " or ".join(SOURCE_PLATFORMS)
        raise ManifestError(f"{where}: no source data lives on {platform}, {allowed}")
    return TableEntry(
        platform=platform,
        namespace=_field(raw, "namespace", where),
        name=_field(raw, "name", where),
        path=_field(raw, "path", where),
        row_count=int(_field(raw, "row_count", where)),
        content_hash=_hash(raw, where, required=require_hashes),
        comment=raw.get("comment") or "",
        columns=tuple(
            ColumnEntry(
                _field(c, "name", where),
                _field(c, "type", f"{where} column {c.get('name')}"),
                c.get("comment") or "",
            )
            for c in _field(raw, "columns", where)
        ),
    )


def _knowledge(raw: dict[str, Any], *, require_hashes: bool) -> KnowledgeEntry:
    where = "knowledge entry"
    return KnowledgeEntry(
        name=_field(raw, "name", where),
        path=_field(raw, "path", where),
        content_hash=_hash(raw, where, required=require_hashes),
    )


def parse_manifest(raw: dict[str, Any], *, require_hashes: bool = True) -> Manifest:
    """Parse a manifest document into typed entries.

    Every C1 reader parses through here. ``require_hashes=False`` lets a table or
    knowledge entry omit ``content_hash``; it then reads as an empty string.
    """
    where = "manifest"
    try:
        return Manifest(
            seed=int(_field(raw, "seed", where)),
            as_of=_field(raw, "as_of", where),
            manifest_hash=_field(raw, "manifest_hash", where),
            tables=tuple(
                _table(t, require_hashes=require_hashes)
                for t in _field(raw, "tables", where)
            ),
            knowledge=tuple(
                _knowledge(k, require_hashes=require_hashes)
                for k in raw.get("knowledge", [])
            ),
        )
    except ManifestError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ManifestError(f"malformed manifest: {exc!r}") from exc


def load_manifest(path: Path) -> Manifest:
    with path.open(encoding="utf-8") as handle:
        return parse_manifest(json.load(handle))


@dataclass(frozen=True)
class Resolved:
    table: TableEntry
    column: ColumnEntry | None = None


class Catalog:
    """Resolves fully qualified table and column references against a manifest.

    Databricks and Fabric references must match the manifest spelling exactly.
    Federated references (``supply_demo.dbo.<table>``) are the lower-case form of
    the Fabric names.
    """

    def __init__(self, manifest: Manifest) -> None:
        self.manifest = manifest
        self._tables = {t.fq_name: t for t in manifest.tables}
        self._federated = {
            t.federated_name: t for t in manifest.tables if t.federated_name
        }

    def table(self, ref: str) -> TableEntry | None:
        return self._tables.get(ref) or self._federated.get(ref)

    def resolve(self, ref: str) -> Resolved | None:
        """Resolve a table or column reference, or return None if it is unknown."""
        parts = ref.split(".")
        if len(parts) == 3:
            table = self.table(ref)
            return Resolved(table) if table else None
        if len(parts) != 4:
            return None
        table_ref, column_name = ".".join(parts[:3]), parts[3]
        table = self.table(table_ref)
        if table is None:
            return None
        if table_ref in self._federated:
            column = next(
                (c for c in table.columns if c.name.lower() == column_name), None
            )
        else:
            column = table.column(column_name)
        return Resolved(table, column) if column else None

    def short_names(self) -> dict[str, TableEntry]:
        """Tables keyed by ``<schema>.<table>``, as prose cites them.

        Fabric has one schema, so prose never names its tables this way.
        """
        return {
            f"{t.namespace.split('.', 1)[1]}.{t.name}": t
            for t in self.manifest.tables
            if t.platform is not Platform.FABRIC
        }
