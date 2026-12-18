"""Freeze the four Q1 source files and check a frozen selection [SLICE.1].

The first live comparison loads only the four tables Q1 reads. ``freeze`` copies
them from a seed-42 data folder into a fresh folder, next to ``q1_slice.json``:
the parent manifest hash, snapshot date, seed, and each table's logical and
Snowflake name, path, schema, row count and content hash. ``verify`` accepts a
frozen folder only when it holds exactly those four files, each with its
recorded hash and row count, and the record still matches
``contracts/tables.json`` and ``eval/config/tables.snowflake.json``. Both
warehouse builders and the four-table DuckDB check read the same verified
folder.

    uv run python -m pharma_eval.q1_slice freeze --data data --out <new folder>
    uv run python -m pharma_eval.q1_slice verify <folder>

Byte sizes are not checked: the content hash covers names, types and values.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, ValidationError

from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG, Catalog, snowflake_type
from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    TABLES_CONTRACT,
    SnowflakeNames,
)
from pharma_load.content_hash import file_problem
from pharma_semantic.shared.manifest import (
    DATABRICKS_PREFIX,
    Manifest,
    ManifestError,
    TableEntry,
    load_manifest,
)
from pharma_settings.resources import DEFAULT_NAMES

SLICE_TABLES = (
    f"{DATABRICKS_PREFIX}.raw_3p.rxt_wkly",
    f"{DATABRICKS_PREFIX}.biz.mkt_def_driver",
    f"{DATABRICKS_PREFIX}.core.product",
    f"{DATABRICKS_PREFIX}.ref.chnl",
)
"""The tables Q1 reads, in the order the slice records them."""

SLICE_MANIFEST = "q1_slice.json"
WEEK_COLUMN = "wk_end_dt"
"""The column holding the date each week ends."""
SLICE_NAME: Literal["Q1-four-tables"] = "Q1-four-tables"


class SliceError(ValueError):
    """The selection is not the frozen four-table slice. The message lists why."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(problems))


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class SliceColumn(_Record):
    name: str
    type: str


class SliceTable(_Record):
    fq_name: str
    snowflake_name: str
    path: str
    row_count: int
    content_hash: str
    columns: tuple[SliceColumn, ...]


class SliceManifest(_Record):
    slice: Literal["Q1-four-tables"]
    version: Literal[1]
    parent_manifest_hash: str
    as_of: str
    seed: int
    tables: tuple[SliceTable, ...]

    @property
    def digest(self) -> str:
        """The sha256 of the written record: the slice's data revision."""
        return hashlib.sha256(_text(self).encode()).hexdigest()


@dataclass(frozen=True)
class VerifiedSlice:
    """A frozen folder that ``verify`` accepted, and its record."""

    root: Path
    manifest: SliceManifest

    def files(self) -> tuple[tuple[SliceTable, Path], ...]:
        """Each table with the parquet file a builder loads."""
        return tuple((t, self.root / t.path) for t in self.manifest.tables)

    def connect(self) -> duckdb.DuckDBPyConnection:
        """An in-memory DuckDB with a view for each of the four tables only."""
        con = duckdb.connect()
        con.execute(f"ATTACH ':memory:' AS {DATABRICKS_PREFIX}")
        for table, path in self.files():
            schema = table.fq_name.rsplit(".", 1)[0]
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            source = "'" + str(path).replace("'", "''") + "'"
            # The view names are the four fixed SLICE_TABLES and the path is quoted.
            con.execute(
                f"CREATE VIEW {table.fq_name} AS SELECT * FROM read_parquet({source})"
            )
        return con

    def latest_week(self) -> date:
        """The end date of the last week in the data, read from the frozen files.

        The manifest's as_of is the snapshot date and can be later than this.
        """
        weekly = [
            t.fq_name
            for t in self.manifest.tables
            if any(c.name == WEEK_COLUMN for c in t.columns)
        ]
        if len(weekly) != 1:
            raise SliceError([f"{len(weekly)} slice tables hold {WEEK_COLUMN}"])
        con = self.connect()
        try:
            # The table name is one of the four fixed SLICE_TABLES.
            row = con.execute(f"SELECT max({WEEK_COLUMN}) FROM {weekly[0]}").fetchone()
        finally:
            con.close()
        if row is None or not isinstance(row[0], date):
            raise SliceError([f"{weekly[0]} holds no {WEEK_COLUMN} date"])
        return row[0]


def _text(manifest: SliceManifest) -> str:
    return manifest.model_dump_json(indent=2) + "\n"


def load_catalog(path: Path) -> Catalog:
    """Read ``contracts/tables.json`` or the Snowflake catalog."""
    return Catalog.model_validate_json(path.read_bytes())


def _slice_table(entry: TableEntry, names: SnowflakeNames) -> SliceTable:
    return SliceTable(
        fq_name=entry.fq_name,
        snowflake_name=names.snowflake_name(entry.fq_name),
        path=entry.path,
        row_count=entry.row_count,
        content_hash=entry.content_hash,
        columns=tuple(SliceColumn(name=c.name, type=c.type) for c in entry.columns),
    )


def _catalog_problems(
    manifest: SliceManifest, contract: Catalog, snowflake: Catalog
) -> list[str]:
    """How the record differs from the two committed catalogs."""
    problems: list[str] = []
    for label, catalog in (("contract", contract), ("Snowflake catalog", snowflake)):
        header = (catalog.manifest_hash, catalog.as_of, catalog.seed)
        if header != (manifest.parent_manifest_hash, manifest.as_of, manifest.seed):
            problems.append(f"{label}: manifest hash, as_of or seed differs")
    if tuple(t.fq_name for t in manifest.tables) != SLICE_TABLES:
        problems.append(f"tables {[t.fq_name for t in manifest.tables]}")
    sources = {t.fq_name: t for t in contract.tables}
    targets = {t.fq_name: t for t in snowflake.tables}
    for table in manifest.tables:
        recorded = (table.path, table.row_count, table.content_hash)
        source = sources.get(table.fq_name)
        if source is None:
            problems.append(f"{table.fq_name}: not in the contract")
        elif (source.path, source.row_count, source.content_hash) != recorded or [
            (c.name, c.type) for c in source.columns
        ] != [(c.name, c.type) for c in table.columns]:
            problems.append(
                f"{table.fq_name}: content hash, path, row count or columns differ "
                "from the contract"
            )
        target = targets.get(table.snowflake_name)
        if target is None:
            problems.append(
                f"{table.fq_name}: {table.snowflake_name} not in the Snowflake catalog"
            )
            continue
        expected_columns = [(c.name, snowflake_type(c.type)) for c in table.columns]
        if (target.path, target.row_count, target.content_hash) != recorded or [
            (c.name, c.type) for c in target.columns
        ] != expected_columns:
            problems.append(
                f"{table.fq_name}: Snowflake catalog has path {target.path}, row "
                f"count {target.row_count}, content hash {target.content_hash} or "
                "different columns"
            )
    return problems


def select(manifest: Manifest, contract: Catalog, snowflake: Catalog) -> SliceManifest:
    """The four-table record from the parent manifest, checked against both
    catalogs.
    """
    names = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
    entries = {t.fq_name: t for t in manifest.tables}
    missing = [fq for fq in SLICE_TABLES if fq not in entries]
    if missing:
        raise SliceError([f"{fq}: not in the parent manifest" for fq in missing])
    record = SliceManifest(
        slice=SLICE_NAME,
        version=1,
        parent_manifest_hash=manifest.manifest_hash,
        as_of=manifest.as_of,
        seed=manifest.seed,
        tables=tuple(_slice_table(entries[fq], names) for fq in SLICE_TABLES),
    )
    problems = _catalog_problems(record, contract, snowflake)
    if problems:
        raise SliceError(problems)
    return record


def _file_problems(root: Path, manifest: SliceManifest) -> list[str]:
    problems: list[str] = []
    for table in manifest.tables:
        path = root / table.path
        if not path.is_file():
            problems.append(f"{table.fq_name}: file {table.path} not found")
            continue
        columns = [(c.name, c.type) for c in table.columns]
        try:
            rows = pq.read_metadata(path).num_rows
            if rows != table.row_count:
                expected = table.row_count
                problems.append(f"{table.fq_name}: {rows} rows, expected {expected}")
                continue
            problem = file_problem(table.fq_name, path, table.content_hash, columns)
        except pa.ArrowInvalid:
            problems.append(f"{table.fq_name}: unreadable Parquet file {table.path}")
            continue
        if problem:
            problems.append(problem)
    return problems


def verify(
    root: Path,
    *,
    contract: Path = TABLES_CONTRACT,
    snowflake: Path = SNOWFLAKE_CATALOG,
) -> VerifiedSlice:
    """Accept ``root`` only if it is exactly the frozen four-table slice."""
    record_path = root / SLICE_MANIFEST
    try:
        manifest = SliceManifest.model_validate_json(record_path.read_bytes())
    except FileNotFoundError as error:
        raise SliceError([f"{record_path} not found"]) from error
    except ValidationError as error:
        raise SliceError([f"{record_path}: {error}"]) from error
    problems = _catalog_problems(
        manifest, load_catalog(contract), load_catalog(snowflake)
    )
    expected = {SLICE_MANIFEST, *(t.path for t in manifest.tables)}
    present = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    problems += [f"extra file {name}" for name in sorted(present - expected)]
    problems += _file_problems(root, manifest)
    if problems:
        raise SliceError(problems)
    return VerifiedSlice(root, manifest)


def freeze(
    data: Path,
    out: Path,
    *,
    contract: Path = TABLES_CONTRACT,
    snowflake: Path = SNOWFLAKE_CATALOG,
) -> VerifiedSlice:
    """Copy the four files from ``data`` into the new folder ``out`` and verify
    them.

    Nothing is written unless all four source files match the parent manifest.
    """
    try:
        parent = load_manifest(data / "manifest.json")
    except (FileNotFoundError, ManifestError) as error:
        raise SliceError([f"{data / 'manifest.json'}: {error}"]) from error
    record = select(parent, load_catalog(contract), load_catalog(snowflake))
    problems = _file_problems(data, record)
    if problems:
        raise SliceError(problems)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise SliceError([f"{out} is not empty"])
    for table in record.tables:
        target = out / table.path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(data / table.path, target)
    (out / SLICE_MANIFEST).write_text(_text(record), encoding="utf-8")
    return verify(out, contract=contract, snowflake=snowflake)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pharma_eval.q1_slice")
    commands = parser.add_subparsers(dest="command", required=True)
    freeze_cmd = commands.add_parser("freeze", help="copy the four files and verify")
    freeze_cmd.add_argument("--data", type=Path, required=True)
    freeze_cmd.add_argument("--out", type=Path, required=True)
    verify_cmd = commands.add_parser("verify", help="check a frozen folder")
    verify_cmd.add_argument("root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "freeze":
            frozen = freeze(args.data, args.out)
        else:
            frozen = verify(args.root)
    except SliceError as error:
        for problem in error.problems:
            sys.stderr.write(f"{problem}\n")
        return 1
    sys.stdout.write(f"{frozen.root} slice {frozen.manifest.digest}\n")
    for table in frozen.manifest.tables:
        sys.stdout.write(f"{table.fq_name} {table.row_count} {table.content_hash}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
