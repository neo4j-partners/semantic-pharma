"""Certified queries: one hand-written SELECT per ``.sql`` file, read for both arms.

The leading ``--`` lines describe the query and the rest is its text, with each
input marked ``:<input>``. Arm D wraps the text in a UC function named after the
file. Arm N loads it as a node that reads the tables the text names.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from pharma_semantic.shared.knowledge import REPO_KNOWLEDGE_DIR
from pharma_semantic.shared.knowledge_schema import DATABASE_PLACEHOLDER

CERTIFIED_DIR = REPO_KNOWLEDGE_DIR.parent / "certified"


class CertifiedQueryError(ValueError):
    """The folder holds no query file, or a file does not parse."""


@dataclass(frozen=True)
class CertifiedQuery:
    name: str
    """The file stem."""
    description: str
    text: str
    """The SELECT with its ``:<input>`` markers kept."""
    inputs: tuple[str, ...]
    """The markers' names, each once, breadth first through the parse tree."""
    tables: tuple[str, ...]
    """The tables the text reads, without its CTE names, sorted."""


def read_certified(
    path: Path, *, dialect: str = "databricks", database: str | None = None
) -> CertifiedQuery:
    content = path.read_text(encoding="utf-8")
    if database:
        content = content.replace(DATABASE_PLACEHOLDER, database)
    lines = content.splitlines()
    header = list(itertools.takewhile(lambda line: line.startswith("--"), lines))
    text = "\n".join(lines[len(header) :]).strip()
    try:
        tree = sqlglot.parse_one(text, read=dialect)
    except (ParseError, TokenError) as exc:
        raise CertifiedQueryError(f"{path}: {exc}") from exc
    ctes = {cte.alias for cte in tree.find_all(exp.CTE)}
    tables = {
        ".".join(part for part in (t.catalog, t.db, t.name) if part)
        for t in tree.find_all(exp.Table)
        if t.catalog or t.name not in ctes
    }
    return CertifiedQuery(
        name=path.stem,
        description=" ".join(line.removeprefix("--").strip() for line in header),
        text=text,
        inputs=tuple(dict.fromkeys(p.name for p in tree.find_all(exp.Placeholder))),
        tables=tuple(sorted(tables)),
    )


def load_certified(
    folder: Path = CERTIFIED_DIR,
    *,
    dialect: str = "databricks",
    database: str | None = None,
) -> list[CertifiedQuery]:
    """Every certified query in ``folder``, by file name."""
    if not (files := sorted(folder.glob("*.sql"))):
        raise CertifiedQueryError(f"no certified query files in {folder}")
    return [read_certified(path, dialect=dialect, database=database) for path in files]
