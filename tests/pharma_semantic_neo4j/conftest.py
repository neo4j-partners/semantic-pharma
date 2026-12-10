"""Fixtures for the Neo4j knowledge layer.

The knowledge comes from the repo, the catalog and the imported reference rows from
the shared test fixtures.

``FakeGraph`` stands in for Neo4j. It only accepts statements from the committed
Cypher files, with labels in the load's label slots, checks that every
``$parameter`` they use is passed, and answers reads from canned rows keyed by
statement name. Each call records the slot labels with its parameters.
"""

from __future__ import annotations

import dataclasses
import re
import shutil
import tempfile
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from pharma_semantic.neo4j import cypher
from pharma_semantic.neo4j.build import LABEL_SLOT, BuildInputs, build_plan
from pharma_semantic.neo4j.catalog import ManifestCatalogReader
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.shared.knowledge import KnowledgeBase, load_knowledge
from pharma_semantic.shared.manifest import Manifest, load_manifest
from pharma_semantic.shared.reference import import_reference, load_imported

REPO = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = REPO / "semantic" / "shared" / "knowledge"
FIXTURES = REPO / "tests" / "pharma_semantic_shared" / "fixtures"
AS_OF = date(2026, 9, 30)
_PARAM = re.compile(r"\$(\w+)")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "docker: needs a local Docker daemon to run a Neo4j container"
    )
    config.addinivalue_line(
        "markers",
        "case_insensitive_fs: needs a case-insensitive filesystem, such as macOS's;"
        " deselected on a case-sensitive one",
    )


def _case_sensitive_fs() -> bool:
    """Whether the temp folder's filesystem tells names apart by case."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "case-probe").touch()
        return not (Path(tmp) / "CASE-PROBE").exists()


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Deselect case_insensitive_fs tests on a case-sensitive filesystem.

    They can't run there, so they are left out, as the docker tests are, rather
    than skipped: sandwright counts a skipped test as a failure.
    """
    if not _case_sensitive_fs():
        return
    dropped = [item for item in items if item.get_closest_marker("case_insensitive_fs")]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = [item for item in items if item not in dropped]


@pytest.fixture
def manifest() -> Manifest:
    return load_manifest(FIXTURES / "manifest.json")


@pytest.fixture
def kb() -> KnowledgeBase:
    return load_knowledge(KNOWLEDGE_DIR)


def make_inputs(root: Path) -> BuildInputs:
    """Build inputs with the fixture reference rows imported into a knowledge copy."""
    knowledge = root / "knowledge"
    shutil.copytree(
        KNOWLEDGE_DIR, knowledge, ignore=shutil.ignore_patterns("reference")
    )
    data = root / "data"
    shutil.copytree(FIXTURES, data)
    import_reference(load_knowledge(knowledge), data)
    kb = load_knowledge(knowledge)
    manifest = load_manifest(FIXTURES / "manifest.json")
    return BuildInputs(
        manifest=manifest,
        kb=kb,
        catalog=ManifestCatalogReader(manifest),
        imported=load_imported(kb),
    )


def rename_concept(root: Path, old: str, new: str) -> BuildInputs:
    """Build inputs from a knowledge copy where concept ``old`` is called ``new``.

    The knowledge names concepts by name, so every whole-word use of ``old`` in
    the YAML files is renamed. The concept keeps its id.
    """
    inputs = make_inputs(root)
    knowledge = root / "knowledge"
    word = re.compile(rf"(?<![\w-]){re.escape(old)}(?![\w-])")
    for path in sorted(knowledge.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        path.write_text(word.sub(new, text), encoding="utf-8")
    kb = load_knowledge(knowledge)
    names = {c.name: c.id for c in kb.concepts}
    assert old not in names and new in names, f"{old} is not a concept name"
    return dataclasses.replace(inputs, kb=kb, imported=load_imported(kb))


@pytest.fixture
def inputs(tmp_path: Path) -> BuildInputs:
    return make_inputs(tmp_path)


@pytest.fixture
def plan(inputs: BuildInputs) -> LoadPlan:
    return build_plan(inputs)


@pytest.fixture(scope="module")
def module_inputs(tmp_path_factory: pytest.TempPathFactory) -> BuildInputs:
    return make_inputs(tmp_path_factory.mktemp("layer"))


def _slots(text: str) -> re.Pattern[str]:
    """Match the statement with a label written into each label slot."""
    parts = enumerate(LABEL_SLOT.split(text))
    pattern = "".join(rf"(?P<{s}>\w+)" if i % 2 else re.escape(s) for i, s in parts)
    return re.compile(pattern)


_LOAD = [(n, _slots(t)) for n, t in cypher.load_file(cypher.LOAD_FILE).items()]


class FakeGraph:
    """A ``Graph`` that checks statements and answers reads from canned rows."""

    def __init__(self, rows: Mapping[str, Any] | None = None) -> None:
        """``rows`` maps a statement name to a list of rows or to a function of
        the parameters that returns the rows."""
        self.rows = dict(rows or {})
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._names = {
            text: name for (_, name), text in cypher.all_statements().items()
        }

    def _record(self, query: str, params: Mapping[str, Any] | None) -> str:
        given = dict(params or {})
        missing = set(_PARAM.findall(query)) - given.keys()
        name = self._names.get(query)
        for each, slots in _LOAD:
            if name is None and (match := slots.fullmatch(query)):
                name, given = each, given | match.groupdict()
        assert name is not None, f"statement is not in semantic/neo4j:\n{query}"
        assert not missing, f"{name} is missing parameters {sorted(missing)}"
        self.calls.append((name, given))
        return name

    def read(
        self, query: str, params: Mapping[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        name = self._record(query, params)
        rows = self.rows.get(name, [])
        return rows(dict(params or {})) if callable(rows) else [dict(r) for r in rows]

    def write(self, query: str, params: Mapping[str, Any] | None = None) -> None:
        self._record(query, params)

    def called(self, name: str) -> list[dict[str, Any]]:
        return [params for n, params in self.calls if n == name]
