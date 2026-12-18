"""Trusted attempt context and the public payload shared by tools and the graph."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

from langchain_core.messages import AIMessage
from langchain_core.messages.ai import UsageMetadata
from pydantic import BaseModel, JsonValue

from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.tool_contract import Platform, utc_timestamp
from pharma_settings.roles import Role

type Arm = Literal["W", "K", "D", "N", "G", "S"]


def validate_arm(arm: str, warehouse: str) -> None:
    """Reject unqualified arms, including N on Snowflake."""
    if warehouse == Platform.DATABRICKS and arm in ("W", "K", "D", "N", "G"):
        return
    if warehouse == Platform.SNOWFLAKE and arm in ("W", "K", "S"):
        return
    raise ValueError("unsupported arm for warehouse")


@dataclass(frozen=True)
class AttemptContext:
    """Trusted values injected into tools, never supplied as tool arguments."""

    run_id: str
    role: str
    purposes: tuple[str, ...]
    warehouse: str
    principal: str
    attempt_id: str
    arm: Arm
    question_id: str
    experiment_id: str = "offline"

    def validate(self) -> None:
        """Check trusted fields before inference and independent tool invocation."""
        validate_arm(self.arm, self.warehouse)
        Role(self.role)
        if not isinstance(self.purposes, tuple) or not all(
            isinstance(value, str) and value.strip()
            for value in (
                self.run_id,
                self.principal,
                self.attempt_id,
                self.question_id,
                self.experiment_id,
                *self.purposes,
            )
        ):
            raise ValueError("invalid attempt context")


class StatementEvidence(TypedDict):
    """One ordered observation. Preserve repeats and absent platform identifiers."""

    sql: str | None
    # Snowflake history uses the submitted '?' template, never bound values.
    submitted_sql: NotRequired[str]
    statement_id: str | None
    started_at: str
    status: Literal["success", "failed", "blocked", "missing"]
    rows_returned: NotRequired[int]
    error: NotRequired[str]


class GenieEvidence(TypedDict):
    """Restricted Genie Chat identifiers and last observed message state."""

    space_id: str
    conversation_id: str | None
    message_id: str | None
    message_status: str | None
    attachment_ids: list[str | None]


class ToolEvidence(TypedDict):
    """Restricted native ToolMessage artifact, never forwarded to the model."""

    run_id: str
    role: str
    purposes: list[str]
    warehouse: str
    principal: str
    attempt_id: str
    arm: Arm
    question_id: str
    experiment_id: str
    tool_call_id: str
    started_at: str
    status: Literal["success", "failed", "blocked"]
    truncated: bool
    statements: list[StatementEvidence]
    genie: NotRequired[GenieEvidence]
    # An empty P7 result alone cannot distinguish a graph lookup from a read.
    reference_source: NotRequired[Literal["graph", "warehouse"]]


type TerminalStatus = Literal["cutoff", "refusal", "context_overflow"]
type AttemptStatus = (
    TerminalStatus
    | Literal[
        "answered",
        "interrupted",
        "infra_error",
        "turn_limit",
        "empty",
        "failed",
    ]
)

TERMINAL_REASONS: Mapping[str, TerminalStatus] = {
    "refusal": "refusal",
    "content_filter": "refusal",
    "model_context_window_exceeded": "context_overflow",
    "length": "cutoff",
    "max_tokens": "cutoff",
    "max_output_tokens": "cutoff",
    "pause_turn": "cutoff",
    "incomplete": "cutoff",
}


def terminal_stop(message: AIMessage) -> tuple[TerminalStatus, str] | None:
    """Keep the specific stop reason for replay, without logging refusal text."""
    meta = message.response_metadata
    details = meta.get("incomplete_details")
    for reason in (
        meta.get("stop_reason"),
        meta.get("finish_reason"),
        details.get("reason") if isinstance(details, dict) else None,
    ):
        if isinstance(reason, str) and reason in TERMINAL_REASONS:
            return TERMINAL_REASONS[reason], reason
    if message.additional_kwargs.get("refusal") or any(
        block["type"] == "refusal" for block in message.content_blocks
    ):
        return "refusal", "refusal"
    if meta.get("status") == "incomplete":
        return "cutoff", "incomplete"
    return None


@dataclass(frozen=True)
class AttemptResult:
    """Evidence produced by this invocation only. Join segments by attempt_id."""

    attempt_id: str
    trace_id: str
    status: AttemptStatus
    answer: str | None
    artifacts: tuple[ToolEvidence, ...]
    usage: tuple[UsageMetadata | None, ...]
    checkpoint_id: str
    previous_trace_id: str | None


class ToolInfraError(InfraError):
    """A terminal tool failure with restricted evidence for reconciliation."""

    def __init__(self, evidence: ToolEvidence) -> None:
        super().__init__("Tool infrastructure failure.")
        evidence["status"] = "failed"
        self.evidence = evidence


def new_evidence(
    context: AttemptContext,
    tool_call_id: str | None,
    *,
    arm: str,
    platform: Platform,
    principal: Principal,
) -> ToolEvidence:
    """Bind a tool call to the authorized identity without copying credentials."""
    context.validate()
    if (
        context.arm != arm
        or context.role != principal.role.value
        or context.principal != principal.name
        or context.warehouse != platform.value
        or not tool_call_id
        or not tool_call_id.strip()
    ):
        raise ValueError("invalid attempt context for tool access")
    return ToolEvidence(
        run_id=context.run_id,
        role=context.role,
        purposes=list(context.purposes),
        warehouse=context.warehouse,
        principal=context.principal,
        attempt_id=context.attempt_id,
        arm=context.arm,
        question_id=context.question_id,
        experiment_id=context.experiment_id,
        tool_call_id=tool_call_id,
        started_at=utc_timestamp(),
        status="success",
        truncated=False,
        statements=[],
    )


class PublicStatement(BaseModel, strict=True, extra="forbid"):
    sql: str


class PublicMeta(BaseModel, strict=True, extra="forbid"):
    truncated: bool
    sql: list[PublicStatement]


class PublicToolResult(
    BaseModel, strict=True, extra="forbid", hide_input_in_errors=True
):
    """Tool authors supply public SQL and controlled error text only."""

    result: JsonValue
    meta: PublicMeta
    error: str | None = None
