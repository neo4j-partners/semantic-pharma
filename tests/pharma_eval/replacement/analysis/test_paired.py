from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from pharma_eval.analysis import Sample, analyze
from pharma_eval.evaluation.replay import Outcome
from pharma_eval.evaluation.scorers import Scores
from pharma_eval.experiment import Arm, Scenario


def result(
    run: Scenario, value: int | None, *, relaxed: int | None = None, infra: bool = False
) -> Outcome:
    scores = Scores(
        {},
        value,
        value,
        value,
        value,
        value if relaxed is None else relaxed,
        False,
        None,
    )
    return Outcome(
        run.run_id,
        run.run_id + "-retry2",
        run.run_id + "-trace",
        "infra_error" if infra else "answered",
        None if infra else "eligible",
        scores,
        False,
        True,
    )


def test_frozen_population() -> None:
    data = yaml.safe_load(
        Path("tests/fixtures/replacement/baseline-0c.yaml").read_text()
    )["paired"]
    schedule = tuple(
        Scenario("baseline", str(r), q, a, r) for q, a, r, _ in data["rows"]
    )
    outcomes = tuple(
        result(run, int(v) if v.isdigit() else None)
        for run, (*_, v) in zip(schedule, data["rows"], strict=True)
    )
    sample = Sample("databricks", schedule, outcomes[::-1])
    report = analyze(
        sample, "B3", groups=dict.fromkeys((s.question_id for s in schedule), "Graph")
    )
    (row,) = report.rows
    assert row.name == "A3"
    assert list(row.primary.questions) == data["expected_questions"]
    assert list(row.primary.left_means) == data["expected_k_means"]
    assert list(row.primary.right_means) == data["expected_w_means"]
    assert report.omitted_arms == ("D", "N")
    assert report.unscored == ("baseline_K_sample-c_r2", "baseline_K_sample-d_r1")
    assert len(report.excluded) == 6
    assert list(row.primary.gaps) == data["expected_k_minus_w"]
    assert row.primary.mean == data["expected_equal_question_average"]
    assert list(report.dropped) == data["expected_dropped"]
    assert report.omitted == ("A1", "A2", "A4", "A5", "A6")


def design(n: int, arms: tuple[Arm, ...], phase: str = "main") -> Sample:
    runs = tuple(
        Scenario(phase, "s1", f"Q{i:02}", a, 1) for i in range(n) for a in arms
    )

    def observed(s: Scenario) -> Outcome:
        i = int(s.question_id[1:])
        value = int(
            (s.arm in ("D", "S") and i % 3 == 0) or (s.arm in ("G", "N") and i % 5 == 0)
        )
        return result(s, value, relaxed=1 if s.arm == "K" else value)

    return Sample(
        "snowflake" if "S" in arms else "databricks", runs, tuple(map(observed, runs))
    )


GROUPS = {f"Q{i:02}": ("raw-schema", "Graph", "Databricks")[i % 3] for i in range(90)}


def test_b2() -> None:
    sample = design(12, ("D", "N", "W"))
    rows = analyze(sample, "B2").rows
    assert [r.name for r in rows] == ["D-W", "N-W", "D-N"]
    assert [r.primary.p for r in rows] == pytest.approx([0.0132, 0.0644, 0.8296])
    assert [r.adjusted_p for r in rows] == pytest.approx([0.0396, 0.1288, 0.8296])
    assert rows[0].primary.ci95 == pytest.approx((1 / 12, 7 / 12))
    assert rows[2].primary.ci90 == pytest.approx((-0.25, 5 / 12))
    assert [r.decision for r in rows] == ["passes", "fails", "inconclusive"]
    assert all(r.strict is None for r in rows)


@pytest.mark.parametrize(
    ("wins", "decision"),
    [(0, "equivalent"), (1, "different but within the margin"), (2, "different")],
)
def test_h2(wins: int, decision: str) -> None:
    runs = tuple(
        Scenario("b2", str(i), "Q", a, i) for i in range(1, 11) for a in ("D", "N", "W")
    )
    scores = tuple(
        result(s, int(s.arm == "D" and s.replicate <= wins), relaxed=1) for s in runs
    )
    row = analyze(Sample("databricks", runs, scores), "B2").rows[-1]
    assert row.primary.ci90 == (wins / 10, wins / 10)
    assert row.decision == decision


def test_b3() -> None:
    sample = design(15, ("W", "D", "N", "K"))
    rows = analyze(sample, "B3", groups=GROUPS).rows
    assert [r.name for r in rows] == ["A1", "A2", "A3", "A4", "A5", "A6"]
    assert all(r.primary.stratified for r in rows)
    assert rows[0].primary.ci95 == (1 / 3, 1 / 3)
    assert rows[3].primary.ci95 == pytest.approx((-1 / 15, 1 / 3))
    assert [r.primary.p for r in rows] == pytest.approx([0, 0.0696, 0, 0.3216, 0, 0])
    assert [r.adjusted_p for r in rows] == pytest.approx([0, 0.1392, 0, 0.3216, 0, 0])
    assert rows[2].decision == "passes"
    assert rows[2].strict_decision == "no difference shown"
    assert rows[2].robust is False
    assert rows[4].decision == "differs, K higher"
    assert rows[4].strict_decision == "differs, D higher"
    small = analyze(design(12, ("W", "D", "N")), "B3", groups=GROUPS)
    assert not small.rows[0].primary.stratified
    assert small.rows[0].primary.p == pytest.approx(0.0132)
    assert small.rows[0].adjusted_p == pytest.approx(0.0792)
    assert small.rows[0].decision == "no difference shown"
    prior = analyze(design(12, ("W", "D", "N")), "B3", groups=GROUPS, historical=True)
    assert prior.rows[0].adjusted_p == 0  # Historical full-folder stratification.
    same_groups = {q: GROUPS[q] for q in GROUPS if q < "Q12"}
    prior = analyze(
        design(12, ("W", "D", "N")), "B3", groups=same_groups, historical=True
    )
    assert prior.rows[0].adjusted_p == pytest.approx(0.0396)
    assert prior.rows[0].decision == "passes"


def test_g() -> None:
    main = design(90, ("W", "D", "N", "K"))
    g = design(30, ("G",), "separate")
    rows = analyze(main, "G", groups=GROUPS, g=g).rows
    assert [r.name for r in rows] == ["G1", "G2"]
    assert [r.adjusted_p for r in rows] == pytest.approx([0.0084, 0.1254])
    partial = analyze(design(90, ("W", "N")), "G", groups=GROUPS, g=g)
    assert partial.omitted == ("G2",)
    assert partial.rows[0].adjusted_p == pytest.approx(0.0084)
    assert rows[0].primary.runs == (30, 30)
    assert rows[1].primary.questions == tuple(sorted(s.question_id for s in g.schedule))
    assert rows[1].primary.mean == pytest.approx(-2 / 15)
    with pytest.raises(ValueError, match="separate"):
        analyze(main, "B3", groups=GROUPS, g=g)
    with pytest.raises(ValueError, match="subset"):
        analyze(design(15, ("W", "D")), "G", groups=GROUPS, g=g)


def test_snowflake() -> None:
    sample = design(12, ("W", "K", "S", "N"))
    with pytest.raises(ValueError, match="platform"):
        analyze(sample, "B3", groups=GROUPS)
    rows = analyze(sample, "Snowflake", groups=GROUPS).rows
    assert [r.name for r in rows] == ["K-W", "S-W", "N-W", "S-N", "S-K", "N-K"]
    assert rows[1].primary.p == 0.0132
    assert rows[1].adjusted_p == pytest.approx(0.0396)
    assert rows[3].primary.p == 0.8296
    partial = analyze(design(12, ("W", "S", "N")), "Snowflake", groups=GROUPS)
    assert partial.omitted == ("K-W", "S-K", "N-K")
    assert partial.rows[0].adjusted_p == pytest.approx(0.0792)


def test_f1_and_coverage() -> None:
    sample = design(12, ("D", "W"))
    f1 = result(sample.schedule[0], 0, infra=True)
    corrected = replace(sample, outcomes=(f1, *sample.outcomes[1:]))
    report = analyze(corrected, "B3", groups=GROUPS)
    assert report.rows[0].primary.mean == 0.25
    assert report.rows[0].primary.runs == (12, 12)
    assert len(report.effort) == 23
    assert all(o != f1 for _, o in report.effort)
    assert all(o.any_policy_break for _, o in report.included)
    for bad in (sample.outcomes[1:], (*sample.outcomes, f1)):
        with pytest.raises(ValueError, match="Duplicate"):
            analyze(replace(sample, outcomes=bad), "B3", groups=GROUPS)
    with pytest.raises(ValueError, match="Invalid final"):
        analyze(
            replace(
                sample,
                outcomes=(
                    result(sample.schedule[0], 1, infra=True),
                    *sample.outcomes[1:],
                ),
            ),
            "B3",
            groups=GROUPS,
        )


def test_historical_threshold() -> None:
    main = design(15, ("W", "D", "N"))
    # N has no scheduled Q14. A1 still has all fifteen pairs.
    sample = replace(main, schedule=main.schedule[:-1], outcomes=main.outcomes[:-1])
    groups = {q: GROUPS[q] for q in GROUPS if q < "Q15"}
    current = analyze(sample, "B3", groups=groups)
    historical = analyze(sample, "B3", groups=groups, historical=True)
    assert current.rows[0].primary.stratified
    assert not current.rows[-1].primary.stratified
    assert historical.rows[-1].primary.stratified
    assert historical.rows[-1].primary.runs == (14, 14)
    assert historical.rows[-1].primary.questions == current.rows[-1].primary.questions
    with pytest.raises(ValueError, match="Incomplete"):
        analyze(sample, "B2")
