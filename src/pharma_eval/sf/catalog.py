"""The native Snowflake table catalog, frozen from the live database.

snowflake.md step 6.2. Names, types, row counts and comments are what
INFORMATION_SCHEMA shows. contracts/tables.json only says which tables to keep
and which of them must carry a table comment. A column comment may be empty.
Nothing passes through the Round 1 name map, and the Round 1 catalog file stays
as it is until Phase 12, so this one has its own file.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pharma_eval.sf.plan import GOVERNED_VIEWS
from pharma_eval.sf.preflight import MAX_COLUMNS, TIMEOUT_S
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    SUPPLY_SCHEMA,
    TABLES_CONTRACT,
)
from pharma_settings import REPO_DIR

NATIVE_CATALOG = REPO_DIR / "eval" / "config" / "tables.snowflake.native.json"

Key = tuple[str, str]  # schema and table, as Snowflake shows them


class _ContractTable(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    fq_name: str
    platform: Literal["databricks", "fabric"]
    name: str
    comment: str | None

    @property
    def key(self) -> Key:
        """Where infra/snowflake loads this table."""
        if self.platform == "fabric":
            return SUPPLY_SCHEMA, self.name.upper()
        return self.fq_name.split(".")[-2].upper(), self.name.upper()


class _Contract(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    tables: tuple[_ContractTable, ...]


class _Row(BaseModel):
    """One INFORMATION_SCHEMA row. The fields are the columns that are read."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    table_schema: str = Field(min_length=1)
    table_name: str = Field(min_length=1)
    comment: str | None

    @property
    def key(self) -> Key:
        return self.table_schema, self.table_name


class _TableRow(_Row):
    row_count: int | None


class _ColumnRow(_Row):
    column_name: str = Field(min_length=1)
    ordinal_position: int
    is_nullable: Literal["YES", "NO"]
    data_type: str = Field(min_length=1)


@dataclass(frozen=True)
class NativeColumn:
    name: str
    type: str
    nullable: str
    comment: str | None


@dataclass(frozen=True)
class NativeTable:
    """One table, with the fields the base tools' table-catalog reader takes."""

    fq_name: str
    platform: str
    namespace: str
    name: str
    row_count: int | None
    comment: str | None
    columns: tuple[NativeColumn, ...]


@dataclass(frozen=True)
class FrozenCatalog:
    text: str  # the file's content
    hash: str
    tables: int
    left_out: tuple[str, ...]  # live tables that are not in the contract


def _read[RowT: _Row](
    backend: SqlBackend,
    principal: Principal,
    database: str,
    view: str,
    model: type[RowT],
) -> list[RowT]:
    fields = ", ".join(name.upper() for name in model.model_fields)
    sql = (
        f"SELECT {fields} FROM {database}.INFORMATION_SCHEMA.{view} "  # noqa: S608
        "WHERE TABLE_SCHEMA <> 'INFORMATION_SCHEMA'"
    )
    result = backend.execute(sql, principal, MAX_COLUMNS, TIMEOUT_S)
    if result.truncated:
        raise ConfigError(f"INFORMATION_SCHEMA.{view} has more than {MAX_COLUMNS} rows")
    names = [column.lower() for column in result.columns]
    try:
        return [
            model.model_validate(dict(zip(names, row, strict=True)))
            for row in result.rows
        ]
    except ValidationError as error:
        raise ConfigError(
            f"INFORMATION_SCHEMA.{view} row has an unexpected shape: {error}"
        ) from error


def _count(backend: SqlBackend, principal: Principal, table: str) -> int:
    """The rows the principal sees. A row filter that shuts it out counts zero."""
    sql = f"SELECT COUNT(*) FROM {table}"  # noqa: S608 - names from the contract
    value = backend.execute(sql, principal, 1, TIMEOUT_S).rows[0][0]
    if not isinstance(value, int) or value < 1:
        raise ConfigError(f"cannot freeze the Snowflake catalog: {table}: no rows")
    return value


def _text(comment: str | None) -> str | None:
    return comment if comment and comment.strip() else None


def freeze_catalog(
    backend: SqlBackend, principal: Principal, database: str
) -> FrozenCatalog:
    """The catalog of database, in an order that no read can change.

    Raises a ConfigError that names every contract table that the database lacks,
    and every table comment that the contract has and the live table lacks.
    """
    contract = _Contract.model_validate_json(TABLES_CONTRACT.read_bytes())
    live = {
        row.key: row for row in _read(backend, principal, database, "TABLES", _TableRow)
    }
    columns: defaultdict[Key, list[_ColumnRow]] = defaultdict(list)
    for row in _read(backend, principal, database, "COLUMNS", _ColumnRow):
        columns[row.key].append(row)

    tables: list[NativeTable] = []
    problems: list[str] = []
    for wanted in contract.tables:
        schema, name = wanted.key
        table = live.get(wanted.key)
        if table is None:
            problems.append(f"{schema}.{name}: table missing")
            continue
        if not columns[wanted.key]:
            problems.append(f"{schema}.{name}: no columns")
        if wanted.comment and not _text(table.comment):
            problems.append(f"{schema}.{name}: table comment missing")
        row_count = table.row_count
        # A secure view has no row count, and the reader cannot see its table.
        if row_count is None and f"{schema}.{name}" in GOVERNED_VIEWS:
            view = f"{database}.{schema}.{name}"
            row_count = _count(backend, principal, view)
        tables.append(
            NativeTable(
                # The committed database: the reader swaps in SNOWFLAKE_DATABASE.
                fq_name=f"{COMMITTED_DATABASE}.{schema}.{name}",
                platform="snowflake",
                namespace=f"{COMMITTED_DATABASE}.{schema}",
                name=name,
                row_count=row_count,
                comment=_text(table.comment),
                columns=tuple(
                    NativeColumn(
                        name=c.column_name,
                        type=c.data_type,
                        nullable=c.is_nullable,
                        comment=_text(c.comment),
                    )
                    for c in sorted(
                        columns[wanted.key], key=lambda c: c.ordinal_position
                    )
                ),
            )
        )
    if problems:
        raise ConfigError("cannot freeze the Snowflake catalog: " + "; ".join(problems))

    records = [asdict(table) for table in tables]
    canonical = json.dumps(records, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    body = ",\n".join(f"    {json.dumps(record)}" for record in records)
    text = (
        f'{{\n  "database": {json.dumps(COMMITTED_DATABASE)},\n'
        f'  "hash": {json.dumps(digest)},\n'
        f'  "tables": [\n{body}\n  ]\n}}\n'
    )
    wanted_keys = {t.key for t in contract.tables}
    return FrozenCatalog(
        text=text,
        hash=digest,
        tables=len(tables),
        left_out=tuple(sorted(".".join(key) for key in live.keys() - wanted_keys)),
    )
