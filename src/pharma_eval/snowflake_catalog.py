"""Build the Snowflake table catalog [snowflake.md step 3.2].

``uv run python -m pharma_eval.snowflake_catalog`` writes
``eval/config/tables.snowflake.json`` from ``contracts/tables.json``. Each table
gets its Snowflake name in upper case through the name map, in the committed
database ``NEO4J_FIELD_SEMANTIC_PHARMA``. SF-008 swaps the database at load.
Each column type becomes the form ``INFORMATION_SCHEMA.COLUMNS.DATA_TYPE``
reports. Comments and column names stay word for word the same. The path,
row count and hashes describe the source data and are copied unchanged.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    TABLES_CONTRACT,
    SnowflakeNames,
)
from pharma_settings import REPO_DIR
from pharma_settings.resources import DEFAULT_NAMES

SNOWFLAKE_CATALOG = REPO_DIR / "eval" / "config" / "tables.snowflake.json"

_TYPES = {
    "STRING": "TEXT",
    "INT": "NUMBER",
    "BIGINT": "NUMBER",
    "DOUBLE": "FLOAT",
    "DATE": "DATE",
}
_DECIMAL = re.compile(r"DECIMAL\(\d+,\s*\d+\)")


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Column(_Record):
    name: str
    type: str
    nullable: Literal["YES", "NO"]
    comment: str | None


class Governance(_Record):
    status: str
    replaced_by: str | None


class Table(_Record):
    fq_name: str
    platform: Literal["databricks", "fabric", "snowflake"]
    namespace: str
    name: str
    federated_name: str | None
    path: str
    row_count: int
    content_hash: str
    comment: str | None
    columns: tuple[Column, ...]
    governance: Governance


class Catalog(_Record):
    contract: str
    version: int
    manifest_hash: str
    as_of: str
    seed: int
    tables: tuple[Table, ...]


def snowflake_type(databricks_type: str) -> str:
    """The DATA_TYPE Snowflake reports for a column loaded from this type."""
    upper = databricks_type.strip().upper()
    if _DECIMAL.fullmatch(upper):
        return "NUMBER"
    if upper not in _TYPES:
        raise ValueError(f"No Snowflake type for {databricks_type!r}")
    return _TYPES[upper]


def _table(table: Table, names: SnowflakeNames) -> Table:
    fq_name = names.snowflake_name(table.fq_name)
    namespace, name = fq_name.rsplit(".", 1)
    replaced_by = table.governance.replaced_by
    return table.model_copy(
        update={
            "fq_name": fq_name,
            "platform": "snowflake",
            "namespace": namespace,
            "name": name,
            "federated_name": None,
            "columns": tuple(
                c.model_copy(update={"type": snowflake_type(c.type)})
                for c in table.columns
            ),
            "governance": table.governance.model_copy(
                update={
                    "replaced_by": replaced_by and names.snowflake_name(replaced_by)
                }
            ),
        }
    )


def build_snowflake_catalog(source: Path = TABLES_CONTRACT) -> str:
    """The catalog text, laid out like contracts/tables.json: one table a line."""
    names = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
    catalog = Catalog.model_validate_json(source.read_bytes())
    header = catalog.model_dump(exclude={"tables"})
    lines = [
        f"  {json.dumps(key)}: {json.dumps(value)}," for key, value in header.items()
    ]
    tables = [json.dumps(_table(t, names).model_dump()) for t in catalog.tables]
    body = ",\n".join(f"    {table}" for table in tables)
    return "{\n" + "\n".join(lines) + '\n  "tables": [\n' + body + "\n  ]\n}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pharma_eval.snowflake_catalog",
        description="Build eval/config/tables.snowflake.json.",
    )
    parser.add_argument("--out", type=Path, default=SNOWFLAKE_CATALOG)
    args = parser.parse_args(argv)
    args.out.write_text(build_snowflake_catalog(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
