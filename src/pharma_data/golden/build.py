"""Build eval/golden/golden_answers.json and check_rule_changes.md from the data.

Holdout mode builds eval/golden/holdout_answers.json from the holdout questions.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pharma_data.golden.checks import QUESTIONS_YAML, change_log, load_checks
from pharma_data.golden.data_check import check_data
from pharma_data.golden.db import Session, connect, load_knowledge
from pharma_data.golden.holdout import (
    HOLDOUT_QUESTIONS,
    HOLDOUT_YAML,
    holdout_check,
    holdout_version,
    to_json,
)
from pharma_data.golden.questions import QUESTIONS, Answer, Context
from pharma_data.spec import KNOWLEDGE_FILES, LAST_WEEK_END
from pharma_semantic.shared.manifest import Manifest, load_manifest

ANSWERS_FILE = "golden_answers.json"
CHANGES_FILE = "check_rule_changes.md"
HOLDOUT_FILE = "holdout_answers.json"


def compute_answers(
    data: Path,
    checks: Mapping[str, str],
    questions: Mapping[str, Callable[[Context], Answer]] = QUESTIONS,
) -> dict[str, dict[str, Any]]:
    """Run every question against the parquet in data and return the entries."""
    knowledge = {name: load_knowledge(data, name) for name in KNOWLEDGE_FILES}
    con = connect(data)
    try:
        ctx = Context(Session(con), knowledge)
        entries: dict[str, dict[str, Any]] = {}
        for qid, question in questions.items():
            answer = question(ctx)
            entries[qid] = {
                "answer": answer,
                "check": checks[qid],
                "golden_sql": ctx.session.take(),
            }
    finally:
        con.close()
    return entries


def _write_key(
    as_of: str,
    manifest_hash: str,
    entries: dict[str, dict[str, Any]],
    path: Path,
    version: int | None = None,
) -> None:
    """Write a key. Only the holdout key has a version."""
    document: dict[str, Any] = {
        "as_of": as_of,
        "last_week_end": LAST_WEEK_END.isoformat(),
        "manifest_hash": manifest_hash,
    }
    if version is not None:
        document["version"] = version
    document["answers"] = entries
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n")


def _checked_manifest(data: Path) -> Manifest:
    """The data's manifest, after its files are checked against it."""
    manifest = load_manifest(data / "manifest.json")
    check_data(data, manifest)
    return manifest


def build_golden(
    data: Path, out: Path, questions: Path = QUESTIONS_YAML
) -> dict[str, dict[str, Any]]:
    """Compute the golden answers and write them with the check rule log.

    Each entry's check text comes from the questions file.
    """
    checks = load_checks(questions)
    manifest = _checked_manifest(data)
    entries = compute_answers(data, checks)
    _write_key(manifest.as_of, manifest.manifest_hash, entries, out / ANSWERS_FILE)
    answers = {qid: e["answer"] for qid, e in entries.items()}
    log = change_log(answers, manifest.manifest_hash, checks)
    (out / CHANGES_FILE).write_text(log)
    return entries


def build_holdout(
    data: Path, out: Path, questions: Path = HOLDOUT_YAML
) -> dict[str, dict[str, Any]]:
    """Compute the holdout answers and write them. The check rule log is untouched.

    The key's top-level version is the version of the questions file.
    """
    manifest = _checked_manifest(data)
    version = holdout_version(questions)
    con = connect(data)
    try:
        session = Session(con)
        entries: dict[str, dict[str, Any]] = {}
        for qid, question in HOLDOUT_QUESTIONS.items():
            answer = question(session)
            entries[qid] = {
                "answer": to_json(answer),
                "check": holdout_check(qid, answer),
                "golden_sql": session.take(),
            }
    finally:
        con.close()
    path = out / HOLDOUT_FILE
    _write_key(manifest.as_of, manifest.manifest_hash, entries, path, version)
    return entries
