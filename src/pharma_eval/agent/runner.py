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
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pharma_eval.agent.config import ConfigError, HarnessConfig, Prices, Principal
from pharma_eval.agent.cost import Usage, call_cost, cost_usd
from pharma_eval.agent.infra import InfraError, error_text
from pharma_eval.agent.llm import LLMClient, LLMError, LLMRequestError, LLMResponse
from pharma_eval.agent.loop import AgentRun, run_agent
from pharma_eval.agent.plan import RunSpec as RunSpec
from pharma_eval.agent.plan import pending_runs
from pharma_eval.agent.prompts import (
    ARMS_CONFIG,
    knowledge_snapshot,
    system_prompt,
    user_message,
)
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.records import (
    DATABRICKS_LAYER_ARMS,
    Arm,
    ExecutedStatement,
    Role,
    RunRecord,
    ToolUse,
    append_run,
    read_runs,
)
from pharma_semantic.shared.tool_contract import Platform, utc_timestamp
from pharma_settings.resources import ResourceNames

INFRA_ERRORS: tuple[type[Exception], ...] = (InfraError, LLMError, ConfigError, OSError)
GENIE_TOOLS = frozenset({"genie_ask"})

log = logging.getLogger(__name__)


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
    layer_snapshot: str = "none"  # Arms D and T: the compiled layer. K: its text hash.
    arms_config: Path = ARMS_CONFIG

    @property
    def runs_path(self) -> Path:
        return self.results_dir / "runs.jsonl"

    def _transcript_inputs(self) -> dict[str, Any]:
        return {
            "catalog_settings": ResourceNames.from_env().catalog_settings(),
            "effort": self.harness.effort,
            "model_endpoint": self.harness.llm.endpoint,
            "max_turns": self.harness.max_turns,
            "max_tokens": self.harness.max_tokens,
            "thinking_display": self.harness.thinking_display,
        }

    def _check_batch_inputs(
        self, schedule: list[RunSpec], previous: list[RunRecord]
    ) -> None:
        batches = {spec.batch for spec in schedule}
        expected = self._transcript_inputs()
        for record in [r for r in previous if r.batch in batches]:
            pairs = {"manifest_hash": (record.manifest_hash, self.manifest_hash)}
            pairs["model"] = (record.model, self.harness.model)
            changed = [name for name, (old, current) in pairs.items() if old != current]
            path = self.results_dir / record.transcript_path
            if path.is_file():
                transcript = json.loads(path.read_text(encoding="utf-8"))
                changed += [k for k, v in expected.items() if transcript.get(k, v) != v]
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
        records = []
        for spec in pending_runs(schedule, done):
            for _ in range(1 + self.harness.infra_retries):
                attempts[spec.run_id] += 1
                record, fatal = self._attempt(spec, attempts[spec.run_id])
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

    def run_one(self, spec: RunSpec, attempt: int = 1) -> RunRecord:
        """Run and write one attempt. A refused request raises after it is written."""
        record, fatal = self._attempt(spec, attempt)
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
        system = system_prompt(prompt, self.as_of, arms_config=self.arms_config)
        registry = self.registries[spec.arm]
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
        try:
            run = run_agent(
                llm=(llm := _Metered(self.llm, prices := self.harness.prices)),
                registry=registry,
                system=system,
                user=user_message(question.role, question.question),
                ctx=ctx,
                max_turns=self.harness.max_turns,
                tags={"run_id": spec.run_id, "arm": spec.arm.value},
            )
        except Exception as exc:
            # The run boundary. A refused request is written, then stops the batch.
            # Any other failure, such as a driver or SDK error a tool did not map,
            # ends this run only. The batch goes on and a restart runs it again.
            if isinstance(exc, LLMRequestError):
                fatal = exc
            elif not isinstance(exc, INFRA_ERRORS):
                log.exception("run %s failed", spec.run_id)
            infra_error = f"{type(exc).__name__}: {error_text(exc)}"
            run = AgentRun(stop_reason="infra_error", usage=llm.usage)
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
        snapshot = self.layer_snapshot if spec.arm in DATABRICKS_LAYER_ARMS else "none"
        if spec.arm is Arm.KNOWLEDGE:
            snapshot = knowledge_snapshot(self.as_of)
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
            layer_snapshot=snapshot,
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
        transcript |= {"principal_id": principal_id, **self._transcript_inputs()}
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
        append_run(self.runs_path, record)
