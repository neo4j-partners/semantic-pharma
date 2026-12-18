"""Approved live action: run the federation check on the benchmark warehouse.

The script calls guard.require_ready() first, then loads the settings, refuses
the shared warehouse 1ad956697a680c71, signs in with the admin's Databricks
profile and verifies DATABRICKS_WAREHOUSE_NAME when it is set. It also refuses
a Genie space that runs on the shared warehouse. It reads only.

It runs each of these statements 3 times on DATABRICKS_WAREHOUSE_ID:

- each certified query in semantic/shared/certified/, bound to SAMPLE;
- a plain recursive walk up the foreign supply_demo BOM from SAMPLE's material,
  bounded at depth 10 with no MAX RECURSION LEVEL;
- one aggregate of every measure on each metric view whose committed YAML reads
  supply_demo. A view that is not deployed is recorded as missing.

It then asks the Genie space PHARMA_GENIE_SPACE_ID one supply network question,
once. Last it reads system.billing.usage for the run's window, to see whether
Genie's own usage shows apart from the warehouse's. The Genie message carries
no usage field. A failed billing read is recorded as not visible.

Each check records its status, its error, its row count and each run's wall
time and the warehouse duration from the query history API. The wall time
stops before the history read, and a failed history read leaves the duration
empty. A failed check does not stop the next one.

It writes one results JSON file and one log line per step in the scratch
folder federation/, and nothing in the git worktree. The last line printed is
the results file path.

Exit codes: 0 when every check ran, even if some failed. 1 when the guard
refuses, a setting is missing, sign-in fails, or the configured warehouse or the
Genie space's warehouse is the shared one.
"""

import json
import re
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import guard  # type: ignore[import-not-found]
import yaml
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.sql import (
    ExecuteStatementRequestOnWaitTimeout,
    QueryFilter,
    StatementParameterListItem,
    StatementState,
)

from pharma_eval.agent.config import DATABRICKS_ENV_DEFAULTS
from pharma_eval.agent.genie import (
    GenieAdapter,
    GenieClient,
    GenieError,
    SdkGenieClient,
)
from pharma_eval.warehouse.errors import InfraError as GenieInfraError
from pharma_infra.core.context import Context, InfraError
from pharma_infra.core.databricks import MAX_POLLS, POLL_S, WAIT_TIMEOUT
from pharma_infra.databricks.warehouse import (
    SHARED_WAREHOUSE_ID,
    verify_named_warehouse,
)
from pharma_semantic.databricks.common import METRICS_SCHEMA, ident

CERTIFIED_DIR = guard.ROOT / "semantic" / "shared" / "certified"
METRIC_VIEW_DIR = guard.ROOT / "semantic" / "databricks" / "metric_views"
OUT_DIR: Path = guard.SCRATCH / "federation"
WAREHOUSE_ENV = DATABRICKS_ENV_DEFAULTS["warehouse_id_env"]
SPACE_ENV = DATABRICKS_ENV_DEFAULTS["genie_space_id_env"]
RUNS = 3
# The ophthalmic core chain from pharma_data.supply: S-104 supplies RM-221,
# which feeds FG-1001.
SAMPLE = {"supplier_id": "S-104", "material_id": "RM-221", "finished_good": "FG-1001"}
WALK_SQL = """\
WITH RECURSIVE walk (material, depth) AS (
  SELECT :material_id AS material, 0 AS depth
  UNION ALL
  SELECT b.parent_material_id, w.depth + 1
  FROM walk AS w
  JOIN supply_demo.dbo.bom AS b ON b.child_material_id = w.material
  WHERE w.depth < 10
)
SELECT depth, COUNT(*) AS materials FROM walk GROUP BY depth ORDER BY depth"""
BILLING_SQL = """\
SELECT billing_origin_product, sku_name, usage_unit,
  CAST(SUM(usage_quantity) AS STRING) AS quantity
FROM system.billing.usage
WHERE usage_end_time >= CAST(:start AS TIMESTAMP)
  AND usage_start_time <= CAST(:end AS TIMESTAMP)
GROUP BY ALL ORDER BY ALL"""
GENIE_QUESTION = (
    "Which finished goods depend on materials that supplier S-104 supplies?"
)
WAITING = (StatementState.PENDING, StatementState.RUNNING)


class CheckError(Exception):
    """A statement did not succeed."""


@dataclass(frozen=True)
class Ran:
    row_count: int
    rows: list[list[str | None]]
    statement_id: str | None


class Warehouse(Protocol):
    def run(self, sql: str, params: dict[str, str]) -> Ran: ...

    def warehouse_ms(self, statement_id: str) -> int | None: ...

    def exists(self, full_name: str) -> bool: ...


CHECK_ERRORS = (CheckError, DatabricksError, OSError, GenieError, GenieInfraError)


@dataclass(frozen=True)
class SdkWarehouse:
    """Runs statements with bound parameters through the Statement Execution API.

    pharma_infra.core.databricks.run_sql binds no parameters and returns no
    statement id, so this polls the same way and returns the statement id.
    """

    ctx: Context
    warehouse_id: str

    def run(self, sql: str, params: dict[str, str]) -> Ran:
        api = self.ctx.workspace().statement_execution
        response = api.execute_statement(
            statement=sql,
            warehouse_id=self.warehouse_id,
            parameters=[
                StatementParameterListItem(k, value=v) for k, v in params.items()
            ],
            wait_timeout=WAIT_TIMEOUT,
            on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CONTINUE,
        )
        sid = response.statement_id or ""
        for _ in range(MAX_POLLS):
            if response.status is None or response.status.state not in WAITING:
                break
            time.sleep(POLL_S)
            response = api.get_statement(sid)
        status = response.status
        state = status.state if status else None
        if state in WAITING:
            api.cancel_execution(sid)
        if status is None or state != StatementState.SUCCEEDED:
            error = status.error if status else None
            raise CheckError(f"statement {sid}: {error.message if error else state}")
        manifest, result = response.manifest, response.result
        return Ran(
            row_count=(manifest.total_row_count if manifest else None) or 0,
            rows=[list(row) for row in result.data_array or []] if result else [],
            statement_id=sid,
        )

    def warehouse_ms(self, statement_id: str) -> int | None:
        history = self.ctx.workspace().query_history.list(
            filter_by=QueryFilter(statement_ids=[statement_id])
        )
        found = [q.duration for q in history.res or () if q.duration is not None]
        return found[0] if found else None

    def exists(self, full_name: str) -> bool:
        return self.ctx.workspace().tables.exists(full_name).table_exists is True


@dataclass(frozen=True)
class Check:
    name: str
    sql: str
    params: dict[str, str]
    view: str | None = None
    """A metric view that must be deployed for the check to run."""


@dataclass(frozen=True)
class Run:
    wall_s: float
    warehouse_ms: int | None = None
    error: str | None = None


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    """ok, failed or missing."""
    error: str | None = None
    row_count: int | None = None
    runs: list[Run] = field(default_factory=list)


@dataclass(frozen=True)
class Spend:
    in_genie_response: bool
    visible: bool
    error: str | None
    rows: list[list[str | None]]


@dataclass(frozen=True)
class Results:
    started: str
    finished: str
    warehouse_id: str
    genie_space_id: str
    checks: list[CheckResult]
    genie_spend: Spend


Log = Callable[[str], None]


def check_list() -> list[Check]:
    """The fixed read-only statements, built from the committed files."""
    checks = []
    for path in sorted(CERTIFIED_DIR.glob("*.sql")):
        sql = path.read_text()
        names = sorted(set(re.findall(r":(\w+)", sql)))
        checks.append(
            Check(f"certified {path.stem}", sql, {n: SAMPLE[n] for n in names})
        )
    walk_params = {"material_id": SAMPLE["material_id"]}
    checks.append(Check("plain recursive walk", WALK_SQL, walk_params))
    for path in sorted(METRIC_VIEW_DIR.glob("*.yaml")):
        spec = yaml.safe_load(path.read_text())
        if "supply_demo" not in spec["source"]:
            continue
        view = f"{METRICS_SCHEMA}.{path.stem}"
        measures = ", ".join(f"MEASURE({ident(m['name'])})" for m in spec["measures"])
        sql = f"SELECT {measures} FROM {view}"  # noqa: S608 - names from committed YAML
        checks.append(Check(f"metric view {path.stem}", sql, {}, view))
    return checks


def timed(
    name: str,
    call: Callable[[], Ran],
    runs: int,
    log: Log,
    duration: Callable[[str], int | None] | None = None,
) -> CheckResult:
    """Run ``call`` ``runs`` times. A failed run is recorded and the next one runs.

    The clock stops before ``duration`` reads the warehouse's own time, and a
    failed read leaves that time empty without failing the run.
    """
    done: list[Run] = []
    row_count = None
    for n in range(1, runs + 1):
        start = time.monotonic()
        try:
            ran = call()
        except CHECK_ERRORS as err:
            done.append(Run(round(time.monotonic() - start, 3), error=str(err)))
            log(f"{name} run {n}: failed: {err}")
            continue
        wall_s = round(time.monotonic() - start, 3)
        warehouse_ms = None
        if duration is not None and ran.statement_id is not None:
            try:
                warehouse_ms = duration(ran.statement_id)
            except CHECK_ERRORS as err:
                log(f"{name} run {n}: no warehouse duration: {err}")
        done.append(Run(wall_s, warehouse_ms))
        row_count = ran.row_count
        log(f"{name} run {n}: ok, {ran.row_count} rows, {done[-1].wall_s} s")
    error = next((r.error for r in done if r.error is not None), None)
    status = "ok" if error is None else "failed"
    return CheckResult(name, status, error, row_count, done)


def run_check(warehouse: Warehouse, check: Check, log: Log) -> CheckResult:
    try:
        missing = check.view is not None and not warehouse.exists(check.view)
    except CHECK_ERRORS as err:
        log(f"{check.name}: failed: {err}")
        return CheckResult(check.name, "failed", str(err))
    if missing:
        log(f"{check.name}: missing")
        return CheckResult(check.name, "missing")

    def call() -> Ran:
        return warehouse.run(check.sql, check.params)

    return timed(check.name, call, RUNS, log, warehouse.warehouse_ms)


def ask_genie(client: GenieClient, space_id: str, log: Log) -> CheckResult:
    adapter = GenieAdapter(space_id, client_for=lambda _: client, roles=())

    def ask() -> Ran:
        started = client.start_conversation(space_id, GENIE_QUESTION)
        state = adapter.wait(client, started)
        count = 0
        for query in state.queries:
            rows = client.get_query_result(
                space_id, state.conversation_id, state.message_id, query.attachment_id
            )
            count += rows.row_count if rows.row_count is not None else len(rows.rows)
        return Ran(count, [], None)

    return timed("genie supply question", ask, 1, log)


def genie_spend(warehouse: Warehouse, start: str, end: str, log: Log) -> Spend:
    try:
        ran = warehouse.run(BILLING_SQL, {"start": start, "end": end})
    except CHECK_ERRORS as err:
        log(f"billing usage: not visible: {err}")
        return Spend(in_genie_response=False, visible=False, error=str(err), rows=[])
    visible = any("GENIE" in f"{r[0]} {r[1]}".upper() for r in ran.rows)
    log(f"billing usage: {len(ran.rows)} rows, Genie visible: {visible}")
    return Spend(in_genie_response=False, visible=visible, error=None, rows=ran.rows)


def run(
    warehouse: Warehouse, genie: GenieClient, warehouse_id: str, space_id: str
) -> Path:
    """Run every check, write the results and the log, and return the results path."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    log_path = OUT_DIR / f"federation_check_{stamp}.log"

    def log(line: str) -> None:
        print(line)
        with log_path.open("a") as out:
            out.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} {line}\n")

    started = datetime.now(UTC).isoformat(timespec="seconds")
    checks = [run_check(warehouse, check, log) for check in check_list()]
    checks.append(ask_genie(genie, space_id, log))
    finished = datetime.now(UTC).isoformat(timespec="seconds")
    spend = genie_spend(warehouse, started, finished, log)
    results = Results(started, finished, warehouse_id, space_id, checks, spend)
    path = OUT_DIR / f"federation_check_{stamp}.json"
    path.write_text(json.dumps(asdict(results), indent=2) + "\n")
    log(f"wrote {path}")
    return path


def main() -> None:
    guard.require_ready()
    ctx = Context.create(dry_run=False, assume_yes=False)
    try:
        ctx.require_env(WAREHOUSE_ENV, SPACE_ENV)
    except InfraError as err:
        sys.exit(f"federation check refused: {err}")
    warehouse_id: str = ctx.get(WAREHOUSE_ENV)
    space_id: str = ctx.get(SPACE_ENV)
    if warehouse_id == SHARED_WAREHOUSE_ID:
        sys.exit(f"federation check refused: {warehouse_id} is the shared warehouse")
    try:
        ctx.workspace().current_user.me()
        verify_named_warehouse(ctx, warehouse_id)
        space_warehouse = ctx.workspace().genie.get_space(space_id).warehouse_id
    except (DatabricksError, InfraError, ValueError) as err:
        sys.exit(f"federation check could not sign in: {err}")
    if space_warehouse == SHARED_WAREHOUSE_ID:
        sys.exit(
            f"federation check refused: Genie space {space_id} runs on"
            f" {space_warehouse}, the shared warehouse"
        )
    warehouse = SdkWarehouse(ctx, warehouse_id)
    print(run(warehouse, SdkGenieClient(ctx.workspace()), warehouse_id, space_id))


if __name__ == "__main__":
    main()
