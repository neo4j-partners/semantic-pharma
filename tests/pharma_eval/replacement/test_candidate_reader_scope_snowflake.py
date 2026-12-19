"""The SLICE.4 Snowflake reader check that --live runs before sign-in, offline.

Acceptance rules, from arq's ruling (a) on the SLICE.4 Snowflake wiring:

- The check opens its own reader connection before the run signs in:
  connect, then pin_session_role, then read_hierarchy_grants, then close.
  snowflake_demo_backend does not change.
- It signs in as the run's own reader: the MARKET_ACCESS principal from the
  config's principals file, whose Snowflake role must be the config's
  run_role, on the config's account, warehouse and database. A role that is
  not the run role, or one outside MARKET_ACCESS's run roles, is refused
  before any sign-in.
- The read is checked against the four-table scope of the config's endpoint,
  with the shipped ACCEPTED_GRANTS and ACCEPTED_ROLES. A passed check gives a
  Snowflake record that carries the hierarchy check's record.
- The shipped ACCEPTED_ROLES is empty, and every complete read holds the
  Stage A PUBLIC rows with their role memberships, so a live read stops with
  GrantScopeError until the Q10 (c) roles are accepted. The tests that pass a
  read accept those roles first.
- The connection is closed exactly once whatever happens after sign-in,
  before the check runs. A failed sign-in raises InfraError with the class
  and errno only, never the driver's text, which can name the account.
- The Databricks reads are never used on a Snowflake leg.
- eval/config/principals-demo.yaml is the committed principals.yaml with only
  MARKET_ACCESS's Snowflake role set to the run role. The check signs in with
  it, and still refuses the committed principals.yaml before sign-in.
"""

from __future__ import annotations

import dataclasses
import traceback
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from snowflake.connector import errors as sf
from tests.pharma_eval.replacement.demo import test_hierarchy_grants as hg
from tests.pharma_eval.replacement.demo.test_read_hierarchy_grants import (
    LEAKY_TEXT,
    FakeConnection,
)
from tests.pharma_eval.replacement.test_candidate_live import write_config
from tests.pharma_eval.replacement.test_candidate_reader_scope import FakeReads

from pharma_eval import candidate
from pharma_eval.warehouse import demo
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    ACCOUNT_SQL,
    CHECK_SESSION_ROLES,
    DATABASES_SQL,
    DROP_SECONDARY_ROLES,
    GrantScopeError,
    HierarchyGrants,
    ReaderScope,
    check_hierarchy_grants,
    hierarchy_sql,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import (
    SnowflakeCredentials,
    SnowflakeEndpoint,
    load_principals,
)
from pharma_eval.warehouse.sql import SessionRenewalStop
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import REPO_DIR
from pharma_settings.roles import Role

PRINCIPALS = REPO_DIR / "eval" / "config" / "principals.yaml"
DEMO_PRINCIPALS = REPO_DIR / "eval" / "config" / "principals-demo.yaml"
ENDPOINT = SnowflakeEndpoint("acct", "PHARMA_BENCH_WH", "PHARMA_BENCH")
NO_SECONDARY = '{"roles":"","value":""}'


@pytest.fixture
def roles_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accept the 16 Q10 (c) role rows, as Ryan's approval would."""
    monkeypatch.setattr(candidate, "ACCEPTED_ROLES", hg._accept_all_roles())


def reader_principals(tmp_path: Path, role: str = hg.READER) -> Path:
    """The committed principals file with MARKET_ACCESS signing in as role."""
    text = PRINCIPALS.read_text()
    line = (
        "snowflake: {user: PHARMA_SF_MARKET_ACCESS_USER, "
        "private_key_path: PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH, "
        "role: MARKET_ACCESS}"
    )
    assert text.count(line) == 1
    path = tmp_path / "principals.yaml"
    path.write_text(text.replace(line, line.replace("MARKET_ACCESS}", f"{role}}}")))
    return path


def snowflake_config(
    tmp_path: Path, *, principals: Path | None = None, run_role: str = hg.READER
) -> candidate.LiveConfig:
    return candidate.load_live_config(
        write_config(
            tmp_path,
            principals=str(principals or reader_principals(tmp_path)),
            snowflake={
                "account": ENDPOINT.account,
                "warehouse": ENDPOINT.warehouse,
                "database": ENDPOINT.database,
                "run_role": run_role,
            },
        )
    )


@dataclass
class ClosingConnection:
    """A reader connection that counts its closes."""

    closes: int = 0

    def close(self) -> None:
        self.closes += 1


@dataclass
class FakeSnowflake:
    """connect, pin and the hierarchy read, simulated. Records each call."""

    rows: list[hg.Raw] = field(default_factory=hg._read)
    connect_error: BaseException | None = None
    pin_error: BaseException | None = None
    read_error: BaseException | None = None
    conn: ClosingConnection = field(default_factory=ClosingConnection)
    log: list[tuple[object, ...]] = field(default_factory=list)

    def connect(
        self, credentials: SnowflakeCredentials, endpoint: SnowflakeEndpoint
    ) -> ClosingConnection:
        self.log.append(("connect", credentials, endpoint))
        if self.connect_error is not None:
            raise self.connect_error
        return self.conn

    def pin(self, conn: object, role: str) -> None:
        self.log.append(("pin", conn is self.conn, role, self.conn.closes))
        if self.pin_error is not None:
            raise self.pin_error

    def hierarchy(
        self, conn: object, *, scope: ReaderScope, reader: str
    ) -> HierarchyGrants:
        self.log.append(("hierarchy", conn is self.conn, scope, reader))
        if self.read_error is not None:
            raise self.read_error
        return hg._parse(self.rows)

    def reads(self) -> candidate.SnowflakeReads:
        return candidate.SnowflakeReads(
            connect=self.connect,  # type: ignore[arg-type]
            pin=self.pin,
            hierarchy=self.hierarchy,
        )


def checks(
    config: candidate.LiveConfig, fake: FakeSnowflake, dbx: FakeReads | None = None
) -> object:
    return candidate.reader_scope_checks(
        config,
        Platform.SNOWFLAKE,
        reads=(dbx or FakeReads()).reads(),
        snowflake_reads=fake.reads(),
    )


@pytest.mark.usefixtures("roles_accepted")
def test_it_connects_pins_reads_then_closes_once_as_the_run_reader(
    tmp_path: Path,
) -> None:
    principals = reader_principals(tmp_path)
    fake = FakeSnowflake()
    dbx = FakeReads()
    checks(snowflake_config(tmp_path, principals=principals), fake, dbx)
    credentials = load_principals(principals)[Role.MARKET_ACCESS].snowflake
    assert credentials is not None
    assert credentials.role == hg.READER
    assert fake.log == [
        ("connect", credentials, ENDPOINT),
        ("pin", True, hg.READER, 0),
        ("hierarchy", True, hg.SCOPE, hg.READER),
    ]
    assert fake.conn.closes == 1
    assert dbx.log == []


@pytest.mark.usefixtures("roles_accepted")
def test_a_clean_read_gives_the_snowflake_record_with_the_hierarchy(
    tmp_path: Path,
) -> None:
    record = checks(snowflake_config(tmp_path), FakeSnowflake())
    hierarchy = check_hierarchy_grants(
        hg.SCOPE, hg._parse(hg._read()), accepted_roles=hg._accept_all_roles()
    )
    assert len(hierarchy.accepted_roles) == 16
    assert record == demo.reader_scope_record(
        Platform.SNOWFLAKE,
        hierarchy.accepted_grants,
        None,
        warehouses=None,
        unity_catalog=None,
        hierarchy=hierarchy,
    )


def test_the_check_uses_the_shipped_accepted_rows() -> None:
    assert vars(candidate)["ACCEPTED_GRANTS"] is demo.ACCEPTED_GRANTS
    assert vars(candidate)["ACCEPTED_ROLES"] is demo.ACCEPTED_ROLES


def test_the_shipped_empty_accepted_roles_stops_on_the_public_role_rows(
    tmp_path: Path,
) -> None:
    fake = FakeSnowflake()
    with pytest.raises(GrantScopeError, match="may only read the four tables"):
        checks(snowflake_config(tmp_path), fake)
    assert fake.conn.closes == 1


@pytest.mark.usefixtures("roles_accepted")
def test_a_grant_out_of_scope_stops_after_the_connection_closes(
    tmp_path: Path,
) -> None:
    rows = [*hg._read(), hg._raw(hg.READER, "USAGE", "WAREHOUSE", "OTHER_WH")]
    fake = FakeSnowflake(rows=rows)
    with pytest.raises(GrantScopeError, match="OTHER_WH"):
        checks(snowflake_config(tmp_path), fake)
    assert fake.conn.closes == 1


@pytest.mark.parametrize("on", ["pin", "read"])
def test_a_failure_after_sign_in_still_closes_the_connection_once(
    tmp_path: Path, on: str
) -> None:
    error = InfraError("Snowflake role check: stopped")
    fake = FakeSnowflake(**{f"{on}_error": error})  # type: ignore[arg-type]
    with pytest.raises(InfraError) as caught:
        checks(snowflake_config(tmp_path), fake)
    assert caught.value is error
    assert fake.conn.closes == 1
    steps = [entry[0] for entry in fake.log]
    assert steps == (
        ["connect", "pin"] if on == "pin" else ["connect", "pin", "hierarchy"]
    )


@pytest.mark.parametrize(
    "failure",
    [
        sf.DatabaseError(msg=f"sign-in refused at {LEAKY_TEXT}", errno=250001),
        sf.OperationalError(msg=f"lost {LEAKY_TEXT}", errno=250003),
        SessionRenewalStop(f"renewal for {LEAKY_TEXT}"),
    ],
    ids=["refused", "operational", "renewal"],
)
def test_a_failed_sign_in_gives_class_and_errno_only(
    tmp_path: Path, failure: BaseException
) -> None:
    fake = FakeSnowflake(connect_error=failure)
    with pytest.raises(InfraError) as caught:
        checks(snowflake_config(tmp_path), fake)
    error = caught.value
    assert type(error) is InfraError
    assert type(failure).__name__ in str(error)
    assert f"errno {getattr(failure, 'errno', None)}" in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    text = "".join(traceback.format_exception(error))
    assert hg.LOCATOR not in text
    assert hg.ACCOUNT_NAME not in text
    assert [entry[0] for entry in fake.log] == ["connect"]


def test_the_demo_principals_file_is_the_committed_one_with_the_run_role(
    tmp_path: Path,
) -> None:
    assert DEMO_PRINCIPALS.read_text() == reader_principals(tmp_path).read_text()


@pytest.mark.usefixtures("roles_accepted")
def test_the_demo_principals_sign_in_and_the_committed_ones_are_refused(
    tmp_path: Path,
) -> None:
    demo_fake = FakeSnowflake()
    checks(snowflake_config(tmp_path, principals=DEMO_PRINCIPALS), demo_fake)
    credentials = load_principals(DEMO_PRINCIPALS)[Role.MARKET_ACCESS].snowflake
    assert credentials is not None
    assert credentials.role == hg.READER
    assert demo_fake.log[0] == ("connect", credentials, ENDPOINT)
    assert demo_fake.conn.closes == 1
    committed_fake = FakeSnowflake()
    config = snowflake_config(tmp_path, principals=PRINCIPALS)
    with pytest.raises(ConfigError, match="signs in as MARKET_ACCESS, not the run"):
        checks(config, committed_fake)
    assert committed_fake.log == []


def test_a_principal_role_that_is_not_the_run_role_is_refused_before_sign_in(
    tmp_path: Path,
) -> None:
    fake = FakeSnowflake()
    config = snowflake_config(tmp_path, principals=PRINCIPALS)
    with pytest.raises(ConfigError, match="signs in as MARKET_ACCESS, not the run"):
        checks(config, fake)
    assert fake.log == []


def test_a_run_role_outside_market_access_is_refused_before_sign_in(
    tmp_path: Path,
) -> None:
    fake = FakeSnowflake()
    principals = reader_principals(tmp_path, "PHARMA_Q1_SUPPLY_PLANNER")
    config = snowflake_config(
        tmp_path, principals=principals, run_role="PHARMA_Q1_SUPPLY_PLANNER"
    )
    with pytest.raises(ConfigError, match="not one of MARKET_ACCESS"):
        checks(config, fake)
    assert fake.log == []


def test_a_config_without_a_snowflake_block_is_refused(tmp_path: Path) -> None:
    fake = FakeSnowflake()
    config = snowflake_config(tmp_path).model_copy(update={"snowflake": None})
    with pytest.raises(ConfigError, match="no snowflake block"):
        checks(config, fake)
    assert fake.log == []


@pytest.mark.usefixtures("roles_accepted")
def test_the_real_pin_and_read_run_on_one_reader_connection(tmp_path: Path) -> None:
    """The default pin and read, on a scripted connection: the run's statements."""
    conn = FakeConnection(
        {
            DROP_SECONDARY_ROLES: [],
            CHECK_SESSION_ROLES: [
                {
                    "current_role()": hg.READER,
                    "current_secondary_roles()": NO_SECONDARY,
                }
            ],
            ACCOUNT_SQL: [
                {
                    "current_account()": hg.LOCATOR,
                    "current_account_name()": hg.ACCOUNT_NAME,
                }
            ],
            hierarchy_sql(hg.READER): hg._read(),
            DATABASES_SQL: hg._databases(),
        }
    )
    connected: list[SnowflakeEndpoint] = []

    def connect(_: SnowflakeCredentials, endpoint: SnowflakeEndpoint) -> object:
        connected.append(endpoint)
        return conn

    reads = dataclasses.replace(candidate.SnowflakeReads(), connect=connect)  # type: ignore[arg-type]
    record = candidate.reader_scope_checks(
        snowflake_config(tmp_path), Platform.SNOWFLAKE, snowflake_reads=reads
    )
    assert connected == [ENDPOINT]
    assert [sql for sql, _ in conn.sent] == [
        DROP_SECONDARY_ROLES,
        CHECK_SESSION_ROLES,
        ACCOUNT_SQL,
        hierarchy_sql(hg.READER),
        DATABASES_SQL,
    ]
    assert conn.closed
    assert record.hierarchy != "not applicable"


def test_the_default_connect_is_the_reader_sign_in() -> None:
    reads = candidate.SnowflakeReads()
    assert reads.connect is candidate.snowflake_reader_connect
    assert reads.hierarchy is demo.read_hierarchy_grants
    assert reads.pin is demo.pin_session_role


def test_the_reader_sign_in_stops_on_renewal_with_the_metadata_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[object, ...]] = []
    conn = object()

    def connect(*args: object, **kwargs: object) -> object:
        calls.append((*args, kwargs))
        return conn

    monkeypatch.setattr(candidate, "snowflake_connect", connect)
    credentials = SnowflakeCredentials(
        user="U_KEY", private_key_path="K_KEY", role=hg.READER
    )
    assert candidate.snowflake_reader_connect(credentials, ENDPOINT) is conn
    assert calls == [
        (
            credentials,
            ENDPOINT,
            demo.METADATA_TIMEOUT_S,
            {
                "stop_on_renewal": True,
                "login_timeout": candidate.READER_LOGIN_TIMEOUT_S,
            },
        )
    ]
