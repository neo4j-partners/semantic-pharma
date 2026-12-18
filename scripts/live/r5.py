"""Approved live action: run every R5 check under one command.

Usage: uv run python scripts/live/r5.py

It takes no argument. The rules are docs/b3/b3-improved.md, section "R5,
smoke". It runs, in order:

1. the probes, ``run_probes`` of r5_probes.py: the short-name probe on W, K, N
   and D, N's NULL ``material_id`` call and G's read-back hash;
2. the P3, P5 and P6 equality calls, ``run_equality`` of r5_equality.py on
   runs-local/b3/r5-calls.yaml, under each principal;
3. the P1 and P7 checks, ``run_p1_p7`` of r5_equality_p1_p7.py, P7 unkeyed
   and then keyed, whose check names end in ``keyed``;
4. the direct coverage step, ``run_coverage`` of r5_coverage.py: one call of
   each W, K, D and N tool that no earlier step reached without an error, as
   the short-name probe's principal, with inputs from committed public files or
   from the step's own earlier output;
5. the dev pass, ``bench.py pharma-bench run`` on eval/plans/b3-smoke.yaml,
   then ``summarize`` of r5_errors.py on its run records.

Before any client it loads the env file, which must exist, checks
guard.failures(), refuses the shared warehouse and a set DATABRICKS_HTTP_PATH,
reads the driver files runs-local/b3/r5-values.yaml, r5-expected.yaml and
r5-calls.yaml, checks that runs-local/b3/smoke-manifest.json exists, refuses
when eval/results/b3-smoke or runs-local/b3/r5-dev-pass.log exists, so a second
attempt never scores the first one's records, and refuses a smoke plan whose
cap is over the $15 that R5 shares with R4. It then reads the spend ledger
runs-local/b3/r5-spend.yaml, a YAML list of ``step`` and ``usd`` entries the
driver adds to after each R4 step and each R5 attempt, and refuses when its
total plus the smoke plan's cap is over the $15. Each refusal is one line,
naming no ledger entry or total. The driver moves the results folder and the
log aside together before each attempt.

R5 never runs ``bench.py --resume``: a resume runs under the reserve cap, which
is above R5's cap. A failed attempt starts over under a new ledger entry.

An error while it builds the live clients, from the config reads to the Genie
client, refuses with ``r5 refused: client setup failed: <error type>``. Its text
can name a host or URI, so only the type prints.

Every call the probes, equality, P1/P7 and coverage steps make through an arm's
tools is recorded as error-free or not, except the short-name probe's positive
control, so ``run_sql`` coverage needs a statement other than the control. The
coverage step prints ``coverage-direct <arm> <tool> pass`` or ``coverage-direct
<arm> <tool> FAIL: <reason>``, where the reason is ``tool error``, ``empty
result``, ``no input builder``, ``no table from list_tables`` or an error's
type, and never an input. After the dev pass, R5 fails:

- ``runs <arm>`` when an arm of the plan finished fewer or more runs than
  ``planned_runs`` gives it, or has no record;
- ``failed <arm>`` when an arm has a run with a non-empty failure;
- ``coverage <arm> <tool>`` for each tool of W, K, D, N and G that neither a
  dev-pass call nor a direct call reached without an error.

A dev-pass tool error alone does not fail R5, since the agent's own bad SQL is
an error envelope too. Each arm and tool with errors prints
``dev-pass <arm> <tool> errors=<n> REVIEW`` for the driver to read under
Decision 9. When any earlier check failed or a step raised, the dev pass does
not run, and ``dev-pass run FAIL: skipped, earlier checks failed`` is one failed
check.

It prints one line per check, ``<step> <check> pass`` or ``<step> <check> FAIL:
<reason>``, then ``R5 pass``, ``R5 pass, <n> lines to review`` or ``R5 FAIL: <n>
checks``. It prints no answer text, SQL, ids, row values, keys or hashes, and
never an env value. The one exception is a failed Genie read-back, which names
both hashes' first 8 characters and the space's update_time [seq fix-scope ruling
(a)]. That read-back's canonical JSON goes to runs-local/b3/r5-genie-readback.json.
The dev pass's stdout and stderr go to runs-local/b3/r5-dev-pass.log, never to
stdout, because its run lines name question ids. The neo4j driver's log records
below CRITICAL are dropped, because they name the Aura host and its address. An
equality step error other than the coverage error prints ``equality error FAIL:
<error type>``.

Exit codes: 0 when every check passes, 1 when any fails, 2 on a refusal.
"""

import importlib
import logging
import math
import os
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn, Protocol

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import guard  # type: ignore[import-not-found]
import yaml
from databricks.sdk.service.dashboards import GenieSpace
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

# The repository root, for scripts.questions.
sys.path.append(str(Path(__file__).resolve().parents[2]))

from scripts.questions.r5_calls import R5Call, R5Values, read_values

from pharma_eval.agent.arm_adapters import (
    configure_arm_d,
    neo4j_settings,
    neo_graph,
    neo_warehouse,
)
from pharma_eval.agent.base_tools import BaseTools, TableCatalog
from pharma_eval.agent.cli import (
    _registries,
    _wire_neo,
    load_question_sets,
    merge_question_sets,
)
from pharma_eval.agent.config import (
    DATABRICKS_ENV_DEFAULTS,
    ArmConfig,
    load_arms_config,
    load_harness_config,
    require_env,
)
from pharma_eval.agent.plan import load_plan, planned_runs
from pharma_eval.agent.principals import resolve_application_ids
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.agent.sql_backends import databricks_backend
from pharma_eval.bench import EXIT_CAP
from pharma_eval.records import Arm
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal, load_principals
from pharma_eval.warehouse.sql import closing_backends
from pharma_infra.core.context import Context
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.shared.cli_common import EXIT_INFRA
from pharma_semantic.shared.tool_contract import (
    BASE_TOOL_SCHEMAS,
    Platform,
    ToolMeta,
    ToolResult,
)
from pharma_settings import EnvFileError, env_path, load_env
from pharma_settings.resources import ResourceNames
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "eval/config"
CALLS = ROOT / "runs-local/b3/r5-calls.yaml"
VALUES = ROOT / "runs-local/b3/r5-values.yaml"
EXPECTED = ROOT / "runs-local/b3/r5-expected.yaml"
SMOKE_MANIFEST = ROOT / "runs-local/b3/smoke-manifest.json"
SPEND = ROOT / "runs-local/b3/r5-spend.yaml"
# G's canonical read-back, kept for a path diff [seq fix-scope ruling (a)].
READBACK = ROOT / "runs-local/b3/r5-genie-readback.json"
# The neo4j driver's own log lines name the Aura host and its address
# [seq fix-scope ruling (d)], so R5 drops every record below CRITICAL.
DRIVER_LOGGER = "neo4j"
SMOKE_PLAN = ROOT / "eval/plans/b3-smoke.yaml"
SMOKE_RESULTS = ROOT / "eval/results/b3-smoke"
SMOKE_RUNS = SMOKE_RESULTS / "runs.jsonl"
DEV_PASS_LOG = ROOT / "runs-local/b3/r5-dev-pass.log"
DEV_PASS = ["uv", "run", "python", "scripts/live/bench.py", "pharma-bench", "run"]
DEV_PASS += ["--plan", "eval/plans/b3-smoke.yaml"]
DEV_PASS_TIMEOUT_S = 60 * 60
CAP_USD = 15.0
WAREHOUSE_ENV = DATABRICKS_ENV_DEFAULTS["warehouse_id_env"]
PATH_ENV = DATABRICKS_ENV_DEFAULTS["http_path_env"]
SPACE_ENV = DATABRICKS_ENV_DEFAULTS["genie_space_id_env"]
MODULES = ("r5_probes", "r5_equality", "r5_equality_p1_p7", "r5_coverage", "r5_errors")
PROBE_ARMS = (Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.NEO4J, Arm.DATABRICKS)
COVERED_ARMS = (Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.DATABRICKS, Arm.NEO4J, Arm.GENIE)
RUN_ID = "r5"


@dataclass(frozen=True)
class Check:
    step: str
    name: str
    ok: bool
    reason: str
    review: bool = False
    """A passing line the driver reads before it calls R5 done."""


Step = Callable[[], Sequence[Check]]


@dataclass(frozen=True)
class R5Steps:
    """The five steps, in the order run_r5 runs them."""

    probes: Step
    equality: Step
    p1_p7: Step
    coverage: Step
    dev_pass: Step


class R5Expected(BaseModel):
    """runs-local/b3/r5-expected.yaml, which the driver writes."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    genie_space_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    short_name_principal: Role


class Spend(BaseModel):
    """One entry of runs-local/b3/r5-spend.yaml, which the driver keeps."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    step: str = Field(min_length=1)
    usd: float = Field(ge=0, allow_inf_nan=False)


SPEND_LEDGER = TypeAdapter(tuple[Spend, ...])


@dataclass(frozen=True)
class Setup:
    """What the refusal checks read, for the live steps."""

    values: R5Values
    expected: R5Expected
    calls: tuple[R5Call, ...]


class Summary(Protocol):
    """The part of r5_errors.ErrorSummary the dev pass reads."""

    @property
    def calls(self) -> Mapping[tuple[Arm, str], int]: ...

    @property
    def errors(self) -> Mapping[tuple[Arm, str], int]: ...

    @property
    def finished(self) -> Mapping[Arm, int]: ...

    @property
    def failed(self) -> Mapping[Arm, int]: ...


@dataclass(frozen=True)
class CallLog:
    """Each direct call through an arm's tools: (arm, tool, error is None)."""

    calls: list[tuple[Arm, str, bool]] = field(default_factory=list)


Executor = Callable[[str, dict[str, Any], Role], ToolResult]
DirectSql = Callable[[str, Mapping[str, str | None], Role], ToolResult]


@dataclass(frozen=True)
class Clients:
    """What the steps call: each probed arm's tool dispatch, N's statement run as
    a principal, G's space read, the principals' roles and the resource names."""

    executors: Mapping[Arm, Executor]
    direct: DirectSql
    read_space: Callable[[], GenieSpace]
    roles: Sequence[Role]
    names: ResourceNames


SKIPPED = Check("dev-pass", "run", False, "skipped, earlier checks failed")


def _run_step(name: str, step: Step) -> list[Check]:
    """The step's checks, printed. A step that raises is one failed check, named
    by the error's type only, because its text can quote a value."""
    try:
        got = list(step())
    except Exception as error:  # noqa: BLE001 - any live error fails the step
        got = [Check(name, "step", False, f"raised {type(error).__name__}")]
    for check in got:
        end = "pass" if check.ok else f"FAIL: {check.reason}"
        end = "REVIEW" if check.review else end
        print(f"{check.step} {check.name} {end}", flush=True)
    return got


def run_r5(steps: R5Steps) -> int:
    """Run the steps in order, print a line per check and return the exit code.
    The dev pass is skipped, as one failed check, once an earlier check fails."""
    checks: list[Check] = []
    named = (
        ("probes", steps.probes),
        ("equality", steps.equality),
        ("p1-p7", steps.p1_p7),
        ("coverage-direct", steps.coverage),
    )
    for name, step in named:
        checks += _run_step(name, step)
    if any(not c.ok for c in checks):
        checks += _run_step("dev-pass", lambda: [SKIPPED])
    else:
        checks += _run_step("dev-pass", steps.dev_pass)
    failed = sum(not c.ok for c in checks)
    review = sum(c.review for c in checks)
    if failed:
        print(f"R5 FAIL: {failed} checks")
    else:
        print(f"R5 pass, {review} lines to review" if review else "R5 pass")
    return 1 if failed else 0


def arm_tools(arms_cfg: Mapping[Arm, ArmConfig]) -> dict[Arm, tuple[str, ...]]:
    """Each covered arm's tool names, as build_registry registers them: the base
    tools for an arm that gets them, then the arm's configured tools."""
    base = tuple(BASE_TOOL_SCHEMAS)
    return {
        arm: (
            *(base if arms_cfg[arm].base_tools else ()),
            *(tool.name for tool in arms_cfg[arm].tools),
        )
        for arm in COVERED_ARMS
    }


def planned_counts(plan_path: Path) -> dict[Arm, int]:
    """Each plan arm's planned run count, from planned_runs on the plan."""
    plan = load_plan(plan_path)
    paths = [ROOT / q for q in plan.questions]
    sets = load_question_sets(paths, [ROOT / q for q in plan.holdout_questions])
    _, questions = merge_question_sets(sets)
    specs = [spec for p in plan.phases for spec in planned_runs(p, questions)]
    return dict(Counter(spec.arm for spec in specs))


def _counted(
    summary: Summary,
    planned: Mapping[Arm, int],
    tools: Mapping[Arm, Sequence[str]],
    log: CallLog,
) -> list[Check]:
    """The run-count, failed-run and coverage checks, then the REVIEW lines."""
    checks = []
    for arm, want in planned.items():
        got = summary.finished.get(arm, 0)
        why = f"{got} finished of {want} planned"
        checks.append(Check("dev-pass", f"runs {arm}", got == want, why))
    for arm, n in summary.failed.items():
        if n:
            checks.append(Check("dev-pass", f"failed {arm}", False, f"{n} failed runs"))
    direct = {(arm, tool) for arm, tool, ok in log.calls if ok}
    for arm, names in tools.items():
        for tool in names:
            key = (arm, tool)
            clean = summary.calls.get(key, 0) - summary.errors.get(key, 0) > 0
            if not clean and key not in direct:
                name = f"coverage {arm} {tool}"
                checks.append(Check("dev-pass", name, False, "no error-free call"))
    for (arm, tool), n in summary.errors.items():
        if n:
            checks.append(Check("dev-pass", f"{arm} {tool} errors={n}", True, "", True))
    return checks


def dev_pass(
    summarize: Callable[[Path], Summary],
    planned: Mapping[Arm, int],
    tools: Mapping[Arm, Sequence[str]],
    log: CallLog,
) -> tuple[Check, ...]:
    """The smoke plan's run, its output in the log, then the checks on the
    counts of its run records."""
    DEV_PASS_LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        with DEV_PASS_LOG.open("wb") as out:
            done = subprocess.run(
                DEV_PASS,
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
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
    counted = _counted(summarize(SMOKE_RUNS), planned, tools, log)
    return (Check("dev-pass", "run", True, ""), *counted)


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
    if PATH_ENV in os.environ:
        _refuse(f"{PATH_ENV} is set; unset it, the path comes from {WAREHOUSE_ENV}")


def _check_caps() -> None:
    """The smoke plan's cap, then the ledger's total plus it, against the cap.
    Only the ledger error's type: its text can quote an entry."""
    try:
        cap = _cap(SMOKE_PLAN)
    except ConfigError as error:
        _refuse(str(error))
    if cap > CAP_USD:
        _refuse(f"the smoke plan's cap is over the ${CAP_USD:.0f} R5 cap")
    try:
        text = SPEND.read_text(encoding="utf-8")
        ledger = SPEND_LEDGER.validate_python(yaml.safe_load(text))
    except (OSError, ValueError, yaml.YAMLError) as error:
        why = type(error).__name__
        _refuse(f"{SPEND.relative_to(ROOT)} is missing or invalid: {why}")
    if math.fsum(entry.usd for entry in ledger) + cap > CAP_USD:
        _refuse(
            f"the spend so far plus the smoke plan's cap is over the ${CAP_USD:.0f} cap"
        )


def setup() -> Setup:
    """The refusal checks, in order. Each refusal prints one line and exits 2."""
    _settings()
    for path in (CALLS, VALUES, EXPECTED, SMOKE_MANIFEST):
        if not path.is_file():
            _refuse(f"{path.relative_to(ROOT)} does not exist")
    for path in (SMOKE_RESULTS, DEV_PASS_LOG):
        if path.exists():
            _refuse(f"{path.relative_to(ROOT)} exists; move it aside under runs-local")
    # Only the error's type: its text can quote a value from the file.
    try:
        calls = tuple(_modules()["r5_equality"].read_calls(CALLS))
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        _refuse(f"{CALLS.relative_to(ROOT)} is invalid: {type(error).__name__}")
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
    _check_caps()
    return Setup(values, expected, calls)


def _dispatch(registry: ToolRegistry, principals: Mapping[Role, Principal]) -> Executor:
    """A dispatch on the arm's registry as the role's principal."""

    def run(name: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        return registry.dispatch(
            name, tool_input, ToolContext(RUN_ID, RUN_ID, role, principals[role])
        )

    return run


def _recorded(arm: Arm, executor: Executor, log: CallLog, control: str) -> Executor:
    """``executor``, recording each call in log but the positive control, which
    alone must never count as run_sql coverage."""

    def run(name: str, tool_input: dict[str, Any], role: Role) -> ToolResult:
        result = executor(name, tool_input, role)
        if (name, tool_input) != ("run_sql", {"sql": control}):
            log.calls.append((arm, name, result.error is None))
        return result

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


def steps(given: Setup, clients: Clients) -> R5Steps:
    """The five steps on the five R5 modules. Every call through an arm's tools
    but the positive control lands in the dev pass's call log."""
    mods = _modules()
    log = CallLog()
    control = mods["r5_probes"].POSITIVE_CONTROL
    run = {a: _recorded(a, e, log, control) for a, e in clients.executors.items()}
    tools = arm_tools(load_arms_config(CONFIG / "arms.yaml"))

    def read_space() -> GenieSpace:
        space = clients.read_space()
        canonical = mods["r5_probes"].genie_baseline.canonical(space)
        READBACK.parent.mkdir(parents=True, exist_ok=True)
        READBACK.write_text(canonical + "\n", encoding="utf-8")
        return space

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
                given.calls, run[Arm.DATABRICKS], run[Arm.NEO4J], clients.roles
            )
        except mods["r5_equality"].CoverageError as error:
            return [Check("equality", "coverage", False, str(error))]
        except Exception as error:  # noqa: BLE001 - the type alone names it
            return [Check("equality", "error", False, type(error).__name__)]
        return [
            Check("equality", f"{r.call_id} {r.principal}", r.equal, r.reason)
            for r in found
        ]

    def p1_p7() -> list[Check]:
        found = mods["r5_equality_p1_p7"].run_p1_p7(
            run[Arm.DATABRICKS],
            run[Arm.NEO4J],
            clients.direct,
            clients.roles,
            clients.names,
        )
        return [Check("p1-p7", _p1_p7_name(r), r.equal, r.reason) for r in found]

    def coverage() -> list[Check]:
        reached = {(arm, tool) for arm, tool, ok in log.calls if ok}
        found = mods["r5_coverage"].run_coverage(
            run, tools, reached, given.expected.short_name_principal
        )
        return [Check("coverage-direct", c.name, c.ok, c.reason) for c in found]

    def dev() -> tuple[Check, ...]:
        summarize = mods["r5_errors"].summarize
        return dev_pass(summarize, planned_counts(SMOKE_PLAN), tools, log)

    return R5Steps(probes, equality, p1_p7, coverage, dev)


def _clients(stack: ExitStack) -> Clients:
    """The live clients, built the way pharma-eval's open_runner does."""
    plan = load_plan(SMOKE_PLAN)
    harness = load_harness_config(ROOT / plan.harness)
    arms_cfg = load_arms_config(CONFIG / "arms.yaml")
    principals = resolve_application_ids(load_principals(CONFIG / "principals.yaml"))
    space = require_env(SPACE_ENV)
    dbx = databricks_backend(harness.databricks_endpoint())
    stack.enter_context(closing_backends({Platform.DATABRICKS: dbx}))
    configure_arm_d(dbx)
    catalog = TableCatalog.load(ROOT / harness.table_catalog)
    base = BaseTools(catalog, dbx, harness.describe_sample_rows)
    arms = list(PROBE_ARMS)
    _wire_neo(stack, arms, "", dbx, lambda d, w: neo_graph(neo4j_settings(), d, w))
    registries = _registries(arms_cfg, arms, base, None)
    ws = Context.create(dry_run=False, assume_yes=False).workspace()

    def read_space() -> GenieSpace:
        return ws.genie.get_space(space, include_serialized_space=True)

    return Clients(
        {arm: _dispatch(registries[arm], principals) for arm in arms},
        _direct(neo_warehouse(dbx), principals),
        read_space,
        list(principals),
        ResourceNames.from_env(),
    )


def _live(given: Setup) -> int:
    """Build the live clients, then run. A client-build error refuses by its type
    only, because its text can name a host or URI."""
    with ExitStack() as stack:
        try:
            clients = _clients(stack)
        except Exception as error:  # noqa: BLE001 - any setup error refuses
            _refuse(f"client setup failed: {type(error).__name__}")
        return run_r5(steps(given, clients))


def _p1_p7_name(result: Any) -> str:  # noqa: ANN401 - the module loads at run time
    named = f"{result.check} {result.principal}"
    named = f"{named} {result.set_name}" if result.set_name else named
    return f"{named} keyed" if result.keyed else named


def quiet_driver_logs() -> None:
    """Keep the neo4j driver's log records off stdout and stderr."""
    logging.getLogger(DRIVER_LOGGER).setLevel(logging.CRITICAL)


def main() -> None:
    quiet_driver_logs()
    sys.exit(_live(setup()))


if __name__ == "__main__":
    main()
