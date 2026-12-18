"""One synchronous, checkpointed candidate conversation per attempt."""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    ModelCallLimitMiddleware,
    ModelRequest,
    ModelResponse,
    ToolCallLimitMiddleware,
    after_model,
    wrap_model_call,
)
from langchain.agents.middleware.types import (
    AgentState,
    InputAgentState,
    OutputAgentState,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from pydantic import ValidationError

from pharma_eval.tool_context import (
    AttemptContext,
    PublicMeta,
    PublicToolResult,
    terminal_stop,
)

if TYPE_CHECKING:
    from pharma_eval.arms import ArmInputs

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


@after_model(can_jump_to=["end"])
def _stop_before_tools(
    state: AgentState[Any], runtime: Runtime[AttemptContext]
) -> dict[str, str] | None:
    message = state["messages"][-1]
    if isinstance(message, AIMessage) and terminal_stop(message):
        return {"jump_to": "end"}
    return None


def build_agent(  # noqa: PLR0913
    model: BaseChatModel,
    *,
    inputs: "ArmInputs",
    checkpointer: BaseCheckpointSaver[Any],
    thread_limit: int,
    single_tool: bool = False,
    model_middleware: AgentMiddleware[AgentState[Any], AttemptContext] | None = None,
    middleware_digest: str | None = None,
) -> CandidateAgent:
    """Build a free-form agent. Tool and model limits are independent.

    A pilot must also set thread_limit=2 and enforce spend and retry limits
    at the service boundaries. single_tool restricts only tool requests.
    When supplying model middleware, pin the SHA-256 digest of its trusted,
    versioned, secret-free policy settings. Update it on every policy change.
    """
    if thread_limit < 1:
        raise ValueError("thread_limit must be positive")
    if (model_middleware is None) != (middleware_digest is None):
        raise ValueError("Supply model_middleware and middleware_digest together")
    if middleware_digest is not None and (
        not isinstance(middleware_digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", middleware_digest)
    ):
        raise ValueError("middleware_digest must be a lowercase SHA-256 hex digest")

    @wrap_model_call
    def _model_view(
        request: ModelRequest[AttemptContext],
        handler: Callable[[ModelRequest[AttemptContext]], ModelResponse],
    ) -> ModelResponse:
        """Check the bound identity before exposing the prompt, including on resume."""
        inputs.validate(request.runtime.context)
        return handler(
            request.override(
                messages=[
                    _public_message(m) if isinstance(m, ToolMessage) else m
                    for m in request.messages
                ]
            )
        )

    middleware: list[AgentMiddleware[Any, AttemptContext]] = [
        _stop_before_tools,
        ModelCallLimitMiddleware(thread_limit=thread_limit, exit_behavior="error"),
        _model_view,
    ]
    if model_middleware is not None:
        middleware.append(model_middleware)
    if single_tool:
        # The native error path rejects the entire turn before dispatch. The
        # "end" path would inject an assistant message that resembles an answer.
        middleware.append(
            ToolCallLimitMiddleware(thread_limit=1, exit_behavior="error")
        )

    agent = create_agent(
        model,
        tools=inputs.tools,
        system_prompt=inputs.system_prompt,
        context_schema=AttemptContext,
        checkpointer=checkpointer,
        middleware=middleware,
    )

    # Only non-secret model identity belongs in the checkpoint fingerprint.
    binding: list[object] = [
        inputs.system_prompt,
        inputs.tools_digest,
        inputs.knowledge_digest,
        type(model).__module__,
        type(model).__qualname__,
        getattr(model, "model_name", None),
        getattr(model, "model", None),
        thread_limit,
    ]
    if single_tool:
        binding.append({"single_tool": True})
    if model_middleware is not None:
        binding.append(
            {
                "model_middleware": model_middleware.name,
                "middleware_digest": middleware_digest,
            }
        )
    return agent.with_config(
        recursion_limit=5 * thread_limit + 10,
        metadata={"binding": hashlib.sha256(json.dumps(binding).encode()).hexdigest()},
    )


def attempt_config(
    agent: CandidateAgent,
    *,
    question: str | None,
    context: AttemptContext,
    trace_id: str | None = None,
    resume_checkpoint: str | None = None,
) -> RunnableConfig:
    """Validate before opening a new segment. Never fork an old checkpoint."""
    context.validate()
    config: RunnableConfig = {
        "max_concurrency": 1,
        "configurable": {"thread_id": context.attempt_id},
    }
    checkpoint = agent.get_state(config)
    identity = hashlib.sha256(
        json.dumps(
            [asdict(context), (agent.config or {}).get("metadata")], sort_keys=True
        ).encode()
    ).hexdigest()
    if question is not None:
        if checkpoint.metadata is not None:
            raise ValueError("Attempt already exists")
    elif checkpoint.metadata is None:
        raise ValueError("Attempt checkpoint is missing")
    elif checkpoint.metadata.get("attempt_identity") != identity:
        raise ValueError("Attempt or composed arm identity mismatch")
    elif not checkpoint.next:
        raise ValueError("Attempt already completed")
    elif (checkpoint.metadata.get("segment_trace") or trace_id) and (
        not resume_checkpoint
        or checkpoint.config["configurable"]["checkpoint_id"] != resume_checkpoint
        or any(task.error or task.interrupts for task in checkpoint.tasks)
    ):
        raise ValueError("Attempt requires reconciliation")

    config["metadata"] = {"attempt_identity": identity, "segment_trace": trace_id}
    return config


def invoke_candidate(
    agent: CandidateAgent,
    *,
    question: str | None,
    context: AttemptContext,
) -> OutputAgentState[Any]:
    """Low-level invocation for untraced conversations only."""
    config = attempt_config(agent, question=question, context=context)
    state = agent.invoke(
        {"messages": [HumanMessage(question)]} if question is not None else None,
        config=config,
        context=context,
    )
    return cast(OutputAgentState[Any], state)
