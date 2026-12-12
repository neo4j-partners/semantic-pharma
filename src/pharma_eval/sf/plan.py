"""The deploy plan pharma-sf compile writes and pharma-sf deploy reads."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

PLAN_FILE = "deploy_plan.json"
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
