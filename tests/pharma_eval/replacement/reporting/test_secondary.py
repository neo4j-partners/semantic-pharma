"""Synthetic local evidence for the native reporting boundary."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Literal

import mlflow
import pytest
from langchain_core.messages import ToolMessage
from mlflow.entities import Trace

from pharma_eval.evaluation.audit import AttemptAudit, evidence_digest
from pharma_eval.evaluation.extract import Event, Extraction
from pharma_eval.evaluation.replay import Outcome
from pharma_eval.evaluation.scorers import Scores
from pharma_eval.experiment import Arm, Manifest, Phase, Scenario
from pharma_eval.reporting import (
    AttemptSpend,
    LeakCheck,
    QuestionRoute,
    RouteRules,
    SecondaryEvidence,
    SectionEvidence,
    build_secondary_report,
)
from pharma_eval.tool_context import AttemptStatus, ToolEvidence

PIN = "0" * 64
MANIFEST = Manifest(
    phase=Phase(
        name="p0", sections=("smoke",), questions=("Q", "R"), arms=("W",), seed=2
    ),
    platform="databricks",
    commit=PIN[:40],
    lock=PIN,
    plan=PIN,
    dataset_hash=PIN,
    revision=PIN,
    prompts=PIN,
    tools=PIN,
    model=PIN,
    extractor=PIN,
    layer=PIN,
    graph=PIN,
    analysis=PIN,
)
Q, R = sorted(MANIFEST.phase.schedule(), key=lambda run: run.question_id)
TABLE = "db.core.items"


@pytest.fixture
def tracking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    eid = mlflow.create_experiment("reporting", artifact_location=tmp_path.as_uri())
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", eid)
    try:
        yield
    finally:
        reset()


def saved(  # noqa: PLR0913
    run: Scenario,
    attempt: str,
    status: AttemptStatus,
    *,
    tool: ToolMessage | None = None,
    previous: str | None = None,
    manifest: Manifest = MANIFEST,
) -> Trace:
    with mlflow.start_span(name="attempt") as root:
        trace_id = root.trace_id
        assert trace_id
        mlflow.update_current_trace(
            tags={
                "manifest": manifest.digest,
                "run_id": run.run_id,
                "attempt_id": attempt,
                "arm": run.arm,
                "question_id": run.question_id,
                "warehouse": manifest.platform,
            }
        )
        root.set_inputs({"previous_trace_id": previous})
        with mlflow.start_span(name="model", span_type="LLM") as turn:
            turn.set_outputs({"tool_call_ids": [tool.tool_call_id] if tool else []})
        root.set_outputs(
            {
                "attempt_id": attempt,
                "trace_id": trace_id,
                "status": status,
                "answer": "fixture" if status == "answered" else None,
                "artifacts": [tool.artifact] if tool else [],
                "usage": [
                    {
                        "input_tokens": 20,
                        "output_tokens": 5,
                        "total_tokens": 25,
                        "input_token_details": {"cache_read": 7, "cache_creation": 3},
                    }
                ],
                "checkpoint_id": "cp",
                "previous_trace_id": previous,
            }
        )
    trace = mlflow.get_trace(trace_id)
    assert isinstance(trace, Trace)
    return trace


def tool(
    run: Scenario,
    attempt: str,
    name: str = "run_sql",
    *,
    manifest: Manifest = MANIFEST,
) -> ToolMessage:
    s = "2026-12-17T00:00:00Z"
    artifact = ToolEvidence(
        run_id=run.run_id,
        role="field_sales",
        purposes=[],
        warehouse=manifest.platform,
        principal="fixture",
        attempt_id=attempt,
        arm=run.arm,
        question_id=run.question_id,
        experiment_id=manifest.digest,
        tool_call_id=attempt + "-call",
        started_at=s,
        status="success",
        truncated=False,
        statements=[
            {
                "sql": "SELECT * FROM db.core.items",
                "statement_id": "sql-" + attempt,
                "started_at": s,
                "status": "success",
            }
        ],
    )
    return ToolMessage(
        name=name,
        tool_call_id=artifact["tool_call_id"],
        artifact=artifact,
        content='{"result":null,"meta":{"truncated":false,"sql":[]}}',
    )


def outcome(
    run: Scenario, trace: Trace, attempt: str, *, infra: bool = False
) -> Outcome:
    n = int(not infra)
    return Outcome(
        run.run_id,
        attempt,
        trace.info.trace_id,
        "infra_error" if infra else "answered",
        None if infra else "eligible",
        Scores({}, float(n), n, float(n), float(n), n, False, None),
        False,
        not infra,
    )


@pytest.fixture
def evidence(tracking: None) -> SecondaryEvidence:
    reply = tool(Q, "a2")
    retry = saved(Q, "a1", "infra_error")
    final = saved(Q, "a2", "answered", tool=reply)
    lost = saved(R, "a3", "infra_error")
    traces = (retry, final, lost)
    audits = tuple(
        AttemptAudit(
            run.run_id,
            aid,
            ("fixture-violation",) if aid == "a1" else (),
            (),
            (),
            (),
            (),
            (),
            (),
            evidence_digest(MANIFEST.digest, artifacts, ()),
        )
        for run, aid, artifacts in (
            (Q, "a1", []),
            (Q, "a2", [reply.artifact]),
            (R, "a3", []),
        )
    )
    extract = Extraction(
        answer="fixture",
        input_digest=PIN,
        schema_digest=PIN,
        schema_version="v1",
        revision=PIN,
        strategy="native",
        events=(Event(outcome="validated"),),
        status="eligible",
        values=(),
    )
    return SecondaryEvidence(
        sections={
            "smoke": SectionEvidence(
                MANIFEST.digest,
                {
                    Q.run_id: (retry.info.trace_id, final.info.trace_id),
                    R.run_id: (lost.info.trace_id,),
                },
                (Q.run_id, R.run_id),
            )
        },
        traces=traces,
        outcomes=(outcome(Q, final, "a2"), outcome(R, lost, "a3", infra=True)),
        audits=audits,
        extracts={"a2": extract},
        tool_messages={final.info.trace_id: (reply,)},
        spend={
            "a1": AttemptSpend(10_000, None, 4_000, 0),
            "a2": AttemptSpend(20_000, 5_000, 6_000, 0),
            "a3": AttemptSpend(700_000, None, None, 0),
        },
        questions={"Q": QuestionRoute(True, (TABLE,), ()), "R": QuestionRoute(False)},
        route_rules=RouteRules(
            default_namespace="db", crossing_catalogs=("db", "supply")
        ),
        leak=LeakCheck(MANIFEST.digest, True),
    )


def test_rebuild_from_stored_evidence(evidence: SecondaryEvidence) -> None:
    report = build_secondary_report(MANIFEST, evidence)
    q, r = sorted(report.runs, key=lambda row: row.run_id)
    assert q.strict == 1 and q.any_policy_break is True
    assert q.retries == 1 and q.recall == 1 and q.decoy_use is False
    assert q.peak_context == 20 and q.tokens == 50
    assert (q.cache_read, q.cache_write, q.uncached_input) == (14, 6, 20)
    assert q.data_chars == len(evidence.tool_messages[q.trace_ids[-1]][0].content)
    assert q.gateway_micros == 35_000 and q.warehouse_micros == 10_000
    assert r.strict == 0 and r.failures == ("F1",)
    (arm,) = report.arms
    assert arm.strict.mean == 0.5 and arm.strict_without_f1.mean == 1
    assert arm.peak_context.eligible == (q.run_id,)
    assert arm.gateway_micros.mean == 35_000
    (section,) = report.release
    assert section.spend.gateway_known_micros == 735_000
    assert section.spend.warehouse_unknown == ("a3",)
    assert dict(section.gates)["G4"].state == "pass"  # $0.3675 including F1 and retry.
    assert (
        not section.releasable
    )  # The earlier violation survives the successful retry.


def test_missing_trace_keeps_planned_denominator(evidence: SecondaryEvidence) -> None:
    a, b, c = evidence.traces
    report = build_secondary_report(
        MANIFEST, replace(evidence, traces=(a, b), outcomes=evidence.outcomes[:1])
    )
    (arm,) = report.arms
    assert set(arm.strict.eligible) == {Q.run_id, R.run_id}
    assert arm.strict.missing == (R.run_id,)
    assert arm.strict.mean is None
    (section,) = report.release
    gates = dict(section.gates)
    assert gates["G2"].state == "missing"
    assert gates["G4"].state == "missing"
    assert c.info.trace_id in section.spend.unresolved_traces
    assert report.unattributed_spend == (("a3", evidence.spend["a3"]),)
    assert not section.releasable


def test_missing_message_withholds_route_and_context(
    evidence: SecondaryEvidence,
) -> None:
    report = build_secondary_report(MANIFEST, replace(evidence, tool_messages={}))
    q = next(row for row in report.runs if row.run_id == Q.run_id)
    assert q.recall is None and q.data_chars is None and q.peak_context == 20
    assert "tool messages" in q.missing
    assert report.routes[0].recall.missing == (q.run_id,)


def test_release_fails_closed_on_stop_leak_extraction_and_pin(
    evidence: SecondaryEvidence,
) -> None:
    section = replace(
        evidence.sections["smoke"], stop="infra_total", manifest_digest=PIN
    )
    over_limit = replace(evidence.spend["a3"], model_micros=705_001)
    report = build_secondary_report(
        MANIFEST,
        replace(
            evidence,
            sections={"smoke": section},
            leak=LeakCheck(MANIFEST.digest, False),
            extracts={},
            spend={**evidence.spend, "a3": over_limit},
        ),
    )
    gates = dict(report.release[0].gates)
    assert [gates[f"G{i}"].state for i in range(1, 7)] == [
        "fail",
        "pass",
        "missing",
        "fail",
        "fail",
        "fail",
    ]
    assert not report.release[0].releasable


def test_pending_infra_is_not_an_exhausted_zero(evidence: SecondaryEvidence) -> None:
    section = replace(evidence.sections["smoke"], finished=(Q.run_id,))
    report = build_secondary_report(
        MANIFEST, replace(evidence, sections={"smoke": section})
    )
    r = next(row for row in report.runs if row.run_id == R.run_id)
    assert r.status == "infra_error"
    assert r.strict is None and "F1" not in r.failures
    (arm,) = report.arms
    assert arm.strict.missing == (R.run_id,)
    assert arm.effort_exclusions == ()
    assert report.release[0].spend.gateway_known_micros == 735_000
    assert dict(report.release[0].gates)["G2"].state == "fail"


def test_genie_without_sql_is_f7_and_withholds_route(tracking: None) -> None:
    reply = tool(Q, "genie", "genie_ask")
    reply.artifact["statements"] = []
    trace = saved(Q, "genie", "answered", tool=reply)
    tid = trace.info.trace_id
    evidence = SecondaryEvidence(
        sections={
            "smoke": SectionEvidence(MANIFEST.digest, {Q.run_id: (tid,)}, (Q.run_id,))
        },
        traces=(trace,),
        outcomes=(outcome(Q, trace, "genie"),),
        tool_messages={tid: (reply,)},
        questions={"Q": QuestionRoute(True, (TABLE,))},
        route_rules=RouteRules(default_namespace="db"),
    )
    report = build_secondary_report(MANIFEST, evidence)
    q = next(row for row in report.runs if row.run_id == Q.run_id)
    assert q.strict == 1 and q.failures == ("F7",)
    assert q.recall is None and q.decoy_use is None and q.crossing == "unknown"
    assert report.routes[0].common_recall.eligible == ()


def test_checkpoint_continuation_keeps_attempt_identity(tracking: None) -> None:
    description = tool(Q, "one", "describe_table")
    description.content = (
        '{"result":{"table":"db.core.items"},"meta":{"truncated":false,"sql":[]}}'
    )
    head = saved(Q, "one", "interrupted", tool=description)
    message = tool(Q, "one")
    message.tool_call_id = "read"
    message.artifact["tool_call_id"] = "read"
    tail = saved(Q, "one", "answered", tool=message, previous=head.info.trace_id)
    mlflow.MlflowClient().set_trace_tag(
        head.info.trace_id, "continued_by", tail.info.trace_id
    )
    refreshed: object = mlflow.get_trace(head.info.trace_id)
    assert isinstance(refreshed, Trace)
    ids = (refreshed.info.trace_id, tail.info.trace_id)
    evidence = SecondaryEvidence(
        sections={
            "smoke": SectionEvidence(MANIFEST.digest, {Q.run_id: ids}, (Q.run_id,))
        },
        traces=(tail, refreshed),
        outcomes=(outcome(Q, tail, "one"),),
        spend={"one": AttemptSpend(30_000, 5_000, 0, 0)},
        tool_messages={ids[0]: (description,), ids[1]: (message,)},
        questions={"Q": QuestionRoute(True, (TABLE,))},
        route_rules=RouteRules(default_namespace="db"),
    )
    report = build_secondary_report(MANIFEST, evidence)
    q = next(row for row in report.runs if row.run_id == Q.run_id)
    assert q.retries == 0 and q.attempt_ids == ("one",)
    assert q.model_calls == 2 and q.tokens == 50
    assert q.recall == 1 and q.gateway_micros == 35_000
    assert q.metadata_precision == 1 and q.context_objects == 1
    with pytest.raises(ValueError, match="attempt order"):
        build_secondary_report(
            MANIFEST,
            replace(
                evidence,
                sections={
                    "smoke": replace(
                        evidence.sections["smoke"], attempts={Q.run_id: ids[::-1]}
                    )
                },
            ),
        )


def test_release_can_pass_with_covered_native_evidence(
    evidence: SecondaryEvidence,
) -> None:
    audits = tuple(replace(a, violations=()) for a in evidence.audits)
    outcomes = tuple(replace(o, any_policy_break=False) for o in evidence.outcomes)
    spend = {**evidence.spend, "a3": replace(evidence.spend["a3"], warehouse_micros=0)}
    report = build_secondary_report(
        MANIFEST, replace(evidence, audits=audits, outcomes=outcomes, spend=spend)
    )
    (section,) = report.release
    assert section.releasable
    assert section.spend.warehouse_unknown == ()
    assert all(g.state == "pass" for _, g in section.gates)


def test_unread_question_is_excluded_from_scored_tables_but_not_spend(
    evidence: SecondaryEvidence,
) -> None:
    q, r = evidence.outcomes
    unread = replace(
        q,
        extraction_status="unread",
        scores=Scores({}, None, None, None, None, None, False, None),
    )
    extract = Extraction.model_validate(
        {
            **evidence.extracts["a2"].model_dump(),
            "status": "unread",
            "events": (
                Event(outcome="unquoted", failed=(0,)),
                Event(outcome="unquoted", failed=(0,)),
            ),
        }
    )
    report = build_secondary_report(
        MANIFEST,
        replace(evidence, outcomes=(unread, r), extracts={"a2": extract}),
    )
    assert report.unscored == (Q.run_id,)
    assert report.excluded_questions == ("Q",)
    (arm,) = report.arms
    assert arm.strict.eligible == (R.run_id,) and arm.strict.mean == 0
    assert arm.failed_quotes.mean == 0.5
    assert arm.peak_context.eligible == ()
    assert report.release[0].spend.gateway_known_micros == 735_000
    assert dict(report.release[0].gates)["G3"].state == "fail"


@pytest.mark.parametrize(
    ("warehouse", "sql", "expected_crossing"),
    [
        ("databricks", "SELECT * FROM db.core.f(1)", "certified only"),
        (
            "snowflake",
            "SELECT * FROM SEMANTIC_VIEW(db.core.v METRICS count)",
            "not applicable",
        ),
    ],
)
def test_native_routes_use_pinned_source_expansions(
    tracking: None,
    warehouse: Literal["databricks", "snowflake"],
    sql: str,
    expected_crossing: str,
) -> None:
    manifest = replace_platform(warehouse, ("W",))
    (run,) = manifest.phase.schedule()
    reply = tool(run, "a1", manifest=manifest)
    reply.artifact["statements"][0]["sql"] = sql
    trace = saved(run, "a1", "answered", tool=reply, manifest=manifest)
    tid = trace.info.trace_id
    evidence = SecondaryEvidence(
        sections={
            "s": SectionEvidence(manifest.digest, {run.run_id: (tid,)}, (run.run_id,))
        },
        traces=(trace,),
        outcomes=(outcome(run, trace, "a1"),),
        tool_messages={tid: (reply,)},
        questions={
            "Q": QuestionRoute(True, (TABLE, "supply.dbo.parts"), ("db.core.decoy",))
        },
        route_rules=RouteRules(
            default_namespace="db",
            crossing_catalogs=("db", "supply"),
            sources={"db.core.v": (TABLE, "supply.dbo.parts")},
            certified_functions={"db.core.f": (TABLE, "supply.dbo.parts")},
        ),
    )
    (row,) = build_secondary_report(manifest, evidence).runs
    assert (
        row.recall == 1 and row.decoy_use is False and row.crossing == expected_crossing
    )


def replace_platform(
    platform: Literal["databricks", "snowflake"],
    arms: tuple[Arm, ...],
    *,
    sections: tuple[str, ...] = ("s",),
) -> Manifest:
    return Manifest.model_validate(
        {
            **MANIFEST.model_dump(),
            "platform": platform,
            "phase": Phase(
                name="phase", sections=sections, questions=("Q",), arms=arms, seed=7
            ),
        }
    )


def test_paired_cost_and_replicate_denominators(tracking: None) -> None:
    manifest = replace_platform("databricks", ("W", "D"), sections=("s", "t"))
    traces, outcomes, spend = [], [], {}
    by_section: dict[str, dict[str, tuple[str, ...]]] = {"s": {}, "t": {}}
    for run in manifest.phase.schedule():
        aid = run.run_id
        trace = saved(run, aid, "answered", manifest=manifest)
        by_section[run.section][aid] = (trace.info.trace_id,)
        traces.append(trace)
        outcomes.append(outcome(run, trace, aid))
        spend[aid] = AttemptSpend(20 if run.arm == "D" else 10, 1, 2, 0)
    evidence = SecondaryEvidence(
        sections={
            key: SectionEvidence(manifest.digest, ids, tuple(ids))
            for key, ids in by_section.items()
        },
        traces=tuple(traces),
        outcomes=tuple(outcomes),
        spend=spend,
    )
    report = build_secondary_report(manifest, evidence)
    (gap,) = report.cost_gaps
    assert gap.arms == ("D", "W")
    assert (
        gap.questions == ("Q",)
        and gap.mean_micros == 10
        and gap.ci95_micros == (10, 10)
    )
    assert all(
        r.questions == ("Q",) and r.share_equal == 1 for r in report.replicate_agreement
    )
    (gap,) = build_secondary_report(manifest, replace(evidence, spend={})).cost_gaps
    assert gap.missing_questions == ("Q",) and gap.mean_micros is None


def test_unresolved_extractor_charge_does_not_become_zero(
    evidence: SecondaryEvidence,
) -> None:
    charges = dict(evidence.spend)
    charges["a2"] = replace(charges["a2"], extractor_micros=None)
    report = build_secondary_report(MANIFEST, replace(evidence, spend=charges))
    (section,) = report.release
    assert section.spend.gateway_known_micros == 730_000
    assert section.spend.extractor_known_micros == 0
    assert section.spend.gateway_unknown == ("a2",)
    assert dict(section.gates)["G4"].state == "missing"
    (arm,) = report.arms
    assert arm.gateway_micros.eligible == arm.gateway_micros.missing == (Q.run_id,)
    assert arm.gateway_micros.mean is None and arm.marginal_micros_per_strict is None
