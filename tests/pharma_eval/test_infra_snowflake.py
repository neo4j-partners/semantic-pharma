"""Recorded Snowflake driver errors: infra, timeout or SQL error [snowflake.md 2.5]."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict
from snowflake.connector import errors as sf_errors

from pharma_eval.agent.infra import is_rate_limit
from pharma_eval.warehouse.errors import InfraError, is_infra_failure
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import (
    SQL_TIMEOUT_TEXT,
    SqlExecutionError,
    SqlTimeoutError,
    snowflake_backend,
)

from ._infra_fakes import _raised_from
from .test_snowflake_backend import (
    ENDPOINT,
    SF_PRINCIPAL,
    FakeDriver,
    fake_driver,
    write_sign_in,
)

FIXTURE = Path(__file__).parents[1] / "fixtures/snowflake/backend/driver_errors.json"


class Outcome(StrEnum):
    INFRA = "infra"
    TIMEOUT = "timeout"
    SQL = "sql"


class RecordedError(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    where: str
    error_class: str
    msg: str | None = None
    errno: int
    sqlstate: str | None = None
    outcome: Outcome
    rate_limit: bool = False

    def build(self) -> sf_errors.Error:
        """The error as the driver raises it, from the driver's own class."""
        error_type = getattr(sf_errors, self.error_class)
        assert issubclass(error_type, sf_errors.Error)
        args: dict[str, object] = {"errno": self.errno}
        if self.msg is not None:
            args["msg"] = self.msg
        if self.sqlstate is not None:
            args["sqlstate"] = self.sqlstate
        error: sf_errors.Error = error_type(**args)
        return error


class Recording(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    driver: str
    note: str
    errors: list[RecordedError]


RECORDED = Recording.model_validate_json(FIXTURE.read_text()).errors


def _cases(*outcomes: Outcome) -> list[object]:
    return [
        pytest.param(case, id=case.id) for case in RECORDED if case.outcome in outcomes
    ]


@pytest.fixture
def key_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return write_sign_in(tmp_path, monkeypatch)


@pytest.fixture
def sf_principal() -> Principal:
    return SF_PRINCIPAL


def test_the_recording_covers_each_outcome() -> None:
    assert {case.outcome for case in RECORDED} == set(Outcome)
    assert any(case.rate_limit for case in RECORDED)


@pytest.mark.parametrize("case", _cases(*Outcome))
def test_is_infra_failure_follows_the_recording(case: RecordedError) -> None:
    assert is_infra_failure(case.build()) is (case.outcome is Outcome.INFRA)


@pytest.mark.parametrize("case", _cases(*Outcome))
def test_only_a_429_is_a_rate_limit(case: RecordedError) -> None:
    assert is_rate_limit(case.build()) is case.rate_limit


def test_a_429_under_another_error_is_found_on_the_cause_chain() -> None:
    wrapped = _raised_from(
        RuntimeError("retries ran out"), sf_errors.TooManyRequests(errno=429)
    )
    assert is_rate_limit(wrapped)
    assert is_infra_failure(wrapped)


def test_a_5xx_is_not_a_rate_limit() -> None:
    assert not is_rate_limit(sf_errors.ServiceUnavailableError(errno=503))


@pytest.mark.usefixtures("key_file")
@pytest.mark.parametrize("case", _cases(Outcome.INFRA))
def test_a_dropped_statement_ends_the_run_and_drops_the_connection(
    case: RecordedError, sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = fake_driver(monkeypatch, FakeDriver(statement_error=case.build()))
    backend = snowflake_backend(ENDPOINT)
    with pytest.raises(InfraError, match=f"snowflake: {case.error_class}: "):
        backend.execute("SELECT 1", sf_principal, 10, 60)
    assert driver.made[0].closed
    assert backend._connections == {}


@pytest.mark.usefixtures("key_file")
@pytest.mark.parametrize("case", _cases(Outcome.TIMEOUT))
def test_a_statement_timeout_reaches_the_model_as_a_timeout(
    case: RecordedError, sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_driver(monkeypatch, FakeDriver(statement_error=case.build()))
    backend = snowflake_backend(ENDPOINT)
    with pytest.raises(SqlTimeoutError, match=f"^{SQL_TIMEOUT_TEXT} 60 s$"):
        backend.execute("SELECT 1", sf_principal, 10, 60)


@pytest.mark.usefixtures("key_file")
@pytest.mark.parametrize("case", _cases(Outcome.SQL))
def test_a_bad_statement_reaches_the_model_as_a_sql_error(
    case: RecordedError, sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_driver(monkeypatch, FakeDriver(statement_error=case.build()))
    backend = snowflake_backend(ENDPOINT)
    with pytest.raises(SqlExecutionError) as raised:
        backend.execute("SELECT nope FROM t", sf_principal, 10, 60)
    assert type(raised.value) is SqlExecutionError
    assert str(raised.value) == str(case.build())
    # A statement error keeps the connection for the next call.
    assert len(backend._connections) == 1


@pytest.mark.usefixtures("key_file")
@pytest.mark.parametrize("case", _cases(Outcome.INFRA))
def test_a_sign_in_that_cannot_reach_snowflake_ends_the_run(
    case: RecordedError, sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_driver(monkeypatch, FakeDriver(connect_error=case.build()))
    with pytest.raises(InfraError, match="snowflake connect"):
        snowflake_backend(ENDPOINT).execute("SELECT 1", sf_principal, 10, 60)


@pytest.mark.usefixtures("key_file")
@pytest.mark.parametrize("case", _cases(Outcome.SQL))
def test_a_refused_sign_in_reaches_the_model(
    case: RecordedError, sf_principal: Principal, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_driver(monkeypatch, FakeDriver(connect_error=case.build()))
    with pytest.raises(SqlExecutionError, match="could not connect as sf-field-sales"):
        snowflake_backend(ENDPOINT).execute("SELECT 1", sf_principal, 10, 60)
