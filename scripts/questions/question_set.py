"""Turn the two authors' sealed question files into the runner and scorer inputs.

Usage: uv run python scripts/questions/question_set.py <sealed root> < /dev/null

Only the benchmark owner runs it. It reads every *.yaml in
<root>/question-author/author/questions/ and <root>/codex/author/questions/.
It writes three things under <root>/run/ and removes every other file there:

- dev.yaml holds the questions with set: dev, as a C2 holdout file.
- scored.yaml holds the questions with set: eval, as a C2 holdout file.
- schemas/<id>.yaml is a byte-for-byte copy of each author file.

The two C2 files list their questions in id order. Each carries holdout: true,
version 1 and the as_of of data/manifest.json. A question with dropped: true
is left out of both C2 files but keeps its schema copy, because the scorer
reads only the ids a record names. Two runs on the same inputs write the same
bytes.

Before it ends it loads both C2 files back as holdout files and every schema
copy as an answer schema. It exits 0 and prints only the counts per file. It
exits 1 with one line that names the file when an author file does not load,
an id is in both author folders, a role is not a known role or a load back
fails. That line never holds a question's text, key or SQL.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import yaml

from pharma_eval.questions import QuestionSetError, load_questions
from pharma_eval.scoring.answer_schema import load_answer_schema
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.manifest import load_manifest
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data" / "manifest.json"
AUTHORS = ("question-author", "codex")
FILES = {"dev": "dev.yaml", "eval": "scored.yaml"}
VERSION = 1
# A C2 field and the author field it comes from.
FIELDS = {
    "id": "id",
    "category": "skill",
    "role": "role",
    "question": "question",
    "check": "reading",
    "platforms": "platforms",
    "purpose": "purpose",
}

Entry = dict[str, object]


class SetError(Exception):
    """A failed check, as one line that names the file."""


def gather(root: Path) -> tuple[dict[str, Path], dict[str, list[Entry]]]:
    """Each id's author file, and the C2 entries per run file in id order."""
    paths: dict[str, Path] = {}
    entries: dict[str, list[Entry]] = {name: [] for name in FILES.values()}
    for author in AUTHORS:
        for path in sorted((root / author / "author" / "questions").glob("*.yaml")):
            rel = path.relative_to(root)
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                qid = str(data["id"])
                entry = {c2: data[field] for c2, field in FIELDS.items()}
                name = FILES[data["set"]]
            except (yaml.YAMLError, KeyError, TypeError) as exc:
                raise SetError(f"{rel}: does not load") from exc
            if qid in paths:
                other = paths[qid].relative_to(root)
                raise SetError(f"{rel}: id {qid} is also in {other}")
            if entry["role"] not in Role:
                raise SetError(f"{rel}: role is not a Role")
            paths[qid] = path
            if not data.get("dropped"):
                entries[name].append(entry)
    for group in entries.values():
        group.sort(key=lambda entry: str(entry["id"]))
    return paths, entries


def write(
    run: Path, as_of: str, paths: dict[str, Path], entries: dict[str, list[Entry]]
) -> None:
    """Replace run/ with the C2 files and the schema copies."""
    if run.exists():
        shutil.rmtree(run)
    (run / "schemas").mkdir(parents=True)
    for name, group in entries.items():
        doc = {"holdout": True, "version": VERSION, "as_of": as_of, "questions": group}
        text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
        (run / name).write_text(text, encoding="utf-8")
    for qid, path in sorted(paths.items()):
        shutil.copyfile(path, run / "schemas" / f"{qid}.yaml")


def check(run: Path) -> list[str]:
    """The count line per file, after loading each file back."""
    lines = []
    for name in FILES.values():
        try:
            count = len(load_questions(run / name, holdout=True).questions)
        except QuestionSetError as exc:
            raise SetError(f"run/{name}: does not load") from exc
        lines.append(f"run/{name}: {count} questions")
    schemas = sorted((run / "schemas").glob("*.yaml"))
    for path in schemas:
        try:
            load_answer_schema(path)
        except ConfigError as exc:
            line = f"run/schemas/{path.name}: answer schema does not load"
            raise SetError(line) from exc
    return [*lines, f"run/schemas: {len(schemas)} files"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the run question files.")
    parser.add_argument("root", type=Path, help="the sealed root")
    root = parser.parse_args(argv).root
    try:
        paths, entries = gather(root)
        write(root / "run", load_manifest(MANIFEST).as_of, paths, entries)
        lines = check(root / "run")
    except SetError as exc:
        print(exc)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
