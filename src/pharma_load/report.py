"""Load reports and the shared parquet pre-check both loaders run."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import pyarrow.parquet as pq

from pharma_load.content_hash import file_problem
from pharma_load.manifest import TableSpec
from pharma_load.sqltypes import check_parquet_schema


class LoadError(RuntimeError):
    """A load step failed. The message names the table and the step."""


@dataclass
class LoadReport:
    platform: str
    manifest_hash: str
    method: str
    tables: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def precheck_parquet(tables: list[TableSpec]) -> None:
    """Fail before any upload if a parquet file disagrees with the manifest.

    Both loaders take column types from the parquet file, directly on Fabric
    and through the CAST on Databricks, so a wrong parquet type would load
    silently. Row counts are checked here too, and so is each file's content
    hash, so a file that was edited after the manifest was written does not load.
    """
    problems = []
    for table in tables:
        if not table.path.is_file():
            problems.append(f"{table.qualified_name}: file {table.path} not found")
            continue
        metadata = pq.read_metadata(table.path)
        if metadata.num_rows != table.row_count:
            problems.append(
                f"{table.qualified_name}: parquet has {metadata.num_rows} rows, "
                f"manifest says {table.row_count}"
            )
        columns = [(column.name, column.type) for column in table.columns]
        problems.extend(
            f"{table.qualified_name}: {problem}"
            for problem in check_parquet_schema(
                columns, metadata.schema.to_arrow_schema()
            )
        )
        if problem := file_problem(
            table.qualified_name,
            table.path,
            table.content_hash,
            [(column.name, str(column.type)) for column in table.columns],
        ):
            problems.append(problem)
    if problems:
        raise LoadError("parquet does not match the manifest:\n" + "\n".join(problems))
