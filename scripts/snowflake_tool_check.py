"""Step 9.2 of snowflake.md: run each arm S tool on Snowflake.

    uv run scripts/snowflake_tool_check.py run
    uv run scripts/snowflake_tool_check.py credits

``run`` calls the eight ``sf_`` tools as each of the four roles, on the sessions
arm S uses. The inputs are generated: the R5 metric and certified query calls,
the approved join paths and the reference sets. It reads only and calls no
model. ``--dry-run`` lists the calls and signs in to nothing.

Each run has a folder under runs-local/snowflake-tool-check/:
- run.log is what ``run`` printed: one numbered line per call, and why it stopped.
- calls.jsonl has each call's input, rows, SQL, error and result.
- credits.log is what each ``credits`` check of the run printed.

A call is "rows" when its answer holds something, "no_rows" when it holds
nothing and "error" when it failed. IC_ATTAINMENT is "filtered" for the roles
the secure view hides goals from, and a "leak" if it gives them a value. The
"rows" number printed is the SQL rows, which can be 1 for an empty aggregate.
It exits 1 on anything but "rows" and "filtered", so that the list gets read.

``credits`` reads what the warehouse used in the hours of the newest run, with
the ``snow`` connection. Snowflake can add to an hour for up to 6 hours after it
ends, so it says whether the figure is final and exits 1 until it is.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

# The repository root, for scripts.
sys.path.append(str(Path(__file__).resolve().parents[1]))

from scripts.questions.r5_calls import R5Values, metric_calls, pick_values
from scripts.snowflake_setup import HARNESS_ONLY, SNOW_SQL

from pharma_data.generate import generate
from pharma_eval.agent.arm_adapters import configure_arm_s
from pharma_eval.agent.config import Service, load_harness_config, require_environment
from pharma_eval.agent.registry import ToolContext
from pharma_eval.agent.sf_tools import TOOL_NAMES, tool_handler
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError as RunError
from pharma_eval.warehouse.principals import load_principals
from pharma_eval.warehouse.sql import closing_backends, snowflake_backend
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_infra.core.context import REPO_DIR, Context, InfraConfigError, InfraError
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.manifest import load_manifest
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.tool_contract import (
    REFERENCE_SETS,
    TOOL_PAIRS,
    ToolResult,
)
from pharma_settings import EnvFileError
from pharma_settings.roles import Role

LOG = logging.getLogger("snowflake_tool_check")
OUT_DIR = REPO_DIR / "runs-local" / "snowflake-tool-check"
CONFIG = REPO_DIR / "eval" / "config"
MANIFEST = REPO_DIR / "data" / "manifest.json"
WINDOW = "window.json"
QUESTION = "Step 9.2 check: Supplier and Material"
PURPOSE = "tool coverage check"
# The tables with a secure view over them.
POLICY_TABLES = ("CORE.IC_GOAL", "RAW_3P.PATHPT_LVL")
# The IC_GOAL secure view gives rows to these roles only [POL-IC-03].
GOAL_ROLES = frozenset({Role.COMP_ANALYST, Role.FIELD_SALES})
GOAL_METRIC = "ic_attainment"
# Calls of one role that fail in a row before the role's other calls are skipped.
MAX_FAILURES = 3
# How long after an hour ends WAREHOUSE_METERING_HISTORY can still change: 3 hours
# for compute, 6 for cloud services, which CREDITS_USED includes.
METERING_LAG = timedelta(hours=6)


@dataclass(frozen=True)
class Call:
    id: str
    tool: str
    role: Role
    input: dict[str, Any]


class Status(StrEnum):
    ROWS = "rows"
    NO_ROWS = "no_rows"
    ERROR = "error"
    FILTERED = "filtered"
    LEAK = "leak"


PASSING = frozenset({Status.ROWS, Status.FILTERED})


@dataclass(frozen=True)
class Outcome:
    call: Call
    status: Status
    rows: int
    seconds: float
    error: str | None
    sql: list[str]
    result: Any


class Window(BaseModel):
    """When a run ran, and on which warehouse."""

    warehouse: str
    started_at: datetime
    finished_at: datetime


class _Hour(BaseModel):
    """One row of WAREHOUSE_METERING_HISTORY."""

    start: datetime = Field(alias="START_TIME")
    total: float = Field(alias="CREDITS_USED")
    compute: float = Field(alias="CREDITS_USED_COMPUTE")


_HOURS = TypeAdapter(list[_Hour])


def build_calls(values: R5Values, database: str, as_of: str) -> list[Call]:
    """Every call, for each role in turn."""
    specs = [s for s in load_metric_specs(as_of).values() if s.status == "ratified"]
    certified = load_certified()
    layer = [s.name for s in specs] + [q.name for q in certified]
    objects = [f"{database}.{table}" for table in POLICY_TABLES]
    objects += [f"{database}.PHARMA_SEMANTIC.{name.upper()}" for name in layer]
    paths = load_knowledge().join_paths
    ends = dict.fromkeys((p.from_concept, p.to_concept) for p in paths)

    def calls(role: Role) -> list[tuple[str, str, dict[str, Any]]]:
        found = [("P1", "sf_get_context", {"question": QUESTION, "role": role.value})]
        found += [
            (f"P2 {obj}", "sf_describe_object", {"object": obj}) for obj in objects
        ]
        found += [
            (c.id, "sf_query_metric", c.input | {"role": role.value})
            for spec in specs
            for c in metric_calls(spec, values)
        ]
        found += [
            (f"P4 {start} {end}", "sf_join_path", {"from": start, "to": end})
            for start, end in ends
        ]
        found += [
            (f"{p} {TOOL_PAIRS[p].n_tool}", f"sf_{TOOL_PAIRS[p].n_tool}", values_of)
            for p, values_of in sorted(values.certified.items())
        ]
        found += [
            (f"P7 {name}", "sf_get_reference", {"set_name": name})
            for name in REFERENCE_SETS
        ]
        policy = {
            "tables": [f"{database}.{table}" for table in POLICY_TABLES],
            "role": role.value,
            "purpose": PURPOSE,
        }
        return [*found, ("P8", "sf_check_policy", policy)]

    return [Call(name, tool, r, args) for r in Role for name, tool, args in calls(r)]


def _keyed(call: Call, answer: ToolResult) -> Call | None:
    """The same reference set read by the first key it returned."""
    if call.tool != "sf_get_reference" or "key" in call.input or answer.error:
        return None
    rows = answer.result["rows"]
    if not rows or not isinstance(key := rows[0]["key_value"], str):
        return None
    return replace(call, id=f"{call.id} by key", input=call.input | {"key": key})


def _answered(call: Call, result: dict[str, Any]) -> bool:
    """Whether a result holds what was asked, which SQL rows alone do not show."""
    match call.tool:
        case "sf_get_context":
            return bool(result["concepts"])
        case "sf_describe_object":
            return bool(result["found"])
        case "sf_query_metric":
            return any(row[result["metric"]] is not None for row in result["rows"])
        case "sf_join_path":
            return bool(result["paths"])
        case "sf_check_policy":
            return result["decision"] in ("allow", "deny")
        case _:  # The certified queries and the reference sets.
            return bool(result["rows"])


def _status(call: Call, answer: ToolResult) -> Status:
    if answer.error is not None:
        return Status.ERROR
    answered = _answered(call, answer.result)
    hidden = (
        call.tool == "sf_query_metric"
        and call.input["metric"] == GOAL_METRIC
        and call.role not in GOAL_ROLES
    )
    if hidden:
        return Status.LEAK if answered else Status.FILTERED
    return Status.ROWS if answered else Status.NO_ROWS


def run_calls(
    calls: Sequence[Call], invoke: Callable[[Call], ToolResult], out: Path
) -> list[Outcome]:
    """Make each call, and write and print its outcome as soon as it returns."""
    done: list[Outcome] = []
    queue = list(calls)
    failed: dict[Role, int] = {}
    with out.open("w", encoding="utf-8") as log:

        def record(
            call: Call,
            began: float,
            status: Status,
            error: str | None,
            answer: ToolResult | None = None,
        ) -> None:
            outcome = Outcome(
                call=call,
                status=status,
                rows=(answer.meta.rows_returned or 0) if answer else 0,
                seconds=round(time.monotonic() - began, 2),
                error=error,
                sql=[s.sql for s in answer.meta.sql] if answer else [],
                result=answer.result if answer else None,
            )
            done.append(outcome)
            log.write(json.dumps(asdict(outcome), default=str) + "\n")
            log.flush()
            # The total grows when a keyed read is added.
            line = (
                f"[{len(done)}/{len(done) + len(queue)}] {status:8}"
                f"{outcome.rows:>6}  {call.role:15} {call.id}  {outcome.seconds}s"
            )
            _say(f"{line}  {' '.join(error.split())}" if error else line)

        role: Role | None = None
        while queue:
            call = queue.pop(0)
            if call.role is not role:
                role = call.role
                count = 1 + sum(c.role is role for c in queue)
                _say(f"{role}: {count} calls")
            began = time.monotonic()
            try:
                answer = invoke(call)
            except RunError as exc:
                record(call, began, Status.ERROR, str(exc))
                failed[call.role] = failed.get(call.role, 0) + 1
                if failed[call.role] == MAX_FAILURES:
                    others = [c for c in queue if c.role != call.role]
                    _say(
                        f"Skipping {len(queue) - len(others)} more {call.role} "
                        f"calls: {MAX_FAILURES} in a row failed"
                    )
                    queue = others
                continue
            except Exception as exc:
                record(call, began, Status.ERROR, f"{type(exc).__name__}: {exc}")
                raise
            failed[call.role] = 0
            record(call, began, _status(call, answer), answer.error, answer)
            if keyed := _keyed(call, answer):
                queue.insert(0, keyed)
    return done


def exit_code(outcomes: Sequence[Outcome]) -> int:
    return 0 if all(o.status in PASSING for o in outcomes) else 1


def _say(text: str) -> None:
    LOG.info(text)


@contextlib.contextmanager
def _logging_to(path: Path) -> Iterator[None]:
    """Send what ``_say`` says to the console and to ``path``, with the UTC time.
    If the block fails, the file also says why."""
    console = logging.StreamHandler(sys.stdout)
    file = logging.FileHandler(path, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)sZ %(message)s", "%H:%M:%S")
    formatter.converter = time.gmtime
    for handler in (console, file):
        handler.setFormatter(formatter)
        LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    try:
        yield
    except BaseException as exc:
        # main prints the error, so only the file needs it here.
        LOG.removeHandler(console)
        LOG.error("Stopped: %s: %s", type(exc).__name__, exc, exc_info=True)
        raise
    finally:
        for handler in (console, file):
            LOG.removeHandler(handler)
            handler.close()


def _summary(outcomes: Sequence[Outcome]) -> None:
    counts = {s: sum(o.status is s for o in outcomes) for s in Status}
    _say("\n" + ", ".join(f"{n} {s}" for s, n in counts.items()))
    reasons = {
        Status.NO_ROWS: "no rows",
        Status.LEAK: "a value for a role the secure view hides goals from",
    }
    for o in outcomes:
        if o.status not in PASSING:
            _say(f"  {o.call.role} {o.call.id}: {o.error or reasons[o.status]}")


def _values() -> tuple[R5Values, str]:
    """The call inputs from seed 42, and the as-of date of the loaded data."""
    loaded = load_manifest(MANIFEST)
    with tempfile.TemporaryDirectory() as tmp:
        generate(42, Path(tmp))
        values = pick_values(Path(tmp))
    if values.manifest_hash != loaded.manifest_hash:
        raise InfraConfigError(
            f"{MANIFEST} is not the seed 42 data set, so the generated inputs "
            "do not fit the loaded tables"
        )
    return values, loaded.as_of


def cmd_run(args: argparse.Namespace) -> int:
    if args.dry_run:
        values, as_of = _values()
        calls = build_calls(values, SnowflakeNames.from_env().database, as_of)
        for call in calls:
            print(f"{call.role:15} {call.tool:25} {json.dumps(call.input)}")  # noqa: T201
        print(f"\n{len(calls)} calls, plus one keyed read per reference set with rows")  # noqa: T201
        return 0
    folder = args.out / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True)
    with _logging_to(folder / "run.log"):
        _say(f"Log: {folder / 'run.log'}")
        return _run_in(folder)


def _run_in(folder: Path) -> int:
    _say("Generating the call inputs from seed 42")
    values, as_of = _values()
    names = SnowflakeNames.from_env()
    calls = build_calls(values, names.database, as_of)
    harness = load_harness_config(CONFIG / "harness.yaml")
    principals = load_principals(CONFIG / "principals.yaml")
    require_environment({Service.SNOWFLAKE: frozenset(Role)}, principals, harness)
    endpoint = harness.snowflake_endpoint()
    handlers = {name: tool_handler(name) for name in TOOL_NAMES}
    started = datetime.now(UTC)
    backend = snowflake_backend(endpoint, layer_reader=True)
    with closing_backends({backend.platform: backend}):
        configure_arm_s(backend, names)

        def invoke(call: Call) -> ToolResult:
            principal = principals[call.role]
            ctx = ToolContext("tool-check", call.id, call.role, principal)
            return handlers[call.tool](call.input, ctx)

        _say(
            f"Running {len(calls)} calls on {endpoint.warehouse}, plus one keyed "
            "read per reference set with rows. The first can take a minute."
        )
        try:
            outcomes = run_calls(calls, invoke, folder / "calls.jsonl")
        finally:
            window = Window(
                warehouse=endpoint.warehouse,
                started_at=started,
                finished_at=datetime.now(UTC),
            )
            (folder / WINDOW).write_text(window.model_dump_json(), encoding="utf-8")
    _summary(outcomes)
    seconds = int((window.finished_at - started).total_seconds())
    _say(f"Finished in {seconds // 60}m {seconds % 60}s. Recorded in {folder}")
    _say("Credits: uv run scripts/snowflake_tool_check.py credits")
    return exit_code(outcomes)


def _now() -> datetime:
    return datetime.now(UTC)


def _utc(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def _clock_hours(window: Window) -> list[datetime]:
    """The hours the run touched, as metering counts them."""
    first = window.started_at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    count = (window.finished_at - first) // timedelta(hours=1) + 1
    return [first + timedelta(hours=n) for n in range(count)]


def cmd_credits(args: argparse.Namespace, ctx: Context) -> int:
    found = sorted(args.out.glob(f"*/{WINDOW}"))
    if not found:
        raise InfraConfigError(f"no run under {args.out}; run `run` first")
    folder = found[-1].parent
    with _logging_to(folder / "credits.log"):
        _say(f"Log: {folder / 'credits.log'}")
        return _credits_of(found[-1], ctx)


def _credits_of(path: Path, ctx: Context) -> int:
    window = Window.model_validate_json(path.read_text(encoding="utf-8"))
    _say(
        f"Credits check on {datetime.now(UTC):%Y-%m-%d} of the run "
        f"{path.parent.name}, from {window.started_at:%H:%M} to "
        f"{window.finished_at:%H:%M} UTC on {window.warehouse}"
    )
    sql = (
        "SELECT START_TIME, END_TIME, CREDITS_USED, CREDITS_USED_COMPUTE "  # noqa: S608
        "FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY "
        f"WHERE WAREHOUSE_NAME = '{window.warehouse}' "
        f"AND END_TIME > '{window.started_at.isoformat()}'::TIMESTAMP_TZ "
        f"AND START_TIME <= '{window.finished_at.isoformat()}'::TIMESTAMP_TZ "
        "ORDER BY START_TIME"
    )
    # snow lets these override the connection, so it never sees the ones in .env.
    env = {n: v for n, v in ctx.env.items() if n not in HARNESS_ONLY}
    command = (*SNOW_SQL, "--warehouse", window.warehouse, "--format", "json")
    _say("Asking Snowflake for the warehouse's metering. This can take a minute.")
    done = replace(ctx, env=env).execute((*command, "-q", sql))
    if ctx.dry_run:
        return 0
    if done.returncode != 0:
        text = f"{done.stdout}{done.stderr}".strip()
        raise InfraError(f"snow failed with exit code {done.returncode}: {text}")
    try:
        hours = _HOURS.validate_json(done.stdout)
    except ValidationError as exc:
        raise InfraError(f"unexpected answer from snow: {exc}") from exc
    for hour in hours:
        _say(f"{_utc(hour.start)}  {hour.total:.4f} credits")
    if hours:
        _say(
            f"{sum(h.total for h in hours):.4f} credits for {window.warehouse}, "
            f"of which {sum(h.compute for h in hours):.4f} compute. The figure is "
            "per clock hour, so it includes anything else that used the warehouse "
            "then."
        )
    posted = {h.start.astimezone(UTC) for h in hours}
    expected = _clock_hours(window)
    missing = [h for h in expected if h not in posted]
    for start in missing:
        _say(f"{_utc(start)}: not posted or no usage")
    final_at = expected[-1] + timedelta(hours=1) + METERING_LAG
    if _now() < final_at:
        _say(
            "Done, but not final: Snowflake can add to this until "
            f"{_utc(final_at)}. Run credits again then."
        )
        return 1
    if missing:
        _say("Done. Some hours have no figure.")
        return 1
    _say("Done. This is the final figure.")
    return 0


def main(
    argv: Sequence[str] | None = None,
    make_context: Callable[..., Context] = Context.create,
) -> int:
    parser = argparse.ArgumentParser(
        prog="snowflake_tool_check.py", description="Run each arm S tool once."
    )
    parser.add_argument("command", choices=("run", "credits"))
    parser.add_argument("--dry-run", action="store_true", help="list, sign in to none")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="where runs go")
    args = parser.parse_args(argv)
    args.out = args.out.resolve()
    try:
        ctx = make_context(dry_run=args.dry_run, assume_yes=True)
        # The config files name their paths from the repository root.
        with contextlib.chdir(REPO_DIR):
            return cmd_run(args) if args.command == "run" else cmd_credits(args, ctx)
    except (InfraConfigError, EnvFileError, ConfigError) as exc:
        print(f"config error: {exc}", file=sys.stderr)  # noqa: T201
        return 2
    except (InfraError, RunError) as exc:
        print(f"error: {exc}", file=sys.stderr)  # noqa: T201
        return 1


if __name__ == "__main__":
    sys.exit(main())
