"""Typed loaders for the shared Snowflake fixtures [snowflake.md step 6.0a, SF-031].

There is no Snowflake access, so every file in ``fixtures/snowflake/shared`` is
hand-written from Snowflake's documented formats and the repo's own table list. A
hand-written file holds ``"fixture_status": "UNTESTED"`` until step 9.1 confirms or
replaces it. Each file has ``columns`` and ``rows``, the shape of one query result.

    fixture = load(COLUMNS, ColumnRow)
    fixture.rows    # typed rows
    fixture.result  # QueryResult, for FakeSqlBackend
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from pharma_eval.agent.sql_backends import QueryResult

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/snowflake"
SHARED = FIXTURES / "shared"

COLUMNS = "information_schema_columns.json"
TABLES = "information_schema_tables.json"
HISTORY = "query_history_by_user.json"
SEMANTIC_VIEWS = "show_semantic_views.json"
FUNCTIONS = "show_user_functions.json"

YesNo = Literal["Y", "N"]

# Hand-written files that cannot hold the mark. The list names them all the same.
UNMARKABLE = {
    "backend/driver_errors.json": "its loader refuses an extra key",
    "preflight/recorded.json": "it is a JSON list",
}

# Files computed from repo data, not hand-written, so no live run confirms them.
COMPUTED = {
    "preflight/fingerprints.json": "pharma_eval.fingerprints computes it from parquet",
}


class _Row(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ColumnRow(_Row):
    """One INFORMATION_SCHEMA.COLUMNS row."""

    table_catalog: str
    table_schema: str
    table_name: str
    column_name: str
    ordinal_position: int
    is_nullable: Literal["YES", "NO"]
    data_type: str
    comment: str | None


class TableRow(_Row):
    """One INFORMATION_SCHEMA.TABLES row. Table comments live here, not in COLUMNS."""

    table_catalog: str
    table_schema: str
    table_name: str
    table_type: Literal["BASE TABLE"]
    row_count: int
    comment: str | None


class HistoryRow(_Row):
    """One row of the auditor's QUERY_HISTORY_BY_USER select."""

    query_id: str
    query_text: str
    user_name: str
    role_name: str
    start_time: AwareDatetime
    execution_status: str
    session_id: int


class SemanticViewRow(_Row):
    """One SHOW SEMANTIC VIEWS row."""

    created_on: AwareDatetime
    name: str
    database_name: str
    schema_name: str
    comment: str | None
    owner: str
    owner_role_type: str
    extension: str | None


class UserFunctionRow(_Row):
    """One SHOW USER FUNCTIONS row."""

    created_on: AwareDatetime
    name: str
    schema_name: str
    is_builtin: YesNo
    is_aggregate: YesNo
    is_ansi: YesNo
    min_num_arguments: int
    max_num_arguments: int
    arguments: str
    description: str
    catalog_name: str
    is_table_function: YesNo
    valid_for_clustering: YesNo
    is_secure: YesNo
    secrets: str | None
    external_access_integrations: str | None
    is_external_function: YesNo
    language: str
    is_memoizable: YesNo
    is_data_metric: YesNo


ROW_MODELS: dict[str, type[_Row]] = {
    COLUMNS: ColumnRow,
    TABLES: TableRow,
    HISTORY: HistoryRow,
    SEMANTIC_VIEWS: SemanticViewRow,
    FUNCTIONS: UserFunctionRow,
}


class _FixtureFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    comment: str = Field(alias="_comment")
    fixture_status: Literal["UNTESTED", "CONFIRMED"]
    columns: list[str]
    rows: list[list[str | int | None]]


@dataclass(frozen=True)
class SnowflakeFixture[Row: BaseModel]:
    result: QueryResult
    rows: tuple[Row, ...]


def load[Row: BaseModel](name: str, model: type[Row]) -> SnowflakeFixture[Row]:
    """The shared fixture ``name``, each row read as ``model``. INFORMATION_SCHEMA
    answers upper case column names and SHOW answers lower case ones, so the model
    reads them lower case."""
    data = _FixtureFile.model_validate_json((SHARED / name).read_text("utf-8"))
    fields = [c.lower() for c in data.columns]
    rows = tuple(
        model.model_validate(dict(zip(fields, row, strict=True))) for row in data.rows
    )
    return SnowflakeFixture(QueryResult(columns=data.columns, rows=data.rows), rows)


def untested_fixtures(root: Path = FIXTURES) -> list[str]:
    """Every JSON fixture under ``root`` that a live run still owes: marked UNTESTED
    in any folder, or named in ``UNMARKABLE``."""
    owed = []
    for path in sorted(root.rglob("*.json")):
        name = path.relative_to(root).as_posix()
        data = json.loads(path.read_text("utf-8"))
        marked = isinstance(data, dict) and data.get("fixture_status") == "UNTESTED"
        if marked or name in UNMARKABLE:
            owed.append(name)
    return owed
