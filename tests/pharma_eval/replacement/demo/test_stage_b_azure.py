"""Stage B Azure: reuse check, reader setup and access checks, against fakes."""

from __future__ import annotations

import stat
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from databricks.sdk.service.catalog import PermissionsChange
from databricks.sdk.service.sql import (
    State,
    WarehouseAccessControlRequest,
    WarehousePermissionLevel,
)

from pharma_eval import budget
from pharma_eval.budget import BudgetStopError, Ledger, Service
from pharma_eval.q1_slice import (
    SLICE_TABLES,
    SliceColumn,
    SliceManifest,
    SliceTable,
    VerifiedSlice,
)
from pharma_eval.warehouse import stage_b_azure as sb
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError
from pharma_settings import read_env_file

BENCH = "581c0f2b3ff0030c"
HOST = "adb-1.2.azuredatabricks.net"
APP_ID = "0b6e5a8e-3c55-4c0e-9a77-2f1f3b0a1c11"

COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    SLICE_TABLES[0]: (
        ("wk_end_dt", "DATE"),
        ("prscrbr_me", "STRING"),
        ("trx_qty", "INT"),
    ),
    SLICE_TABLES[1]: (("prod_ndc11", "STRING"), ("eff_from", "DATE")),
    SLICE_TABLES[2]: (("prod_ndc11", "STRING"), ("brand_nm", "STRING")),
    SLICE_TABLES[3]: (("chnl_cd", "STRING"), ("chnl_nm", "STRING")),
}
ROWS: dict[str, list[tuple[object, ...]]] = {
    SLICE_TABLES[0]: [
        (date(2025, 1, 3), "m1", 4),
        (date(2025, 1, 10), "m2", 7),
        (date(2025, 1, 10), "m1", 0),
    ],
    SLICE_TABLES[1]: [("n1", date(2024, 1, 1)), ("n2", date(2024, 6, 1))],
    SLICE_TABLES[2]: [("n1", "Alpha"), ("n2", "Beta")],
    SLICE_TABLES[3]: [("R", "Retail"), ("M", "Mail"), ("L", "LTC")],
}
ARROW_TYPES = {"DATE": pa.date32(), "STRING": pa.string(), "INT": pa.int32()}


def _write_slice(root: Path) -> VerifiedSlice:
    tables = []
    for fq_name in SLICE_TABLES:
        columns = COLUMNS[fq_name]
        rows = ROWS[fq_name]
        arrays = {
            name: pa.array([r[i] for r in rows], type=ARROW_TYPES[sql_type])
            for i, (name, sql_type) in enumerate(columns)
        }
        path = f"{fq_name}.parquet"
        pq.write_table(pa.table(arrays), root / path)
        tables.append(
            SliceTable(
                fq_name=fq_name,
                snowflake_name=fq_name.upper(),
                path=path,
                row_count=len(rows),
                content_hash="unused",
                columns=tuple(SliceColumn(name=n, type=t) for n, t in columns),
            )
        )
    manifest = SliceManifest(
        slice="Q1-four-tables",
        version=1,
        parent_manifest_hash="p",
        as_of="2025-01-10",
        seed=1,
        tables=tuple(tables),
    )
    return VerifiedSlice(root, manifest)


@pytest.fixture
def slice_(tmp_path: Path) -> VerifiedSlice:
    root = tmp_path / "slice"
    root.mkdir()
    return _write_slice(root)


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    return budget.initialize(tmp_path / "ledger.sqlite")


# Fakes.


@dataclass
class Result:
    names: tuple[str, ...]
    rows: list[tuple[object, ...]]


@dataclass
class FakeCursor:
    results: dict[str, Result | Exception]
    executed: list[str] = field(default_factory=list)
    _rows: list[tuple[object, ...]] = field(default_factory=list)
    _names: tuple[str, ...] = ()
    closed: bool = False

    @property
    def description(self) -> Sequence[Sequence[object]] | None:
        return [(n, "string") for n in self._names]

    def execute(self, operation: str) -> object:
        self.executed.append(operation)
        result = self.results[operation]
        if isinstance(result, Exception):
            raise result
        self._names, self._rows = result.names, list(result.rows)
        return self

    def fetchmany(self, size: int) -> Sequence[Sequence[object]]:
        batch, self._rows = self._rows[:size], self._rows[size:]
        return batch

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeConnection:
    cursor_: FakeCursor
    closed: bool = False

    def cursor(self) -> FakeCursor:
        return self.cursor_

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeWarehouses:
    error: Exception | None = None
    stopped: list[str] = field(default_factory=list)

    def stop(self, warehouse_id: str) -> None:
        self.stopped.append(warehouse_id)
        if self.error is not None:
            raise self.error


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        now = self.t
        self.t += timedelta(seconds=90)
        return now


def _reuse_results(
    edit: Callable[[str, Result], Result] | None = None,
) -> dict[str, Result | Exception]:
    out: dict[str, Result | Exception] = {}
    for table in SLICE_TABLES:
        names = tuple(n for n, _ in COLUMNS[table])
        result = Result(names, list(ROWS[table]))
        sql = ", ".join(f"`{n}`" for n in names)
        source = ".".join(f"`{p}`" for p in table.split("."))
        statement = f"SELECT {sql} FROM {source}"  # noqa: S608 fixed test names
        out[statement] = edit(table, result) if edit else result
    return out


@dataclass
class Rig:
    ports: sb.WindowPorts
    cursor: FakeCursor
    conn: FakeConnection
    warehouses: FakeWarehouses
    lines: list[str]
    connects: list[int]


def _rig(
    ledger: Ledger,
    results: dict[str, Result | Exception],
    *,
    open_services: frozenset[Service] = frozenset(),
    stop_error: Exception | None = None,
) -> Rig:
    cursor = FakeCursor(results)
    conn = FakeConnection(cursor)
    warehouses = FakeWarehouses(stop_error)
    lines: list[str] = []
    connects: list[int] = []

    def connect() -> FakeConnection:
        connects.append(1)
        return conn

    def open_on(seen: Ledger) -> frozenset[Service]:
        assert seen == ledger
        return open_services

    ports = sb.WindowPorts(
        target=sb.StageBTarget(HOST, BENCH),
        funds=sb.RoundBudget(ledger, open_on),
        connect=connect,
        warehouses=warehouses,
        log=lines.append,
        now=Clock(),
    )
    return Rig(ports, cursor, conn, warehouses, lines, connects)


def _spent(ledger: Ledger, service: Service, micros: int) -> None:
    """A settled charge from an earlier step of the round."""
    operation = f"earlier-{service}-{micros}"
    budget.reserve(ledger, operation, service, micros)
    budget.settle(ledger, operation, micros)


def _open_reservations(ledger: Ledger) -> bool:
    """True when the ledger refuses a new reservation for an unsettled one."""
    try:
        budget.reserve(ledger, "probe", Service.DATABRICKS_SQL, 1)
    except BudgetStopError as exc:
        return "unsettled" in str(exc)
    return False


# Target.


@pytest.mark.parametrize("warehouse", ["1ad956697a680c71", "short", "XYZ0f2b3ff0030c1"])
def test_the_target_refuses_the_shared_warehouse_and_bad_ids(warehouse: str) -> None:
    with pytest.raises(ConfigError, match="cannot run on warehouse"):
        sb.StageBTarget(HOST, warehouse)


@pytest.mark.parametrize("host", ["", "https://x.net", "x.net/path"])
def test_the_target_refuses_a_host_that_is_not_bare(host: str) -> None:
    with pytest.raises(ConfigError, match="bare host"):
        sb.StageBTarget(host, BENCH)


# Step a.


def test_reuse_reads_explicit_columns_in_contract_order(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(ledger, _reuse_results())
    result = sb.run_reuse(rig.ports, slice_)
    assert result.reusable
    assert [t.fq_name for t in result.tables] == list(SLICE_TABLES)
    assert rig.cursor.executed[0] == (
        "SELECT `wk_end_dt`, `prscrbr_me`, `trx_qty` "
        "FROM `pharma_demo`.`raw_3p`.`rxt_wkly`"
    )
    assert all("*" not in s for s in rig.cursor.executed)
    assert len(rig.cursor.executed) == 4


def test_reuse_reserves_stops_then_settles_at_the_bound(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(ledger, _reuse_results())
    result = sb.run_reuse(rig.ports, slice_)
    assert rig.warehouses.stopped == [BENCH]
    assert rig.cursor.closed and rig.conn.closed
    spend = result.spend
    assert spend.reserved_micros == spend.settled_micros == sb.REUSE_BOUND_MICROS
    assert spend.settled_as == "bound, not metered"
    assert spend.window.seconds == 90
    assert not _open_reservations(ledger)
    assert spend.operation.startswith("stage-b-azure-reuse-")


def test_reuse_log_holds_no_row_values(slice_: VerifiedSlice, ledger: Ledger) -> None:
    rig = _rig(ledger, _reuse_results())
    sb.run_reuse(rig.ports, slice_)
    text = "\n".join(rig.lines)
    for value in ("Alpha", "Retail", "m1", "2025-01"):
        assert value not in text
    assert text.count(" match") == 4


def test_reuse_row_order_does_not_matter(slice_: VerifiedSlice, ledger: Ledger) -> None:
    rig = _rig(ledger, _reuse_results(lambda _, r: Result(r.names, r.rows[::-1])))
    assert sb.run_reuse(rig.ports, slice_).reusable


def test_a_changed_value_is_a_hash_mismatch(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    def edit(table: str, r: Result) -> Result:
        if table != SLICE_TABLES[3]:
            return r
        return Result(r.names, [("R", "Retail"), ("M", "Mail"), ("L", "Ltc")])

    rig = _rig(ledger, _reuse_results(edit))
    result = sb.run_reuse(rig.ports, slice_)
    chnl = result.tables[3]
    assert (chnl.columns_match, chnl.count_match, chnl.hash_match) == (
        True,
        True,
        False,
    )
    assert not result.reusable
    assert "reuse pharma_demo.ref.chnl mismatch" in rig.lines


def test_a_missing_row_is_a_count_mismatch(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(
        ledger,
        _reuse_results(
            lambda t, r: Result(r.names, r.rows[:-1]) if t == SLICE_TABLES[0] else r
        ),
    )
    first = sb.run_reuse(rig.ports, slice_).tables[0]
    assert not first.count_match and not first.hash_match


def test_a_renamed_column_is_a_column_mismatch(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(
        ledger,
        _reuse_results(
            lambda t, r: (
                Result(("cd", "chnl_nm"), r.rows) if t == SLICE_TABLES[3] else r
            )
        ),
    )
    assert not sb.run_reuse(rig.ports, slice_).tables[3].columns_match


def test_a_value_the_contract_type_cannot_hold_is_a_mismatch(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    def edit(table: str, r: Result) -> Result:
        if table != SLICE_TABLES[1]:
            return r
        return Result(r.names, [("n1", "2024-01-01"), ("n2", date(2024, 6, 1))])

    rig = _rig(ledger, _reuse_results(edit))
    result = sb.run_reuse(rig.ports, slice_)
    assert not result.tables[1].hash_match
    assert result.spend.settled_micros == sb.REUSE_BOUND_MICROS


def test_connector_date_and_decimal_hash_like_the_parquet_file(tmp_path: Path) -> None:
    """The connector returns date and Decimal; parquet holds date32 and decimal128."""
    columns = (("d", "DATE"), ("amt", "DECIMAL(18,2)"), ("n", "INT"))
    table = SliceTable(
        fq_name="pharma_demo.ref.x",
        snowflake_name="X",
        path="x.parquet",
        row_count=2,
        content_hash="unused",
        columns=tuple(SliceColumn(name=n, type=t) for n, t in columns),
    )
    pq.write_table(
        pa.table(
            {
                "d": pa.array([date(2025, 1, 3), date(2025, 1, 10)], pa.date32()),
                "amt": pa.array(
                    [Decimal("1.50"), Decimal("20.00")], pa.decimal128(18, 2)
                ),
                "n": pa.array([1, 2], pa.int32()),
            }
        ),
        tmp_path / "x.parquet",
    )
    statement = sb.reuse_statement(table)
    connector_rows: list[tuple[object, ...]] = [
        (date(2025, 1, 10), Decimal("20.00"), 2),
        (date(2025, 1, 3), Decimal("1.50"), 1),
    ]
    cursor = FakeCursor({statement: Result(("d", "amt", "n"), connector_rows)})
    check = sb.check_table(cursor, table, tmp_path / "x.parquet")
    assert check.ok


def test_reuse_refuses_past_the_round_cap_before_any_reservation(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    _spent(ledger, Service.DATABRICKS_SQL, sb.ROUND_CAP_MICROS - sb.REUSE_BOUND_MICROS)
    _spent(ledger, Service.GATEWAY, 1)
    rig = _rig(ledger, _reuse_results())
    with pytest.raises(BudgetStopError, match=r"past \$25.00"):
        sb.run_reuse(rig.ports, slice_)
    assert rig.connects == []
    assert rig.warehouses.stopped == []
    assert not _open_reservations(ledger)


def test_reuse_at_exactly_the_cap_runs(slice_: VerifiedSlice, ledger: Ledger) -> None:
    _spent(ledger, Service.GATEWAY, sb.ROUND_CAP_MICROS - sb.REUSE_BOUND_MICROS)
    _spent(ledger, Service.SNOWFLAKE_SQL, 9_000_000)
    rig = _rig(ledger, _reuse_results())
    assert sb.run_reuse(rig.ports, slice_).reusable


def test_an_open_snowflake_charge_gets_the_other_leg_stop(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    budget.reserve(ledger, "snowflake-leg", Service.SNOWFLAKE_SQL, 500_000)
    rig = _rig(
        ledger, _reuse_results(), open_services=frozenset({Service.SNOWFLAKE_SQL})
    )
    with pytest.raises(BudgetStopError) as caught:
        sb.run_reuse(rig.ports, slice_)
    message = str(caught.value)
    assert message == sb.OTHER_LEG_OPEN
    assert "another leg holds an open charge on the round ledger" in message
    assert "not a ledger fault" in message
    assert rig.connects == []
    budget.settle(ledger, "snowflake-leg", 500_000)
    assert sb.run_reuse(_rig(ledger, _reuse_results()).ports, slice_).reusable


def test_a_failed_statement_stops_the_warehouse_and_leaves_the_step_unsettled(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    results = _reuse_results()
    second = list(results)[1]
    results[second] = InfraError("lost reply")
    rig = _rig(ledger, results)
    with pytest.raises(InfraError, match="lost reply"):
        sb.run_reuse(rig.ports, slice_)
    assert rig.warehouses.stopped == [BENCH]
    assert rig.conn.closed
    assert _open_reservations(ledger)
    assert any("reservation unsettled" in line for line in rig.lines)


def test_a_failed_early_stop_still_raises_the_first_error(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    results = _reuse_results()
    results[next(iter(results))] = InfraError("lost reply")
    rig = _rig(ledger, results, stop_error=InfraError("stop failed"))
    with pytest.raises(InfraError, match="lost reply"):
        sb.run_reuse(rig.ports, slice_)
    assert _open_reservations(ledger)


def test_an_unconfirmed_stop_leaves_the_step_unsettled(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(ledger, _reuse_results(), stop_error=InfraError("not confirmed"))
    with pytest.raises(InfraError, match="not confirmed"):
        sb.run_reuse(rig.ports, slice_)
    assert _open_reservations(ledger)


def test_an_unsettled_step_blocks_the_next_one(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(ledger, _reuse_results(), stop_error=InfraError("not confirmed"))
    with pytest.raises(InfraError):
        sb.run_reuse(rig.ports, slice_)
    again = _rig(ledger, _reuse_results())
    with pytest.raises(BudgetStopError, match="unsettled"):
        sb.run_reuse(again.ports, slice_)
    assert again.connects == []


def test_reuse_refuses_a_slice_that_is_not_the_four_tables(
    tmp_path: Path, ledger: Ledger
) -> None:
    root = tmp_path / "s"
    root.mkdir()
    full = _write_slice(root)
    short = VerifiedSlice(
        root, full.manifest.model_copy(update={"tables": full.manifest.tables[:3]})
    )
    rig = _rig(ledger, _reuse_results())
    with pytest.raises(sb.StageBError, match="four Q1 tables"):
        sb.run_reuse(rig.ports, short)
    assert rig.connects == []


@pytest.mark.parametrize("name", ["Upper", "a-b", "a`b", ""])
def test_a_name_that_is_not_a_plain_identifier_is_refused(name: str) -> None:
    with pytest.raises(ConfigError):
        sb.count_statement(f"pharma_demo.ref.{name}")


def test_a_table_outside_pharma_demo_is_refused() -> None:
    with pytest.raises(ConfigError, match="not a pharma_demo table"):
        sb.count_statement("other.ref.chnl")


# Step b.


@dataclass
class FakeAdmin:
    existing: list[sb.Principal] = field(default_factory=list)
    extra_privilege: tuple[str, str] | None = None
    warehouse_levels_: frozenset[str] = frozenset({"CAN_USE"})
    calls: list[tuple[object, ...]] = field(default_factory=list)
    granted: dict[tuple[str, str], set[str]] = field(default_factory=dict)

    def principals_named(self, name: str) -> list[sb.Principal]:
        self.calls.append(("list", name))
        return self.existing

    def create_principal(self, name: str) -> sb.Principal:
        self.calls.append(("create", name))
        return sb.Principal("123", APP_ID)

    def create_secret(self, principal: sb.Principal, lifetime_s: int) -> sb.Secret:
        self.calls.append(("secret", principal.scim_id, lifetime_s))
        return sb.Secret("s3cr3t-value", "2027-01-31T00:00:00Z")

    def grant(
        self, securable: str, full_name: str, application_id: str, privilege: str
    ) -> None:
        self.calls.append(("grant", securable, full_name, application_id, privilege))
        self.granted.setdefault((securable, full_name), set()).add(privilege)

    def direct_privileges(
        self, securable: str, full_name: str, application_id: str
    ) -> frozenset[str]:
        held = set(self.granted.get((securable, full_name), set()))
        if self.extra_privilege and self.extra_privilege[0] == full_name:
            held.add(self.extra_privilege[1])
        return frozenset(held)

    def grant_warehouse_use(self, warehouse_id: str, application_id: str) -> None:
        self.calls.append(("warehouse", warehouse_id, application_id))

    def warehouse_levels(
        self, warehouse_id: str, application_id: str
    ) -> frozenset[str]:
        return self.warehouse_levels_


def _reader(
    slice_: VerifiedSlice, admin: FakeAdmin, secret_file: Path, repo: Path
) -> tuple[sb.ReaderResult, list[str]]:
    lines: list[str] = []
    result = sb.run_reader(
        target=sb.StageBTarget(HOST, BENCH),
        slice_=slice_,
        admin=admin,
        secret_file=secret_file,
        secret_lifetime_s=86_400,
        repo_root=repo,
        log=lines.append,
    )
    return result, lines


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


def test_the_reader_gets_exactly_the_approved_grants(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    admin = FakeAdmin()
    result, _ = _reader(slice_, admin, tmp_path / "reader.env", repo)
    grants = [c[1:] for c in admin.calls if c[0] == "grant"]
    assert grants == [
        ("catalog", "pharma_demo", APP_ID, "USE_CATALOG"),
        ("schema", "pharma_demo.raw_3p", APP_ID, "USE_SCHEMA"),
        ("schema", "pharma_demo.biz", APP_ID, "USE_SCHEMA"),
        ("schema", "pharma_demo.core", APP_ID, "USE_SCHEMA"),
        ("schema", "pharma_demo.ref", APP_ID, "USE_SCHEMA"),
        *(("table", t, APP_ID, "SELECT") for t in SLICE_TABLES),
    ]
    assert ("warehouse", BENCH, APP_ID) in admin.calls
    assert result.exact
    assert result.application_id == APP_ID


def test_the_reader_is_created_after_the_name_check(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    admin = FakeAdmin()
    _reader(slice_, admin, tmp_path / "reader.env", repo)
    kinds = [c[0] for c in admin.calls]
    assert kinds[:3] == ["list", "create", "secret"]
    assert admin.calls[0] == ("list", "pharma-sp-q1-market-access")
    assert admin.calls[2] == ("secret", "123", 86_400)


def test_the_secret_goes_to_a_new_private_file_and_never_to_the_log(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    path = tmp_path / "reader.env"
    _, lines = _reader(slice_, FakeAdmin(), path, repo)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_env_file(path) == {
        sb.CLIENT_ID_KEY: APP_ID,
        sb.CLIENT_SECRET_KEY: "s3cr3t-value",
        sb.SECRET_EXPIRES_KEY: "2027-01-31T00:00:00Z",
    }
    assert all("s3cr3t" not in line for line in lines)
    assert sb.reader_application_id(path).hex == APP_ID.replace("-", "")


def test_an_existing_reader_name_stops_before_anything_is_made(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    admin = FakeAdmin(existing=[sb.Principal("9", "x")])
    path = tmp_path / "reader.env"
    with pytest.raises(sb.StageBError, match="already named"):
        _reader(slice_, admin, path, repo)
    assert [c[0] for c in admin.calls] == ["list"]
    assert not path.exists()


def test_a_secret_file_inside_the_repository_is_refused_before_any_call(
    slice_: VerifiedSlice, repo: Path
) -> None:
    admin = FakeAdmin()
    with pytest.raises(ConfigError, match="inside the repository"):
        _reader(slice_, admin, repo / "reader.env", repo)
    assert admin.calls == []


def test_an_existing_secret_file_is_never_overwritten(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    path = tmp_path / "reader.env"
    path.write_text("KEEP=1\n")
    admin = FakeAdmin()
    with pytest.raises(ConfigError, match="already exists"):
        _reader(slice_, admin, path, repo)
    assert admin.calls == []
    assert path.read_text() == "KEEP=1\n"


def test_a_relative_secret_path_is_refused(slice_: VerifiedSlice, repo: Path) -> None:
    with pytest.raises(ConfigError, match="not an absolute path"):
        _reader(slice_, FakeAdmin(), Path("reader.env"), repo)


def test_an_extra_privilege_on_read_back_is_not_exact(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    admin = FakeAdmin(extra_privilege=("pharma_demo.core", "CREATE_TABLE"))
    result, lines = _reader(slice_, admin, tmp_path / "reader.env", repo)
    assert not result.exact
    assert [g.full_name for g in result.grants if not g.exact] == ["pharma_demo.core"]
    assert lines[-1] == "reader grants NOT exact"


def test_an_extra_warehouse_level_is_not_exact(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    admin = FakeAdmin(warehouse_levels_=frozenset({"CAN_USE", "CAN_MANAGE"}))
    result, _ = _reader(slice_, admin, tmp_path / "reader.env", repo)
    assert not result.warehouse_use_exact and not result.exact


# Step c.


class RefusedError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _access_results(
    *,
    counts: Sequence[int] | None = None,
    refused: Sequence[Result | Exception] | None = None,
) -> dict[str, Result | Exception]:
    counts = counts or [len(ROWS[t]) for t in SLICE_TABLES]
    out: dict[str, Result | Exception] = {
        sb.count_statement(t): Result(("count(1)",), [(n,)])
        for t, n in zip(SLICE_TABLES, counts, strict=True)
    }
    refused = refused or [
        RefusedError("[INSUFFICIENT_PERMISSIONS] Insufficient privileges: SELECT"),
        RefusedError("[INSUFFICIENT_PERMISSIONS] Insufficient privileges: USE SCHEMA"),
    ]
    for fq_name, outcome in zip(sb.REFUSED_TABLES, refused, strict=True):
        out[sb.probe_statement(fq_name)] = outcome
    return out


def test_access_passes_four_reads_and_two_refusals(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(ledger, _access_results())
    result = sb.run_access(rig.ports, slice_, (RefusedError,))
    assert result.isolated
    assert [(c.fq_name, c.expected, c.outcome) for c in result.checks] == [
        *((t, "allowed", "allowed") for t in SLICE_TABLES),
        ("pharma_demo.core.account", "refused", "refused"),
        ("pharma_demo.mart.pyr_shr_wk", "refused", "refused"),
    ]
    assert rig.cursor.executed[4] == (
        "SELECT 1 FROM `pharma_demo`.`core`.`account` LIMIT 1"
    )
    assert result.spend.settled_micros == sb.ACCESS_BOUND_MICROS
    assert rig.warehouses.stopped == [BENCH]
    assert not _open_reservations(ledger)


def test_a_read_that_should_be_refused_but_runs_fails_isolation(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(
        ledger,
        _access_results(
            refused=[Result(("1",), [(1,)]), RefusedError("[PERMISSION_DENIED] no")]
        ),
    )
    result = sb.run_access(rig.ports, slice_, (RefusedError,))
    assert not result.isolated
    assert result.checks[4].outcome == "allowed"
    assert result.checks[5].outcome == "refused"


def test_a_count_mismatch_fails_isolation(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    rig = _rig(ledger, _access_results(counts=[3, 2, 2, 4]))
    result = sb.run_access(rig.ports, slice_, (RefusedError,))
    assert not result.isolated
    assert result.checks[3].count_match is False


@pytest.mark.parametrize(
    "message",
    ["[TABLE_OR_VIEW_NOT_FOUND] gone", "[PARSE_SYNTAX_ERROR] x", "no class here"],
)
def test_a_refusal_that_is_not_a_permission_error_stops_the_step(
    slice_: VerifiedSlice, ledger: Ledger, message: str
) -> None:
    rig = _rig(
        ledger, _access_results(refused=[RefusedError(message), RefusedError(message)])
    )
    with pytest.raises(sb.StageBError, match="not a permission error"):
        sb.run_access(rig.ports, slice_, (RefusedError,))
    assert rig.warehouses.stopped == [BENCH]
    assert _open_reservations(ledger)


def test_a_count_that_is_not_one_number_stops_the_step(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    results = _access_results()
    results[sb.count_statement(SLICE_TABLES[0])] = Result(("c",), [("3",)])
    rig = _rig(ledger, results)
    with pytest.raises(InfraError, match="no single number"):
        sb.run_access(rig.ports, slice_, (RefusedError,))
    assert _open_reservations(ledger)


def test_access_refuses_past_the_round_cap(
    slice_: VerifiedSlice, ledger: Ledger
) -> None:
    _spent(ledger, Service.DATABRICKS_SQL, sb.ROUND_CAP_MICROS)
    rig = _rig(ledger, _access_results())
    with pytest.raises(BudgetStopError):
        sb.run_access(rig.ports, slice_, (RefusedError,))
    assert rig.connects == []


@pytest.mark.parametrize(
    ("message", "name"),
    [
        ("[INSUFFICIENT_PERMISSIONS] x", "INSUFFICIENT_PERMISSIONS"),
        ("  [PERMISSION_DENIED] y", "PERMISSION_DENIED"),
        ("[OPEN no close", None),
        ("plain", None),
    ],
)
def test_refusal_class_reads_only_the_leading_bracket(
    message: str, name: str | None
) -> None:
    assert sb.refusal_class(RefusedError(message)) == name


# Live adapters, against fake SDK objects.


def test_sdk_warehouses_waits_for_stopped() -> None:
    waits: list[timedelta] = []

    def result(timeout: timedelta) -> SimpleNamespace:
        waits.append(timeout)
        return SimpleNamespace(state=State.STOPPED)

    stopped: list[str] = []

    def stop(warehouse_id: str) -> SimpleNamespace:
        stopped.append(warehouse_id)
        return SimpleNamespace(result=result)

    client = SimpleNamespace(warehouses=SimpleNamespace(stop=stop))
    sb.SdkWarehouses(client).stop(BENCH)  # type: ignore[arg-type]
    assert stopped == [BENCH]
    assert waits == [sb.STOP_TIMEOUT]


@pytest.mark.parametrize("outcome", [State.RUNNING, TimeoutError("waited")])
def test_sdk_warehouses_raises_when_the_stop_is_not_confirmed(
    outcome: State | Exception,
) -> None:
    def result(timeout: timedelta) -> SimpleNamespace:
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(state=outcome)

    client = SimpleNamespace(
        warehouses=SimpleNamespace(stop=lambda _: SimpleNamespace(result=result))
    )
    with pytest.raises(InfraError):
        sb.SdkWarehouses(client).stop(BENCH)  # type: ignore[arg-type]


def test_sdk_adapters_never_touch_the_shared_warehouse() -> None:
    client = SimpleNamespace()
    with pytest.raises(ConfigError):
        sb.SdkWarehouses(client).stop("1ad956697a680c71")  # type: ignore[arg-type]
    with pytest.raises(ConfigError):
        sb.SdkReaderAdmin(client).grant_warehouse_use(  # type: ignore[arg-type]
            "1ad956697a680c71", APP_ID
        )


def test_sdk_reader_admin_sends_add_only_changes_and_reads_one_principal() -> None:
    updates: list[tuple[str, str, list[PermissionsChange]]] = []
    acl: list[tuple[str, list[WarehouseAccessControlRequest]]] = []

    def update(
        securable: str, full_name: str, *, changes: list[PermissionsChange]
    ) -> None:
        updates.append((securable, full_name, changes))

    def get(securable: str, full_name: str, *, principal: str) -> SimpleNamespace:
        def assignment(who: str, *names: str) -> SimpleNamespace:
            return SimpleNamespace(
                principal=who,
                privileges=[SimpleNamespace(value=n) for n in names],
            )

        return SimpleNamespace(
            privilege_assignments=[
                assignment(principal, "SELECT"),
                assignment("someone-else", "MODIFY"),
            ]
        )

    def update_permissions(
        warehouse_id: str, *, access_control_list: list[WarehouseAccessControlRequest]
    ) -> None:
        acl.append((warehouse_id, access_control_list))

    def get_permissions(warehouse_id: str) -> SimpleNamespace:
        def entry(who: str, level: str) -> SimpleNamespace:
            return SimpleNamespace(
                service_principal_name=who,
                all_permissions=[
                    SimpleNamespace(permission_level=SimpleNamespace(value=level))
                ],
            )

        return SimpleNamespace(
            access_control_list=[entry(APP_ID, "CAN_USE"), entry("other", "CAN_MANAGE")]
        )

    client = SimpleNamespace(
        grants=SimpleNamespace(update=update, get=get),
        warehouses=SimpleNamespace(
            update_permissions=update_permissions, get_permissions=get_permissions
        ),
    )
    admin = sb.SdkReaderAdmin(client)  # type: ignore[arg-type]
    admin.grant("table", SLICE_TABLES[3], APP_ID, "SELECT")
    [(securable, full_name, changes)] = updates
    assert (securable, full_name) == ("table", SLICE_TABLES[3])
    [change] = changes
    assert change.principal == APP_ID
    assert [p.value for p in change.add or []] == ["SELECT"]
    assert change.remove is None
    assert admin.direct_privileges("table", SLICE_TABLES[3], APP_ID) == {"SELECT"}
    admin.grant_warehouse_use(BENCH, APP_ID)
    [(warehouse_id, [request])] = acl
    assert warehouse_id == BENCH
    assert request.service_principal_name == APP_ID
    assert request.permission_level is WarehousePermissionLevel.CAN_USE
    assert admin.warehouse_levels(BENCH, APP_ID) == {"CAN_USE"}


def test_sdk_reader_admin_refuses_a_principal_with_no_application_id() -> None:
    client = SimpleNamespace(
        service_principals=SimpleNamespace(
            create=lambda **_: SimpleNamespace(id="1", application_id=None)
        )
    )
    with pytest.raises(InfraError, match="no id or application id"):
        sb.SdkReaderAdmin(client).create_principal("x")  # type: ignore[arg-type]


def test_sdk_reader_admin_passes_the_lifetime_in_seconds() -> None:
    seen: list[tuple[object, ...]] = []

    def create(scim_id: str, *, lifetime: str) -> SimpleNamespace:
        seen.append((scim_id, lifetime))
        return SimpleNamespace(
            secret="v",  # noqa: S106 a fake secret
            expire_time="2027-01-01T00:00:00Z",
        )

    client = SimpleNamespace(
        service_principal_secrets_proxy=SimpleNamespace(create=create)
    )
    secret = sb.SdkReaderAdmin(client).create_secret(  # type: ignore[arg-type]
        sb.Principal("7", APP_ID), 3600
    )
    assert seen == [("7", "3600s")]
    assert secret.expires == "2027-01-01T00:00:00Z"


def _profile_file(tmp_path: Path, host: str) -> Path:
    path = tmp_path / "databrickscfg"
    path.write_text(f"[op]\nhost = {host}\nauth_type = databricks-cli\n")
    return path


def test_operator_config_refuses_another_workspace(tmp_path: Path) -> None:
    path = _profile_file(tmp_path, "https://adb-9.9.azuredatabricks.net")
    with pytest.raises(ConfigError, match="another workspace"):
        sb.operator_config(sb.StageBTarget(HOST, BENCH), "op", path)


def test_operator_config_refuses_a_missing_profile(tmp_path: Path) -> None:
    path = _profile_file(tmp_path, f"https://{HOST}")
    with pytest.raises(ConfigError, match="Databricks profile nope"):
        sb.operator_config(sb.StageBTarget(HOST, BENCH), "nope", path)


def test_reader_application_id_must_be_a_uuid(tmp_path: Path) -> None:
    path = tmp_path / "reader.env"
    path.write_text(f'{sb.CLIENT_ID_KEY}="not-a-uuid"\n')
    with pytest.raises(ConfigError, match="not a UUID"):
        sb.reader_application_id(path)


def test_the_reader_client_id_stays_out_of_the_log(
    slice_: VerifiedSlice, tmp_path: Path, repo: Path
) -> None:
    _, lines = _reader(slice_, FakeAdmin(), tmp_path / "reader.env", repo)
    assert all(APP_ID not in line for line in lines)
