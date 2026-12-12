"""The deploy plan pharma-sf compile writes, the hash its deploy records, and the
read of that hash before an arm S run.

This module is in the agent package, not in pharma_eval.sf, because a run may
not import pharma_eval.sf.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from pharma_eval.agent.config import ConfigError
from pharma_semantic.databricks.snapshot import sha256
from pharma_settings import REPO_DIR

GOVERNANCE_SCRIPT = REPO_DIR / "infra" / "snowflake" / "snowflake_governance.sql"
LAYER_SCHEMA = "PHARMA_SEMANTIC"
# The role that reads the layer, held by the benchmark's service user alone, and
# the one statement by which arm S's session turns it on. The audit takes this
# text and no other.
LAYER_READER_ROLE = "PHARMA_LAYER_READER"  # infra/snowflake/snowflake_roles.sql
USE_LAYER_READER = f"USE SECONDARY ROLES {LAYER_READER_ROLE}"
PLAN_FILE = "deploy_plan.json"
SNAPSHOT_FILE = "snapshot.json"
Phase = Literal["build", "metadata", "governance"]
PHASES: tuple[Phase, ...] = ("build", "metadata", "governance")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Statement(_Frozen):
    """One SQL statement, without its closing semicolon."""

    phase: Phase
    file: str  # the .sql file that shows the statement
    name: str  # the object it writes
    sql: str


class DeployPlan(_Frozen):
    """The statements to run, in order: every build one, then metadata, then
    governance."""

    database: str
    as_of: str
    statements: tuple[Statement, ...]


def load_plan(path: Path) -> DeployPlan:
    return DeployPlan.model_validate_json(path.read_bytes())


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
    ("REVOKE ", "grants"),
)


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


def read_plan(plan_dir: Path, database: str) -> DeployPlan:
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
    return plan


class _DeployedSnapshot(_Frozen):
    parts: dict[str, str]
    layer_snapshot: str


def deployed_snapshot(plan_dir: Path, database: str) -> str:
    """The layer_snapshot of plan_dir's snapshot.json. It must be the one this
    plan and these policies give, else the deployed layer is another one."""
    expected = layer_snapshot(read_plan(plan_dir, database))
    path = plan_dir / SNAPSHOT_FILE
    try:
        found = _DeployedSnapshot.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if found.model_dump() != asdict(expected):
        raise ConfigError(
            f"{path} is not the snapshot of {plan_dir / PLAN_FILE}. Deploy again."
        )
    return found.layer_snapshot
