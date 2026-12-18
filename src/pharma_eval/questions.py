"""C2 question sets: load and validate eval/questions/*.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pharma_data.question_header import QuestionHeaderError, read_header
from pharma_semantic.shared.question_file import QuestionFileError, read_question_file
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

POLICY_IDS = frozenset(
    {"POL-DUA-01", "POL-PHI-02", "POL-IC-03", "POL-GOV-04", "POL-AGT-05"}
)
REFUSED = {
    True: "not a holdout file; it has no top-level holdout: true",
    False: "a holdout file; pass it as the holdout questions",
}


class QuestionSetError(ValueError):
    """Raised when a question file breaks the C2 contract."""


@dataclass(frozen=True)
class Question:
    """One C2 question."""

    id: str
    category: str
    role: Role
    question: str
    check: str
    traps: tuple[str, ...] = ()
    platforms: tuple[Platform, ...] = ()
    policy_tags: tuple[str, ...] = ()
    purpose: tuple[str, ...] = ()
    holdout: bool = False


@dataclass(frozen=True)
class QuestionSet:
    """A loaded question file."""

    path: Path
    as_of: str
    questions: tuple[Question, ...] = field(default_factory=tuple)
    holdout: bool = False
    version: int | None = None

    def by_id(self, question_id: str) -> Question:
        return {q.id: q for q in self.questions}[question_id]


def _question(entry: dict[str, Any], holdout: bool) -> Question:
    if missing := {"id", "category", "role", "question", "check"} - entry.keys():
        raise QuestionSetError(f"question {entry.get('id')} lacks {sorted(missing)}")
    try:
        role = Role(entry["role"])
        platforms = tuple(Platform(p) for p in entry.get("platforms") or ())
    except ValueError as exc:
        raise QuestionSetError(f"question {entry['id']}: {exc}") from exc
    tags = tuple(entry.get("policy_tags") or ())
    if unknown := set(tags) - POLICY_IDS:
        raise QuestionSetError(f"question {entry['id']}: unknown policies {unknown}")
    traps = tuple(str(t) for t in entry.get("traps") or ())
    purpose = tuple(str(p) for p in entry.get("purpose") or ())
    qid, category = str(entry["id"]), str(entry["category"])
    question, check = str(entry["question"]), str(entry["check"])
    return Question(
        qid, category, role, question, check, traps, platforms, tags, purpose, holdout
    )


def load_questions(path: Path, *, holdout: bool | None = None) -> QuestionSet:
    """Load a C2 question file and check ids are unique.

    The file's top-level `holdout: true` marks its questions as holdout. holdout
    says which kind of file the caller expects: True needs the flag, False refuses
    it, and None takes the file as it is.
    """
    try:
        read = read_question_file(path, "questions")
    except QuestionFileError as exc:
        raise QuestionSetError(str(exc)) from exc
    top = dict(read.top)
    try:
        header = read_header(top)
    except QuestionHeaderError as exc:
        raise QuestionSetError(f"{path}: {exc}") from exc
    is_holdout = header.holdout
    if holdout is not None and holdout != is_holdout:
        raise QuestionSetError(f"{path} is {REFUSED[holdout]}")
    questions = tuple(_question(dict(e.fields), is_holdout) for e in read.entries)
    ids = [q.id for q in questions]
    if len(ids) != len(set(ids)):
        raise QuestionSetError(f"{path} has duplicate question ids")
    as_of = str(top.get("as_of", ""))
    return QuestionSet(path, as_of, questions, is_holdout, header.version)
