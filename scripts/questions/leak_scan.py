"""Scan the layer side of the tree for text from the scored questions and keys.

Usage: uv run python scripts/questions/leak_scan.py --schemas <folder> < /dev/null

The folder holds one <qid>.yaml question file per question, the --schemas
layout. A file with dropped: true is skipped. A set: eval question is scored.
Its terms are its question, its reading and each multi-word text key, as exact
texts and as 6-word shingles. A single value is not a term. A term that is also
in a set: dev question or a PUBLIC doc is not a leak.

It scans every file git ls-files tracks under SCANNED: semantic/, with the
knowledge inputs, both compiled layers, the certified SQL and the parity list,
plus both generations of agent prompts, tool definitions and catalog schemas.
Only tracked source text is checked. Live tool replies are outside this scan.

It prints one sorted `<qid> <path>` line per hit, never a term. It exits 0 with
no hit, 1 with any hit and 2 when it cannot run. The exit 2 message names only
the path.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, ValidationError

from pharma_eval.scoring.answer_schema import AnswerSchema
from pharma_eval.scoring.holdout_audit import _holds, _leaves, _shingles

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = tuple(
    ROOT / "docs" / "questions" / name
    for name in ("business-spec.md", "data-dictionary.md", "author-examples.md")
)
SCANNED = (
    "semantic/",
    "src/pharma_eval/agent/prompts.py",
    "src/pharma_eval/prompts.py",
    "src/pharma_eval/arms.py",
    "src/pharma_eval/graph.py",
    "src/pharma_eval/tool_context.py",
    "src/pharma_eval/tools/",
    "src/pharma_eval/warehouse/sql_guard.py",
    "src/pharma_eval/sf/layer*.py",
    "src/pharma_semantic/databricks/genie*.py",
    "src/pharma_semantic/databricks/tools.py",
    "src/pharma_semantic/neo4j/tool*.py",
    "src/pharma_semantic/shared/context_shape.py",
    "src/pharma_semantic/shared/tags_constraints.py",
    "src/pharma_semantic/shared/tool_contract.py",
    "eval/config/arms.yaml",
    "eval/config/tables*.json",
    "contracts/tables.json",
    "contracts/tools.md",
)


class QuestionFile(AnswerSchema):
    """The scorer's question file model, plus the fields the scan reads."""

    set_: Literal["dev", "eval"] = Field(alias="set")
    question: str
    reading: str
    dropped: bool = False


class CannotRunError(Exception):
    """The scan cannot run. Its one argument is the path."""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CannotRunError(path) from exc


def _question(path: Path) -> QuestionFile:
    try:
        return QuestionFile.model_validate(yaml.safe_load(_read(path)))
    except (yaml.YAMLError, ValidationError) as exc:
        raise CannotRunError(path) from exc


def _texts(q: QuestionFile) -> list[str]:
    """The question's texts of more than one word."""
    keys = [v for fact in q.answer_schema for v in _leaves(fact.key)]
    texts = (t.strip() for t in (q.question, q.reading, *keys))
    return [t for t in texts if len(t.split()) > 1]


def _tracked() -> list[str]:
    cmd = ["git", "ls-files", "-z", "--", *SCANNED]
    try:
        run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise CannotRunError(ROOT) from exc
    return sorted(filter(None, run.stdout.split("\0")))


def hits(folder: Path) -> list[str]:
    """The sorted `<qid> <path>` line of each scanned file that holds a term."""
    files = {p.stem: _question(p) for p in sorted(folder.glob("*.yaml"))}
    live = {qid: q for qid, q in files.items() if not q.dropped}
    scored = {qid: _texts(q) for qid, q in live.items() if q.set_ == "eval"}
    if not folder.is_dir() or not scored:
        raise CannotRunError(folder)
    dev = [t for q in live.values() if q.set_ == "dev" for t in _texts(q)]
    public = [*dev, *map(_read, PUBLIC)]
    public_shingles = set[tuple[str, ...]]().union(*map(_shingles, public))
    terms = {
        qid: (
            [t for t in texts if not any(_holds(p, t) for p in public)],
            set[tuple[str, ...]]().union(*map(_shingles, texts)) - public_shingles,
        )
        for qid, texts in scored.items()
    }
    found = []
    for rel in _tracked():
        text = _read(ROOT / rel)
        shingles = _shingles(text)
        found += [
            f"{qid} {rel}"
            for qid, (exact, held) in terms.items()
            if held & shingles or any(_holds(text, t) for t in exact)
        ]
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan the layers for scored text.")
    parser.add_argument("--schemas", type=Path, required=True)
    try:
        found = hits(parser.parse_args(argv).schemas)
    except CannotRunError as exc:
        print(f"cannot run: {exc.args[0]}", file=sys.stderr)
        return 2
    if found:
        print("\n".join(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
