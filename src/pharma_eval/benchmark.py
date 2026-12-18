"""Checkpointed sections and restricted MLflow attempt segments."""

import fcntl
import hashlib
import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Executor, Future, wait
from contextlib import closing, contextmanager
from contextvars import Context
from dataclasses import dataclass
from pathlib import Path
from time import monotonic_ns
from typing import Literal, TypedDict
from uuid import UUID, uuid4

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
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import get_executor_for_config
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from mlflow.entities import LiveSpan, Trace
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from pharma_eval import budget
from pharma_eval.experiment import Manifest, Name, Scenario
from pharma_eval.graph import CandidateAgent, attempt_config
from pharma_eval.tool_context import (
    Arm,
    AttemptContext,
    AttemptResult,
    AttemptStatus,
    ToolEvidence,
    ToolInfraError,
    terminal_stop,
)
from pharma_eval.warehouse.errors import is_infra_failure
from pharma_eval.warehouse.sql import SqlTimeoutError


def create_attempt_store(path: Path, *, experiment_id: str) -> Path:
    """Initialize a fresh, manifest-bound LangGraph SQLite file exactly once.

    All entrants must use this same durable file. Never reinitialize it on
    recovery. Claims are independent of LangGraph's checkpoint retention.
    """
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise ValueError("Missing attempt manifest")
    path = path.absolute()
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE attempt_manifest (digest TEXT PRIMARY KEY) STRICT")
        db.execute("INSERT INTO attempt_manifest VALUES (?)", (experiment_id,))
        db.execute("""
            CREATE TABLE attempt_claims (
                attempt_id TEXT PRIMARY KEY,
                state TEXT NOT NULL CHECK (state IN ('claimed', 'paused', 'terminal')),
                owner TEXT NOT NULL,
                trace_id TEXT,
                checkpoint_id TEXT
            ) STRICT
        """)
    return path


@contextmanager
def _claims(agent: CandidateAgent, context: AttemptContext) -> Iterator[sqlite3.Cursor]:
    """Use the saver's connection and lock. Never hold either across inference."""
    store = agent.checkpointer
    if not isinstance(store, SqliteSaver):
        raise TypeError("Attempt requires a durable SQLite claim store")
    try:
        with store.cursor(transaction=False) as cursor:
            db = cursor.connection
            if (
                db.in_transaction
                or db.autocommit is True
                or not cursor.execute("PRAGMA database_list").fetchone()[2]
                or cursor.execute("PRAGMA synchronous").fetchone()[0] < 2
            ):
                raise ValueError("Non-durable attempt store requires reconciliation")
            with db:
                cursor.execute("BEGIN IMMEDIATE")
                rows = cursor.execute("SELECT digest FROM attempt_manifest").fetchall()
                if rows != [(context.experiment_id,)]:
                    raise ValueError("Attempt manifest requires reconciliation")
                yield cursor
                if cursor.rowcount != 1:
                    raise ValueError("Attempt ownership requires reconciliation")
    except sqlite3.Error as error:
        raise ValueError("Attempt store requires reconciliation") from error


def _claim(
    agent: CandidateAgent,
    context: AttemptContext,
    previous: str | None,
    question: str | None,
) -> tuple[RunnableConfig, str]:
    """Commit one start or consume exactly one verified pause before tracing."""
    checkpoint = _resume(agent, context, previous)
    config = attempt_config(
        agent,
        question=question,
        context=context,
        trace_id=previous,
        resume_checkpoint=checkpoint,
    )
    owner = uuid4().hex
    with _claims(agent, context) as cursor:
        if previous is None:
            cursor.execute(
                """INSERT INTO attempt_claims (attempt_id, state, owner)
                   VALUES (?, 'claimed', ?) ON CONFLICT (attempt_id) DO NOTHING""",
                (context.attempt_id, owner),
            )
        else:
            cursor.execute(
                """UPDATE attempt_claims SET state='claimed', owner=?
                   WHERE attempt_id=? AND state='paused'
                   AND trace_id=? AND checkpoint_id=?""",
                (owner, context.attempt_id, previous, checkpoint),
            )
    return config, owner


def _finish_claim(
    agent: CandidateAgent,
    context: AttemptContext,
    owner: str,
    result: AttemptResult,
) -> None:
    with _claims(agent, context) as cursor:
        cursor.execute(
            """UPDATE attempt_claims SET state=?, trace_id=?, checkpoint_id=?
               WHERE attempt_id=? AND owner=? AND state='claimed'""",
            (
                "paused" if result.status == "interrupted" else "terminal",
                result.trace_id,
                result.checkpoint_id,
                context.attempt_id,
                owner,
            ),
        )


def run_attempt(  # noqa: PLR0913
    agent: CandidateAgent,
    *,
    question: str | None,
    context: AttemptContext,
    resume_from: str | None = None,
    pause: Literal["before_model", "after_tools"] | None = None,
    workers: int = 1,
) -> AttemptResult:
    """Run one segment with exclusive ownership of context.attempt_id.

    The caller supplies the frozen manifest digest as context.experiment_id,
    a restricted tracking store and an independent thread per fresh retry.
    Use create_attempt_store before constructing the shared SqliteSaver.
    A crash leaves ownership claimed. Never reclaim on a timeout.
    Only explicit static pauses may continue. Reconcile uncertain spend first.
    """
    if type(workers) is not int or not 1 <= workers <= 3:
        raise ValueError("Invalid worker count")
    if (question is None) != (resume_from is not None):
        raise ValueError("Continuation requires the interrupted trace and no new input")
    if mlflow.get_current_active_span() is not None:
        raise ValueError("Attempt requires its own root trace")
    config, owner = _claim(agent, context, resume_from, question)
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
            # The SQLite claim is authoritative. Mirror the link in MLflow.
            mlflow.MlflowClient().set_trace_tag(
                resume_from, "continued_by", span.trace_id
            )
            if _trace(resume_from).info.tags.get("continued_by") != span.trace_id:
                raise ValueError("Continuation requires reconciliation")
        events = _Events(span, workers)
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
    _finish_claim(agent, context, owner, result)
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

    def __init__(self, parent: LiveSpan, workers: int) -> None:
        self.parent = parent
        self.workers = workers
        self.turns: dict[UUID, LiveSpan] = {}
        self.artifacts: list[ToolEvidence] = []
        self.usage: list[UsageMetadata | None] = []

    def on_tool_end(self, output: object, **kwargs: object) -> None:
        if isinstance(output, ToolMessage) and output.artifact is not None:
            evidence = _EVIDENCE.validate_python(output.artifact, strict=True)
            self.artifacts.append(evidence)
            if (
                self.workers > 1
                and evidence["arm"] != "G"
                and any(
                    s.get("error") == SqlTimeoutError.__name__
                    for s in evidence["statements"]
                )
            ):
                # Stop before another inference. A serial retry uses a fresh thread.
                raise ToolInfraError(evidence)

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


class _Record(BaseModel):
    model_config = ConfigDict(
        strict=True, frozen=True, extra="forbid", revalidate_instances="always"
    )


class SectionRules(_Record):
    """Historical stop limits, after billing multipliers, in microdollars."""

    cap_micros: int = Field(gt=0)
    infra_retries: int = Field(ge=0)


@dataclass(frozen=True)
class Price:
    """One synthetic priced operation per invocation of execute."""

    ledger: budget.Ledger
    service: budget.Service
    ceiling_micros: int


@dataclass(frozen=True)
class Dispatch:
    manifest_digest: str
    scenario: Scenario
    attempt_id: str
    workers: int


class Receipt(_Record):
    """Restricted evidence references only. None means billing is unresolved."""

    attempt_id: Name
    trace_id: Name
    checkpoint_id: Name
    status: AttemptStatus
    billed_micros: int | None = Field(ge=0)
    sql_timeouts: int = Field(default=0, ge=0)
    rate_limited: bool = False


type Execute = Callable[[Dispatch], Receipt]
type Stop = Literal[
    "cap",
    "infra_total",
    "infra_streak",
    "sql_timeout",
    "rate_limit",
    "fatal",
    "reconcile",
    "budget",
    "paused",
]


class Completion(_Record):
    run_id: str
    arm: Arm
    workers: int
    receipt: Receipt

    @property
    def load(self) -> Literal["sql_timeout", "rate_limit"] | None:
        if self.workers > 1:
            if self.receipt.sql_timeouts:
                return "sql_timeout"
            if self.receipt.rate_limited:
                return "rate_limit"
        return None


def _attempt_id(manifest: str, run: str, ordinal: int) -> str:
    key = json.dumps((manifest, run, ordinal), separators=(",", ":"))
    return hashlib.sha256(key.encode()).hexdigest()


class SectionReport(_Record):
    manifest_digest: str
    section: str
    planned: tuple[str, ...]
    rules: SectionRules
    pricing: tuple[str, str, int] | None
    finished: tuple[Completion, ...] = ()
    active: tuple[str, ...] = ()
    stop: Stop | None = None
    offset: int | None = None

    @property
    def attempts(self) -> dict[str, tuple[str, ...]]:
        """Ordered trace IDs for evaluation.replay, including empty planned rows."""
        ids: dict[str, tuple[str, ...]] = dict.fromkeys(self.planned, ())
        for row in self.finished:
            ids[row.run_id] += (row.receipt.trace_id,)
        return ids

    @property
    def sql_timeouts(self) -> dict[Arm, int]:
        totals = Counter[Arm]()
        for row in self.finished:
            totals[row.arm] += row.receipt.sql_timeouts
        return dict(totals)

    @property
    def billed_micros(self) -> int:
        if self.active or any(
            row.receipt.billed_micros is None for row in self.finished
        ):
            raise ValueError("Unresolved spend")
        return sum(row.receipt.billed_micros or 0 for row in self.finished)

    def attempt_id(self, run: str) -> str:
        number = 1 + sum(row.run_id == run for row in self.finished)
        return _attempt_id(self.manifest_digest, run, number)

    def pending(self) -> list[str]:
        done = {
            row.run_id for row in self.finished if row.receipt.status != "infra_error"
        }
        counts = Counter(
            row.run_id for row in self.finished[self.offset :] if not row.load
        )
        return [
            run
            for run in self.planned
            if run not in done and counts[run] <= self.rules.infra_retries
        ]

    def limit(self) -> Stop | None:
        rows = self.finished[self.offset :]
        cap = self.rules.cap_micros if self.offset is None else 50_000_000
        # Historical caps compare billed dollars rounded to four decimal places.
        spent = sum(row.receipt.billed_micros or 0 for row in rows)
        if round(spent / 1_000_000, 4) >= cap / 1_000_000:
            return "cap"
        counted = [row for row in rows if not row.load]
        if sum(row.receipt.status == "infra_error" for row in counted) >= max(
            2, len(self.planned) // 10
        ):
            return "infra_total"
        attempts = Counter[str]()
        streak = 0
        for row in counted:
            attempts[row.run_id] += 1
            if row.receipt.status != "infra_error":
                streak = 0
            elif attempts[row.run_id] == self.rules.infra_retries + 1:
                streak += 1
                if streak == 3:
                    return "infra_streak"
        return None


class _State(TypedDict):
    # A strict JSON boundary also keeps checkpoint recovery independent of pickle.
    report: str


def _state(report: SectionReport) -> _State:
    return {"report": report.model_dump_json()}


@dataclass(frozen=True)
class _Result:
    at: int
    receipt: Receipt | None
    stop: Stop | None


def _operate(job: Dispatch, execute: Execute, price: Price | None) -> _Result:
    if price:
        try:
            budget.reserve(
                price.ledger, job.attempt_id, price.service, price.ceiling_micros
            )
        except budget.BudgetStopError:
            return _Result(monotonic_ns(), None, "budget")
    try:
        receipt = Receipt.model_validate(execute(job))
        if receipt.attempt_id != job.attempt_id:
            return _Result(monotonic_ns(), None, "reconcile")
    except Exception:  # noqa: BLE001
        # An exception may follow dispatch. Never export its contents or retry.
        return _Result(monotonic_ns(), None, "reconcile")
    if receipt.billed_micros is None:
        return _Result(monotonic_ns(), receipt, "reconcile")
    if price:
        try:
            budget.settle(price.ledger, job.attempt_id, receipt.billed_micros)
        except budget.BudgetStopError:
            return _Result(monotonic_ns(), receipt, "reconcile")
    return _Result(monotonic_ns(), receipt, None)


@dataclass(frozen=True)
class _Section:
    scenarios: dict[str, Scenario]
    workers: int
    execute: Execute
    price: Price | None
    executor: Executor
    flights: dict[str, Future[_Result]]
    stop_after: int | None = None

    def admit(self, state: _State) -> _State:
        report = SectionReport.model_validate_json(state["report"])
        if report.stop or any(f.done() for f in self.flights.values()):
            return state
        # The first N unfinished questions own slots, even while waiting for G.
        heads: dict[str, str] = {}
        for run in report.pending():
            heads.setdefault(self.scenarios[run].question_id, run)
        active = list(report.active)
        for run in list(heads.values())[: self.workers]:
            if run in active:
                continue
            if self.scenarios[run].arm == "G" and any(
                self.scenarios[r].arm == "G" for r in active
            ):
                continue
            active.append(run)
        return _state(report.model_copy(update={"active": tuple(active)}))

    def finish(self, state: _State) -> _State:
        report = SectionReport.model_validate_json(state["report"])
        # Completion can race both the admission checkpoint and each submission.
        # Preserve admission order on success. On stop, drop only unstarted
        # identities, retaining any ambiguous dispatches for reconciliation.
        queued = [run for run in report.active if run not in self.flights]
        for index, run in enumerate(queued):
            if report.stop:
                break
            job = Dispatch(
                report.manifest_digest,
                self.scenarios[run],
                report.attempt_id(run),
                self.workers,
            )
            report = self._collect(report)
            if report.stop:
                active = tuple(r for r in report.active if r not in queued[index:])
                return _state(report.model_copy(update={"active": active}))
            self.flights[run] = self.executor.submit(
                Context().run, _operate, job, self.execute, self.price
            )
        wait(self.flights.values(), return_when=FIRST_COMPLETED)
        return _state(self._collect(report))

    def _collect(self, report: SectionReport) -> SectionReport:
        ready = sorted(
            (f.result().at, run) for run, f in self.flights.items() if f.done()
        )
        for _, run in ready:
            result = self.flights.pop(run).result()
            report = self.record(report, run, result)
        return report

    def record(self, report: SectionReport, run: str, result: _Result) -> SectionReport:
        active = tuple(r for r in report.active if r != run)
        if not result.receipt:
            # Leave the ambiguous identity in the checkpoint for reconciliation.
            return report.model_copy(
                update={
                    "stop": result.stop,
                    "active": report.active if result.stop == "reconcile" else active,
                }
            )
        row = Completion(
            run_id=run,
            arm=self.scenarios[run].arm,
            workers=self.workers,
            receipt=result.receipt,
        )
        report = report.model_copy(
            update={"finished": (*report.finished, row), "active": active}
        )
        stop = result.stop or report.stop
        if (
            row.receipt.status == "interrupted"
            or (row.load and row.receipt.status != "infra_error")
            or any(
                r.receipt.trace_id == row.receipt.trace_id for r in report.finished[:-1]
            )
        ):
            stop = "reconcile"
        elif row.receipt.status == "failed" and stop != "reconcile":
            stop = "fatal"
        stop = stop or row.load or report.limit()
        if not stop and self.stop_after is not None:
            pending = report.pending()
            if pending and len(report.planned) - len(pending) >= self.stop_after:
                stop = "paused"
        return report.model_copy(update={"stop": stop})

    def route(self, state: _State) -> str:
        report = SectionReport.model_validate_json(state["report"])
        return "finish" if self.flights or (report.active and not report.stop) else END


@contextmanager
def _ownership(path: Path, resume: bool) -> Iterator[bool]:
    """Lock a sidecar so SQLite retains exclusive control of its own locks."""
    lock = path.with_name(path.name + ".lock")
    existing = resume or path.exists() or lock.exists()
    with lock.open("a" if existing else "x") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not existing:
            path.touch(mode=0o600, exist_ok=False)
        elif not path.is_file():
            raise ValueError("Missing section checkpoint")
        yield existing


def run_section(  # noqa: PLR0913
    path: Path,
    manifest: Manifest,
    section: str,
    rules: SectionRules,
    execute: Execute,
    *,
    workers: int | None = None,
    resume: bool = False,
    price: Price | None = None,
    stop_after: int | None = None,
) -> SectionReport:
    """Run synthetic attempts with one private SQLite file per section.

    Reopening skips terminal and exhausted runs. Explicit resume retries
    exhausted runs under a fresh historical reserve. Project charges persist.
    The injected operation supplies a verified receipt with its billed amount
    and load signals. Priced operations require the shared project ledger.
    Keep the SQLite file and its ownership sidecar together across restarts.
    A serial stop_after pauses at an absolute number of completed cases.
    Explicitly resuming a pause preserves its existing budget and retry window.
    """
    count = manifest.phase.workers if workers is None else workers
    if manifest.pilot and rules.infra_retries:
        raise ValueError("A public pilot cannot retry a dispatched attempt")
    if (
        type(count) is not int
        or not 1 <= count <= manifest.phase.workers
        or (price and count != 1)
    ):
        raise ValueError("Invalid worker count")
    if stop_after is not None and (
        type(stop_after) is not int or stop_after < 1 or count != 1
    ):
        raise ValueError("A section pause requires one worker and a positive limit")
    scenarios = {s.run_id: s for s in manifest.phase.schedule() if s.section == section}
    if not scenarios:
        raise ValueError("Unknown section")
    report = SectionReport(
        manifest_digest=manifest.digest,
        section=section,
        planned=tuple(scenarios),
        rules=rules,
        pricing=(str(price.ledger.ledger_id), price.service.value, price.ceiling_micros)
        if price
        else None,
    )
    with (
        _ownership(path.resolve(), resume) as existing,
        SqliteSaver.from_conn_string(str(path)) as saver,
        get_executor_for_config({"max_concurrency": count}) as executor,
    ):
        nodes = _Section(scenarios, count, execute, price, executor, {}, stop_after)
        graph = (
            StateGraph(_State)
            .add_node("admit", nodes.admit)
            .add_node("finish", nodes.finish)
            .add_edge(START, "admit")
            .add_conditional_edges("admit", nodes.route)
            .add_edge("finish", "admit")
            .compile(checkpointer=saver)
        )
        config: RunnableConfig = {
            "configurable": {"thread_id": "section"},
            "recursion_limit": 4 + 2 * len(scenarios) * (rules.infra_retries + 1),
        }
        if existing:
            saved = graph.get_state(config)
            if saved.next or not saved.values:
                raise ValueError("Incomplete checkpoint requires reconciliation")
            report = _recover(
                SectionReport.model_validate_json(saved.values["report"]),
                report,
                count,
                resume and manifest.pilot is None,
            )
            if manifest.pilot and report.finished:
                if len(report.finished) != 1:
                    raise ValueError(
                        "Multiple public pilot attempts require reconciliation"
                    )
                return report
            if stop_after is not None and (
                len(report.planned) - len(report.pending()) >= stop_after
            ):
                raise ValueError("Section pause limit already reached")
        output = graph.invoke(_state(report), config, durability="sync")
        return SectionReport.model_validate_json(output["report"])


def _recover(
    saved: SectionReport, expected: SectionReport, workers: int, resume: bool
) -> SectionReport:
    pins = {"manifest_digest", "section", "planned", "pricing", "rules"}
    if saved.model_dump(include=pins) != expected.model_dump(include=pins):
        raise ValueError("Changed manifest or section rules")
    if saved.active or saved.stop in ("reconcile", "fatal", "budget"):
        raise ValueError("Section requires reconciliation")
    if workers != 1 and any(row.load for row in saved.finished):
        raise ValueError("Load stop requires one worker")
    _verify_history(saved)
    if saved.stop == "paused":
        return saved.model_copy(update={"stop": None}) if resume else saved
    if resume:
        return saved.model_copy(update={"offset": len(saved.finished), "stop": None})
    original = saved.model_copy(update={"offset": None})
    return original.model_copy(update={"stop": original.limit()})


def _verify_history(report: SectionReport) -> None:
    """Reject noncontiguous retries, duplicate evidence and terminal replay."""
    previous: dict[str, AttemptStatus] = {}
    numbers = Counter[str]()
    traces = set()
    for row in report.finished:
        run = row.run_id
        numbers[run] += 1
        if (
            run not in report.planned
            or previous.get(run, "infra_error") != "infra_error"
            or row.receipt.attempt_id
            != _attempt_id(report.manifest_digest, run, numbers[run])
            or row.receipt.trace_id in traces
            or row.receipt.billed_micros is None
            or row.receipt.status in ("failed", "interrupted")
        ):
            raise ValueError("Inconsistent section evidence requires reconciliation")
        previous[run] = row.receipt.status
        traces.add(row.receipt.trace_id)
    if report.pending() and not report.stop:
        raise ValueError("Incomplete section requires reconciliation")
