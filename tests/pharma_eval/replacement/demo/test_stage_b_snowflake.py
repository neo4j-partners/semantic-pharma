"""Stage B on Snowflake against a fake account: steps a, b and c, offline.

The fake account answers each statement the way the connector would, with the
connector's Python types: NUMBER(38,0) and NUMBER(10,0) as int, NUMBER(18,6) as
Decimal, FLOAT as float, DATE as datetime.date. A real round ledger in tmp_path
holds the charges.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from snowflake.connector import errors as sf

from pharma_eval import budget
from pharma_eval.budget import Ledger, Service
from pharma_eval.q1_slice import (
    SLICE_NAME,
    SLICE_TABLES,
    SliceColumn,
    SliceManifest,
    SliceTable,
    VerifiedSlice,
    load_catalog,
)
from pharma_eval.warehouse import stage_b_snowflake as stage_b
from pharma_eval.warehouse.demo import CHECK_SESSION_ROLES, DROP_SECONDARY_ROLES
from pharma_eval.warehouse.stage_b_snowflake import (
    DATABRICKS_ROUND_CAP_MICROS,
    IDENTITY_ROLE,
    PLAN_A,
    PLAN_C,
    READER_ROLE,
    READER_USER,
    SETTLE_LABEL,
    SNOWFLAKE_ROUND_CAP_MICROS,
    STEP_A_MICROS,
    STEP_A_ROLE,
    STEP_C_MICROS,
    Clock,
    PublicKey,
    StageBStop,
    StepReport,
    Verdict,
    check_private_key,
    grant_statements,
    run_step_a,
    run_step_b,
    run_step_c,
    slice_targets,
)
from pharma_eval.warehouse_names import TABLES_CONTRACT, SnowflakeNames
from pharma_settings.resources import DEFAULT_NAMES

URL = "https://acct.snowflakecomputing.com"
"""Driver error text in these tests carries this. No report may repeat it."""
OPS_USER = "OPS_USER"
NO_SECONDARY = '{"roles":"","value":""}'
SMALL_ROWS = (3, 2, 2, 1)
OUTSIDE = "PHARMA_BENCH.CORE.PRESCRIBER"
OTHER_LEG = "another leg holds an open charge on the round ledger"
OWN_LEG = "a Snowflake step is unsettled on the round ledger"

_ROWS: dict[str, list[tuple[object, ...]]] = {
    "pharma_demo.raw_3p.rxt_wkly": [
        (date(2026, 1, 3), "ME1", "00000000001", "P1", "R", 5, 2),
        (date(2026, 1, 10), "ME2", "00000000002", None, "M", 7, 0),
        (date(2026, 1, 10), "ME1", "00000000001", "P2", "R", 1, 1),
    ],
    "pharma_demo.biz.mkt_def_driver": [
        ("00000000001", "MKT", date(2025, 1, 1), date(2026, 12, 31), "a.csv"),
        ("00000000002", "MKT", date(2025, 1, 1), None, "a.csv"),
    ],
    "pharma_demo.core.product": [
        ("00000000001", "BRAND", "PACK", "MOL", "Y"),
        ("00000000002", "OTHER", "PACK", "MOL", "N"),
    ],
    "pharma_demo.ref.chnl": [("R", "Retail")],
}
_ARROW = {"STRING": pa.string(), "DATE": pa.date32(), "INT": pa.int64()}


# --- fakes -----------------------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return datetime(2026, 12, 18, tzinfo=UTC) + timedelta(seconds=self.t)

    def monotonic(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds

    def clock(self) -> Clock:
        return Clock(self.now, self.monotonic, self.sleep)


@dataclasses.dataclass(frozen=True)
class Sent:
    role: str
    user: str
    warehouse: str | None
    sql: str
    kwargs: dict[str, Any]


def _refusal(errno: int) -> sf.ProgrammingError:
    return sf.ProgrammingError(msg=f"refused at {URL}", errno=errno, sfqid="q-err")


class FakeAccount:
    """One Snowflake account as the connector shows it to the four roles."""

    def __init__(
        self, clock: FakeClock, tables: dict[str, list[tuple[Any, ...]]]
    ) -> None:
        self.clock = clock
        self.state = "SUSPENDED"
        self.suspend_works = True
        self.sent: list[Sent] = []
        self.connects: list[tuple[str, str | None]] = []
        self.connect_errors: dict[str, BaseException] = {}
        self.errors: dict[str, BaseException] = {}
        """A statement that starts with the key raises the value."""
        self.replies: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}
        """A statement that starts with the key gets these names and rows."""
        self.seconds = 1.0
        self.slow: dict[str, float] = {}
        self.reported_role: dict[str, str] = {}
        self.reported_user: dict[str, str] = {}
        self.tables = tables
        self.describe = {
            name: [(c.upper(), stage_b.SNOWFLAKE_TYPES[t]) for c, t in columns]
            for name, columns in _contract_columns().items()
        }
        self.counts: dict[str, int] = {}
        self.outside_readable = False
        self.roles: set[str] = set()
        self.users: dict[str, dict[str, str]] = {}
        self.user_role_grants: list[tuple[str, str]] = []
        self.role_grants: list[dict[str, str]] = []
        self.role_owner = IDENTITY_ROLE
        self.key_fp: str | None = None

    def connect(self, role: str, warehouse: str | None) -> FakeConnection:
        self.connects.append((role, warehouse))
        if role in self.connect_errors:
            raise self.connect_errors[role]
        return FakeConnection(self, role, OPS_USER, warehouse)

    def connect_reader(self) -> FakeConnection:
        self.connects.append((READER_ROLE, stage_b.WAREHOUSE))
        if READER_ROLE in self.connect_errors:
            raise self.connect_errors[READER_ROLE]
        return FakeConnection(self, READER_ROLE, READER_USER, stage_b.WAREHOUSE)

    def run(
        self, conn: FakeConnection, sql: str, kwargs: dict[str, Any]
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        self.sent.append(Sent(conn.role, conn.user, conn.warehouse, sql, kwargs))
        self.clock.t += next(
            (s for k, s in self.slow.items() if sql.startswith(k)), self.seconds
        )
        for key, error in self.errors.items():
            if sql.startswith(key):
                raise error
        for key, reply in self.replies.items():
            if sql.startswith(key):
                return reply
        return self._answer(conn, sql)

    def _answer(  # noqa: C901, PLR0911 - one branch per statement kind
        self, conn: FakeConnection, sql: str
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        if sql == DROP_SECONDARY_ROLES:
            return ["status"], [("ok",)]
        if sql == CHECK_SESSION_ROLES:
            return ["CURRENT_ROLE()", "CURRENT_SECONDARY_ROLES()"], [
                (conn.role, NO_SECONDARY)
            ]
        if sql == "SELECT CURRENT_USER(), CURRENT_ROLE()":
            user = self.reported_user.get(conn.role, conn.user)
            role = self.reported_role.get(conn.role, conn.role)
            return ["CURRENT_USER()", "CURRENT_ROLE()"], [(user, role)]
        if sql.startswith("SHOW WAREHOUSES"):
            return self._warehouses()
        if sql.startswith(f"ALTER WAREHOUSE {stage_b.WAREHOUSE} SUSPEND"):
            if self.suspend_works:
                self.state = "SUSPENDED"
            return ["status"], [("ok",)]
        if sql.startswith("DESCRIBE TABLE "):
            columns = self.describe[sql.removeprefix("DESCRIBE TABLE ")]
            return ["name", "type", "kind", "null?"], [
                (name, sql_type, "COLUMN", "Y") for name, sql_type in columns
            ]
        if sql.startswith("SHOW TABLES LIKE 'PRESCRIBER' IN SCHEMA PHARMA_BENCH.CORE"):
            return ["created_on", "name", "kind"], [("t", "PRESCRIBER", "TABLE")]
        if sql.startswith("SELECT COUNT(*) FROM "):
            return self._count(conn, sql.removeprefix("SELECT COUNT(*) FROM "))
        if sql.startswith('SELECT "'):
            self.state = "STARTED"
            return _selected_names(sql), list(
                reversed(self.tables[sql.rsplit(" FROM ", 1)[1]])
            )
        if sql.startswith("USE ROLE "):
            raise _refusal(stage_b.ERRNO_ROLE_NOT_GRANTED)
        return self._identity_statement(sql)

    def _warehouses(self) -> tuple[list[str], list[tuple[Any, ...]]]:
        names = [
            "name",
            "state",
            "type",
            "size",
            "running",
            "queued",
            "auto_suspend",
            "auto_resume",
        ]
        row = (stage_b.WAREHOUSE, self.state, "STANDARD", "X-Small", 0, 0, 60, "true")
        return names, [row]

    def _count(
        self, conn: FakeConnection, table: str
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        if table == OUTSIDE and conn.role == READER_ROLE and not self.outside_readable:
            raise _refusal(stage_b.ERRNO_NOT_AUTHORIZED)
        self.state = "STARTED"
        count = self.counts.get(table, len(self.tables.get(table, [])))
        return ["COUNT(*)"], [(count,)]

    def _identity_statement(  # noqa: PLR0911 - one branch per statement kind
        self, sql: str
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        words = sql.split()
        if sql.startswith("SHOW ROLES LIKE "):
            return ["name"], [(r,) for r in sorted(self.roles)]
        if sql.startswith("SHOW USERS LIKE "):
            return _user_rows(self.users)
        if sql.startswith("CREATE ROLE "):
            self.roles.add(words[2])
            return ["status"], [("ok",)]
        if sql.startswith("CREATE USER "):
            body = sql.split("RSA_PUBLIC_KEY = '", 1)[1].split("'", 1)[0]
            der = base64.b64decode(body, validate=True)
            fp = base64.b64encode(hashlib.sha256(der).digest()).decode()
            self.key_fp = f"SHA256:{fp}"
            self.users[words[2]] = {
                "name": words[2],
                "type": "SERVICE",
                "disabled": "false",
                "has_password": "false",
                "has_rsa_public_key": "true",
                "default_role": READER_ROLE,
                "default_secondary_roles": "[]",
            }
            return ["status"], [("ok",)]
        if sql.startswith("GRANT ROLE "):
            self.user_role_grants.append((words[2], words[5]))
            return ["status"], [("ok",)]
        if sql.startswith("GRANT "):
            self.role_grants.append(
                {
                    "privilege": words[1],
                    "granted_on": words[3],
                    "name": words[4],
                    "granted_to": "ROLE",
                    "grantee_name": words[-1],
                    "grant_option": "false",
                }
            )
            return ["status"], [("ok",)]
        return self._show_grants(sql)

    def _show_grants(self, sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
        named = sql.rsplit(maxsplit=1)[-1]
        if sql.startswith("SHOW GRANTS TO USER "):
            return ["role", "granted_to", "grantee_name"], [
                (role, "USER", user)
                for role, user in self.user_role_grants
                if user == named
            ]
        if sql.startswith("SHOW GRANTS OF ROLE "):
            return ["role", "granted_to", "grantee_name"], [
                (role, "USER", user)
                for role, user in self.user_role_grants
                if role == named
            ]
        if sql.startswith("SHOW GRANTS TO ROLE "):
            keys = [
                "privilege",
                "granted_on",
                "name",
                "granted_to",
                "grantee_name",
                "grant_option",
            ]
            return keys, [tuple(g[k] for k in keys) for g in self.role_grants]
        if sql.startswith("SHOW GRANTS ON ROLE "):
            return [
                "privilege",
                "granted_on",
                "name",
                "granted_to",
                "grantee_name",
                "grant_option",
            ], [("OWNERSHIP", "ROLE", READER_ROLE, "ROLE", self.role_owner, "true")]
        if sql.startswith("DESC USER "):
            return ["property", "value", "default", "description"], [
                ("NAME", READER_USER, "null", "Name"),
                ("RSA_PUBLIC_KEY_FP", str(self.key_fp), "null", "Fingerprint"),
            ]
        raise AssertionError(f"the fake account has no answer for {sql!r}")


def _selected_names(sql: str) -> list[str]:
    listed = sql.removeprefix("SELECT ").split(" FROM ", 1)[0]
    return [name.strip().strip('"') for name in listed.split(",")]


def _user_rows(
    users: dict[str, dict[str, str]],
) -> tuple[list[str], list[tuple[Any, ...]]]:
    keys = [
        "name",
        "type",
        "disabled",
        "has_password",
        "has_rsa_public_key",
        "default_role",
        "default_secondary_roles",
    ]
    return keys, [tuple(u[k] for k in keys) for u in users.values()]


class FakeCursor:
    def __init__(self, conn: FakeConnection) -> None:
        self._conn = conn
        self.description: list[tuple[str]] | None = None
        self.sfqid: str | None = None
        self._rows: list[tuple[Any, ...]] = []

    def execute(self, sql: str, **kwargs: Any) -> FakeCursor:  # noqa: ANN401
        names, rows = self._conn.account.run(self._conn, sql, kwargs)
        self.description = [(name,) for name in names]
        self._rows = list(rows)
        self.sfqid = f"q{len(self._conn.account.sent)}"
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return list(self._rows[:size])

    def close(self) -> None:
        return None


class FakeConnection:
    def __init__(
        self, account: FakeAccount, role: str, user: str, warehouse: str | None
    ) -> None:
        self.account = account
        self.role = role
        self.user = user
        self.warehouse = warehouse
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def close(self) -> None:
        self.closed = True


# --- fixtures --------------------------------------------------------------


def _contract_columns() -> dict[str, list[tuple[str, str]]]:
    """The four tables' contract columns, keyed by Snowflake name."""
    catalog = load_catalog(TABLES_CONTRACT)
    targets = {}
    for entry in catalog.tables:
        if entry.fq_name in SLICE_TABLES:
            name = SnowflakeNames(DEFAULT_NAMES, stage_b.DATABASE).snowflake_name(
                entry.fq_name
            )
            targets[name] = [(c.name, c.type) for c in entry.columns]
    return targets


@pytest.fixture
def frozen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> VerifiedSlice:
    """A small slice in the frozen layout, with the expected counts set to it."""
    monkeypatch.setattr(stage_b, "EXPECTED_ROWS", SMALL_ROWS)
    catalog = {e.fq_name: e for e in load_catalog(TABLES_CONTRACT).tables}
    root = tmp_path / "slice"
    tables = []
    for fq in SLICE_TABLES:
        entry = catalog[fq]
        rows = _ROWS[fq]
        path = f"{fq.replace('.', '/')}.parquet"
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        arrays = {
            c.name: pa.array([r[i] for r in rows], type=_ARROW[c.type])
            for i, c in enumerate(entry.columns)
        }
        pq.write_table(pa.table(arrays), root / path)
        tables.append(
            SliceTable(
                fq_name=fq,
                snowflake_name=SnowflakeNames(
                    DEFAULT_NAMES, stage_b.DATABASE
                ).snowflake_name(fq),
                path=path,
                row_count=len(rows),
                content_hash="0" * 64,
                columns=tuple(
                    SliceColumn(name=c.name, type=c.type) for c in entry.columns
                ),
            )
        )
    manifest = SliceManifest(
        slice=SLICE_NAME,
        version=1,
        parent_manifest_hash="0" * 64,
        as_of="2026-12-18",
        seed=42,
        tables=tuple(tables),
    )
    return VerifiedSlice(root, manifest)


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    return budget.initialize(tmp_path / "ledger.sqlite")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def account(clock: FakeClock, frozen: VerifiedSlice) -> FakeAccount:
    tables = {
        target.snowflake_name: list(_ROWS[target.fq_name])
        for target in slice_targets(frozen)
    }
    return FakeAccount(clock, tables)


def _step_a(ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount) -> StepReport:
    return run_step_a(
        ledger=ledger,
        frozen=frozen,
        connect=account.connect,
        clock=account.clock.clock(),
    )


def _step_c(ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount) -> StepReport:
    return run_step_c(
        ledger=ledger,
        frozen=frozen,
        connect=account.connect,
        connect_reader=account.connect_reader,
        clock=account.clock.clock(),
    )


def _record(report: StepReport) -> str:
    return json.dumps(dataclasses.asdict(report), default=str)


def _settled_at_bound(ledger: Ledger, report: StepReport, bound: int) -> None:
    assert report.settled_micros == bound
    assert report.settle_label == SETTLE_LABEL
    assert budget.open_services(ledger) == frozenset()
    assert budget.committed_micros(ledger, Service.SNOWFLAKE_SQL) == bound


def _left_open(ledger: Ledger, report: StepReport) -> None:
    assert report.verdict == "fault"
    assert report.exit_code == 2
    assert report.settled_micros is None
    assert "left open on purpose" in str(report.reason)
    assert budget.open_services(ledger) == frozenset({Service.SNOWFLAKE_SQL})
    assert URL not in _record(report)


def _priced(account: FakeAccount, role: str) -> list[str]:
    return [
        s.sql
        for s in account.sent
        if s.role == role and s.kwargs.get("timeout") == stage_b.STATEMENT_TIMEOUT_S
    ]


# --- the plan ----------------------------------------------------------------


def test_each_step_worst_case_fits_its_priced_window() -> None:
    assert (PLAN_A.worst_case_s, PLAN_A.priced_window_s) == (1110, 1440)
    assert (PLAN_C.worst_case_s, PLAN_C.priced_window_s) == (1060, 1080)
    assert STEP_A_MICROS + STEP_C_MICROS <= SNOWFLAKE_ROUND_CAP_MICROS
    assert (STEP_A_MICROS, STEP_C_MICROS) == (1_080_000, 810_000)
    assert DATABRICKS_ROUND_CAP_MICROS == 25_000_000


def test_select_names_the_contract_columns_in_order_in_upper_case(
    frozen: VerifiedSlice,
) -> None:
    target = slice_targets(frozen)[3]
    assert target.select() == 'SELECT "CHNL_CD", "CHNL_NM" FROM PHARMA_BENCH.REF.CHNL'
    assert all("*" not in t.select() for t in slice_targets(frozen))


def test_exit_codes_keep_a_fault_apart_from_a_failed_check() -> None:
    verdicts: tuple[Verdict, ...] = ("pass", "fail", "fault", "stop")
    codes = {v: StepReport("a", verdict=v).exit_code for v in verdicts}
    assert codes == {"pass": 0, "fail": 1, "fault": 2, "stop": 3}


# --- step a ------------------------------------------------------------------


def test_step_a_passes_and_settles_at_the_bound(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    report = _step_a(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("pass", 0), report.reason
    _settled_at_bound(ledger, report, STEP_A_MICROS)
    assert [t.problem for t in report.tables] == [None] * 4
    assert all(t.warehouse_hash == t.expected_hash for t in report.tables)
    assert [t.counted_rows for t in report.tables] == list(SMALL_ROWS)
    assert report.window is not None
    assert report.window.suspend_confirmed
    assert report.window.priced_seconds == 1440
    assert account.state == "SUSPENDED"
    assert account.connects == [(STEP_A_ROLE, stage_b.WAREHOUSE)]
    assert [(i.label, i.user, i.role) for i in report.identities] == [
        ("operator", OPS_USER, STEP_A_ROLE)
    ]
    identity, *checks = report.statements
    assert identity.sql == "SELECT CURRENT_USER(), CURRENT_ROLE()"
    assert all(s.user == OPS_USER and s.role == STEP_A_ROLE for s in checks)
    assert f"outside table for the deny check: {OUTSIDE}" in report.notes
    assert len(_priced(account, STEP_A_ROLE)) == stage_b.STEP_A_STATEMENTS
    assert not any("*" in s for s in _priced(account, STEP_A_ROLE) if "COUNT" not in s)


def test_every_step_a_statement_runs_without_retries_and_with_a_limit(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    _step_a(ledger, frozen, account)

    pinned = {DROP_SECONDARY_ROLES, CHECK_SESSION_ROLES}
    for sent in account.sent:
        if sent.sql in pinned:
            assert sent.kwargs == {}
        else:
            assert sent.kwargs["_no_retry"] is True
            assert sent.kwargs["timeout"] in {20, 60}


@pytest.mark.parametrize(
    ("column", "value"),
    [
        pytest.param("TRX_QTY", Decimal("5.000000"), id="number-18-6-decimal"),
        pytest.param("TRX_QTY", 5.0, id="float"),
        pytest.param("TRX_QTY", True, id="boolean"),
        pytest.param("WK_END_DT", datetime(2026, 1, 3, tzinfo=UTC), id="timestamp"),
        pytest.param("WK_END_DT", "2026-01-03", id="date-as-text"),
        pytest.param("PLAN_ID", 7, id="int-as-string"),
    ],
)
def test_step_a_names_the_column_a_connector_type_does_not_fit(
    ledger: Ledger,
    frozen: VerifiedSlice,
    account: FakeAccount,
    column: str,
    value: object,
) -> None:
    table = "PHARMA_BENCH.RAW_3P.RXT_WKLY"
    names = [c.upper() for c, _ in _contract_columns()[table]]
    first = list(account.tables[table][0])
    first[names.index(column)] = value
    account.tables[table][0] = tuple(first)

    report = _step_a(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    _settled_at_bound(ledger, report, STEP_A_MICROS)
    problem = str(report.tables[0].problem)
    assert f"{table}.{column}" in problem
    assert report.tables[0].warehouse_hash is None
    assert [t.problem for t in report.tables[1:]] == [None] * 3


def test_step_a_hashes_number_38_0_ints_like_the_parquet_file(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    """NUMBER(38,0) reaches Python as int, the same as NUMBER(10,0)."""
    table = "PHARMA_BENCH.RAW_3P.RXT_WKLY"
    assert all(type(r[5]) is int for r in account.tables[table])

    report = _step_a(ledger, frozen, account)

    assert report.tables[0].problem is None


def _extra_column(columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [*columns, ("LOADED_AT", "TIMESTAMP_NTZ(9)")]


def _lower_case(columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(columns[0][0].lower(), columns[0][1]), *columns[1:]]


def _wide_int(columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(n, "NUMBER(38,0)" if t == "NUMBER(10,0)" else t) for n, t in columns]


def _reordered(columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [columns[1], columns[0], *columns[2:]]


def _missing(columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return columns[:-1]


@pytest.mark.parametrize(
    "change", [_extra_column, _lower_case, _wide_int, _reordered, _missing]
)
def test_step_a_reads_no_table_when_one_table_differs_from_the_contract(
    ledger: Ledger,
    frozen: VerifiedSlice,
    account: FakeAccount,
    change: Callable[[list[tuple[str, str]]], list[tuple[str, str]]],
) -> None:
    table = "PHARMA_BENCH.RAW_3P.RXT_WKLY"
    account.describe[table] = change(account.describe[table])

    report = _step_a(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    _settled_at_bound(ledger, report, STEP_A_MICROS)
    assert "not the contract's" in str(report.tables[0].problem)
    assert [t.problem for t in report.tables[1:]] == [
        "not read: another table differs"
    ] * 3
    assert _priced(account, STEP_A_ROLE) == []


def test_step_a_fails_when_a_value_differs(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.tables["PHARMA_BENCH.REF.CHNL"] = [("R", "Retail pharmacy")]

    report = _step_a(ledger, frozen, account)

    assert report.verdict == "fail"
    assert (
        report.tables[3].problem == "the sorted-row hash differs from the SLICE.1 file"
    )


def test_step_a_fails_when_the_count_differs(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.counts["PHARMA_BENCH.CORE.PRODUCT"] = 13

    report = _step_a(ledger, frozen, account)

    assert report.verdict == "fail"
    assert report.tables[2].problem == "counted 13 rows, not 2"


def test_step_a_stops_when_the_operator_cannot_read_a_table(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.errors["DESCRIBE TABLE PHARMA_BENCH.BIZ"] = _refusal(2003)

    report = _step_a(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    assert "errno 2003" in str(report.reason)
    _settled_at_bound(ledger, report, STEP_A_MICROS)
    assert URL not in _record(report)
    assert _priced(account, STEP_A_ROLE) == []


def test_step_a_stops_when_the_outside_table_is_missing(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.replies["SHOW TABLES LIKE"] = (["name"], [("PRESCRIBERS",)])

    report = _step_a(ledger, frozen, account)

    assert report.verdict == "fail"
    assert "PHARMA_BENCH.CORE.PRESCRIBER was not found exactly once" in str(
        report.reason
    )


@pytest.mark.parametrize("state", ["RESUMING", "SUSPENDING"])
def test_step_a_fails_when_the_warehouse_is_busy(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount, state: str
) -> None:
    account.state = state

    report = _step_a(ledger, frozen, account)

    assert report.verdict == "fail"
    assert f"state {state}" in str(report.reason)
    assert _priced(account, STEP_A_ROLE) == []


# --- the round ledger ---------------------------------------------------------


def test_an_open_databricks_charge_is_the_other_leg_stop(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    budget.reserve(ledger, "demo-round:stage-b:azure:a", Service.DATABRICKS_SQL, 500)

    report = _step_a(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("stop", 3)
    reason = str(report.reason)
    assert reason.startswith("nothing reserved and nothing sent: ")
    assert OTHER_LEG in reason
    assert "databricks_sql" in reason
    assert "This is not a ledger fault; do not reconcile." in reason
    assert account.sent == [] and account.connects == []
    assert budget.open_services(ledger) == frozenset({Service.DATABRICKS_SQL})


def test_an_open_gateway_charge_is_the_other_leg_stop(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    budget.reserve(ledger, "demo-round:gateway", Service.GATEWAY, 500)

    report = _step_c(ledger, frozen, account)

    assert report.verdict == "stop"
    assert OTHER_LEG in str(report.reason)
    assert account.sent == []


def test_an_open_snowflake_charge_is_this_legs_own_and_needs_reconciling(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    # reserve refuses a second open charge, so write both through the
    # ledger's own transaction, which republishes the witness.
    with budget._transaction(ledger) as db:
        db.executemany(
            "INSERT INTO charges (operation, service, ceiling) VALUES (?, ?, ?)",
            [
                (stage_b.OPERATION_A, Service.SNOWFLAKE_SQL, STEP_A_MICROS),
                ("demo-round:stage-b:azure:a", Service.DATABRICKS_SQL, 500),
            ],
        )

    report = _step_c(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("stop", 3)
    assert OWN_LEG in str(report.reason)
    assert OTHER_LEG not in str(report.reason)
    assert account.sent == []


def test_a_step_past_the_round_cap_is_refused_before_any_reserve(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    budget.reserve(ledger, "earlier", Service.SNOWFLAKE_SQL, 9_500_000)
    budget.settle(ledger, "earlier", 9_500_000)

    report = _step_a(ledger, frozen, account)

    assert report.verdict == "stop"
    assert "would pass the 10000000 cap" in str(report.reason)
    assert budget.committed_micros(ledger, Service.SNOWFLAKE_SQL) == 9_500_000
    assert account.sent == []


def test_a_step_reserved_once_is_not_reserved_again(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    assert _step_a(ledger, frozen, account).verdict == "pass"
    sent = len(account.sent)

    again = _step_a(ledger, frozen, account)

    assert again.verdict == "stop"
    assert len(account.sent) == sent
    assert budget.committed_micros(ledger, Service.SNOWFLAKE_SQL) == STEP_A_MICROS


# --- R5: the priced window -----------------------------------------------------


def test_no_statement_starts_that_could_end_past_the_priced_window(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.seconds = 100.0

    report = _step_a(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    assert "could run past the step's priced window, so it was not sent" in str(
        report.reason
    )
    assert report.window is not None
    assert report.window.seconds <= report.window.priced_seconds
    assert report.window.suspend_confirmed
    _settled_at_bound(ledger, report, STEP_A_MICROS)


def test_a_measured_window_past_its_price_is_left_open(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.slow['SELECT "WK_END_DT"'] = 1500.0

    report = _step_a(ledger, frozen, account)

    _left_open(ledger, report)
    assert "the measured window ran" in str(report.reason)
    assert report.window is not None
    assert report.window.seconds > 1440
    assert report.window.suspend_confirmed


def test_an_unconfirmed_suspend_is_left_open(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount, clock: FakeClock
) -> None:
    account.suspend_works = False

    report = _step_a(ledger, frozen, account)

    _left_open(ledger, report)
    assert f"{stage_b.WAREHOUSE} was not confirmed suspended" in str(report.reason)
    assert report.window is not None
    assert not report.window.suspend_confirmed
    assert report.window.suspend_polls > 1
    assert set(clock.sleeps) == {stage_b.SUSPEND_POLL_S}


# --- R6: identity lines ---------------------------------------------------------


def test_step_a_stays_open_when_the_session_runs_as_another_role(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.reported_role[STEP_A_ROLE] = "ACCOUNTADMIN"

    report = _step_a(ledger, frozen, account)

    # The session is closed unused, so no session of the planned role can
    # suspend the warehouse: the step stays open for reconciliation.
    _left_open(ledger, report)
    reason = str(report.reason)
    assert reason.startswith("the operator session runs as role ACCOUNTADMIN, not")
    assert "was not confirmed suspended" in reason
    assert [(i.label, i.role) for i in report.identities] == [
        ("operator", "ACCOUNTADMIN")
    ]
    assert not any(s.sql.startswith("SHOW WAREHOUSES") for s in account.sent)


def test_step_c_fails_when_the_reader_signs_in_as_another_user(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.reported_user[READER_ROLE] = OPS_USER

    report = _step_c(ledger, frozen, account)

    assert report.verdict == "fail"
    assert f"runs as user {OPS_USER}, not {READER_USER}" in str(report.reason)
    assert _priced(account, READER_ROLE) == []
    _settled_at_bound(ledger, report, STEP_C_MICROS)


# --- R7: fault exits --------------------------------------------------------------


def _driver_down() -> sf.OperationalError:
    return sf.OperationalError(msg=f"connection reset by {URL}", errno=250001)


@pytest.mark.parametrize(
    ("where", "raised"),
    [
        pytest.param("connect", _driver_down(), id="sign-in"),
        pytest.param(DROP_SECONDARY_ROLES, _driver_down(), id="role-pin"),
        pytest.param(
            "SELECT COUNT(*) FROM PHARMA_BENCH.BIZ", _driver_down(), id="count"
        ),
        pytest.param(
            'SELECT "PROD_NDC11", "BRAND_NM"', _refusal(604), id="timeout-604"
        ),
        pytest.param(
            "DESCRIBE TABLE PHARMA_BENCH.REF", _refusal(630), id="timeout-630"
        ),
    ],
)
def test_step_a_driver_faults_exit_2_and_leave_the_reservation_open(
    ledger: Ledger,
    frozen: VerifiedSlice,
    account: FakeAccount,
    where: str,
    raised: sf.Error,
) -> None:
    if where == "connect":
        account.connect_errors[STEP_A_ROLE] = raised
    else:
        account.errors[where] = raised

    report = _step_a(ledger, frozen, account)

    _left_open(ledger, report)
    assert f"errno {raised.errno}" in str(report.reason)
    assert report.tables == []


@pytest.mark.parametrize(
    ("where", "raised"),
    [
        pytest.param("reader", _driver_down(), id="reader-sign-in"),
        pytest.param("SELECT COUNT(*) FROM PHARMA_BENCH.CORE.PRODUCT", _refusal(604)),
        pytest.param("USE ROLE", _driver_down(), id="use-role"),
    ],
)
def test_step_c_driver_faults_exit_2_and_leave_the_reservation_open(
    ledger: Ledger,
    frozen: VerifiedSlice,
    account: FakeAccount,
    where: str,
    raised: sf.Error,
) -> None:
    if where == "reader":
        account.connect_errors[READER_ROLE] = raised
    else:
        account.errors[where] = raised

    report = _step_c(ledger, frozen, account)

    _left_open(ledger, report)
    assert account.state == "SUSPENDED"


def test_a_step_after_a_fault_stops_on_its_own_open_charge(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.errors["SELECT COUNT(*)"] = _driver_down()
    assert _step_a(ledger, frozen, account).verdict == "fault"
    del account.errors["SELECT COUNT(*)"]

    report = _step_c(ledger, frozen, account)

    assert report.verdict == "stop"
    assert OWN_LEG in str(report.reason)


# --- step b ------------------------------------------------------------------


def _public_key_der() -> bytes:
    """A syntactically whole 2048-bit RSA SubjectPublicKeyInfo."""
    modulus = b"\x02\x82\x01\x01\x00" + bytes([0xC1] * 256)
    exponent = b"\x02\x03\x01\x00\x01"
    rsa_key = b"\x30\x82\x01\x0a" + modulus + exponent
    bits = b"\x03\x82\x01\x0f\x00" + rsa_key
    algorithm = stage_b._RSA_SPKI_PREFIX
    body = algorithm + bits
    return b"\x30\x82" + len(body).to_bytes(2, "big") + body


def _pem(der: bytes) -> str:
    text = base64.b64encode(der).decode()
    lines = [text[i : i + 64] for i in range(0, len(text), 64)]
    return "\n".join(["-----BEGIN PUBLIC KEY-----", *lines, "-----END PUBLIC KEY-----"])


@pytest.fixture
def public_key(tmp_path: Path) -> PublicKey:
    path = tmp_path / "reader.pub"
    path.write_text(_pem(_public_key_der()) + "\n", encoding="ascii")
    return PublicKey.read(path)


def _step_b(
    account: FakeAccount, key: PublicKey, grant_role: str = "SECURITYADMIN"
) -> StepReport:
    return run_step_b(connect=account.connect, grant_role=grant_role, public_key=key)


def test_step_b_creates_the_reader_with_exactly_ten_grants_and_no_warehouse(
    account: FakeAccount, public_key: PublicKey
) -> None:
    report = _step_b(account, public_key)

    assert (report.verdict, report.exit_code) == ("pass", 0), report.reason
    assert {warehouse for _, warehouse in account.connects} == {None}
    assert [(i.label, i.role) for i in report.identities] == [
        ("observer", STEP_A_ROLE),
        ("identity", IDENTITY_ROLE),
        ("granter", "SECURITYADMIN"),
    ]
    created = [
        s for s in report.statements if s.sql.startswith(("CREATE", "GRANT ROLE"))
    ]
    assert {s.role for s in created} == {IDENTITY_ROLE}
    assert [s.sql.split(" TYPE")[0] for s in created] == [
        f"CREATE ROLE {READER_ROLE}",
        f"CREATE USER {READER_USER}",
        f"GRANT ROLE {READER_ROLE} TO USER {READER_USER}",
    ]
    grants = [
        s
        for s in report.statements
        if s.sql.startswith(("GRANT USAGE", "GRANT SELECT"))
    ]
    assert [s.sql for s in grants] == grant_statements()
    assert {s.role for s in grants} == {"SECURITYADMIN"}
    assert len(grants) == 10
    assert report.reserved_micros == 0 and report.operation is None


def test_step_b_sends_the_key_but_records_only_its_fingerprint(
    account: FakeAccount, public_key: PublicKey
) -> None:
    report = _step_b(account, public_key)

    sent = next(s.sql for s in account.sent if s.sql.startswith("CREATE USER"))
    assert public_key.body in sent
    assert account.key_fp == public_key.fingerprint
    record = _record(report)
    assert public_key.body not in record
    assert public_key.body[:40] not in record
    assert f"<key {public_key.fingerprint}>" in record
    shown = next(s.sql for s in report.statements if s.sql.startswith("CREATE USER"))
    assert "TYPE = SERVICE" in shown
    assert "DEFAULT_SECONDARY_ROLES = ()" in shown
    assert "PASSWORD" not in shown


def test_step_b_grants_nothing_future_and_nothing_on_staging(
    account: FakeAccount, public_key: PublicKey
) -> None:
    _step_b(account, public_key)

    granted = " ".join(s.sql for s in account.sent if s.sql.startswith("GRANT"))
    assert "FUTURE" not in granted
    assert "STAGING" not in granted
    assert "ALL " not in granted


def test_step_b_records_the_fallback_grant_role(
    account: FakeAccount, public_key: PublicKey
) -> None:
    report = _step_b(account, public_key, grant_role="ACCOUNTADMIN")

    assert report.verdict == "pass"
    assert "the object grants ran as the fallback ACCOUNTADMIN" in report.notes


def test_step_b_refuses_any_other_grant_role_before_sending(
    account: FakeAccount, public_key: PublicKey
) -> None:
    report = _step_b(account, public_key, grant_role="SYSADMIN")

    assert (report.verdict, report.exit_code) == ("stop", 3)
    assert account.connects == [] and account.sent == []


@pytest.mark.parametrize("existing", ["role", "user"])
def test_step_b_never_reuses_a_role_or_user(
    account: FakeAccount, public_key: PublicKey, existing: str
) -> None:
    if existing == "role":
        account.roles.add(READER_ROLE)
    else:
        account.replies["SHOW USERS LIKE"] = (["name"], [(READER_USER,)])

    report = _step_b(account, public_key)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    assert "already exists" in str(report.reason)
    assert not any(s.sql.startswith("CREATE") for s in account.sent)


def test_step_b_matches_names_exactly_not_like_patterns(
    account: FakeAccount, public_key: PublicKey
) -> None:
    """LIKE treats _ as a wildcard, so a near name is not the reader role."""
    account.roles.add("PHARMA_Q1XMARKET_ACCESS")

    report = _step_b(account, public_key)

    assert report.verdict == "pass"


def _extra_grant(account: FakeAccount) -> None:
    original = account._show_grants

    def wider(sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
        names, rows = original(sql)
        if sql.startswith("SHOW GRANTS TO ROLE "):
            extra = (
                "SELECT",
                "TABLE",
                "PHARMA_BENCH.STAGING.X",
                "ROLE",
                READER_ROLE,
                "false",
            )
            rows = [*rows, extra]
        return names, rows

    account._show_grants = wider  # type: ignore[method-assign]


def _grant_option(account: FakeAccount) -> None:
    original = account._show_grants

    def optioned(sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
        names, rows = original(sql)
        if sql.startswith("SHOW GRANTS TO ROLE "):
            rows = [(*r[:5], "true") for r in rows]
        return names, rows

    account._show_grants = optioned  # type: ignore[method-assign]


def _second_holder(account: FakeAccount) -> None:
    account.user_role_grants.append((READER_ROLE, "SOMEONE_ELSE"))


def _other_owner(account: FakeAccount) -> None:
    account.role_owner = "ACCOUNTADMIN"


def _password(account: FakeAccount) -> None:
    original = account._identity_statement

    def with_password(sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
        names, rows = original(sql)
        if sql.startswith("CREATE USER "):
            account.users[READER_USER]["has_password"] = "true"  # noqa: S105
        return names, rows

    account._identity_statement = with_password  # type: ignore[method-assign]


def _other_key(account: FakeAccount) -> None:
    account.replies["DESC USER"] = (
        ["property", "value"],
        [("RSA_PUBLIC_KEY_FP", "SHA256:other")],
    )


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (_extra_grant, "are not the ten"),
        (_grant_option, "has the grant option"),
        (_second_holder, "is held by"),
        (_other_owner, "grants on it"),
        (_password, "is not a keyed SERVICE user"),
        (_other_key, "key fingerprint is not the planned key"),
    ],
)
def test_step_b_post_checks_fail_on_any_difference(
    account: FakeAccount,
    public_key: PublicKey,
    change: Callable[[FakeAccount], None],
    said: str,
) -> None:
    change(account)

    report = _step_b(account, public_key)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    assert said in str(report.reason)


def test_step_b_driver_fault_exits_2_and_says_the_state_may_be_partial(
    account: FakeAccount, public_key: PublicKey
) -> None:
    account.errors["GRANT SELECT"] = _driver_down()

    report = _step_b(account, public_key)

    assert (report.verdict, report.exit_code) == ("fault", 2)
    assert "may exist in part" in str(report.reason)
    assert URL not in _record(report)


def test_step_b_fails_when_the_warehouse_is_not_idle(
    account: FakeAccount, public_key: PublicKey
) -> None:
    account.state = "STARTED"

    report = _step_b(account, public_key)

    assert report.verdict == "fail"
    assert not any(s.sql.startswith("CREATE") for s in account.sent)


# --- step c ------------------------------------------------------------------


def test_step_c_runs_the_deny_check_in_the_ruled_order_and_passes(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    report = _step_c(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("pass", 0), report.reason
    _settled_at_bound(ledger, report, STEP_C_MICROS)
    reader = [s for s in report.statements if s.role == READER_ROLE]
    assert [(s.sql, s.outcome, s.errno) for s in reader] == [
        ("SELECT CURRENT_USER(), CURRENT_ROLE()", "ok", None),
        (f"SELECT COUNT(*) FROM {OUTSIDE}", "refused", 2003),  # noqa: S608
        ("SELECT COUNT(*) FROM PHARMA_BENCH.RAW_3P.RXT_WKLY", "ok", None),
        ("SELECT COUNT(*) FROM PHARMA_BENCH.BIZ.MKT_DEF_DRIVER", "ok", None),
        ("SELECT COUNT(*) FROM PHARMA_BENCH.CORE.PRODUCT", "ok", None),
        ("SELECT COUNT(*) FROM PHARMA_BENCH.REF.CHNL", "ok", None),
        ("USE ROLE PHARMA_DATA_READER", "refused", 3013),
    ]
    assert {s.user for s in reader[1:]} == {READER_USER}
    assert len(_priced(account, READER_ROLE)) == stage_b.STEP_C_STATEMENTS
    assert [(i.label, i.user, i.role) for i in report.identities] == [
        ("operator", OPS_USER, STEP_A_ROLE),
        ("reader", READER_USER, READER_ROLE),
    ]
    assert [t.counted_rows for t in report.tables] == list(SMALL_ROWS)


def test_steps_a_and_c_commit_their_two_bounds(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    assert _step_a(ledger, frozen, account).verdict == "pass"
    assert _step_c(ledger, frozen, account).verdict == "pass"

    committed = budget.committed_micros(ledger, Service.SNOWFLAKE_SQL)
    assert committed == STEP_A_MICROS + STEP_C_MICROS


def test_step_c_fails_when_the_reader_can_read_the_outside_table(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.outside_readable = True

    report = _step_c(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    assert "succeeded; it must be refused" in str(report.reason)
    _settled_at_bound(ledger, report, STEP_C_MICROS)


@pytest.mark.parametrize(
    ("where", "errno"),
    [
        pytest.param(f"SELECT COUNT(*) FROM {OUTSIDE}", 2043, id="deny"),  # noqa: S608
        pytest.param("USE ROLE", 2003, id="use-role"),
    ],
)
def test_step_c_fails_on_a_refusal_with_another_errno(
    ledger: Ledger,
    frozen: VerifiedSlice,
    account: FakeAccount,
    where: str,
    errno: int,
) -> None:
    account.errors[where] = _refusal(errno)

    report = _step_c(ledger, frozen, account)

    assert (report.verdict, report.exit_code) == ("fail", 1)
    assert f"errno {errno}, not" in str(report.reason)
    assert URL not in _record(report)


def test_step_c_fails_when_the_use_role_succeeds(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.replies["USE ROLE"] = (["status"], [("ok",)])

    report = _step_c(ledger, frozen, account)

    assert report.verdict == "fail"
    assert "USE ROLE PHARMA_DATA_READER" in str(report.reason)


def test_step_c_fails_when_the_reader_cannot_read_one_of_the_four(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.errors["SELECT COUNT(*) FROM PHARMA_BENCH.REF.CHNL"] = _refusal(2003)

    report = _step_c(ledger, frozen, account)

    assert report.verdict == "fail"
    assert "errno 2003" in str(report.reason)
    _settled_at_bound(ledger, report, STEP_C_MICROS)


def test_step_c_fails_when_a_count_differs(
    ledger: Ledger, frozen: VerifiedSlice, account: FakeAccount
) -> None:
    account.counts["PHARMA_BENCH.REF.CHNL"] = 7

    report = _step_c(ledger, frozen, account)

    assert report.verdict == "fail"
    assert report.tables[3].problem == "counted 7 rows, not 1"


# --- keys ------------------------------------------------------------------------


def test_public_key_fingerprint_is_the_sha256_of_its_der(public_key: PublicKey) -> None:
    der = _public_key_der()
    digest = base64.b64encode(hashlib.sha256(der).digest()).decode()
    assert public_key.fingerprint == f"SHA256:{digest}"
    assert base64.b64decode(public_key.body) == der


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("ssh-rsa AAAA", id="not-pem"),
        pytest.param(
            "-----BEGIN PUBLIC KEY-----\n!!!!\n-----END PUBLIC KEY-----",
            id="not-base64",
        ),
        pytest.param(_pem(b"\x30" + b"\x00" * 300), id="not-rsa"),
        pytest.param(
            _pem(_public_key_der()).replace("PUBLIC KEY", "PRIVATE KEY"), id="private"
        ),
    ],
)
def test_public_key_refuses_anything_but_an_rsa_public_key(
    tmp_path: Path, text: str
) -> None:
    path = tmp_path / "key.pub"
    path.write_text(text, encoding="ascii")

    with pytest.raises(StageBStop):
        PublicKey.read(path)


def test_private_key_must_be_outside_the_repo_and_mode_600(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    inside = repo / "reader.p8"
    outside = tmp_path / "keys" / "reader.p8"
    outside.parent.mkdir()
    for path in (inside, outside):
        path.write_text("key", encoding="ascii")
        path.chmod(0o600)

    check_private_key(outside, repo)
    with pytest.raises(StageBStop, match="inside the repository"):
        check_private_key(inside, repo)
    outside.chmod(0o644)
    with pytest.raises(StageBStop, match="mode 644, not 600"):
        check_private_key(outside, repo)
