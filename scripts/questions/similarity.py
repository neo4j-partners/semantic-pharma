"""Check that the pool repeats no question text the agents or layers have seen.

Usage: uv run python scripts/questions/similarity.py --questions <folder> < /dev/null

The folder holds one <id>.yaml file per question. KQ*.yaml files are the dev
set and PQ*.yaml files the pool. Other files are ignored, and a pool file with
dropped: true is skipped. Only the question field of a question file is
compared. B2's questions are the *.yaml files under B2_FOLDER on the git ref
B2_REF, read with git in ROOT and named b2:<id>.

Each pair gets two signals over the question words: the difflib ratio and the
count of shared 6-word shingles. A shingle held by COMMON_IN or more texts of
B2 and the dev set is common, and no shingle count holds a common shingle. Each
dev question is compared with B2's questions and is never flagged. Each pool
question is compared with B2's questions, every dev question and every other
pool question. A pool pair is flagged at a ratio of RATIO_LINE or more, or at
SHINGLE_LINE or more shingles.

Each pool question's question field is also compared with the question and
answer fields of each DECISIONS entry, by shingles and whole text only. Either
SHINGLE_LINE or more shingles, or the decision's whole question or answer held
in the pool question, flags it.

It prints one `<id> nearest <other id> ratio <r> shingles <n> maxsh <m>` line
per dev and pool question, where <m> is the most shingles the question shares
with any text it is compared with. Then it prints one sorted line per flag. It
never prints a text, word or shingle.
It exits 0 with no flag, 1 with any flag and 2 when it cannot run. The exit 2
message names only the path or the git ref.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath
from typing import NamedTuple

import yaml
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from pharma_eval.scoring.holdout_audit import _holds, _shingles

ROOT = Path(__file__).resolve().parents[2]
B2_REF = "b2"
B2_FOLDER = "docs/b2/questions/schemas/"
DECISIONS = "semantic/shared/knowledge/reference/prior_decisions.json"
# Set from the dev set's numbers against B2, 2026-12-06.
RATIO_LINE = 0.75
# Set from the dev set's numbers against B2, 2026-12-06.
SHINGLE_LINE = 3
# Set from the dev set's numbers against B2, 2026-12-06.
COMMON_IN = 3


class QuestionFile(BaseModel, frozen=True, extra="ignore"):
    """The fields the check reads from a question file."""

    question: str
    dropped: bool = False


class Decision(BaseModel, frozen=True, extra="ignore"):
    """The fields the check reads from a prior decision."""

    id: str
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)


class Pair(NamedTuple):
    other: str
    ratio: float
    shingles: int

    def __str__(self) -> str:
        return f"{self.other} ratio {self.ratio:.3f} shingles {self.shingles}"


class Text(NamedTuple):
    words: list[str]
    shingles: set[tuple[str, ...]]


class CannotRunError(Exception):
    """The check cannot run. Its one argument is the path or the git ref."""


def _parse(text: str, where: object) -> QuestionFile:
    try:
        return QuestionFile.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValidationError) as exc:
        raise CannotRunError(where) from exc


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CannotRunError(path) from exc


def _git(*args: str) -> str:
    cmd = ["git", *args]
    try:
        run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise CannotRunError(B2_REF) from exc
    return run.stdout


def _b2() -> dict[str, str]:
    paths = _git("ls-tree", "-r", "--name-only", B2_REF, "--", B2_FOLDER)
    names = [p for p in paths.splitlines() if p.endswith(".yaml")]
    if not names:
        raise CannotRunError(f"{B2_REF}:{B2_FOLDER}")
    return {
        f"b2:{PurePosixPath(p).stem}": _parse(
            _git("show", f"{B2_REF}:{p}"), f"{B2_REF}:{p}"
        ).question
        for p in names
    }


def _common(texts: Iterable[str]) -> set[tuple[str, ...]]:
    """The shingles held by COMMON_IN or more of texts."""
    held = Counter(s for t in texts for s in _shingles(t))
    return {s for s, n in held.items() if n >= COMMON_IN}


def _text(question: str, common: set[tuple[str, ...]]) -> Text:
    words = re.findall(r"[a-z0-9]+", question.lower())
    return Text(words, _shingles(question) - common)


def _pair(other: str, a: Text, b: Text) -> Pair:
    ratio = SequenceMatcher(None, a.words, b.words, autojunk=False).ratio()
    return Pair(other, ratio, len(a.shingles & b.shingles))


def _decision_flags(pool: dict[str, str], texts: dict[str, Text]) -> list[str]:
    """The pool's shingles in texts are already free of common shingles."""
    path = ROOT / DECISIONS
    try:
        decisions = TypeAdapter(list[Decision]).validate_json(_read(path))
    except ValidationError as exc:
        raise CannotRunError(path) from exc
    flags = []
    for qid, question in pool.items():
        for d in decisions:
            held = _shingles(d.question) | _shingles(d.answer)
            n = len(texts[qid].shingles & held)
            whole = any(_holds(question, t.strip()) for t in (d.question, d.answer))
            if n >= SHINGLE_LINE or whole:
                where = f"prior_decisions:{d.id}"
                flags.append(f"flag {qid} {where} shingles {n} whole {int(whole)}")
    return flags


def report(folder: Path) -> list[str]:
    """The nearest line of each dev and pool question, then the flag lines."""
    if not folder.is_dir():
        raise CannotRunError(folder)
    paths = [p for p in sorted(folder.glob("*.yaml")) if p.name[:2] in ("KQ", "PQ")]
    if not paths:
        raise CannotRunError(folder)
    files = {p.stem: _parse(_read(p), p) for p in paths}
    dev = {i: q.question for i, q in files.items() if i.startswith("KQ")}
    pool = {i: q.question for i, q in files.items() if i not in dev and not q.dropped}
    b2 = _b2()
    common = _common((b2 | dev).values())
    texts = {i: _text(q, common) for i, q in (b2 | dev | pool).items()}
    lines, flags = [], _decision_flags(pool, texts)
    for qid in sorted(dev | pool):
        others = b2.keys() | (set() if qid in dev else dev.keys() | pool.keys())
        pairs = [_pair(o, texts[qid], texts[o]) for o in sorted(others - {qid})]
        # max keeps the first of equal ratios, so the lower id wins a tie.
        near = max(pairs, key=lambda p: p.ratio)
        maxsh = max(p.shingles for p in pairs)
        lines.append(f"{qid} nearest {near} maxsh {maxsh}")
        flags += [
            f"flag {qid} {p}"
            for p in pairs
            if qid in pool
            and (p.ratio >= RATIO_LINE or p.shingles >= SHINGLE_LINE)
            and (p.other not in pool or qid < p.other)
        ]
    return lines + sorted(flags)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the pool's question text.")
    parser.add_argument("--questions", type=Path, required=True)
    try:
        lines = report(parser.parse_args(argv).questions)
    except CannotRunError as exc:
        print(f"cannot run: {exc.args[0]}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 1 if any(line.startswith("flag ") for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
