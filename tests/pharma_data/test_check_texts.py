"""The check text of each question, in the question file and in the golden key."""

from __future__ import annotations

from pathlib import Path

import yaml

from pharma_data.golden.checks import CHECKS

REPO = Path(__file__).resolve().parents[2]
QUESTIONS = REPO / "eval" / "questions" / "questions.yaml"

# The question file and the golden key word the check differently for these
# questions. Which wording is the original is not decided, so neither is edited.
# This test fails when the gap changes, so that nobody widens it unnoticed.
WORDED_DIFFERENTLY = [f"Q{n}" for n in (1, 3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14)]


def _file_checks() -> dict[str, str]:
    document = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    return {entry["id"]: entry["check"] for entry in document["questions"]}


def test_the_gap_between_the_two_check_texts_is_the_known_one() -> None:
    in_file = _file_checks()
    assert set(in_file) == set(CHECKS)
    differing = [qid for qid in CHECKS if in_file[qid] != CHECKS[qid]]
    assert differing == WORDED_DIFFERENTLY


def test_no_check_text_sends_an_answer_to_human_review() -> None:
    texts = [*_file_checks().values(), *CHECKS.values()]
    assert [text for text in texts if "human review" in text.lower()] == []
