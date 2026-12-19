"""Stage B on Azure Databricks: reuse check, reader setup, access checks.

Three subcommands, one per released step. Each runs once, never retries and
never prompts. The logic lives in pharma_eval.warehouse.stage_b_azure.

  reuse   Step a. Reads the four Q1 tables on the bench warehouse as the
          operator and compares columns, counts and content hashes with the
          verified slice. Reserves its bound on the round ledger first.
  reader  Step b. Creates the reader service principal, writes its 14-day
          secret to a new file outside any git work tree, checks its groups,
          adds the exact grants and the one bench warehouse CAN_USE row, and
          reads them back. No warehouse statement and no ledger charge.
  access  Step c. Signs in as the reader, counts the four granted tables and
          probes two tables it must not read. Reserves its bound first.

Every step prints one line per action, ``<UTC time> stageB-azure <line>``, then
one JSON summary with no row values, secrets or client ids. Exit 0 means the
step ran and passed; 1 means it ran and failed a check; 2 means it stopped,
including on a Databricks SQL or SDK error or an unexpected error. An
unexpected error prints its class and the traceback frames, never its message,
which can quote rows or SQL. After 2 a reservation may be open on purpose:
read the log.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import traceback
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from databricks import sql as dbsql
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DatabricksError

from pharma_eval.budget import BudgetStopError, Ledger
from pharma_eval.q1_slice import SliceError, verify
from pharma_eval.warehouse import stage_b_azure as sb
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError
from pharma_settings import EnvFileError
from pharma_settings.databricks_profiles import config_file

REPO_ROOT = Path(__file__).resolve().parents[2]


class Step(StrEnum):
    REUSE = "reuse"
    READER = "reader"
    ACCESS = "access"


def _log(line: str) -> None:
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{stamp} stageB-azure {line}", flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", type=Step, choices=list(Step))
    parser.add_argument("--host", required=True, help="bare workspace host")
    parser.add_argument("--warehouse-id", required=True)
    parser.add_argument("--slice", type=Path, required=True, dest="slice_root")
    parser.add_argument("--operator-profile", help="reuse and reader")
    parser.add_argument("--ledger", type=Path, help="reuse and access")
    parser.add_argument("--ledger-id", type=uuid.UUID, help="reuse and access")
    parser.add_argument("--secret-file", type=Path, help="reader and access")
    return parser


def _required(args: argparse.Namespace, *names: str) -> None:
    missing = [n for n in names if getattr(args, n) is None]
    if missing:
        flags = ", ".join("--" + n.replace("_", "-") for n in missing)
        raise ConfigError(f"{args.step} needs {flags}")


def _round_budget(args: argparse.Namespace) -> sb.RoundBudget:
    """The shared round ledger, as named. It is never created or reset here."""
    if not args.ledger.is_file():
        raise ConfigError(f"no ledger at {args.ledger}")
    return sb.RoundBudget(Ledger(args.ledger, args.ledger_id))


def _summary(step: Step, passed: bool, result: object) -> dict[str, object]:
    body = dataclasses.asdict(result)  # type: ignore[call-overload]
    body.pop("application_id", None)
    return {"step": str(step), "passed": passed, "result": body}


def _run(args: argparse.Namespace) -> dict[str, object]:
    """Flags, target and ledger are checked before the slice and any SDK call."""
    target = sb.StageBTarget(args.host, args.warehouse_id)
    if args.step is Step.READER:
        _required(args, "operator_profile", "secret_file")
        sb.check_secret_path(args.secret_file, repo_root=REPO_ROOT)
        slice_ = verify(args.slice_root)
        _log("slice verified")
        config = sb.operator_config(target, args.operator_profile, config_file())
        client = WorkspaceClient(config=config)
        reader = sb.run_reader(
            target=target,
            slice_=slice_,
            admin=sb.SdkReaderAdmin(client),
            operator=sb.SdkOperator(client),
            secret_file=args.secret_file,
            repo_root=REPO_ROOT,
            log=_log,
        )
        return _summary(args.step, reader.exact, reader)
    _required(args, "operator_profile", "ledger", "ledger_id")
    reader_id = None
    if args.step is Step.ACCESS:
        _required(args, "secret_file")
        reader_id = sb.reader_application_id(args.secret_file)
    funds = _round_budget(args)
    slice_ = verify(args.slice_root)
    _log("slice verified")
    config = sb.operator_config(target, args.operator_profile, config_file())
    client = WorkspaceClient(config=config)
    warehouses, operator = sb.SdkWarehouses(client), sb.SdkOperator(client)
    if reader_id is None:
        connect = sb.operator_connect(target, config)
        ports = sb.WindowPorts(target, funds, connect, warehouses, operator, _log)
        reuse = sb.run_reuse(ports, slice_)
        return _summary(args.step, reuse.reusable, reuse)
    connect = sb.reader_connect(target, args.secret_file, _log)
    access = sb.run_access(
        sb.WindowPorts(target, funds, connect, warehouses, operator, _log),
        slice_,
        sb.REFUSED_ERRORS,
        reader_id,
    )
    return _summary(args.step, access.isolated, access)


STOPS: tuple[type[Exception], ...] = (
    BudgetStopError,
    ConfigError,
    EnvFileError,
    InfraError,
    SliceError,
    sb.StageBError,
)
"""Expected stops, quoted in full."""
SERVICE_ERRORS: tuple[type[Exception], ...] = (dbsql.exc.Error, DatabricksError)
"""Databricks errors. Only the class and the error class are logged, because a
SQL error message can quote the statement or its data."""


def _error_class(exc: Exception) -> str:
    if isinstance(exc, DatabricksError) and exc.error_code:
        return exc.error_code
    return sb.refusal_class(exc) or "no error class"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    _log(f"{args.step} start")
    try:
        summary = _run(args)
    except STOPS as exc:
        _log(f"{args.step} stopped: {type(exc).__name__}: {exc}")
        return 2
    except SERVICE_ERRORS as exc:
        _log(f"{args.step} stopped: {type(exc).__name__} [{_error_class(exc)}]")
        return 2
    except Exception as exc:  # noqa: BLE001 - class and frames logged, exit 2.
        name = type(exc).__name__
        _log(
            f"{args.step} stopped on an unexpected {name}; a reservation, if made, "
            "is left open on purpose; read the log"
        )
        frames = "".join(traceback.format_tb(exc.__traceback__))
        print(f"Traceback (most recent call last):\n{frames}{name}", file=sys.stderr)
        return 2
    print(json.dumps(summary, default=str, indent=2), flush=True)
    passed = bool(summary["passed"])
    _log(f"{args.step} {'passed' if passed else 'FAILED a check'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
