"""Table fingerprints for the Snowflake preflight [snowflake.md step 9.0].

python -m pharma_eval.fingerprints [--manifest data/manifest.json]
    [--out fingerprints.json beside the manifest]

A row count cannot catch a changed value. This script reads each manifest table's
parquet file with DuckDB and writes its figures: the SUM of each numeric column,
the MIN and MAX of each date column and the distinct count of each key column. A
key column is every STRING, INT and BIGINT column, so no rule on names is needed.
Other types get no figure, and the manifest has none today. The preflight reads the
file beside its manifest and runs the same SELECT on Snowflake.
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

import duckdb
from pydantic import BaseModel, ConfigDict, ValidationError

from pharma_load.dialects import DuckDbDialect
from pharma_load.engines import DuckDbEngine, EngineError
from pharma_load.fingerprint import normalize_value
from pharma_load.manifest import (
    ColumnSpec,
    Manifest,
    ManifestError,
    TableSpec,
    load_manifest,
)
from pharma_load.sqltypes import SqlType
from pharma_semantic.shared.cli_common import EXIT_CONFIG, EXIT_OK
from pharma_settings.resources import DEFAULT_NAMES

DEFAULT_MANIFEST = Path("data/manifest.json")
FILE_NAME = "fingerprints.json"
# Two engines add decimals and doubles in their own order and precision.
REL_TOL = 1e-9
_INEXACT = frozenset({"DECIMAL", "DOUBLE"})
_RUN = "run python -m pharma_eval.fingerprints"


class FingerprintError(ValueError):
    """The manifest or the fingerprints file cannot give the figures."""


class Figure(StrEnum):
    SUM = "sum"
    MIN = "min"
    MAX = "max"
    DISTINCT = "distinct"


_AGGREGATES = {
    Figure.SUM: "SUM({})",
    Figure.MIN: "MIN({})",
    Figure.MAX: "MAX({})",
    Figure.DISTINCT: "COUNT(DISTINCT {})",
}


@dataclass(frozen=True)
class Measure:
    """One figure of one column. ``value`` is what the parquet file gave."""

    column: str
    figure: Figure
    value_type: SqlType
    value: str | None = None


@dataclass(frozen=True)
class TableFigures:
    table: str
    measures: tuple[Measure, ...]


class FingerprintFile(BaseModel):
    """data/fingerprints.json: table, then column, then figure."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_hash: str
    tables: dict[str, dict[str, dict[Figure, str | None]]]


def measures(columns: Sequence[ColumnSpec]) -> tuple[Measure, ...]:
    found: list[Measure] = []
    for column in columns:
        name, kind = column.name, column.type
        if kind.name in {"INT", "BIGINT", *_INEXACT}:
            found.append(Measure(name, Figure.SUM, kind))
        if kind.name in {"STRING", "INT", "BIGINT"}:
            found.append(Measure(name, Figure.DISTINCT, SqlType("BIGINT")))
        if kind.name == "DATE":
            found += [
                Measure(name, figure, kind) for figure in (Figure.MIN, Figure.MAX)
            ]
    return tuple(found)


def figures_sql(
    source: str, wanted: Sequence[Measure], quote: Callable[[str], str]
) -> str:
    """One SELECT with one column per measure, the same on DuckDB and Snowflake."""
    selected = ", ".join(_AGGREGATES[m.figure].format(quote(m.column)) for m in wanted)
    return f"SELECT {selected} FROM {source}"  # noqa: S608 - names from the manifest


def _values(row: Sequence[object], wanted: Sequence[Measure]) -> list[str | None]:
    return [normalize_value(v, m.value_type) for v, m in zip(row, wanted, strict=True)]


def read_manifest(path: Path) -> Manifest:
    """The manifest with its logical table names, whatever this deployment's are."""
    try:
        return load_manifest(path, resources=DEFAULT_NAMES)
    except ManifestError as exc:
        raise FingerprintError(str(exc)) from exc


def parquet_figures(manifest: Manifest) -> FingerprintFile:
    dialect = DuckDbDialect()
    tables: dict[str, dict[str, dict[Figure, str | None]]] = {}
    with duckdb.connect() as connection:
        engine = DuckDbEngine(connection, dialect)
        for table in manifest.tables:
            wanted = measures(table.columns)
            source = f"read_parquet({dialect.literal(str(table.path))})"
            [row] = engine.query(figures_sql(source, wanted, dialect.quote))
            columns = tables.setdefault(table.qualified_name, {})
            for measure, value in zip(wanted, _values(row, wanted), strict=True):
                columns.setdefault(measure.column, {})[measure.figure] = value
    return FingerprintFile(manifest_hash=manifest.manifest_hash, tables=tables)


def _stored(path: Path, stored: FingerprintFile, table: TableSpec) -> TableFigures:
    """The table's measures with the file's values. A figure the manifest asks for
    and the file lacks is an error, so a partial file never passes."""
    name = table.qualified_name
    found = []
    for measure in measures(table.columns):
        where = f"{name}.{measure.column} {measure.figure}"
        try:
            value = stored.tables[name][measure.column][measure.figure]
            if value is not None:
                normalize_value(value, measure.value_type)
        except KeyError:
            raise FingerprintError(f"{path} has no {where}") from None
        except (ValueError, ArithmeticError) as exc:
            raise FingerprintError(f"{path} has a bad {where}: {exc!r}") from exc
        found.append(replace(measure, value=value))
    return TableFigures(name, tuple(found))


def load_figures(path: Path, manifest: Manifest) -> list[TableFigures]:
    """Every manifest table's figures from a file written for this manifest."""
    try:
        stored = FingerprintFile.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise FingerprintError(f"cannot read {path}: {exc}: {_RUN}") from exc
    if stored.manifest_hash != manifest.manifest_hash:
        raise FingerprintError(
            f"{path} was written for manifest {stored.manifest_hash}, not "
            f"{manifest.manifest_hash}: {_RUN}"
        )
    return [_stored(path, stored, table) for table in manifest.tables]


def _same(measure: Measure, live: str | None) -> bool:
    want = measure.value
    inexact = measure.value_type.name in _INEXACT
    if not inexact or want is None or live is None:
        return live == want
    return math.isclose(float(live), float(want), rel_tol=REL_TOL)


def differences(expected: TableFigures, row: Sequence[object]) -> list[str]:
    """``COLUMN: figure is X`` for each value of figures_sql's row that differs."""
    live = _values(row, expected.measures)
    return [
        f"{m.column.upper()}: {m.figure} is {got}, {FILE_NAME} has {m.value}"
        for m, got in zip(expected.measures, live, strict=True)
        if not _same(m, got)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pharma_eval.fingerprints",
        description="Write each table's fingerprint from the parquet files.",
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--out", type=Path, help=f"default: {FILE_NAME} beside the manifest"
    )
    args = parser.parse_args(argv)
    out = args.out or args.manifest.with_name(FILE_NAME)
    try:
        written = parquet_figures(read_manifest(args.manifest))
    except (FingerprintError, EngineError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    out.write_text(written.model_dump_json(indent=1) + "\n", encoding="utf-8")
    print(f"wrote the fingerprints of {len(written.tables)} tables to {out}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
