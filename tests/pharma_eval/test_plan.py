"""The plan file model, the run order, resume, the cap and the infra limit."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from pharma_eval.agent.plan import (
    Plan,
    cap_stop,
    finished_ids,
    infra_stop,
    load_plan,
    pending_runs,
    planned_runs,
)
from pharma_eval.questions import Question, load_questions
from pharma_eval.records import B2_ARMS, Arm, RunRecord, append_run
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG

from .scores_fixtures import _record

IDS = [f"Q{n}" for n in range(1, 9)]
PLAN = f"""
manifest: m.json
questions: []
holdout_dir: sealed/holdout
holdout_questions: [sealed/holdout/H1.yaml]
phases:
- {{name: P0, sections: [a, b], questions: {IDS}, arms: [W, D, N], seed: 7,
   workers: 1, cap_usd: 25}}
- {{name: B2a, sections: [a], questions: {IDS[:4]}, arms: [W, N], seed: 7,
   workers: 1, cap_usd: 60.5}}
"""
Edit = Callable[[dict[str, Any]], object] | None


def _plan(tmp_path: Path, edit: Edit = None) -> Plan:
    data = yaml.safe_load(PLAN)
    if edit is not None:
        edit(data)
    path = tmp_path / "plan.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return load_plan(path)


def _questions(root: Path) -> list[Question]:
    return list(load_questions(root / "eval/questions/questions.yaml").questions[:8])


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (None, None),
        (lambda p: p["phases"][0].update(workers=4), "workers"),
        (lambda p: p["phases"][0].update(workers=0), "workers"),
        (lambda p: p["phases"][0].pop("cap_usd"), "cap_usd"),
        (lambda p: p["phases"][0].update(cap_usd=0), "cap_usd"),
        (lambda p: p["phases"][0].update(arms=["W", "X"]), "arms"),
        (lambda p: p["phases"][0].update(arms=["W", "W"]), "arms"),
        (lambda p: p["phases"][0].update(questions=["Q1", "Q1"]), "questions"),
        (lambda p: p["phases"][0].update(sections=[]), "sections"),
        (lambda p: p["phases"][0].update(seed="seven"), "seed"),
        (lambda p: p["phases"][0].update(budget=5), "budget"),
        (lambda p: p["phases"].append(p["phases"][0]), "phases"),
        (lambda p: p.update(phases=[]), "phases"),
        (lambda p: p.pop("manifest"), "manifest"),
        (lambda p: p.update(holdout_questions=[]), "questions"),
        (lambda p: p.update(holdout_questions=["sealed/H1.yaml"]), "outside"),
        (lambda p: p.update(holdout_questions=["sealed/holdout/../H"]), "outside"),
    ],
)
def test_plan_file_is_validated(tmp_path: Path, edit: Edit, field: str | None) -> None:
    if field is not None:
        with pytest.raises(ConfigError, match=field):
            _plan(tmp_path, edit)
        return
    plan = _plan(tmp_path)
    assert plan.holdout_questions == [Path("sealed/holdout/H1.yaml")]
    p0, b2 = plan.phases
    assert (p0.name, p0.sections, p0.questions, p0.seed) == ("P0", ["a", "b"], IDS, 7)
    assert (p0.arms, p0.workers, p0.cap_usd) == (list(B2_ARMS), 1, 25.0)
    assert (b2.name, b2.arms, b2.cap_usd) == ("B2a", [Arm.WAREHOUSE, Arm.NEO4J], 60.5)


def test_the_b2_and_c12_plans(root: Path) -> None:
    p0, b2 = load_plan(root / "eval/plans/b2.yaml").phases
    got = [(p.name, p.sections, len(p.questions), p.cap_usd) for p in (p0, b2)]
    assert got == [("p0", ["s1"], 8, 25), ("b2", ["b2a", "b2b"], 39, 60)]
    assert [(p.arms, p.seed) for p in (p0, b2)] == [(list(B2_ARMS), 1795913405)] * 2
    assert not set(p0.questions) & set(b2.questions)
    [c12] = (plan := load_plan(root / "eval/plans/c12.yaml")).phases
    assert (c12.name, c12.sections, c12.cap_usd) == ("c12", ["s1", "s2", "s3"], 6.66)
    assert c12.questions == ["CQ09", "CQ17", "CQ24", "GQ04", "GQ19"]
    assert set(c12.questions) < set(b2.questions)
    assert plan.harness == Path("eval/config/sonnet/harness.yaml")


def test_committed_plans_name_no_absolute_path(root: Path) -> None:
    # A plan is read from the repo root, so a relative path works on any machine.
    # The B3 plans name the sealed folder outside the repo and run only from the
    # B3 lead tree. b3.yaml and b3-g.yaml are pinned, so they stay as run.
    plans = (root / "eval/plans").glob("*.yaml")
    for path in sorted(p for p in plans if not p.name.startswith("b3")):
        plan = load_plan(path)
        paths = [plan.harness, plan.manifest, plan.holdout_dir]
        paths += [*plan.questions, *plan.holdout_questions]
        assert not [p for p in paths if p.is_absolute()], path.name


B2_SCORED = Path("docs/b2/questions/scored.yaml")


def test_the_haiku_plan_reruns_c12_from_the_b2_questions(root: Path) -> None:
    [c12] = load_plan(root / "eval/plans/c12.yaml").phases
    plan = load_plan(root / "eval/plans/haiku.yaml")
    [haiku] = plan.phases
    assert plan.harness == Path("eval/config/haiku/harness.yaml")
    assert plan.manifest == Path("runs-local/haiku/haiku-manifest.json")
    assert (plan.questions, plan.holdout_dir) == ([], B2_SCORED.parent)
    assert plan.holdout_questions == [B2_SCORED]
    assert (haiku.name, haiku.cap_usd) == ("haiku", 1.66)
    same = ("sections", "questions", "arms", "seed", "workers")
    assert [getattr(haiku, f) for f in same] == [getattr(c12, f) for f in same]


def test_the_haiku_questions_are_in_the_local_b2_keys(root: Path) -> None:
    # The B2 keys are git-ignored, so this runs only where they are on disk.
    if not (root / B2_SCORED).is_file():
        pytest.skip(f"{B2_SCORED} is git-ignored and not on this machine")
    [haiku] = load_plan(root / "eval/plans/haiku.yaml").phases
    scored = load_questions(root / B2_SCORED, holdout=True)
    assert set(haiku.questions) <= {q.id for q in scored.questions}


@pytest.mark.parametrize("edit", [{}, {"harness": "h.yaml"}])
def test_plan_harness(tmp_path: Path, edit: dict[str, str]) -> None:
    want = Path(edit.get("harness", DEFAULT_CONFIG / "harness.yaml"))
    assert _plan(tmp_path, lambda p: p.update(edit)).harness == want


def test_section_order_is_seeded(root: Path, tmp_path: Path) -> None:
    phase = _plan(tmp_path).phases[0]
    runs = planned_runs(phase, _questions(root))
    assert runs == planned_runs(phase, _questions(root))
    orders = []
    arm_orders = set()
    for replicate, section in enumerate((runs[:24], runs[24:]), start=1):
        assert {r.replicate for r in section} == {replicate}
        blocks = [section[i : i + 3] for i in range(0, 24, 3)]
        for block in blocks:
            assert len({r.question.id for r in block}) == 1
            assert {r.arm for r in block} == set(B2_ARMS)
            arm_orders.add(tuple(r.arm for r in block))
        orders.append([block[0].question.id for block in blocks])
    assert orders[0] != orders[1]
    assert IDS not in orders
    assert len(arm_orders) > 1
    renamed = planned_runs(phase.model_copy(update={"name": "P1"}), _questions(root))
    assert [r.question.id for r in renamed] != [r.question.id for r in runs]


def test_every_planned_run_has_its_own_fixed_id(root: Path, tmp_path: Path) -> None:
    questions = _questions(root)
    runs = [r for p in _plan(tmp_path).phases for r in planned_runs(p, questions)]
    assert len(runs) == 2 * 8 * 3 + 4 * 2
    assert len({r.run_id for r in runs}) == len(runs)
    for r in runs:
        assert r.run_id == f"{r.batch}_{r.arm.value}_{r.question.id}_r{r.replicate}"


def test_resume_runs_only_unfinished_runs(root: Path, tmp_path: Path) -> None:
    planned = planned_runs(_plan(tmp_path).phases[0], _questions(root))
    runs_path = tmp_path / "runs.jsonl"
    for index, infra in ((0, None), (2, "InfraError: down"), (5, None)):
        append_run(runs_path, _record(planned[index].run_id, infra=infra))
    pending = pending_runs(planned, finished_ids(runs_path))
    assert pending == [s for i, s in enumerate(planned) if i not in (0, 5)]


def _costs(*costs: float) -> list[RunRecord]:
    return [replace(_record(f"r{i}"), cost_usd=c) for i, c in enumerate(costs)]


@pytest.mark.parametrize(
    ("costs", "billed", "stops"),
    [
        ((), 1.0, False),
        ((10.0, 14.99), 1.0, False),
        ((10.0, 15.0), 1.0, True),
        ((20.0, 9.5), 1.0, True),
        ((10.0, 5.2), 1.0, False),
        ((10.0, 5.2), 1.651, True),
        ((9.0,), 1.651, False),
    ],
)
def test_cap_stop(
    tmp_path: Path, costs: tuple[float, ...], billed: float, stops: bool
) -> None:
    """The cap counts the billed spend: the list price cost times the multiplier."""
    reason = cap_stop(_plan(tmp_path).phases[0], _costs(*costs), 1, billed)
    assert (reason is not None) is stops
    if reason is not None:
        assert "P0" in reason and "$25.00" in reason and "\n" not in reason


def _attempts(*runs: str) -> list[RunRecord]:
    """One run per string and one record per letter: o for a finished attempt, f for
    an infra attempt, O and F in section 2. "0:fff" is run 0 again, as a rerun."""
    return [
        replace(_record(f"run{name or n}", infra=infra), replicate=1 + c.isupper())
        for n, run in enumerate(runs)
        for name, _, letters in [run.rpartition(":")]
        for c in letters
        for infra in ["InfraError: down" if c in "fF" else None]
    ]


@pytest.mark.parametrize(
    ("planned", "runs", "reason"),
    [
        (120, ["fo"] * 11, None),
        (120, ["fo"] * 12, "12 infra attempts reached the limit of 12"),
        (24, ["fo", "o", "fo"], "2 infra attempts reached the limit of 2"),
        (5, ["fo", "fo"], "limit of 2"),
        (120, ["fff", "fff", "o", "fff"], None),
        (120, ["fff", "fff", "fff"], "3 runs in a row"),
        (240, ["fff"] * 4, "3 runs in a row"),
        (120, ["FFF"] * 4 + ["fff", "fff"], None),
        (120, ["fff", "fo", "fff", "fff"], None),
        (120, ["fff", "fff", "0:fff"], None),
        (240, ["fff", "fff", "0:fff", "fff"], "3 runs in a row"),
    ],
)
def test_infra_stop(planned: int, runs: list[str], reason: str | None) -> None:
    """Section 1's earlier attempts count, so a rerun stops at the same check."""
    got = infra_stop(planned, _attempts(*runs), attempts_per_run=3, replicate=1)
    assert (got is None) is (reason is None)
    if reason is not None:
        assert got is not None and reason in got and "\n" not in got
