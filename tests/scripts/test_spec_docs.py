"""Behavior of scripts/questions/spec_docs.py, the business spec and data dictionary."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from pharma_data.generate import generate
from pharma_data.spec import TABLES
from pharma_semantic.shared.knowledge import (
    REPO_KNOWLEDGE_DIR,
    KnowledgeBase,
    load_knowledge,
)
from pharma_semantic.shared.manifest import Manifest, load_manifest

_ROOT = Path(__file__).resolve().parents[2]
_SPEC = _ROOT / "docs" / "questions" / "business-spec.md"
_DICTIONARY = _ROOT / "docs" / "questions" / "data-dictionary.md"


def _load() -> ModuleType:
    path = _ROOT / "scripts" / "questions" / "spec_docs.py"
    spec = importlib.util.spec_from_file_location("questions_spec_docs", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


docs = _load()


@pytest.fixture(scope="session")
def kb() -> KnowledgeBase:
    return load_knowledge(REPO_KNOWLEDGE_DIR)


@pytest.fixture(scope="session")
def manifest(tmp_path_factory: pytest.TempPathFactory) -> Manifest:
    out = tmp_path_factory.mktemp("seed42")
    generate(42, out)
    return load_manifest(out / "manifest.json")


def _fresh(rendered: str, committed: Path, tmp_path: Path) -> None:
    out = tmp_path / committed.name
    out.write_text(rendered, encoding="utf-8")
    assert committed.exists(), f"{committed} is missing; the render is at {out}"
    assert committed.read_text(encoding="utf-8") == rendered, (
        f"{committed} is stale; the render is at {out}"
    )


def test_business_spec_is_fresh(kb: KnowledgeBase, tmp_path: Path) -> None:
    _fresh(docs.business_spec(kb), _SPEC, tmp_path)


def test_data_dictionary_is_fresh(manifest: Manifest, tmp_path: Path) -> None:
    _fresh(docs.data_dictionary(manifest), _DICTIONARY, tmp_path)


# Each item's own rendered line start. A trailing newline marks a whole line.
_ITEMS: dict[str, Callable[[KnowledgeBase], Iterator[str]]] = {
    "concept": lambda kb: (f"- **{c.name}:**" for c in kb.concepts),
    "metric": lambda kb: (f"#### {m}\n" for m in kb.metrics()),
    "business rule": lambda kb: (f"### {r.id}:" for r in kb.business_rules),
    "policy": lambda kb: (f"### {p.id}:" for p in kb.policies),
    "join path": lambda kb: (f"### {j.name}\n" for j in kb.join_paths),
    "table status": lambda kb: (
        f"| `{docs.author_name(t.table)}` |" for t in kb.table_status
    ),
    "role": lambda kb: (f"| {r.name} |" for r in kb.roles),
    "data product": lambda kb: (f"### {d.name}\n" for d in kb.data_products),
}


@pytest.mark.parametrize("kind", _ITEMS)
def test_spec_covers_every_item(kb: KnowledgeBase, kind: str) -> None:
    spec = docs.business_spec(kb)
    missing = [line for line in _ITEMS[kind](kb) if f"\n{line}" not in spec]
    assert not missing, f"{kind} items missing from the spec: {missing}"


def _section(text: str, heading: str) -> str:
    return text.split(f"\n{heading}\n", 1)[1].split("\n#", 1)[0]


def test_system_of_record_names_platform_and_status(kb: KnowledgeBase) -> None:
    spec = docs.business_spec(kb)
    demand = _section(spec, "### Commercial Demand")
    supply = _section(spec, "### Supply Network")
    status = _section(spec, "## Deprecated and sandbox tables")
    assert "| `pharma_demo.raw_3p.rxt_wkly` | databricks |" in demand
    assert "| `supply_demo.dbo.material` | fabric |" in supply
    row = next(r for r in status.splitlines() if "clmlns_adj_bkp_2025" in r)
    assert row.startswith("| `pharma_demo.raw_3p.clmlns_adj_bkp_2025` | deprecated |")
    assert "stale copy of 2025 claims" in row
    assert row.endswith("| `pharma_demo.raw_3p.clmlns_adj` |")


def test_table_names_are_qualified_and_lower_case(
    kb: KnowledgeBase, manifest: Manifest
) -> None:
    columns = {c.name.lower() for t in TABLES for c in t.columns}
    for text in (docs.business_spec(kb), docs.data_dictionary(manifest)):
        assert "${" not in text
        for t in TABLES:
            author = docs.author_name(f"{t.namespace}.{t.name}")
            full = rf"(?<![\w.]){re.escape(t.namespace)}\.{t.name}(?!\w)"
            for match in re.finditer(full, text, re.IGNORECASE):
                name = match[0]
                assert name == author, name
                assert name == name.lower(), name
                assert name.startswith(("pharma_demo.", "supply_demo.dbo.")), name
            bare = [
                rf"(?<![\w.]){t.schema}\.{t.name}(?!\w)",
                rf"(?<![\w.]){t.name}\.\w",
            ]
            if "_" in t.name and t.name.lower() not in columns:
                bare.append(rf"(?<![\w.]){t.name}(?![\w.])")
            for pattern in bare:
                assert not re.search(pattern, text, re.IGNORECASE), (author, pattern)


# A bracketed cite list such as [T1, T5], [D1, MS], [GA Q9] or [T7, KL-only].
_CITE = re.compile(
    r"\[[A-Z]{1,4}\d*(?:-[a-z]+)?(?: [A-Z]+\d+)?"
    r"(?:, ?[A-Z]{1,4}\d*(?:-[a-z]+)?(?: [A-Z]+\d+)?)*\]"
)
_PATHS = ("knowledge-layer-results", "~/projects", "transcripts/", ".jsonl")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w]|\.\d)")


def _values(node: object) -> Iterator[object]:
    if isinstance(node, dict):
        for item in node.values():
            yield from _values(item)
    elif isinstance(node, list):
        for item in node:
            yield from _values(item)
    else:
        yield node


def _counts(value: Decimal) -> bool:
    if value != value.to_integral_value():
        return True
    return len(value.as_tuple().digits) >= 4 and not 1900 <= value <= 2100


def test_docs_leak_no_b1_question_or_key() -> None:
    """Fail on any B1 question id, evidence cite, sibling or transcript path, or
    B1 number key value in the committed docs.

    Ids come from eval/questions/*.yaml and match as whole words,
    case-insensitive. Key values are the answers in
    eval/golden/golden_answers.json and holdout_answers.json. A number counts
    when it has a fractional part or 4 or more significant digits, matched as a
    whole token, except a whole number from 1900 to 2100.

    String key values are not checked. Every string answer is a name that the
    knowledge YAML or the manifest defines, the docs render only from those two,
    and the authors need that vocabulary to write questions.
    """
    ids = {
        q["id"]
        for path in sorted((_ROOT / "eval" / "questions").glob("*.yaml"))
        for q in yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
    }
    numbers: set[Decimal] = set()
    for name in ("golden_answers.json", "holdout_answers.json"):
        raw = json.loads((_ROOT / "eval" / "golden" / name).read_text(encoding="utf-8"))
        for value in _values([a["answer"] for a in raw["answers"].values()]):
            if isinstance(value, int | float) and not isinstance(value, bool):
                numbers.add(abs(Decimal(str(value))).normalize())
    numbers = {n for n in numbers if _counts(n)}
    words = [re.compile(rf"(?<!\w){re.escape(i)}(?!\w)", re.IGNORECASE) for i in ids]
    hits = []
    for path in (_SPEC, _DICTIONARY):
        for line in path.read_text(encoding="utf-8").splitlines():
            found = [m[0] for w in words if (m := w.search(line))]
            found += [m[0] for m in _CITE.finditer(line)]
            found += [p for p in _PATHS if p in line]
            found += [
                m[0]
                for m in _NUMBER.finditer(line)
                if Decimal(m[0]).normalize() in numbers
            ]
            hits += [
                f"{path.name}: {value!r} in {line.strip()[:120]!r}" for value in found
            ]
    assert not hits, "\n".join(hits)
