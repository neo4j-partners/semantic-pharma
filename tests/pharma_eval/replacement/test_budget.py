"""Approval applies across retries, warehouses, sections and process restarts."""

import os
import sqlite3
import stat
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest

from pharma_eval import budget
from pharma_eval.budget import (
    BudgetStopError,
    Ledger,
    Service,
    committed_micros,
    initialize,
    open_services,
    reserve,
    settle,
)

CAP = 50_000_000  # microdollars


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    return initialize(tmp_path / "project ?#1.sqlite")


@pytest.fixture
def witness(ledger: Ledger) -> Path:
    return ledger.path.with_name(ledger.path.name + ".witness")


def test_gateway_and_compute_share_one_cap_across_sections(ledger: Ledger) -> None:
    reserve(ledger, "snow:extract", Service.GATEWAY, CAP - 1)
    restarted = Ledger(ledger.path, ledger.ledger_id)
    settle(restarted, "snow:extract", CAP - 1)
    reserve(ledger, "snow:query", Service.SNOWFLAKE_SQL, CAP)
    settle(restarted, "snow:query", CAP)
    reserve(restarted, "dbx:audit", Service.DATABRICKS_SQL, 1)
    settle(restarted, "dbx:audit", 1)
    for service in Service:
        with pytest.raises(BudgetStopError, match="cap"):
            reserve(Ledger(ledger.path, ledger.ledger_id), "resume", service, 1)


def test_unknown_result_blocks_replay_and_reinitialization(ledger: Ledger) -> None:
    reserve(ledger, "a", Service.GATEWAY, 300)
    with pytest.raises(FileExistsError):
        initialize(ledger.path)
    with pytest.raises(BudgetStopError, match="unsettled"):
        reserve(ledger, "another", Service.SNOWFLAKE_SQL, 1)
    settle(ledger, "a", 123)
    with pytest.raises(BudgetStopError, match="duplicate"):
        reserve(ledger, "a", Service.GATEWAY, 1)
    with pytest.raises(BudgetStopError, match="settled"):
        settle(ledger, "a", 0)
    reserve(ledger, "b", Service.DATABRICKS_SQL, CAP - 123)


@pytest.mark.parametrize("amount", [0, -1, CAP + 1])
def test_refuse_unpriced_or_over_budget(ledger: Ledger, amount: int) -> None:
    with pytest.raises(BudgetStopError):
        reserve(ledger, "attempt", Service.GATEWAY, amount)


def test_overrun_stays_blocked_and_is_visible(ledger: Ledger) -> None:
    reserve(ledger, "failed", Service.SNOWFLAKE_SQL, 200)
    with pytest.raises(BudgetStopError, match="exceeded"):
        settle(ledger, "failed", 201)
    restarted = Ledger(ledger.path, ledger.ledger_id)
    with pytest.raises(BudgetStopError, match="exceeded"):
        settle(restarted, "failed", 0)
    with pytest.raises(BudgetStopError, match="exceeded"):
        reserve(restarted, "another", Service.GATEWAY, 10)


def test_concurrent_dispatch_cannot_race(ledger: Ledger) -> None:
    def attempt(call: str) -> str | None:
        try:
            reserve(Ledger(ledger.path, ledger.ledger_id), call, Service.GATEWAY, CAP)
        except BudgetStopError:
            return None
        return call

    with ThreadPoolExecutor(max_workers=2) as pool:
        (winner,) = [call for call in pool.map(attempt, ["one", "two"]) if call]
    settle(ledger, winner, 1)
    reserve(ledger, "next", Service.GATEWAY, CAP - 1)


def test_missing_ledger_cannot_reset_the_cap(tmp_path: Path) -> None:
    missing = tmp_path / "absent.sqlite"
    with pytest.raises(BudgetStopError):
        reserve(Ledger(missing, uuid4()), "resume", Service.GATEWAY, 1)
    assert not missing.exists()


def test_replaced_ledger_cannot_resume(ledger: Ledger, witness: Path) -> None:
    reserve(ledger, "one", Service.SNOWFLAKE_SQL, CAP)
    ledger.path.rename(ledger.path.with_suffix(".original"))
    witness.rename(witness.with_suffix(".original-witness"))
    replacement = initialize(ledger.path)
    reserve(replacement, "one", Service.SNOWFLAKE_SQL, CAP)
    with pytest.raises(BudgetStopError, match="identity"):
        settle(ledger, "one", 0)
    settle(replacement, "one", 0)
    with pytest.raises(BudgetStopError, match="identity"):
        reserve(ledger, "two", Service.SNOWFLAKE_SQL, CAP)


def test_invalid_inputs_never_count_as_free(ledger: Ledger) -> None:
    with pytest.raises(BudgetStopError):
        reserve(ledger, "", Service.GATEWAY, CAP)
    with pytest.raises(BudgetStopError):
        reserve(ledger, "x", cast(Service, "unpriced"), CAP)
    for invalid in (True, 1.25, None):
        with pytest.raises(BudgetStopError):
            reserve(ledger, "x", Service.GATEWAY, cast(int, invalid))
    with pytest.raises(BudgetStopError, match="unknown"):
        settle(ledger, "missing", 0)
    reserve(ledger, "x", Service.GATEWAY, CAP)
    with pytest.raises(BudgetStopError):
        settle(ledger, "x", -1)
    with pytest.raises(BudgetStopError):
        settle(ledger, "x", cast(int, 0.9))
    with pytest.raises(BudgetStopError, match="unsettled"):
        reserve(ledger, "another", Service.GATEWAY, CAP)
    settle(ledger, "x", 0)
    reserve(ledger, "another", Service.GATEWAY, CAP)


def test_unreadable_ledger_cannot_be_repaired_on_open(ledger: Ledger) -> None:
    ledger.path.write_bytes(b"unrelated bytes")
    with pytest.raises(BudgetStopError):
        reserve(ledger, "x", Service.GATEWAY, 1)
    assert ledger.path.read_bytes() == b"unrelated bytes"


@pytest.mark.parametrize("settled", [False, True])
def test_prior_snapshot_same_uuid_cannot_restore_spending_power(
    ledger: Ledger, settled: bool
) -> None:
    empty = ledger.path.read_bytes()
    reserve(ledger, "first", Service.GATEWAY, 30_000_000)
    if settled:
        settle(ledger, "first", 30_000_000)
    ledger.path.write_bytes(empty)
    restart = Ledger(ledger.path, ledger.ledger_id)
    with pytest.raises(BudgetStopError, match="witness"):
        reserve(restart, "second", Service.DATABRICKS_SQL, 30_000_000)
    assert ledger.path.read_bytes() == empty


def test_prior_open_charge_cannot_be_settled_again(ledger: Ledger) -> None:
    reserve(ledger, "first", Service.GATEWAY, CAP)
    pending = ledger.path.read_bytes()
    settle(ledger, "first", CAP)
    ledger.path.write_bytes(pending)
    with pytest.raises(BudgetStopError, match="witness"):
        settle(ledger, "first", 0)


@pytest.mark.parametrize("kind", ["missing", "old", "corrupt"])
def test_bad_witness_never_repaired(ledger: Ledger, witness: Path, kind: str) -> None:
    original = witness.read_bytes()
    reserve(ledger, "first", Service.SNOWFLAKE_SQL, 100)
    if kind == "missing":
        witness.unlink()
    else:
        witness.write_bytes(original if kind == "old" else b"corrupt")
    before = ledger.path.read_bytes()
    with pytest.raises(BudgetStopError, match="witness"):
        settle(ledger, "first", 1)
    with pytest.raises(BudgetStopError, match="witness"):
        reserve(ledger, "next", Service.GATEWAY, 1)
    assert ledger.path.read_bytes() == before
    if kind == "missing":
        assert not witness.exists()
    else:
        assert witness.read_bytes() == (original if kind == "old" else b"corrupt")


def test_missing_db_with_surviving_witness_rejects_init(
    ledger: Ledger, witness: Path
) -> None:
    reserve(ledger, "open", Service.GATEWAY, CAP)
    original = witness.read_bytes()
    ledger.path.unlink()
    with pytest.raises(FileExistsError):
        initialize(ledger.path)
    assert not ledger.path.exists()
    assert witness.read_bytes() == original


def test_edited_charge_with_unchanged_identity_stops_dispatch(ledger: Ledger) -> None:
    reserve(ledger, "first", Service.GATEWAY, CAP)
    settle(ledger, "first", CAP)
    with closing(sqlite3.connect(ledger.path)) as db, db:
        db.execute("UPDATE charges SET actual = 0")
    with pytest.raises(BudgetStopError, match="witness"):
        reserve(ledger, "second", Service.GATEWAY, CAP)


def test_interruption_after_witness_publish_freezes_dispatch(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync = os.fsync

    def interrupted(fd: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("power loss after rename")
        sync(fd)

    before = ledger.path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", interrupted)
        with pytest.raises(BudgetStopError):
            reserve(ledger, "first", Service.GATEWAY, CAP)
    assert ledger.path.read_bytes() == before
    with pytest.raises(BudgetStopError, match="witness"):
        reserve(ledger, "second", Service.SNOWFLAKE_SQL, 1)


def test_committed_on_an_empty_ledger_is_zero(ledger: Ledger, witness: Path) -> None:
    before = (ledger.path.read_bytes(), witness.read_bytes())
    for service in Service:
        assert committed_micros(ledger, service) == 0
    assert (ledger.path.read_bytes(), witness.read_bytes()) == before


def test_committed_counts_open_ceilings_and_settled_actuals_per_group(
    ledger: Ledger,
) -> None:
    reserve(ledger, "gateway", Service.GATEWAY, 700)
    settle(ledger, "gateway", 300)
    reserve(ledger, "dbx", Service.DATABRICKS_SQL, 50)
    settle(ledger, "dbx", 50)
    reserve(ledger, "snow", Service.SNOWFLAKE_SQL, 1_080_000)
    assert committed_micros(ledger, Service.SNOWFLAKE_SQL) == 1_080_000
    assert committed_micros(ledger, Service.GATEWAY) == 350
    assert committed_micros(ledger, Service.DATABRICKS_SQL) == 350
    settle(ledger, "snow", 1_080_000)
    reserve(ledger, "dbx-open", Service.DATABRICKS_SQL, 9_000)
    restarted = Ledger(ledger.path, ledger.ledger_id)
    assert committed_micros(restarted, Service.GATEWAY) == 9_350
    assert committed_micros(restarted, Service.SNOWFLAKE_SQL) == 1_080_000


def test_committed_refuses_a_settled_overrun(ledger: Ledger) -> None:
    reserve(ledger, "snow", Service.SNOWFLAKE_SQL, 200)
    with pytest.raises(BudgetStopError, match="exceeded"):
        settle(ledger, "snow", 201)
    for service in Service:
        with pytest.raises(BudgetStopError, match="exceeded"):
            committed_micros(ledger, service)


@pytest.mark.parametrize("kind", ["missing", "old", "corrupt"])
def test_committed_refuses_a_witness_mismatch_and_repairs_nothing(
    ledger: Ledger, witness: Path, kind: str
) -> None:
    original = witness.read_bytes()
    reserve(ledger, "snow", Service.SNOWFLAKE_SQL, 100)
    if kind == "missing":
        witness.unlink()
    else:
        witness.write_bytes(original if kind == "old" else b"corrupt")
    before = ledger.path.read_bytes()
    with pytest.raises(BudgetStopError, match="witness"):
        committed_micros(ledger, Service.SNOWFLAKE_SQL)
    assert ledger.path.read_bytes() == before
    if kind == "missing":
        assert not witness.exists()
    else:
        assert witness.read_bytes() == (original if kind == "old" else b"corrupt")


def test_committed_refuses_a_missing_ledger_or_foreign_identity(
    ledger: Ledger, tmp_path: Path
) -> None:
    missing = tmp_path / "absent.sqlite"
    with pytest.raises(BudgetStopError):
        committed_micros(Ledger(missing, uuid4()), Service.SNOWFLAKE_SQL)
    assert not missing.exists()
    with pytest.raises(BudgetStopError, match="identity"):
        committed_micros(Ledger(ledger.path, uuid4()), Service.SNOWFLAKE_SQL)
    with pytest.raises(BudgetStopError, match="unknown"):
        committed_micros(ledger, cast(Service, "snowflake_sql"))


def test_open_services_on_an_empty_ledger_is_empty(
    ledger: Ledger, witness: Path
) -> None:
    before = (ledger.path.read_bytes(), witness.read_bytes())
    assert open_services(ledger) == frozenset()
    assert (ledger.path.read_bytes(), witness.read_bytes()) == before


def test_open_services_names_the_one_open_charge(ledger: Ledger, witness: Path) -> None:
    reserve(ledger, "gateway", Service.GATEWAY, 700)
    settle(ledger, "gateway", 300)
    reserve(ledger, "dbx", Service.DATABRICKS_SQL, 9_000)
    before = (ledger.path.read_bytes(), witness.read_bytes())
    restarted = Ledger(ledger.path, ledger.ledger_id)
    assert open_services(restarted) == frozenset({Service.DATABRICKS_SQL})
    assert (ledger.path.read_bytes(), witness.read_bytes()) == before


def test_open_services_names_open_charges_on_two_services(ledger: Ledger) -> None:
    # reserve refuses a second open charge, so write both through the
    # ledger's own transaction, which republishes the witness.
    with budget._transaction(ledger) as db:
        db.executemany(
            "INSERT INTO charges (operation, service, ceiling) VALUES (?, ?, ?)",
            [
                ("snow", Service.SNOWFLAKE_SQL, 1_080_000),
                ("gateway", Service.GATEWAY, 500),
                ("gateway-2", Service.GATEWAY, 600),
            ],
        )
    assert open_services(ledger) == frozenset({Service.SNOWFLAKE_SQL, Service.GATEWAY})


def test_open_services_is_empty_when_everything_is_settled(ledger: Ledger) -> None:
    for operation, service in [
        ("gateway", Service.GATEWAY),
        ("dbx", Service.DATABRICKS_SQL),
        ("snow", Service.SNOWFLAKE_SQL),
    ]:
        reserve(ledger, operation, service, 100)
        settle(ledger, operation, 100)
    assert open_services(ledger) == frozenset()


@pytest.mark.parametrize("kind", ["missing", "old", "corrupt"])
def test_open_services_refuses_a_witness_mismatch_and_repairs_nothing(
    ledger: Ledger, witness: Path, kind: str
) -> None:
    original = witness.read_bytes()
    reserve(ledger, "snow", Service.SNOWFLAKE_SQL, 100)
    if kind == "missing":
        witness.unlink()
    else:
        witness.write_bytes(original if kind == "old" else b"corrupt")
    before = ledger.path.read_bytes()
    with pytest.raises(BudgetStopError, match="witness"):
        open_services(ledger)
    assert ledger.path.read_bytes() == before
    if kind == "missing":
        assert not witness.exists()
    else:
        assert witness.read_bytes() == (original if kind == "old" else b"corrupt")


def test_open_services_refuses_a_missing_ledger_or_foreign_identity(
    ledger: Ledger, tmp_path: Path
) -> None:
    missing = tmp_path / "absent.sqlite"
    with pytest.raises(BudgetStopError):
        open_services(Ledger(missing, uuid4()))
    assert not missing.exists()
    with pytest.raises(BudgetStopError, match="identity"):
        open_services(Ledger(ledger.path, uuid4()))
