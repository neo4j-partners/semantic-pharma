"""The agent loop: the same manual tool-use loop for every arm."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pharma_eval.agent.cost import Usage
from pharma_eval.agent.llm import LLMClient, LLMContextTooLongError
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.records import CONTEXT_TOO_LONG
from pharma_semantic.shared.tool_contract import utc_timestamp

EXCERPT_CHARS = 150
# The Messages API's stop reason when the model ran out of context window while it
# was still writing. Like a prompt that is too long, the run cannot go on.
MODEL_CONTEXT_WINDOW_EXCEEDED = "model_context_window_exceeded"


def to_json(value: Any) -> str:
    """JSON for tool results. Dates and decimals from the drivers become strings."""
    return json.dumps(value, default=str)


@dataclass
class ToolCallLog:
    """One executed tool call, with the full C3 envelope."""

    step: int
    tool_use_id: str
    name: str
    input: Any
    started_at: str
    is_error: bool
    envelope: dict[str, Any]


@dataclass
class AgentRun:
    """Everything one loop produced. The runner turns it into a C4 record."""

    answer: str = ""
    stop_reason: str = ""
    model_turns: int = 0
    usage: Usage = field(default_factory=Usage)
    tool_calls: list[ToolCallLog] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    latency_s: float = 0.0


def _text(content: list[dict[str, Any]]) -> str:
    return "\n\n".join(b["text"] for b in content if b.get("type") == "text").strip()


def _reasoning(content: list[dict[str, Any]]) -> list[str]:
    return [b.get("thinking", "") for b in content if b.get("type") == "thinking"]


def run_agent(
    *,
    llm: LLMClient,
    registry: ToolRegistry,
    system: str,
    user: str,
    ctx: ToolContext,
    max_turns: int = 25,
    clock: Callable[[], float] = time.monotonic,
    tags: Mapping[str, str] | None = None,
    run: AgentRun | None = None,
) -> AgentRun:
    """Run the loop until the model stops, refuses, runs out of tokens or turns,
    or the conversation outgrows the context window.

    A conversation that outgrows the window ends with stop_reason
    context_too_long. The run keeps the usage of the turns before it, and its
    record counts as a completed, failed run. tags go on every model call, for
    usage tracking in the AI Gateway.

    run is the record the loop fills. A caller that passes one keeps the messages,
    tool calls and usage of the turns that finished before an error ended the loop.
    """
    run = AgentRun() if run is None else run
    run.messages.append({"role": "user", "content": user})
    started = clock()
    tools = registry.definitions()
    while True:
        if run.model_turns >= max_turns:
            run.stop_reason = "max_turns"
            break
        turn_started = clock()
        try:
            response = llm.create(
                system=system, messages=run.messages, tools=tools, tags=tags
            )
        except LLMContextTooLongError as exc:
            run.stop_reason = CONTEXT_TOO_LONG
            failed: dict[str, Any] = {"ts": utc_timestamp(), "type": "model_error"}
            failed |= {"step": run.model_turns + 1, "stop_reason": CONTEXT_TOO_LONG}
            run.events.append(failed | {"error": str(exc)})
            break
        run.model_turns += 1
        run.usage.add(response.usage)
        run.messages.append({"role": "assistant", "content": response.content})
        uses = [b for b in response.content if b.get("type") == "tool_use"]
        run.events.append(
            {
                "ts": utc_timestamp(),
                "type": "model",
                "step": run.model_turns,
                "stop_reason": response.stop_reason,
                "reasoning": _reasoning(response.content),
                "text": _text(response.content),
                "tool_calls": [
                    {"id": u["id"], "name": u["name"], "input": u.get("input")}
                    for u in uses
                ],
                "usage": response.usage.as_dict(),
                "elapsed_s": round(clock() - turn_started, 2),
            }
        )
        text = _text(response.content)
        if text:
            run.answer = text
        if response.stop_reason == MODEL_CONTEXT_WINDOW_EXCEEDED:
            run.stop_reason = CONTEXT_TOO_LONG
            break
        if response.stop_reason != "tool_use" or not uses:
            run.stop_reason = response.stop_reason or "unknown"
            break
        results = [_call(registry, ctx, run, use, clock) for use in uses]
        run.messages.append({"role": "user", "content": results})
    run.latency_s = round(clock() - started, 1)
    return run


def _call(
    registry: ToolRegistry,
    ctx: ToolContext,
    run: AgentRun,
    use: dict[str, Any],
    clock: Callable[[], float],
) -> dict[str, Any]:
    started_at = utc_timestamp()
    started = clock()
    # The log keeps to_dict(), the audit record with sql and shown. The model
    # gets model_view(), and so must any future resume or replay [arms-wire
    # rule 13, neo-layer-9 rule 31].
    result = registry.dispatch(use["name"], use.get("input"), ctx)
    envelope = result.to_dict()
    is_error = envelope.get("error") is not None
    content = to_json(result.model_view())
    call = (run.model_turns, use["id"], use["name"], use.get("input"), started_at)
    run.tool_calls.append(ToolCallLog(*call, is_error, envelope))
    event: dict[str, Any] = {"ts": utc_timestamp(), "type": "tool"}
    event |= {"step": run.model_turns, "tool": use["name"], "input": use.get("input")}
    event |= {"is_error": is_error, "result_excerpt": content[:EXCERPT_CHARS]}
    event |= {"result_chars": len(content), "elapsed_s": round(clock() - started, 2)}
    run.events.append(event)
    block: dict[str, Any] = {"type": "tool_result", "tool_use_id": use["id"]}
    block["content"] = content
    if is_error:
        block["is_error"] = True
    return block
