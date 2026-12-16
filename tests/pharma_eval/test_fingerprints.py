"""SF-024: table fingerprints in the Snowflake preflight [snowflake.md step 9.0].
Snowflake is a fake throughout. Its fingerprint answers are hand-written."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest

from pharma_eval import fingerprints
from pharma_semantic.shared.cli_common import EXIT_CONFIG, EXIT_OK

from .test_snowflake_preflight import (
    DATABASE,
    FIXTURES,
    FakeSnowflake,
    Statement,
    _preflight,
)
from .test_snowflake_preflight import principals as principals
from .test_snowflake_preflight import snowflake as snowflake

IC_GOAL_SQL = (
    'SELECT COUNT(DISTINCT "REP_ID"), COUNT(DISTINCT "BRAND_NM"), '  # noqa: S608 - recorded SQL
    'COUNT(DISTINCT "FQTR"), SUM("TRX_GOAL"), COUNT(DISTINCT "TRX_GOAL") '
    f"FROM {DATABASE}.CORE.IC_GOAL"
)


# ------------------------------------------------------------ done when


def test_the_recorded_fingerprints_pass(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _preflight(capsys)
    assert code == EXIT_OK, out
    assert "3 table fingerprints" in out


def test_one_changed_value_stops_with_exit_2_and_names_the_column(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    """One goal is one higher in the fake table. Every row count still matches."""
    snowflake.answer("FIELD_SALES", IC_GOAL_SQL, [[54, 2, 1, 31930, 51]])
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG, out
    assert (
        f"{DATABASE}.CORE.IC_GOAL.TRX_GOAL: sum is 31930, fingerprints.json has 31929"
        in out
    )


# ------------------------------------------------------------ the parquet side


def _write_table(folder: Path) -> Path:
    """One parquet table with every manifest type, and its manifest."""
    types = {
        "code": "STRING",
        "units": "INT",
        "big_id": "BIGINT",
        "rate": "DOUBLE",
        "amt": "DECIMAL(18,6)",
        "day": "DATE",
    }
    rows = (
        "('01', 1, 5000000000, 1.5, 1.100000, DATE '2026-03-01'), "
        "('01', 2, 5000000001, 2.25, 2.200000, DATE '2025-01-31'), "
        "('02', 2, 5000000001, NULL, NULL, DATE '2026-02-28'), "
        "(NULL, NULL, NULL, NULL, NULL, NULL)"
    )
    duck = {"STRING": "VARCHAR"}
    select = ", ".join(
        f"CAST({c} AS {duck.get(kind, kind)}) AS {c}" for c, kind in types.items()
    )
    with duckdb.connect() as conn:
        conn.execute(
            f"COPY (SELECT {select} FROM (VALUES {rows}) AS v({', '.join(types)})) "  # noqa: S608 - fixed test rows
            f"TO '{folder / 't.parquet'}' (FORMAT parquet)"
        )
    table = {
        "platform": "databricks",
        "namespace": "pharma_demo.core",
        "name": "t",
        "path": "t.parquet",
        "row_count": 4,
        "columns": [{"name": c, "type": t} for c, t in types.items()],
    }
    manifest = {"seed": 1, "as_of": "2026-09-30", "manifest_hash": "abc"}
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest | {"tables": [table]}), encoding="utf-8")
    return path


def test_the_script_writes_each_figure_from_the_parquet_files(tmp_path: Path) -> None:
    out = tmp_path / "out.json"
    args = ["--manifest", str(_write_table(tmp_path)), "--out", str(out)]
    assert fingerprints.main(args) == EXIT_OK
    assert json.loads(out.read_text(encoding="utf-8")) == {
        "manifest_hash": "abc",
        "tables": {
            "pharma_demo.core.t": {
                "code": {"distinct": "2"},
                "units": {"sum": "5", "distinct": "2"},
                "big_id": {"sum": "15000000002", "distinct": "2"},
                "rate": {"sum": "3.75"},
                "amt": {"sum": "3.3"},
                "day": {"min": "2025-01-31", "max": "2026-03-01"},
            }
        },
    }


def test_the_script_writes_beside_the_manifest_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The preflight reads the file there. ``data/`` under the working folder
    must stay empty."""
    build, elsewhere = tmp_path / "build", tmp_path / "elsewhere"
    build.mkdir()
    (elsewhere / "data").mkdir(parents=True)
    manifest = _write_table(build)
    monkeypatch.chdir(elsewhere)
    assert fingerprints.main(["--manifest", str(manifest)]) == EXIT_OK
    assert (build / "fingerprints.json").is_file()
    assert not (elsewhere / "data" / "fingerprints.json").exists()


def test_the_script_exits_2_on_a_missing_parquet_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = _write_table(tmp_path)
    (tmp_path / "t.parquet").unlink()
    out = tmp_path / "out.json"
    args = ["--manifest", str(manifest), "--out", str(out)]
    assert fingerprints.main(args) == EXIT_CONFIG
    assert "t.parquet" in capsys.readouterr().err
    assert not out.exists()


# ------------------------------------------------------------ the file


def _copy(folder: Path, edit: Callable[[dict[str, Any]], object]) -> Path:
    """The fixture manifest, beside an edited copy of the fingerprints file."""
    stored = json.loads((FIXTURES / "fingerprints.json").read_text(encoding="utf-8"))
    edit(stored)
    (folder / "fingerprints.json").write_text(json.dumps(stored), encoding="utf-8")
    return Path(shutil.copy(FIXTURES / "manifest.json", folder))


def test_a_missing_fingerprints_file_stops_before_any_connection(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    manifest = Path(shutil.copy(FIXTURES / "manifest.json", tmp_path))
    code, out = _preflight(capsys, manifest)
    assert code == EXIT_CONFIG
    assert f"cannot read {tmp_path / 'fingerprints.json'}" in out
    assert "run python -m pharma_eval.fingerprints" in out
    assert snowflake.connects == []


PRODUCT, IC_GOAL = "pharma_demo.core.product", "pharma_demo.core.ic_goal"


@pytest.mark.parametrize(
    ("edit", "named"),
    [
        (lambda f: f["tables"].pop(IC_GOAL), f"{IC_GOAL}.rep_id distinct"),
        (lambda f: f["tables"][PRODUCT].pop("molecule"), f"{PRODUCT}.molecule"),
        (lambda f: f["tables"][IC_GOAL]["trx_goal"].pop("sum"), "trx_goal sum"),
        (lambda f: f["tables"].clear(), f"{PRODUCT}.prod_ndc11 distinct"),
        (lambda f: f.update(manifest_hash="other"), "for manifest other"),
        (lambda f: f.pop("tables"), "tables"),
        (lambda f: f["tables"][IC_GOAL]["trx_goal"].update(sum="x"), "trx_goal sum"),
    ],
    ids=["table", "column", "figure", "empty", "other-hash", "malformed", "value"],
)
def test_a_wrong_fingerprints_file_stops_before_any_connection(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    edit: Callable[[dict[str, Any]], object],
    named: str,
) -> None:
    code, out = _preflight(capsys, _copy(tmp_path, edit))
    assert code == EXIT_CONFIG, out
    assert named in out
    assert snowflake.connects == []


# ------------------------------------------------------------ the comparison


@pytest.mark.parametrize(
    ("live", "expected_code"),
    [("1000000.500001", EXIT_OK), ("1000001.500000", EXIT_CONFIG)],
)
def test_a_decimal_sum_compares_with_a_small_relative_tolerance(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    live: str,
    expected_code: int,
) -> None:
    """The fake gives a Decimal, as the driver does for a DECIMAL sum."""
    manifest = _copy(
        tmp_path, lambda f: f["tables"][PRODUCT].update(net={"sum": "1000000.5"})
    )
    content = json.loads(manifest.read_text(encoding="utf-8"))
    content["tables"][0]["columns"].append({"name": "net", "type": "DECIMAL(18,6)"})
    manifest.write_text(json.dumps(content), encoding="utf-8")
    counts = ("PROD_NDC11", "BRAND_NM", "PACK_DESC", "MOLECULE", "CO_FLG")
    selected = ", ".join(f'COUNT(DISTINCT "{c}")' for c in counts)
    sql = f'SELECT {selected}, SUM("NET") FROM {DATABASE}.CORE.PRODUCT'  # noqa: S608 - recorded SQL
    snowflake.answers["FIELD_SALES", sql] = Statement(
        role="FIELD_SALES",
        sql=sql,
        columns=[f"C{i}" for i in range(6)],
        rows=[[12, 10, 9, 6, 2, Decimal(live)]],
    )
    code, out = _preflight(capsys, manifest)
    assert code == expected_code, out
    assert (f"{DATABASE}.CORE.PRODUCT.NET: sum is" in out) == (code == EXIT_CONFIG)


def test_the_masked_column_is_not_fingerprinted(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file holds PAT_KEY's distinct count, and no query asks Snowflake."""
    code, out = _preflight(capsys)
    assert code == EXIT_OK, out
    queries = [sql for sql in snowflake.executed if 'DISTINCT "' in sql]
    assert len(queries) == 3
    assert not any("PAT_KEY" in sql for sql in queries)


def test_a_failed_fingerprint_query_is_a_problem_line(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    del snowflake.answers["FIELD_SALES", IC_GOAL_SQL]
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"{DATABASE}.CORE.IC_GOAL: cannot fingerprint" in out
