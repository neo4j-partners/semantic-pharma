"""Trusted attempt context and the public payload shared by tools and the graph."""

from dataclasses import dataclass

from pydantic import BaseModel, JsonValue


@dataclass(frozen=True)
class AttemptContext:
    """Trusted values injected into tools, never supplied as tool arguments."""

    run_id: str
    role: str
    purpose: str
    warehouse: str
    principal: str
    attempt_id: str
    experiment_id: str = "offline"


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
