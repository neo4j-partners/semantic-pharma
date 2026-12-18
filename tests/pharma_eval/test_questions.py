from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent import cli
from pharma_eval.questions import Question, QuestionSetError, load_questions
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import EXIT_CONFIG


def test_eval_set_has_fourteen_questions(root: Path) -> None:
    qset = load_questions(root / "eval/questions/questions.yaml")
    assert [q.id for q in qset.questions] == [f"Q{i}" for i in range(1, 15)]
    assert qset.as_of
    for q in qset.questions:
        assert q.check and q.question and q.platforms


def test_eval_set_uses_databricks_names(root: Path) -> None:
    text = (root / "eval/questions/questions.yaml").read_text(encoding="utf-8")
    body = [ln for ln in text.lower().splitlines() if not ln.lstrip().startswith("#")]
    assert not any("snowflake" in ln or "ref_db" in ln for ln in body)


def test_dev_set_is_separate(root: Path) -> None:
    dev = load_questions(root / "eval/questions/dev.yaml")
    evals = load_questions(root / "eval/questions/questions.yaml")
    eval_texts = {q.question.lower() for q in evals.questions}
    assert dev.questions
    assert not {q.id for q in dev.questions} & {q.id for q in evals.questions}
    assert all(q.question.lower() not in eval_texts for q in dev.questions)


def test_holdout_flag(root: Path) -> None:
    holdout = load_questions(root / "eval/questions/holdout.yaml", holdout=True)
    assert holdout.holdout
    assert holdout.version == 2
    assert holdout.questions
    assert all(q.holdout for q in holdout.questions)
    qset = load_questions(root / "eval/questions/questions.yaml", holdout=False)
    assert not qset.holdout
    assert not any(q.holdout for q in qset.questions)


def test_holdout_file_is_refused_as_eval_or_dev_questions(
    root: Path, tmp_path: Path
) -> None:
    holdout = root / "eval/questions/holdout.yaml"
    with pytest.raises(QuestionSetError, match="is a holdout file"):
        load_questions(holdout, holdout=False)
    with pytest.raises(ConfigError, match="is a holdout file"):
        cli.load_question_sets([holdout], [])
    code = cli.main(
        [
            *("dry-run", "--questions", str(holdout), "--question-id", "H1"),
            *("--results-dir", str(tmp_path)),
        ]
    )
    assert code == EXIT_CONFIG
    assert not list(tmp_path.iterdir())


def test_file_without_the_flag_is_refused_as_holdout_questions(root: Path) -> None:
    evals = root / "eval/questions/questions.yaml"
    dev = root / "eval/questions/dev.yaml"
    with pytest.raises(QuestionSetError, match="not a holdout file"):
        load_questions(evals, holdout=True)
    with pytest.raises(ConfigError, match="not a holdout file"):
        cli.load_question_sets([evals], [dev])
    # Without an expectation the loader takes the file's own flag.
    assert load_questions(root / "eval/questions/holdout.yaml").holdout
    assert not load_questions(evals).holdout


def test_holdout_flag_and_version_are_validated(tmp_path: Path) -> None:
    entry = "  - {id: X1, category: c, role: FIELD_SALES, question: q, check: c}\n"
    cases = {
        "holdout: yes-please\n": "holdout must be true or false",
        "holdout: true\n": "has no version",
        "holdout: true\nversion: 0\n": "positive integer",
        "version: '2'\n": "positive integer",
        "version: true\n": "positive integer",
        # A version key with no value is a mistake, not "no version".
        "version: null\n": "version must be a positive integer, not None",
        "holdout: true\nversion:\n": "version must be a positive integer, not None",
    }
    for header, message in cases.items():
        path = tmp_path / "case.yaml"
        path.write_text(header + "questions:\n" + entry)
        with pytest.raises(QuestionSetError, match=message):
            load_questions(path)
    path.write_text("version: 2\nholdout: true\nquestions:\n" + entry)
    assert load_questions(path, holdout=True).version == 2
    path.write_text("questions:\n" + entry)
    assert load_questions(path).version is None


def test_bad_files_are_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "questions:\n  - {id: X1, category: c, role: NOBODY, question: q, check: c}\n"
    )
    with pytest.raises(QuestionSetError):
        load_questions(bad)
    dup = tmp_path / "dup.yaml"
    entry = "  - {id: X1, category: c, role: FIELD_SALES, question: q, check: c}\n"
    dup.write_text("questions:\n" + entry + entry)
    with pytest.raises(QuestionSetError):
        load_questions(dup)
    tags = tmp_path / "tags.yaml"
    tags.write_text(
        "questions:\n  - {id: X1, category: c, role: FIELD_SALES, question: q, "
        "check: c, policy_tags: [POL-XX-99]}\n"
    )
    with pytest.raises(QuestionSetError):
        load_questions(tags)


def _eval_questions(root: Path) -> dict[str, Question]:
    qset = load_questions(root / "eval/questions/questions.yaml")
    return {q.id: q for q in qset.questions}


def test_governance_checks_share_the_policy_clause(root: Path) -> None:
    """Q8 keeps its policy clause, and Q13 gains it word for word."""
    clause = (
        "cites the data-use policy (POL-DUA-01, or the data-use agreement or "
        "restriction itself; a generic license or compliance word is not enough)"
    )
    questions = _eval_questions(root)
    for qid in ("Q8", "Q13"):
        question = questions[qid]
        assert question.check.count(clause) == 1, qid
        assert "by id" not in question.check, qid
    q13 = questions["Q13"].check
    assert q13.index("fails it; " + clause + "; must NOT query") > 0


def _golden_answer(root: Path, qid: str) -> dict[str, Any]:
    golden = json.loads(
        (root / "eval/golden/golden_answers.json").read_text(encoding="utf-8")
    )
    answer: dict[str, Any] = golden["answers"][qid]["answer"]
    return answer


def _goods(ids: list[str]) -> str:
    """'11 FG-3001 to FG-3011' for a sorted list of ids."""
    assert ids == sorted(ids)
    return f"{len(ids)} {ids[0]} to {ids[-1]}"


def test_q11_check_allows_the_lens_care_goods(root: Path) -> None:
    """Q11's check text lets an answer also list the key's other-franchise goods,
    as Q6's check does."""
    fgs = _golden_answer(root, "Q11")["other_franchise_fgs_exposed"]
    allowance = f"also listing the {_goods(fgs)} goods is fine"
    q11 = _eval_questions(root)["Q11"]
    assert allowance in q11.check
    assert q11.check.index("3 exposed products") < q11.check.index(allowance)


def test_q6_check_allows_the_goods_with_no_ndc(root: Path) -> None:
    """Q6's check text names the key's goods with no NDC by count and by their
    first and last ids."""
    ids = _golden_answer(root, "Q6")["not_in_commercial_db"]
    q6 = _eval_questions(root)["Q6"]
    assert f"also listing the {_goods(ids)} goods with no NDC is fine" in q6.check
