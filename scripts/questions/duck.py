"""Run one SQL file in DuckDB over the generated data, and nothing else.

Usage: duck.py --log <file> <sql-file> [--transpile databricks|tsql]

The data folder sits next to this script's repository: data/ in the
repository or in the author view. The script globs the data folders and loads
each file into an in-memory table:

- pharma_demo.<schema>.<table> for each data/databricks/<schema>/<table>.parquet
- supply_demo.dbo.<table> for each data/fabric/dbo/<table>.parquet
- knowledge.main.<name> for each data/knowledge/<name>.json

Then it sets enable_external_access = false and lock_configuration = true, so
the query can read no other file. It writes the absolute path of the SQL file
and each loaded file to --log, one per line, so a reviewer can check the reads
against the author allow list. It prints one JSON row per line, then the row
count and run time. With --transpile it also turns the SQL into that dialect
with sqlglot and reports any error. Its temp_directory is a new empty folder
that it removes at the end, because DuckDB lets a query read that folder even
with external access off. It installs no extensions.

It is standalone: it imports only the standard library, duckdb and sqlglot,
never src/, so the authors' small venv runs it. The catalog names are literals.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

import duckdb

DATA = Path(__file__).resolve().parents[2] / "data"
DIALECTS = ("databricks", "tsql")
Source = tuple[str, str, str, str, Path]


def sources(data: Path) -> list[Source]:
    """Catalog, schema, table name, reader and file for every data file."""
    found = [
        ("pharma_demo", p.parent.name, p.stem, "read_parquet", p)
        for p in sorted((data / "databricks").glob("*/*.parquet"))
    ]
    found += [
        ("supply_demo", "dbo", p.stem, "read_parquet", p)
        for p in sorted((data / "fabric" / "dbo").glob("*.parquet"))
    ]
    found += [
        ("knowledge", "main", p.stem, "read_json_auto", p)
        for p in sorted((data / "knowledge").glob("*.json"))
    ]
    return found


def connect(found: list[Source], temp: Path) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB holding every data file, with file access then off.
    temp is its temp folder, which a query can still read, so keep it empty."""
    con = duckdb.connect(
        config={"temp_directory": str(temp), "autoinstall_known_extensions": False}
    )
    for catalog in ("pharma_demo", "supply_demo", "knowledge"):
        con.execute(f"ATTACH ':memory:' AS {catalog}")
    for catalog, schema, name, reader, path in found:
        con.execute(f'CREATE SCHEMA IF NOT EXISTS {catalog}."{schema}"')
        con.execute(
            f'CREATE TABLE {catalog}."{schema}"."{name}" AS '
            f"SELECT * FROM {reader}('{path}')"
        )
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con


def transpile_error(sql: str, dialect: str) -> str | None:
    """None when sqlglot turns the DuckDB SQL into dialect, else the error."""
    import sqlglot  # noqa: PLC0415 - a dev dependency, needed only here
    from sqlglot.errors import ErrorLevel, SqlglotError  # noqa: PLC0415

    try:
        sqlglot.transpile(
            sql, read="duckdb", write=dialect, unsupported_level=ErrorLevel.RAISE
        )
    except SqlglotError as err:
        return str(err)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("sql_file", type=Path)
    parser.add_argument("--transpile", choices=DIALECTS)
    args = parser.parse_args(argv)
    sql = args.sql_file.read_text()
    found = sources(DATA)
    paths = [args.sql_file, *(src[4] for src in found)]
    args.log.write_text("".join(f"{p.resolve()}\n" for p in paths))
    with (
        tempfile.TemporaryDirectory(prefix="duck-") as temp,
        connect(found, Path(temp)) as con,
    ):
        started = time.perf_counter()
        cursor = con.execute(sql)
        names = [col[0] for col in cursor.description or []]
        rows = cursor.fetchall()
        seconds = time.perf_counter() - started
    for row in rows:
        print(json.dumps(dict(zip(names, row, strict=True)), default=str))
    print(f"-- {len(rows)} rows in {seconds:.3f} s")
    if args.transpile:
        error = transpile_error(sql, args.transpile)
        print(f"-- transpile {args.transpile}: {error or 'ok'}")
        if error:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
