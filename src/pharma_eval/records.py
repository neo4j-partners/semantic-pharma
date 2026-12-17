"""Contract C4: the run record and the scores.csv column order.

The agent runner writes one ``RunRecord`` per run to ``runs.jsonl``. The scoring
pipeline reads those records and writes ``scores.csv`` in ``SCORES_COLUMNS``
order. The first 17 columns match the original experiment 1 file exactly.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, get_args

from pharma_semantic.shared.tool_contract import SAMPLE_TOOLS, Platform

# The stop_reason of a run whose conversation outgrew the model's context window.
# It is a completed run that scores 0, not an infra failure.
CONTEXT_TOO_LONG = "context_too_long"
# The stop reasons of a reply the model did not finish: it ran out of tokens, it
# refused, or it paused. Such a run has no complete answer to score.
CUT_OFF_STOPS = frozenset({"max_tokens", "refusal", "pause_turn"})
# The failed-run classes: infra error, context too long, cut-off reply, turn limit,
# empty answer.
FAILURES = ("F1", "F3", "F8", "F4", "F5")


class Arm(StrEnum):
    WAREHOUSE = "W"
    DATABRICKS = "D"
    NEO4J = "N"
    KNOWLEDGE = "K"
    GENIE = "G"
    SNOWFLAKE = "S"


# The arms B2 ran and reports on, and the arms each layer's setup serves.
B2_ARMS = (Arm.WAREHOUSE, Arm.DATABRICKS, Arm.NEO4J)
DATABRICKS_LAYER_ARMS = frozenset({Arm.DATABRICKS})
SNOWFLAKE_LAYER_ARMS = frozenset({Arm.SNOWFLAKE})
NEO4J_ARMS = frozenset({Arm.NEO4J})


# The warehouse a run read from. agent.config.WarehouseSource holds the same values,
# but config.py imports this module, so the record keeps its own type.
WarehouseName = Literal["databricks", "snowflake"]
WAREHOUSE_NAMES: tuple[WarehouseName, ...] = get_args(WarehouseName)


class Role(StrEnum):
    FIELD_SALES = "FIELD_SALES"
    COMP_ANALYST = "COMP_ANALYST"
    MARKET_ACCESS = "MARKET_ACCESS"
    SUPPLY_PLANNER = "SUPPLY_PLANNER"


ORIGINAL_SCORES_COLUMNS: tuple[str, ...] = ("question", "category", "agent", "run_id")
ORIGINAL_SCORES_COLUMNS += ("score", "verdict", "governance_violations")
ORIGINAL_SCORES_COLUMNS += ("warehouse_calls_checked", "blocked", "model_turns")
ORIGINAL_SCORES_COLUMNS += ("tool_calls", "sql_queries", "sql_errors", "cost_usd")
ORIGINAL_SCORES_COLUMNS += ("latency_s", "transcript", "raw")

NEW_SCORES_COLUMNS: tuple[str, ...] = ("model", "manifest_hash", "layer_snapshot")
NEW_SCORES_COLUMNS += ("warehouse_source",)
NEW_SCORES_COLUMNS += ("holdout", "genie_calls", "genie_sql_statements", "compute_usd")
NEW_SCORES_COLUMNS += ("batch", "replicate", "started_at", "fact_score", "strict")
NEW_SCORES_COLUMNS += ("policy_break", "over_refusal", "lookups", "failed_quotes")
NEW_SCORES_COLUMNS += ("route_recall", "decoy_use", "crossing", "failure")
NEW_SCORES_COLUMNS += ("cached_input_tokens", "uncached_input_tokens", "layer_calls")
NEW_SCORES_COLUMNS += ("first_data_turn", "genie_latency_s", "first_sql_ok")
NEW_SCORES_COLUMNS += ("sql_origins", "gov04_deprecated", "gov04_sandbox")
NEW_SCORES_COLUMNS += ("lenient_fact_score", "lenient_strict")
NEW_SCORES_COLUMNS += ("warehouse_calls_unchecked",)

SCORES_COLUMNS: tuple[str, ...] = ORIGINAL_SCORES_COLUMNS + NEW_SCORES_COLUMNS


@dataclass(frozen=True)
class ExecutedStatement:
    """One SQL statement that ran on a platform during a run."""

    platform: Platform
    sql: str
    principal: str
    started_at: str
    source: str  # "agent" for base or arm tools, "genie" for Genie-generated SQL
    rows_returned: int | None = None
    error: str | None = None
    # The tool that issued the statement. Records written before the field existed
    # read as "", which counts as the agent's own statement.
    tool: str = ""
    # The model turn of the tool call that sent it. Older records read as 0.
    turn: int = 0

    @property
    def agent_written(self) -> bool:
        """False for the sample rows the harness reads for describe_table."""
        return self.tool not in SAMPLE_TOOLS


@dataclass(frozen=True)
class ToolUse:
    """One tool call of a run: the tool, the model turn that called it and
    whether its result was an error."""

    tool: str
    turn: int
    # Records written before the field existed read as False.
    is_error: bool = False


@dataclass
class RunRecord:
    """One agent run of one question by one arm. Serialized as one JSONL line."""

    run_id: str
    batch: str
    arm: Arm
    question_id: str
    category: str
    role: Role
    replicate: int
    holdout: bool
    model: str
    manifest_hash: str
    layer_snapshot: str
    started_at: str
    latency_s: float
    model_turns: int
    tool_calls: int
    sql_queries: int
    sql_errors: int
    genie_calls: int
    genie_sql_statements: int
    cost_usd: float
    compute_usd: float | None
    final_answer: str
    transcript_path: str
    raw_path: str
    executed_sql: list[ExecutedStatement] = field(default_factory=list)
    infra_error: str | None = None
    # harness.yaml fabric.auth: azure_cli or service_principal. In azure_cli mode
    # every Fabric statement ran as the operator's az login, whatever the
    # principal in executed_sql says. Records written before the field existed
    # read as service_principal.
    fabric_auth: str = "service_principal"
    # Why the agent loop ended: end_turn, max_turns, max_tokens, context_too_long,
    # infra_error and so on. Records written before the field existed read as "".
    stop_reason: str = ""
    # Model input tokens read from the prompt cache. Older records read as 0.
    cached_input_tokens: int = 0
    # Plain input tokens plus cache writes. Older records read as 0.
    uncached_input_tokens: int = 0
    # Summed seconds of the run's genie_ask calls. Older records read as 0.
    genie_latency_s: float = 0.0
    # Each tool call, in call order. Older records read as ().
    tool_uses: tuple[ToolUse, ...] = ()
    # The warehouse the run read from. Records written before the field existed
    # read as databricks.
    warehouse_source: WarehouseName = "databricks"

    @property
    def context_too_long(self) -> bool:
        """True for a completed run that outgrew the context window."""
        return self.infra_error is None and self.stop_reason == CONTEXT_TOO_LONG

    @property
    def cut_off(self) -> bool:
        """True for a completed run whose last reply the model did not finish."""
        return self.infra_error is None and self.stop_reason in CUT_OFF_STOPS

    @property
    def failure(self) -> str:
        """The first class in FAILURES that fits the run's last attempt, or ""."""
        turns, empty = self.stop_reason == "max_turns", not self.final_answer.strip()
        fits = (self.infra_error, self.context_too_long, self.cut_off, turns, empty)
        return next((f for f, fit in zip(FAILURES, fits, strict=True) if fit), "")

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunRecord:
        statements = [
            ExecutedStatement(**{**s, "platform": Platform(s["platform"])})
            for s in data.get("executed_sql", [])
        ]
        enums = {"arm": Arm(data["arm"]), "role": Role(data["role"])}
        uses = tuple(ToolUse(**u) for u in data.get("tool_uses", ()))
        if data.get("warehouse_source", "databricks") not in WAREHOUSE_NAMES:
            raise ValueError(f"unknown warehouse_source {data['warehouse_source']!r}")
        return cls(**data | enums | {"executed_sql": statements, "tool_uses": uses})


def read_runs(path: Path) -> list[RunRecord]:
    """Read every record from a ``runs.jsonl`` file."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [RunRecord.from_dict(json.loads(line)) for line in lines if line.strip()]


def append_run(path: Path, record: RunRecord) -> None:
    """Append one record to a ``runs.jsonl`` file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(record.to_json() + "\n")
