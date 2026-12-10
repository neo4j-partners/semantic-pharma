"""Approved live action: run every R5 check under one command.

Usage: uv run python scripts/live/r5.py

It takes no argument. The rules are docs/b3/b3-improved.md, section "R5,
smoke". It runs, in order:

1. the probes, ``run_probes`` of r5_probes.py: the short-name probe on W, K, N
   and D, N's NULL ``material_id`` call and G's read-back hash;
2. the P3, P5 and P6 equality calls, ``run_equality`` of r5_equality.py on
   runs-local/b3/r5-calls.yaml, under each principal;
3. the P1 and P7 checks, ``run_p1_p7`` of r5_equality_p1_p7.py;
4. the dev pass, ``bench.py pharma-bench run`` on eval/plans/b3-smoke.yaml,
   then ``summarize`` of r5_errors.py on its run records.

Before any client it loads the env file, which must exist, checks
guard.failures(), refuses the shared warehouse, reads the driver files
runs-local/b3/r5-values.yaml, r5-expected.yaml and r5-calls.yaml, checks that
runs-local/b3/smoke-manifest.json exists and refuses a smoke plan whose cap
is over the $15 that R5 shares with R4. Each refusal is one line.

It prints one line per check, ``<step> <check> pass`` or ``<step> <check> FAIL:
<reason>``, then ``R5 pass`` or ``R5 FAIL: <n> checks``. It prints no answer
text, SQL, ids, row values, keys or hashes, and never an env value. The dev
pass's own output is dropped, because its run lines name question ids.

Exit codes: 0 when every check passes, 1 when any fails, 2 on a refusal.
"""

import importlib
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn, Protocol

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import guard  # type: ignore[import-not-found]
import yaml
from databricks.sdk.service.dashboards import GenieSpace
from pydantic import BaseModel, ConfigDict, Field

# The repository root, for scripts.b2.
sys.path.append(str(Path(__file__).resolve().parents[2]))

from scripts.b2.r5_calls import R5Values, read_values

from pharma_eval.agent.arm_adapters import (
    configure_arm_d,
    neo4j_settings,
    neo_graph,
    neo_warehouse,
)
from pharma_eval.agent.base_tools import BaseTools, TableCatalog
from pharma_eval.agent.cli import _registries, _wire_neo
from pharma_eval.agent.config import (
    DATABRICKS_ENV_DEFAULTS,
    ConfigError,
    load_arms_config,
    load_harness_config,
    require_env,
)
from pharma_eval.agent.plan import load_plan
from pharma_eval.agent.principals import (
    Principal,
    load_principals,
    resolve_application_ids,
)
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.agent.sql_backends import closing_backends, databricks_backend
from pharma_eval.bench import EXIT_CAP
from pharma_eval.records import Arm, Role
from pharma_infra.core.context import Context
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.shared.cli_common import EXIT_INFRA
from pharma_semantic.shared.tool_contract import Platform, ToolMeta, ToolResult
from pharma_settings import EnvFileError, env_path, load_env
from pharma_settings.resources import ResourceNames

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "eval/config"
CALLS = ROOT / "runs-local/b3/r5-calls.yaml"
VALUES = ROOT / "runs-local/b3/r5-values.yaml"
EXPECTED = ROOT / "runs-local/b3/r5-expected.yaml"
SMOKE_MANIFEST = ROOT / "runs-local/b3/smoke-manifest.json"
SMOKE_PLAN = ROOT / "eval/plans/b3-smoke.yaml"
SMOKE_RUNS = ROOT / "eval/results/b3-smoke/runs.jsonl"
DEV_PASS = ["uv", "run", "python", "scripts/live/bench.py", "pharma-bench", "run"]
DEV_PASS += ["--plan", "eval/plans/b3-smoke.yaml"]
DEV_PASS_TIMEOUT_S = 60 * 60
CAP_USD = 15.0
WAREHOUSE_ENV = DATABRICKS_ENV_DEFAULTS["warehouse_id_env"]
SPACE_ENV = DATABRICKS_ENV_DEFAULTS["genie_space_id_env"]
MODULES = ("r5_probes", "r5_equality", "r5_equality_p1_p7", "r5_errors")
PROBE_ARMS = (Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.NEO4J, Arm.DATABRICKS)
RUN_ID = "r5"


@dataclass(frozen=True)
class Check:
    step: str
    name: str
    ok: bool
    reason: str


Step = Callable[[], Sequence[Check]]


@dataclass(frozen=True)
class R5Steps:
    """The four steps, in the order run_r5 runs them."""

    probes: Step
    equality: Step
    p1_p7: Step
    dev_pass: Step


class R5Expected(BaseModel):
    """runs-local/b3/r5-expected.yaml, which the driver writes."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    genie_space_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    short_name_principal: Role


@dataclass(frozen=True)
class Setup:
    """What the refusal checks read, for the live steps."""

    values: R5Values
    expected: R5Expected


class Summary(Protocol):
    """The part of r5_errors.ErrorSummary the dev pass reads."""

    @property
    def lines(self) -> tuple[str, ...]: ...

    @property
    def ok(self) -> bool: ...


Executor = Callable[[str, dict[str, Any], Role], ToolResult]
DirectSql = Callable[[str, Mapping[str, str | None], Role], ToolResult]


def run_r5(steps: R5Steps) -> int:
    """Run the steps in order, print a line per check and return the exit code.
    A step that raises is one failed check, named by the error's type only,
    because its text can quote a value."""
    checks: list[Check] = []
    named = (
        ("probes", steps.probes),
        ("equality", steps.equality),
        ("p1-p7", steps.p1_p7),
        ("dev-pass", steps.dev_pass),
    )
    for name, step in named:
        try:
            got = list(step())
        except Exception as error:  # noqa: BLE001 - any live error fails the step
            got = [Check(name, "step", False, f"raised {type(error).__name__}")]
        for check in got:
            end = "pass" if check.ok else f"FAIL: {check.reason}"
            print(f"{check.step} {check.name} {end}", flush=True)
        checks += got
    failed = sum(not c.ok for c in checks)
    print(f"R5 FAIL: {failed} checks" if failed else "R5 pass")
    return 1 if failed else 0


def dev_pass(summarize: Callable[[Path], Summary]) -> tuple[Check, ...]:
    """The smoke plan's run, then a check per line of its tool-error summary."""
    try:
        done = subprocess.run(
            DEV_PASS,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=DEV_PASS_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return (Check("dev-pass", "run", False, "timed out after 60 minutes"),)
    if done.returncode == EXIT_CAP:
        return (Check("dev-pass", "run", False, f"cap stop, exit {EXIT_CAP}"),)
    if done.returncode == EXIT_INFRA:
        return (Check("dev-pass", "run", False, f"infra stop, exit {EXIT_INFRA}"),)
    if done.returncode:
        return (Check("dev-pass", "run", False, f"exit {done.returncode}"),)
    summary = summarize(SMOKE_RUNS)
    *counts, last = summary.lines
    checks = [Check("dev-pass", "run", True, "")]
    for line in counts:
        clean = line.endswith(("errors=0", "failed=0"))
        checks.append(Check("dev-pass", line, clean, "tool errors or failed runs"))
    checks.append(Check("dev-pass", "summary", summary.ok, last))
    return tuple(checks)


def _refuse(reason: str) -> NoReturn:
    print(f"r5 refused: {reason}")
    sys.exit(2)


def _cap(plan: Path) -> float:
    """The plan's total cap: each section of each phase gets its phase's cap."""
    return sum(p.cap_usd * len(p.sections) for p in load_plan(plan).phases)


def _settings() -> None:
    """The env file, the guard and the warehouse, before any driver file."""
    if not env_path().is_file():
        _refuse("the env file does not exist")
    try:
        load_env()
    except EnvFileError as error:
        _refuse(str(error))
    if found := guard.failures():
        print("live script refused: " + "; ".join(found))
        sys.exit(2)
    if os.environ.get(WAREHOUSE_ENV) == SHARED_WAREHOUSE_ID:
        _refuse(f"{WAREHOUSE_ENV} is the shared warehouse")


def setup() -> Setup:
    """The refusal checks, in order. Each refusal prints one line and exits 2."""
    _settings()
    for path in (CALLS, VALUES, EXPECTED, SMOKE_MANIFEST):
        if not path.is_file():
            _refuse(f"{path.relative_to(ROOT)} does not exist")
    # Only the error's type: its text can quote a value from the file.
    try:
        values = read_values(VALUES)
    except (OSError, ValueError, yaml.YAMLError) as error:
        _refuse(f"{VALUES.relative_to(ROOT)} is invalid: {type(error).__name__}")
    if "supplier_id" not in values.certified.get("P5", {}):
        _refuse(f"{VALUES.relative_to(ROOT)} has no P5 supplier_id")
    try:
        text = EXPECTED.read_text(encoding="utf-8")
        expected = R5Expected.model_validate(yaml.safe_load(text))
    except (OSError, ValueError, yaml.YAMLError) as error:
        _refuse(f"{EXPECTED.relative_to(ROOT)} is invalid: {type(error).__name__}")
    try:
        cap = _cap(SMOKE_PLAN)
    except ConfigError as error:
        _refuse(str(error))
    if cap > CAP_USD:
        _refuse(f"the smoke plan's cap is over the ${CAP_USD:.0f} R5 cap")
    return Setup(values, expected)


def _executor(registry: ToolRegistry, principals: Mapping[Role, Principal]) -> Executor:
    def run(name: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        ctx = ToolContext(RUN_ID, RUN_ID, role, principals[role])
        return registry.dispatch(name, tool_input, ctx)

    return run


def _direct(warehouse: Warehouse, principals: Mapping[Role, Principal]) -> DirectSql:
    """A statement run on the warehouse as the principal, in N's envelope."""

    def run(sql: str, parameters: Mapping[str, str | None], role: Role) -> ToolResult:
        ctx = ToolContext(RUN_ID, RUN_ID, role, principals[role])
        meta = ToolMeta(platform=Platform.DATABRICKS)
        try:
            out = warehouse.run(sql, parameters, ctx, meta)
        except warehouse.error_types as error:
            return ToolResult(result=None, meta=meta, error=str(error))
        rows = [dict(zip(out.columns, r, strict=True)) for r in out.rows]
        return ToolResult({"columns": out.columns, "rows": rows}, meta)

    return run


def _modules() -> dict[str, ModuleType]:
    try:
        return {name: importlib.import_module(name) for name in MODULES}
    except ImportError as error:
        _refuse(f"cannot import {error.name}")


def _live(given: Setup) -> int:
    """Build the live clients the way pharma-eval's open_runner does, then run."""
    mods = _modules()
    try:
        calls = mods["r5_equality"].read_calls(CALLS)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        _refuse(f"{CALLS.relative_to(ROOT)} is invalid: {type(error).__name__}")
    plan = load_plan(SMOKE_PLAN)
    harness = load_harness_config(ROOT / plan.harness)
    arms_cfg = load_arms_config(CONFIG / "arms.yaml")
    principals = resolve_application_ids(load_principals(CONFIG / "principals.yaml"))
    roles = list(principals)
    space = require_env(SPACE_ENV)
    dbx = databricks_backend(harness.databricks_endpoint())
    with ExitStack() as stack:
        stack.enter_context(closing_backends({Platform.DATABRICKS: dbx}))
        configure_arm_d(dbx)
        catalog = TableCatalog.load(ROOT / harness.table_catalog)
        base = BaseTools(catalog, dbx, harness.describe_sample_rows)
        arms = list(PROBE_ARMS)
        _wire_neo(stack, arms, "", dbx, lambda d, w: neo_graph(neo4j_settings(), d, w))
        registries = _registries(arms_cfg, arms, base, None)
        run = {arm: _executor(registries[arm], principals) for arm in arms}
        direct = _direct(neo_warehouse(dbx), principals)
        ws = Context.create(dry_run=False, assume_yes=False).workspace()

        def read_space() -> GenieSpace:
            return ws.genie.get_space(space, include_serialized_space=True)

        def probes() -> list[Check]:
            found = mods["r5_probes"].run_probes(
                run,
                given.expected.short_name_principal,
                given.values.certified["P5"]["supplier_id"],
                read_space,
                given.expected.genie_space_sha256,
            )
            return [Check("probes", r.name, r.ok, r.reason) for r in found]

        def equality() -> list[Check]:
            try:
                found = mods["r5_equality"].run_equality(
                    calls, run[Arm.DATABRICKS], run[Arm.NEO4J], roles
                )
            except ValueError as error:
                return [Check("equality", "coverage", False, str(error))]
            return [
                Check("equality", f"{r.call_id} {r.principal}", r.equal, r.reason)
                for r in found
            ]

        def p1_p7() -> list[Check]:
            found = mods["r5_equality_p1_p7"].run_p1_p7(
                run[Arm.DATABRICKS],
                run[Arm.NEO4J],
                direct,
                roles,
                ResourceNames.from_env(),
            )
            return [Check("p1-p7", _p1_p7_name(r), r.equal, r.reason) for r in found]

        steps = R5Steps(
            probes, equality, p1_p7, lambda: dev_pass(mods["r5_errors"].summarize)
        )
        return run_r5(steps)


def _p1_p7_name(result: Any) -> str:  # noqa: ANN401 - the module loads at run time
    named = f"{result.check} {result.principal}"
    return f"{named} {result.set_name}" if result.set_name else named


def main() -> None:
    sys.exit(_live(setup()))


if __name__ == "__main__":
    main()
