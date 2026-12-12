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

from dataclasses import asdict, dataclass
from pathlib import Path

from pharma_eval.agent.config import Principal
from pharma_eval.agent.sf_plan import (
    PHASES,
    SNAPSHOT_FILE,
    DeployPlan,
    Snapshot,
    attach_statements,
    layer_snapshot,
    read_plan,
)
from pharma_eval.agent.snowflake_preflight import TIMEOUT_S
from pharma_eval.agent.sql_backends import SqlBackend, SqlExecutionError
from pharma_semantic.databricks.artifacts import dump_json

_MAX_ROWS = 1  # each statement answers with one status row


class DeployError(Exception):
    """A statement of the deploy failed."""


@dataclass(frozen=True)
class Prepared:
    """A plan that passed every offline check, and the hash its deploy records."""

    plan_dir: Path
    plan: DeployPlan
    snapshot: Snapshot


def prepare(plan_dir: Path, database: str) -> Prepared:
    """The plan in plan_dir, which must be compiled for this database."""
    plan = read_plan(plan_dir, database)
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
