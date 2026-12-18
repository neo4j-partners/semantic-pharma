"""Exercise public inputs, neutral extraction and trusted MLflow records."""

import json
from pathlib import Path

import httpx
import mlflow
import pytest
from langchain_openai import ChatOpenAI
from mlflow.genai.datasets import get_dataset
from pydantic import SecretStr, ValidationError

from pharma_eval.evaluation.extract import EXTRACTOR_SYSTEM, extract
from pharma_eval.evaluation.scorers import accuracy
from pharma_eval.experiment import (
    Abs,
    BenchmarkCase,
    Fact,
    Item,
    Manifest,
    Phase,
    PublicQuestion,
    create_dataset,
    load_public_cases,
    revision,
    verify_dataset,
)
from pharma_settings import REPO_DIR
from pharma_settings.roles import Role

PIN = "a" * 64
PUBLIC = PublicQuestion(
    question_id="Q1",
    question="How many units, in which order?",
    role=Role.FIELD_SALES,
    purposes=("analysis",),
    split="practice",
)
FACT = Fact(
    name="secret_total",
    prompt="Which total was reported?",
    type="number",
    key=42,
    tolerance=Abs(abs=0.01),
)
CASE = BenchmarkCase(
    public=PUBLIC,
    facts=(
        FACT,
        Fact(
            name="private_order",
            prompt="In which order?",
            type="ranked_list",
            key=list[str | int | float](["blue", "red"]),
        ),
    ),
    key_dataset_hash=PIN,
    forbidden_tables=("private.table",),
)


def test_data_boundaries_and_pins() -> None:
    assert CASE.items == (
        Item(type="number", prompt="Which total was reported?"),
        Item(type="ranked_list", prompt="In which order?"),
    )
    assert not isinstance(FACT, Item)
    assert set(CASE.public.model_dump()) == {
        "question_id",
        "question",
        "role",
        "purposes",
        "split",
    }
    for key in ("secret_total", "private_order", "42", "blue", "private.table"):
        assert key not in CASE.public.model_dump_json() + str(CASE.items)
    digest = revision((CASE,))
    for update in (
        {"purposes": ()},
        {"role": Role.COMP_ANALYST},
        {"split": "evaluation"},
    ):
        changed = CASE.model_copy(update={"public": PUBLIC.model_copy(update=update)})
        assert revision((changed,)) != digest
    for change in (
        {"prompt": "Which value?"},
        {"key": 41},
        {"tolerance": Abs(abs=1.0)},
    ):
        facts = (FACT.model_copy(update=change), CASE.facts[1])
        assert revision((CASE.model_copy(update={"facts": facts}),)) != digest
    with pytest.raises(ValidationError):
        BenchmarkCase(public=PUBLIC, facts=(FACT, FACT), key_dataset_hash=PIN)
    with pytest.raises(ValidationError):
        Fact(name="n", type="number", key=True, prompt="What number?")
    with pytest.raises(ValidationError):
        PublicQuestion.model_validate(PUBLIC.model_dump() | {"check": "answer"})


def test_public_question_files(tmp_path: Path) -> None:
    root = REPO_DIR / "eval"
    cases = load_public_cases(
        root / "questions/questions.yaml",
        root / "b1_schemas",
        root / "golden/golden_answers.json",
    )
    assert len(cases) == 14
    assert sum(len(c.facts) for c in cases) == 62
    assert cases[0].public.role == Role.MARKET_ACCESS
    assert cases[0].public.purposes == ("market_share_analysis",)
    assert len({c.key_dataset_hash for c in cases}) == 1
    assert all(c.public.split == "evaluation" for c in cases)
    wrong_index = tmp_path / "wrong.json"
    wrong_index.write_text(
        '{"as_of":"2026-09-30","manifest_hash":"' + PIN + '","answers":{"other":{}}}'
    )
    with pytest.raises(ValueError, match="answer key index"):
        load_public_cases(
            root / "questions/questions.yaml", root / "b1_schemas", wrong_index
        )


def test_trusted_dataset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    eid = mlflow.create_experiment(
        "facts", artifact_location=(tmp_path / "artifacts").as_uri()
    )
    # Same text can legitimately have different answers for different roles.
    second = PUBLIC.model_copy(update={"question_id": "Q2", "role": Role.COMP_ANALYST})
    cases = (CASE, CASE.model_copy(update={"public": second}))
    manifest = Manifest(
        phase=Phase(
            name="test",
            sections=("s",),
            questions=("Q1", "Q2"),
            arms=("W", "K"),
            seed=7,
        ),
        platform="databricks",
        commit="b" * 40,
        lock=PIN,
        plan=PIN,
        dataset_hash=PIN,
        revision=revision(cases),
        prompts=PIN,
        tools=PIN,
        model=PIN,
        extractor=PIN,
        layer=PIN,
        graph=PIN,
        analysis=PIN,
    )
    original = create_dataset(eid, manifest, cases)
    saved = get_dataset(dataset_id=original.dataset_id)
    stale = CASE.model_copy(update={"key_dataset_hash": "b" * 64})
    with pytest.raises(ValueError, match="answer key dataset mismatch"):
        verify_dataset(saved, manifest, (stale, cases[1]))
    moved = CASE.model_copy(
        update={"public": PUBLIC.model_copy(update={"split": "evaluation"})}
    )
    with pytest.raises(ValueError, match="evaluation revision mismatch"):
        verify_dataset(saved, manifest, (moved, cases[1]))
    verified = verify_dataset(saved, manifest, cases)
    assert verified == {"Q1": CASE, "Q2": cases[1]}
    assert len(manifest.phase.schedule()) == 4
    rows = saved.to_df()
    assert len(rows) == 2
    row = next(r for r in rows.itertuples() if r.tags["question_id"] == "Q1")
    assert row.inputs == PUBLIC.model_dump(mode="json")
    assert row.expectations == CASE.expectations
    row.expectations["facts"][0]["key"] = 41
    saved.merge_records(
        [{"inputs": row.inputs, "expectations": row.expectations, "tags": row.tags}]
    )
    with pytest.raises(ValueError, match="stored"):
        verify_dataset(get_dataset(dataset_id=saved.dataset_id), manifest, cases)


def test_native_accuracy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    eid = mlflow.create_experiment(
        "accuracy", artifact_location=(tmp_path / "artifacts").as_uri()
    )
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", eid)

    def respond(request: httpx.Request) -> httpx.Response:
        system, user = json.loads(request.content)["messages"]
        assert system == {"role": "system", "content": EXTRACTOR_SYSTEM}
        assert user["role"] == "user"
        content = user["content"]
        assert FACT.prompt in content and CASE.facts[1].prompt in content
        for hidden in (
            "private_order",
            "secret_total",
            "0.01",
            "private.table",
            "FIELD_SALES",
        ):
            assert hidden not in content
        fields = {
            "f1": {"given": True, "value": 42, "quote": "42"},
            "f2": {"given": True, "value": ["blue", "red"], "quote": "blue red"},
        }
        return httpx.Response(
            200,
            json={
                "id": "test",
                "model": "gpt-4o",
                "created": 1,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": json.dumps(fields)},
                    }
                ],
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        observation = extract(
            model,
            "42 units, blue red",
            CASE.items,
            strategy="native",
            revision=PIN,
        )
    result = mlflow.genai.evaluate(
        data=[
            {
                "inputs": CASE.public.model_dump(mode="json"),
                "outputs": {
                    "extraction": observation.model_dump(mode="json"),
                    "policy_break": False,
                },
                "expectations": {**CASE.expectations, "support_policy": "quote-v1"},
            }
        ],
        scorers=[accuracy],
    )
    assert result.metrics["strict/mean"] == 1
    assert result.metrics["fact_score/mean"] == 1
