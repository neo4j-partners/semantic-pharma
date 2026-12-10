"""Draw the hard eval questions that the second model runs.

Usage: uv run python scripts/questions/second_draw.py <run folder> <seed> < /dev/null

Only the benchmark owner runs it. It reads every <run folder>/schemas/*.yaml, the byte
copies of the author files. The pool is the files with set: eval, difficulty:
hard and no dropped: true.

The draw sorts the pool by id and shuffles it with random.Random(seed). It
walks the shuffled list and takes each question whose skill it has not yet
taken, until it has 5. It prints the 5 ids in id order, one per line, and
exits 0. The same folder and seed always give the same ids.

It exits 1 with one line when the pool has fewer than 5 skills, or when a file
does not load or lacks a field. That line never holds a question's text, key
or SQL.
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import yaml

DRAW = 5


class DrawError(Exception):
    """A failed check, as one line."""


def pool(run: Path) -> dict[str, str]:
    """The skill of each hard eval question that is not dropped, by id."""
    skills: dict[str, str] = {}
    for path in sorted((run / "schemas").glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            qid, skill = str(data["id"]), str(data["skill"])
            wanted = data["set"] == "eval" and data["difficulty"] == "hard"
        except (yaml.YAMLError, KeyError, TypeError) as exc:
            raise DrawError(f"{path.relative_to(run)}: does not load") from exc
        if wanted and not data.get("dropped"):
            skills[qid] = skill
    return skills


def draw(skills: dict[str, str], seed: int) -> list[str]:
    """At most one id per skill, DRAW of them, in id order."""
    count = len(set(skills.values()))
    if count < DRAW:
        raise DrawError(f"pool has {count} skills, the draw needs {DRAW}")
    order = sorted(skills)
    random.Random(seed).shuffle(order)  # noqa: S311
    taken: dict[str, str] = {}
    for qid in order:
        taken.setdefault(skills[qid], qid)
        if len(taken) == DRAW:
            break
    return sorted(taken.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draw the second model's questions.")
    parser.add_argument("run", type=Path, help="the sealed run folder")
    parser.add_argument("seed", type=int, help="the draw seed")
    args = parser.parse_args(argv)
    try:
        ids = draw(pool(args.run), args.seed)
    except DrawError as exc:
        print(exc)
        return 1
    print("\n".join(ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
