"""The live Q1 leg on DEMO.2/3's real backends over simulated connections.

Acceptance rules:

- candidate.py opens each leg's session through the real factory, wrapped in
  a fresh OneSubmission whose scope is the leg's own database.
- A query on the four tables, named exactly as the schema prompt names them,
  passes the scope check and reaches the driver once, on both platforms.
- A query on any other table is refused before the driver, the model sees the
  refusal, and the slot is spent.
- One session per attempt: exactly one connection opens, it passes the
  identity check (Databricks) or the role pin and check (Snowflake) first, and
  the task statement runs on that same connection.
- A Snowflake leg runs as the persona role by default, or as its four-table
  reader role when the backend pinned that role.
- Each call of the opener gives a new single-submission session.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import databricks.sql
import pytest
import snowflake.connector
from tests.pharma_eval.replacement.demo import test_databricks_w as dbw
from tests.pharma_eval.replacement.demo import test_snowflake_session as sfs
from tests.pharma_eval.replacement.test_live_q1 import (
    ANSWER,
    CONTRACT,
    DATABASES,
    SLICE,
    make_leg,
    private_store,
    text,
    tool_call,
)

from pharma_eval import candidate, live_q1
from pharma_eval.warehouse import demo
from pharma_eval.warehouse.demo import CHECK_SESSION_ROLES, DROP_SECONDARY_ROLES
from pharma_eval.warehouse.principals import (
    DatabricksCredentials,
    Principal,
    SnowflakeCredentials,
    SnowflakeEndpoint,
)
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

# The live run role stays open until option A (Q45) is settled, so the
# Snowflake legs run both as the persona role and as the four-table reader.
PERSONA = Role.MARKET_ACCESS.value
ENDPOINT = SnowflakeEndpoint(
    "acme-xy12345", "PHARMA_DEMO_WH", DATABASES[Platform.SNOWFLAKE]
)
DATABRICKS = Principal(
    Role.MARKET_ACCESS,
    "demo-market-access",
    databricks=Mock(spec=DatabricksCredentials),
)


def snowflake_principal(role: str) -> Principal:
    return Principal(
        Role.MARKET_ACCESS,
        "demo-market-access",
        snowflake=SnowflakeCredentials(
            user=sfs.USER_KEY, private_key_path=sfs.KEY_PATH_KEY, role=role
        ),
    )


SNOWFLAKE = snowflake_principal(PERSONA)


def four_table_sql(platform: Platform) -> str:
    """One query naming every slice table as the schema prompt names it."""
    catalog = live_q1.slice_catalog(
        SLICE, CONTRACT, platform=platform, database=DATABASES[platform]
    )
    names = ", ".join(t.name for t in catalog.tables)
    return f"SELECT COUNT(*) AS n FROM {names}"  # noqa: S608 (fixed slice names)


def databricks_opener() -> candidate.SessionOpener:
    return candidate.databricks_opener(
        host=dbw.HOST,
        http_path=dbw.PATH,
        warehouse_id=dbw.WAREHOUSE,
        catalog=DATABASES[Platform.DATABRICKS],
        reader_application_id=dbw.READER,
    )


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    yield from private_store(tmp_path, monkeypatch)


@pytest.fixture
def workspace(monkeypatch: pytest.MonkeyPatch) -> dbw.Workspace:
    fake = dbw.Workspace()
    monkeypatch.setattr(demo, "WorkspaceClient", fake)
    return fake


@pytest.fixture
def statements(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every statement a simulated Databricks cursor is asked to run."""
    sent: list[str] = []

    def execute(_cursor: dbw.Cursor, sql: str, *args: object) -> None:
        sent.append(sql)

    monkeypatch.setattr(dbw.Cursor, "execute", execute)
    return sent


@pytest.fixture
def databricks_driver(
    monkeypatch: pytest.MonkeyPatch, workspace: dbw.Workspace, statements: list[str]
) -> dbw.Driver:
    fake = dbw.Driver()

    def connect(**kwargs: object) -> dbw.Connection:
        workspace.events.append("sql")
        return fake(**kwargs)

    monkeypatch.setattr(databricks.sql, "connect", connect)
    return fake


type InstallSnowflake = Callable[[str], sfs.Driver]


@pytest.fixture
def snowflake_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> InstallSnowflake:
    """Installs a fake Snowflake driver whose sessions report the given role."""
    key = tmp_path / "market_access.p8"
    key.write_text("not-a-real-key\n")
    monkeypatch.setenv(sfs.USER_KEY, "PHARMA_DEMO_SVC")
    monkeypatch.setenv(sfs.KEY_PATH_KEY, str(key))

    def install(role: str) -> sfs.Driver:
        fake = sfs.Driver(template=sfs.Session(role=role))
        monkeypatch.setattr(snowflake.connector, "connect", fake)
        return fake

    return install


def test_a_databricks_leg_reads_the_prompt_tables_on_its_one_checked_session(
    store: Path,
    databricks_driver: dbw.Driver,
    workspace: dbw.Workspace,
    statements: list[str],
) -> None:
    sql = four_table_sql(Platform.DATABRICKS)
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql", sql=sql), text(ANSWER)])
    opener = databricks_opener()
    record = leg.run(
        store,
        edit=lambda live: replace(live, open_backend=opener, principal=DATABRICKS),
    )
    assert record.status == "answered"
    (statement,) = record.statements
    assert (statement.sql, statement.status) == (sql, "success")
    assert statement.statement_id == "01ef-task"
    # The reader identity is confirmed once, before the only SQL connection,
    # and that connection is the one the task statement ran on.
    assert workspace.events == ["me", "sql"]
    assert statements == [sql]
    [call] = databricks_driver.calls
    assert call["catalog"] == DATABASES[Platform.DATABRICKS]
    assert call["http_path"] == dbw.PATH
    [connection] = databricks_driver.made
    assert connection.closed


@pytest.mark.parametrize(
    "run_role", [None, sfs.READER], ids=["persona-role", "reader-role"]
)
def test_a_snowflake_leg_reads_the_prompt_tables_on_its_one_pinned_session(
    store: Path, snowflake_driver: InstallSnowflake, run_role: str | None
) -> None:
    role = PERSONA if run_role is None else run_role
    driver = snowflake_driver(role)
    sql = four_table_sql(Platform.SNOWFLAKE)
    leg = make_leg(Platform.SNOWFLAKE, [tool_call("run_sql", sql=sql), text(ANSWER)])
    opener = candidate.snowflake_opener(ENDPOINT, run_role=run_role)
    principal = snowflake_principal(role)
    record = leg.run(
        store, edit=lambda live: replace(live, open_backend=opener, principal=principal)
    )
    assert record.status == "answered"
    (statement,) = record.statements
    assert (statement.sql, statement.status) == (sql, "success")
    # One session: it drops secondary roles and checks its role, then runs
    # the task statement once.
    [session] = driver.sessions
    assert [q for q, _ in session.executed] == [
        DROP_SECONDARY_ROLES,
        CHECK_SESSION_ROLES,
        sql,
    ]
    assert session.closed
    [call] = driver.calls
    assert call["role"] == role
    assert call["database"] == DATABASES[Platform.SNOWFLAKE]


def test_another_databricks_table_is_refused_before_the_driver(
    store: Path,
    databricks_driver: dbw.Driver,
    workspace: dbw.Workspace,
    statements: list[str],
) -> None:
    sql = "SELECT * FROM demo_q1.core.hcp"
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql", sql=sql), text(ANSWER)])
    opener = databricks_opener()
    record = leg.run(
        store,
        edit=lambda live: replace(live, open_backend=opener, principal=DATABRICKS),
    )
    assert record.status == "answered"
    (statement,) = record.statements
    assert statement.status == "failed"
    assert statement.error == "ScopeError"
    # The session opened and passed its identity check, but no statement ran.
    assert workspace.events == ["me", "sql"]
    assert statements == []
    [connection] = databricks_driver.made
    assert connection.closed
    second = leg.gateway.bodies[1]["messages"][-1]
    assert second["role"] == "tool"
    assert "core.hcp" in second["content"].lower()


def test_another_table_is_refused_before_the_driver_and_the_model_sees_it(
    store: Path, snowflake_driver: InstallSnowflake
) -> None:
    driver = snowflake_driver(PERSONA)
    sql = "SELECT * FROM DEMO_Q1.CORE.HCP"
    leg = make_leg(Platform.SNOWFLAKE, [tool_call("run_sql", sql=sql), text(ANSWER)])
    opener = candidate.snowflake_opener(ENDPOINT)
    record = leg.run(
        store, edit=lambda live: replace(live, open_backend=opener, principal=SNOWFLAKE)
    )
    assert record.status == "answered"
    (statement,) = record.statements
    assert statement.status == "failed"
    assert statement.error == "ScopeError"
    [session] = driver.sessions
    assert [q for q, _ in session.executed] == [
        DROP_SECONDARY_ROLES,
        CHECK_SESSION_ROLES,
    ]
    second = leg.gateway.bodies[1]["messages"][-1]
    assert second["role"] == "tool"
    assert "CORE.HCP" in second["content"]


def test_each_opener_call_gives_a_new_single_submission_session(
    databricks_driver: dbw.Driver, workspace: dbw.Workspace
) -> None:
    opener = databricks_opener()
    first, second = opener(), opener()
    assert first is not second
    sql = four_table_sql(Platform.DATABRICKS)
    for session in (first, second):
        session.open(DATABRICKS, 60)
        session.execute(sql, DATABRICKS, 10, 60)
        session.close()
    assert len(databricks_driver.calls) == 2
    assert workspace.events == ["me", "sql", "me", "sql"]
