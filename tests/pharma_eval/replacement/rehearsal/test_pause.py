"""Durable serial pause boundaries and transport-safe section identities."""

import re
from pathlib import Path

import pytest
from tests.pharma_eval.replacement.sections.test_section import (
    RULES,
    plan,
    result,
    saved,
)

from pharma_eval.benchmark import Dispatch, Receipt, SectionRules, run_section


def test_pause_after_recovered_case(tmp_path: Path) -> None:
    manifest = plan(2, ("W", "K"))
    schedule = [s.run_id for s in manifest.phase.schedule()]
    db = tmp_path / "section.db"
    calls: list[Dispatch] = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job)
        return result(job, "infra_error" if len(calls) == 1 else "answered")

    first = run_section(db, manifest, "d1", RULES, execute, workers=1, stop_after=1)
    assert first.stop == "paused" and first == saved(db)
    assert not first.active and [c.run_id for c in first.finished] == [schedule[0]] * 2
    assert first.pending() == schedule[1:]
    complete = run_section(db, manifest, "d1", RULES, execute, workers=1, resume=True)
    assert complete.stop is None and not complete.pending()
    assert [job.scenario.run_id for job in calls] == [schedule[0], *schedule]
    ids = [job.attempt_id for job in calls]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", key) for key in ids)
    calls.clear()
    run_section(tmp_path / "second.db", manifest, "d1", RULES, execute, workers=1)
    assert [job.attempt_id for job in calls] == ids


def test_pause_keeps_cap_and_requires_resume(tmp_path: Path) -> None:
    manifest = plan(3)
    db = tmp_path / "section.db"
    rules = SectionRules(cap_micros=50_000, infra_retries=1)
    calls: list[str] = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job.attempt_id)
        return result(job, cost=25_000)

    paused = run_section(db, manifest, "d1", rules, execute, workers=1, stop_after=1)
    assert run_section(db, manifest, "d1", rules, execute, workers=1) == paused
    assert len(calls) == 1
    with pytest.raises(ValueError, match="already reached"):
        run_section(
            db, manifest, "d1", rules, execute, workers=1, resume=True, stop_after=1
        )
    resumed = run_section(db, manifest, "d1", rules, execute, workers=1, resume=True)
    assert len(calls) == 2
    assert resumed.stop == "cap" and resumed.billed_micros == 50_000
    assert len(resumed.pending()) == 1


@pytest.mark.parametrize(("workers", "limit"), [(2, 1), (1, 0), (1, -1), (1, True)])
def test_invalid_pause_rejected(tmp_path: Path, workers: int, limit: int) -> None:
    db = tmp_path / "section.db"
    with pytest.raises(ValueError, match="pause"):
        run_section(db, plan(2), "d1", RULES, result, workers=workers, stop_after=limit)
    assert not db.exists()
