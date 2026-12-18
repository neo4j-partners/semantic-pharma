"""One checkpointed attempt segment per restricted MLflow trace."""

import json
from typing import Literal
from uuid import UUID

import mlflow
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import (
    ContextOverflowError,
    ModelConnectionError,
    ModelRateLimitError,
    ModelRefusalError,
    ModelTimeoutError,
)
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, LLMResult
from mlflow.entities import LiveSpan, Trace
from pydantic import TypeAdapter

from pharma_eval.graph import CandidateAgent, attempt_config, terminal_stop
from pharma_eval.tool_context import (
    AttemptContext,
    AttemptResult,
    AttemptStatus,
    ToolEvidence,
    ToolInfraError,
)
from pharma_eval.warehouse.errors import is_infra_failure


def run_attempt(
    agent: CandidateAgent,
    *,
    question: str | None,
    context: AttemptContext,
    resume_from: str | None = None,
    pause: Literal["before_model", "after_tools"] | None = None,
) -> AttemptResult:
    """Run one segment with exclusive ownership of context.attempt_id.

    The caller supplies the frozen manifest digest as context.experiment_id,
    a restricted tracking store and an independent thread per fresh retry.
    Only explicit static pauses may continue. Reconcile uncertain spend first.
    """
    if (question is None) != (resume_from is not None):
        raise ValueError("Continuation requires the interrupted trace and no new input")
    if mlflow.get_current_active_span() is not None:
        raise ValueError("Attempt requires its own root trace")
    checkpoint = _resume(agent, context, resume_from)
    config = attempt_config(
        agent,
        question=question,
        context=context,
        trace_id=resume_from,
        resume_checkpoint=checkpoint,
    )
    tags = {
        "manifest": context.experiment_id,
        "run_id": context.run_id,
        "attempt_id": context.attempt_id,
        "question_id": context.question_id,
        "arm": context.arm,
        "warehouse": context.warehouse,
    }
    with mlflow.start_span(name="attempt") as span:
        if not span.trace_id:
            raise RuntimeError("Tracing unavailable")
        if resume_from is not None:
            # Consume the interruption before inference. Even a hard crash after
            # dispatch must leave the previous trace ineligible for reuse.
            mlflow.MlflowClient().set_trace_tag(
                resume_from, "continued_by", span.trace_id
            )
            if _trace(resume_from).info.tags.get("continued_by") != span.trace_id:
                raise ValueError("Continuation requires reconciliation")
        events = _Events(span)
        config["callbacks"] = [events]
        config["metadata"]["segment_trace"] = span.trace_id
        mlflow.update_current_trace(tags=tags)
        span.set_inputs({"question": question, "previous_trace_id": resume_from})
        answer = None
        try:
            agent.invoke(
                {"messages": [HumanMessage(question)]}
                if question is not None
                else None,
                config=config,
                context=context,
                durability="sync",
                interrupt_before=["model"] if pause == "before_model" else None,
                interrupt_after=["tools"] if pause == "after_tools" else None,
            )
        except Exception as exc:  # noqa: BLE001
            # Preserve evidence without exporting raw driver/model exceptions.
            status = _failure(exc)
            span.set_attribute("failure_type", type(exc).__name__)
            span.set_status("ERROR")
            current = agent.get_state(config)
        else:
            current = agent.get_state(config)
            status, answer = (
                ("interrupted", None)
                if current.next
                else _answer(current.values["messages"][-1])
            )
        result = AttemptResult(
            context.attempt_id,
            span.trace_id,
            status,
            answer,
            tuple(events.artifacts),
            tuple(events.usage),
            current.config["configurable"]["checkpoint_id"],
            resume_from,
        )
        span.set_outputs(_RESULT.dump_python(result, mode="json"))
    if _read(_trace(result.trace_id)) != result:
        raise ValueError("Incomplete saved attempt evidence")
    return result


_RESULT = TypeAdapter(AttemptResult)


def _trace(trace_id: str) -> Trace:
    mlflow.flush_trace_async_logging()
    trace = mlflow.get_trace(trace_id)
    if (
        not isinstance(trace, Trace)
        or not trace.data.spans
        or trace.data.spans[0].name != "attempt"
    ):
        raise ValueError("Missing attempt trace")
    return trace


def _read(trace: Trace) -> AttemptResult:
    return _RESULT.validate_json(json.dumps(trace.data.spans[0].outputs), strict=True)


def _resume(
    agent: CandidateAgent, context: AttemptContext, previous: str | None
) -> str | None:
    if previous is None:
        return None
    state = agent.get_state({"configurable": {"thread_id": context.attempt_id}})
    trace = _trace(previous)
    record = _read(trace)
    if record.status != "interrupted" or trace.info.state != "OK":
        raise ValueError("Attempt requires reconciliation")
    _verify_calls(trace, record, state.values["messages"])
    if (
        not state.metadata
        or state.metadata.get("segment_trace") != previous
        or "continued_by" in trace.info.tags
        or record.attempt_id != context.attempt_id
        or record.trace_id != previous
        or None in record.usage
        or any(
            stmt["status"] == "missing"
            or (stmt["status"] != "blocked" and not stmt["statement_id"])
            for artifact in record.artifacts
            for stmt in artifact["statements"]
        )
    ):
        raise ValueError("Attempt requires reconciliation")
    return record.checkpoint_id


def _verify_calls(
    trace: Trace, record: AttemptResult, messages: list[BaseMessage]
) -> None:
    """Match this segment against both the saved spans and the native state."""
    turns = trace.search_spans(name="model")
    calls = [uid for turn in turns for uid in turn.outputs["tool_call_ids"]]
    if len(turns) != len(record.usage) or calls != [
        artifact["tool_call_id"] for artifact in record.artifacts
    ]:
        raise ValueError("Incomplete external calls require reconciliation")
    if record.previous_trace_id is None:
        segment = messages
    else:
        # Each completed turn contributes one AIMessage and its tool replies.
        count = len(turns) + len(calls)
        segment = messages[-count:] if count else []
    usage = tuple(m.usage_metadata for m in segment if isinstance(m, AIMessage))
    artifacts = tuple(m.artifact for m in segment if isinstance(m, ToolMessage))
    if usage != record.usage or artifacts != record.artifacts:
        raise ValueError("Checkpoint evidence requires reconciliation")


class _Events(BaseCallbackHandler):
    """Observe completed calls even when another tool in that turn fails."""

    raise_error = True

    def __init__(self, parent: LiveSpan) -> None:
        self.parent = parent
        self.turns: dict[UUID, LiveSpan] = {}
        self.artifacts: list[ToolEvidence] = []
        self.usage: list[UsageMetadata | None] = []

    def on_tool_end(self, output: object, **kwargs: object) -> None:
        if isinstance(output, ToolMessage) and output.artifact is not None:
            self.artifacts.append(
                _EVIDENCE.validate_python(output.artifact, strict=True)
            )

    def on_tool_error(self, error: BaseException, **kwargs: object) -> None:
        if isinstance(error, ToolInfraError):
            self.artifacts.append(
                _EVIDENCE.validate_python(error.evidence, strict=True)
            )

    def on_chat_model_start(
        self,
        serialized: object,
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        **kwargs: object,
    ) -> None:
        self.turns[run_id] = mlflow.start_span_no_context(
            name="model",
            span_type="LLM",
            parent_span=self.parent,
            inputs={"call_id": str(run_id), "message_count": len(messages[0])},
        )

    def on_llm_end(
        self, response: LLMResult, *, run_id: UUID, **kwargs: object
    ) -> None:
        generation = response.generations[0][0]
        if not isinstance(generation, ChatGeneration) or not isinstance(
            generation.message, AIMessage
        ):
            raise TypeError("Expected chat generation")
        message = generation.message
        stop = terminal_stop(message)
        usage = message.usage_metadata
        self.usage.append(usage)
        self.turns.pop(run_id).end(
            outputs={
                **({"stop_reason": stop[1]} if stop else {}),
                "message_id": message.id,
                "tool_call_ids": [call["id"] for call in message.tool_calls],
            },
            attributes={"mlflow.chat.tokenUsage": usage} if usage is not None else None,
        )

    def on_llm_error(
        self, error: BaseException, *, run_id: UUID, **kwargs: object
    ) -> None:
        self.usage.append(None)
        self.turns.pop(run_id).end(
            status="ERROR", outputs={"failure_type": type(error).__name__}
        )


_EVIDENCE = TypeAdapter(ToolEvidence)


def _failure(error: Exception) -> AttemptStatus:
    if isinstance(error, ModelCallLimitExceededError):
        return "turn_limit"
    if isinstance(error, ContextOverflowError):
        return "context_overflow"
    if isinstance(error, ModelRefusalError):
        return "refusal"
    if isinstance(
        error, (ModelConnectionError, ModelTimeoutError, ModelRateLimitError)
    ) or is_infra_failure(error):
        return "infra_error"
    return "failed"


def _answer(message: object) -> tuple[AttemptStatus, str | None]:
    if not isinstance(message, AIMessage):
        return "failed", None
    if stop := terminal_stop(message):
        return stop[0], None
    if message.invalid_tool_calls or message.tool_calls:
        return "failed", None
    if not message.text.strip():
        return "empty", None
    return "answered", str(message.text)
