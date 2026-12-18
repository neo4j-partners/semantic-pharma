"""Approval applies across retries, warehouses, sections and process restarts."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest

from pharma_eval.budget import (
    BudgetStopError,
    Ledger,
    Service,
    initialize,
    reserve,
    settle,
)

CAP = 50_000_000  # microdollars


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    return initialize(tmp_path / "project ?#1.sqlite")


def test_gateway_and_compute_share_one_cap_across_sections(ledger: Ledger) -> None:
    reserve(ledger, "snow:extract", Service.GATEWAY, CAP - 1)
    settle(ledger, "snow:extract", CAP - 1)
    reserve(ledger, "snow:query", Service.SNOWFLAKE_SQL, CAP)
    settle(ledger, "snow:query", CAP)
    reserve(ledger, "dbx:audit", Service.DATABRICKS_SQL, 1)
    settle(ledger, "dbx:audit", 1)
    for service in Service:
        with pytest.raises(BudgetStopError, match="cap"):
            reserve(ledger, "resume", service, 1)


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
    with pytest.raises(BudgetStopError):
        settle(ledger, "failed", 0)
    with pytest.raises(BudgetStopError, match="exceeded"):
        reserve(ledger, "another", Service.GATEWAY, 10)


def test_concurrent_dispatch_cannot_race(ledger: Ledger) -> None:
    def attempt(call: str) -> bool:
        try:
            reserve(ledger, call, Service.GATEWAY, CAP)
        except BudgetStopError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ["one", "two"])) == [False, True]


def test_missing_ledger_cannot_reset_the_cap(tmp_path: Path) -> None:
    missing = tmp_path / "absent.sqlite"
    with pytest.raises(BudgetStopError):
        reserve(Ledger(missing, uuid4()), "resume", Service.GATEWAY, 1)
    assert not missing.exists()


def test_replaced_ledger_cannot_resume(ledger: Ledger) -> None:
    reserve(ledger, "one", Service.SNOWFLAKE_SQL, CAP)
    ledger.path.rename(ledger.path.with_suffix(".original"))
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
