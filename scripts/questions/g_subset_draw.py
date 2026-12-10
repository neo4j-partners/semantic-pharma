"""Draw the 30 questions that arm G runs, plan Decision 7.

Usage: uv run python scripts/questions/g_subset_draw.py <run folder> <seed> < /dev/null

Only the driver runs it. It reads every <run folder>/schemas/*.yaml. The pool
is the files with set: eval and no dropped: true. Every file needs an id and a
set, and no id may be in two files. Only pool files need a skill_group, one of
raw-schema, Graph or Databricks.

For each group in that order, the draw sorts the group's ids, shuffles them
with random.Random(f"{seed}:{group}") and takes the first 10. It prints the 30
ids in id order, one per line, then one line `sha256 <hex>` of those lines
joined by newlines, and exits 0. The same folder and seed always give the same
ids.

It exits 1 with one line when a group has fewer than 10 questions, when an id
is in two files, when a pool file has no known skill_group, or when a file
cannot be read, does not load or lacks a field. That line never holds a
question's text, key or SQL.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import sys
from pathlib import Path

import yaml

GROUPS = ("raw-schema", "Graph", "Databricks")
PER_GROUP = 10


class DrawError(Exception):
    """A failed check, as one line."""


def pool(run: Path) -> dict[str, list[str]]:
    """The ids of the eval questions that are not dropped, by skill group."""
    groups: dict[str, list[str]] = {g: [] for g in GROUPS}
    seen: set[str] = set()
    for path in sorted((run / "schemas").glob("*.yaml")):
        name = path.relative_to(run)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            qid = str(data["id"])
            wanted = data["set"] == "eval" and not data.get("dropped")
            group = data["skill_group"] if wanted else None
        except (
            OSError,
            UnicodeDecodeError,
            yaml.YAMLError,
            KeyError,
            TypeError,
            AttributeError,
        ) as exc:
            raise DrawError(f"{name}: does not load") from exc
        if qid in seen:
            raise DrawError(f"id {qid} is in more than one file")
        seen.add(qid)
        if group is None:
            continue
        if not isinstance(group, str) or group not in groups:
            raise DrawError(f"{name}: has no known skill_group")
        groups[group].append(qid)
    return groups


def draw(groups: dict[str, list[str]], seed: int) -> list[str]:
    """PER_GROUP ids from each group, all in id order."""
    taken: list[str] = []
    for group in GROUPS:
        order = sorted(groups[group])
        if len(order) < PER_GROUP:
            raise DrawError(
                f"group {group} has {len(order)} questions, the draw needs {PER_GROUP}"
            )
        random.Random(f"{seed}:{group}").shuffle(order)  # noqa: S311
        taken += order[:PER_GROUP]
    return sorted(taken)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draw arm G's questions.")
    parser.add_argument("run", type=Path, help="the sealed run folder")
    parser.add_argument("seed", type=int, help="the draw seed")
    args = parser.parse_args(argv)
    try:
        ids = draw(pool(args.run), args.seed)
    except DrawError as exc:
        print(exc)
        return 1
    text = "\n".join(ids)
    print(text)
    print(f"sha256 {hashlib.sha256(text.encode()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
