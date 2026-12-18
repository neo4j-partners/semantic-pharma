"""The Cypher statements of the layer, kept as reviewed files in ``semantic/neo4j/``.

Each file holds named statements. A line ``// name: <name>`` starts a statement,
and the statement runs to the next such line. Values always travel as parameters.
The load fills only the label slots of ``load.cypher``, with labels from the model's
label-to-key map. Every file is written by hand.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

_BUNDLED_QUERIES = Path(__file__).with_name("_queries")
CYPHER_DIR = (
    _BUNDLED_QUERIES
    if _BUNDLED_QUERIES.is_dir()
    else Path(__file__).resolve().parents[3] / "semantic" / "neo4j"
)
SCHEMA_FILE = "schema.cypher"
LOAD_FILE = "load.cypher"
TOOLS_FILE = "tools.cypher"
CHECKS_FILE = "checks.cypher"
SNAPSHOT_FILE = "snapshot.cypher"
QUERY_FILES = (SCHEMA_FILE, LOAD_FILE, TOOLS_FILE, CHECKS_FILE, SNAPSHOT_FILE)

SUPERSEDED_CONSTRAINTS: tuple[str, ...] = (
    "concept_name_key",
    "data_product_name_key",
    "concept_id_unique",
    "data_product_id_unique",
)
"""Constraint names that earlier schemas created and the current one replaces.

Concept and DataProduct were once keyed by ``name``, with ``id`` as a unique
property. A database built then still holds these names, and ``CREATE CONSTRAINT
... IF NOT EXISTS`` skips a new constraint when an equivalent one exists under
another name. The schema therefore drops each of these first. No current
constraint may reuse one of these names."""

_NAME_LINE = re.compile(r"^// name: (\S+)\s*$")
_CONSTRAINT = "constraint_"


class CypherFileError(ValueError):
    """A Cypher file is missing, has a duplicate name or lacks a statement."""


def parse_named(text: str, where: str) -> dict[str, str]:
    """Split a file into ``{name: statement}``.

    Lines before the first name are a header. Comment lines at the start and end
    of a statement document it in the file and are left out of the statement, so
    every statement starts with ``CYPHER 25``.
    """
    out: dict[str, str] = {}
    name: str | None = None
    body: list[str] = []

    def flush() -> None:
        if name is None:
            return
        lines = [line.rstrip() for line in body]
        while lines and (not lines[0].strip() or lines[0].lstrip().startswith("//")):
            lines.pop(0)
        while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("//")):
            lines.pop()
        statement = "\n".join(lines)
        if not statement:
            raise CypherFileError(f"{where}: statement {name} is empty")
        out[name] = statement

    for line in text.splitlines():
        if match := _NAME_LINE.match(line):
            flush()
            name = match.group(1)
            if name in out:
                raise CypherFileError(f"{where}: duplicate statement {name}")
            body = []
        elif name is not None:
            body.append(line)
    flush()
    return out


@cache
def load_file(file: str, root: Path = CYPHER_DIR) -> dict[str, str]:
    path = root / file
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise CypherFileError(f"missing Cypher file {exc.filename}") from exc
    return parse_named(text, str(path))


def query(file: str, name: str, root: Path = CYPHER_DIR) -> str:
    statements = load_file(file, root)
    try:
        return statements[name]
    except KeyError as exc:
        raise CypherFileError(f"{file}: no statement named {name}") from exc


def all_statements(root: Path = CYPHER_DIR) -> dict[tuple[str, str], str]:
    return {
        (file, name): text
        for file in QUERY_FILES
        for name, text in load_file(file, root).items()
    }


def constraint_names() -> list[str]:
    """The name of every constraint the schema creates, in schema order."""
    return [
        name.removeprefix(_CONSTRAINT)
        for name in load_file(SCHEMA_FILE)
        if name.startswith(_CONSTRAINT)
    ]
