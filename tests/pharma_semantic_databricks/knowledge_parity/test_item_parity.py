"""Every knowledge item reaches an arm D and an arm N tool output."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import fields
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

import pytest
import sqlglot
import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlglot import exp

from pharma_semantic.databricks import tools, uc_metadata
from pharma_semantic.databricks.common import CompileError, uc_table
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.neo4j.build import BuildInputs, build_plan
from pharma_semantic.neo4j.catalog import ManifestCatalogReader
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge import REPO_KNOWLEDGE_DIR, load_knowledge

from ..conftest import REPO
from ..test_tools import MANAGED, Ctx, FakeExecutor, Rows
from .conftest import NO_CONCEPT, ROLE

KEYS = ("id", "name", "table")
# A concept relationship has no id, name or table: its three fields are its key.
RELATIONSHIP_KEY = ("source", "type", "target")
NOT_EXPRESSIBLE = REPO / "semantic" / "shared" / "parity" / "not_expressible.yaml"
PARITY = Path(__file__).with_name("item_parity.yaml")
Arm = Literal["databricks", "neo4j"]
P1_ONLY = "catalog_tables"
"""D's agent reads this ref table only through P1, whose shared shaping drops
a table's comment when it has a curated description. Its rows count only once
D's P2 serves warehouse_comment (dbx-layer-8 review MUST 1)."""


class Gap(BaseModel):
    """A knowledge item that one platform has no place for."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    item: str
    platform: Arm
    reason: str = Field(pattern=r"^[^\n]+$")


class OpenGap(BaseModel):
    """Items a layer does not carry yet but could, by fnmatch pattern."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    pattern: str
    platform: Arm


class ItemParity(BaseModel):
    """The main text field of each kind of item, and the open gaps."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    main_text: dict[str, str]
    open_gaps: tuple[OpenGap, ...]


def _read(path: Path) -> object:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


PARITY_DATA = ItemParity.model_validate(_read(PARITY))
OPEN_GAPS = [(g.pattern, g.platform) for g in PARITY_DATA.open_gaps]
GAPS = TypeAdapter(list[Gap]).validate_python(_read(NOT_EXPRESSIBLE))


def _items() -> dict[str, tuple[str, ...]]:
    """Each item by ``<field>:<key>``, with the key and main text it must carry."""
    kb = load_knowledge(REPO_KNOWLEDGE_DIR)
    groups = {f.name: getattr(kb, f.name) for f in fields(kb) if f.name != "root"}
    groups["metrics"] = tuple(kb.metrics().values())
    assert groups.keys() == PARITY_DATA.main_text.keys()
    out = {}
    for kind, items in groups.items():
        for item in items:
            names = [a for a in KEYS if hasattr(item, a)][:1] or RELATIONSHIP_KEY
            key = [getattr(item, a) for a in names]
            text = getattr(item, PARITY_DATA.main_text[kind])
            needles = (" ".join(v.split()) for v in (*key, text) if v)
            out[f"{kind}:{' '.join(key)}"] = tuple(needles)
    return out


ITEMS = _items()
CASES = sorted(ITEMS.keys() | {g.item for g in GAPS} | {p for p, _ in OPEN_GAPS})


def _leaves(value: object) -> Iterator[str]:
    if isinstance(value, dict | list):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _leaves(v)
    elif value is not None:
        yield str(value)


def _lines(texts: Iterable[str]) -> tuple[str, ...]:
    """Each line of an arm's outputs, with its whitespace collapsed."""
    return tuple(" ".join(line.split()) for t in texts for line in t.splitlines())


@pytest.fixture(scope="module")
def d_hay(ctx: BuildContext, compiled: Path) -> tuple[str, ...]:
    """The UC docs, the metric views, the functions and reference sets, and
    uc_describe for each warehouse_metadata table (revision 3.3, "Table
    comments in P2"). Arm D has no Genie in B3, so the Genie space is not read.
    The reference load's strings count too as Databricks reads them, backslash
    escapes undone."""
    p2 = tools.DatabricksTools(FakeExecutor(Rows(["table_type"], [[MANAGED]])))
    tables = sorted({m.table for m in ctx.kb.warehouse_metadata})
    calls = [p2.uc_describe_object({"object": uc_table(t)}, Ctx()) for t in tables]
    assert all(c.error is None and c.result["found"] for c in calls)
    described = [v for c in calls for v in _leaves(c.result)]
    sql = compiled / "sql"
    files = [*(compiled / "metric_views").glob("*.yaml"), *sql.glob("60_*.sql")]
    rows = [v for r in uc_metadata.doc_rows(ctx) for v in r if v]
    raw = [p.read_text() for p in sorted(sql.glob("50_*.sql"))]
    load = [_without_p1_only(text) for text in raw]
    assert load != raw, f"the reference load has no ref.{P1_ONLY}"
    trees = (t for text in load for t in sqlglot.parse(text, "databricks"))
    loads = [s.this for t in trees if t for s in t.find_all(exp.Literal) if s.is_string]
    texts = (p.read_text() for p in files)
    return _lines([*rows, *loads, *load, *texts, *described])


def _without_p1_only(text: str) -> str:
    """The reference load without the P1_ONLY table's statements. The compile
    writes one statement per blank-line block."""
    blocks = text.split("\n\n")
    kept = [b for b in blocks if f"pharma_semantic.ref.{P1_ONLY} " not in b]
    assert len(blocks) - len(kept) in (0, 2), "expected one CREATE and one INSERT"
    return "\n\n".join(kept)


@pytest.fixture(scope="module")
def n_hay(ctx: BuildContext, arm_n: NeoTools) -> tuple[str, ...]:
    """Every get_context result, describe_object for each warehouse_metadata
    table (revision 3.3, "Item parity"), and the reference sets and rows the
    load writes, which get_reference serves."""
    names = [NO_CONCEPT, *(" ".join((c.name, *c.synonyms)) for c in ctx.kb.concepts)]
    calls = [arm_n.get_context({"question": q, "role": ROLE}) for q in names]
    tables = sorted({m.table for m in ctx.kb.warehouse_metadata})
    calls += [arm_n.describe_object({"object": t}) for t in tables]
    assert all(c.error is None for c in calls)
    catalog = ManifestCatalogReader(ctx.manifest)
    plan = build_plan(BuildInputs(ctx.manifest, ctx.kb, catalog, ctx.reference))
    rows = [*plan.node_rows("ReferenceSet"), *plan.node_rows("ReferenceRow")]
    return _lines([*(v for c in calls for v in _leaves(c.result)), *_leaves(rows)])


def _uc(value: str) -> str:
    try:
        return uc_table(value)
    except CompileError:
        return value


@pytest.fixture(scope="module")
def lost(d_hay: tuple[str, ...], n_hay: tuple[str, ...]) -> dict[str, set[str]]:
    """The platforms each item does not reach. A relationship needs one line."""
    hays = {"databricks": (d_hay, " ".join(d_hay)), "neo4j": (n_hay, " ".join(n_hay))}
    out: dict[str, set[str]] = {}
    for item, needles in ITEMS.items():
        out[item] = set()
        for arm, (lines, text) in hays.items():
            want = [_uc(v) for v in needles] if arm == "databricks" else needles
            if item.startswith("concept_relationships:"):
                ok = any(all(v in line for v in want) for line in lines)
            else:
                ok = all(v in text for v in want)
            out[item] |= set() if ok else {arm}
    return out


@pytest.mark.parametrize("case", CASES)
def test_every_item_reaches_both_arms_or_is_listed(
    case: str, lost: dict[str, set[str]]
) -> None:
    for pattern, arm in OPEN_GAPS:
        if pattern == case:
            hit = [i for i, m in lost.items() if fnmatchcase(i, pattern) and arm in m]
            assert hit, f"OPEN_GAPS pair ({pattern}, {arm}) matches no missing item"
    if "*" in case and case not in {g.item for g in GAPS}:
        return
    assert case in ITEMS, f"not_expressible.yaml lists an unknown item {case}"
    listed = {g.platform for g in GAPS if g.item == case}
    listed |= {arm for pattern, arm in OPEN_GAPS if fnmatchcase(case, pattern)}
    assert lost[case] == listed, f"misses {lost[case]}, listed {listed}"
