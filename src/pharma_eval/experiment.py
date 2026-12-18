"""Frozen inputs for a single benchmark phase and its trusted evaluation dataset."""

import hashlib
import json
import random
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from mlflow.genai import datasets
from mlflow.genai.datasets.evaluation_dataset import EvaluationDataset
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationInfo,
    model_validator,
)

from pharma_eval.questions import load_questions
from pharma_eval.tool_context import Arm as Arm
from pharma_eval.tool_context import validate_arm
from pharma_settings.roles import Role

type Name = Annotated[str, Field(min_length=1, pattern=r"\S")]
type Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
type SupportPolicy = Literal["quote-v1", "value-v2"]


class _Frozen(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        strict=True,
        extra="forbid",
        allow_inf_nan=False,
        hide_input_in_errors=True,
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


class PilotProtocol(_Frozen):
    """Public Q1 uses a separate, single-call blind extraction contract."""

    agent_revision: Name
    extractor_revision: Name
    schema_digest: Digest
    schema_version: Literal["v2"] = "v2"
    strategy: Literal["tool"] = "tool"
    single_pass: Literal[True] = True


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
    support_policy: SupportPolicy = "value-v2"
    pilot: PilotProtocol | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def supported(self, info: ValidationInfo) -> Self:
        # Serialized manifests predating versioned support retain their digest.
        if info.mode == "json" and "support_policy" not in self.model_fields_set:
            object.__setattr__(self, "support_policy", "quote-v1")
        if self.pilot and (
            self.phase.questions != ("Q1",)
            or self.phase.arms != ("W",)
            or self.phase.workers != 1
            or len(self.phase.sections) != 1
            or self.support_policy != "value-v2"
        ):
            raise ValueError("Public pilot requires one serial W Q1 with value support")
        for arm in self.phase.arms:
            validate_arm(arm, self.platform)
        return self

    @property
    def digest(self) -> str:
        legacy = self.support_policy == "quote-v1"
        frozen = self.model_dump_json(exclude={"support_policy"} if legacy else None)
        return hashlib.sha256(frozen.encode()).hexdigest()

    def verify(self, frozen_digest: str) -> None:
        if self.digest != frozen_digest:
            raise ValueError("changed experiment manifest")


class PublicQuestion(_Frozen):
    """The only question fields available to execution."""

    question_id: Name
    question: Name
    role: Role
    purposes: tuple[Name, ...] = ()
    split: Literal["practice", "evaluation"]


Kind = Literal["number", "value", "boolean", "set", "ranked_list"]
Value = bool | int | float | str | list[str | int | float]
KeyValue = Value | date | list[str | int | float | date]


class Item(_Frozen):
    """An extractor item has a position, no key or fact name."""

    prompt: Name
    type: Kind


class Abs(_Frozen):
    abs: float = Field(ge=0)


class Rel(_Frozen):
    rel: float = Field(ge=0)


class Fact(_Frozen):
    """Trusted grading data. Never pass this model to an extractor."""

    name: Name
    prompt: Name
    type: Kind
    key: KeyValue
    also: KeyValue | None = None
    weight: Literal["main", "supporting"] = "main"
    key_source: Literal["sql", "spec", "policy"] = "sql"
    tolerance: Literal["exact"] | Abs | Rel = "exact"
    unit: Literal["fraction", "percent"] | None = None
    sql: Name | None = None
    policy_cite: Name | None = None
    evidence_label: Name | None = Field(default=None, exclude_if=lambda v: v is None)
    evidence_unit: Name | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def typed_keys(self) -> Self:
        for value in (self.key, self.also):
            if value is None:
                continue
            if isinstance(value, bool) != (self.type == "boolean"):
                raise ValueError("Boolean key does not match the fact type")
            if isinstance(value, list) != (self.type in {"set", "ranked_list"}):
                raise ValueError("List key does not match the fact type")
            if (self.type == "number" or self.tolerance != "exact" or self.unit) and (
                isinstance(value, bool) or not isinstance(value, (float, int))
            ):
                raise ValueError("Expected a numeric key")
        return self


class BenchmarkCase(_Frozen):
    public: PublicQuestion
    facts: tuple[Fact, ...]
    key_dataset_hash: Digest
    forbidden_tables: tuple[Name, ...] = ()

    @model_validator(mode="after")
    def distinct_facts(self) -> Self:
        if len({f.name for f in self.facts}) != len(self.facts) or not any(
            f.weight == "main" for f in self.facts
        ):
            raise ValueError("Expected distinct names and a main fact")
        return self

    @property
    def question_id(self) -> str:
        return self.public.question_id

    @property
    def items(self) -> tuple[Item, ...]:
        return tuple(Item(prompt=f.prompt, type=f.type) for f in self.facts)

    @property
    def expectations(self) -> dict[str, object]:
        return {"facts": [f.model_dump(mode="json") for f in self.facts]}


_Q1_LABELS = {
    "share_commercial": "Commercial share",
    "share_cash_discount": "Cash / Discount share",
    "share_medicaid_ffs": "Medicaid FFS share",
    "share_health_exchange": "Health Exchange share",
    "share_managed_medicaid": "Managed Medicaid share",
    "share_medicare_part_d": "Medicare Part D share",
    "trend_commercial": "Commercial trend",
    "trend_medicare_part_d": "Medicare Part D trend",
}


def public_pilot_case(case: BenchmarkCase) -> BenchmarkCase:
    """Pin Q1 evidence rules separately from the historical keys and blind items."""
    if (
        case.question_id != "Q1"
        or case.public.split != "evaluation"
        or case.public.role != Role.MARKET_ACCESS
        or tuple(f.name for f in case.facts) != tuple(_Q1_LABELS)
        or any(f.type != "value" for f in case.facts)
    ):
        raise ValueError("Expected the eight public Q1 inputs in order")
    facts = tuple(
        Fact.model_validate(
            fact.model_dump()
            | {
                "evidence_label": _Q1_LABELS[fact.name],
                "unit": "fraction" if fact.name.startswith("share_") else None,
            }
        )
        for fact in case.facts
    )
    return case.model_copy(update={"facts": facts})


class _AnswerFile(_Frozen):
    answer_schema: list[Fact]
    forbidden_tables: list[Name]


class _PublicIndex(BaseModel, strict=True, hide_input_in_errors=True):
    as_of: Name
    manifest_hash: Digest
    answers: dict[Name, object]


def load_public_cases(
    questions: Path, schemas: Path, golden: Path
) -> tuple[BenchmarkCase, ...]:
    """Pair the public C2 file with its named fact schemas and dataset pin."""
    public = load_questions(questions, holdout=False)
    keys = _PublicIndex.model_validate_json(golden.read_bytes())
    if keys.as_of != public.as_of or set(keys.answers) != {
        q.id for q in public.questions
    }:
        raise ValueError("Public questions differ from the answer key index")
    cases: list[BenchmarkCase] = []
    for q in public.questions:
        if not re.fullmatch(r"Q[0-9]+", q.id):
            raise ValueError("Expected a public question ID")
        raw = yaml.safe_load((schemas / f"{q.id}.yaml").read_text(encoding="utf-8"))
        schema = _AnswerFile.model_validate(raw)
        cases.append(
            BenchmarkCase(
                public=PublicQuestion(
                    question_id=q.id,
                    question=q.question,
                    role=q.role,
                    purposes=q.purpose,
                    split="evaluation",
                ),
                facts=tuple(schema.answer_schema),
                forbidden_tables=tuple(schema.forbidden_tables),
                key_dataset_hash=keys.manifest_hash,
            )
        )
    return tuple(cases)


class NumericCase(_Frozen):
    question_id: Name
    question: Name
    role: Name
    split: Literal["practice", "evaluation", "holdout"]
    expected: int | float
    key_dataset_hash: Digest


def revision(cases: tuple[NumericCase | BenchmarkCase, ...]) -> str:
    """Freeze ordered questions, roles, splits and keys independently of the plan."""
    data = TypeAdapter(tuple[NumericCase | BenchmarkCase, ...]).dump_json(cases)
    return hashlib.sha256(data).hexdigest()


def _records(
    manifest: Manifest, cases: tuple[NumericCase | BenchmarkCase, ...]
) -> list[dict[str, object]]:
    if any(c.key_dataset_hash != manifest.dataset_hash for c in cases):
        raise ValueError("answer key dataset mismatch")
    if revision(cases) != manifest.revision:
        raise ValueError("evaluation revision mismatch")
    if tuple(c.question_id for c in cases) != manifest.phase.questions:
        raise ValueError("questions differ from plan")
    # The numeric smoke test predates public inputs with question IDs.
    numeric = [c.question for c in cases if isinstance(c, NumericCase)]
    if numeric and len(numeric) != len(cases):
        raise ValueError("Mixed evaluation schemas")
    if len(set(numeric)) != len(numeric):
        raise ValueError("duplicate question text")
    return [
        {
            "inputs": c.public.model_dump(mode="json"),
            "expectations": c.expectations,
            "tags": {"question_id": c.question_id},
        }
        if isinstance(c, BenchmarkCase)
        else {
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
    experiment_id: str,
    manifest: Manifest,
    cases: tuple[NumericCase | BenchmarkCase, ...],
) -> EvaluationDataset:
    """One row per question, reused across arms and replicates in a trusted store."""
    records = _records(manifest, cases)
    dataset: EvaluationDataset = datasets.create_dataset(
        name=f"benchmark-{manifest.digest}",
        experiment_id=experiment_id,
        tags=_tags(manifest),
    )
    dataset.merge_records(records)
    return dataset


def verify_dataset[T: NumericCase | BenchmarkCase](
    dataset: EvaluationDataset, manifest: Manifest, cases: tuple[T, ...]
) -> dict[str, T]:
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
    return {case.question_id: case for case in cases}
