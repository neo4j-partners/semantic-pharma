"""Cumulative spend limits for the approved, serial replacement pilot.

Persist the ledger identity with trusted project metadata outside the database.
All sections, retries and platforms must share that identity. Amounts are integer
millionths of a US dollar, rounded up by the caller. Reserve a verified upper
bound before each dispatch, then settle only on authoritative billing evidence.
An interrupted or uncertain operation stays open and blocks further dispatch.

Keep the adjacent .witness file on durable local storage. It detects rollback
of either file in isolation. A coordinated rollback or rewrite of both files
requires independent authoritative billing evidence to detect. Never regenerate
the witness from a suspect database. Reconcile before authorizing any restart.
"""

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

CAP_MICROS = 50_000_000


class BudgetStopError(Exception):
    """No paid operation can be dispatched while this condition holds."""


class Service(StrEnum):
    GATEWAY = "gateway"
    DATABRICKS_SQL = "databricks_sql"
    SNOWFLAKE_SQL = "snowflake_sql"


@dataclass(frozen=True)
class Ledger:
    path: Path
    ledger_id: UUID

    @property
    def _witness(self) -> Path:
        return self.path.with_name(self.path.name + ".witness")


def _digest(db: sqlite3.Connection, ledger: Ledger) -> bytes:
    """Each successful operation adds a row or replaces a single NULL amount."""
    state = hashlib.sha256(ledger.ledger_id.bytes)
    for row in db.execute(
        "SELECT operation, service, ceiling, actual FROM charges ORDER BY operation"
    ):
        state.update(json.dumps(row, separators=(",", ":")).encode())
    return state.digest()


def _publish(path: Path, digest: bytes) -> None:
    """Durably replace the witness while SQLite still holds the writer lock."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            stream.write(digest)
            stream.flush()
            os.fsync(stream.fileno())
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


@contextmanager
def _transaction(ledger: Ledger) -> Iterator[sqlite3.Connection]:
    """Lock before checking headroom, and never recreate a missing ledger."""
    uri = ledger.path.absolute().as_uri() + "?mode=rw"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db
            # An interruption before the SQLite commit leaves mismatched files.
            # The next writer must stop even if the prior charge was still open.
            _publish(ledger._witness, _digest(db, ledger))
    except OSError as error:
        raise BudgetStopError("cannot verify or update the ledger witness") from error
    except sqlite3.Error as error:
        raise BudgetStopError("cannot verify or update the project ledger") from error


def initialize(path: Path) -> Ledger:
    """Create once at project approval. Save the returned handle for all restarts."""
    ledger = Ledger(path.absolute(), uuid4())
    if ledger._witness.exists(follow_symlinks=False):
        raise FileExistsError(ledger._witness)
    ledger.path.touch(mode=0o600, exist_ok=False)
    with _transaction(ledger) as db:
        db.execute("CREATE TABLE project (id TEXT PRIMARY KEY) STRICT")
        db.execute("INSERT INTO project VALUES (?)", (str(ledger.ledger_id),))
        db.execute("""
            CREATE TABLE charges (
                operation TEXT PRIMARY KEY,
                service TEXT NOT NULL
                    CHECK(service IN ('gateway', 'databricks_sql', 'snowflake_sql')),
                ceiling INTEGER NOT NULL CHECK(ceiling > 0),
                actual INTEGER CHECK(actual >= 0)
            ) STRICT
        """)
    return ledger


def _verify(db: sqlite3.Connection, ledger: Ledger, operation: str) -> None:
    if db.execute("SELECT id FROM project").fetchall() != [(str(ledger.ledger_id),)]:
        raise BudgetStopError("ledger identity differs from the approved project")
    if ledger._witness.read_bytes() != _digest(db, ledger):
        raise BudgetStopError("ledger witness mismatch requires reconciliation")
    if not isinstance(operation, str) or not operation.strip():
        raise BudgetStopError("missing operation identifier")
    if db.execute("SELECT 1 FROM charges WHERE actual > ceiling LIMIT 1").fetchone():
        raise BudgetStopError("prior charge exceeded its reserved amount")


def reserve(
    ledger: Ledger, operation: str, service: Service, ceiling_micros: int
) -> None:
    """Commit before sending. Each physical attempt needs a distinct operation ID."""
    if not isinstance(service, Service):
        raise BudgetStopError("unknown service")
    if type(ceiling_micros) is not int or ceiling_micros <= 0:
        raise BudgetStopError("a positive, priced upper bound is required")
    with _transaction(ledger) as db:
        _verify(db, ledger, operation)
        if db.execute("SELECT 1 FROM charges WHERE actual IS NULL LIMIT 1").fetchone():
            raise BudgetStopError("unsettled operation requires reconciliation")
        if db.execute(
            "SELECT 1 FROM charges WHERE operation = ?", (operation,)
        ).fetchone():
            raise BudgetStopError("duplicate operation ID")
        # All Gateway calls belong to Databricks, even when querying Snowflake.
        (spent,) = db.execute(
            """SELECT COALESCE(SUM(actual), 0) FROM charges
               WHERE (service = ?) = ?""",
            (Service.SNOWFLAKE_SQL, service is Service.SNOWFLAKE_SQL),
        ).fetchone()
        if spent + ceiling_micros > CAP_MICROS:
            raise BudgetStopError("operation would exceed the cumulative platform cap")
        db.execute(
            "INSERT INTO charges (operation, service, ceiling) VALUES (?, ?, ?)",
            (operation, service, ceiling_micros),
        )


@contextmanager
def _read(ledger: Ledger, label: str) -> Iterator[sqlite3.Connection]:
    """A verified read that never writes.

    The writer lock orders the read after any witness publish, and the
    transaction rolls back without touching the database or the witness.
    """
    uri = ledger.path.absolute().as_uri() + "?mode=rw"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                _verify(db, ledger, label)
                yield db
            finally:
                db.rollback()
    except OSError as error:
        raise BudgetStopError("cannot verify the ledger witness") from error
    except sqlite3.Error as error:
        raise BudgetStopError("cannot verify the project ledger") from error


def committed_micros(ledger: Ledger, service: Service) -> int:
    """Settled actuals plus open ceilings in the platform group of service."""
    if not isinstance(service, Service):
        raise BudgetStopError("unknown service")
    with _read(ledger, "committed_micros") as db:
        (committed,) = db.execute(
            """SELECT COALESCE(SUM(COALESCE(actual, ceiling)), 0)
               FROM charges WHERE (service = ?) = ?""",
            (Service.SNOWFLAKE_SQL, service is Service.SNOWFLAKE_SQL),
        ).fetchone()
    return int(committed)


def open_services(ledger: Ledger) -> frozenset[Service]:
    """The services that hold an open charge, one whose actual is still NULL."""
    with _read(ledger, "open_services") as db:
        found = db.execute(
            "SELECT DISTINCT service FROM charges WHERE actual IS NULL"
        ).fetchall()
    try:
        return frozenset(Service(value) for (value,) in found)
    except ValueError as error:
        raise BudgetStopError("the ledger names an unknown service") from error


def settle(ledger: Ledger, operation: str, actual_micros: int) -> None:
    """Record a verified charge exactly once. A higher charge freezes both budgets."""
    if type(actual_micros) is not int or not 0 <= actual_micros < 2**63:
        raise BudgetStopError(
            "a verified nonnegative charge in microdollars is required"
        )
    with _transaction(ledger) as db:
        _verify(db, ledger, operation)
        row = db.execute(
            "SELECT ceiling, actual FROM charges WHERE operation = ?", (operation,)
        ).fetchone()
        if row is None:
            raise BudgetStopError("unknown operation")
        ceiling, actual = row
        if actual is not None:
            raise BudgetStopError("operation already settled")
        db.execute(
            "UPDATE charges SET actual = ? WHERE operation = ?",
            (actual_micros, operation),
        )
    # Commit the overrun before raising so it survives a restart.
    if actual_micros > ceiling:
        raise BudgetStopError("charge exceeded its reserved amount")
