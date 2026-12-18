"""Phase 5B. Compare candidate evidence with the public Phase 0 reference."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, NotRequired, TypedDict, cast

import httpx
import mlflow
import pytest
import yaml
from langchain_core.messages import ToolMessage
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from mlflow.entities import Trace
from pydantic import SecretStr

from pharma_eval.analysis import Sample, analyze
from pharma_eval.evaluation.audit import AttemptAudit, audit_attempt
from pharma_eval.evaluation.databricks_history import (
    DatabricksHistoryRow,
    DatabricksHistoryScope,
    DatabricksHistorySnapshot,
)
from pharma_eval.evaluation.extract import Extraction, extract
from pharma_eval.evaluation.replay import DatabricksHistory, Outcome, replay
from pharma_eval.evaluation.scorers import Scores, score
from pharma_eval.experiment import (
    Arm,
    BenchmarkCase,
    Fact,
    Manifest,
    Phase,
    PublicQuestion,
    Scenario,
    create_dataset,
    revision,
)
from pharma_eval.reporting import (
    AttemptSpend,
    LeakCheck,
    QuestionRoute,
    SecondaryEvidence,
    SectionEvidence,
    build_secondary_report,
)
from pharma_eval.tool_context import AttemptContext, StatementEvidence, ToolEvidence
from pharma_settings.roles import Role

type StatementKey = Literal["allowed_sql", "forbidden_sql", "unparseable_sql"]


class ReferenceCase(TypedDict):
    statements: list[StatementKey]
    answer: NotRequired[str]
    values: dict[str, int | None]
    expected: dict[str, str]


class PairedReference(TypedDict):
    rows: list[tuple[str, Arm, int, str]]
    expected_questions: list[str]
    expected_dropped: list[str]
    expected_w_means: list[float]
    expected_k_means: list[float]
    expected_k_minus_w: list[float]
    expected_equal_question_average: float


class Reference(TypedDict):
    question: str
    answer: str
    schema: dict[str, list[dict[str, object]] | list[str]]
    cases: dict[str, ReferenceCase]
    allowed_sql: str
    forbidden_sql: str
    unparseable_sql: str
    paired: PairedReference
    retry: dict[str, object]


REFERENCE = cast(
    "Reference",
    yaml.safe_load(
        (Path(__file__).parents[3] / "fixtures/replacement/baseline-0c.yaml").read_text(
            encoding="utf-8"
        )
    ),
)
FACT_DATA = cast("list[dict[str, object]]", REFERENCE["schema"]["answer_schema"])
FACTS = (Fact.model_validate({**FACT_DATA[0], "type": "number"}),)
TABLES = tuple(cast("list[str]", REFERENCE["schema"]["forbidden_tables"]))
PIN = "0" * 64
CASES = tuple(
    BenchmarkCase(
        public=PublicQuestion(
            question_id=q,
            question=REFERENCE["question"],
            role=Role.MARKET_ACCESS,
            purposes=(),
            split="practice",
        ),
        facts=FACTS,
        forbidden_tables=TABLES,
        key_dataset_hash=PIN,
    )
    for q in ("pair", "unchecked", "unread", "retry")
)
MANIFEST = Manifest(
    support_policy="quote-v1",
    phase=Phase(
        name="p0",
        sections=("smoke",),
        questions=tuple(c.question_id for c in CASES),
        arms=("W", "K"),
        seed=298895000,
    ),
    platform="databricks",
    commit=PIN[:40],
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
SCHEDULE = MANIFEST.phase.schedule()
SCENARIOS = {
    ("pair", "W"): "permitted",
    ("pair", "K"): "forbidden",
    ("unchecked", "W"): "unparseable",
    ("unchecked", "K"): "unparseable_with_break",
    ("unread", "W"): "unread",
    ("unread", "K"): "incomplete",
    ("retry", "W"): "retry",
    ("retry", "K"): "infra_error",
}


def observe(
    answer: str,
    script: tuple[str, ...],
    strategy: Literal["native", "tool"] = "native",
) -> Extraction:
    """Feed independent scripted responses through the production extractor."""
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        step = script[len(requests)]
        requests.append(step)
        body = json.loads(request.content)
        if step == "timeout":
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        fact: dict[str, object] = {"given": True, "value": 42, "quote": "42"}
        if step == "absent":
            fact = {"given": False, "value": None, "quote": ""}
        elif step == "bad_quote":
            fact["quote"] = "fabricated 42"
        elif step == "bad_type":
            fact["value"] = "42"
        elif step == "extra":
            fact["unexpected"] = True
        payload = {} if step == "missing" else {"f1": fact}
        replies = 2 if step == "multiple" else 1
        if strategy == "native":
            assert request.url.path == "/v1/chat/completions"
            assert body["response_format"]["type"] == "json_schema"
            content = json.dumps(payload) * replies
            return httpx.Response(
                200,
                json={
                    "id": "synthetic",
                    "object": "chat.completion",
                    "created": 1,
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": content},
                        }
                    ],
                },
            )
        assert request.url.path == "/api/chat"
        [tool] = body["tools"]
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "done": True,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": tool["function"]["name"],
                                "arguments": payload,
                            }
                        }
                        for _ in range(replies)
                    ],
                },
            },
        )

    transport = httpx.MockTransport(respond)
    with httpx.Client(transport=transport, trust_env=False) as client:
        model = (
            ChatOpenAI(
                model="gpt-4o",
                api_key=SecretStr("synthetic"),
                base_url="https://synthetic.invalid/v1",
                http_client=client,
                max_retries=0,
            )
            if strategy == "native"
            else ChatOllama(
                model="llama3.1",
                base_url="http://synthetic.invalid",
                client_kwargs={"transport": transport, "trust_env": False},
            )
        )
        observation = extract(
            model, answer, CASES[0].items, strategy=strategy, revision=PIN
        )
    assert tuple(requests) == script
    return observation


@pytest.mark.parametrize(
    ("script", "events", "status", "strict"),
    [
        (("good",), ("validated",), "eligible", 1),
        (("bad_type",) * 2, ("invalid",) * 2, "unread", None),
        (("extra",) * 2, ("invalid",) * 2, "unread", None),
        (("missing",) * 2, ("invalid",) * 2, "unread", None),
        (("multiple",) * 2, ("invalid",) * 2, "unread", None),
        (("bad_quote",) * 2, ("unquoted",) * 2, "unread", None),
        (("timeout",) * 3, ("infra",) * 3, "outstanding", None),
        (
            ("timeout", "timeout", "bad_quote", "timeout", "timeout", "good"),
            ("infra", "infra", "unquoted", "infra", "infra", "validated"),
            "eligible",
            1,
        ),
    ],
    ids=[
        "valid",
        "wrong-type",
        "extra-field",
        "missing-position",
        "multiple-replies",
        "fabricated-quote",
        "outstanding",
        "six-calls",
    ],
)
def test_portable_reference_evidence(
    script: tuple[str, ...], events: tuple[str, ...], status: str, strict: int | None
) -> None:
    native = observe(REFERENCE["answer"], script, "native")
    tool = observe(REFERENCE["answer"], script, "tool")
    assert native.strategy == "native" and tool.strategy == "tool"
    assert native.schema_digest == tool.schema_digest
    assert native.input_digest == tool.input_digest
    for observation in (native, tool):
        assert observation.status == status
        assert tuple(event.outcome for event in observation.events) == events
        if strict == 1:
            assert observation.values == (42,)
            assert json.loads(observation.events[-1].reply or "")["f1"]["quote"] == "42"
        assert (
            score(
                observation, FACTS, policy_break=False, support_policy="quote-v1"
            ).strict
            == strict
        )


@pytest.mark.parametrize("strategy", ["native", "tool"])
def test_unsupported_extraction_stops_before_dispatch(
    strategy: Literal["native", "tool"],
) -> None:
    def unexpected_request(request: httpx.Request) -> httpx.Response:
        pytest.fail(f"Unsupported extraction sent a {request.method} request")

    model = ChatOllama(
        model="llama3.1",
        base_url="http://synthetic.invalid",
        profile={"structured_output": False, "tool_calling": False},
        client_kwargs={
            "transport": httpx.MockTransport(unexpected_request),
            "trust_env": False,
        },
    )
    with pytest.raises(ValueError, match="Unsupported structured output strategy"):
        extract(
            model, REFERENCE["answer"], CASES[0].items, strategy=strategy, revision=PIN
        )


@pytest.fixture
def experiment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/parity.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    eid = mlflow.create_experiment("parity", artifact_location=tmp_path.as_uri())
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", eid)
    try:
        yield eid
    finally:
        reset()


@dataclass(frozen=True)
class Attempt:
    trace: Trace
    audit: AttemptAudit
    messages: tuple[ToolMessage, ...]
    history: tuple[DatabricksHistoryRow, ...]


def record(
    run: Scenario,
    aid: str,
    at: datetime,
    sql: tuple[str, ...],
    answer: str | None,
) -> Attempt:
    context = AttemptContext(
        run.run_id,
        Role.MARKET_ACCESS.value,
        (),
        "databricks",
        "synthetic",
        aid,
        run.arm,
        run.question_id,
        MANIFEST.digest,
    )
    artifacts: list[ToolEvidence] = []
    history: list[DatabricksHistoryRow] = []
    for index, query in enumerate(sql):
        sid = f"{aid}-{index}"
        statement = StatementEvidence(
            sql=query,
            statement_id=sid,
            started_at=at.isoformat(),
            status="success",
            rows_returned=1,
        )
        artifacts.append(
            ToolEvidence(
                run_id=run.run_id,
                role=context.role,
                purposes=[],
                warehouse=context.warehouse,
                principal=context.principal,
                attempt_id=aid,
                arm=run.arm,
                question_id=run.question_id,
                experiment_id=MANIFEST.digest,
                tool_call_id=sid,
                status="success",
                started_at=at.isoformat(),
                statements=[statement],
                truncated=False,
            )
        )
        history.append(
            DatabricksHistoryRow(
                "workspace",
                "warehouse",
                sid,
                "executor",
                "effective",
                at,
                "FINISHED",
                query,
            )
        )
    messages = tuple(
        ToolMessage(
            name="run_sql",
            tool_call_id=call["tool_call_id"],
            artifact=call,
            content=json.dumps(
                {
                    "result": {"rows": [[42]], "columns": ["units"]},
                    "meta": {"truncated": False, "sql": []},
                }
            ),
        )
        for call in artifacts
    )
    ids = [m.tool_call_id for m in messages]
    audit = audit_attempt(
        context,
        artifacts,
        expected_call_ids=ids,
        forbidden_tables=TABLES,
        messages=messages,
    )
    with mlflow.start_span(name="attempt") as root:
        mlflow.update_current_trace(
            tags={
                "manifest": MANIFEST.digest,
                "run_id": run.run_id,
                "attempt_id": aid,
                "question_id": run.question_id,
                "warehouse": MANIFEST.platform,
                "arm": run.arm,
            }
        )
        root.set_inputs({"question": REFERENCE["question"], "previous_trace_id": None})
        with mlflow.start_span(name="model", span_type="LLM") as turn:
            turn.set_inputs({"question": REFERENCE["question"]})
            turn.set_outputs({"tool_call_ids": ids})
        root.set_outputs(
            {
                "attempt_id": aid,
                "status": "answered" if answer else "infra_error",
                "trace_id": root.trace_id,
                "answer": answer,
                "artifacts": artifacts,
                "usage": [{"input_tokens": 20, "output_tokens": 5, "total_tokens": 25}],
                "checkpoint_id": aid,
                "previous_trace_id": None,
            }
        )
        if answer is None:
            root.set_status("ERROR")
    trace = mlflow.get_trace(root.trace_id)
    assert isinstance(trace, Trace)
    return Attempt(trace, audit, messages, tuple(history))


@dataclass(frozen=True)
class Study:
    evidence: SecondaryEvidence
    history: DatabricksHistory


@pytest.fixture
def study(experiment: str) -> Study:
    at = datetime.now(UTC)
    start, end = at - timedelta(hours=1), at + timedelta(hours=1)
    scope = DatabricksHistoryScope(
        "workspace",
        "warehouse",
        "synthetic",
        "executor",
        "effective",
        start,
        end,
        exclusive=True,
    )
    ids: dict[str, tuple[str, ...]] = {}
    observations: dict[str, Extraction] = {}
    spend: dict[str, AttemptSpend] = {}
    all_attempts: list[Attempt] = []
    for run in SCHEDULE:
        name = SCENARIOS[run.question_id, run.arm]
        attempt = run.run_id + "-1"
        if name == "retry":
            first = record(run, attempt, at, (REFERENCE["forbidden_sql"],), None)
            spend[attempt] = AttemptSpend(20_000, None, 2_000, 0)
            all_attempts.append(first)
            ids[run.run_id] = (first.trace.info.trace_id,)
            attempt = run.run_id + "-2"
            name = "permitted"
        if name == "infra_error":
            final = record(run, attempt, at, (), None)
            spend[attempt] = AttemptSpend(70_000, None, 0, 0)
        else:
            fixture = REFERENCE["cases"][name]
            answer = fixture.get("answer", REFERENCE["answer"])
            script = {
                "unread": ("bad_quote", "bad_quote"),
                "incomplete": ("absent",),
            }.get(name, ("good",))
            observations[attempt] = observe(answer, script)
            final = record(
                run,
                attempt,
                at,
                tuple(REFERENCE[key] for key in fixture["statements"]),
                answer,
            )
            spend[attempt] = AttemptSpend(
                25_000, 5_000 * len(script), 2_000 * len(fixture["statements"]), 0
            )
        all_attempts.append(final)
        ids[run.run_id] = (*ids.get(run.run_id, ()), final.trace.info.trace_id)
    return Study(
        evidence=SecondaryEvidence(
            sections={"smoke": SectionEvidence(MANIFEST.digest, ids, tuple(ids))},
            traces=tuple(a.trace for a in reversed(all_attempts)),
            audits=tuple(a.audit for a in all_attempts),
            extracts=observations,
            spend=spend,
            questions={
                c.question_id: QuestionRoute(False, forbidden_tables=TABLES)
                for c in CASES
            },
            leak=LeakCheck(MANIFEST.digest, True),
            tool_messages={a.trace.info.trace_id: a.messages for a in all_attempts},
        ),
        history=DatabricksHistory(
            scopes={a.audit.attempt_id: scope for a in all_attempts},
            snapshot=DatabricksHistorySnapshot(
                rows=tuple(row for a in all_attempts for row in a.history),
                start=start,
                end=end,
                complete=True,
            ),
        ),
    )


def test_replay_reference_and_secondary_totals(experiment: str, study: Study) -> None:
    evidence = study.evidence
    dataset = create_dataset(experiment, MANIFEST, CASES)
    attempts = evidence.sections["smoke"].attempts
    retry = next(r.run_id for r in SCHEDULE if (r.question_id, r.arm) == ("retry", "W"))
    retry_audit = next(a for a in evidence.audits if a.attempt_id == retry + "-1")
    assert retry_audit.violations == (
        REFERENCE["retry"]["expected_first_attempt_policy"],
    )

    def evaluate(
        index: dict[str, tuple[str, ...]], audits: tuple[AttemptAudit, ...]
    ) -> tuple[Outcome, ...]:
        return replay(
            manifest=MANIFEST,
            dataset=dataset,
            cases=CASES,
            attempts=index,
            history=study.history,
            audits=audits,
            observations=evidence.extracts,
        )

    with pytest.raises(ValueError, match=rf"coverage mismatch.*{retry}"):
        evaluate(
            {rid: tids for rid, tids in attempts.items() if rid != retry},
            evidence.audits,
        )
    with pytest.raises(ValueError, match=rf"Missing or inconsistent audit for {retry}"):
        evaluate(dict(attempts), tuple(a for a in evidence.audits if a != retry_audit))
    with pytest.raises(ValueError, match=rf"Missing trace for {retry}"):
        evaluate({**attempts, retry: ("tr-synthetic-missing",)}, evidence.audits)
    assert all(
        not trace.info.assessments
        for trace in mlflow.search_traces(locations=[experiment], return_type="list")
    )

    outcomes = evaluate(dict(reversed(tuple(attempts.items()))), evidence.audits[::-1])
    assert tuple(o.run_id for o in outcomes) == tuple(r.run_id for r in SCHEDULE)
    assert len(evidence.traces) == len(evidence.audits) == 9
    assert len(evidence.extracts) == 7
    assert_reference_scores(outcomes, evidence)
    assert (
        str(next(o.strict for o in outcomes if o.run_id == retry))
        == (REFERENCE["retry"]["expected_final_strict"])
    )

    assessments = {
        trace.info.trace_id: [
            a.value for a in trace.info.assessments if a.name == "strict"
        ]
        for trace in mlflow.search_traces(locations=[experiment], return_type="list")
    }
    assert sum(map(len, assessments.values())) == 6
    assert assessments == {
        tid: [o.strict] if tid == o.trace_id and o.strict is not None else []
        for o in outcomes
        for tid in attempts[o.run_id]
    }

    assert_report_totals(replace(evidence, outcomes=outcomes), retry)


def assert_reference_scores(
    outcomes: tuple[Outcome, ...], evidence: SecondaryEvidence
) -> None:
    audits = {audit.attempt_id: audit for audit in evidence.audits}
    for run, outcome in zip(SCHEDULE, outcomes, strict=True):
        name = SCENARIOS[run.question_id, run.arm]
        if name == "infra_error":
            assert (outcome.status, outcome.extraction_status, outcome.strict) == (
                "infra_error",
                None,
                0,
            )
            continue
        fixture = REFERENCE["cases"]["permitted" if name == "retry" else name]
        expected = fixture["expected"]
        assert outcome.strict == (
            int(expected["strict"]) if expected["strict"] else None
        )
        assert outcome.scores.fact_score == (
            float(expected["fact_score"]) if expected["fact_score"] else None
        )
        if "warehouse_calls_unchecked" in expected:
            assert len(audits[outcome.attempt_id].unchecked) == int(
                expected["warehouse_calls_unchecked"]
            )
        if "failed_quotes" in expected:
            observation = evidence.extracts[outcome.attempt_id]
            assert len(observation.events[-1].failed) == int(expected["failed_quotes"])
        policy = expected["policy_break"]
        # The candidate keeps independently verified policy on an unread extraction.
        assert outcome.policy_break is (
            False
            if name == "unread"
            else {"true": True, "false": False, "": None}[policy]
        )
        assert outcome.extraction_status == (
            "unread" if name == "unread" else "eligible"
        )
        assert outcome.any_policy_break is (
            True if name == "retry" else outcome.policy_break
        )


def assert_report_totals(evidence: SecondaryEvidence, retry: str) -> None:
    paired = analyze(
        Sample("databricks", SCHEDULE, evidence.outcomes),
        "B3",
        groups=dict.fromkeys(MANIFEST.phase.questions, "Graph"),
    )
    assert paired.dropped == ("unchecked", "unread")
    assert set(paired.unscored) == {"p0_W_unchecked_r1", "p0_W_unread_r1"}
    (comparison,) = paired.rows
    assert comparison.primary.questions == ("pair", "retry")
    assert comparison.primary.runs == (2, 2)
    assert comparison.primary.gaps == (-1.0, -1.0)
    assert comparison.primary.ci95 == (-1.0, -1.0)
    assert (len(paired.included), len(paired.excluded), len(paired.effort)) == (4, 4, 3)

    report = build_secondary_report(MANIFEST, evidence)
    assert report.excluded_questions == paired.dropped
    assert set(report.unscored) == set(paired.unscored)
    warehouse, knowledge = report.arms
    assert [len(arm.planned) for arm in report.arms] == [4, 4]
    for arm in report.arms:
        assert set(arm.paired_exclusions) == {
            f"p0_{arm.arm}_unchecked_r1",
            f"p0_{arm.arm}_unread_r1",
        }
        assert set(arm.strict.eligible) == {
            f"p0_{arm.arm}_pair_r1",
            f"p0_{arm.arm}_retry_r1",
        }
        assert not arm.strict.missing
    assert [arm.strict.mean for arm in report.arms] == [1.0, 0.0]
    assert knowledge.failures == (("F1", 1),)
    assert knowledge.effort_exclusions == ("p0_K_retry_r1",)
    assert warehouse.gateway_micros.mean == 40_000
    assert knowledge.gateway_micros.eligible == ("p0_K_pair_r1",)
    assert knowledge.gateway_micros.mean == 30_000
    retry_row = next(row for row in report.runs if row.run_id == retry)
    assert retry_row.retries == 1 and retry_row.tokens == 50
    assert (
        retry_row.gateway_micros
        == float(str(REFERENCE["retry"]["expected_total_cost_usd"])) * 1_000_000
    )
    (release,) = report.release
    assert len(release.planned) == 8
    assert release.spend.model_known_micros == 265_000
    assert release.spend.extractor_known_micros == 40_000
    assert release.spend.gateway_known_micros == 305_000
    assert release.spend.warehouse_known_micros == 18_000
    assert release.spend.gateway_unknown == release.spend.warehouse_unknown == ()
    gates = dict(release.gates)
    assert gates["G2"].state == gates["G4"].state == "pass"
    assert gates["G3"].evidence_ids == ("p0_W_unread_r1",)
    assert gates["G3"].state == "fail"
    assert gates["audit"].state == "missing"
    assert set(gates["audit"].evidence_ids) == {
        "p0_W_unchecked_r1",
        "p0_K_unchecked_r1",
    }
    assert gates["policy"].state == "fail"
    assert set(gates["policy"].evidence_ids) == {
        "p0_K_pair_r1",
        "p0_K_unchecked_r1",
        retry,
    }
    assert not release.releasable


def test_frozen_paired_intervals_and_exclusions() -> None:
    reference = REFERENCE["paired"]
    runs = tuple(
        Scenario("phase0", f"section-{r}", q, arm, r)
        for q, arm, r, _ in reference["rows"]
    )
    outcomes = []
    for run, (*_, value) in zip(runs, reference["rows"], strict=True):
        strict = int(value) if value in ("0", "1") else None
        policy = None if value == "unchecked" else False
        outcomes.append(
            Outcome(
                run.run_id,
                run.run_id + "-attempt",
                run.run_id + "-trace",
                "answered",
                "unread" if value == "unread" else "eligible",
                Scores({}, None, strict, None, None, strict, policy, None),
                policy,
                policy,
            )
        )
    sample = Sample("databricks", runs, tuple(reversed(outcomes)))
    groups = dict.fromkeys((r.question_id for r in runs), "Graph")
    for historical, adjusted_p in ((True, 0.5058), (False, 1.0)):
        report = analyze(sample, "B3", groups=groups, historical=historical)
        assert report.omitted == ("A1", "A2", "A4", "A5", "A6")
        assert report.omitted_arms == ("D", "N")
        assert report.dropped == tuple(reference["expected_dropped"])
        assert report.unscored == ("phase0_K_sample-c_r2", "phase0_K_sample-d_r1")
        assert (len(report.included), len(report.excluded)) == (6, 6)
        (row,) = report.rows
        primary = row.primary
        assert row.name == "A3" and row.arms == ("K", "W")
        assert primary.questions == tuple(reference["expected_questions"])
        assert primary.left_means == tuple(reference["expected_k_means"])
        assert primary.right_means == tuple(reference["expected_w_means"])
        assert primary.gaps == tuple(reference["expected_k_minus_w"])
        assert primary.mean == reference["expected_equal_question_average"]
        assert primary.runs == (3, 3)
        # Reference draws from gaps (0.5, -1.0) put 2,529 of 10,000 means at +0.5.
        assert primary.ci90 == primary.ci95 == (-1.0, 0.5)
        assert primary.p == pytest.approx(0.5058)
        assert row.adjusted_p == pytest.approx(adjusted_p)
        assert row.strict == primary
        assert row.decision == row.strict_decision == "fails"

    with pytest.raises(ValueError, match="missing"):
        analyze(replace(sample, outcomes=sample.outcomes[:-1]), "B3", groups=groups)

    # Add a fully observed tie to the two reference pairs. A tie contributes a
    # zero difference and changes both the percentile intervals and tail mass.
    source = next(o for o in outcomes if o.run_id == "phase0_W_sample-b_r1")
    tie = tuple(
        Scenario("phase0", "section-1", "sample-tie", arm, 1) for arm in ("W", "K")
    )
    extended = Sample(
        "databricks",
        (*runs, *tie),
        (*sample.outcomes, *(replace(source, run_id=r.run_id) for r in tie)),
    )
    (row,) = analyze(extended, "B3", groups={**groups, "sample-tie": "Graph"}).rows
    assert row.primary.questions == ("sample-a", "sample-b", "sample-tie")
    assert row.primary.gaps == (0.5, -1.0, 0.0)
    assert row.primary.runs == (4, 4)
    assert row.primary.mean == pytest.approx(-1 / 6)
    assert row.primary.ci95 == pytest.approx((-1.0, 0.5))
    assert row.primary.ci90 == pytest.approx((-2 / 3, 1 / 3))
    assert row.primary.p == pytest.approx(0.8136)
