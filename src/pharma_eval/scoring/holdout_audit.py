"""pharma-score holdout-audit: check that holdout content stays out of what the
agents saw and what the batch publishes.

The checks run over one batch folder and write nothing. The holdout question
ids must be the holdout key ids. Every holdout run must carry holdout true and
an id from the holdout questions, and scores.csv must mark the same runs
holdout, since report.py leaves those rows out of the eval mean.

A value or shingle is holdout-only when it is not in any public key value,
question or check text. The output counts the key values dropped because a
public question or check text holds them.

Agent inputs are scanned for every holdout term. For each eval run attempt
these are the transcript's system prompt and question text, and the tool names
on the raw log's start line. When every run is a holdout run, no agent input is
scanned, and the summary says so. The terms are holdout-only key values in their
str(x) and :g forms, the exact holdout question and check texts, multi-word
holdout-only key texts, 6-word holdout shingles and holdout question ids. The
run records only tool names, not tool definitions. The audit does not scan
layer content, including tool definitions in code. The rule in
docs/benchmark-design.md section 6 keeps holdout text out of the layers.

Published files are scores.csv and report.md. They are scanned for the exact
texts, the multi-word key texts and the shingles, not for single values: a
short number in a score or a count matches by chance. scores.csv rows with
holdout false must not name a holdout question id. report.md names holdout
runs by design, so it gets no id scan.

Tool output, database results and the agent's own messages and answers are not
scanned. The eval and holdout questions read the same database, so a holdout
value in a query result is shared data, not a leak.

The output names runs, question ids, fields and paths relative to the batch
folder, never a key value or a question text.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from pharma_eval.questions import Question, QuestionSetError
from pharma_eval.records import RunRecord, read_runs
from pharma_eval.scoring.report import is_true
from pharma_eval.scoring.scores import read_scores
from pharma_eval.scoring.scoring_files import AnswerKeys, questions, runs
from pharma_eval.warehouse.config import ConfigError

SHINGLE_WORDS = 6
MIN_VALUE_CHARS = 4
REPORT_SKIPPED = "report.md: skipped (--before-report)"
NO_EVAL_RUNS = "agent inputs: none scanned, since every run is a holdout run"


@dataclass(frozen=True)
class AuditInputs:
    """The resolved inputs of one audit. The holdout files come only from
    --questions and --holdout-key; holdout_key is None without --holdout-key."""

    results_dir: Path
    questions: tuple[Path, ...]
    key: Path
    holdout_key: Path | None
    before_report: bool


class Kind(StrEnum):
    """One kind of holdout term, named as the output counts it."""

    VALUES = "holdout-only values"
    TEXTS = "exact texts"
    SHINGLES = "shingles"
    IDS = "ids"


AGENT_INPUT: tuple[Kind, ...] = (Kind.VALUES, Kind.TEXTS, Kind.SHINGLES, Kind.IDS)
PUBLISHED: tuple[Kind, ...] = (Kind.TEXTS, Kind.SHINGLES)
EVAL_ROWS: tuple[Kind, ...] = (Kind.IDS,)


class _Transcript(BaseModel, frozen=True, extra="ignore"):
    """The transcript fields the agent saw as input."""

    system: str
    question: str


class _RawStart(BaseModel, frozen=True, extra="ignore"):
    """The raw log's first line. tools holds the registered tool names."""

    type: Literal["start"]
    tools: list[str]


@dataclass(frozen=True)
class HoldoutTerms:
    """What must not leak: holdout-only key values, holdout-only shingles, the
    exact holdout question and check texts with the multi-word holdout-only key
    texts, and the holdout question ids. public_text_values counts the key
    values dropped because a public question or check text holds them."""

    values: frozenset[str]
    shingles: frozenset[tuple[str, ...]]
    texts: tuple[str, ...]
    question_ids: frozenset[str]
    ids: re.Pattern[str]
    public_text_values: int


@dataclass(frozen=True)
class Leaks:
    """How many holdout terms of each scanned kind one text holds, as counts only."""

    counts: tuple[tuple[Kind, int], ...]

    @property
    def found(self) -> bool:
        return any(n for _, n in self.counts)

    def describe(self, where: str) -> str:
        return f"{where}: " + ", ".join(f"{kind} {n}" for kind, n in self.counts)


@dataclass(frozen=True)
class AuditReport:
    """The summary lines and the findings. The audit passes with no finding."""

    summary: tuple[str, ...]
    findings: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.findings

    def format(self) -> str:
        verdict = "PASS" if self.passed else f"FAIL ({len(self.findings)} findings)"
        return "\n".join([*self.summary, *self.findings, verdict])


def _forms(leaf: object) -> tuple[str, ...]:
    """The string forms of one key leaf. A float gives both str(x) and
    f"{x:g}", so 2500.0 also matches 2500."""
    match leaf:
        case bool() | None:
            return ()
        case float():
            return (str(leaf), f"{leaf:g}")
        case int() | str():
            return (str(leaf).strip(),)
    return ()


def _leaves(value: object) -> Iterator[str]:
    """The string forms of every key leaf, each of 4 or more characters."""
    match value:
        case dict() | list():
            for item in value.values() if isinstance(value, dict) else value:
                yield from _leaves(item)
        case _:
            yield from (t for t in _forms(value) if len(t) >= MIN_VALUE_CHARS)


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    n = SHINGLE_WORDS
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def _load_questions(inputs: AuditInputs) -> dict[str, Question]:
    if path := next((p for p in inputs.questions if not p.is_file()), None):
        raise ConfigError(f"questions file {path} does not exist")
    try:
        loaded = questions(inputs.questions)
    except QuestionSetError as exc:
        # The loader's message can quote a line of the file, so it is not shown.
        names = [str(p) for p in inputs.questions]
        raise ConfigError(f"cannot load the question files {names}") from exc
    if not any(q.holdout for q in loaded.values()):
        raise ConfigError("no --questions file has holdout: true")
    return loaded


def _require_same_ids(question_ids: frozenset[str], key_ids: frozenset[str]) -> None:
    """The holdout questions and the holdout key name the same ids. The error
    names ids only."""
    if question_ids != key_ids:
        q, k = sorted(question_ids - key_ids), sorted(key_ids - question_ids)
        ids = f"ids only in the holdout questions {q}, only in the holdout key {k}"
        raise ConfigError(f"holdout questions and holdout key differ: {ids}")


def _holds(text: str, value: str) -> bool:
    """value appears in text as a whole word. The substring test is cheap and
    skips most regex searches."""
    word = rf"(?<![\w.]){re.escape(value)}(?![\w])"
    return value in text and bool(re.search(word, text))


def _terms(loaded: dict[str, Question], keys: AnswerKeys) -> HoldoutTerms:
    entries, held_ids = keys.entries, keys.holdout_ids
    held = {v for qid in held_ids for v in _leaves(entries[qid])}
    public = {v for qid in entries.keys() - held_ids for v in _leaves(entries[qid])}
    public_q = [q for q in loaded.values() if not q.holdout]
    public_texts = [text for q in public_q for text in (q.question, q.check)]
    # A public key value, such as a table name an eval run's sql_cap_reason
    # names, is public text even when a holdout check text names it too.
    shingled = map(_shingles, [*public_texts, *public])
    public_shingles = set[tuple[str, ...]]().union(*shingled)
    holdout = [q for q in loaded.values() if q.holdout]
    held_texts = (t.strip() for q in holdout for t in (q.question, q.check))
    question_texts = tuple(t for t in held_texts if t)
    held_shingles = set[tuple[str, ...]]().union(*map(_shingles, question_texts))
    public_text = {v for v in held - public if any(_holds(t, v) for t in public_texts)}
    values = held - public - public_text
    key_texts = tuple(sorted(v for v in values if len(v.split()) > 1))
    question_ids = frozenset(q.id for q in holdout)
    ids = "|".join(map(re.escape, sorted(question_ids)))
    shingles = frozenset(held_shingles - public_shingles)
    found = frozenset(values), shingles, question_texts + key_texts, question_ids
    pattern = re.compile(rf"(?<![\w-])({ids})(?![\w-])")
    return HoldoutTerms(*found, pattern, len(public_text))


def _count(text: str, terms: HoldoutTerms, kind: Kind) -> int:
    match kind:
        case Kind.VALUES:
            return sum(1 for v in terms.values if _holds(text, v))
        case Kind.TEXTS:
            return sum(1 for t in terms.texts if t in text)
        case Kind.SHINGLES:
            return len(_shingles(text) & terms.shingles)
        case Kind.IDS:
            return len(terms.ids.findall(text))


def _read(results_dir: Path, rel: str) -> str:
    try:
        return (results_dir / rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {rel} in {results_dir}") from exc


def _transcript(results_dir: Path, rel: str) -> _Transcript:
    try:
        return _Transcript.model_validate_json(_read(results_dir, rel))
    except ValidationError as exc:
        # The error can quote the input, so only the path is shown.
        raise ConfigError(f"{rel} in {results_dir} has no system and question") from exc


def _raw_start(results_dir: Path, rel: str) -> _RawStart:
    first = _read(results_dir, rel).partition("\n")[0]
    try:
        return _RawStart.model_validate_json(first)
    except ValidationError as exc:
        why = f"{rel} in {results_dir} does not start with a start line"
        raise ConfigError(why) from exc


def _agent_inputs(results_dir: Path) -> Iterator[tuple[str, str]]:
    """What each eval run attempt gave the agent, as a label and the text. Every
    attempt counts, and a file is read once."""
    seen: set[str] = set()
    for record in (r for r in read_runs(results_dir / "runs.jsonl") if not r.holdout):
        run = f"(run {record.run_id})"
        if (rel := record.transcript_path) not in seen:
            seen.add(rel)
            transcript = _transcript(results_dir, rel)
            yield f"{rel} system {run}", transcript.system
            yield f"{rel} question {run}", transcript.question
        if (rel := record.raw_path) not in seen:
            seen.add(rel)
            yield f"{rel} tools {run}", "\n".join(_raw_start(results_dir, rel).tools)


def _eval_rows(path: Path) -> str:
    """The scores.csv rows with holdout false, one JSON line each."""
    rows = read_scores(path)
    return "\n".join(json.dumps(r) for r in rows if not is_true(r.get("holdout")))


def _flag_findings(records: Sequence[RunRecord], held: frozenset[str]) -> list[str]:
    off = [r for r in records if (r.question_id in held) != r.holdout]
    why = {False: "holdout question id, run not flagged holdout"}
    why[True] = "run flagged holdout, id not in the holdout questions"
    ids = {f: sorted(r.run_id for r in off if r.holdout == f) for f in why}
    return [f"runs.jsonl: runs {i}: {why[f]}" for f, i in ids.items() if i]


def _scores_findings(path: Path, records: Sequence[RunRecord]) -> list[str]:
    """scores.csv rows whose holdout column differs from their run's flag."""
    flags = {r.run_id: r.holdout for r in records}
    out = []
    for row in read_scores(path):
        run_id = row.get("run_id", "")
        if run_id not in flags:
            out.append(f"scores.csv: run {run_id}: not in runs.jsonl")
        elif is_true(row.get("holdout")) != flags[run_id]:
            out.append(f"scores.csv: run {run_id}: holdout column does not match")
    return out


def holdout_audit(
    inputs: AuditInputs, load_keys: Callable[[Sequence[RunRecord]], AnswerKeys]
) -> AuditReport:
    """Every check over inputs.results_dir. load_keys reads the eval and holdout keys
    for these records. Missing inputs raise ConfigError before any check runs."""
    records = runs(d := inputs.results_dir)
    loaded = _load_questions(inputs)
    if inputs.holdout_key is None:
        raise ConfigError("holdout-audit needs the holdout key; pass --holdout-key")
    terms = _terms(loaded, keys := load_keys(records))
    _require_same_ids(terms.question_ids, keys.holdout_ids)
    if not (scores := d / "scores.csv").is_file():
        raise ConfigError(f"{scores} does not exist; run pharma-score scores first")
    if not (report := d / "report.md").is_file() and not inputs.before_report:
        why = "run pharma-score report first, or pass --before-report"
        raise ConfigError(f"{report} does not exist; {why}")
    findings = _flag_findings(records, terms.question_ids)
    findings += _scores_findings(scores, records)
    texts = [(label, text, AGENT_INPUT) for label, text in _agent_inputs(d)]
    texts.append(("scores.csv", _read(d, "scores.csv"), PUBLISHED))
    texts.append(("scores.csv eval rows", _eval_rows(scores), EVAL_ROWS))
    if report.is_file():
        texts.append(("report.md", _read(d, "report.md"), PUBLISHED))
    for label, text, kinds in texts:
        if (leaks := Leaks(tuple((k, _count(text, terms, k)) for k in kinds))).found:
            findings.append(leaks.describe(label))
    held = sum(1 for r in records if r.holdout)
    summary: tuple[str, ...] = (
        f"runs {len(records)}: eval {len(records) - held}, holdout {held}; "
        f"holdout questions {len(terms.question_ids)}; holdout-only key values "
        f"{len(terms.values)} ({terms.public_text_values} dropped as public "
        f"question or check text); holdout-only shingles {len(terms.shingles)}",
        f"scanned {len(texts)} texts",
    )
    if not report.is_file():
        summary += (REPORT_SKIPPED,)
    if held == len(records):
        summary += (NO_EVAL_RUNS,)
    return AuditReport(summary, tuple(findings))
