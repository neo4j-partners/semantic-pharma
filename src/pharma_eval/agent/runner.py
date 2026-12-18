"""The batch runner: run planned specs and write C4 records, transcripts and raw logs.

The run order and the fixed run ids come from pharma_eval.agent.plan. A restart runs
only the pending specs, the ones with no finished record.

Layout under eval/results/<batch>/:
- runs.jsonl                  one C4 RunRecord per attempt
- transcripts/<run_id>.json   the full run: messages, tool calls with C3 envelopes
- raw/<run_id>.jsonl          start, model, tool and end events in the original style

A run that fails for an infra reason gets a record with infra_error set, the error
class and its message. pharma_eval.agent.infra decides what counts. The runner tries
the same spec again, with the same seed and replicate, up to harness.infra_retries
more times. pharma-bench run passes an exhausted spec in again only under --resume.
Every attempt stays in runs.jsonl, so the report can count them. A retry's transcript
and raw log are named <run_id>.attempt<n> so no attempt is overwritten.
Resuming a batch checks the recorded manifest hash, model and resource settings.

An LLMRequestError is different: the gateway refused the request, or Databricks
sign-in failed, and every later run would fail the same way. The runner writes that
attempt with infra_error set, then raises the error and the batch stops.

A run whose conversation outgrows the model's context window is not an infra
failure. The loop ends it with stop_reason context_too_long and the batch goes on.
Its record has no infra_error, so a restart does not rerun it, and scoring gives it 0.

Each model call carries the run id and the arm as AI Gateway request tags.

workers is how many questions run at once. At 1, run_all runs every spec in the
calling thread, in order. Above 1, a pool of threads takes the questions in plan
order, and each runs its question's arms back to back in the seeded arm order, with
a spec's infra retries right after the failed attempt. At most one G run is in
flight: a worker whose next run is G waits for it. Only the calling thread appends
to runs.jsonl and calls on_record, in the order runs finish. A worker waits until
its record is handled before it starts another run. Once on_record raises, or a
request is refused, no run starts; the runs in flight finish and are written, and
the first error is raised again.

Above 1 worker, a SQL timeout or an HTTP 429 refusal is a load stop: the run ends
with infra_error starting LOAD_STOP, and no retry. A timeout is found by
SQL_TIMEOUT_TEXT in a tool's statements, a 429 by is_rate_limit. At 1 worker a
SQL timeout stays a tool error the model sees.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from pharma_eval.agent.config import HarnessConfig, Prices, WarehouseSource
from pharma_eval.agent.cost import Usage, call_cost, cost_usd
from pharma_eval.agent.infra import is_rate_limit
from pharma_eval.agent.llm import LLMClient, LLMError, LLMRequestError, LLMResponse
from pharma_eval.agent.loop import AgentRun, run_agent
from pharma_eval.agent.plan import LOAD_STOP, is_load_stop, pending_runs
from pharma_eval.agent.plan import RunSpec as RunSpec
from pharma_eval.agent.prompts import (
    ARMS_CONFIG,
    knowledge_snapshot,
    system_prompt,
    user_message,
)
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.records import (
    DATABRICKS_LAYER_ARMS,
    NEO4J_ARMS,
    SNOWFLAKE_LAYER_ARMS,
    Arm,
    ExecutedStatement,
    RunRecord,
    ToolUse,
    append_run,
    read_runs,
)
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError, error_text
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SQL_TIMEOUT_TEXT
from pharma_semantic.shared.tool_contract import Platform, ToolResult, utc_timestamp
from pharma_settings.resources import ResourceNames
from pharma_settings.roles import Role

INFRA_ERRORS: tuple[type[Exception], ...] = (InfraError, LLMError, ConfigError, OSError)
GENIE_TOOLS = frozenset({"genie_ask"})
SQL_TIMEOUT = "sql timeout"
RATE_LIMIT = "rate limit"

log = logging.getLogger(__name__)


class _SqlTimeoutStopError(Exception):
    """A SQL timeout above 1 worker. It ends the run at the tool call."""


class _LoadWatch(ToolRegistry):
    """An arm's registry that ends the run at a tool call with a SQL timeout."""

    def dispatch(self, name: str, tool_input: Any, ctx: ToolContext) -> ToolResult:  # noqa: ANN401
        result = super().dispatch(name, tool_input, ctx)
        for stmt in [] if name in GENIE_TOOLS else result.meta.sql:
            if (stmt.error or "").startswith(SQL_TIMEOUT_TEXT):
                raise _SqlTimeoutStopError(stmt.error)
        return result


def sql_timeouts(record: RunRecord) -> int:
    """The SQL timeouts of one attempt: its tools' statements, or the one that
    ended it in a load stop."""
    if (record.infra_error or "").startswith(f"{LOAD_STOP}{SQL_TIMEOUT}"):
        return 1
    return sum(
        1
        for stmt in record.executed_sql
        if stmt.source == "agent" and (stmt.error or "").startswith(SQL_TIMEOUT_TEXT)
    )


@dataclass
class _Finished:
    """A worker's attempt, or its failure, for the calling thread to handle. The
    worker waits on seen before it starts another run."""

    record: RunRecord | None = None
    fatal: LLMRequestError | None = None
    error: BaseException | None = None
    seen: threading.Event = field(default_factory=threading.Event)


def executed_statements(run: AgentRun, principal: Principal) -> list[ExecutedStatement]:
    statements = []
    for call in run.tool_calls:
        source = "genie" if call.name in GENIE_TOOLS else "agent"
        for stmt in call.envelope.get("meta", {}).get("sql", []):
            who = stmt.get("principal") or principal.name
            when = stmt.get("started_at") or call.started_at
            head = (Platform(stmt["platform"]), stmt["sql"], who, when, source)
            tail = (stmt.get("rows_returned"), stmt.get("error"), call.name, call.step)
            statements.append(ExecutedStatement(*head, *tail))
    return statements


@dataclass
class _Metered:
    """The model client, summing its answered calls' usage for an attempt that fails,
    and their prices, each on its own usage."""

    llm: LLMClient
    prices: Prices
    usage: Usage = field(default_factory=Usage)
    cost: float = 0.0

    def create(self, **request: Any) -> LLMResponse:  # noqa: ANN401
        self.usage.add((response := self.llm.create(**request)).usage)
        self.cost += call_cost(response.usage, self.prices)
        return response


@dataclass
class _Pool:
    """The workers of one run_all call above 1 worker, and what they share."""

    runner: Runner
    attempts: Counter[str]
    todo: Iterator[list[RunSpec]]
    finished: queue.Queue[_Finished | None] = field(default_factory=queue.Queue)
    lock: threading.Lock = field(default_factory=threading.Lock)
    genie: threading.Lock = field(default_factory=threading.Lock)
    stopped: bool = False

    def halt(self) -> None:
        """No run starts from here on."""
        with self.lock:
            self.stopped = True

    def work(self) -> None:
        """Take questions in plan order until none is left or the pool halts."""
        try:
            while (group := self._take()) is not None and self._question(group):
                pass
        except BaseException as exc:  # noqa: BLE001 - the calling thread raises it
            self.finished.put(_Finished(error=exc))
        finally:
            self.finished.put(None)

    def _take(self) -> list[RunSpec] | None:
        with self.lock:
            return next(self.todo, None)

    def _question(self, group: list[RunSpec]) -> bool:
        """Its arms back to back, each with its infra retries. False on a halt."""
        for spec in group:
            for _ in range(1 + self.runner.harness.infra_retries):
                with self.genie if spec.arm is Arm.GENIE else nullcontext():
                    if (record := self._attempt(spec)) is None:
                        return False
                if record.infra_error is None or is_load_stop(record):
                    break
        return True

    def _attempt(self, spec: RunSpec) -> RunRecord | None:
        """One attempt, once the calling thread has handled it. None on a halt."""
        with self.lock:  # the halt check and the start are one step
            if self.stopped:
                return None
            self.attempts[spec.run_id] += 1
            number = self.attempts[spec.run_id]
        out = _Finished(*self.runner._attempt(spec, number))
        self.finished.put(out)
        out.seen.wait()
        return out.record


class TranscriptInputs(BaseModel, frozen=True, strict=True, extra="ignore"):
    """The batch inputs a transcript records at its top level.

    A resume reads them back and compares them with the current run's. Every field
    is required, so a transcript that lacks one fails validation and counts as a
    mismatch.
    """

    catalog_settings: dict[str, str]
    effort: str
    model_endpoint: str
    max_turns: int
    max_tokens: int
    thinking_display: str


@dataclass
class Runner:
    """Runs specs and writes their outputs. Clients come in from outside."""

    results_dir: Path
    harness: HarnessConfig
    arm_prompts: dict[Arm, str]
    registries: dict[Arm, ToolRegistry]
    principals: dict[Role, Principal]
    llm: LLMClient
    as_of: str
    manifest_hash: str = "unknown"
    layer_snapshot: str = "none"  # Arms D and S: the compiled layer.
    graph_snapshot: str = "none"  # Arm N: the hash of the graph's Cypher export.
    arms_config: Path = ARMS_CONFIG
    workers: int = 1
    warehouse_source: WarehouseSource = WarehouseSource.DATABRICKS

    @property
    def runs_path(self) -> Path:
        return self.results_dir / "runs.jsonl"

    def _transcript_inputs(self) -> TranscriptInputs:
        return TranscriptInputs(
            catalog_settings=ResourceNames.from_env().catalog_settings(),
            effort=self.harness.effort,
            model_endpoint=self.harness.llm.endpoint,
            max_turns=self.harness.max_turns,
            max_tokens=self.harness.max_tokens,
            thinking_display=self.harness.thinking_display,
        )

    def _layer_version(self, arm: Arm) -> str:
        """The layer version this run records for arm: the compiled layer for D and
        S, the graph hash for N, the knowledge text hash for K, else "none"."""
        if arm in NEO4J_ARMS:
            return self.graph_snapshot
        if arm is Arm.KNOWLEDGE:
            return knowledge_snapshot(
                self.as_of, warehouse_source=self.warehouse_source
            )
        if arm in DATABRICKS_LAYER_ARMS | SNOWFLAKE_LAYER_ARMS:
            return self.layer_snapshot
        return "none"

    def _transcript_changes(self, record: RunRecord) -> list[str]:
        """The inputs the record's transcript lacks or holds with another value.

        Raises ``ConfigError`` when there is no readable transcript, because then
        nothing shows which inputs the run used.
        """
        path = self.results_dir / record.transcript_path
        stop = "Restore it or start a new batch."
        try:
            found = TranscriptInputs.model_validate_json(path.read_bytes())
        except OSError as exc:
            why = exc.strerror or type(exc).__name__
            raise ConfigError(
                f"{record.run_id} has no readable transcript at {path}: {why}. {stop}"
            ) from exc
        except ValidationError as exc:
            errors = exc.errors()
            if any(not error["loc"] for error in errors):
                raise ConfigError(
                    f"The transcript of {record.run_id} at {path} is not a JSON "
                    f"object. {stop}"
                ) from exc
            bad = {str(error["loc"][0]) for error in errors}
            return [name for name in TranscriptInputs.model_fields if name in bad]
        expected = self._transcript_inputs()
        return [
            name
            for name in TranscriptInputs.model_fields
            if getattr(found, name) != getattr(expected, name)
        ]

    def _check_batch_inputs(
        self, schedule: list[RunSpec], previous: list[RunRecord]
    ) -> None:
        batches = {spec.batch for spec in schedule}
        for record in [r for r in previous if r.batch in batches]:
            pairs = {"manifest_hash": (record.manifest_hash, self.manifest_hash)}
            pairs["model"] = (record.model, self.harness.model)
            if record.arm in self.registries:
                current = self._layer_version(record.arm)
                pairs["layer_snapshot"] = (record.layer_snapshot, current)
            changed = [name for name, (old, new) in pairs.items() if old != new]
            changed += self._transcript_changes(record)
            if changed:
                fields = ", ".join(changed)
                why = f"{record.run_id} used different batch inputs ({fields})"
                raise ConfigError(f"{why}. Restore those inputs or start a new batch.")

    def run_all(
        self,
        schedule: list[RunSpec],
        *,
        on_record: Callable[[RunRecord], None] = lambda _: None,
    ) -> list[RunRecord]:
        previous = read_runs(self.runs_path) if self.runs_path.exists() else []
        self._check_batch_inputs(schedule, previous)
        done = {r.run_id for r in previous if r.infra_error is None}
        attempts = Counter(r.run_id for r in previous)
        pending = pending_runs(schedule, done)
        if self.workers > 1:
            return self._run_pool(pending, attempts, on_record)
        records = []
        for spec in pending:
            for _ in range(1 + self.harness.infra_retries):
                attempts[spec.run_id] += 1
                record, fatal = self._attempt(spec, attempts[spec.run_id])
                append_run(self.runs_path, record)
                records.append(record)
                try:
                    on_record(record)
                finally:
                    # A refused request stops the batch even when on_record raises.
                    if fatal is not None:
                        raise fatal
                if record.infra_error is None:
                    break
        return records

    def _run_pool(
        self,
        pending: list[RunSpec],
        attempts: Counter[str],
        on_record: Callable[[RunRecord], None],
    ) -> list[RunRecord]:
        """The pending specs on workers threads, one question at a time each."""
        questions: dict[tuple[int, str], list[RunSpec]] = {}
        for spec in pending:
            questions.setdefault((spec.replicate, spec.question.id), []).append(spec)
        pool = _Pool(self, attempts, iter(questions.values()))
        count = min(self.workers, len(questions))
        threads = [
            threading.Thread(target=pool.work, daemon=True) for _ in range(count)
        ]
        for thread in threads:
            thread.start()
        records: list[RunRecord] = []
        first: BaseException | None = None
        running = len(threads)
        while running:
            if (out := pool.finished.get()) is None:
                running -= 1
                continue
            error = out.error
            try:
                if out.record is not None:
                    append_run(self.runs_path, out.record)
                    records.append(out.record)
                    on_record(out.record)
            except Exception as exc:  # noqa: BLE001 - the first error is raised below
                error = exc
            finally:
                # A refused request stops the batch even when on_record raises.
                if (error := out.fatal or error) is not None:
                    first = first or error
                    pool.halt()
                out.seen.set()
        for thread in threads:
            thread.join()
        if first is not None:
            raise first
        return records

    def run_one(self, spec: RunSpec, attempt: int = 1) -> RunRecord:
        """Run and write one attempt. A refused request raises after it is written."""
        record, fatal = self._attempt(spec, attempt)
        append_run(self.runs_path, record)
        if fatal is not None:
            raise fatal
        return record

    def _attempt(
        self, spec: RunSpec, attempt: int
    ) -> tuple[RunRecord, LLMRequestError | None]:
        """Run and write one attempt, with the error that stops the batch, if any."""
        question = spec.question
        principal = self.principals[question.role]
        who = (question.id, question.role, principal, question.purpose)
        ctx = ToolContext(spec.run_id, *who)
        prompt = self.arm_prompts[spec.arm]
        system = system_prompt(
            prompt,
            self.as_of,
            arms_config=self.arms_config,
            warehouse_source=self.warehouse_source,
        )
        registry = self.registries[spec.arm]
        if self.workers > 1:
            registry = _LoadWatch(registry.specs)
        started_at = utc_timestamp()
        start_event: dict[str, Any] = {"ts": started_at, "type": "start"}
        start_event |= {"run_id": spec.run_id, "attempt": attempt}
        start_event |= {"agent": spec.arm.value, "qid": question.id}
        start_event["question"] = question.question
        start_event |= {"role": question.role.value, "principal": principal.name}
        start_event |= {"effort": self.harness.effort, "model": self.harness.model}
        start_event["tools"] = registry.names()
        infra_error: str | None = None
        fatal: LLMRequestError | None = None
        run = AgentRun()
        try:
            run_agent(
                llm=(llm := _Metered(self.llm, prices := self.harness.prices)),
                registry=registry,
                system=system,
                user=user_message(question.role, question.question),
                ctx=ctx,
                max_turns=self.harness.max_turns,
                tags={"run_id": spec.run_id, "arm": spec.arm.value},
                run=run,
            )
        except Exception as exc:
            # The run boundary. A refused request is written, then stops the batch.
            # Any other failure, such as a driver or SDK error a tool did not map,
            # ends this run only. The batch goes on and a restart runs it again.
            if isinstance(exc, LLMRequestError):
                fatal = exc
            elif not isinstance(exc, (*INFRA_ERRORS, _SqlTimeoutStopError)):
                log.exception("run %s failed", spec.run_id)
            infra_error = f"{type(exc).__name__}: {error_text(exc)}"
            if isinstance(exc, _SqlTimeoutStopError):
                infra_error = f"{LOAD_STOP}{SQL_TIMEOUT}: {exc}"
            elif self.workers > 1 and is_rate_limit(exc):
                infra_error = f"{LOAD_STOP}{RATE_LIMIT}: {infra_error}"
            # The run keeps the turns and tool calls that finished before the error.
            run.stop_reason, run.usage = "infra_error", llm.usage
        stem = spec.run_id if attempt == 1 else f"{spec.run_id}.attempt{attempt}"
        # A long tier prices each call on its own card, never the summed usage.
        cost = cost_usd(run.usage, prices) if prices.long_context is None else llm.cost
        record = self._record(spec, principal, started_at, run, infra_error, stem, cost)
        self._write(spec, record, run, system, start_event, principal.application_id)
        return record, fatal

    def _record(
        self,
        spec: RunSpec,
        principal: Principal,
        started_at: str,
        run: AgentRun,
        infra_error: str | None,
        stem: str,
        cost: float,
    ) -> RunRecord:
        sql_calls = [c for c in run.tool_calls if c.name == "run_sql"]
        genie_calls = [c for c in run.tool_calls if c.name in GENIE_TOOLS]
        secs = sum(e["elapsed_s"] for e in run.events if e.get("tool") in GENIE_TOOLS)
        stmts = sum(len(c.envelope.get("meta", {}).get("sql", [])) for c in genie_calls)
        u = run.usage
        return RunRecord(
            run_id=spec.run_id,
            batch=spec.batch,
            arm=spec.arm,
            question_id=spec.question.id,
            category=spec.question.category,
            role=spec.question.role,
            replicate=spec.replicate,
            holdout=spec.question.holdout,
            model=self.harness.model,
            manifest_hash=self.manifest_hash,
            layer_snapshot=self._layer_version(spec.arm),
            started_at=started_at,
            latency_s=run.latency_s,
            model_turns=run.model_turns,
            tool_calls=len(run.tool_calls),
            sql_queries=len(sql_calls),
            sql_errors=sum(1 for c in sql_calls if c.is_error),
            genie_calls=len(genie_calls),
            genie_sql_statements=stmts,
            cost_usd=round(cost, 4),
            compute_usd=None,
            final_answer=run.answer,
            transcript_path=f"transcripts/{stem}.json",
            raw_path=f"raw/{stem}.jsonl",
            executed_sql=executed_statements(run, principal),
            infra_error=infra_error,
            stop_reason=run.stop_reason,
            cached_input_tokens=u.cache_read_input_tokens,
            uncached_input_tokens=u.input_tokens + u.cache_creation_input_tokens,
            genie_latency_s=round(secs, 2),
            tool_uses=tuple(
                ToolUse(c.name, c.step, c.is_error) for c in run.tool_calls
            ),
            warehouse_source=self.warehouse_source.value,
        )

    def _write(
        self,
        spec: RunSpec,
        record: RunRecord,
        run: AgentRun,
        system: str,
        start_event: dict[str, Any],
        principal_id: str | None = None,
    ) -> None:
        question = spec.question
        transcript: dict[str, Any] = {"run_id": record.run_id}
        transcript |= {"attempt": start_event["attempt"], "agent": spec.arm.value}
        transcript |= {"qid": question.id, "question": question.question}
        transcript["role"] = question.role.value
        transcript["principal"] = start_event["principal"]
        transcript |= {"principal_id": principal_id}
        transcript |= self._transcript_inputs().model_dump()
        transcript |= {"purpose": list(question.purpose), "model": self.harness.model}
        ending: dict[str, Any] = {"answer": run.answer, "stop_reason": run.stop_reason}
        ending |= {"model_turns": run.model_turns}
        cost: dict[str, Any] = {"usage": run.usage.as_dict()}
        cost |= {"cost_usd": record.cost_usd, "latency_s": run.latency_s}
        cost["infra_error"] = record.infra_error
        transcript |= {"system": system, **ending, **cost}
        transcript["tool_calls"] = [asdict(c) for c in run.tool_calls]
        transcript["messages"] = run.messages
        transcript_path = self.results_dir / record.transcript_path
        transcript_path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(transcript, indent=1, default=str)
        transcript_path.write_text(text, encoding="utf-8")
        end_event: dict[str, Any] = {"ts": utc_timestamp(), "type": "end"}
        end_event["run_id"] = record.run_id
        end_event |= {"agent": spec.arm.value, "qid": question.id} | ending
        end_event |= {"tool_calls": [c.name for c in run.tool_calls]} | cost
        raw_path = self.results_dir / record.raw_path
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        with raw_path.open("w", encoding="utf-8") as handle:
            for event in [start_event, *run.events, end_event]:
                handle.write(json.dumps(event, default=str) + "\n")
