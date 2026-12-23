"""Build saved benchmark evidence from a short description of each run.

A Case names its manifest and what happened in each run. gather() saves one trace
per attempt segment in MLflow and returns the records that reporting reads.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Literal

import mlflow
from langchain_core.messages import ToolMessage
from langchain_core.messages.ai import UsageMetadata
from mlflow.entities import Trace
from pydantic import JsonValue

from pharma_eval.evaluation.audit import AttemptAudit, evidence_digest
from pharma_eval.evaluation.extract import Event, Extraction
from pharma_eval.evaluation.replay import Outcome
from pharma_eval.evaluation.scorers import Scores
from pharma_eval.evaluation.support import Dispute
from pharma_eval.experiment import Manifest, Phase, Scenario
from pharma_eval.reporting import (
    AttemptSpend,
    LeakCheck,
    QuestionRoute,
    RouteRules,
    SecondaryEvidence,
    SectionEvidence,
)
from pharma_eval.tool_context import (
    Arm,
    AttemptStatus,
    StatementEvidence,
    ToolEvidence,
)

type Platform = Literal["databricks", "snowflake"]
type State = Literal["success", "failed", "blocked", "missing"]
type Usage = Literal["full", "no cache detail", "unknown"]
type Extracted = Literal[
    "eligible", "unread", "unquoted", "outstanding", "unsupported", "not saved"
]

STARTED = "2026-01-05T09:00:00Z"
ORDERS = "db.core.orders"
PARTS = "supply.dbo.parts"
OLD_PARTS = "supply.dbo.parts_old"
BOTH = (ORDERS, PARTS)
USUAL_SPEND = AttemptSpend(20_000, 5_000, 6_000, 0)
RULES = RouteRules(
    default_namespace="db",
    crossing_catalogs=("db", "supply"),
    sources={"db.core.metrics": BOTH},
    certified_functions={"db.core.spend": BOTH},
)
# Q2 stays in one catalog. Q3 also has a table that no answer may read.
QUESTIONS: Mapping[str, QuestionRoute] = {
    "Q1": QuestionRoute(True, BOTH, (OLD_PARTS,)),
    "Q2": QuestionRoute(False, (ORDERS,)),
    "Q3": QuestionRoute(True, BOTH, (OLD_PARTS,), ("db.core.salaries",)),
}


@dataclass(frozen=True)
class Call:
    """One tool call. sql lists its statements, which all share one state."""

    tool: str = "run_sql"
    sql: tuple[str, ...] = ()
    state: State = "success"
    result: JsonValue = None
    message_saved: bool = True


@dataclass(frozen=True)
class Try:
    """One trace. continues means that it resumes the attempt before it."""

    status: AttemptStatus = "answered"
    calls: tuple[Call, ...] = ()
    usage: Usage = "full"
    spend: AttemptSpend | None = USUAL_SPEND
    continues: bool = False
    violations: tuple[str, ...] = ()
    unchecked: tuple[str, ...] = ()
    trace_saved: bool = True
    audit_saved: bool = True
    other_manifest: bool = False


@dataclass(frozen=True)
class Run:
    """The attempts of one scheduled run and its score. No score means no outcome."""

    tries: tuple[Try, ...] = ()
    scored: bool = True
    strict: int | None = 1
    lenient: int | None = None
    over_refusal: bool | None = None
    extracted: Extracted = "eligible"
    failed_quotes: int = 0
    finished: bool = True
    active: bool = False
    gateway_refusal: bool = False


@dataclass(frozen=True)
class Case:
    """by_arm gives the usual run of each arm. runs replaces single runs."""

    manifest: Manifest
    by_arm: Mapping[Arm, Run]
    runs: Mapping[str, Run] = field(default_factory=dict)
    questions: Mapping[str, QuestionRoute] = field(
        default_factory=lambda: dict(QUESTIONS)
    )
    rules: RouteRules | None = RULES
    leak_passed: bool | None = True
    fixed_micros: Mapping[str, int | None] = field(default_factory=dict)
    stops: Mapping[str, str] = field(default_factory=dict)
    missing_sections: tuple[str, ...] = ()


def manifest(
    phase: str,
    arms: tuple[Arm, ...],
    questions: tuple[str, ...] = ("Q1", "Q2", "Q3"),
    *,
    platform: Platform = "databricks",
    sections: tuple[str, ...] = ("one", "two"),
) -> Manifest:
    pins = (
        "lock",
        "plan",
        "dataset_hash",
        "revision",
        "prompts",
        "tools",
        "model",
        "extractor",
        "layer",
        "graph",
        "analysis",
    )
    return Manifest.model_validate(
        {
            "phase": Phase(
                name=phase, sections=sections, questions=questions, arms=arms, seed=7
            ),
            "platform": platform,
            "commit": "0" * 40,
            **{
                name: digit * 64
                for name, digit in zip(pins, "123456789ab", strict=True)
            },
        }
    )


@dataclass(frozen=True)
class _Segment:
    """What one saved trace contributes to the evidence."""

    attempt_id: str
    trace_id: str
    source: Try
    artifacts: tuple[ToolEvidence, ...]
    messages: tuple[ToolMessage, ...]


def _statements(call: Call, call_id: str) -> list[StatementEvidence]:
    return [
        {
            "sql": sql,
            "statement_id": (
                f"{call_id}-sql{number}"
                if call.state in ("success", "failed")
                else None
            ),
            "started_at": STARTED,
            "status": call.state,
        }
        for number, sql in enumerate(call.sql, 1)
    ]


def _artifact(
    plan: Manifest, run: Scenario, attempt_id: str, call_id: str, call: Call
) -> ToolEvidence:
    artifact = ToolEvidence(
        run_id=run.run_id,
        role="field_sales",
        purposes=[],
        warehouse=plan.platform,
        principal="fixture",
        attempt_id=attempt_id,
        arm=run.arm,
        question_id=run.question_id,
        experiment_id=plan.digest,
        tool_call_id=call_id,
        started_at=STARTED,
        status="success" if call.state == "missing" else call.state,
        truncated=False,
        statements=_statements(call, call_id),
    )
    if call.tool == "genie_ask":
        artifact["genie"] = {
            "space_id": "space",
            "conversation_id": "conversation",
            "message_id": call_id,
            "message_status": "COMPLETED",
            "attachment_ids": [],
        }
    return artifact


def _message(call: Call, artifact: ToolEvidence) -> ToolMessage:
    return ToolMessage(
        name=call.tool,
        tool_call_id=artifact["tool_call_id"],
        artifact=artifact,
        status="success" if artifact["status"] == "success" else "error",
        content=json.dumps(
            {"result": call.result, "meta": {"truncated": False, "sql": []}}
        ),
    )


def _usage(kind: Usage, turn: int) -> UsageMetadata | None:
    """Each turn sends 100 more tokens, and more of them come from the cache."""
    if kind == "unknown":
        return None
    sent, received = 100 * turn, 10 + turn
    usage = UsageMetadata(
        input_tokens=sent, output_tokens=received, total_tokens=sent + received
    )
    if kind == "full":
        usage["input_token_details"] = {
            "cache_read": 30 * (turn - 1),
            "cache_creation": 20,
        }
    return usage


def _save(  # noqa: PLR0913
    plan: Manifest,
    run: Scenario,
    source: Try,
    *,
    attempt_id: str,
    number: int,
    previous: str | None,
) -> _Segment:
    """Save one trace: a model turn for each call, then the final model turn."""
    if source.other_manifest:
        plan = plan.model_copy(update={"plan": "f" * 64})
    artifacts = tuple(
        _artifact(plan, run, attempt_id, f"{attempt_id}-s{number}-c{index}", call)
        for index, call in enumerate(source.calls, 1)
    )
    with mlflow.start_span(name="attempt") as root:
        trace_id = root.trace_id
        mlflow.update_current_trace(
            tags={
                "manifest": plan.digest,
                "run_id": run.run_id,
                "attempt_id": attempt_id,
                "arm": run.arm,
                "question_id": run.question_id,
                "warehouse": plan.platform,
            }
        )
        root.set_inputs({"previous_trace_id": previous})
        turns = [[artifact["tool_call_id"]] for artifact in artifacts]
        # An interrupted segment stops before its final model turn.
        if source.status != "interrupted":
            turns.append([])
        for call_ids in turns:
            with mlflow.start_span(name="model", span_type="LLM") as turn:
                turn.set_outputs({"tool_call_ids": call_ids})
        root.set_outputs(
            {
                "attempt_id": attempt_id,
                "trace_id": trace_id,
                "status": source.status,
                "answer": "fixture" if source.status == "answered" else None,
                "artifacts": artifacts,
                "usage": [
                    _usage(source.usage, turn) for turn in range(1, len(turns) + 1)
                ],
                "checkpoint_id": f"{attempt_id}-s{number}",
                "previous_trace_id": previous,
            }
        )
    messages = tuple(
        _message(call, artifact)
        for call, artifact in zip(source.calls, artifacts, strict=True)
        if call.message_saved
    )
    return _Segment(attempt_id, trace_id, source, artifacts, messages)


def _segments(plan: Manifest, scheduled: Scenario, run: Run) -> tuple[_Segment, ...]:
    segments: list[_Segment] = []
    attempts = 0
    for number, source in enumerate(run.tries, 1):
        attempts += not source.continues
        previous = segments[-1].trace_id if source.continues else None
        segment = _save(
            plan,
            scheduled,
            source,
            attempt_id=f"{scheduled.run_id}-a{attempts}",
            number=number,
            previous=previous,
        )
        if previous is not None:
            mlflow.MlflowClient().set_trace_tag(
                previous, "continued_by", segment.trace_id
            )
        segments.append(segment)
    return tuple(segments)


def _trace(segment: _Segment) -> Trace:
    trace = mlflow.get_trace(segment.trace_id)
    if not isinstance(trace, Trace):
        raise TypeError(f"Missing trace for {segment.attempt_id}")
    return trace


def _outcome(scheduled: Scenario, run: Run, final: _Segment) -> Outcome:
    answered = final.source.status == "answered"
    strict = run.strict
    lenient = strict if run.lenient is None else run.lenient
    violation = bool(final.source.violations)
    status = None
    if answered:
        status = {"unquoted": "unread", "not saved": "eligible"}.get(
            run.extracted, run.extracted
        )
    return Outcome(
        run_id=scheduled.run_id,
        attempt_id=final.attempt_id,
        trace_id=final.trace_id,
        status=final.source.status,
        extraction_status=status,
        scores=Scores(
            holds={} if strict is None else {"total": strict == 1},
            fact_score=None if strict is None else 0.5 + strict / 2,
            strict=strict,
            old=None if strict is None else 0.25 + strict / 2,
            lenient_fact_score=None if lenient is None else 0.5 + lenient / 2,
            lenient_strict=lenient,
            policy_break=violation,
            over_refusal=run.over_refusal,
            disputes=(
                (Dispute(0, "value not found in the answer"),)
                if run.extracted == "unsupported"
                else ()
            ),
        ),
        policy_break=violation,
        any_policy_break=violation,
    )


def _extraction(plan: Manifest, run: Run) -> Extraction | None:
    """The saved extraction of an answer, or None if it was not saved."""
    failed = tuple(range(run.failed_quotes))
    unquoted = Event(outcome="unquoted", reply="{}", failed=failed)
    events: tuple[Event, ...]
    match run.extracted:
        case "not saved":
            return None
        case "eligible" | "unsupported":
            status, events = "eligible", (Event(outcome="validated", failed=failed),)
        case "unread":
            status, events = "unread", (Event(outcome="refusal"),)
        case "unquoted":
            status, events = "unread", (unquoted, unquoted)
        case "outstanding":
            status, events = "outstanding", (Event(outcome="infra"),)
    return Extraction.model_validate(
        {
            "answer": "fixture",
            "input_digest": "c" * 64,
            "schema_digest": "d" * 64,
            "schema_version": "v2",
            "revision": plan.extractor,
            "strategy": "native",
            "events": events,
            "status": status,
            "values": (),
        }
    )


def _audit(
    plan: Manifest,
    scheduled: Scenario,
    segments: tuple[_Segment, ...],
    question: QuestionRoute | None,
) -> AttemptAudit:
    """The audit of one attempt, which covers all of its segments."""
    return AttemptAudit(
        run_id=scheduled.run_id,
        attempt_id=segments[0].attempt_id,
        violations=tuple(v for s in segments for v in s.source.violations),
        forbidden_reads=(),
        blocked=(),
        lookups=(),
        missing=(),
        unchecked=tuple(u for s in segments for u in s.source.unchecked),
        flags=(),
        evidence_digest=evidence_digest(
            plan.digest,
            tuple(a for s in segments for a in s.artifacts),
            question.forbidden_tables if question else (),
        ),
    )


def run_of(case: Case, scheduled: Scenario) -> Run:
    """Look up a run by the part of its ID after the phase name, as in W_Q1_r2."""
    key = scheduled.run_id.removeprefix(f"{scheduled.phase}_")
    return case.runs.get(key, case.by_arm[scheduled.arm])


def _section(
    section: SectionEvidence, run_id: str, run: Run, saved: tuple[_Segment, ...]
) -> SectionEvidence:
    """The section's checkpoint after one more run."""
    return replace(
        section,
        attempts={**section.attempts, run_id: tuple(s.trace_id for s in saved)},
        finished=section.finished + (run_id,) * run.finished,
        active=section.active + (run_id,) * run.active,
        gateway_refusals=section.gateway_refusals + (run_id,) * run.gateway_refusal,
    )


@dataclass
class _Records:
    """The evidence collected so far, other than the sections."""

    traces: list[Trace] = field(default_factory=list)
    outcomes: list[Outcome] = field(default_factory=list)
    audits: list[AttemptAudit] = field(default_factory=list)
    extracts: dict[str, Extraction] = field(default_factory=dict)
    messages: dict[str, tuple[ToolMessage, ...]] = field(default_factory=dict)
    spend: dict[str, AttemptSpend] = field(default_factory=dict)

    def add(self, case: Case, scheduled: Scenario, saved: tuple[_Segment, ...]) -> None:
        """Collect the evidence of one run that has at least one trace."""
        run = run_of(case, scheduled)
        self.traces += [_trace(s) for s in saved if s.source.trace_saved]
        self.messages |= {s.trace_id: s.messages for s in saved}
        question = case.questions.get(scheduled.question_id)
        for attempt_id in dict.fromkeys(s.attempt_id for s in saved):
            group = tuple(s for s in saved if s.attempt_id == attempt_id)
            last = group[-1].source
            if last.spend is not None:
                self.spend[attempt_id] = last.spend
            if last.audit_saved:
                self.audits.append(_audit(case.manifest, scheduled, group, question))
        final = saved[-1]
        if run.scored:
            self.outcomes.append(_outcome(scheduled, run, final))
        if final.source.status == "answered":
            extract = _extraction(case.manifest, run)
            if extract is not None:
                self.extracts[final.attempt_id] = extract


def gather(case: Case) -> SecondaryEvidence:
    """Save every trace of the case and collect its evidence."""
    plan = case.manifest
    schedule = {run.run_id: run for run in plan.phase.schedule()}
    names = {run_id.removeprefix(f"{plan.phase.name}_") for run_id in schedule}
    if unknown := case.runs.keys() - names:
        raise ValueError(f"Runs outside the schedule: {sorted(unknown)}")
    sections = {
        name: SectionEvidence(plan.digest, {}, (), stop=case.stops.get(name))
        for name in plan.phase.sections
        if name not in case.missing_sections
    }
    records = _Records()
    for run_id, scheduled in schedule.items():
        name = scheduled.section
        if name not in sections:
            continue
        run = run_of(case, scheduled)
        saved = _segments(plan, scheduled, run)
        sections[name] = _section(sections[name], run_id, run, saved)
        if saved:
            records.add(case, scheduled, saved)
    leak = case.leak_passed
    return SecondaryEvidence(
        sections=sections,
        traces=tuple(records.traces),
        outcomes=tuple(records.outcomes),
        audits=tuple(records.audits),
        extracts=records.extracts,
        tool_messages=records.messages,
        spend=records.spend,
        questions=case.questions,
        route_rules=case.rules,
        leak=None if leak is None else LeakCheck(plan.digest, leak),
        fixed_micros=case.fixed_micros,
    )
