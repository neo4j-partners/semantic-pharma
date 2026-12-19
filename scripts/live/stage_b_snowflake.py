"""Stage B on Snowflake: run one step, a, b, c or h, once, with no retries.

Ryan runs each step only after arq releases it. Each run writes one JSON
report and appends one line to the log. Neither holds a credential, a key body,
the account locator or driver error text.

    timeout 1500 uv run python scripts/live/stage_b_snowflake.py --step a \
        --connection NAME --ledger PATH --ledger-id UUID --slice DIR \
        --out REPORT.json --log STEP.log < /dev/null

--connection names a connections.toml entry for the operator's sign-in. Each
operator session signs in with the step's exact role as role= and names a
warehouse only where the step needs one. Step c signs the reader in through
the one shared Snowflake path with the MARKET_ACCESS principal's env keys
from --principals: PHARMA_SF_MARKET_ACCESS_USER and
PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH, with SNOWFLAKE_ACCOUNT. Every step
needs SNOWFLAKE_WAREHOUSE=PHARMA_BENCH_WH and SNOWFLAKE_DATABASE=PHARMA_BENCH.
Step b picks its grant role itself, by a $0 precheck before any CREATE.

Step h is the Q10 (c) recording read. It signs in as the reader only, so it
takes no --connection, reserves nothing and needs the warehouse suspended
before and after:

    timeout 600 uv run python scripts/live/stage_b_snowflake.py --step h \
        --fixture HIERARCHY.json --out REPORT.json --log STEP.log < /dev/null

--fixture must not exist. It gets the six-column rows, the account written as
<account_locator>, the SHOW DATABASES rows (name, kind and origin, each
provider part written by shape) that link share holders, and the check
verdict beside them, even when the check stops. It is not written when any
field names the session's account. A rerun writes new paths, such as
hierarchy-q10c-2.json and step-h-2.json, and keeps the first pair.

Exit codes:
    0  pass: every check held, settled at the bound.
    1  fail: the step ran and a check failed, settled at the bound.
    2  fault: an unexpected driver error, an unconfirmed suspend, a window
       past its price, compute after step b, refused grants after step b's
       CREATEs or a report that could not be written. A reservation is left
       open on purpose for reconciliation.
    3  stop: refused before any reserve or CREATE, a bad flag included.
       For step h, also a refused read or a check that stops on the rows.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn
from uuid import UUID

import guard  # type: ignore[import-not-found]
import snowflake.connector

from pharma_eval.budget import Ledger
from pharma_eval.q1_slice import SliceError, verify
from pharma_eval.warehouse import stage_b_snowflake as stage_b
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import SnowflakeEndpoint

ROOT = Path(__file__).resolve().parents[2]
PRINCIPALS = ROOT / "eval" / "config" / "principals.yaml"
EXIT_STOP = stage_b.EXIT_CODES["stop"]
EXIT_FAULT = stage_b.EXIT_CODES["fault"]
PLANNED_ENV = {
    "SNOWFLAKE_WAREHOUSE": stage_b.WAREHOUSE,
    "SNOWFLAKE_DATABASE": stage_b.DATABASE,
}

Opener = Callable[..., stage_b.SfConnection]


class _Parser(argparse.ArgumentParser):
    """A usage error sends nothing, so it exits 3, never argparse's 2 (fault)."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_STOP, f"{self.prog}: error: {message}\n")


def parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = _Parser(description=__doc__.splitlines()[0])
    parser.add_argument("--step", choices=("a", "b", "c", "h"), required=True)
    parser.add_argument("--connection")
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--ledger-id", type=UUID)
    parser.add_argument("--slice", type=Path)
    parser.add_argument("--public-key", type=Path)
    parser.add_argument("--principals", type=Path, default=PRINCIPALS)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    return parser.parse_args(argv)


def _needs(args: argparse.Namespace) -> list[str]:
    wanted = {
        "a": ("connection", "ledger", "ledger_id", "slice"),
        "b": ("connection", "public_key"),
        "c": ("connection", "ledger", "ledger_id", "slice"),
        "h": ("fixture",),
    }[args.step]
    return [f"--{name.replace('_', '-')}" for name in wanted if not getattr(args, name)]


def env_problems(env: Mapping[str, str]) -> list[str]:
    """The planned warehouse and database, by env name. No value is echoed
    unless it is a wrong warehouse or database name."""
    return [
        f"{name} must be {want}, not {env.get(name, 'unset')}"
        for name, want in PLANNED_ENV.items()
        if env.get(name) != want
    ]


def reader_opener(principals: Path) -> Callable[[], stage_b.SfConnection]:
    """The reader's sign-in, after every $0 check on its env and key file."""
    endpoint = SnowflakeEndpoint.from_env()
    stage_b.check_endpoint(endpoint)
    credentials = stage_b.reader_credentials(principals)
    sign_in = credentials.sign_in()
    if sign_in.user != stage_b.READER_USER:
        raise stage_b.StageBStop(f"the reader env user is not {stage_b.READER_USER}")
    stage_b.check_private_key(sign_in.private_key_path, ROOT)
    return lambda: stage_b.reader_connect(credentials, endpoint)


def real_clock() -> stage_b.Clock:
    return stage_b.Clock(lambda: datetime.now(UTC), time.monotonic, time.sleep)


def run(
    args: argparse.Namespace, open_: Opener, clock: stage_b.Clock
) -> stage_b.StepReport | stage_b.StepH:
    """One step. Anything refused before a reserve is a stop report."""
    report = stage_b.StepReport(args.step)
    found = (
        [f"step {args.step} needs {', '.join(missing)}"]
        if (missing := _needs(args))
        else [*guard.failures(), *env_problems(os.environ)]
    )
    if found:
        report.reason = f"nothing sent: {'; '.join(found)}"
        return report

    def connect(role: str, warehouse: str | None) -> stage_b.SfConnection:
        return stage_b.operator_connect(args.connection, role, warehouse, open_=open_)

    try:
        if args.step == "h":
            reader = reader_opener(args.principals)
            return stage_b.run_step_h(connect_reader=reader)
        if args.step == "b":
            key = stage_b.PublicKey.read(args.public_key)
            return stage_b.run_step_b(connect=connect, public_key=key)
        frozen = verify(args.slice)
        ledger = Ledger(args.ledger.absolute(), args.ledger_id)
        if args.step == "a":
            return stage_b.run_step_a(
                ledger=ledger, frozen=frozen, connect=connect, clock=clock
            )
        reader = reader_opener(args.principals)
        return stage_b.run_step_c(
            ledger=ledger,
            frozen=frozen,
            connect=connect,
            connect_reader=reader,
            clock=clock,
        )
    except (stage_b.StageBStop, SliceError, ConfigError, OSError) as error:
        report.reason = f"nothing sent: {error}"
        return report


def log_line(report: stage_b.StepReport, out: Path, fixture: Path | None = None) -> str:
    """One line per step: verdict, money, window and who ran each session.
    Step h's line also says where its fixture went, or none."""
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
        f"notes={json.dumps(report.notes)} report={out}"
        + ("" if report.step != "h" else f" fixture={fixture or 'none'}")
    )


def _append(log: Path, line: str) -> None:
    with log.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def unwritable(out: Path, log: Path, fixture: Path | None = None) -> list[str]:
    """Where the report, the log line or step h's fixture could not be
    written, checked before any statement so a step never ends without its
    record."""
    problems = []
    paths = [("--out", out), ("--log", log)]
    if fixture is not None:
        paths.append(("--fixture", fixture))
    for what, path in paths:
        folder = path.parent
        if not folder.is_dir() or not os.access(folder, os.W_OK):
            problems.append(f"{what} folder {folder} is missing or not writable")
        elif path.exists() and not os.access(path, os.W_OK):
            problems.append(f"{what} {path} is not writable")
    return problems


def main(
    argv: Sequence[str] | None = None,
    *,
    open_: Opener = snowflake.connector.connect,
    clock: stage_b.Clock | None = None,
) -> int:
    args = parse(argv)
    if problems := unwritable(args.out, args.log, args.fixture):
        print(f"stop, nothing sent: {'; '.join(problems)}", file=sys.stderr)
        return EXIT_STOP
    for existing in (args.out, args.fixture):
        if existing is not None and existing.exists():
            _append(
                args.log, f"stage-b snowflake step={args.step} stop: {existing} exists"
            )
            return EXIT_STOP
    try:
        result = run(args, open_, clock or real_clock())
    except Exception as error:  # noqa: BLE001 - any surprise is a fault, exit 2
        _append(
            args.log,
            f"{datetime.now(UTC).isoformat()} stage-b snowflake step={args.step} "
            f"verdict=fault exit={EXIT_FAULT} unexpected {type(error).__name__}. "
            "Any reservation this step made is left open on purpose for "
            "reconciliation.",
        )
        return EXIT_FAULT
    report, fixture = (
        (result.report, result.fixture)
        if isinstance(result, stage_b.StepH)
        else (result, None)
    )
    line = log_line(report, args.out, args.fixture if fixture else None)
    try:
        if fixture is not None:
            with args.fixture.open("x", encoding="utf-8") as handle:
                handle.write(fixture.model_dump_json(indent=2) + "\n")
        args.out.write_text(
            json.dumps(dataclasses.asdict(report), indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        _append(args.log, line)
    except OSError as error:
        print(
            f"fault: the step ended {report.verdict} (exit {report.exit_code}) but "
            f"its record could not be written: {type(error).__name__}. {line}. "
            "Any reservation this step made is left as the step left it; "
            "reconcile from the ledger.",
            file=sys.stderr,
        )
        return EXIT_FAULT
    print(line)
    if report.reason:
        print(report.reason)
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
