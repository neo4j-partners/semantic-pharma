"""The Snowflake demo session: one role, no retries, cleanup [DEMO.3].

Simulated connections only. Acceptance rules:

- Each new session drops every secondary role and proves that CURRENT_ROLE()
  is the expected role, here MARKET_ACCESS, before any task statement runs.
- A wrong role, a still-active secondary role or a refused check closes the
  session and ends the run. No task statement is sent on it.
- The task statement asks the driver not to resend it. A lost reply ends the
  run and drops the session.
- Every statement closes its cursor, and close() ends every session.
- The Snowflake run role defaults to the persona's role name. A configured run
  role, the persona's own PHARMA_Q1_ four-table reader, is the role signed in
  with and the role the session check expects. The persona must still match,
  and its credentials must name the run role, or sign-in is refused. Any other
  run role, such as an admin role, another persona's reader or another
  spelling, is refused when the backend is built. The backend
  names the role it pins, so the tool layer checks credentials against it.
- The session opened ahead of the run is the one the task statement uses,
  even when the statement runs on another thread.
- A reply longer than the row limit is cut to the limit and flagged.
- A session opened again after a lost reply is pinned and checked again
  before any statement, and a wrong role on it ends the run.
- After a statement past the time limit, every cursor is closed and close()
  still ends the session.
- Wrapped in OneSubmission, a statement outside the four tables opens no
  session, and after the one submission a second statement reaches no session.
- eval/config/principals-demo.yaml is the committed principals.yaml with only
  MARKET_ACCESS's Snowflake role set to the run role, so the live Snowflake run
  can sign in as its run role.
"""

from __future__ import annotations

import inspect
import threading
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import snowflake.connector
from snowflake.connector.cursor import SnowflakeCursor
from snowflake.connector.errors import OperationalError, ProgrammingError

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    CHECK_SESSION_ROLES,
    DROP_SECONDARY_ROLES,
    OneSubmission,
    ScopeError,
    SubmissionSpentError,
    TableScope,
    snowflake_demo_backend,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeCredentials,
    SnowflakeEndpoint,
)
from pharma_eval.warehouse.sql import SessionRenewalStop, SqlTimeoutError
from pharma_settings.roles import Role

USER_KEY = "PHARMA_SF_MARKET_ACCESS_USER"
KEY_PATH_KEY = "PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH"
ENDPOINT = SnowflakeEndpoint(
    account="acme-xy12345", warehouse="PHARMA_DEMO_WH", database="PHARMA_BENCH"
)
MARKET = Principal(
    Role.MARKET_ACCESS,
    "market-access-demo",
    snowflake=SnowflakeCredentials(
        user=USER_KEY, private_key_path=KEY_PATH_KEY, role="MARKET_ACCESS"
    ),
)
TASK = "SELECT chnl_nm FROM PHARMA_BENCH.REF.CHNL"
READER = "PHARMA_Q1_MARKET_ACCESS"
NO_SECONDARY = '{"roles":"","value":""}'


@dataclass
class Session:
    """One fake Snowflake session that answers the role check as told."""

    role: str = "MARKET_ACCESS"
    secondary: str = NO_SECONDARY
    refuse: BaseException | None = None
    task_error: BaseException | None = None
    task_rows: int = 1
    executed: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    cursors: list[Cursor] = field(default_factory=list)
    closed: bool = False
    # snowflake_connect sets the renewal stop on it.
    rest: SimpleNamespace = field(default_factory=SimpleNamespace)

    def cursor(self) -> Cursor:
        cursor = Cursor(self)
        self.cursors.append(cursor)
        return cursor

    def close(self) -> None:
        self.closed = True


@dataclass
class Cursor:
    session: Session
    description: list[tuple[str]] | None = None
    rows: list[tuple[Any, ...]] = field(default_factory=list)
    closed: bool = False
    sfqid: str | None = None

    def execute(self, sql: str, *args: object, **kwargs: object) -> None:
        self.session.executed.append((sql, kwargs))
        if sql == DROP_SECONDARY_ROLES:
            if self.session.refuse is not None:
                raise self.session.refuse
            return
        if sql == CHECK_SESSION_ROLES:
            self.description = [("ROLE",), ("SECONDARY",)]
            self.rows = [(self.session.role, self.session.secondary)]
            return
        if self.session.task_error is not None:
            raise self.session.task_error
        self.description = [("CHNL_NM",)]
        self.rows = [("Commercial",)] * self.session.task_rows
        self.sfqid = "01b2-task"

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return self.rows[:size]

    def close(self) -> None:
        self.closed = True


@dataclass
class Driver:
    sessions: list[Session] = field(default_factory=list)
    calls: list[dict[str, object]] = field(default_factory=list)
    template: Session = field(default_factory=Session)

    def __call__(self, **kwargs: object) -> Session:
        self.calls.append(kwargs)
        session = Session(
            self.template.role,
            self.template.secondary,
            self.template.refuse,
            self.template.task_error,
            self.template.task_rows,
        )
        self.sessions.append(session)
        return session


@pytest.fixture
def driver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Driver:
    key = tmp_path / "market_access.p8"
    key.write_text("not-a-real-key\n")
    monkeypatch.setenv(USER_KEY, "PHARMA_DEMO_SVC")
    monkeypatch.setenv(KEY_PATH_KEY, str(key))
    fake = Driver()
    monkeypatch.setattr(snowflake.connector, "connect", fake)
    return fake


def _sql(session: Session) -> list[str]:
    return [sql for sql, _ in session.executed]


def test_a_session_drops_secondary_roles_and_checks_the_role_first(
    driver: Driver,
) -> None:
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    result = backend.execute(TASK, MARKET, 10, 45)
    assert result.rows == [["Commercial"]]
    assert result.statement_id == "01b2-task"
    [session] = driver.sessions
    assert _sql(session) == [DROP_SECONDARY_ROLES, CHECK_SESSION_ROLES, TASK]
    assert driver.calls[0]["role"] == "MARKET_ACCESS"
    assert driver.calls[0]["session_parameters"] == {"STATEMENT_TIMEOUT_IN_SECONDS": 45}
    assert all(cursor.closed for cursor in session.cursors)


def test_the_task_statement_is_sent_without_driver_retries(driver: Driver) -> None:
    snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS).execute(TASK, MARKET, 10, 45)
    [session] = driver.sessions
    assert session.executed[-1] == (TASK, {"_no_retry": True})
    # The installed driver still takes the option, so an upgrade cannot drop it.
    assert "_no_retry" in inspect.signature(SnowflakeCursor.execute).parameters


def test_a_demo_session_stops_on_a_renewal_request(driver: Driver) -> None:
    snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS).execute(TASK, MARKET, 10, 45)
    [session] = driver.sessions
    with pytest.raises(SessionRenewalStop):
        session.rest._renew_session()


@pytest.mark.parametrize(
    "template",
    [
        pytest.param(Session(role="FIELD_SALES"), id="wrong-role"),
        pytest.param(Session(role="ACCOUNTADMIN"), id="admin-role"),
        pytest.param(Session(secondary='{"roles":"PUBLIC"}'), id="secondary"),
        pytest.param(Session(secondary="not json"), id="unreadable"),
        pytest.param(
            Session(refuse=ProgrammingError("not allowed")), id="refused-drop"
        ),
    ],
)
def test_a_session_that_fails_the_role_check_ends_the_run(
    driver: Driver, template: Session
) -> None:
    driver.template = template
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    for _ in range(2):
        with pytest.raises(InfraError):
            backend.execute(TASK, MARKET, 10, 45)
    assert all(TASK not in _sql(session) for session in driver.sessions)
    assert all(session.closed for session in driver.sessions)


def test_a_principal_of_another_role_is_refused_before_sign_in(
    driver: Driver,
) -> None:
    other = Principal(
        Role.FIELD_SALES,
        "field-sales",
        snowflake=SnowflakeCredentials(
            user=USER_KEY, private_key_path=KEY_PATH_KEY, role="FIELD_SALES"
        ),
    )
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    with pytest.raises(InfraError, match="MARKET_ACCESS"):
        backend.execute(TASK, other, 10, 45)
    assert driver.calls == []


def test_a_lost_reply_ends_the_run_and_drops_the_session(driver: Driver) -> None:
    # Without retries the driver turns a lost reply into an empty response,
    # which its cursor reads as a KeyError, not as a driver error.
    driver.template = Session(task_error=KeyError("success"))
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    with pytest.raises(InfraError, match="reply"):
        backend.execute(TASK, MARKET, 10, 45)
    [session] = driver.sessions
    assert session.closed
    assert all(cursor.closed for cursor in session.cursors)


def test_a_broken_connection_ends_the_run_and_drops_the_session(
    driver: Driver,
) -> None:
    driver.template = Session(task_error=OperationalError("connection reset"))
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    with pytest.raises(InfraError):
        backend.execute(TASK, MARKET, 10, 45)
    assert driver.sessions[0].closed


def test_a_statement_past_the_limit_is_a_timeout(driver: Driver) -> None:
    driver.template = Session(task_error=ProgrammingError("timeout", errno=630))
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    with pytest.raises(SqlTimeoutError):
        backend.execute(TASK, MARKET, 10, 45)


def test_open_checks_the_session_before_any_task_statement(driver: Driver) -> None:
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    backend.open(MARKET, 45)
    backend.execute(TASK, MARKET, 10, 45)
    [session] = driver.sessions
    assert _sql(session) == [DROP_SECONDARY_ROLES, CHECK_SESSION_ROLES, TASK]


def test_close_ends_every_session(driver: Driver) -> None:
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    backend.open(MARKET, 45)
    backend.close()
    assert [session.closed for session in driver.sessions] == [True]


def _principal(persona: Role, snowflake_role: str) -> Principal:
    return Principal(
        persona,
        "q1-reader",
        snowflake=SnowflakeCredentials(
            user=USER_KEY, private_key_path=KEY_PATH_KEY, role=snowflake_role
        ),
    )


def test_a_configured_run_role_is_signed_in_with_and_checked(driver: Driver) -> None:
    driver.template = Session(role=READER)
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS, run_role=READER)
    backend.execute(TASK, _principal(Role.MARKET_ACCESS, READER), 10, 45)
    [call] = driver.calls
    assert call["role"] == READER
    [session] = driver.sessions
    assert _sql(session) == [DROP_SECONDARY_ROLES, CHECK_SESSION_ROLES, TASK]


def test_with_a_run_role_a_session_on_the_shared_role_ends_the_run(
    driver: Driver,
) -> None:
    driver.template = Session(role="MARKET_ACCESS")
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS, run_role=READER)
    with pytest.raises(InfraError, match=READER):
        backend.execute(TASK, _principal(Role.MARKET_ACCESS, READER), 10, 45)
    [session] = driver.sessions
    assert TASK not in _sql(session)
    assert session.closed


@pytest.mark.parametrize(
    ("persona", "snowflake_role"),
    [
        (Role.MARKET_ACCESS, "MARKET_ACCESS"),
        (Role.FIELD_SALES, READER),
    ],
    ids=["credentials-name-the-shared-role", "another-persona"],
)
def test_with_a_run_role_a_mismatched_principal_is_refused_before_sign_in(
    driver: Driver, persona: Role, snowflake_role: str
) -> None:
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS, run_role=READER)
    with pytest.raises(InfraError, match=READER):
        backend.execute(TASK, _principal(persona, snowflake_role), 10, 45)
    assert driver.calls == []


@pytest.mark.parametrize(
    "run_role",
    [
        "ACCOUNTADMIN",
        "SYSADMIN",
        "PHARMA_Q1_FIELD_SALES",
        "FIELD_SALES",
        "pharma_q1_market_access",
        "Pharma_Q1_Market_Access",
        "",
        '"PHARMA_Q1_MARKET_ACCESS"',
        "PHARMA_Q1_MARKET_ACCESS; DROP ROLE X",
    ],
)
def test_a_run_role_must_be_the_personas_own(driver: Driver, run_role: str) -> None:
    with pytest.raises(ConfigError, match="run role"):
        snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS, run_role=run_role)
    assert driver.calls == []


def test_the_session_opened_ahead_serves_the_task_on_another_thread(
    driver: Driver,
) -> None:
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    backend.open(MARKET, 45)
    rows: list[list[list[Any]]] = []
    worker = threading.Thread(
        target=lambda: rows.append(backend.execute(TASK, MARKET, 10, 45).rows)
    )
    worker.start()
    worker.join()
    assert rows == [[["Commercial"]]]
    [session] = driver.sessions
    assert _sql(session) == [DROP_SECONDARY_ROLES, CHECK_SESSION_ROLES, TASK]


@pytest.mark.parametrize(
    ("run_role", "pinned"),
    [(None, "MARKET_ACCESS"), ("MARKET_ACCESS", "MARKET_ACCESS"), (READER, READER)],
)
def test_the_backend_names_the_role_it_pins(
    driver: Driver, run_role: str | None, pinned: str
) -> None:
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS, run_role=run_role)
    assert backend.session_role == pinned


def test_a_reply_past_the_row_limit_is_cut_and_flagged(driver: Driver) -> None:
    driver.template = Session(task_rows=25)
    result = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS).execute(
        TASK, MARKET, 10, 45
    )
    assert len(result.rows) == 10
    assert result.truncated


def test_a_session_opened_again_is_checked_again(driver: Driver) -> None:
    driver.template = Session(task_error=KeyError("success"))
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    with pytest.raises(InfraError):
        backend.execute(TASK, MARKET, 10, 45)
    driver.template = Session()
    backend.execute(TASK, MARKET, 10, 45)
    first, second = driver.sessions
    assert first.closed
    assert _sql(second) == [DROP_SECONDARY_ROLES, CHECK_SESSION_ROLES, TASK]
    assert [call["role"] for call in driver.calls] == ["MARKET_ACCESS"] * 2


def test_a_wrong_role_on_a_session_opened_again_ends_the_run(driver: Driver) -> None:
    driver.template = Session(task_error=KeyError("success"))
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    with pytest.raises(InfraError):
        backend.execute(TASK, MARKET, 10, 45)
    driver.template = Session(role="PHARMA_DATA_READER")
    with pytest.raises(InfraError, match="PHARMA_DATA_READER"):
        backend.execute(TASK, MARKET, 10, 45)
    second = driver.sessions[1]
    assert TASK not in _sql(second)
    assert second.closed


def test_a_timed_out_statement_leaves_nothing_open(driver: Driver) -> None:
    driver.template = Session(task_error=ProgrammingError("timeout", errno=630))
    backend = snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS)
    with pytest.raises(SqlTimeoutError):
        backend.execute(TASK, MARKET, 10, 45)
    [session] = driver.sessions
    assert all(cursor.closed for cursor in session.cursors)
    backend.close()
    assert session.closed


def _one_submission(driver: Driver) -> OneSubmission:
    return OneSubmission(
        snowflake_demo_backend(ENDPOINT, Role.MARKET_ACCESS),
        TableScope.snowflake(ENDPOINT.database),
    )


def test_a_statement_outside_the_four_tables_opens_no_session(driver: Driver) -> None:
    attempt = _one_submission(driver)
    with pytest.raises(ScopeError):
        attempt.execute("SELECT * FROM PHARMA_BENCH.CORE.HCP", MARKET, 10, 45)
    with pytest.raises(SubmissionSpentError):
        attempt.execute(TASK, MARKET, 10, 45)
    assert driver.calls == []


def test_after_one_submission_no_statement_reaches_the_session(
    driver: Driver,
) -> None:
    driver.template = Session(task_error=ProgrammingError("timeout", errno=630))
    attempt = _one_submission(driver)
    with pytest.raises(SqlTimeoutError):
        attempt.execute(TASK, MARKET, 10, 45)
    with pytest.raises(SubmissionSpentError):
        attempt.execute(TASK, MARKET, 10, 45)
    [session] = driver.sessions
    assert _sql(session).count(TASK) == 1
    attempt.close()
    assert session.closed


REPO_DIR = Path(__file__).resolve().parents[4]
PRINCIPALS = REPO_DIR / "eval" / "config" / "principals.yaml"
DEMO_PRINCIPALS = REPO_DIR / "eval" / "config" / "principals-demo.yaml"
RUN_ROLE = "PHARMA_Q1_MARKET_ACCESS"


def test_the_demo_principals_file_is_the_committed_one_with_the_run_role() -> None:
    line = (
        "snowflake: {user: PHARMA_SF_MARKET_ACCESS_USER, "
        "private_key_path: PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH, "
        "role: MARKET_ACCESS}"
    )
    committed = PRINCIPALS.read_text()
    assert committed.count(line) == 1
    expected = committed.replace(line, line.replace("MARKET_ACCESS}", f"{RUN_ROLE}}}"))
    assert DEMO_PRINCIPALS.read_text() == expected
