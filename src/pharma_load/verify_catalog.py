"""Read verification metadata and Unity Catalog governance."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pharma_load.engines import EngineError, Row, SqlEngine

TableRef = tuple[str, str, str]


@dataclass(frozen=True)
class CatalogReader:
    """How one target lists its tables and reads their columns.

    ``columns`` returns rows shaped like ``Dialect.columns_sql``: (name, type,
    precision, scale, comment). ``table_names`` returns the lower-case table
    names in one schema.
    """

    columns: Callable[[SqlEngine, TableRef], list[Row]]
    table_names: Callable[[SqlEngine, str, str], set[str]]


def _schema_columns(engine: SqlEngine, ref: TableRef) -> list[Row]:
    return engine.query(engine.dialect.columns_sql(*ref))


def _schema_table_names(engine: SqlEngine, catalog: str, schema: str) -> set[str]:
    rows = engine.query(engine.dialect.list_tables_sql(catalog, schema))
    return {str(row[0]).lower() for row in rows}


def show_tables_sql(engine: SqlEngine, catalog: str, schema: str) -> str:
    dialect = engine.dialect
    return f"SHOW TABLES IN {dialect.quote(catalog)}.{dialect.quote(schema)}"


def describe_table_sql(engine: SqlEngine, ref: TableRef) -> str:
    return f"DESCRIBE TABLE {engine.dialect.table_ref(*ref)}"


def parse_show_tables(rows: list[Row]) -> set[str]:
    """Lower-case table names from SHOW TABLES rows.

    Databricks returns rows of (database, tableName, isTemporary). Temporary
    views belong to the session, not the schema, so they are left out.
    """
    return {str(row[1]).lower() for row in rows if not row[2]}


def parse_describe(rows: list[Row]) -> list[Row]:
    """Turn DESCRIBE TABLE rows of (col_name, data_type, comment) into column rows.

    The columns end at the first blank or ``#`` row, where the partition and
    metadata sections begin. Precision and scale are None because data_type
    spells them out, as in ``decimal(18,6)``.
    """
    columns: list[Row] = []
    for row in rows:
        name = "" if row[0] is None else str(row[0]).strip()
        if not name or name.startswith("#"):
            break
        comment = row[2] if len(row) > 2 else None
        columns.append((name, str(row[1]), None, None, comment))
    return columns


def _described_columns(engine: SqlEngine, ref: TableRef) -> list[Row]:
    return parse_describe(engine.query(describe_table_sql(engine, ref)))


def _shown_table_names(engine: SqlEngine, catalog: str, schema: str) -> set[str]:
    return parse_show_tables(engine.query(show_tables_sql(engine, catalog, schema)))


INFORMATION_SCHEMA = CatalogReader(_schema_columns, _schema_table_names)
# A OneLake foreign catalog has no information_schema, and
# system.information_schema lags behind it, so it is read with SHOW TABLES and
# DESCRIBE TABLE instead.
SHOW_AND_DESCRIBE = CatalogReader(_described_columns, _shown_table_names)


def _lower(ref: TableRef) -> TableRef:
    catalog, schema, table = ref
    return (catalog.lower(), schema.lower(), table.lower())


@dataclass(frozen=True)
class Governance:
    """Row filters and column masks on Databricks tables, by lower-case name."""

    row_filters: frozenset[TableRef] = frozenset()
    masks: frozenset[tuple[str, str, str, str]] = frozenset()

    def has_row_filter(self, ref: TableRef) -> bool:
        return _lower(ref) in self.row_filters

    def masked_columns(self, ref: TableRef) -> set[str]:
        key = _lower(ref)
        return {
            column
            for catalog, schema, table, column in self.masks
            if (catalog, schema, table) == key
        }


NO_GOVERNANCE = Governance()


class GovernanceReadError(EngineError):
    """The row filters and column masks of a catalog could not be read."""


def _governance_sql(engine: SqlEngine, catalog: str, view: str) -> str:
    return f"SELECT * FROM {engine.dialect.quote(catalog)}.information_schema.{view}"


def read_governance(engine: SqlEngine, catalogs: list[str]) -> Governance:
    """Read the row filters and column masks set in the given catalogs.

    This reads each catalog's own ``information_schema.row_filters`` and
    ``column_masks``, Unity Catalog's record of what is set, with one query
    per view and catalog. DESCRIBE TABLE EXTENDED would take a query per table,
    and the layout of its governance rows varies between runtime versions. A
    catalog's own information_schema holds only that catalog, so the query
    needs no filter. The columns are read by position (catalog, schema, table,
    then the masked column) because that order is the same however the views
    spell the names (table_catalog or catalog_name).

    When the lookup fails, for a missing permission or on an engine without
    these views, it raises GovernanceReadError. An empty result would read as
    nothing governed, and the verify would report a masked table as a load
    failure.
    """
    filters: set[TableRef] = set()
    masks: set[tuple[str, str, str, str]] = set()
    try:
        for catalog in catalogs:
            for row in engine.query(_governance_sql(engine, catalog, "row_filters")):
                filters.add(_lower((str(row[0]), str(row[1]), str(row[2]))))
            for row in engine.query(_governance_sql(engine, catalog, "column_masks")):
                table = _lower((str(row[0]), str(row[1]), str(row[2])))
                masks.add((*table, str(row[3]).lower()))
    except EngineError as err:
        raise GovernanceReadError(
            f"could not read row filters and column masks in {catalogs}: {err}"
        ) from err
    return Governance(frozenset(filters), frozenset(masks))
