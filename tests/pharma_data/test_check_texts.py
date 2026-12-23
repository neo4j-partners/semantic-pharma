"""The golden key takes each check text from the question file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from pharma_data.golden.checks import load_checks
from pharma_data.golden.questions import QUESTIONS
from pharma_semantic.shared.question_file import QuestionFileError

REPO = Path(__file__).resolve().parents[2]
QUESTIONS_FILE = REPO / "eval" / "questions" / "questions.yaml"
GOLDEN_KEY = REPO / "eval" / "golden" / "golden_answers.json"


def _write(path: Path, *entries: dict[str, Any]) -> Path:
    path.write_text(yaml.safe_dump({"questions": list(entries)}), encoding="utf-8")
    return path


def test_the_committed_key_holds_the_question_files_check_texts() -> None:
    document = yaml.safe_load(QUESTIONS_FILE.read_text(encoding="utf-8"))
    in_file = {entry["id"]: entry["check"] for entry in document["questions"]}
    key = json.loads(GOLDEN_KEY.read_text(encoding="utf-8"))
    assert {qid: entry["check"] for qid, entry in key["answers"].items()} == in_file


def test_every_question_with_a_golden_answer_has_a_check_text() -> None:
    assert list(load_checks()) == list(QUESTIONS)


def test_load_checks_reads_the_given_file(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "q.yaml",
        {"id": "Q1", "question": "How many?", "check": "the count"},
        {"id": "Q2", "question": "Which one?", "check": "the name"},
    )
    assert load_checks(path) == {"Q1": "the count", "Q2": "the name"}


@pytest.mark.parametrize("extra", [{}, {"check": None}, {"check": "  "}, {"check": 3}])
def test_a_question_without_check_text_is_refused(
    tmp_path: Path, extra: dict[str, Any]
) -> None:
    path = _write(tmp_path / "q.yaml", {"id": "Q1", "question": "How many?"} | extra)
    with pytest.raises(QuestionFileError, match="question Q1 has no check text"):
        load_checks(path)


def test_a_repeated_question_id_is_refused(tmp_path: Path) -> None:
    entry = {"id": "Q1", "question": "How many?", "check": "the count"}
    path = _write(tmp_path / "q.yaml", entry, entry)
    with pytest.raises(QuestionFileError, match="question Q1 appears twice"):
        load_checks(path)


def test_no_check_text_sends_an_answer_to_human_review() -> None:
    texts = load_checks().values()
    assert [text for text in texts if "human review" in text.lower()] == []
