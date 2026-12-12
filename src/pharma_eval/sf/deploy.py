"""pharma-sf deploy: run the compiled Snowflake layer [snowflake.md step 7.2].

The plan's build statements run first, then its metadata, then governance. In
governance the two policies are attached again before the plan's grants. Every
statement is safe to run again. None of this SQL has run on Snowflake.

snapshot.json holds the arm S hash. It is computed from the SQL the deploy sends,
not read back from Snowflake. The deploy does not run snowflake_governance.sql,
which holds the policy bodies, so those are hashed from the script's text. An
edited body that the operator has not run changes the hash while the live policy
stays old.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from pydantic import ValidationError

from pharma_eval.agent.config import ConfigError, Principal
from pharma_eval.agent.snowflake_preflight import TIMEOUT_S
from pharma_eval.agent.sql_backends import SqlBackend, SqlExecutionError
from pharma_eval.sf.plan import PHASES, PLAN_FILE, DeployPlan, Statement, load_plan
from pharma_semantic.databricks.artifacts import dump_json
from pharma_semantic.databricks.snapshot import sha256
from pharma_settings import REPO_DIR

GOVERNANCE_SCRIPT = REPO_DIR / "infra" / "snowflake" / "snowflake_governance.sql"
SNAPSHOT_FILE = "snapshot.json"
_MAX_ROWS = 1  # each statement answers with one status row

# How a statement of the plan starts, and the snapshot part that hashes it.
_KINDS = (
    ("CREATE SCHEMA ", "schema"),
    ("CREATE OR REPLACE TABLE ", "reference_tables"),
    ("INSERT INTO ", "reference_tables"),
    ("CREATE OR REPLACE VIEW ", "views"),
    ("CREATE OR REPLACE SEMANTIC VIEW ", "views"),
    ("CREATE OR REPLACE FUNCTION ", "functions"),
    ("COMMENT ON ", "comments"),
    ("CREATE TAG ", "tags"),
    ("ALTER TABLE ", "tags"),  # SET TAG is the only ALTER TABLE a plan holds
    ("GRANT ", "grants"),
)


class DeployError(Exception):
    """A statement of the deploy failed."""


@dataclass(frozen=True)
class Snapshot:
    parts: Mapping[str, str]
    layer_snapshot: str


def attach_statements(database: str) -> tuple[Statement, ...]:
    """The four statements of snowflake_governance.sql that attach the policies,
    for this database. A reload drops them, so each deploy sends them again."""
    policies = f'"{database}"."GOVERNANCE"'
    pathpt = f'ALTER TABLE "{database}"."RAW_3P"."PATHPT_LVL" MODIFY COLUMN "PAT_KEY"'
    ic_goal = f'ALTER TABLE "{database}"."CORE"."IC_GOAL"'
    mask = f'SET MASKING POLICY {policies}."GOV_MASK_POL_PHI_02"'
    row = f'ADD ROW ACCESS POLICY {policies}."GOV_FILTER_POL_IC_03" ON ("REP_ID")'
    pat_key = f"{database}.RAW_3P.PATHPT_LVL.PAT_KEY"
    goals = f"{database}.CORE.IC_GOAL"
    return tuple(
        Statement(phase="governance", file=GOVERNANCE_SCRIPT.name, name=name, sql=sql)
        for name, sql in (
            (pat_key, f"{pathpt} UNSET MASKING POLICY"),
            (pat_key, f"{pathpt} {mask}"),
            (goals, f"{ic_goal} DROP ALL ROW ACCESS POLICIES"),
            (goals, f"{ic_goal} {row}"),
        )
    )


def _part(statement: Statement) -> str:
    for prefix, part in _KINDS:
        if statement.sql.startswith(prefix):
            return part
    raise ConfigError(f"{statement.name}: the plan has a statement of an unknown kind")


def layer_snapshot(plan: DeployPlan) -> Snapshot:
    """A hash per kind of object, and one over those hashes."""
    found: dict[str, list[str]] = {part: [] for _, part in _KINDS}
    for statement in plan.statements:
        found[_part(statement)].append(statement.sql)
    if empty := [part for part, sql in found.items() if not sql]:
        raise ConfigError(f"the plan has no statements for {', '.join(empty)}")
    try:
        bodies = GOVERNANCE_SCRIPT.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {GOVERNANCE_SCRIPT}: {exc}") from exc
    found["policies"] = [s.sql for s in attach_statements(plan.database)] + [bodies]
    parts = {part: sha256(sql) for part, sql in found.items()}
    return Snapshot(parts, f"sha256:{sha256(parts)}")


@dataclass(frozen=True)
class Prepared:
    """A plan that passed every offline check, and the hash its deploy records."""

    plan_dir: Path
    plan: DeployPlan
    snapshot: Snapshot


def prepare(plan_dir: Path, database: str) -> Prepared:
    """The plan in plan_dir, which must be compiled for this database."""
    path = plan_dir / PLAN_FILE
    try:
        plan = load_plan(path)
    except (OSError, ValidationError) as exc:
        raise ConfigError(f"cannot read the plan {path}: {exc}") from exc
    if plan.database != database:
        raise ConfigError(
            f"{path} is compiled for {plan.database}, and SNOWFLAKE_DATABASE is "
            f"{database}. Compile again."
        )
    return Prepared(plan_dir, plan, layer_snapshot(plan))


def run_deploy(prepared: Prepared, backend: SqlBackend, principal: Principal) -> None:
    """Run every statement in phase order, then write snapshot.json. A deploy that
    stops early leaves no snapshot.json."""
    plan = prepared.plan
    statements = (*attach_statements(plan.database), *plan.statements)
    target = prepared.plan_dir / SNAPSHOT_FILE
    target.unlink(missing_ok=True)
    # The sort is stable, so the attaches stay ahead of the plan's grants.
    for statement in sorted(statements, key=lambda s: PHASES.index(s.phase)):
        try:
            backend.execute(statement.sql, principal, _MAX_ROWS, TIMEOUT_S)
        except SqlExecutionError as exc:
            raise DeployError(
                f"{statement.phase} {statement.name} failed: {exc}"
            ) from exc
    target.write_text(dump_json(asdict(prepared.snapshot)), encoding="utf-8")
