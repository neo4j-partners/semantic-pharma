"""Question-paired benchmark analysis from replay outcomes."""

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np

from pharma_eval.evaluation.replay import Outcome
from pharma_eval.experiment import Scenario
from pharma_eval.tool_context import Arm

type Family = Literal["B2", "B3", "G", "Snowflake"]
type Pair = tuple[Arm, Arm]
type Observation = tuple[Scenario, Outcome]
_GROUPS = ("raw-schema", "Graph", "Databricks")
APPROVED_PAIRS: Mapping[Family, Mapping[str, Pair]] = {
    "B2": {"D-W": ("D", "W"), "N-W": ("N", "W"), "D-N": ("D", "N")},
    "B3": {
        "A1": ("D", "W"),
        "A2": ("N", "W"),
        "A3": ("K", "W"),
        "A4": ("D", "N"),
        "A5": ("D", "K"),
        "A6": ("N", "K"),
    },
    "G": {"G1": ("G", "W"), "G2": ("G", "D")},
    "Snowflake": {
        "K-W": ("K", "W"),
        "S-W": ("S", "W"),
        "N-W": ("N", "W"),
        "S-N": ("S", "N"),
        "S-K": ("S", "K"),
        "N-K": ("N", "K"),
    },
}


@dataclass(frozen=True)
class Sample:
    """Supply the frozen schedule and its complete replay, in either order."""

    platform: Literal["databricks", "snowflake"]
    schedule: tuple[Scenario, ...]
    outcomes: tuple[Outcome, ...]

    def joined(self) -> tuple[Observation, ...]:
        indexed = {o.run_id: o for o in self.outcomes}
        if (
            len(indexed) != len(self.outcomes)
            or len(indexed) != len(self.schedule)
            or indexed.keys() != {s.run_id for s in self.schedule}
            or len({s.phase for s in self.schedule}) != 1
        ):
            raise ValueError("Duplicate, missing or mixed phase evidence")
        for o in self.outcomes:
            pair = o.strict, o.scores.lenient_strict
            if (
                o.status == "interrupted"
                or (o.status == "infra_error" and pair != (0, 0))
                or pair not in ((None, None), (0, 0), (0, 1), (1, 1))
            ):
                raise ValueError(f"Invalid final scores for {o.run_id}")
        return tuple((s, indexed[s.run_id]) for s in self.schedule)


@dataclass(frozen=True)
class Estimate:
    questions: tuple[str, ...]
    left_means: tuple[float, ...]
    right_means: tuple[float, ...]
    gaps: tuple[float, ...]
    runs: tuple[int, int]
    mean: float
    ci95: tuple[float, float]
    ci90: tuple[float, float]
    p: float
    stratified: bool


@dataclass(frozen=True)
class Comparison:
    name: str
    arms: Pair
    primary: Estimate
    adjusted_p: float
    decision: str
    strict: Estimate | None
    strict_decision: str | None
    robust: bool | None


@dataclass(frozen=True)
class Report:
    family: Family
    historical: bool
    rows: tuple[Comparison, ...]
    omitted: tuple[str, ...]
    dropped: tuple[str, ...]
    unscored: tuple[str, ...]
    included: tuple[Observation, ...]
    excluded: tuple[Observation, ...]

    @property
    def omitted_arms(self) -> tuple[Arm, ...]:
        expected = {
            arm for pair in APPROVED_PAIRS[self.family].values() for arm in pair
        }
        return tuple(sorted(expected - {s.arm for s, _ in self.included}))

    @property
    def effort(self) -> tuple[Observation, ...]:
        """Timing, cost and context only. Keep exhausted F1 zeros for accuracy."""
        return tuple(row for row in self.included if row[1].status != "infra_error")


def _population(
    sample: Sample, family: Family, g: Sample | None
) -> tuple[Observation, ...]:
    platform = "snowflake" if family == "Snowflake" else "databricks"
    allowed = {
        arm
        for pair in APPROVED_PAIRS["B3" if family == "G" else family].values()
        for arm in pair
    }
    if sample.platform != platform or any(
        s.arm not in allowed for s in sample.schedule
    ):
        raise ValueError("Wrong platform or arms for family")
    main = sample.joined()
    if family != "G":
        if g is not None:
            raise ValueError("G requires a separate analysis")
        return main
    if g is None or g.platform != platform or any(s.arm != "G" for s in g.schedule):
        raise ValueError("Expected separate Databricks G schedule")
    extra = g.joined()
    subset = {s.question_id for s, _ in extra}
    if (
        len(subset) != 30
        or len(subset) != len(extra)
        or not subset <= {s.question_id for s, _ in main}
        or extra[0][0].phase == main[0][0].phase
    ):
        raise ValueError("Invalid G subset or phase")
    return extra + tuple(
        (s, o) for s, o in main if s.question_id in subset and s.arm in ("W", "D")
    )


def _estimate(
    rows: tuple[Observation, ...],
    arms: Pair,
    groups: Mapping[str, str] | None,
    *,
    strict: bool,
    historical: bool,
) -> Estimate | None:
    left, right = arms
    values: dict[Arm, dict[str, list[int]]] = {
        left: defaultdict(list),
        right: defaultdict(list),
    }
    for s, o in rows:
        score = o.strict if strict else o.scores.lenient_strict
        if s.arm in values and score is not None:
            values[s.arm][s.question_id].append(score)
    a, b = values[left], values[right]
    questions = tuple(sorted(a.keys() & b.keys()))
    if not questions:
        return None
    left_means = tuple(float(np.mean(a[q])) for q in questions)
    right_means = tuple(float(np.mean(b[q])) for q in questions)
    gaps = np.subtract(left_means, right_means)
    labels = [groups[q] for q in questions] if groups is not None else []
    counts = Counter(groups.values() if historical and groups is not None else labels)
    stratified = all(counts[label] >= 5 for label in _GROUPS)
    strata = np.array(labels) if stratified else np.zeros(len(questions))
    # Keep original column order and one PCG64 stream per paired estimate.
    rng = np.random.default_rng(298895000)
    draws = np.empty((10000, len(questions)))
    for label in np.unique(strata):
        positions = np.flatnonzero(strata == label)
        draws[:, positions] = rng.choice(gaps[positions], size=(10000, len(positions)))
    means = draws.mean(axis=1)
    p = min(1.0, 2 * float(min(np.mean(means <= 0), np.mean(means >= 0))))

    def interval(level: float) -> tuple[float, float]:
        low, high = np.quantile(means, [(1 - level) / 2, (1 + level) / 2])
        return float(low), float(high)

    runs = sum(len(a[q]) for q in questions), sum(len(b[q]) for q in questions)
    return Estimate(
        questions,
        left_means,
        right_means,
        tuple(map(float, gaps)),
        runs,
        float(gaps.mean()),
        interval(0.95),
        interval(0.90),
        p,
        stratified,
    )


def _decision(family: Family, arms: Pair, estimate: Estimate, p: float) -> str:
    passed = p < 0.05
    if family == "B2":
        if arms == ("D", "N"):
            low, high = estimate.ci90
            within = low >= -0.10 and high <= 0.10
            if passed:
                return "different but within the margin" if within else "different"
            return "equivalent" if within else "inconclusive"
        return "passes" if passed and estimate.mean > 0 else "fails"
    if arms[1] == "W" and estimate.mean < 0:
        return "fails"
    if not passed:
        return "no difference shown"
    higher = arms[0] if estimate.mean > 0 else arms[1]
    return "passes" if arms[1] == "W" else f"differs, {higher} higher"


def _compare(
    family: Family,
    rows: tuple[Observation, ...],
    groups: Mapping[str, str] | None,
    *,
    historical: bool,
) -> tuple[Comparison, ...]:
    pairs = APPROVED_PAIRS[family]
    tests = {
        name: e
        for name, pair in pairs.items()
        if (
            e := _estimate(
                rows, pair, groups, historical=historical, strict=family == "B2"
            )
        )
    }
    adjusted: dict[str, float] = {}
    running = 0.0
    # Unavailable hypotheses occupy the end of the declared Holm family.
    family_size = len(tests) if historical else len(pairs)
    for rank, name in enumerate(sorted(tests, key=lambda n: tests[n].p)):
        running = max(running, min(1.0, (family_size - rank) * tests[name].p))
        adjusted[name] = running
    results = []
    for name, primary in tests.items():
        arms = pairs[name]
        decision = _decision(family, arms, primary, adjusted[name])
        sensitivity = (
            None
            if family == "B2"
            else _estimate(rows, arms, groups, historical=historical, strict=True)
        )
        check = (
            _decision(family, arms, sensitivity, sensitivity.p) if sensitivity else None
        )
        robust = (
            check == decision
            if check and decision.startswith(("passes", "differs"))
            else None
        )
        results.append(
            Comparison(
                name,
                arms,
                primary,
                adjusted[name],
                decision,
                sensitivity,
                check,
                robust,
            )
        )
    return tuple(results)


def analyze(
    sample: Sample,
    family: Family,
    *,
    groups: Mapping[str, str] | None = None,
    g: Sample | None = None,
    historical: bool = False,
) -> Report:
    """Analyze one declared family. Pass the separate G replay only for G.

    B3 preregistration 3 applies the minimum group size per paired row.
    For frozen report parity, historical=True uses the full question folder
    supplied in groups, including questions without pairs, and adjusts only
    comparisons with estimates.
    """
    if historical and family != "B3":
        raise ValueError("Historical group threshold applies only to B3")
    all_rows = _population(sample, family, g)
    if family == "B2":
        groups = None
    elif groups is None or any(
        groups.get(s.question_id) not in _GROUPS for s, _ in all_rows
    ):
        raise ValueError("Missing or invalid skill group")
    unscored = tuple(sorted(o.run_id for _, o in all_rows if o.strict is None))
    dropped = tuple(sorted({s.question_id for s, o in all_rows if o.strict is None}))
    kept = tuple((s, o) for s, o in all_rows if s.question_id not in dropped)
    if not kept:
        raise ValueError("No scored questions")
    if family == "B2":
        arms = {s.arm for s, _ in kept}
        for q in {s.question_id for s, _ in kept}:
            if arms != {s.arm for s, _ in kept if s.question_id == q}:
                raise ValueError("Incomplete B2 question")
    rows = _compare(family, kept, groups, historical=historical)
    omitted = tuple(
        n for n in APPROVED_PAIRS[family] if n not in {r.name for r in rows}
    )
    excluded = tuple((s, o) for s, o in all_rows if s.question_id in dropped)
    return Report(family, historical, rows, omitted, dropped, unscored, kept, excluded)
