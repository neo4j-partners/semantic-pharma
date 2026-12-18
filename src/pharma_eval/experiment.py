"""Frozen inputs for a single benchmark phase and its trusted evaluation dataset."""

import hashlib
import json
import random
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from mlflow.genai import datasets
from mlflow.genai.datasets.evaluation_dataset import EvaluationDataset
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

type Arm = Literal["W", "K", "D", "N", "G", "S"]
type Name = Annotated[str, Field(min_length=1, pattern=r"\S")]
type Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class _Frozen(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", allow_inf_nan=False
    )


@dataclass(frozen=True)
class Scenario:
    phase: str
    section: str
    question_id: str
    arm: Arm
    replicate: int

    @property
    def run_id(self) -> str:
        return f"{self.phase}_{self.arm}_{self.question_id}_r{self.replicate}"


class Phase(_Frozen):
    name: Name
    sections: tuple[Name, ...]
    questions: tuple[Name, ...]
    arms: tuple[Arm, ...]
    seed: int
    workers: int = Field(default=1, ge=1, le=3)

    @model_validator(mode="after")
    def unique(self) -> Self:
        for items in (self.sections, self.questions, self.arms):
            if not items or len(items) != len(set(items)):
                raise ValueError(
                    "sections, questions and arms must be nonempty and unique"
                )
        return self

    def schedule(self) -> tuple[Scenario, ...]:
        runs: list[Scenario] = []
        for replicate, section in enumerate(self.sections, 1):
            rng = random.Random(f"{self.name}:{self.seed}:{section}")  # noqa: S311
            questions = list(self.questions)
            rng.shuffle(questions)
            for question in questions:
                arms = list(self.arms)
                rng.shuffle(arms)
                runs.extend(
                    Scenario(self.name, section, question, arm, replicate)
                    for arm in arms
                )
        return tuple(runs)


class Manifest(_Frozen):
    """SHA-256 pins of resolved inputs. The plan includes limits and stop rules."""

    phase: Phase
    platform: Literal["databricks", "snowflake"]
    commit: Annotated[str, Field(pattern="^[0-9a-f]{40}$")]
    lock: Digest
    plan: Digest
    dataset_hash: Digest
    revision: Digest
    prompts: Digest
    tools: Digest
    model: Digest
    extractor: Digest
    layer: Digest
    graph: Digest
    analysis: Digest

    @model_validator(mode="after")
    def supported(self) -> Self:
        unsupported = {"S"} if self.platform == "databricks" else {"N", "D", "G"}
        if unsupported.intersection(self.phase.arms):
            raise ValueError(f"unsupported arm for {self.platform}")
        return self

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def verify(self, frozen_digest: str) -> None:
        if self.digest != frozen_digest:
            raise ValueError("changed experiment manifest")


class NumericCase(_Frozen):
    question_id: Name
    question: Name
    role: Name
    split: Literal["practice", "evaluation", "holdout"]
    expected: int | float
    key_dataset_hash: Digest


def revision(cases: tuple[NumericCase, ...]) -> str:
    """Freeze ordered questions, roles, splits and keys independently of the plan."""
    data = TypeAdapter(tuple[NumericCase, ...]).dump_json(cases)
    return hashlib.sha256(data).hexdigest()


def _records(
    manifest: Manifest, cases: tuple[NumericCase, ...]
) -> list[dict[str, object]]:
    if any(c.key_dataset_hash != manifest.dataset_hash for c in cases):
        raise ValueError("answer key dataset mismatch")
    if revision(cases) != manifest.revision:
        raise ValueError("evaluation revision mismatch")
    if tuple(c.question_id for c in cases) != manifest.phase.questions:
        raise ValueError("questions differ from plan")
    # MLflow merges records with identical inputs.
    if len({c.question for c in cases}) != len(cases):
        raise ValueError("duplicate question text")
    return [
        {
            "inputs": {"question": c.question},
            "expectations": {"value": c.expected},
            "tags": {
                "question_id": c.question_id,
                "role": c.role,
                "split": c.split,
            },
        }
        for c in cases
    ]


def _tags(manifest: Manifest) -> dict[str, str]:
    return {
        "manifest": manifest.digest,
        "revision": manifest.revision,
        "dataset_hash": manifest.dataset_hash,
    }


def create_dataset(
    experiment_id: str, manifest: Manifest, cases: tuple[NumericCase, ...]
) -> EvaluationDataset:
    """One row per question, reused across arms and replicates in a trusted store."""
    records = _records(manifest, cases)
    dataset: EvaluationDataset = datasets.create_dataset(
        name=f"numeric-{manifest.digest}",
        experiment_id=experiment_id,
        tags=_tags(manifest),
    )
    dataset.merge_records(records)
    return dataset


def verify_dataset(
    dataset: EvaluationDataset, manifest: Manifest, cases: tuple[NumericCase, ...]
) -> None:
    """Check a freshly loaded dataset before replay, ignoring row order."""
    expected = _records(manifest, cases)
    if not dataset.tags or any(
        dataset.tags.get(k) != v for k, v in _tags(manifest).items()
    ):
        raise ValueError("stored dataset manifest mismatch")
    columns = ["inputs", "expectations", "tags"]
    rows = dataset.to_df()[columns].to_dict(orient="records")
    for row in rows:
        row["tags"] = {
            k: v for k, v in (row["tags"] or {}).items() if k != "mlflow.user"
        }
    # Compare JSON types as well as values (True == 1 in Python).
    if sorted(json.dumps(row, sort_keys=True) for row in rows) != sorted(
        json.dumps(row, sort_keys=True) for row in expected
    ):
        raise ValueError("stored evaluation records differ from frozen inputs")
