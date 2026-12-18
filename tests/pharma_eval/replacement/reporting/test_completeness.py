"""Missing outcomes and unresolved receipts cannot improve a release decision."""

from dataclasses import replace

import pytest
from tests.pharma_eval.replacement.reporting import test_secondary as fixture
from tests.pharma_eval.replacement.reporting.test_secondary import evidence as evidence
from tests.pharma_eval.replacement.reporting.test_secondary import tracking as tracking

from pharma_eval.evaluation.audit import AttemptAudit, evidence_digest
from pharma_eval.reporting import (
    AttemptSpend,
    LeakCheck,
    QuestionRoute,
    SecondaryEvidence,
    SectionEvidence,
    build_secondary_report,
)


def test_missing_trace_preserves_unassigned_receipt(
    evidence: SecondaryEvidence,
) -> None:
    report = build_secondary_report(
        fixture.MANIFEST,
        replace(evidence, traces=evidence.traces[:2], outcomes=evidence.outcomes[:1]),
    )
    (arm,) = report.arms
    for estimate in (arm.strict, arm.strict_without_f1, arm.tokens):
        assert estimate.missing == (fixture.R.run_id,)
        assert estimate.mean is None
    assert report.unattributed_spend == (("a3", evidence.spend["a3"]),)
    (section,) = report.release
    assert section.spend.gateway_known_micros == 35_000
    assert report.unattributed_spend[0][1].model_micros == 700_000
    assert not section.releasable


@pytest.mark.parametrize("amount", [-1, True])
def test_invalid_fixed_amount(evidence: SecondaryEvidence, amount: int) -> None:
    with pytest.raises(ValueError, match="fixed"):
        build_secondary_report(
            fixture.MANIFEST, replace(evidence, fixed_micros={"startup": amount})
        )


@pytest.mark.parametrize(
    "missing",
    ["warehouse", "genie", "fixed", "gateway", "receipt", "extra"],
)
def test_non_smoke_release_requires_all_receipts(tracking: None, missing: str) -> None:
    manifest = fixture.replace_platform("databricks", ("W",))
    (run,) = manifest.phase.schedule()
    trace = fixture.saved(run, "lost", "infra_error", manifest=manifest)
    section = SectionEvidence(
        manifest.digest, {run.run_id: (trace.info.trace_id,)}, (run.run_id,)
    )
    audit = AttemptAudit(
        run.run_id,
        "lost",
        (),
        (),
        (),
        (),
        (),
        (),
        (),
        evidence_digest(manifest.digest, (), ()),
    )
    receipt = AttemptSpend(700_000, None, 12_000, 0)
    clean = SecondaryEvidence(
        sections={run.section: section},
        traces=(trace,),
        outcomes=(fixture.outcome(run, trace, "lost", infra=True),),
        audits=(audit,),
        spend={"lost": receipt},
        questions={run.question_id: QuestionRoute(False)},
        leak=LeakCheck(manifest.digest, True),
        fixed_micros={"setup": 1},
    )
    (ready,) = build_secondary_report(manifest, clean).release
    assert ready.releasable
    assert dict(ready.gates)["G4"].state == "not applicable"
    if missing == "fixed":
        changed = replace(clean, fixed_micros={"setup": None})
    elif missing == "extra":
        changed = replace(clean, spend={**clean.spend, "orphan": receipt})
        with pytest.raises(ValueError, match="Unrelated attempt evidence"):
            build_secondary_report(manifest, changed)
        return
    elif missing == "receipt":
        changed = replace(clean, spend={})
    else:
        partial = {
            "warehouse": replace(receipt, warehouse_micros=None),
            "genie": replace(receipt, genie_micros=None),
            "gateway": replace(receipt, model_micros=None),
        }[missing]
        changed = replace(clean, spend={"lost": partial})
    report = build_secondary_report(manifest, changed)
    (blocked,) = report.release
    assert not blocked.releasable
    expected = "setup" if missing == "fixed" else "lost"
    assert any(
        gate.state in ("missing", "fail") and expected in gate.evidence_ids
        for _, gate in blocked.gates
    )


def test_missing_replicate_withholds_cost_interval_and_agreement(
    tracking: None,
) -> None:
    phase = fixture.MANIFEST.phase.model_copy(
        update={"sections": ("one", "two"), "arms": ("W", "K")}
    )
    manifest = fixture.MANIFEST.model_copy(update={"phase": phase})
    attempts = {
        run: fixture.saved(run, run.run_id, "answered", manifest=manifest)
        for run in phase.schedule()
    }
    sections = {}
    for name in phase.sections:
        grouped = {
            r.run_id: (t.info.trace_id,)
            for r, t in attempts.items()
            if r.section == name
        }
        sections[name] = SectionEvidence(manifest.digest, grouped, tuple(grouped))
    snapshot = SecondaryEvidence(
        sections=sections,
        traces=tuple(attempts.values()),
        outcomes=tuple(fixture.outcome(r, t, r.run_id) for r, t in attempts.items()),
        spend={r.run_id: AttemptSpend(10, 0, 0, 0) for r in attempts},
    )
    complete = build_secondary_report(manifest, snapshot)
    assert complete.cost_gaps[0].mean_micros == 0
    assert complete.replicate_agreement[0].share_equal == 1
    lost = next(
        r
        for r in attempts
        if r.question_id == "R" and r.arm == "W" and r.section == "two"
    )
    report = build_secondary_report(
        manifest,
        replace(snapshot, traces=tuple(t for r, t in attempts.items() if r != lost)),
    )
    (cost,) = report.cost_gaps
    assert cost.missing_questions == ("R",)
    assert cost.mean_micros is None and cost.ci95_micros is None
    warehouse, knowledge = report.replicate_agreement
    assert warehouse.missing_questions == ("R",) and warehouse.share_equal is None
    assert knowledge.share_equal == 1
    assert report.unattributed_spend == ((lost.run_id, snapshot.spend[lost.run_id]),)
    assert all(
        lost.run_id in dict(section.gates)["unattributed spend"].evidence_ids
        for section in report.release
    )
