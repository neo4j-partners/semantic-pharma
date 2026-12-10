"""The shared knowledge items the Genie space leaves out [S4].

Served means what the item parity test means for arm D: the item's key and its
main text appear in the space. That test's ITEMS give the whole item set. The
list reads the logical space, so the catalog names a compile uses do not change
it [genie-arm review SHOULD 1].
"""

from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from pharma_semantic.databricks import genie
from pharma_semantic.databricks.common import CompileError
from pharma_semantic.databricks.compile import compile_all
from pharma_semantic.databricks.context import BuildContext
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

from .conftest import COMMITTED, DEV_QUESTIONS
from .knowledge_parity.test_item_parity import (
    ITEMS,
    PARITY_DATA,
    _leaves,
    _lines,
    _uc,
)

BENCH = ResourceNames(
    data_catalog="bench_data",
    semantic_catalog="bench_semantic",
    foreign_catalog="bench_supply",
)


def _compile(ctx: BuildContext, out: Path, names: ResourceNames) -> genie.GenieBuild:
    """Compile with ``names`` and return the GenieBuild the compile made."""
    builds: list[genie.GenieBuild] = []
    build_space = genie.build_space

    def spy(*args: Any) -> genie.GenieBuild:  # noqa: ANN401
        builds.append(build_space(*args))
        return builds[-1]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(genie, "build_space", spy)
        compile_all(ctx, out, DEV_QUESTIONS, resources=names)
    (build,) = builds
    return build


@pytest.fixture(scope="module")
def build(
    ctx: BuildContext, tmp_path_factory: pytest.TempPathFactory
) -> genie.GenieBuild:
    return _compile(ctx, tmp_path_factory.mktemp("default"), DEFAULT_NAMES)


def _served(space: dict[str, Any]) -> set[str]:
    lines = _lines(_leaves(space))
    text = " ".join(lines)
    out = set()
    for item, needles in ITEMS.items():
        want = [_uc(v) for v in needles]
        if item.startswith("concept_relationships:"):
            ok = any(all(v in line for v in want) for line in lines)
        else:
            ok = all(v in text for v in want)
        if ok:
            out.add(item)
    return out


def test_dropped_plus_served_items_are_the_whole_item_set(
    ctx: BuildContext, build: genie.GenieBuild
) -> None:
    dropped = genie.dropped_items(ctx.kb, build)
    served = _served(build.space)
    assert dropped == sorted(dropped)
    assert not set(dropped) & served
    assert set(dropped) | served == ITEMS.keys()


def test_an_item_cut_from_the_space_is_listed(
    ctx: BuildContext, build: genie.GenieBuild
) -> None:
    cut = copy.deepcopy(build)
    cut.space["instructions"]["text_instructions"] = []
    # Only the space counts, not the build's notes about it.
    cut.trims = list(_leaves(build.space))
    rules = {f"business_rules:{r.id}" for r in ctx.kb.business_rules}
    assert not rules & set(genie.dropped_items(ctx.kb, build))
    assert rules <= set(genie.dropped_items(ctx.kb, cut))


def test_other_catalog_names_give_the_same_list(
    ctx: BuildContext, build: genie.GenieBuild, tmp_path: Path
) -> None:
    bench = _compile(ctx, tmp_path, BENCH)
    serialized = (tmp_path / "genie" / "serialized_space.json").read_text()
    assert "bench_data." in serialized, "the compile did not use the other names"
    assert genie.dropped_items(ctx.kb, bench) == genie.dropped_items(ctx.kb, build)


def test_a_repeated_item_key_raises(ctx: BuildContext, build: genie.GenieBuild) -> None:
    rules = ctx.kb.business_rules
    kb = dataclasses.replace(ctx.kb, business_rules=(*rules, rules[0]))
    with pytest.raises(CompileError, match=f"business_rules:{rules[0].id}"):
        genie.dropped_items(kb, build)


def test_main_text_matches_the_item_parity_file() -> None:
    assert PARITY_DATA.main_text == genie.MAIN_TEXT


def test_the_committed_report_lists_what_the_committed_space_drops(
    ctx: BuildContext, build: genie.GenieBuild
) -> None:
    """The committed compile used the default names, so its physical space is
    the logical one the function reads [S4]."""
    report = json.loads((COMMITTED / "compile_report.json").read_text())
    space = json.loads((COMMITTED / "genie" / "serialized_space.json").read_text())
    committed = dataclasses.replace(build, space=space)
    listed = report["genie"]["dropped_items"]
    assert listed == genie.dropped_items(ctx.kb, committed)
    assert len(listed) == len(genie.dropped_items(ctx.kb, build)) > 0
    markdown = (COMMITTED / "compile_report.md").read_text()
    assert f"{len(listed)} shared items are not in the space" in markdown


def test_a_report_under_other_names_lists_what_the_logical_space_drops(
    ctx: BuildContext, build: genie.GenieBuild, tmp_path: Path
) -> None:
    """The physical space would drop more under other names, because the item
    keys keep the default catalog names [dbx-layer-10 review NIT 1]."""
    _compile(ctx, tmp_path, BENCH)
    report = json.loads((tmp_path / "compile_report.json").read_text())
    assert len(report["genie"]["dropped_items"]) == 33
    assert len(genie.dropped_items(ctx.kb, build)) == 33
