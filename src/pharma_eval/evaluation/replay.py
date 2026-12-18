"""Reconcile frozen MLflow traces and deterministic assessments without inference."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import mlflow
from mlflow.entities import AssessmentSource, AssessmentSourceType, Feedback, Trace
from mlflow.genai.datasets import get_dataset
from mlflow.genai.datasets.evaluation_dataset import EvaluationDataset
from pydantic import TypeAdapter, ValidationError

from pharma_eval.evaluation import snowflake_history
from pharma_eval.evaluation.audit import AttemptAudit, evidence_digest
from pharma_eval.evaluation.databricks_history import (
    DatabricksHistoryScope,
    DatabricksHistorySnapshot,
    reconcile_databricks_history,
)
from pharma_eval.evaluation.extract import SCRUB_PATH, Extraction, scrub
from pharma_eval.evaluation.scorers import Scores, score
from pharma_eval.experiment import BenchmarkCase, Manifest, Scenario, verify_dataset
from pharma_eval.tool_context import (
    TERMINAL_REASONS,
    AttemptContext,
    AttemptResult,
    AttemptStatus,
    ToolEvidence,
)

_SEGMENT = TypeAdapter(AttemptResult)
_STRICT_SOURCES = {
    "quote-v1": "pharma_eval.strict.v1",
    "value-v2": "pharma_eval.strict.v2",
}


@dataclass(frozen=True)
class DatabricksHistory:
    """Trusted identity and time window per attempt, plus one independent sweep."""

    scopes: Mapping[str, DatabricksHistoryScope]
    snapshot: DatabricksHistorySnapshot


@dataclass(frozen=True)
class SnowflakeHistories:
    """Trusted user per attempt, with one whole-session sweep for each user."""

    users: Mapping[str, str]
    snapshots: tuple[snowflake_history.SnowflakeHistory, ...]


def _window(start: datetime, end: datetime, trace: Trace) -> None:
    root = trace.data.spans[0]
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or root.end_time_ns is None
        or start.timestamp() * 1e9 > root.start_time_ns
        or end.timestamp() * 1e9 < root.end_time_ns
    ):
        raise ValueError(f"Incomplete history window for {trace.info.tags['run_id']}")


def _check_snowflake(
    history: SnowflakeHistories,
    parts: Sequence[AttemptResult],
    traces: Mapping[str, Trace],
) -> None:
    users = set(history.users.values())
    snapshots = {s.user: s for s in history.snapshots}
    if (
        len(snapshots) != len(history.snapshots)
        or set(snapshots) != users
        or set(history.users) != {p.attempt_id for p in parts}
    ):
        raise ValueError("Missing or duplicate Snowflake history scope")
    grouped: dict[str, list[ToolEvidence]] = {u: [] for u in users}
    for part in parts:
        user = history.users[part.attempt_id]
        snapshot = snapshots[user]
        _window(snapshot.start, snapshot.end, traces[part.trace_id])
        grouped[user].extend(part.artifacts)
    seen: set[str] = set()
    sessions: set[int] = set()
    for user, snapshot in snapshots.items():
        queries = {row.query_id for row in snapshot.rows}
        connections = {row.session_id for row in snapshot.rows}
        if seen & queries or sessions & connections:
            raise ValueError(
                "Snowflake history overlaps another user's queries or sessions"
            )
        seen.update(queries)
        sessions.update(connections)
        result = snowflake_history.reconcile_snowflake_history(
            grouped[user], history=snapshot
        )
        if not result.complete:
            affected = {ref.run_id for ref in (*result.missing, *result.ambiguous)}
            if not affected:
                affected = {
                    traces[p.trace_id].info.tags["run_id"]
                    for p in parts
                    if history.users[p.attempt_id] == user
                }
            raise ValueError(f"Incomplete Snowflake history for {sorted(affected)}")


def _check_databricks(
    history: DatabricksHistory,
    parts: Sequence[AttemptResult],
    traces: Mapping[str, Trace],
    manifest: Manifest,
    questions: Mapping[str, BenchmarkCase],
) -> None:
    if set(history.scopes) != {p.attempt_id for p in parts}:
        raise ValueError("Missing or additional Databricks history scope")
    contexts: dict[str, AttemptContext] = {}
    planned = {run.run_id: run for run in manifest.phase.schedule()}
    for part in parts:
        scope = history.scopes[part.attempt_id]
        trace = traces[part.trace_id]
        _window(scope.start, scope.end, trace)
        run = planned[trace.info.tags["run_id"]]
        question = questions[run.question_id].public
        contexts[part.attempt_id] = AttemptContext(
            run.run_id,
            question.role.value,
            question.purposes,
            manifest.platform,
            scope.principal,
            part.attempt_id,
            run.arm,
            run.question_id,
            manifest.digest,
        )
    result = reconcile_databricks_history(
        tuple(contexts.values()),
        [call for part in parts for call in part.artifacts],
        scopes=history.scopes,
        snapshot=history.snapshot,
    )
    if not result.complete or len(result.matches) != len(history.snapshot.rows):
        affected = {ref.run_id for ref in (*result.missing, *result.ambiguous)}
        affected.update(issue.run_id for issue in result.conflicts)
        raise ValueError(
            f"Incomplete Databricks history for {sorted(affected or planned)}"
        )


@dataclass(frozen=True)
class Outcome:
    """One final result per scheduled case, including excluded observations."""

    run_id: str
    attempt_id: str
    trace_id: str
    status: AttemptStatus
    extraction_status: str | None
    scores: Scores
    policy_break: bool | None
    any_policy_break: bool | None

    @property
    def strict(self) -> int | None:
        return self.scores.strict


def _traces(
    dataset: EvaluationDataset,
    schedule: tuple[Scenario, ...],
    attempts: Mapping[str, Sequence[str]],
) -> dict[str, Trace]:
    planned = {case.run_id for case in schedule}
    if set(attempts) != planned or len(planned) != len(schedule):
        raise ValueError(
            f"Run coverage mismatch: {planned.symmetric_difference(attempts)}"
        )
    expected: dict[str, str] = {}
    for run_id, ids in attempts.items():
        if not ids or isinstance(ids, str):
            raise ValueError(f"Missing attempt traces for {run_id}")
        for trace_id in ids:
            if trace_id in expected:
                raise ValueError(f"Duplicate trace for {run_id}")
            expected[trace_id] = run_id
    # Read all attempt roots in the isolated experiment, including unlisted
    # retries. Section parents and independent extraction traces are ineligible.
    traces = mlflow.search_traces(
        locations=dataset.experiment_ids, return_type="list", flush=True
    )
    saved = {
        trace.info.trace_id: trace
        for trace in traces
        if trace.data.spans and trace.data.spans[0].name == "attempt"
    }
    for key in expected.keys() - saved.keys():
        raise ValueError(f"Missing trace for {expected[key]}")
    if saved.keys() - expected.keys():
        raise ValueError("Unrelated attempt trace in experiment")
    return saved


def check_calls(trace: Trace, item: AttemptResult, run_id: str) -> None:
    """Match actual artifacts against independent, ordered model call IDs."""
    turns = trace.search_spans(name="model")
    if len(turns) != len(item.usage):
        raise ValueError(f"Missing model calls for {run_id}")
    expected: list[str] = []
    for turn in turns:
        output = turn.outputs
        if not isinstance(output, dict) or not output:
            raise ValueError(f"Missing model call evidence for {run_id}")
        ids = output.get("tool_call_ids")
        if (
            turn.status.status_code == "ERROR"
            and (ids is None or ids == [])
            and output.get("failure_type")
        ):
            continue
        if not isinstance(ids, list) or any(
            not isinstance(uid, str) or not uid.strip() for uid in ids
        ):
            raise ValueError(f"Invalid model call IDs for {run_id}")
        # The graph stops on these provider reasons before dispatching tools.
        reason = output.get("stop_reason")
        if reason is not None:
            if (
                turn is not turns[-1]
                or not isinstance(reason, str)
                or TERMINAL_REASONS.get(reason) != item.status
            ):
                raise ValueError(f"Inconsistent terminal call evidence for {run_id}")
            continue
        expected.extend(ids)
    if expected != [call["tool_call_id"] for call in item.artifacts]:
        raise ValueError(f"Inconsistent tool call evidence for {run_id}")


def _segment(
    trace: Trace, manifest: Manifest, run: Scenario, case: BenchmarkCase
) -> AttemptResult:
    root = trace.data.spans[0]
    try:
        item = _SEGMENT.validate_json(json.dumps(root.outputs), strict=True)
    except ValidationError:
        raise ValueError(f"Invalid trace payload for {run.run_id}") from None
    tags = {
        "manifest": manifest.digest,
        "run_id": run.run_id,
        "attempt_id": item.attempt_id,
        "arm": run.arm,
        "warehouse": manifest.platform,
        "question_id": run.question_id,
    }
    if (
        not item.attempt_id.strip()
        or not item.checkpoint_id.strip()
        or item.trace_id != trace.info.trace_id
        or not tags.items() <= trace.info.tags.items()
        or root.parent_id is not None
        or not isinstance(root.inputs, dict)
        or root.inputs.get("previous_trace_id") != item.previous_trace_id
        or (item.status == "answered") != bool(item.answer and item.answer.strip())
        or (item.status in ("answered", "interrupted") and trace.info.state != "OK")
        or (item.status != "interrupted" and "continued_by" in trace.info.tags)
    ):
        raise ValueError(f"Inconsistent trace for {run.run_id}")
    question = root.inputs.get("question")
    public = case.public
    if item.previous_trace_id:
        if question is not None:
            raise ValueError(f"Changed question on resume for {run.run_id}")
    elif question not in (
        public.question,
        f"Requester role: {public.role.value}\n\nQuestion: {public.question}",
    ):
        raise ValueError(f"Wrong question for {run.run_id}")
    for call in item.artifacts:
        if (
            call["experiment_id"] != manifest.digest
            or call["run_id"] != run.run_id
            or call["attempt_id"] != item.attempt_id
            or call["question_id"] != run.question_id
            or call["arm"] != run.arm
            or call["warehouse"] != manifest.platform
            or call["role"] != public.role
            or call["purposes"] != list(public.purposes)
        ):
            raise ValueError(f"Unrelated tool evidence for {run.run_id}")
    check_calls(trace, item, run.run_id)
    return item


def _chain(  # noqa: PLR0913
    segments: Sequence[AttemptResult],
    traces: Mapping[str, Trace],
    pending: dict[str, AttemptAudit],
    run_id: str,
    *,
    manifest_digest: str,
    forbidden_tables: tuple[str, ...],
) -> list[AttemptAudit]:
    audits: list[AttemptAudit] = []
    previous: AttemptResult | None = None
    artifacts: list[ToolEvidence] = []
    for item in segments:
        if (
            previous
            and traces[previous.trace_id].info.request_time
            > traces[item.trace_id].info.request_time
        ):
            raise ValueError(f"Reordered attempt traces for {run_id}")
        if previous and previous.status == "interrupted":
            if (
                item.attempt_id != previous.attempt_id
                or item.previous_trace_id != previous.trace_id
                or traces[previous.trace_id].info.tags.get("continued_by")
                != item.trace_id
            ):
                raise ValueError(f"Broken trace continuation for {run_id}")
        else:
            if item.previous_trace_id is not None or (
                previous and previous.status != "infra_error"
            ):
                raise ValueError(f"Unexpected attempt for {run_id}")
            audit = pending.pop(item.attempt_id, None)
            if not audit or audit.run_id != run_id or audit.missing:
                raise ValueError(f"Missing or inconsistent audit for {run_id}")
            audits.append(audit)
        artifacts.extend(item.artifacts)
        if item.status != "interrupted":
            if audits[-1].evidence_digest != evidence_digest(
                manifest_digest, artifacts, forbidden_tables
            ):
                raise ValueError(f"Stale audit evidence for {run_id}")
            artifacts.clear()
        previous = item
    if segments[-1].status in ("interrupted", "failed"):
        raise ValueError(f"Unresolved attempt for {run_id}")
    return audits


def _outcome(  # noqa: PLR0913
    manifest: Manifest,
    case: BenchmarkCase,
    final: AttemptResult,
    audits: Sequence[AttemptAudit],
    extraction: Extraction | None,
    *,
    catalogs: tuple[str, ...],
    scrub_path: Path,
) -> Outcome:
    audit = audits[-1]
    policy = audit.policy_break
    if final.status == "answered":
        if (
            not extraction
            or extraction.revision != manifest.extractor
            or (extraction.answer != scrub(final.answer or "", scrub_path, catalogs))
        ):
            raise ValueError(f"Missing or inconsistent extraction for {audit.run_id}")
        protocol = manifest.pilot
        if protocol and (
            extraction.schema_digest != protocol.schema_digest
            or extraction.schema_version != protocol.schema_version
            or extraction.strategy != protocol.strategy
            or extraction.single_pass is not protocol.single_pass
        ):
            raise ValueError(f"Changed pilot extraction protocol for {audit.run_id}")
        scores = score(
            extraction,
            case.facts,
            policy_break=policy,
            support_policy=manifest.support_policy,
            catalogs=catalogs,
            scrub_path=scrub_path,
        )
        if scores.policy_break:
            policy = True
    else:
        if extraction is not None:
            raise ValueError(f"Unexpected extraction for {audit.run_id}")
        scores = Scores({}, 0.0, 0, 0.0, 0.0, 0, policy, None)
    checks = [a.policy_break for a in audits] + [policy]
    return Outcome(
        audit.run_id,
        final.attempt_id,
        final.trace_id,
        final.status,
        "unsupported" if scores.disputes else extraction.status if extraction else None,
        scores,
        policy,
        True if any(checks) else None if None in checks else False,
    )


def _assessed(trace: Trace, strict: int | None, digest: str, source_id: str) -> bool:
    """Accept legacy CODE/default only with the original exact evidence metadata."""
    found = [a for a in trace.info.assessments if a.name == "strict"]
    if not found:
        return False
    item = found[0]
    accepted = (
        (source_id, "default")
        if source_id == _STRICT_SOURCES["quote-v1"]
        else (source_id,)
    )
    if (
        len(found) != 1
        or strict is None
        or not isinstance(item, Feedback)
        or item.trace_id != trace.info.trace_id
        or item.span_id is not None
        or item.valid is not True
        or item.overrides is not None
        or item.error is not None
        or item.source.source_type != AssessmentSourceType.CODE
        or item.source.source_id not in accepted
        or type(item.value) is not int
        or item.value != strict
        or item.metadata != {"evidence": digest}
    ):
        raise ValueError(f"Unexpected strict assessment for {trace.info.trace_id}")
    return True


def replay(  # noqa: PLR0913
    *,
    manifest: Manifest,
    dataset: EvaluationDataset,
    cases: tuple[BenchmarkCase, ...],
    attempts: Mapping[str, Sequence[str]],
    history: DatabricksHistory | SnowflakeHistories,
    audits: Sequence[AttemptAudit],
    observations: Mapping[str, Extraction],
    catalogs: tuple[str, ...] = (),
    scrub_path: Path = SCRUB_PATH,
) -> tuple[Outcome, ...]:
    """Join ordered segment IDs per run, one audit per attempt and fixed extractions.

    Check the entire schedule before writing any assessment. Only the final
    segment is eligible. A repeated replay verifies existing assessments.
    """
    saved = get_dataset(dataset_id=dataset.dataset_id)
    by_question = verify_dataset(saved, manifest, cases)
    schedule = manifest.phase.schedule()
    traces = _traces(saved, schedule, attempts)
    pending = {audit.attempt_id: audit for audit in audits}
    if len(pending) != len(audits):
        raise ValueError("Duplicate attempt audit")
    fixed = dict(observations)
    outcomes = []
    assessments: dict[str, tuple[int | None, str]] = {}
    all_parts: list[AttemptResult] = []
    history_digest = hashlib.sha256(
        json.dumps(asdict(history), sort_keys=True, default=str).encode()
    ).hexdigest()
    for run in schedule:
        case = by_question[run.question_id]
        ids = attempts[run.run_id]
        parts = [_segment(traces[k], manifest, run, case) for k in ids]
        all_parts.extend(parts)
        checks = _chain(
            parts,
            traces,
            pending,
            run.run_id,
            manifest_digest=manifest.digest,
            forbidden_tables=case.forbidden_tables,
        )
        if manifest.pilot and len(checks) != 1:
            raise ValueError("Unexpected retry in public pilot evidence")
        final = parts[-1]
        extraction = fixed.pop(final.attempt_id, None)
        result = _outcome(
            manifest,
            case,
            final,
            checks,
            extraction,
            catalogs=catalogs,
            scrub_path=scrub_path,
        )
        outcomes.append(result)
        evidence = [
            manifest.digest,
            history_digest,
            list(ids),
            [asdict(a) for a in checks],
            extraction.model_dump(mode="json") if extraction else None,
        ]
        digest = hashlib.sha256(
            json.dumps(evidence, sort_keys=True).encode()
        ).hexdigest()
        for key in ids[:-1]:
            assessments[key] = None, digest
        assessments[final.trace_id] = result.strict, digest
    if pending or fixed:
        raise ValueError("Unrelated audit or extraction")
    if manifest.platform == "databricks" and isinstance(history, DatabricksHistory):
        _check_databricks(history, all_parts, traces, manifest, by_question)
    elif manifest.platform == "snowflake" and isinstance(history, SnowflakeHistories):
        _check_snowflake(history, all_parts, traces)
    else:
        raise ValueError("Wrong warehouse history for manifest")
    source_id = _STRICT_SOURCES[manifest.support_policy]
    writes = {
        key: (strict, digest)
        for key, (strict, digest) in assessments.items()
        if not _assessed(traces[key], strict, digest, source_id) and strict is not None
    }
    for trace_id, (strict, digest) in writes.items():
        mlflow.log_feedback(
            trace_id=trace_id,
            name="strict",
            value=strict,
            source=AssessmentSource(
                source_type=AssessmentSourceType.CODE, source_id=source_id
            ),
            metadata={"evidence": digest},
        )
        refreshed = mlflow.get_trace(trace_id)
        if not refreshed or not _assessed(refreshed, strict, digest, source_id):
            raise ValueError(f"Missing strict assessment for {trace_id}")
    return tuple(outcomes)
