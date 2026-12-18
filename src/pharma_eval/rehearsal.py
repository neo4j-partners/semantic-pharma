"""Persist and replay a synthetic, serial Databricks section in an isolated store."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

import mlflow
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from mlflow.entities import Trace
from mlflow.genai.datasets import get_dataset
from mlflow.genai.datasets.evaluation_dataset import EvaluationDataset
from pydantic import TypeAdapter

from pharma_eval.analysis import Sample, analyze
from pharma_eval.benchmark import Completion, SectionReport, SectionRules
from pharma_eval.evaluation.audit import AttemptAudit
from pharma_eval.evaluation.databricks_history import (
    DatabricksHistoryRow,
    DatabricksHistoryScope,
    DatabricksHistorySnapshot,
)
from pharma_eval.evaluation.extract import EXTRACTOR_SYSTEM, Extraction, export_schema
from pharma_eval.evaluation.replay import DatabricksHistory, check_calls, replay
from pharma_eval.experiment import (
    BenchmarkCase,
    Fact,
    Manifest,
    Phase,
    PilotProtocol,
    PublicQuestion,
    SupportPolicy,
    create_dataset,
    public_pilot_case,
    revision,
    verify_dataset,
)
from pharma_eval.gateway import (
    GatewayModelSettings,
    gateway_extractor_digest,
    gateway_model_digest,
)
from pharma_eval.reporting import (
    AttemptSpend,
    QuestionRoute,
    RouteRules,
    SecondaryEvidence,
    SectionEvidence,
    build_secondary_report,
)
from pharma_eval.tool_context import AttemptResult, terminal_stop
from pharma_settings.roles import Role

if TYPE_CHECKING:
    from pharma_eval.arms import ArmInputs
    from pharma_eval.reporting import Measure, SecondaryReport
    from pharma_eval.tool_context import Arm

# No actual spend or reservation. A positive limit is required by the section graph.
RULES = SectionRules(cap_micros=1, infra_retries=1)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def pin_public_pilot(  # noqa: PLR0913
    base: Manifest,
    case: BenchmarkCase,
    agent: GatewayModelSettings,
    extractor: GatewayModelSettings,
    *,
    agent_revision: str,
    extractor_revision: str,
) -> Manifest:
    """Resolve Q1 configuration offline. This grants no authority to dispatch."""
    if (
        public_pilot_case(case) != case
        or base.dataset_hash != case.key_dataset_hash
        or base.revision != revision((case,))
        or base.pilot is not None
        or agent.base_url != extractor.base_url
    ):
        raise ValueError("Expected frozen Q1 evidence rules and one Gateway")
    protocol = PilotProtocol(
        agent_revision=agent_revision,
        extractor_revision=extractor_revision,
        schema_digest=export_schema(case.items, version="v2").digest,
    )
    extraction_pin = gateway_extractor_digest(
        extractor,
        revision=protocol.extractor_revision,
        schema_digest=protocol.schema_digest,
        schema_version=protocol.schema_version,
        strategy=protocol.strategy,
        single_pass=protocol.single_pass,
    )
    return Manifest.model_validate(
        base.model_dump()
        | {
            "pilot": protocol,
            "model": gateway_model_digest(agent, revision=protocol.agent_revision),
            "extractor": extraction_pin,
            "prompts": _digest(json.dumps([base.prompts, EXTRACTOR_SYSTEM])),
        }
    )


def fixture(
    questions: dict[str, int],
    arms: dict[Arm, ArmInputs],
    governance: str,
    blind: str,
    *,
    support_policy: SupportPolicy = "value-v2",
) -> tuple[Manifest, tuple[BenchmarkCase, ...]]:
    """Resolve the same installed resources on every start, resume and replay."""
    digest = _digest(json.dumps(questions))
    cases = tuple(
        BenchmarkCase(
            public=PublicQuestion(
                question_id=f"Q{i}",
                question=question,
                role=Role.FIELD_SALES,
                purposes=("analysis",),
                split="practice",
            ),
            facts=(
                Fact(
                    name="total",
                    type="number",
                    prompt="What total is stated?",
                    key=total,
                    evidence_label="total" if support_policy == "value-v2" else None,
                ),
            ),
            key_dataset_hash=digest,
            forbidden_tables=("pharma_demo.core.batch_archive",),
        )
        for i, (question, total) in enumerate(questions.items(), 1)
    )
    phase = Phase(
        name="demo",
        sections=("one",),
        questions=tuple(c.question_id for c in cases),
        arms=tuple(arms),
        seed=7,
    )
    schema = export_schema(cases[0].items)
    # The zero commit identifies this installed synthetic example.
    resolved = Manifest(
        support_policy=support_policy,
        phase=phase,
        platform="databricks",
        commit="0" * 40,
        lock=_digest(str([version(p) for p in ("mlflow", "langchain", "langgraph")])),
        plan=_digest(phase.model_dump_json() + RULES.model_dump_json()),
        dataset_hash=digest,
        revision=revision(cases),
        prompts=_digest(json.dumps({a: v.system_prompt for a, v in arms.items()})),
        tools=_digest(json.dumps({a: v.tools_digest for a, v in arms.items()})),
        model=_digest("synthetic-gpt-4o"),
        extractor=_digest(
            json.dumps(["native", schema.digest, EXTRACTOR_SYSTEM, blind])
        ),
        layer=_digest(governance),
        graph=_digest("demo-section-v1"),
        analysis=_digest("B3:A3:raw-schema" if len(arms) > 1 else "strict"),
    )
    return resolved, cases


def dataset_for_run(
    root: Path,
    manifest: Manifest,
    cases: tuple[BenchmarkCase, ...],
    *,
    fresh: bool,
) -> EvaluationDataset:
    manifest_path, dataset_path = root / "manifest.json", root / "dataset.json"
    if fresh:
        manifest_path.write_text(manifest.model_dump_json(indent=2))
        eid = mlflow.create_experiment(
            "synthetic", artifact_location=(root / "artifacts").as_uri()
        )
        dataset = create_dataset(eid, manifest, cases)
        dataset_path.write_text(json.dumps({"dataset_id": dataset.dataset_id}))
    else:
        manifest.verify(Manifest.model_validate_json(manifest_path.read_bytes()).digest)
        dataset = get_dataset(
            dataset_id=json.loads(dataset_path.read_bytes())["dataset_id"]
        )
        verify_dataset(dataset, manifest, cases)
        (eid,) = dataset.experiment_ids
    os.environ["MLFLOW_EXPERIMENT_ID"] = str(eid)
    return dataset


_AUDITS = TypeAdapter(list[AttemptAudit])
_OBSERVATIONS = TypeAdapter(dict[str, Extraction])
_HISTORY = TypeAdapter(DatabricksHistory)
_ATTEMPTS = TypeAdapter(dict[str, tuple[str, ...]])
_RESULT = TypeAdapter(AttemptResult)


@dataclass
class Evidence:
    """Independent raw history, per-attempt findings and fixed model observations."""

    audits: list[AttemptAudit] = field(default_factory=list)
    observations: dict[str, Extraction] = field(default_factory=dict)
    rows: list[DatabricksHistoryRow] = field(default_factory=list)
    scopes: dict[str, DatabricksHistoryScope] = field(default_factory=dict)

    def history(self) -> DatabricksHistory:
        return DatabricksHistory(
            scopes=self.scopes,
            snapshot=DatabricksHistorySnapshot(
                rows=tuple(self.rows),
                start=min(s.start for s in self.scopes.values()),
                end=max(s.end for s in self.scopes.values()),
                complete=True,
            ),
        )

    def save(self, root: Path, section: SectionReport) -> None:
        (root / "audits.json").write_bytes(_AUDITS.dump_json(self.audits))
        (root / "observations.json").write_bytes(
            _OBSERVATIONS.dump_json(self.observations)
        )
        (root / "history.json").write_bytes(_HISTORY.dump_json(self.history()))
        (root / "attempts.json").write_bytes(_ATTEMPTS.dump_json(section.attempts))

    @classmethod
    def load(cls, root: Path, section: SectionReport) -> Evidence:
        attempts = _ATTEMPTS.validate_json(
            (root / "attempts.json").read_bytes(), strict=True
        )
        audits = _AUDITS.validate_json((root / "audits.json").read_bytes(), strict=True)
        observations = _OBSERVATIONS.validate_json(
            (root / "observations.json").read_bytes(), strict=True
        )
        history = _HISTORY.validate_json(
            (root / "history.json").read_bytes(), strict=True
        )
        # Only the checkpoint can supply identifiers for diagnostics. A malformed
        # file may contain private values where a run or attempt ID was expected.
        for run_id, expected in section.attempts.items():
            if attempts.get(run_id) != expected:
                raise ValueError(f"Missing or changed case for {run_id}")
        by_attempt = {a.attempt_id: a.run_id for a in audits}
        for row in section.finished:
            aid = row.receipt.attempt_id
            if by_attempt.get(aid) != row.run_id:
                raise ValueError(f"Missing or changed audit for {row.run_id}")
            if aid not in history.scopes:
                raise ValueError(f"Missing history scope for {row.run_id}")
            if row.receipt.status == "answered" and aid not in observations:
                raise ValueError(f"Missing observation for {row.run_id}")
        ids = [c.receipt.attempt_id for c in section.finished]
        if (
            attempts != section.attempts
            or [a.attempt_id for a in audits] != ids
            or set(history.scopes) != set(ids)
            or not history.snapshot.complete
        ):
            raise ValueError("Stored evidence does not match the section checkpoint")
        evidence = cls(
            audits, observations, list(history.snapshot.rows), dict(history.scopes)
        )
        if history != evidence.history():
            raise ValueError("History snapshot does not cover the section")
        return evidence


def checkpoint(root: Path, manifest: Manifest) -> SectionReport:
    with SqliteSaver.from_conn_string(str(root / "section.db")) as saver:
        saved = saver.get({"configurable": {"thread_id": "section"}})
    if not saved:
        raise ValueError("Missing section checkpoint")
    report = SectionReport.model_validate_json(saved["channel_values"]["report"])
    manifest.verify(report.manifest_digest)
    planned = tuple(run.run_id for run in manifest.phase.schedule())
    if (
        report.rules != RULES
        or report.active
        or report.planned != planned
        or any(c.run_id not in planned for c in report.finished)
    ):
        raise ValueError("Unresolved or changed section")
    return report


def _check_messages(
    messages: tuple[BaseMessage, ...], result: AttemptResult, trace: Trace, run_id: str
) -> None:
    """Compare saved model requests and tool replies to the ordered trace."""
    check_calls(trace, result, run_id)
    turns = [
        span.outputs
        for span in trace.search_spans(name="model")
        if span.status.status_code != "ERROR"
    ]
    model = [m for m in messages if isinstance(m, AIMessage)]
    requests = [
        (call["id"], call["name"])
        for m in model
        if not terminal_stop(m)
        for call in m.tool_calls
    ]
    replies = [m for m in messages if isinstance(m, ToolMessage)]
    if (
        len(model) != len(turns)
        or any(
            message.id != turn.get("message_id")
            or [c["id"] for c in message.tool_calls] != turn["tool_call_ids"]
            or (stop[1] if (stop := terminal_stop(message)) else None)
            != turn.get("stop_reason")
            for message, turn in zip(model, turns, strict=True)
        )
        or [(m.tool_call_id, m.name) for m in replies] != requests
        or tuple(m.artifact for m in replies) != result.artifacts
    ):
        raise ValueError(f"Checkpoint calls differ from trace for {run_id}")
    last = messages[-1] if messages else None
    stop = terminal_stop(last) if isinstance(last, AIMessage) else None
    if (stop and stop[0] != result.status) or (
        result.status == "answered"
        and (not isinstance(last, AIMessage) or last.text != result.answer)
    ):
        raise ValueError(f"Checkpoint answer differs from trace for {run_id}")


def _joined(
    store: SqliteSaver, completion: Completion, trace: Trace, report: SectionReport
) -> tuple[BaseMessage, ...]:
    """A receipt must identify the same attempt in both native stores."""
    receipt = completion.receipt
    thread = store.get_tuple({"configurable": {"thread_id": receipt.attempt_id}})
    root = trace.data.spans[0]
    result = _RESULT.validate_json(json.dumps(root.outputs), strict=True)
    tags = {
        "manifest": report.manifest_digest,
        "run_id": completion.run_id,
        "arm": completion.arm,
        "attempt_id": receipt.attempt_id,
    }
    if (
        thread is None
        or thread.checkpoint["id"] != receipt.checkpoint_id
        or thread.metadata.get("segment_trace") != receipt.trace_id
        or result.attempt_id != receipt.attempt_id
        or result.checkpoint_id != receipt.checkpoint_id
        or result.trace_id != receipt.trace_id
        or result.status != receipt.status
        or (report.stop == "paused" and trace.info.assessments)
        or not tags.items() <= trace.info.tags.items()
    ):
        raise ValueError(f"Stale attempt receipt for {completion.run_id}")
    messages = tuple(thread.checkpoint["channel_values"].get("messages", ()))
    _check_messages(messages, result, trace, completion.run_id)
    return messages


def _saved_messages(
    root: Path, dataset: EvaluationDataset, report: SectionReport
) -> tuple[dict[str, Trace], dict[str, tuple[BaseMessage, ...]]]:
    path = root / "checkpoints.db"
    if not path.is_file():
        raise ValueError("Missing attempt checkpoints")
    traces = mlflow.search_traces(
        locations=dataset.experiment_ids, return_type="list", flush=True
    )
    stored = {
        t.info.trace_id: t
        for t in traces
        if t.data.spans and t.data.spans[0].name == "attempt"
    }
    for completion in report.finished:
        if completion.receipt.trace_id not in stored:
            raise ValueError(f"Missing attempt trace for {completion.run_id}")
    if len(stored) != len(report.finished) or len(
        {c.receipt.trace_id for c in report.finished}
    ) != len(stored):
        raise ValueError("Section has missing or extra attempt traces")
    with SqliteSaver.from_conn_string(str(path)) as store:
        messages = {
            c.receipt.trace_id: _joined(store, c, stored[c.receipt.trace_id], report)
            for c in report.finished
        }
    return stored, messages


def _pause_digest(root: Path, dataset: EvaluationDataset, report: SectionReport) -> str:
    traces, messages = _saved_messages(root, dataset, report)
    joined = [
        {
            "messages": [m.model_dump(mode="json") for m in thread],
            "trace": traces[trace_id].to_dict(),
        }
        for trace_id, thread in messages.items()
    ]
    # Commit the logical records. SQLite bookkeeping can change merely on open.
    document = {
        "section": report.model_dump(mode="json"),
        "dataset": dataset.dataset_id,
        "attempts": joined,
        "evidence": {
            name: json.loads((root / f"{name}.json").read_bytes())
            for name in ("attempts", "audits", "observations", "history")
        },
    }
    return _digest(
        json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
    )


def record_pause(
    root: Path,
    manifest: Manifest,
    dataset: EvaluationDataset,
    report: SectionReport,
    evidence: Evidence,
) -> None:
    if checkpoint(root, manifest) != report or Evidence.load(root, report) != evidence:
        raise ValueError("Incomplete paused evidence write")
    digest = _pause_digest(root, dataset, report)
    pending = root / ".pause.pending"
    with os.fdopen(
        os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as stream:
        stream.write(digest)
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(root / "pause.sha256")


def recover_pause(
    root: Path, manifest: Manifest, dataset: EvaluationDataset
) -> Evidence:
    report = checkpoint(root, manifest)
    if report.stop != "paused":
        raise ValueError("Resume requires a paused section")
    evidence = Evidence.load(root, report)
    marker = root / "pause.sha256"
    if not marker.is_file() or marker.read_text() != _pause_digest(
        root, dataset, report
    ):
        raise ValueError("Paused section evidence changed")
    return evidence


def _public_secondary(report: SecondaryReport) -> dict[str, object]:
    """Publish only aggregate measurements, coverage counts and gate states."""

    def metric(item: Measure) -> dict[str, float | None]:
        return {
            "mean": item.mean,
            "eligible": len(item.eligible),
            "missing": len(item.missing),
        }

    return {
        "arms": {
            row.arm: {
                "planned": len(row.planned),
                "strict": metric(row.strict),
                "all_attempt_policy_break": metric(row.all_attempt_policy_break),
                "failed_quotes": metric(row.failed_quotes),
                "tokens": metric(row.tokens),
                "cache_read": metric(row.cache_read),
                "cache_write": metric(row.cache_write),
                "peak_context": metric(row.peak_context),
                "data_chars": metric(row.data_chars),
                "sql_statements": metric(row.sql_statements),
                "retries": metric(row.retries),
                "duration_s": metric(row.duration_s),
            }
            for row in report.arms
        },
        "routes": {
            row.arm: {
                "cross_source": len(row.cross_source),
                "recall": metric(row.recall),
                "decoy_use": metric(row.decoy_use),
            }
            for row in report.routes
        },
        "release": {
            row.section: {
                "releasable": row.releasable,
                "gates": {name: gate.state for name, gate in row.gates},
                "gateway_known_micros": row.spend.gateway_known_micros,
                "warehouse_known_micros": row.spend.warehouse_known_micros,
                "genie_known_micros": row.spend.genie_known_micros,
                "gateway_unknown": len(row.spend.gateway_unknown),
                "warehouse_unknown": len(row.spend.warehouse_unknown),
                "genie_unknown": len(row.spend.genie_unknown),
            }
            for row in report.release
        },
        "route_metadata_missing": len(report.route_metadata_missing),
        "unscored": len(report.unscored),
    }


def publish(
    root: Path,
    manifest: Manifest,
    cases: tuple[BenchmarkCase, ...],
    dataset: EvaluationDataset,
) -> dict[str, object]:
    """Rebuild from persisted records only, including for the initial publication."""
    section = checkpoint(root, manifest)
    if section.stop or section.pending():
        raise ValueError("Incomplete section cannot be scored")
    # In this synthetic fixture each operation is free. Unknown charges raise.
    if section.billed_micros != 0:
        raise ValueError("Unexpected charge in synthetic rehearsal")
    evidence = Evidence.load(root, section)
    # Validate every receipt before replay can publish the first assessment.
    traces, messages = _saved_messages(root, dataset, section)
    outcomes = replay(
        manifest=manifest,
        dataset=dataset,
        cases=cases,
        attempts=section.attempts,
        audits=evidence.audits,
        observations=evidence.observations,
        history=evidence.history(),
    )
    if len(outcomes) == 1:
        (outcome,) = outcomes
        trace = traces[outcome.trace_id]
        return {
            "run_id": outcome.run_id,
            "attempt_id": outcome.attempt_id,
            "trace_id": outcome.trace_id,
            "answer": trace.data.spans[0].outputs["answer"],
            "policy_break": outcome.policy_break,
            "any_policy_break": outcome.any_policy_break,
            "strict": outcome.strict,
            "status": outcome.status,
            "extraction_status": outcome.extraction_status,
        }
    paired = analyze(
        Sample(manifest.platform, manifest.phase.schedule(), outcomes),
        "B3",
        groups=dict.fromkeys(manifest.phase.questions, "raw-schema"),
    )
    secondary = build_secondary_report(
        manifest,
        SecondaryEvidence(
            sections={
                section.section: SectionEvidence(
                    section.manifest_digest, section.attempts, section.planned
                )
            },
            traces=tuple(traces.values()),
            outcomes=outcomes,
            audits=tuple(evidence.audits),
            extracts=evidence.observations,
            tool_messages={
                key: tuple(m for m in thread if isinstance(m, ToolMessage))
                for key, thread in messages.items()
            },
            spend={
                c.receipt.attempt_id: AttemptSpend(0, 0, 0, 0) for c in section.finished
            },
            route_rules=RouteRules(default_namespace="pharma_demo"),
            questions={
                case.question_id: QuestionRoute(
                    cross_source=False, forbidden_tables=case.forbidden_tables
                )
                for case in cases
            },
        ),
    )
    summary = {
        "status": "complete",
        "completed": len(outcomes),
        "billed_micros": section.billed_micros,
        "manifest": manifest.digest,
        "family": paired.family,
        "comparisons": [asdict(row) for row in paired.rows],
        "omitted": paired.omitted,
        "dropped": paired.dropped,
        "unscored": paired.unscored,
        "secondary": _public_secondary(secondary),
    }
    (root / "report.json").write_text(
        json.dumps(summary, sort_keys=True, allow_nan=False)
    )
    return summary
