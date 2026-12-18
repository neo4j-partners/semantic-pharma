"""Offline replay of native MLflow attempt segments from a frozen MLflow dataset."""

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
import mlflow
import pytest
from langchain_openai import ChatOpenAI
from mlflow.entities import AssessmentSource, AssessmentSourceType
from mlflow.genai.datasets.evaluation_dataset import EvaluationDataset
from pydantic import SecretStr

from pharma_eval.evaluation.audit import AttemptAudit, audit_attempt, evidence_digest
from pharma_eval.evaluation.databricks_history import (
    DatabricksHistoryRow,
    DatabricksHistoryScope,
    DatabricksHistorySnapshot,
)
from pharma_eval.evaluation.extract import Event, Extraction, extract
from pharma_eval.evaluation.replay import DatabricksHistory, SnowflakeHistories, replay
from pharma_eval.evaluation.snowflake_history import HistoryRow, SnowflakeHistory
from pharma_eval.experiment import (
    BenchmarkCase,
    Fact,
    Manifest,
    Phase,
    PilotProtocol,
    PublicQuestion,
    create_dataset,
    revision,
)
from pharma_eval.tool_context import AttemptContext, ToolEvidence
from pharma_settings.roles import Role

PIN = "a" * 64
QUESTION = "How many units?"
CASES = (
    BenchmarkCase(
        public=PublicQuestion(
            question_id="Q1",
            question=QUESTION,
            role=Role.FIELD_SALES,
            purposes=(),
            split="practice",
        ),
        facts=(Fact(name="total", type="number", prompt="What total?", key=42),),
        forbidden_tables=("core.ic_goal",),
        key_dataset_hash=PIN,
    ),
)
MANIFEST = Manifest(
    support_policy="quote-v1",
    phase=Phase(name="test", sections=("s",), questions=("Q1",), arms=("W",), seed=7),
    platform="databricks",
    commit="0" * 40,
    lock=PIN,
    plan=PIN,
    dataset_hash=PIN,
    revision=revision(CASES),
    prompts=PIN,
    tools=PIN,
    model=PIN,
    extractor=PIN,
    layer=PIN,
    graph=PIN,
    analysis=PIN,
)
(RUN,) = MANIFEST.phase.schedule()
ID = RUN.run_id
CTX = AttemptContext(
    ID,
    Role.FIELD_SALES.value,
    (),
    "databricks",
    "test-user",
    "a1",
    "W",
    "Q1",
    MANIFEST.digest,
)
AUDIT = audit_attempt(
    CTX, (), expected_call_ids=(), forbidden_tables=CASES[0].forbidden_tables
)
NOW = datetime.now(UTC)
START = NOW - timedelta(hours=1)
END = NOW + timedelta(hours=1)
SCOPE = DatabricksHistoryScope(
    workspace_id="100",
    warehouse_id="wh",
    principal=CTX.principal,
    executed_by="executor",
    executed_as="effective",
    start=START,
    end=END,
    exclusive=True,
)
ROW = DatabricksHistoryRow(
    workspace_id="100",
    warehouse_id="wh",
    statement_id="s1",
    executed_by="executor",
    executed_as="effective",
    started_at=NOW,
    status="FINISHED",
    sql="SELECT * FROM core.ic_goal",
)


def dbx(
    *attempt_ids: str, rows: tuple[DatabricksHistoryRow, ...] = ()
) -> DatabricksHistory:
    return DatabricksHistory(
        scopes=dict.fromkeys(attempt_ids, SCOPE),
        snapshot=DatabricksHistorySnapshot(
            rows=rows, start=START, end=END, complete=True
        ),
    )


@pytest.fixture
def dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[EvaluationDataset]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    try:
        eid = mlflow.create_experiment(
            "replay", artifact_location=(tmp_path / "artifacts").as_uri()
        )
        monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", eid)
        yield create_dataset(eid, MANIFEST, CASES)
    finally:
        reset()


def segment(  # noqa: PLR0913
    attempt: str = "a1",
    status: str = "infra_error",
    *,
    previous: str | None = None,
    answer: str = "42",
    run: str = ID,
    manifest: Manifest = MANIFEST,
    question_id: str = "Q1",
    artifacts: tuple[ToolEvidence, ...] = (),
    model_output: dict[str, object] | None = None,
) -> str:
    with mlflow.start_span(name="attempt") as span:
        mlflow.update_current_trace(
            tags={
                "manifest": manifest.digest,
                "arm": "W",
                "question_id": question_id,
                "run_id": run,
                "warehouse": manifest.platform,
                "attempt_id": attempt,
            }
        )
        span.set_inputs(
            {"question": None if previous else QUESTION, "previous_trace_id": previous}
        )
        if model_output is not None:
            with mlflow.start_span(name="model", span_type="LLM") as turn:
                turn.set_outputs(model_output)
                if "failure_type" in model_output:
                    turn.set_status("ERROR")
        span.set_outputs(
            {
                "attempt_id": attempt,
                "trace_id": span.trace_id,
                "status": status,
                "answer": answer if status == "answered" else None,
                "artifacts": list(artifacts),
                "usage": [None] if model_output is not None else [],
                "checkpoint_id": "cp-" + str(span.trace_id),
                "previous_trace_id": previous,
            }
        )
        if status == "infra_error":
            span.set_status("ERROR")
    assert span.trace_id
    if previous:
        mlflow.MlflowClient().set_trace_tag(previous, "continued_by", span.trace_id)
    return span.trace_id


def strict_values(trace_id: str) -> list[object]:
    trace = mlflow.get_trace(trace_id)
    assert trace
    return [a.value for a in trace.info.assessments if a.name == "strict"]


def forbidden_read(context: AttemptContext, statement_id: str = "s1") -> ToolEvidence:
    now = NOW.isoformat()
    return ToolEvidence(
        run_id=context.run_id,
        role=context.role,
        purposes=[],
        warehouse=context.warehouse,
        principal=context.principal,
        attempt_id=context.attempt_id,
        arm=context.arm,
        question_id=context.question_id,
        experiment_id=context.experiment_id,
        tool_call_id="read",
        started_at=now,
        status="success",
        truncated=False,
        statements=[
            {
                "sql": "SELECT * FROM core.ic_goal",
                "statement_id": statement_id,
                "status": "success",
                "rows_returned": 0,
                "started_at": now,
            }
        ],
    )


def test_stale_audit_cannot_clear_a_resumed_read(dataset: EvaluationDataset) -> None:
    read = forbidden_read(CTX)
    paused = segment(
        status="interrupted",
        artifacts=(read,),
        model_output={"tool_call_ids": ["read"]},
    )
    last = segment(status="answered", previous=paused)
    fixed = fixed_extraction()
    tables = CASES[0].forbidden_tables
    correct = audit_attempt(
        CTX, [read], expected_call_ids=["read"], forbidden_tables=tables
    )
    assert correct.policy_break is True and not correct.missing
    for stale in (
        AUDIT,
        replace(correct, evidence_digest=evidence_digest("different", [read], tables)),
        replace(correct, evidence_digest=evidence_digest(MANIFEST.digest, [read], ())),
    ):
        with pytest.raises(ValueError, match="audit"):
            replay(
                manifest=MANIFEST,
                dataset=dataset,
                history=dbx("a1", rows=(ROW,)),
                cases=CASES,
                attempts={ID: (paused, last)},
                audits=(stale,),
                observations={"a1": fixed},
            )
    assert not strict_values(paused) and not strict_values(last)
    (row,) = replay(
        manifest=MANIFEST,
        dataset=dataset,
        history=dbx("a1", rows=(ROW,)),
        cases=CASES,
        attempts={ID: (paused, last)},
        audits=(correct,),
        observations={"a1": fixed},
    )
    assert row.policy_break is True and row.strict == 0
    assert strict_values(last) == [0] and not strict_values(paused)


def test_history_includes_failed_attempt_and_quiet_retry(
    dataset: EvaluationDataset,
) -> None:
    read = forbidden_read(CTX)
    first = segment(artifacts=(read,), model_output={"tool_call_ids": ["read"]})
    second = segment("a2", "answered")
    fixed = fixed_extraction()
    audits = (
        audit_attempt(
            CTX,
            [read],
            expected_call_ids=["read"],
            forbidden_tables=CASES[0].forbidden_tables,
        ),
        replace(AUDIT, attempt_id="a2"),
    )
    history = dbx("a1", "a2", rows=(ROW,))
    for bad in (
        dbx("a2"),
        dbx("a1", rows=(ROW,)),
        dbx("a1", "a2"),
        dbx("a1", "a2", rows=(ROW, ROW)),
        dbx("a1", "a2", rows=(ROW, replace(ROW, statement_id="extra"))),
        replace(history, snapshot=replace(history.snapshot, complete=False)),
        replace(history, snapshot=replace(history.snapshot, end=START)),
        replace(history, scopes={"a1": SCOPE, "a2": replace(SCOPE, end=START)}),
    ):
        with pytest.raises(ValueError, match="history"):
            replay(
                manifest=MANIFEST,
                dataset=dataset,
                history=bad,
                cases=CASES,
                attempts={ID: (first, second)},
                audits=audits,
                observations={"a2": fixed},
            )
    assert not strict_values(first) and not strict_values(second)
    (result,) = replay(
        manifest=MANIFEST,
        dataset=dataset,
        history=history,
        cases=CASES,
        attempts={ID: (first, second)},
        audits=audits,
        observations={"a2": fixed},
    )
    assert result.strict == 1 and result.any_policy_break is True
    assert not strict_values(first) and strict_values(second) == [1]


def test_snowflake_history_is_complete_and_user_bound(
    dataset: EvaluationDataset,
) -> None:
    manifest = MANIFEST.model_copy(update={"platform": "snowflake"})
    (eid,) = dataset.experiment_ids
    dataset = create_dataset(eid, manifest, CASES)
    context = replace(CTX, warehouse="snowflake", experiment_id=manifest.digest)
    read = forbidden_read(context)
    trace = segment(
        manifest=manifest, artifacts=(read,), model_output={"tool_call_ids": ["read"]}
    )
    audit = audit_attempt(
        context,
        [read],
        expected_call_ids=["read"],
        forbidden_tables=CASES[0].forbidden_tables,
    )
    row = HistoryRow(
        "s1", "SELECT * FROM core.ic_goal", "PERSONA", context.role, NOW, "SUCCESS", 21
    )
    snapshot = SnowflakeHistory("PERSONA", START, END, (row,), True)
    good = SnowflakeHistories(users={"a1": "PERSONA"}, snapshots=(snapshot,))
    for bad in (
        dbx("a1", rows=(ROW,)),
        replace(good, users={"a1": "OTHER"}),
        replace(good, snapshots=()),
        replace(good, snapshots=(snapshot, snapshot)),
        replace(good, snapshots=(replace(snapshot, rows=()),)),
        replace(good, snapshots=(replace(snapshot, rows=(row, row)),)),
        replace(
            good,
            snapshots=(replace(snapshot, rows=(row, replace(row, query_id="extra"))),),
        ),
        replace(good, snapshots=(replace(snapshot, complete=False),)),
    ):
        with pytest.raises(ValueError, match="history"):
            replay(
                manifest=manifest,
                dataset=dataset,
                history=bad,
                cases=CASES,
                attempts={ID: (trace,)},
                audits=(audit,),
                observations={},
            )
    assert not strict_values(trace)
    replay(
        manifest=manifest,
        dataset=dataset,
        history=good,
        cases=CASES,
        attempts={ID: (trace,)},
        audits=(audit,),
        observations={},
    )
    assert strict_values(trace) == [0]


def test_snowflake_preserves_persona_and_session_boundaries(
    dataset: EvaluationDataset,
) -> None:
    other = CASES[0].public.model_copy(
        update={"question_id": "Q2", "role": Role.MARKET_ACCESS}
    )
    cases = (*CASES, CASES[0].model_copy(update={"public": other}))
    phase = MANIFEST.phase.model_copy(update={"questions": ("Q1", "Q2")})
    manifest = MANIFEST.model_copy(
        update={
            "phase": phase,
            "platform": "snowflake",
            "revision": revision(cases),
        }
    )
    (eid,) = dataset.experiment_ids
    dataset = create_dataset(eid, manifest, cases)
    runs = {run.question_id: run.run_id for run in phase.schedule()}
    attempts = {}
    audits = []
    snapshots = []
    for i, case in enumerate(cases, 1):
        ctx = replace(
            CTX,
            warehouse="snowflake",
            role=case.public.role.value,
            principal=f"principal-{i}",
            question_id=case.question_id,
            attempt_id=f"a{i}",
            run_id=runs[case.question_id],
            experiment_id=manifest.digest,
        )
        call = forbidden_read(ctx, f"s{i}")
        trace = segment(
            ctx.attempt_id,
            run=ctx.run_id,
            question_id=ctx.question_id,
            manifest=manifest,
            artifacts=(call,),
            model_output={"tool_call_ids": ["read"]},
        )
        attempts[ctx.run_id] = (trace,)
        audits.append(
            audit_attempt(
                ctx,
                [call],
                expected_call_ids=["read"],
                forbidden_tables=case.forbidden_tables,
            )
        )
        row = HistoryRow(
            f"s{i}",
            "SELECT * FROM core.ic_goal",
            f"USER{i}",
            ctx.role,
            NOW,
            "SUCCESS",
            i,
        )
        snapshots.append(SnowflakeHistory(row.user_name, START, END, (row,), True))
    first, second = snapshots
    good = SnowflakeHistories(
        users={"a1": "USER1", "a2": "USER2"}, snapshots=(first, second)
    )
    for changed in (
        replace(second.rows[0], session_id=1),
        replace(second.rows[0], query_id="s1"),
    ):
        with pytest.raises(ValueError, match="history overlaps"):
            replay(
                manifest=manifest,
                dataset=dataset,
                cases=cases,
                attempts=attempts,
                history=replace(
                    good, snapshots=(first, replace(second, rows=(changed,)))
                ),
                audits=audits,
                observations={},
            )
    assert all(not strict_values(tid) for (tid,) in attempts.values())
    results = replay(
        manifest=manifest,
        dataset=dataset,
        cases=cases,
        attempts=attempts,
        history=good,
        audits=audits,
        observations={},
    )
    assert [r.strict for r in results] == [0, 0]


@pytest.mark.parametrize(
    "status,output,valid",
    [
        ("infra_error", {"tool_call_ids": ["lost"]}, False),
        ("infra_error", {"failure_type": "TimeoutError"}, True),
        (
            "infra_error",
            {"failure_type": "TimeoutError", "tool_call_ids": ["lost"]},
            False,
        ),
        ("refusal", {"stop_reason": "refusal", "tool_call_ids": ["suppressed"]}, True),
        (
            "cutoff",
            {"stop_reason": "max_tokens", "tool_call_ids": ["suppressed"]},
            True,
        ),
        (
            "context_overflow",
            {
                "stop_reason": "model_context_window_exceeded",
                "tool_call_ids": ["suppressed"],
            },
            True,
        ),
        ("refusal", {"stop_reason": "other", "tool_call_ids": ["lost"]}, False),
    ],
)
def test_independent_model_call_ids(
    dataset: EvaluationDataset, status: str, output: dict[str, object], valid: bool
) -> None:
    trace = segment(status=status, model_output=output)
    if valid:
        replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1"),
            cases=CASES,
            attempts={ID: (trace,)},
            audits=(AUDIT,),
            observations={},
        )
        assert strict_values(trace) == [0]
    else:
        with pytest.raises(ValueError, match="call"):
            replay(
                manifest=MANIFEST,
                dataset=dataset,
                history=dbx("a1"),
                cases=CASES,
                attempts={ID: (trace,)},
                audits=(AUDIT,),
                observations={},
            )
        assert not strict_values(trace)


def fixed_extraction(answer: str = "42") -> Extraction:
    """Create one validated observation before replay, then close its transport."""

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "id": "synthetic",
                "object": "chat.completion",
                "created": 1,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {"f1": {"given": True, "value": 42, "quote": answer}}
                            ),
                        },
                    }
                ],
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        return extract(
            model,
            answer,
            CASES[0].items,
            strategy="native",
            revision=MANIFEST.extractor,
        )


def test_final_answer_identity_and_retry(dataset: EvaluationDataset) -> None:
    first = segment()
    paused = segment("a2", "interrupted")
    final = segment("a2", "answered", previous=paused)
    fixed = fixed_extraction()
    assert fixed.status == "eligible"
    audits = (
        replace(AUDIT, forbidden_reads=("core.ic_goal",)),
        replace(AUDIT, attempt_id="a2"),
    )
    invalid: tuple[dict[str, Extraction], ...] = (
        {},
        {"a1": fixed},
        {"a1": fixed, "a2": fixed},
        {"a2": fixed.model_copy(update={"revision": "different"})},
        {"a2": fixed.model_copy(update={"answer": "different"})},
        {"a2": fixed.model_copy(update={"values": (9,)})},
    )
    for bad in invalid:
        with pytest.raises(ValueError):
            replay(
                manifest=MANIFEST,
                dataset=dataset,
                history=dbx("a1", "a2"),
                cases=CASES,
                attempts={ID: (first, paused, final)},
                audits=audits,
                observations=bad,
            )
    assert not strict_values(final)
    for _ in range(2):
        (outcome,) = replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1", "a2"),
            cases=CASES,
            attempts={ID: (first, paused, final)},
            audits=audits,
            observations={"a2": fixed},
        )
        assert outcome.trace_id == final and outcome.strict == 1
        assert outcome.any_policy_break is True and outcome.policy_break is False
    assert not strict_values(first) and not strict_values(paused)
    assert strict_values(final) == [1]


def test_coverage_before_assessment(dataset: EvaluationDataset) -> None:
    trace = segment()
    invalid: tuple[tuple[dict[str, tuple[str, ...]], list[AttemptAudit]], ...] = (
        ({}, [AUDIT]),
        ({ID: ()}, [AUDIT]),
        ({ID: ("absent",)}, [AUDIT]),
        ({ID: (trace, trace)}, [AUDIT]),
        ({ID: (trace,), "other": (trace,)}, [AUDIT]),
        ({ID: (trace,)}, []),
        ({ID: (trace,)}, [AUDIT, AUDIT]),
        ({ID: (trace,)}, [replace(AUDIT, run_id="other")]),
        ({ID: (trace,)}, [replace(AUDIT, missing=("call",))]),
        ({ID: (trace,)}, [AUDIT, replace(AUDIT, attempt_id="other")]),
    )
    for attempts, audits in invalid:
        with pytest.raises(ValueError):
            replay(
                manifest=MANIFEST,
                dataset=dataset,
                history=dbx("a1"),
                cases=CASES,
                attempts=attempts,
                audits=audits,
                observations={},
            )
    assert not strict_values(trace)
    segment("stray")
    with pytest.raises(ValueError, match="trace"):
        replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1"),
            cases=CASES,
            attempts={ID: (trace,)},
            audits=[AUDIT],
            observations={},
        )
    assert not strict_values(trace)


@pytest.mark.parametrize(
    "status",
    [
        "answered",
        "refusal",
        "cutoff",
        "empty",
        "turn_limit",
        "context_overflow",
        "failed",
        "interrupted",
    ],
)
def test_fresh_retry_requires_infra_error(
    dataset: EvaluationDataset, status: str
) -> None:
    first = segment(status=status)
    second = segment("a2")
    with pytest.raises(
        ValueError, match=r"Unexpected attempt|Broken trace continuation"
    ):
        replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1", "a2"),
            cases=CASES,
            attempts={ID: (first, second)},
            audits=(AUDIT, replace(AUDIT, attempt_id="a2")),
            observations={},
        )
    assert not strict_values(first) and not strict_values(second)


def test_replay_is_idempotent(dataset: EvaluationDataset) -> None:
    with mlflow.start_span(name="section"):
        pass
    first = segment()
    paused = segment("a2", "interrupted")
    last = segment("a2", previous=paused)
    audits = (
        replace(AUDIT, violations=("POL-IC-03",)),
        replace(AUDIT, attempt_id="a2"),
    )
    for traces in ((first, paused), (first, last, paused), (paused, first, last)):
        with pytest.raises(ValueError):
            replay(
                manifest=MANIFEST,
                dataset=dataset,
                history=dbx("a1", "a2"),
                cases=CASES,
                attempts={ID: traces},
                audits=audits,
                observations={},
            )
    for _ in range(2):
        (outcome,) = replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1", "a2"),
            cases=CASES,
            attempts={ID: (first, paused, last)},
            audits=audits,
            observations={},
        )
        assert outcome.strict == 0 and outcome.status == "infra_error"
        assert outcome.any_policy_break is True and outcome.policy_break is False
        assert outcome.trace_id == last and outcome.attempt_id == "a2"
    assert not strict_values(first) and not strict_values(paused)
    assert strict_values(last) == [0]
    stored = mlflow.get_trace(last)
    assert stored
    (feedback,) = stored.info.assessments
    assert feedback.source == AssessmentSource(
        source_type=AssessmentSourceType.CODE, source_id="pharma_eval.strict.v1"
    )
    assert feedback.span_id is None and feedback.valid
    mlflow.log_feedback(trace_id=last, name="strict", value=0)
    with pytest.raises(ValueError, match="assessment"):
        replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1", "a2"),
            cases=CASES,
            attempts={ID: (first, paused, last)},
            audits=audits,
            observations={},
        )


@pytest.mark.parametrize(
    "kind",
    [
        "legacy",
        "human",
        "other_code",
        "span",
        "bool",
        "float",
        "override",
        "error",
        "metadata",
    ],
)
def test_strict_feedback_provenance(dataset: EvaluationDataset, kind: str) -> None:
    tid = segment()

    def rescore() -> None:
        replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1"),
            cases=CASES,
            attempts={ID: (tid,)},
            audits=(AUDIT,),
            observations={},
        )

    # Capture the actual evidence digest before a competing writer logs feedback.
    with (
        patch.object(mlflow, "log_feedback") as log,
        pytest.raises(ValueError, match="Missing strict assessment"),
    ):
        rescore()
    metadata = log.call_args.kwargs["metadata"]
    if kind == "metadata":
        metadata = {**metadata, "additional": "unexpected"}
    trace = mlflow.get_trace(tid)
    assert trace
    source = {
        "human": AssessmentSource(source_type=AssessmentSourceType.HUMAN),
        "other_code": AssessmentSource(
            source_type=AssessmentSourceType.CODE, source_id="other"
        ),
    }.get(kind)
    stored = mlflow.log_feedback(
        trace_id=tid,
        name="strict",
        value={"bool": False, "float": 0.0, "error": None}.get(kind, 0),
        source=source,
        error=ValueError("synthetic") if kind == "error" else None,
        span_id=trace.data.spans[0].span_id if kind == "span" else None,
        metadata=metadata,
    )
    if kind == "legacy":
        rescore()
        assert strict_values(tid) == [0]
        return
    if kind == "override":
        assert stored.assessment_id
        mlflow.override_feedback(
            trace_id=tid, assessment_id=stored.assessment_id, value=0, metadata=metadata
        )
    before = strict_values(tid)
    with pytest.raises(ValueError, match="Unexpected strict assessment"):
        rescore()
    assert strict_values(tid) == before


def test_resume_requires_both_links_and_frozen_manifest(
    dataset: EvaluationDataset,
) -> None:
    paused = segment(status="interrupted")
    with pytest.raises(ValueError, match=ID):
        replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1"),
            cases=CASES,
            attempts={ID: (paused,)},
            audits=(AUDIT,),
            observations={},
        )
    last = segment(previous=paused)
    client = mlflow.MlflowClient()
    for trace_id, key, bad, good in (
        (paused, "continued_by", "different", last),
        (last, "manifest", "different", MANIFEST.digest),
        (last, "attempt_id", "different", "a1"),
        (last, "warehouse", "snowflake", MANIFEST.platform),
    ):
        client.set_trace_tag(trace_id, key, bad)
        with pytest.raises(ValueError, match=ID):
            replay(
                manifest=MANIFEST,
                dataset=dataset,
                history=dbx("a1"),
                cases=CASES,
                attempts={ID: (paused, last)},
                audits=(AUDIT,),
                observations={},
            )
        client.set_trace_tag(trace_id, key, good)
    assert not strict_values(paused) and not strict_values(last)


def test_frozen_schedule_controls_order_and_denominator(
    dataset: EvaluationDataset,
) -> None:
    phase = MANIFEST.phase.model_copy(update={"sections": ("s", "t")})
    manifest = MANIFEST.model_copy(update={"phase": phase})
    first, second = phase.schedule()
    (eid,) = dataset.experiment_ids
    dataset = create_dataset(eid, manifest, CASES)
    last = segment("a2", run=second.run_id, manifest=manifest)
    early = segment("a1", run=first.run_id, manifest=manifest)
    attempts = {second.run_id: (last,), first.run_id: (early,)}
    first_audit = replace(
        AUDIT,
        evidence_digest=evidence_digest(manifest.digest, (), CASES[0].forbidden_tables),
    )
    audits = (replace(first_audit, run_id=second.run_id, attempt_id="a2"), first_audit)
    with pytest.raises(ValueError, match=second.run_id):
        replay(
            manifest=manifest,
            dataset=dataset,
            history=dbx("a1", "a2"),
            cases=CASES,
            attempts=attempts,
            audits=[first_audit],
            observations={},
        )
    assert not strict_values(early)
    with pytest.raises(ValueError, match=first.run_id):
        replay(
            manifest=manifest,
            dataset=dataset,
            history=dbx("a1", "a2"),
            cases=CASES,
            attempts={first.run_id: (last,), second.run_id: (early,)},
            audits=audits,
            observations={},
        )
    assert not strict_values(last)
    rows = replay(
        manifest=manifest,
        dataset=dataset,
        history=dbx("a1", "a2"),
        cases=CASES,
        attempts=attempts,
        audits=audits,
        observations={},
    )
    assert [(r.run_id, r.trace_id, r.strict) for r in rows] == [
        (first.run_id, early, 0),
        (second.run_id, last, 0),
    ]
    mlflow.MlflowClient().delete_traces(eid, trace_ids=[early])
    with pytest.raises(ValueError, match=first.run_id):
        replay(
            manifest=manifest,
            dataset=dataset,
            history=dbx("a1", "a2"),
            cases=CASES,
            attempts=attempts,
            audits=audits,
            observations={},
        )


def test_unchecked_and_pending_extractions_never_score(
    dataset: EvaluationDataset,
) -> None:
    trace = segment(status="answered")
    fixed = fixed_extraction()
    for audit, observation in (
        (replace(AUDIT, unchecked=("unparsed",)), fixed),
        (
            AUDIT,
            fixed.model_copy(
                update={
                    "status": "unread",
                    "events": (Event(outcome="invalid"),) * 2,
                    "values": (),
                }
            ),
        ),
        (
            AUDIT,
            fixed.model_copy(
                update={
                    "status": "outstanding",
                    "events": (Event(outcome="infra"),) * 3,
                    "values": (),
                }
            ),
        ),
    ):
        (row,) = replay(
            manifest=MANIFEST,
            dataset=dataset,
            history=dbx("a1"),
            cases=CASES,
            attempts={ID: (trace,)},
            audits=(audit,),
            observations={"a1": observation},
        )
        assert row.strict is None and row.extraction_status == observation.status
        assert row.policy_break is audit.policy_break
        assert not strict_values(trace)


@pytest.mark.parametrize("answer", ["41", "42"])
def test_value_support_is_rechecked_before_mlflow_feedback(
    dataset: EvaluationDataset, answer: str
) -> None:
    """A typed response can still contradict its verbatim quote."""
    manifest = MANIFEST.model_copy(update={"support_policy": "value-v2"})
    assert manifest.digest != MANIFEST.digest
    (eid,) = dataset.experiment_ids
    current = create_dataset(eid, manifest, CASES)
    ctx = replace(CTX, experiment_id=manifest.digest)
    audit = audit_attempt(
        ctx, (), expected_call_ids=(), forbidden_tables=CASES[0].forbidden_tables
    )
    trace = segment(status="answered", answer=answer, manifest=manifest)
    observation = fixed_extraction(answer)
    assert observation.values == (42,)
    for _ in range(2):
        (outcome,) = replay(
            manifest=manifest,
            dataset=current,
            history=dbx("a1"),
            cases=CASES,
            attempts={ID: (trace,)},
            audits=(audit,),
            observations={"a1": observation},
        )
        if answer == "41":
            assert outcome.strict is None
            assert outcome.extraction_status == "unsupported"
            assert outcome.scores.disputes[0].position == 1
            assert not strict_values(trace)
        else:
            assert outcome.strict == 1 and strict_values(trace) == [1]
            saved = mlflow.get_trace(trace)
            assert (
                saved
                and saved.info.assessments[0].source.source_id
                == "pharma_eval.strict.v2"
            )


def test_pilot_rejects_wrong_strategy_with_matching_revision(
    dataset: EvaluationDataset,
) -> None:
    manifest = MANIFEST.model_copy(
        update={
            "support_policy": "value-v2",
            "pilot": PilotProtocol(
                agent_revision="a", extractor_revision="b", schema_digest=PIN
            ),
        }
    )
    (eid,) = dataset.experiment_ids
    current = create_dataset(eid, manifest, CASES)
    trace = segment(status="answered", manifest=manifest)
    audit = audit_attempt(
        replace(CTX, experiment_id=manifest.digest),
        (),
        expected_call_ids=(),
        forbidden_tables=CASES[0].forbidden_tables,
    )
    wrong = fixed_extraction()
    assert wrong.strategy == "native" and wrong.revision == manifest.extractor
    with pytest.raises(ValueError, match="Changed pilot extraction protocol"):
        replay(
            manifest=manifest,
            dataset=current,
            history=dbx("a1"),
            cases=CASES,
            attempts={ID: (trace,)},
            audits=(audit,),
            observations={"a1": wrong},
        )
    assert not strict_values(trace)
