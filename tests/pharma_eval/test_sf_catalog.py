"""pharma-sf catalog: the native Snowflake table catalog [snowflake.md step 6.2].

The catalog is frozen from INFORMATION_SCHEMA. The commercial rows are the shared
SF-031 fixtures and the supply rows are in fixtures/snowflake/catalog, all
hand-written and UNTESTED. Nothing here connects to Snowflake.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent.base_tools import TableCatalog
from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.sf import cli
from pharma_eval.sf.catalog import NATIVE_CATALOG, freeze_catalog
from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlExecutionError
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import REPO_DIR

from ._snowflake_fixtures import COLUMNS, FIXTURES, SHARED, TABLES

DATABASE = "NEO4J_FIELD_SEMANTIC_PHARMA"
PRODUCT = f"{DATABASE}.CORE.PRODUCT"

Rows = list[list[Any]]
Change = Callable[[Rows], Rows]


def _result(name: str) -> QueryResult:
    """The shared commercial rows, then the supply rows."""
    shared, supply = (
        json.loads((folder / name).read_text("utf-8"))
        for folder in (SHARED, FIXTURES / "catalog")
    )
    assert supply["fixture_status"] == "UNTESTED"
    assert shared["columns"] == supply["columns"]
    return QueryResult(shared["columns"], shared["rows"] + supply["rows"])


def _same(rows: Rows) -> Rows:
    return rows


def _backend(
    columns: Change = _same, tables: Change = _same, goals: int = 0
) -> FakeSqlBackend:
    def respond(sql: str) -> QueryResult:
        if sql == f"SELECT COUNT(*) FROM {DATABASE}.CORE.IC_GOAL":  # noqa: S608
            return QueryResult(["COUNT(*)"], [[goals]])
        for name, view, change in (
            (COLUMNS, "COLUMNS", columns),
            (TABLES, "TABLES", tables),
        ):
            if f"{DATABASE}.INFORMATION_SCHEMA.{view} " in sql:
                result = _result(name)
                return QueryResult(result.columns, change(result.rows))
        raise AssertionError(sql)

    return FakeSqlBackend(platform=Platform.SNOWFLAKE, responder=respond)


def _set(table: str, column: int, value: object) -> Change:
    """Set one cell of each row of table. Both views hold the name at index 2."""

    def change(rows: Rows) -> Rows:
        return [
            [*r[:column], value, *r[column + 1 :]] if r[2] == table else r for r in rows
        ]

    return change


def _drop(table: str) -> Change:
    return lambda rows: [r for r in rows if r[2] != table]


def _freeze(principal: Principal, backend: FakeSqlBackend) -> dict[str, Any]:
    text = freeze_catalog(backend, principal, DATABASE).text
    data: dict[str, Any] = json.loads(text)
    return data


def _table(data: dict[str, Any], fq_name: str) -> dict[str, Any]:
    [table] = [t for t in data["tables"] if t["fq_name"] == fq_name]
    return dict(table)


def test_a_fixture_freezes_to_the_same_bytes_twice(principal: Principal) -> None:
    first = freeze_catalog(_backend(), principal, DATABASE)
    # Snowflake promises no row order, so the second read answers in another one.
    second = freeze_catalog(
        _backend(lambda r: r[::-1], lambda r: r[::-1]), principal, DATABASE
    )
    assert first.text.encode() == second.text.encode()
    assert first.left_out == ()


def test_the_hash_covers_the_tables(principal: Principal) -> None:
    data = _freeze(principal, _backend())
    canonical = json.dumps(data["tables"], sort_keys=True, separators=(",", ":"))
    assert data["hash"] == hashlib.sha256(canonical.encode()).hexdigest()
    changed = _freeze(principal, _backend(tables=_set("PRODUCT", 4, 13)))
    assert changed["hash"] != data["hash"]


def test_the_catalog_holds_what_the_live_database_shows(principal: Principal) -> None:
    data = _freeze(principal, _backend())
    assert data["database"] == DATABASE
    assert len(data["tables"]) == 43
    product = _table(data, PRODUCT)
    assert product["platform"] == "snowflake"
    assert (product["namespace"], product["name"]) == (f"{DATABASE}.CORE", "PRODUCT")
    assert product["row_count"] == 12
    assert product["comment"] == "Product master, one row per 11-digit NDC (no dashes)."
    first = product["columns"][0]
    assert (first["name"], first["type"], first["nullable"]) == (
        "PROD_NDC11",
        "TEXT",
        "YES",
    )
    # The supply fixtures have no comment at all, as the supply load leaves them.
    bom = _table(data, f"{DATABASE}.SUPPLY.BOM")
    assert bom["comment"] is None
    assert {c["comment"] for c in bom["columns"]} == {None}


@pytest.mark.parametrize("empty", [None, ""])
def test_a_column_comment_may_be_empty(principal: Principal, empty: str | None) -> None:
    data = _freeze(principal, _backend(columns=_set("PRODUCT", 7, empty)))
    assert {c["comment"] for c in _table(data, PRODUCT)["columns"]} == {None}


def test_a_live_column_comment_is_kept(principal: Principal) -> None:
    data = _freeze(principal, _backend(columns=_set("PRODUCT", 7, "The NDC.")))
    assert {c["comment"] for c in _table(data, PRODUCT)["columns"]} == {"The NDC."}


@pytest.mark.parametrize("empty", [None, "", "  "])
def test_a_missing_table_comment_the_contract_has_raises(
    principal: Principal, empty: str | None
) -> None:
    backend = _backend(tables=_set("PRODUCT", 5, empty))
    with pytest.raises(ConfigError, match=r"CORE\.PRODUCT: table comment missing"):
        freeze_catalog(backend, principal, DATABASE)


@pytest.mark.parametrize(
    ("columns", "tables", "problem"),
    [
        (_same, _drop("BOM"), r"SUPPLY\.BOM: table missing"),
        (_drop("BOM"), _same, r"SUPPLY\.BOM: no columns"),
    ],
)
def test_a_contract_table_the_database_lacks_raises(
    principal: Principal, columns: Change, tables: Change, problem: str
) -> None:
    with pytest.raises(ConfigError, match=problem):
        freeze_catalog(_backend(columns, tables), principal, DATABASE)


def test_every_problem_is_named_at_once(principal: Principal) -> None:
    backend = _backend(_drop("BOM"), _set("PRODUCT", 5, None))
    with pytest.raises(ConfigError, match=r"CORE\.PRODUCT.*SUPPLY\.BOM"):
        freeze_catalog(backend, principal, DATABASE)


def _as_a_view(rows: Rows) -> Rows:
    """INFORMATION_SCHEMA gives a view no row count, and shows the reader nothing
    of the table behind it."""
    return _set("IC_GOAL", 4, None)(rows)


def test_a_secure_view_is_counted_through_the_view(principal: Principal) -> None:
    [goals] = [r for r in _result(TABLES).rows if r[2] == "IC_GOAL"]
    backend = _backend(tables=_as_a_view, goals=goals[4])
    frozen = freeze_catalog(backend, principal, DATABASE)
    assert frozen.text == freeze_catalog(_backend(), principal, DATABASE).text


def test_a_secure_view_that_shows_no_rows_raises(principal: Principal) -> None:
    """A reader the row filter shuts out counts zero."""
    with pytest.raises(ConfigError, match=r"CORE\.IC_GOAL: no rows"):
        freeze_catalog(_backend(tables=_as_a_view), principal, DATABASE)


def test_tables_outside_the_contract_are_left_out_and_named(
    principal: Principal,
) -> None:
    def extra(rows: Rows) -> Rows:
        return [*rows, [DATABASE, "VG", "BRAND", "VIEW", None, None]]

    frozen = freeze_catalog(_backend(tables=extra), principal, DATABASE)
    assert frozen.left_out == ("VG.BRAND",)
    assert frozen.text == freeze_catalog(_backend(), principal, DATABASE).text


@dataclass
class _Cut:
    """A backend whose answer was cut at the row limit."""

    platform: Platform = Platform.SNOWFLAKE
    calls: list[str] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        **_: object,
    ) -> QueryResult:
        return QueryResult(["TABLE_SCHEMA"], [], truncated=True)


def test_a_cut_read_raises(principal: Principal) -> None:
    with pytest.raises(ConfigError, match="more than"):
        freeze_catalog(_Cut(), principal, DATABASE)


def test_a_failed_read_raises(principal: Principal) -> None:
    backend = FakeSqlBackend(platform=Platform.SNOWFLAKE, fail_with="no privilege")
    with pytest.raises(SqlExecutionError, match="no privilege"):
        freeze_catalog(backend, principal, DATABASE)


def test_a_row_of_an_unexpected_shape_raises(principal: Principal) -> None:
    with pytest.raises(ConfigError, match="INFORMATION_SCHEMA"):
        freeze_catalog(
            _backend(columns=_set("PRODUCT", 4, "first")), principal, DATABASE
        )


def test_the_base_tools_reader_loads_it(principal: Principal, tmp_path: Path) -> None:
    out = tmp_path / "native.json"
    out.write_text(freeze_catalog(_backend(), principal, DATABASE).text, "utf-8")
    catalog = TableCatalog.load(out, {"SNOWFLAKE_DATABASE": "OTHER_DB"})
    product = catalog.find("core.product")
    assert product.name == "other_db.core.product"
    assert (product.row_count, product.columns[0].name) == (12, "PROD_NDC11")
    assert len(catalog.tables) == 43


def test_the_default_leaves_the_round_1_file_alone() -> None:
    assert NATIVE_CATALOG != SNOWFLAKE_CATALOG
    assert NATIVE_CATALOG.parent == SNOWFLAKE_CATALOG.parent


def _run_cli(
    monkeypatch: pytest.MonkeyPatch, backend: FakeSqlBackend, argv: Sequence[str]
) -> int:
    env = {
        "SNOWFLAKE_ACCOUNT": "org-account",
        "SNOWFLAKE_WAREHOUSE": "WH",
        "SNOWFLAKE_DATABASE": DATABASE,
        "PHARMA_SF_FIELD_SALES_USER": "PHARMA_BENCH_SVC",
        "PHARMA_SF_FIELD_SALES_PRIVATE_KEY_PATH": "/no/such/key.p8",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(REPO_DIR)  # the command reads eval/config from here
    # The root .env is the operator's, so no test reads it.
    monkeypatch.setattr(cli, "load_settings", lambda prog: None)
    monkeypatch.setattr(cli, "snowflake_backend", lambda endpoint: backend)
    return cli.main(list(argv))


def test_the_command_writes_the_catalog(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    principal: Principal,
    tmp_path: Path,
) -> None:
    out, backend = tmp_path / "native.json", _backend()
    assert _run_cli(monkeypatch, backend, ["catalog", "--out", str(out)]) == 0
    assert (
        out.read_text("utf-8") == freeze_catalog(_backend(), principal, DATABASE).text
    )
    assert {name for name, _ in backend.calls} == {"pharma-sp-field-sales"}
    assert "43 tables" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("backend", "code"),
    [
        (_backend(tables=_set("PRODUCT", 5, None)), 2),
        (FakeSqlBackend(platform=Platform.SNOWFLAKE, fail_with="no privilege"), 1),
    ],
)
def test_a_failed_command_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    backend: FakeSqlBackend,
    code: int,
) -> None:
    out = tmp_path / "native.json"
    assert _run_cli(monkeypatch, backend, ["catalog", "--out", str(out)]) == code
    assert not out.exists()
    assert capsys.readouterr().err
