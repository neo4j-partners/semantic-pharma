"""The shared Snowflake fixtures [snowflake.md step 6.0a, task SF-031].

Every fixture loads through a typed model and carries the UNTESTED mark, and the
rows match the repo's table list and names. Nothing here connects to Snowflake.
"""

from __future__ import annotations

import json
import warnings
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.scoring.audit_history import SnowflakeQueryHistory
from pharma_eval.warehouse.principals import Principal, SnowflakeCredentials
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

from ._snowflake_fixtures import (
    COLUMNS,
    COMPUTED,
    FIXTURES,
    FUNCTIONS,
    HISTORY,
    ROW_MODELS,
    SEMANTIC_VIEWS,
    SHARED,
    TABLES,
    UNMARKABLE,
    ColumnRow,
    HistoryRow,
    SemanticViewRow,
    TableRow,
    UserFunctionRow,
    load,
    untested_fixtures,
)

REPO = Path(__file__).resolve().parents[2]
KNOWLEDGE = REPO / "semantic/shared/knowledge"
DATABASE = "NEO4J_FIELD_SEMANTIC_PHARMA"
LAYER_SCHEMA = "PHARMA_SEMANTIC"


def _commercial_tables() -> dict[tuple[str, str], dict[str, Any]]:
    """The Round 1 Snowflake catalog without the supply tables, by schema and table."""
    catalog = json.loads((REPO / "eval/config/tables.snowflake.json").read_text())
    tables = {(t["namespace"].split(".")[1], t["name"]): t for t in catalog["tables"]}
    return {k: v for k, v in tables.items() if k[0] != "SUPPLY"}


@pytest.mark.parametrize("path", sorted(SHARED.glob("*.json")), ids=lambda p: p.name)
def test_each_shared_fixture_is_marked_and_loads(path: Path) -> None:
    assert json.loads(path.read_text())["fixture_status"] == "UNTESTED"
    fixture = load(path.name, ROW_MODELS[path.name])
    assert fixture.rows
    assert len(fixture.result.rows) == len(fixture.rows)


def test_every_shared_fixture_exists() -> None:
    assert {p.name for p in SHARED.iterdir()} == {
        COLUMNS,
        TABLES,
        HISTORY,
        SEMANTIC_VIEWS,
        FUNCTIONS,
    }


def test_untested_fixtures_are_listed() -> None:
    listed = untested_fixtures()
    hand_written = {
        path.relative_to(FIXTURES).as_posix()
        for folder in ("audit", "backend", "history", "preflight", "shared")
        for path in (FIXTURES / folder).rglob("*.json")
    }
    assert hand_written - set(COMPUTED) <= set(listed)
    assert set(COMPUTED) <= hand_written - set(listed)
    assert set(UNMARKABLE) <= hand_written
    # Shows in pytest's warnings summary, so each full run lists what step 9.1 owes.
    warnings.warn(f"UNTESTED Snowflake fixtures: {', '.join(listed)}", stacklevel=1)


def test_the_list_covers_every_folder_and_only_owed_files(tmp_path: Path) -> None:
    files = {
        "shared/a.json": {"fixture_status": "UNTESTED"},
        "layer/deep/b.json": {"fixture_status": "UNTESTED", "rows": []},
        "layer/confirmed.json": {"rows": []},
        "layer/list.json": [{"role": "FIELD_SALES"}],
        "preflight/recorded.json": [{"role": "FIELD_SALES"}],
    }
    for name, content in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(json.dumps(content))
    assert untested_fixtures(tmp_path) == [
        "layer/deep/b.json",
        "preflight/recorded.json",
        "shared/a.json",
    ]


def test_columns_match_the_repo_table_list() -> None:
    expected = [
        (
            DATABASE,
            schema,
            table,
            column["name"].upper(),
            position,
            column["nullable"],
            column["type"],
        )
        for (schema, table), meta in _commercial_tables().items()
        for position, column in enumerate(meta["columns"], start=1)
    ]
    assert len(_commercial_tables()) == 29
    assert [
        (
            r.table_catalog,
            r.table_schema,
            r.table_name,
            r.column_name,
            r.ordinal_position,
            r.is_nullable,
            r.data_type,
        )
        for r in load(COLUMNS, ColumnRow).rows
    ] == expected


def test_table_rows_match_the_repo_table_list() -> None:
    contract = json.loads((REPO / "contracts/tables.json").read_text())
    comments = {
        tuple(t["fq_name"].upper().split(".")[-2:]): t["comment"]
        for t in contract["tables"]
        if t["comment"]
    }
    rows = load(TABLES, TableRow).rows
    catalog = _commercial_tables()
    assert [(r.table_schema, r.table_name) for r in rows] == list(catalog)
    assert [r.row_count for r in rows] == [t["row_count"] for t in catalog.values()]
    assert len(comments) == 14
    assert {
        (r.table_schema, r.table_name): r.comment for r in rows if r.comment is not None
    } == comments


def test_column_comments_are_null_as_live_snowflake_returns_them() -> None:
    assert {r.comment for r in load(COLUMNS, ColumnRow).rows} == {None}


def test_history_fixture_reads_through_the_history_reader() -> None:
    fixture = load(HISTORY, HistoryRow)
    backend = FakeSqlBackend(
        platform=Platform.SNOWFLAKE, responder=lambda sql: fixture.result
    )
    creds = SnowflakeCredentials.model_validate(
        {"user": "U", "private_key_path": "K", "role": "PHARMA_AUDITOR"}
    )
    auditor = Principal(Role.FIELD_SALES, "pharma-sf-auditor", snowflake=creds)
    start = datetime(2026, 11, 1, 12, tzinfo=UTC)
    reader = SnowflakeQueryHistory(
        backend, auditor, "PHARMA_SVC", now=lambda: start + timedelta(hours=1)
    )
    roles = [r.value for r in Role]

    out = reader.statements(roles, start, start + timedelta(minutes=1))

    assert [h.statement_id for h in out] == [
        r.query_id for r in fixture.rows if r.role_name in roles
    ]
    assert {h.role for h in out} == set(roles)
    assert any(f"{DATABASE}.{LAYER_SCHEMA}." in h.sql for h in out)
    assert "FAILED_WITH_ERROR" in {h.status for h in out}


def test_show_semantic_views_has_one_view_per_ratified_metric() -> None:
    links = yaml.safe_load((KNOWLEDGE / "metric_links.yaml").read_text())
    ratified = [
        name.upper()
        for name, link in links["metrics"].items()
        if link["status"] == "ratified"
    ]
    rows = load(SEMANTIC_VIEWS, SemanticViewRow).rows
    assert [r.name for r in rows] == ratified
    assert {(r.database_name, r.schema_name) for r in rows} == {
        (DATABASE, LAYER_SCHEMA)
    }


def test_show_user_functions_has_the_four_layer_table_functions() -> None:
    rows = load(FUNCTIONS, UserFunctionRow).rows
    assert [r.name for r in rows] == [
        "TRACE_SUPPLY_EXPOSURE",
        "SHORTEST_BOM_PATH",
        "GET_REFERENCE",
        "CHECK_POLICY",
    ]
    for r in rows:
        assert (r.catalog_name, r.schema_name) == (DATABASE, LAYER_SCHEMA)
        assert r.is_table_function == "Y"
        signature, returns = r.arguments.split(" RETURN TABLE ")
        assert signature.startswith(f"{r.name}(")
        assert signature.count(",") + 1 == r.max_num_arguments
        assert returns.startswith("(")


@pytest.mark.parametrize(
    ("model", "name", "field"),
    [
        (ColumnRow, COLUMNS, "data_type"),
        (TableRow, TABLES, "table_name"),
        (HistoryRow, HISTORY, "query_id"),
    ],
)
def test_a_row_missing_a_value_is_refused(
    model: type[BaseModel], name: str, field: str
) -> None:
    row = load(name, model).rows[0].model_dump()
    with pytest.raises(ValidationError, match=field):
        model.model_validate(row | {field: None})
