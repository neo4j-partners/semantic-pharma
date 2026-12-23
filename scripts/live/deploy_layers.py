"""Approved live action: build and deploy both layers.

With no argument it deploys and then runs the key check. After
guard.require_ready() and guard.require_data() it refuses the shared
warehouse, as the configured warehouse or as the Genie space's, before any
write. It also checks who owns the catalogs, the domains and the Genie space that
the four calls below would change, and refuses with the reason when one is not
this deployment's or cannot be read. It then runs the Databricks deploy as four
calls, with every input path absolute under the repository root: the build phase,
the metadata phase, the domains and the Genie space. The knowledge pages stay
out. A failed call exits nonzero before any later call and the key check. With
--key-check-only it skips the four deploy calls, the data check and the owner
check, since the key check writes nothing, but keeps every other refusal before
the key check.

With --databricks-only it redeploys arm D's layer and grants it, never touching
Genie or running the key check. After guard.require_ready() it calls
guard.require_data(). It then refuses, before any call, when PHARMA_ENV_FILE is
not guard.LIVE_ENV_FILE and when the warehouse is the shared one.
Arm D and the deploy read the same live env file, so their catalogs match by
construction, default names included. It makes the same owner check for the
catalogs and the domains, before any change. It runs the build phase, the metadata
phase and the domains with the same absolute paths, then grants each role group
the semantic-catalog statements of grants.py. Each step prints one line and
nothing it logs, an owner refusal names each object and its reason, and a failed
step exits nonzero before any later one.

The live key check reads each question under the sealed question-author/ and
codex/ folders and skips a dropped one. It runs each sql fact's query, as
transpiled from duckdb, on Databricks, and on Fabric too for a Fabric-only
question. On Databricks supply_demo becomes the foreign catalog and
pharma_demo the data catalog. On Fabric the catalog part is dropped. Spec and
policy facts are skipped and counted. A fact passes when its rows, in its
fact's shape, match its key. A query over 30 s of wall time marks its question
slow, with no compare, and a query that raises marks it fail.

Each question prints `<id> pass|fail|slow, skipped <n>`. The results JSON and
the log in the scratch live-keycheck/ folder hold ids, statuses, platforms and
seconds only, never SQL, a key, a value or question text. The last line is the
results path. It exits 0 when it checked at least one question and none failed,
slow ones included. It exits 1 when one fails, when the sealed folder is missing
and when every question was dropped or none exists.
"""

import argparse
import io
import json
import os
import sys
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from time import monotonic

import guard  # type: ignore[import-not-found]

# The repository root for scripts.questions, and scripts/questions for its
# bare duck import.
sys.path.append(str(guard.ROOT))
sys.path.append(str(guard.ROOT / "scripts" / "questions"))

from databricks.sdk.errors import DatabricksError
from scripts.questions.check_questions import (
    AUTHOR_HALVES,
    DIALECTS,
    QUESTION,
    Fact,
    Question,
    fact_shape,
    load,
    matches,
    parse_sql,
)
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError

from pharma_infra.core.context import Context, InfraError
from pharma_infra.core.openssl import require_openssl3
from pharma_infra.core.sql import databricks_sql, fabric_sql
from pharma_infra.databricks import grants
from pharma_infra.databricks.deploy_owners import check_deploy_owners
from pharma_infra.databricks.warehouse import (
    SHARED_WAREHOUSE_ID,
    verify_named_warehouse,
)
from pharma_infra.fabric.workspace import DEFAULT_LAKEHOUSE
from pharma_load.engines import EngineError, SqlEngine
from pharma_semantic.databricks import cli
from pharma_semantic.shared.cli_common import (
    DEFAULT_DATA,
    DEFAULT_DEV_QUESTIONS,
    DEFAULT_MANIFEST,
)
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR
from pharma_settings import ENV_FILE_VAR
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

WAREHOUSE_ENV = "DATABRICKS_WAREHOUSE_ID"
SPACE_ENV = "PHARMA_GENIE_SPACE_ID"
SEALED: Path = guard.ROOT.parent / f"{guard.ROOT.name}-sealed"
SEALED_FOLDERS = ("question-author", "codex")
OUT_DIR: Path = guard.SCRATCH / "live-keycheck"
SLOW_S = 30.0
PLATFORMS = dict(zip(("databricks", "fabric"), DIALECTS, strict=True))
DEPLOY_SELECTIONS = (
    ("--only", "build"),
    ("--only", "metadata"),
    ("--section", "domains"),
    ("--section", "genie"),
)
DATABRICKS_ONLY = DEPLOY_SELECTIONS[:3]


class QueryError(Exception):
    """A fact's query file is missing, does not parse or is not portable."""


@dataclass(frozen=True)
class Outcome:
    id: str
    status: str
    skipped: int
    seconds: dict[str, list[float]]


def log(path: Path, line: str) -> None:
    print(line)
    with path.open("a") as out:
        out.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} {line}\n")


def fact_tree(half: Path, fact: Fact, fabric_only: bool) -> exp.Expr:
    """The fact's parsed query. A missing, broken or unportable one raises, and
    so does any statement but one read-only query, a SELECT INTO included."""
    tree, rule = parse_sql(half / fact.sql, fabric_only) if fact.sql else (None, None)
    if rule is not None or not isinstance(tree, exp.Query) or tree.args.get("into"):
        raise QueryError(fact.name)
    return tree


def live_sql(tree: exp.Expr, platform: str, names: ResourceNames) -> str:
    """The query for platform, with each table's catalog renamed or dropped."""
    catalogs = {
        DEFAULT_NAMES.foreign_catalog: names.foreign_catalog,
        DEFAULT_NAMES.data_catalog: names.data_catalog,
    }
    tree = tree.copy()
    for table in tree.find_all(exp.Table):
        if platform == "fabric":
            table.set("catalog", None)
        elif table.catalog in catalogs:
            table.set("catalog", exp.to_identifier(catalogs[table.catalog]))
    return tree.sql(PLATFORMS[platform], unsupported_level=ErrorLevel.RAISE)


def run_fact(
    engines: dict[str, SqlEngine],
    platform: str,
    sql: str,
    fact: Fact,
    took: list[float],
) -> bool | None:
    """Whether the query gives the fact's key, or None when it is slow."""
    start = monotonic()
    rows = engines[platform].query(sql)
    took.append(round(monotonic() - start, 3))
    if took[-1] > SLOW_S:
        return None
    width = len(rows[0]) if rows else 1
    cells = [row[0] for row in rows]
    if platform == "fabric" and fact.type == "boolean":
        # T-SQL has no boolean result type, so a boolean comes back as 0 or 1.
        cells = [bool(c) if type(c) is int and c in (0, 1) else c for c in cells]
    try:
        return matches(fact, fact_shape(fact.type, width, cells))
    except ValueError:
        return False


def check_question(
    half: Path, question: Question, engines: dict[str, SqlEngine], names: ResourceNames
) -> Outcome:
    """Run each sql fact's query on Databricks, and on Fabric too for a
    Fabric-only question."""
    fabric_only = question.platforms == {"fabric"}
    platforms = list(PLATFORMS) if fabric_only else ["databricks"]
    facts = [f for f in question.answer_schema if f.key_source == "sql"]
    seconds: dict[str, list[float]] = {}
    results: list[bool | None] = []
    try:
        for platform in platforms:
            for fact in facts:
                sql = live_sql(fact_tree(half, fact, fabric_only), platform, names)
                took = seconds.setdefault(platform, [])
                results.append(run_fact(engines, platform, sql, fact, took))
        status = "slow" if None in results else "pass" if all(results) else "fail"
    except (EngineError, SqlglotError, QueryError):
        status = "fail"
    skipped = len(question.answer_schema) - len(facts)
    return Outcome(question.id, status, skipped, seconds)


def check_file(
    root: Path, path: Path, engines: dict[str, SqlEngine], names: ResourceNames
) -> Outcome | None:
    """The question file's outcome, or None for a dropped question."""
    question = load(root, path, QUESTION, [])
    if question is None:
        return Outcome(path.stem, "fail", 0, {})
    if question.dropped:
        return None
    return check_question(root, question, engines, names)


def key_check(ctx: Context) -> int:
    """Check every sealed question live. It returns 1 when one fails, when the
    sealed folder is missing and when no question was checked."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    log_path = OUT_DIR / f"live_keycheck_{stamp}.log"
    if not SEALED.is_dir():
        log(log_path, f"no sealed question folder at {SEALED}")
        return 1
    outcomes = []
    ctx.default_env("FABRIC_LAKEHOUSE_NAME", DEFAULT_LAKEHOUSE)
    with databricks_sql(ctx.env) as dbx, fabric_sql(ctx.env) as fab:
        engines = {"databricks": dbx, "fabric": fab}
        for folder in SEALED_FOLDERS:
            for half in AUTHOR_HALVES:
                root = SEALED / folder / half
                for path in sorted(root.glob("questions/*.yaml")):
                    if outcome := check_file(root, path, engines, ctx.resources):
                        outcomes.append(outcome)
                        line = f"{outcome.id} {outcome.status}"
                        log(log_path, f"{line}, skipped {outcome.skipped}")
    results = OUT_DIR / f"live_keycheck_{stamp}.json"
    rows = [{"id": o.id, "status": o.status, "seconds": o.seconds} for o in outcomes]
    results.write_text(json.dumps(rows, indent=2) + "\n")
    if not outcomes:
        log(log_path, "no question was checked")
        return 1
    log(log_path, str(results))
    return int(any(o.status == "fail" for o in outcomes))


def deploy_argv(
    selections: tuple[tuple[str, str], ...] = DEPLOY_SELECTIONS,
) -> list[list[str]]:
    """The deploy calls in order, each with every default input path absolute
    under the root. No call runs the knowledge pages."""
    paths = {
        "--manifest": DEFAULT_MANIFEST,
        "--data": DEFAULT_DATA,
        "--knowledge": DEFAULT_KNOWLEDGE_DIR,
        "--dev-questions": DEFAULT_DEV_QUESTIONS,
    }
    pairs = [(flag, str(guard.ROOT / rel)) for flag, rel in paths.items()]
    inputs = [part for pair in pairs for part in pair]
    return [["deploy", *inputs, *selection] for selection in selections]


def step(name: str, call: Callable[[], object], script: str = "databricks-only") -> str:
    """Run one step with its output held back, print one line, and exit nonzero
    when it fails. It returns the held output of a step that passed."""
    held = io.StringIO()
    try:
        with redirect_stdout(held), redirect_stderr(held):
            code = call()
    except SystemExit as stop:
        code = stop.code if isinstance(stop.code, int) else 1
    except (DatabricksError, InfraError, OSError, ValueError):
        code = None
        print(f"{name}: failed")
    else:
        code = code if isinstance(code, int) else 0
    if code is None or code:
        if code:
            print(f"{name}: exit {code}")
        sys.exit(f"{script} stopped at {name}")
    print(f"{name}: ok")
    return held.getvalue()


def check_owners(ctx: Context, calls: list[list[str]], script: str) -> None:
    """Refuse the run, with the reason, unless this deployment owns every object
    the deploy ``calls`` and the grants would change. It only reads."""
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            check_deploy_owners(ctx, calls)
    except InfraError as err:
        sys.exit(f"{script} refused:\n{err}")
    print("owners: ok")


def live_context() -> Context:
    """The context of a Databricks-only live run, after the refusals. It refuses
    a data folder that differs from its pin, an env file other than the live one,
    a missing or shared warehouse and a warehouse whose name does not check."""
    guard.require_data()
    named = os.environ.get(ENV_FILE_VAR)
    if not named or Path(named).expanduser().resolve() != guard.LIVE_ENV_FILE.resolve():
        sys.exit(f"deploy refused: {ENV_FILE_VAR} is not the live env file")
    ctx = Context.create(dry_run=False, assume_yes=False)
    try:
        ctx.require_env(WAREHOUSE_ENV)
    except InfraError as err:
        sys.exit(f"deploy refused: {err}")
    warehouse_id: str = ctx.get(WAREHOUSE_ENV)
    if warehouse_id == SHARED_WAREHOUSE_ID:
        sys.exit(f"deploy refused: {warehouse_id} is the shared warehouse")
    try:
        verify_named_warehouse(ctx, warehouse_id)
    except (DatabricksError, InfraError, ValueError):
        sys.exit("deploy could not check the warehouse name")
    return ctx


def databricks_only() -> None:
    """Redeploy and grant arm D's layer in the catalogs of the live env file.
    Arm D reads the same file, so their catalogs match by construction."""
    ctx = live_context()
    print("checks passed")
    calls = deploy_argv(DATABRICKS_ONLY)
    check_owners(ctx, calls, "databricks-only")
    for call in calls:
        step(f"deploy {call[-1]}", partial(cli.main, call))
    step("grants", partial(grants.run, ctx, semantic_only=True))


def deploy_all(ctx: Context) -> None:
    """Check the owners for the whole run, then make every deploy call."""
    calls = deploy_argv()
    check_owners(ctx, calls, "deploy")
    for call in calls:
        if code := cli.main(call):
            sys.exit(f"deploy failed with exit code {code}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--key-check-only", action="store_true")
    only.add_argument("--databricks-only", action="store_true")
    args = parser.parse_args(argv)
    guard.require_ready()
    if args.databricks_only:
        databricks_only()
        return
    if not args.key_check_only:
        guard.require_data()
    require_openssl3()
    ctx = Context.create(dry_run=False, assume_yes=False)
    try:
        ctx.require_env(WAREHOUSE_ENV, SPACE_ENV)
    except InfraError as err:
        sys.exit(f"deploy refused: {err}")
    warehouse_id: str = ctx.get(WAREHOUSE_ENV)
    space_id: str = ctx.get(SPACE_ENV)
    if warehouse_id == SHARED_WAREHOUSE_ID:
        sys.exit(f"deploy refused: {warehouse_id} is the shared warehouse")
    try:
        verify_named_warehouse(ctx, warehouse_id)
        space_warehouse = ctx.workspace().genie.get_space(space_id).warehouse_id
    except (DatabricksError, InfraError, ValueError) as err:
        sys.exit(f"deploy could not sign in: {err}")
    if space_warehouse == SHARED_WAREHOUSE_ID:
        sys.exit(
            f"deploy refused: Genie space {space_id} runs on {space_warehouse}, "
            "the shared warehouse"
        )
    if not args.key_check_only:
        deploy_all(ctx)
    try:
        sys.exit(key_check(ctx))
    except InfraError as err:
        sys.exit(f"key check could not connect: {err}")


if __name__ == "__main__":
    main()
