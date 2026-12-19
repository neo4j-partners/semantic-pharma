"""Stage B on Snowflake: run one step, a, b or c, once, with no retries.

snow runs this only after arq releases the step. Each run writes one JSON
report and appends one line to the log. Neither holds a credential, a key body,
the account locator or driver error text.

    timeout 1500 uv run python scripts/live/stage_b_snowflake.py --step a \
        --connection NAME --ledger PATH --ledger-id UUID --slice DIR \
        --out REPORT.json --log STEP.log < /dev/null

--connection names a connections.toml entry for the operator's sign-in. The
script sets the role and warehouse on every connect. Step c signs the reader
in to the same account with the reader's private key, --reader-key.

Exit codes:
    0  pass: every check held, settled at the bound.
    1  fail: the step ran and a check failed, settled at the bound.
    2  fault: an unexpected driver error, an unconfirmed suspend or a window
       past its price. A reservation is left open on purpose for reconciliation.
    3  stop: refused before any reserve or statement, a bad flag included.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn
from uuid import UUID

import guard  # type: ignore[import-not-found]
import snowflake.connector
from snowflake.connector import SnowflakeConnection

from pharma_eval.budget import Ledger
from pharma_eval.q1_slice import SliceError, verify
from pharma_eval.warehouse import stage_b_snowflake as stage_b
from pharma_eval.warehouse.sql import (
    _stop_on_renewal,
)

ROOT = Path(__file__).resolve().parents[2]
EXIT_STOP = stage_b.EXIT_CODES["stop"]
EXIT_FAULT = stage_b.EXIT_CODES["fault"]
SESSION = {"STATEMENT_TIMEOUT_IN_SECONDS": stage_b.STATEMENT_TIMEOUT_S}
"""Also bounds the two role-pin statements, which send no timeout of their own."""

Opener = Callable[..., SnowflakeConnection]


class _Parser(argparse.ArgumentParser):
    """A usage error sends nothing, so it exits 3, never argparse's 2 (fault)."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_STOP, f"{self.prog}: error: {message}\n")


def parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = _Parser(description=__doc__.splitlines()[0])
    parser.add_argument("--step", choices=("a", "b", "c"), required=True)
    parser.add_argument("--connection", required=True)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--ledger-id", type=UUID)
    parser.add_argument("--slice", type=Path)
    parser.add_argument(
        "--grant-role",
        choices=(*stage_b.GRANT_ROLES, stage_b.FALLBACK_GRANT_ROLE),
    )
    parser.add_argument("--public-key", type=Path)
    parser.add_argument("--reader-key", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    return parser.parse_args(argv)


def _needs(args: argparse.Namespace) -> list[str]:
    wanted = {
        "a": ("ledger", "ledger_id", "slice"),
        "b": ("grant_role", "public_key"),
        "c": ("ledger", "ledger_id", "slice", "reader_key"),
    }[args.step]
    return [f"--{name.replace('_', '-')}" for name in wanted if not getattr(args, name)]


def operator_opener(
    connection: str, open_: Opener
) -> Callable[[str, str | None], stage_b.SfConnection]:
    """connect(role, warehouse) for the operator's connections.toml entry."""

    def connect(role: str, warehouse: str | None) -> stage_b.SfConnection:
        conn = open_(
            connection_name=connection,
            role=role,
            warehouse=warehouse,
            login_timeout=stage_b.LOGIN_TIMEOUT_S,
            session_parameters=SESSION,
            client_session_keep_alive=False,
        )
        _stop_on_renewal(conn)
        return conn

    return connect


def reader_opener(
    connection: str, key: Path, open_: Opener
) -> Callable[[], stage_b.SfConnection]:
    """The reader's key-pair sign-in to the operator's account."""

    def connect() -> stage_b.SfConnection:
        conn = open_(
            connection_name=connection,
            user=stage_b.READER_USER,
            authenticator="SNOWFLAKE_JWT",
            private_key_file=str(key),
            role=stage_b.READER_ROLE,
            warehouse=stage_b.WAREHOUSE,
            login_timeout=stage_b.LOGIN_TIMEOUT_S,
            session_parameters=SESSION,
            client_session_keep_alive=False,
        )
        _stop_on_renewal(conn)
        return conn

    return connect


def real_clock() -> stage_b.Clock:
    return stage_b.Clock(lambda: datetime.now(UTC), time.monotonic, time.sleep)


def run(
    args: argparse.Namespace, open_: Opener, clock: stage_b.Clock
) -> stage_b.StepReport:
    """One step. Anything refused before a reserve is a stop report."""
    report = stage_b.StepReport(args.step)
    if missing := _needs(args):
        report.reason = f"nothing sent: step {args.step} needs {', '.join(missing)}"
        return report
    if found := guard.failures():
        report.reason = f"nothing sent: {'; '.join(found)}"
        return report
    connect = operator_opener(args.connection, open_)
    try:
        if args.step == "b":
            key = stage_b.PublicKey.read(args.public_key)
            return stage_b.run_step_b(
                connect=connect, grant_role=args.grant_role, public_key=key
            )
        frozen = verify(args.slice)
        ledger = Ledger(args.ledger.absolute(), args.ledger_id)
        if args.step == "a":
            return stage_b.run_step_a(
                ledger=ledger, frozen=frozen, connect=connect, clock=clock
            )
        stage_b.check_private_key(args.reader_key, ROOT)
        reader = reader_opener(args.connection, args.reader_key, open_)
        return stage_b.run_step_c(
            ledger=ledger,
            frozen=frozen,
            connect=connect,
            connect_reader=reader,
            clock=clock,
        )
    except (stage_b.StageBStop, SliceError, OSError) as error:
        report.reason = f"nothing sent: {error}"
        return report


def log_line(report: stage_b.StepReport, out: Path) -> str:
    """One line per step: verdict, money, window and who ran each session."""
    window = report.window
    measured = (
        "none"
        if window is None
        else f"{window.seconds:.0f}/{window.priced_seconds}s "
        f"suspend_confirmed={window.suspend_confirmed}"
    )
    identities = ",".join(f"{i.label}={i.user}/{i.role}" for i in report.identities)
    return (
        f"{datetime.now(UTC).isoformat()} stage-b snowflake step={report.step} "
        f"verdict={report.verdict} exit={report.exit_code} "
        f"reserved={report.reserved_micros} settled={report.settled_micros} "
        f"label={report.settle_label} window={measured} "
        f"identities={identities or 'none'} statements={len(report.statements)} "
        f"report={out}"
    )


def _append(log: Path, line: str) -> None:
    with log.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def main(
    argv: Sequence[str] | None = None,
    *,
    open_: Opener = snowflake.connector.connect,
    clock: stage_b.Clock | None = None,
) -> int:
    args = parse(argv)
    if args.out.exists():
        _append(args.log, f"stage-b snowflake step={args.step} stop: {args.out} exists")
        return EXIT_STOP
    try:
        report = run(args, open_, clock or real_clock())
    except Exception as error:  # noqa: BLE001 - any surprise is a fault, exit 2
        _append(
            args.log,
            f"{datetime.now(UTC).isoformat()} stage-b snowflake step={args.step} "
            f"verdict=fault exit={EXIT_FAULT} unexpected {type(error).__name__}. "
            "Any reservation this step made is left open on purpose for "
            "reconciliation.",
        )
        return EXIT_FAULT
    args.out.write_text(
        json.dumps(dataclasses.asdict(report), indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    line = log_line(report, args.out)
    _append(args.log, line)
    print(line)
    if report.reason:
        print(report.reason)
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
