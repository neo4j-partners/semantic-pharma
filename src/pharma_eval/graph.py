"""One synchronous, checkpointed candidate conversation per attempt."""

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelRequest,
    ModelResponse,
    wrap_model_call,
)
from langchain.agents.middleware.types import (
    AgentState,
    InputAgentState,
    OutputAgentState,
)
from langchain.tools import BaseTool
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from pydantic import ValidationError

from pharma_eval.tool_context import AttemptContext, PublicMeta, PublicToolResult

type CandidateAgent = CompiledStateGraph[
    AgentState[Any], AttemptContext, InputAgentState, OutputAgentState[Any]
]


def _public_message(message: ToolMessage) -> ToolMessage:
    if not isinstance(message.content, str):
        raise TypeError("Expected a JSON tool result")
    try:
        public = PublicToolResult.model_validate_json(message.content)
    except ValidationError as exc:
        # ToolNode emits plain text for invalid arguments and unknown tools.
        # Never relax validation for a structured payload.
        if (
            message.status != "error"
            or exc.errors(include_input=False)[0]["type"] != "json_invalid"
        ):
            raise
        public = PublicToolResult(
            result=None,
            meta=PublicMeta(truncated=False, sql=[]),
            error="Invalid tool call",
        )
    return ToolMessage(
        content=public.model_dump_json(exclude_unset=True),
        tool_call_id=message.tool_call_id,
        name=message.name,
        status=message.status,
    )


@wrap_model_call
def _model_view(
    request: ModelRequest[AttemptContext],
    handler: Callable[[ModelRequest[AttemptContext]], ModelResponse],
) -> ModelResponse:
    """Keep complete native tool messages in state for restricted audit."""
    return handler(
        request.override(
            messages=[
                _public_message(m) if isinstance(m, ToolMessage) else m
                for m in request.messages
            ]
        )
    )


def build_agent(
    model: BaseChatModel,
    *,
    tools: Sequence[BaseTool],
    system_prompt: str,
    checkpointer: BaseCheckpointSaver[Any],
    thread_limit: int,
) -> CandidateAgent:
    """Build a free-form answering agent with a persistent model-turn limit."""
    if thread_limit < 1:
        raise ValueError("thread_limit must be positive")
    return create_agent(
        model,
        tools=tools,
        system_prompt=system_prompt,
        context_schema=AttemptContext,
        checkpointer=checkpointer,
        middleware=[
            ModelCallLimitMiddleware(thread_limit=thread_limit, exit_behavior="error"),  # type: ignore[list-item]  # Adds counters to AgentState.
            _model_view,
        ],
    )


def invoke_candidate(
    agent: CandidateAgent,
    *,
    question: str | None,
    context: AttemptContext,
) -> OutputAgentState[Any]:
    """Start an attempt with its question or resume its checkpoint with None."""
    if not context.attempt_id.strip():
        raise ValueError("An attempt ID is required")
    if not context.experiment_id.strip():
        raise ValueError("An experiment ID is required")
    config: RunnableConfig = {
        "max_concurrency": 1,
        "configurable": {"thread_id": context.attempt_id},
    }
    checkpoint = agent.get_state(config)
    identity = hashlib.sha256(
        json.dumps(asdict(context), sort_keys=True).encode()
    ).hexdigest()
    if question is not None:
        if checkpoint.metadata is not None:
            raise ValueError("Attempt already exists")
    elif checkpoint.metadata is None:
        raise ValueError("Attempt checkpoint is missing")
    elif checkpoint.metadata.get("attempt_identity") != identity:
        raise ValueError("Attempt identity mismatch")
    elif not checkpoint.next:
        raise ValueError("Attempt already completed")

    config["metadata"] = {"attempt_identity": identity}
    state = agent.invoke(
        {"messages": [HumanMessage(question)]} if question is not None else None,
        config=config,
        context=context,
    )
    return cast(OutputAgentState[Any], state)
