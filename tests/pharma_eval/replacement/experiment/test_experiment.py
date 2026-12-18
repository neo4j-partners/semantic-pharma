import hashlib
from pathlib import Path

import mlflow
import pytest
from mlflow.genai.datasets import get_dataset
from pydantic import ValidationError

from pharma_eval.evaluation.scorers import numeric_strict
from pharma_eval.experiment import (
    Manifest,
    NumericCase,
    Phase,
    create_dataset,
    load_public_cases,
    public_pilot_case,
    revision,
    verify_dataset,
)
from pharma_settings import REPO_DIR

PHASE = Phase(
    name="P0",
    sections=("a", "b"),
    questions=tuple(f"Q{i}" for i in range(1, 9)),
    arms=("W", "D", "N"),
    seed=7,
)
CASES = (
    NumericCase(
        question_id="sample",
        question="How many units are in the example batch?",
        role="market_access",
        split="practice",
        expected=42,
        key_dataset_hash="a" * 64,
    ),
)
PIN = "a" * 64
MANIFEST = Manifest(
    phase=Phase(
        name="synthetic", sections=("a",), questions=("sample",), arms=("W",), seed=7
    ),
    platform="databricks",
    commit="b" * 40,
    lock=PIN,
    plan=PIN,
    dataset_hash=PIN,
    revision=revision(CASES),
    prompts=PIN,
    tools=PIN,
    model=PIN,
    extractor=PIN,
    layer=PIN,
    graph=PIN,
    analysis=PIN,
)


def test_schedule() -> None:
    blocks = (
        "3NDW 2NWD 6NWD 1NWD 8DWN 5NDW 7WND 4NDW",
        "2DWN 6DWN 4NWD 7DNW 3WDN 5NWD 8NWD 1WDN",
    )
    assert [s.run_id for s in PHASE.schedule()] == [
        f"P0_{arm}_Q{block[0]}_r{rep}"
        for rep, section in enumerate(blocks, 1)
        for block in section.split()
        for arm in block[1:]
    ]
    assert PHASE.schedule() == PHASE.schedule()


def test_freeze() -> None:
    frozen = Manifest.model_validate_json(MANIFEST.model_dump_json())
    assert frozen.digest == MANIFEST.digest != PIN
    with pytest.raises(ValidationError):
        frozen.phase.seed = 9
    for field in ("model", "layer", "dataset_hash"):
        changed = Manifest.model_validate(frozen.model_dump() | {field: "c" * 64})
        assert changed.digest != frozen.digest
        with pytest.raises(ValueError, match="manifest"):
            changed.verify(frozen.digest)
    with pytest.raises(ValidationError):
        Manifest.model_validate(
            frozen.model_dump() | {"phase": PHASE, "platform": "snowflake"}
        )
    with pytest.raises(ValidationError):
        Phase.model_validate(PHASE.model_dump() | {"arms": ("W", "W")})


def test_dataset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    eid = mlflow.create_experiment(
        "numeric", artifact_location=(tmp_path / "artifacts").as_uri()
    )
    with pytest.raises(ValueError, match="revision"):
        create_dataset(eid, MANIFEST, (CASES[0].model_copy(update={"expected": 41}),))
    with pytest.raises(ValueError, match="answer key"):
        create_dataset(
            eid, MANIFEST, (CASES[0].model_copy(update={"key_dataset_hash": "c" * 64}),)
        )
    ds = create_dataset(eid, MANIFEST, CASES)
    saved = get_dataset(dataset_id=ds.dataset_id)
    verify_dataset(saved, MANIFEST, CASES)
    (record,) = saved.to_df().itertuples()
    assert record.inputs == {"question": CASES[0].question}
    assert record.expectations == {"value": 42}
    assert record.tags["question_id"] == "sample"
    assert saved.tags is not None
    assert saved.tags["manifest"] == MANIFEST.digest
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", eid)
    result = mlflow.genai.evaluate(
        data=[
            {
                "inputs": record.inputs,
                "outputs": {"value": 42, "policy_break": False},
                "expectations": record.expectations,
            }
        ],
        scorers=[numeric_strict],
    )
    assert result.metrics["numeric_strict/mean"] == 1
    saved.merge_records(
        [{"inputs": record.inputs, "expectations": {"value": 41}, "tags": record.tags}]
    )
    with pytest.raises(ValueError, match="stored"):
        verify_dataset(get_dataset(dataset_id=ds.dataset_id), MANIFEST, CASES)


@pytest.mark.parametrize(
    ("value", "policy_break", "score"),
    [(42, False, 1), (41, False, 0), (42, True, 0), (None, False, 0)],
)
def test_score(value: int | None, policy_break: bool, score: int) -> None:
    assert (
        numeric_strict(
            outputs={"value": value, "policy_break": policy_break},
            expectations={"value": 42},
        )
        == score
    )


@pytest.mark.parametrize(
    "outputs",
    [
        {"value": "42", "policy_break": False},
        {"value": 42},
        {"value": 42, "policy_break": None},
        {"value": True, "policy_break": False},
    ],
)
def test_invalid(outputs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        numeric_strict(outputs=outputs, expectations={"value": 42})


def test_value_support_is_default_and_legacy_manifest_digest_is_stable() -> None:
    assert MANIFEST.support_policy == "value-v2"
    legacy = MANIFEST.model_dump_json(exclude={"support_policy"})
    historical = Manifest.model_validate_json(legacy)
    assert historical.support_policy == "quote-v1"
    assert historical.digest == hashlib.sha256(legacy.encode()).hexdigest()
    assert historical.digest != MANIFEST.digest


def test_public_pilot_freezes_labels_without_changing_extractor_items() -> None:
    root = REPO_DIR / "eval"
    cases = load_public_cases(
        root / "questions/questions.yaml",
        root / "b1_schemas",
        root / "golden/golden_answers.json",
    )
    question = next(c for c in cases if c.question_id == "Q1")
    new = public_pilot_case(question)
    assert new.items == question.items and new.public == question.public
    assert revision((new,)) != revision((question,))
    assert new.facts[0].evidence_label == "Commercial share"
    assert new.facts[0].unit == "fraction"
    assert new.facts[-1].evidence_label == "Medicare Part D trend"
    with pytest.raises(ValueError, match="Q1"):
        public_pilot_case(next(c for c in cases if c.question_id != "Q1"))
