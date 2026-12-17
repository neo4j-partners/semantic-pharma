"""Local fixture and fakes for the loader tests.

DuckDB stands in for both platforms:

- ``pharma_demo.duckdb`` is the Databricks workspace. Its catalog is
  ``pharma_demo`` and the fake UC volume is a local folder.
- ``SUPPLY_DEMO.duckdb`` is the Fabric Lakehouse. The fake ``fab`` CLI and the
  fake OneLake HTTP API both create its tables straight from the parquet, as
  the Lakehouse does.
- The ``supply_demo`` foreign catalog is the Lakehouse file attached read-only
  to the Databricks stand-in. ``FakeDatabricksEngine`` makes it behave like a
  OneLake foreign catalog: no information_schema, only SHOW TABLES and
  DESCRIBE TABLE.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

import duckdb
import pytest

from pharma_load.azure_auth import AzureAuth
from pharma_load.cli import Clients
from pharma_load.dialects import Dialect, DuckDbDialect
from pharma_load.engines import DuckDbEngine, EngineError, Row
from pharma_load.fabric_api import Pacing
from pharma_load.fabric_loader import OneLakeApiLoader
from pharma_semantic.shared.manifest import FEDERATED_CATALOG

from ._fabric_fakes import (
    LAKEHOUSE_ID,
    WORKSPACE_ID,
    FakeOneLakeHttp,
    FakeTokens,
)
from ._fixture_data import FixtureTable, default_tables, write_fixture

VOLUME = "/Volumes/pharma_demo/staging/load"


class FakeVolume:
    """The Databricks Files API, writing into a local folder."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.uploads: list[tuple[str, bool]] = []

    def local(self, file_path: str) -> str:
        assert file_path.startswith("/Volumes/"), file_path
        return str(self.root / file_path.removeprefix("/Volumes/"))

    def upload(self, file_path: str, contents: BinaryIO, *, overwrite: bool) -> None:
        target = Path(self.local(file_path))
        if target.exists() and not overwrite:
            raise FileExistsError(file_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents.read())
        self.uploads.append((file_path, overwrite))


_CATALOG_METADATA = re.compile(
    r"information_schema|duckdb_columns|duckdb_tables", re.IGNORECASE
)
_SHOW_TABLES = re.compile(r'^SHOW TABLES IN "([^"]+)"\."([^"]+)"$', re.IGNORECASE)
_DESCRIBE = re.compile(
    r'^DESCRIBE TABLE "([^"]+)"\."([^"]+)"\."([^"]+)"$', re.IGNORECASE
)
_GOVERNANCE_VIEW = re.compile(
    r'^SELECT \* FROM "([^"]+)"\.information_schema\.(row_filters|column_masks)$',
    re.IGNORECASE,
)


@dataclass
class FakeGovernance:
    """What Unity Catalog's information_schema lists as governed.

    The rows are (catalog, schema, table) for row filters and (catalog, schema,
    table, column) for column masks. The fake does not apply them: a test
    changes the data to what the governed view would return.
    """

    row_filters: list[tuple[str, str, str]] = field(default_factory=list)
    column_masks: list[tuple[str, str, str, str]] = field(default_factory=list)


class FakeDatabricksEngine:
    """The Databricks stand-in's catalog metadata, on top of DuckDB.

    - The ``supply_demo`` foreign catalog has no information_schema, like a
      OneLake foreign catalog. Any catalog metadata query on it fails, even
      though DuckDB itself could answer it. Only SHOW TABLES and DESCRIBE TABLE
      work, with Databricks' row shapes and lower-case table names.
    - ``<catalog>.information_schema.row_filters`` and ``column_masks`` answer
      from ``governance`` when it is set, empty by default. When a test sets it
      to None they reach DuckDB, which has no such views, so the lookup fails as
      it would without permission.
    """

    def __init__(self, inner: DuckDbEngine, governance: FakeGovernance | None) -> None:
        self._inner = inner
        self._governance = governance
        self.statements: list[str] = []

    @property
    def dialect(self) -> Dialect:
        return self._inner.dialect

    def query(self, sql: str) -> list[Row]:
        self.statements.append(sql)
        statement = sql.strip()
        if match := _SHOW_TABLES.match(statement):
            return self._show_tables(*match.groups())
        if match := _DESCRIBE.match(statement):
            return self._describe(*match.groups())
        if (match := _GOVERNANCE_VIEW.match(statement)) and self._governance:
            return self._governance_rows(*match.groups())
        if FEDERATED_CATALOG in sql.lower() and _CATALOG_METADATA.search(sql):
            raise EngineError(
                "databricks: [TABLE_OR_VIEW_NOT_FOUND] The table or view "
                f"{FEDERATED_CATALOG}.information_schema.columns cannot be found"
            )
        return self._inner.query(sql)

    def execute(self, sql: str) -> None:
        self._inner.execute(sql)

    def _where(self, catalog: str, schema: str) -> str:
        literal = self.dialect.literal
        return (
            f"WHERE lower(database_name) = lower({literal(catalog)}) "
            f"AND lower(schema_name) = lower({literal(schema)})"
        )

    def _show_tables(self, catalog: str, schema: str) -> list[Row]:
        rows = self._inner.query(
            f"SELECT table_name FROM duckdb_tables() {self._where(catalog, schema)}"
        )
        return [(schema.lower(), str(row[0]).lower(), False) for row in rows]

    def _describe(self, catalog: str, schema: str, table: str) -> list[Row]:
        rows = self._inner.query(
            "SELECT column_name, data_type, comment FROM duckdb_columns() "
            f"{self._where(catalog, schema)} "
            f"AND lower(table_name) = lower({self.dialect.literal(table)}) "
            "ORDER BY column_index"
        )
        if not rows:
            raise EngineError(
                "databricks: [TABLE_OR_VIEW_NOT_FOUND] The table or view "
                f"{catalog}.{schema}.{table} cannot be found"
            )
        # Databricks follows the columns with metadata sections. The partition
        # section repeats a column name, so a parser that reads past the blank
        # row counts that column twice.
        return [
            *rows,
            ("", "", ""),
            ("# Partition Information", "", ""),
            ("# col_name", "data_type", "comment"),
            (rows[0][0], rows[0][1], None),
        ]

    def _governance_rows(self, catalog: str, view: str) -> list[Row]:
        assert self._governance is not None
        listed: list[tuple[str, ...]] = (
            list(self._governance.row_filters)
            if view.lower() == "row_filters"
            else list(self._governance.column_masks)
        )
        # The rows lead with the columns verify reads, then the function name.
        return [
            (*row, f"{catalog}.governance.fn")
            for row in listed
            if row[0].lower() == catalog.lower()
        ]


@dataclass
class LocalPlatforms:
    """Both platforms on local DuckDB files, plus their fakes."""

    root: Path
    manifest_path: Path
    volume: FakeVolume
    http: FakeOneLakeHttp
    tokens: FakeTokens
    sleeps: list[float] = field(default_factory=list)
    governance: FakeGovernance | None = field(default_factory=FakeGovernance)
    engines: list[FakeDatabricksEngine] = field(default_factory=list)

    @property
    def dbx_db(self) -> Path:
        return self.root / "pharma_demo.duckdb"

    @property
    def fabric_db(self) -> Path:
        return self.root / "SUPPLY_DEMO.duckdb"

    @property
    def foreign_db(self) -> Path:
        """The file the foreign catalog reads. Tests may point it at a copy."""
        override = self.root / "foreign.duckdb"
        return override if override.exists() else self.fabric_db

    def dialect(self) -> DuckDbDialect:
        return DuckDbDialect(path_resolver=self.volume.local)

    def set_governance(
        self,
        row_filters: Sequence[tuple[str, str, str]] = (),
        column_masks: Sequence[tuple[str, str, str, str]] = (),
    ) -> None:
        """List row filters and masks in the fake Databricks information_schema."""
        self.governance = FakeGovernance(list(row_filters), list(column_masks))

    @contextmanager
    def databricks_engine(
        self, *, foreign: bool = True
    ) -> Iterator[FakeDatabricksEngine]:
        with duckdb.connect(str(self.dbx_db)) as connection:
            if foreign and self.foreign_db.exists():
                connection.execute(
                    f"ATTACH '{self.foreign_db}' AS {FEDERATED_CATALOG} (READ_ONLY)"
                )
            engine = FakeDatabricksEngine(
                DuckDbEngine(connection, self.dialect()), self.governance
            )
            self.engines.append(engine)
            yield engine

    @contextmanager
    def fabric_engine(self, database: str = "SUPPLY_DEMO") -> Iterator[DuckDbEngine]:
        assert database == self.fabric_db.stem
        with duckdb.connect(str(self.fabric_db), read_only=True) as connection:
            yield DuckDbEngine(connection)

    def auth(self) -> AzureAuth:
        return AzureAuth(self.tokens, self.http.transport)

    def api_loader(self) -> OneLakeApiLoader:
        return OneLakeApiLoader(
            self.auth(),
            WORKSPACE_ID,
            LAKEHOUSE_ID,
            pacing=Pacing(sleep=self.sleeps.append),
        )

    def clients(self) -> Clients:
        return Clients(
            databricks_engine=self.databricks_engine,
            fabric_engine=self.fabric_engine,
            volume_files=lambda: self.volume,
            staging_volume=lambda: VOLUME,
            fabric_loader=self.api_loader,
        )

    def run_sql(self, db: Path, *statements: str) -> None:
        """Tamper with a platform after a load, to prove verify notices."""
        with duckdb.connect(str(db)) as connection:
            for statement in statements:
                connection.execute(statement)


@pytest.fixture
def fixture_tables() -> list[FixtureTable]:
    return default_tables()


@pytest.fixture
def make_platforms(tmp_path: Path) -> Callable[..., LocalPlatforms]:
    def make(tables: Sequence[FixtureTable] | None = None) -> LocalPlatforms:
        manifest_path = write_fixture(tmp_path, tables)
        onelake = tmp_path / "onelake"
        lakehouse_db = tmp_path / "SUPPLY_DEMO.duckdb"
        return LocalPlatforms(
            root=tmp_path,
            manifest_path=manifest_path,
            volume=FakeVolume(tmp_path / "volumes"),
            http=FakeOneLakeHttp(onelake, lakehouse_db),
            tokens=FakeTokens(),
        )

    return make


@pytest.fixture
def platforms(make_platforms: Callable[..., LocalPlatforms]) -> LocalPlatforms:
    return make_platforms()
