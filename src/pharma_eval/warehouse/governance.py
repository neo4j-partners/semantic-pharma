"""The reload guard, and the governance facts the auditor shares with it.

pharma-dbx compile writes sql/40_governance.sql from the hand-written governance. It
sets the column masks and row filters that UC enforces. A reload of the tables drops
them, so before any run on the Databricks warehouse the harness reads
information_schema.column_masks and row_filters and refuses to start if one is gone.

The guard checks the deployed compile at the path its caller passes in. The
benchmark run setup, DatabricksRun in pharma_eval.candidate, passes its deployed_sql
to pharma_eval.tools.preflight.check_databricks_governance. It never falls back to
the hand-written file. The auditor scores against the hand-written
semantic/databricks/governance/40_governance.sql, so its results do not depend on a
local file. The guard refuses to start when the two disagree on the row filters.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import MappingProxyType

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend, SqlExecutionError
from pharma_semantic.shared.reference_sql import sql_str
from pharma_semantic.shared.tool_contract import TIMEOUT_S
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames
from pharma_settings.roles import Role

_BUNDLED_SOURCE = Path(__file__).with_name("40_governance.sql")
GOVERNANCE_SQL = (
    _BUNDLED_SOURCE
    if _BUNDLED_SOURCE.is_file()
    else Path(__file__).resolve().parents[3]
    / "semantic"
    / "databricks"
    / "governance"
    / "40_governance.sql"
)
"""The hand-written governance, the source of the auditor's defaults."""
COMPILE = (
    "run `pharma-dbx compile --manifest data/manifest.json --data data "
    "--out data/semantic/databricks`"
)
REDEPLOY = (
    "run `pharma-dbx deploy --manifest data/manifest.json --data data "
    "--profile <admin profile> --var WAREHOUSE_ID=<warehouse id> --only metadata`"
)
MAX_ROWS = 1000

_NAME = r"`?[\w]+`?(?:\.`?[\w]+`?)*"
_FUNCTION = re.compile(
    rf"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+({_NAME})(.*?);\s*$",
    re.IGNORECASE | re.DOTALL | re.MULTILINE,
)
_GROUP = re.compile(r"is_account_group_member\(\s*'([^']+)'\s*\)", re.IGNORECASE)
_SET_MASK = re.compile(
    rf"ALTER\s+TABLE\s+({_NAME})\s+ALTER\s+COLUMN\s+({_NAME})\s+SET\s+MASK\s+({_NAME})",
    re.IGNORECASE,
)
_SET_FILTER = re.compile(
    rf"ALTER\s+TABLE\s+({_NAME})\s+SET\s+ROW\s+FILTER\s+({_NAME})", re.IGNORECASE
)


def _name(raw: str) -> str:
    return raw.replace("`", "").lower()


@dataclass(frozen=True)
class ColumnMask:
    table: str
    column: str
    function: str


@dataclass(frozen=True)
class RowFilter:
    table: str
    function: str
    permitted_roles: frozenset[str]

    @property
    def excluded_roles(self) -> frozenset[str]:
        """Roles whose principals see no rows: every role the filter does not admit."""
        return frozenset(r.value for r in Role) - self.permitted_roles


@dataclass(frozen=True)
class Governance:
    """The masks and row filters 40_governance.sql sets, with fully qualified names."""

    masks: tuple[ColumnMask, ...]
    row_filters: tuple[RowFilter, ...]

    @classmethod
    def parse(cls, text: str, resources: ResourceNames = DEFAULT_NAMES) -> Governance:
        roles = {resources.group(role.value).upper(): role.value for role in Role}
        groups = {
            _name(m.group(1)): frozenset(
                roles.get(group.upper(), group.upper())
                for group in _GROUP.findall(m.group(2))
            )
            for m in _FUNCTION.finditer(text)
        }
        masks = tuple(
            ColumnMask(_name(m.group(1)), _name(m.group(2)), _name(m.group(3)))
            for m in _SET_MASK.finditer(text)
        )
        filters = tuple(
            RowFilter(
                _name(m.group(1)),
                _name(m.group(2)),
                groups.get(_name(m.group(2)), frozenset()),
            )
            for m in _SET_FILTER.finditer(text)
        )
        return cls(masks=masks, row_filters=filters)

    @classmethod
    def load(cls, path: Path = GOVERNANCE_SQL) -> Governance:
        if not path.is_file():
            raise ConfigError(f"governance source {path} is missing")
        return cls.parse(path.read_text(encoding="utf-8"))

    def row_filter_exclusions(self) -> dict[str, frozenset[str]]:
        """Bare table name to the roles its row filter excludes."""
        return {f.table.split(".")[-1]: f.excluded_roles for f in self.row_filters}


@cache
def default_row_filter_exclusions() -> Mapping[str, frozenset[str]]:
    """Row filter exclusions from the hand-written 40_governance.sql."""
    return MappingProxyType(Governance.load().row_filter_exclusions())


def load_deployed_governance(path: Path) -> Governance:
    """The governance of the deployed compile at ``path``, for the reload guard.

    A missing file is a config error. The hand-written file is not a stand-in,
    because it can differ from what was deployed. The deployed row filters must
    match the ones the auditor scores against.
    """
    if not path.is_file():
        raise ConfigError(
            f"the deployed governance {path} is missing. The reload guard reads the "
            f"deployed compile, not the hand-written one; {COMPILE}, or pass the path "
            "of the deployed compile."
        )
    resources = ResourceNames.from_env()
    deployed = Governance.parse(path.read_text(encoding="utf-8"), resources)
    scored = dict(default_row_filter_exclusions())
    if deployed.row_filter_exclusions() != scored:
        raise ConfigError(
            f"the row filters in {path} differ from {GOVERNANCE_SQL}, which the "
            "auditor scores against. Deploy a compile of the same hand-written "
            "governance."
        )
    table_catalogs = {resources.data_catalog, resources.foreign_catalog}
    controls: tuple[ColumnMask | RowFilter, ...] = (
        *deployed.masks,
        *deployed.row_filters,
    )
    if any(
        control.table.partition(".")[0] not in table_catalogs
        or control.function.partition(".")[0] != resources.semantic_catalog
        for control in controls
    ):
        raise ConfigError(
            f"the deployed governance {path} targets different catalogs; "
            "compile it for the active resource settings."
        )
    return deployed


def _tables_sql(view: str, columns: str, tables: Iterable[str]) -> tuple[str, ...]:
    """information_schema queries restricted to the expected tables, one per
    catalog, because each catalog has its own information_schema."""
    by_catalog: dict[str, list[str]] = {}
    for name in sorted(set(tables)):
        catalog, rest = name.split(".", 1)
        by_catalog.setdefault(catalog, []).append(rest)
    return tuple(
        f"SELECT {columns} FROM {catalog}.information_schema.{view} "  # noqa: S608
        "WHERE lower(concat(table_schema, '.', table_name)) "
        f"IN ({', '.join(sql_str(key) for key in keys)})"
        for catalog, keys in by_catalog.items()
    )


# Unity Catalog's information_schema.column_masks has table_catalog, table_schema,
# table_name, column_name, mask_name and using_columns; row_filters has
# table_catalog, table_schema, table_name, filter_name and target_columns.
# mask_name and filter_name are already fully qualified (catalog.schema.function).
def masks_sql(expected: Governance) -> tuple[str, ...]:
    return _tables_sql(
        "column_masks",
        "table_catalog, table_schema, table_name, column_name, mask_name",
        (m.table for m in expected.masks),
    )


def filters_sql(expected: Governance) -> tuple[str, ...]:
    return _tables_sql(
        "row_filters",
        "table_catalog, table_schema, table_name, filter_name",
        (f.table for f in expected.row_filters),
    )


def _fq(*parts: object) -> str:
    return ".".join(str(p) for p in parts).lower()


def check_governance(
    backend: SqlBackend, principals: Iterable[Principal], expected: Governance
) -> None:
    """Refuse to start a run when a mask or row filter from expected is missing.

    information_schema shows only the objects a principal can use, so the check
    queries as every given principal and takes the union. Each catalog of the
    expected tables gets its own query.
    """
    found_masks: set[ColumnMask] = set()
    found_filters: set[tuple[str, str]] = set()
    for principal in principals:
        try:
            for sql in masks_sql(expected):
                out = backend.execute(sql, principal, MAX_ROWS, TIMEOUT_S)
                found_masks |= {
                    ColumnMask(_fq(*r[0:3]), str(r[3]).lower(), _fq(r[4]))
                    for r in out.rows
                }
            for sql in filters_sql(expected):
                out = backend.execute(sql, principal, MAX_ROWS, TIMEOUT_S)
                found_filters |= {(_fq(*r[0:3]), _fq(r[3])) for r in out.rows}
        except SqlExecutionError as exc:
            raise ConfigError(
                f"could not read Unity Catalog governance as {principal.name}: {exc}"
            ) from exc
    missing = [
        f"mask {m.function} on {m.table}.{m.column}"
        for m in expected.masks
        if m not in found_masks
    ] + [
        f"row filter {f.function} on {f.table}"
        for f in expected.row_filters
        if (f.table, f.function) not in found_filters
    ]
    if missing:
        raise ConfigError(
            "Unity Catalog governance is missing "
            f"{'; '.join(missing)}. A table reload drops it; {REDEPLOY}."
        )
