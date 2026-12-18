"""Route coverage is separate from strict scoring and execution success."""

from dataclasses import replace
from typing import Literal

import mlflow
import pytest
from mlflow.entities import Trace
from tests.pharma_eval.replacement.reporting import test_secondary as fixture
from tests.pharma_eval.replacement.reporting.test_secondary import tracking as tracking

from pharma_eval.reporting import (
    QuestionRoute,
    RouteRules,
    SecondaryEvidence,
    SectionEvidence,
    build_secondary_report,
)
from pharma_eval.tool_context import AttemptStatus

DECOY = "supply.core.obsolete"
QUESTION = QuestionRoute(True, (fixture.TABLE,), (DECOY,))
RULES = RouteRules(default_namespace="db", crossing_catalogs=("db", "supply"))


@pytest.mark.parametrize("status", ["infra_error", "context_overflow", "cutoff"])
def test_terminal_zero_withholds_route_for_common_question(
    tracking: None, status: AttemptStatus
) -> None:
    manifest = fixture.replace_platform("databricks", ("W", "K"))
    runs = {run.arm: run for run in manifest.phase.schedule()}
    w, k = runs["W"], runs["K"]
    query = fixture.tool(w, "stopped", manifest=manifest)
    peer = fixture.tool(k, "peer", manifest=manifest)
    failed = fixture.saved(w, "stopped", status, tool=query, manifest=manifest)
    answered = fixture.saved(k, "peer", "answered", tool=peer, manifest=manifest)
    attempts = {w.run_id: (failed.info.trace_id,), k.run_id: (answered.info.trace_id,)}
    evidence = SecondaryEvidence(
        sections={
            w.section: SectionEvidence(manifest.digest, attempts, tuple(attempts))
        },
        traces=(failed, answered),
        outcomes=(
            replace(fixture.outcome(w, failed, "stopped", infra=True), status=status),
            fixture.outcome(k, answered, "peer"),
        ),
        tool_messages={failed.info.trace_id: (query,), answered.info.trace_id: (peer,)},
        questions={"Q": QUESTION},
        route_rules=RULES,
    )
    report = build_secondary_report(manifest, evidence)
    stopped = next(row for row in report.runs if row.run_id == w.run_id)
    assert stopped.strict == 0 and stopped.sql_statements == 1
    assert stopped.recall is None
    assert stopped.decoy_use is None
    assert stopped.crossing is None
    routes = {row.arm: row for row in report.routes}
    assert routes["W"].recall.missing == (w.run_id,)
    assert routes["W"].strict.eligible == ()
    assert routes["K"].recall.eligible == (k.run_id,)
    for row in routes.values():
        assert row.common_recall.eligible == row.common_strict.eligible == ()


@pytest.mark.parametrize("state", ["failed", "blocked"])
def test_decoy_before_success_counts_only_when_sent(
    tracking: None, state: Literal["failed", "blocked"]
) -> None:
    manifest = fixture.replace_platform("databricks", ("W",))
    (run,) = manifest.phase.schedule()
    first = fixture.tool(run, "one", manifest=manifest)
    second = fixture.tool(run, "one", manifest=manifest)
    first.status = "error"
    first.tool_call_id = first.artifact["tool_call_id"] = "first-call"
    first.artifact["status"] = state
    first.artifact["statements"][0].update(
        sql="SELECT * FROM supply.core.obsolete",
        status=state,
        statement_id="failed-query" if state == "failed" else None,
    )
    head = fixture.saved(run, "one", "interrupted", tool=first, manifest=manifest)
    tail = fixture.saved(
        run,
        "one",
        "answered",
        previous=head.info.trace_id,
        tool=second,
        manifest=manifest,
    )
    ids = (head.info.trace_id, tail.info.trace_id)
    mlflow.MlflowClient().set_trace_tag(ids[0], "continued_by", ids[1])
    head = mlflow.get_trace(ids[0])
    assert isinstance(head, Trace)
    evidence = SecondaryEvidence(
        sections={
            run.section: SectionEvidence(
                manifest.digest, {run.run_id: ids}, (run.run_id,)
            )
        },
        traces=(head, tail),
        outcomes=(fixture.outcome(run, tail, "one"),),
        tool_messages={ids[0]: (first,), ids[1]: (second,)},
        questions={"Q": QUESTION},
        route_rules=RULES,
    )
    (row,) = build_secondary_report(manifest, evidence).runs
    assert row.strict == row.recall == 1
    assert row.decoy_use is (state == "failed")
    assert row.crossing == ("several queries" if state == "failed" else "did not cross")
    assert row.failed_sql == int(state == "failed")
