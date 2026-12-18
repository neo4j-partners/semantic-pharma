"""The plan file, the run order, resume and the phase stops.

A plan names its phases. Each phase lists its sections, its question ids, its arms,
its seed, its workers and its cap per section in dollars. Pydantic validates the file.
workers is 1 to 3, the questions a phase runs at once. A higher count needs a new
ruling, so the maximum is fixed here. pharma_eval.agent.runner says how they run.
A plan may name its harness file, which defaults to eval/config/harness.yaml.

Each section shuffles its questions with a generator seeded by the phase name, the
phase seed and the section name. Each question's arm runs go back to back, in an
arm order drawn from the same generator. A run's id is fixed by its phase, its
section's place in the phase, its arm and its question, so a rerun skips the ids
that already have a finished record.

cap_stop and infra_stop read one section's run records. Each gives the reason to
stop as one line, or None. A record with infra_error set is an F1 attempt, as the
runner writes it under the rule in pharma_eval.agent.infra. infra_stop reads the
records in the order they were written, which is finish order. A record whose
infra_error starts with LOAD_STOP counts toward none of its limits, nor toward a
run's exhaustion: one load event above 1 worker writes up to 3 of them.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import pydantic
import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from pharma_eval.agent.manifest import first_error
from pharma_eval.questions import Question
from pharma_eval.records import Arm, RunRecord, read_runs
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG

INFRA_MIN = 2
INFRA_SHARE = 10  # the infra limit is a tenth of the planned runs, rounded down
F1_IN_A_ROW = 3
RESERVE_USD = 50  # the most a resume of one section spends, on top of its cap
MAX_WORKERS = 3
LOAD_STOP = "load stop: "


def _unique[T](values: list[T]) -> list[T]:
    if repeated := sorted({str(v) for v in values if values.count(v) > 1}):
        raise ValueError(f"{repeated} appear more than once")
    return values


def _unique_names(phases: list[Phase]) -> list[Phase]:
    _unique([p.name for p in phases])
    return phases


class Phase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    sections: Annotated[list[str], Field(min_length=1), AfterValidator(_unique)]
    questions: Annotated[list[str], Field(min_length=1), AfterValidator(_unique)]
    arms: Annotated[list[Arm], Field(min_length=1), AfterValidator(_unique)]
    seed: int
    workers: int = Field(ge=1, le=MAX_WORKERS)
    cap_usd: float = Field(gt=0)
    """The cap in dollars per section: each section of the phase gets this cap."""


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    harness: Path = DEFAULT_CONFIG / "harness.yaml"
    manifest: Path
    questions: list[Path]
    holdout_dir: Path
    holdout_questions: list[Path]
    phases: Annotated[list[Phase], Field(min_length=1), AfterValidator(_unique_names)]

    @pydantic.model_validator(mode="after")
    def _holdout_files_in_the_folder(self) -> Plan:
        folder, paths = self.holdout_dir.resolve(), self.holdout_questions
        if not (paths or self.questions):
            raise ValueError("questions and holdout_questions are both empty")
        if out := [p for p in paths if folder not in p.resolve().parents]:
            raise ValueError(f"holdout_questions {out} are outside holdout_dir")
        return self


def load_plan(path: Path) -> Plan:
    """The plan in path. A bad plan raises a ConfigError that names the field."""
    try:
        return Plan.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read plan {path}: {exc}") from exc
    except ValidationError as exc:
        raise ConfigError(f"plan {path} {first_error(exc)}") from exc


@dataclass(frozen=True)
class RunSpec:
    batch: str
    arm: Arm
    question: Question
    replicate: int

    @property
    def run_id(self) -> str:
        return f"{self.batch}_{self.arm.value}_{self.question.id}_r{self.replicate}"


def planned_runs(phase: Phase, questions: Sequence[Question]) -> list[RunSpec]:
    """Every run of the phase in run order. replicate is the section's place."""
    by_id = {q.id: q for q in questions}
    runs = []
    for replicate, section in enumerate(phase.sections, start=1):
        rng = random.Random(f"{phase.name}:{phase.seed}:{section}")  # noqa: S311
        order = list(phase.questions)
        rng.shuffle(order)
        for qid in order:
            arms = list(phase.arms)
            rng.shuffle(arms)
            runs += [RunSpec(phase.name, arm, by_id[qid], replicate) for arm in arms]
    return runs


def finished_ids(runs_path: Path) -> set[str]:
    """The run ids with a record that did not end in an infra error."""
    runs = read_runs(runs_path) if runs_path.exists() else []
    return {r.run_id for r in runs if r.infra_error is None}


def pending_runs(planned: Iterable[RunSpec], finished: set[str]) -> list[RunSpec]:
    """The planned runs with no finished record, in plan order."""
    return [spec for spec in planned if spec.run_id not in finished]


def is_load_stop(record: RunRecord) -> bool:
    """True for an attempt a load stop ended, above 1 worker."""
    return (record.infra_error or "").startswith(LOAD_STOP)


def cap_stop(
    phase: Phase,
    records: Iterable[RunRecord],
    replicate: int,
    billed_multiplier: float,
) -> str | None:
    """Why section replicate stops: its records' spend reached the per section cap.
    The spend is the records' list price cost times the billed multiplier."""
    listed = sum(r.cost_usd for r in records if r.replicate == replicate)
    spent = round(listed * billed_multiplier, 4)
    why = f"spent ${spent:.2f}, which reaches its ${phase.cap_usd:.2f} cap"
    return None if spent < phase.cap_usd else f"cap stop: phase {phase.name} {why}"


def infra_stop(
    planned: int, records: Iterable[RunRecord], attempts_per_run: int, replicate: int
) -> str | None:
    """Why section replicate, of planned runs, stops on its infra attempts in order."""
    records = [r for r in records if r.replicate == replicate and not is_load_stop(r)]
    limit = max(INFRA_MIN, planned // INFRA_SHARE)
    if (failed := sum(1 for r in records if r.infra_error)) >= limit:
        cap = f"the limit of {limit} for {planned} planned runs"
        return f"infra stop: {failed} infra attempts reached {cap}"
    attempts, in_a_row = Counter[str](), 0
    for r in records:
        attempts[r.run_id] += 1
        if r.infra_error is None:
            in_a_row = 0
        elif attempts[r.run_id] == attempts_per_run:
            in_a_row += 1
            if in_a_row >= F1_IN_A_ROW:
                each = f"an infra error after {attempts_per_run} attempts each"
                return f"infra stop: {in_a_row} runs in a row ended with {each}"
    return None
