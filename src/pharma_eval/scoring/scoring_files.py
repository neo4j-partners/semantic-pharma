"""Load evaluation inputs and the settings recorded with each run."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from pharma_eval.agent.config import ConfigError
from pharma_eval.questions import Question, load_questions
from pharma_eval.records import Arm, ExecutedStatement, RunRecord, read_runs
from pharma_eval.scoring.answer_schema import AnswerSchema, load_answer_schema
from pharma_eval.scoring.audit_evidence import new_history
from pharma_eval.scoring.audit_history import QueryHistorySource
from pharma_eval.scoring.auditor import load_transcript, run_history
from pharma_eval.scoring.route import RouteKey, load_route_key
from pharma_eval.scoring.scores import genie_missing, latest_runs
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

DB = Platform.DATABRICKS


def questions(paths: Sequence[Path]) -> dict[str, Question]:
    return {q.id: q for path in paths for q in load_questions(path).questions}


def runs(results_dir: Path) -> list[RunRecord]:
    if not (path := results_dir / "runs.jsonl").exists():
        raise ConfigError(f"{path} does not exist")
    return latest_runs(read_runs(path))


class _KeyEntry(BaseModel, frozen=True):
    """One answer key entry. answer may be null."""

    answer: Any


class _KeyDocument(BaseModel, frozen=True):
    """A golden_answers.json or holdout_answers.json document."""

    answers: dict[str, _KeyEntry]
    manifest_hash: str | None = None


def _key_error(path: Path, exc: ValidationError) -> ConfigError:
    """A ConfigError built from each error's loc only. str(exc) quotes the input,
    which holds key values."""
    locs = [error["loc"] for error in exc.errors()]
    entry = [loc for loc in locs if len(loc) > 1 and loc[0] == "answers"]
    qids = {str(loc[1]) for loc in entry}
    fields = {".".join(map(str, loc)) or "document" for loc in locs if loc not in entry}
    entries = f"answer key entries {sorted(qids)} are not valid; each entry must be an "
    parts = [entries + "object with an answer field"] if qids else []
    if fields:
        parts.append(f"answer key fields {sorted(fields)} are missing or not valid")
    return ConfigError(f"{path} {'; '.join(parts)}")


def load_key_with_manifest(path: Path) -> tuple[dict[str, Any], str | None]:
    """Load the answer key and its dataset hash from the same document."""
    if not path.exists():
        raise ConfigError(f"answer key {path} does not exist")
    try:
        doc = _KeyDocument.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise _key_error(path, exc) from None
    return {qid: e.answer for qid, e in doc.answers.items()}, doc.manifest_hash


def schemas(
    folder: Path, records: Sequence[RunRecord]
) -> dict[str, tuple[AnswerSchema, RouteKey | None]]:
    """The answer schema and route key of each run's question, from
    ``<folder>/<qid>.yaml``. A missing file names only run and question ids."""
    paths = {q: folder / f"{q}.yaml" for q in sorted({r.question_id for r in records})}
    if missing := [q for q, p in paths.items() if not p.is_file()]:
        ids = sorted(r.run_id for r in records if r.question_id in missing)
        raise ConfigError(f"runs {ids} questions {missing} have no file in {folder}")
    return {q: (load_answer_schema(p), load_route_key(p)) for q, p in paths.items()}


@dataclass(frozen=True)
class AnswerKeys:
    """The merged key entries, and which question ids the holdout key holds."""

    entries: dict[str, Any]
    holdout_ids: frozenset[str]


def keys(args: argparse.Namespace, records: Sequence[RunRecord]) -> AnswerKeys:
    """The eval key merged with the ``--holdout-key`` key, when one is given. The eval
    key must match the dataset hash on pinned run records. The holdout key must carry
    the eval key's manifest_hash and no eval question id."""
    key, eval_hash = load_key_with_manifest(args.key)
    # A harness dry run or an older unpinned record has no dataset to compare.
    ok = ("dry-run", "unknown", eval_hash)
    if record := next((r for r in records if r.manifest_hash not in ok), None):
        why = f"{args.key} has manifest_hash {eval_hash!r}, but run {record.run_id} "
        why += f"records {record.manifest_hash!r}; use the answer key for that dataset"
        raise ConfigError(why)
    if (holdout_file := args.holdout_key) is None:
        return AnswerKeys(key, frozenset())
    holdout, holdout_hash = load_key_with_manifest(holdout_file)
    if holdout_hash != eval_hash:
        why = f"holdout key {holdout_file} has manifest_hash {holdout_hash}, "
        raise ConfigError(why + f"but eval key {args.key} has {eval_hash}")
    if shared := sorted(key.keys() & holdout.keys()):
        raise ConfigError(f"holdout key {holdout_file} repeats eval questions {shared}")
    return AnswerKeys({**key, **holdout}, frozenset(holdout))


def genie_history(
    results_dir: Path, records: Sequence[RunRecord], history: QueryHistorySource
) -> dict[str, list[ExecutedStatement]]:
    """The new history rows, as Genie SQL, of each arm D run with no Genie SQL."""
    out: dict[str, list[ExecutedStatement]] = {}
    for r in (r for r in records if r.arm is Arm.DATABRICKS and genie_missing(r)):
        rows = run_history(load_transcript(results_dir / r.transcript_path), history)
        new = new_history(rows, [s.sql for s in r.executed_sql])
        sent = [(h.sql, h.executed_by, h.start_time, "genie", None, e) for h, e in new]
        out[r.run_id] = [ExecutedStatement(DB, *s, tool="genie_ask") for s in sent]
    return out


def _run_resources(results_dir: Path, record: RunRecord) -> ResourceNames:
    if not (path := results_dir / record.transcript_path).is_file():
        return DEFAULT_NAMES
    settings = load_transcript(path).get("catalog_settings")
    return ResourceNames.from_env(settings) if settings else DEFAULT_NAMES
