"""D's metric views compile from the shared metric specs (contract P3,
dbx-layer.md rule 3): D holds no spec of its own."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from pharma_semantic.databricks import metric_views
from pharma_semantic.databricks.common import CompileError
from pharma_semantic.databricks.context import BuildContext, load_context
from pharma_semantic.databricks.metric_specs import UC_FORMATS
from pharma_semantic.databricks.metric_views import compile_metric_views
from pharma_semantic.shared.knowledge import (
    DEFAULT_KNOWLEDGE_DIR,
    KnowledgeError,
    load_knowledge,
)
from pharma_semantic.shared.metric_specs import (
    AS_OF,
    MetricFormat,
    load_metric_specs,
)

from ..conftest import FIXTURES

SPEC_FILE = "metric_specs.yaml"


def test_each_metric_view_is_its_shared_spec(ctx: BuildContext) -> None:
    specs = load_metric_specs(ctx.as_of)
    views = compile_metric_views(ctx)
    assert [v.name for v in views] == [
        m.name for model in ctx.kb.semantic_models for m in model.metrics
    ]
    for view in views:
        spec, d = specs[view.name], view.definition
        assert d["source"] == spec.source, view.name
        assert d["fields"] == [
            {
                "name": f.name,
                "expr": f.expr,
                **({"comment": f.comment} if f.comment else {}),
                "display_name": f.display_name,
                **({"synonyms": list(f.synonyms)} if f.synonyms else {}),
            }
            for f in spec.dimensions
        ], view.name
        measure = d["measures"][0]
        assert measure["display_name"] == spec.display_name
        assert measure["format"] == UC_FORMATS[spec.format]
        assert measure.get("synonyms", []) == list(spec.synonyms)
        assert view.notes == spec.notes
        assert spec.usage in d["comment"], view.name


def test_every_format_has_a_uc_format() -> None:
    assert set(UC_FORMATS) == set(MetricFormat)
    assert UC_FORMATS[MetricFormat.PERCENT]["type"] == "percentage"
    assert UC_FORMATS[MetricFormat.COUNT]["decimal_places"]["places"] == 0


def test_a_shared_spec_change_reaches_the_metric_view(tmp_path: Path) -> None:
    knowledge = tmp_path / "knowledge"
    shutil.copytree(
        DEFAULT_KNOWLEDGE_DIR, knowledge, ignore=shutil.ignore_patterns("reference")
    )
    spec_file = knowledge / SPEC_FILE
    text = spec_file.read_text()
    assert "display_name: Paid rate\n" in text
    spec_file.write_text(text.replace("display_name: Paid rate\n", "display_name: X\n"))
    ctx = load_context(FIXTURES / "manifest.json", knowledge, FIXTURES)
    view = next(v for v in compile_metric_views(ctx) if v.name == "paid_rate")
    assert view.definition["measures"][0]["display_name"] == "X"


def test_every_ratified_metric_has_one_spec() -> None:
    links = load_knowledge().metric_links
    specs = load_metric_specs("2026-09-30")
    assert {m.name for m in links if m.status == "ratified"} <= set(specs)
    assert set(specs) <= {m.name for m in links}


def test_each_metric_view_s_measure_and_filter_are_its_spec_s(
    ctx: BuildContext,
) -> None:
    """dbx-layer-3 review NIT 3: the name says what the test checks now."""
    specs = load_metric_specs(ctx.as_of)
    views = compile_metric_views(ctx)
    assert {v.name for v in views} == set(specs)
    for view in views:
        assert specs[view.name].measure == view.definition["measures"][0]["expr"]
        assert specs[view.name].filter == view.definition.get("filter"), view.name


def test_a_metric_with_no_shared_spec_raises(
    ctx: BuildContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dbx-layer-3 review NIT 3: D compiles no metric view of its own."""
    specs = load_metric_specs(ctx.as_of)
    del specs["paid_rate"]
    monkeypatch.setattr(metric_views, "load_metric_specs", lambda *_: specs)
    with pytest.raises(CompileError, match="metric paid_rate has no shared spec"):
        compile_metric_views(ctx)


def test_the_specs_load_at_another_as_of_date() -> None:
    """dbx-layer-3 review NIT 2: a second as_of date takes the place of each
    ``${AS_OF}``, and no placeholder is left."""
    texts = [
        text
        for spec in load_metric_specs("2025-12-31").values()
        for text in (spec.source, spec.usage, *spec.notes)
    ]
    assert not any(AS_OF in text for text in texts)
    joined = "\n".join(texts)
    assert "DATE_SUB(DATE'2025-12-31', 28) AND s.ship_dt <= DATE'2025-12-31'" in joined
    assert "in the 28 days to 2025-12-31." in joined
    assert "as-of date 2025-12-31, not today." in joined


def test_every_spec_has_a_measure_and_late_ship_rate_counts_closed_pos() -> None:
    specs = load_metric_specs("2026-09-30")
    assert all(s.measure for s in specs.values())
    late = specs["late_ship_rate"]
    assert late.filter == "STATUS = 'CLOSED'"
    assert late.measure == (
        "AVG(CASE WHEN ACTUAL_SHIP_DT > PROMISED_SHIP_DT THEN 1.0 ELSE 0 END)"
    )


def test_each_spec_carries_its_metric_link_status() -> None:
    links = {m.name: m.status for m in load_knowledge().metric_links}
    specs = load_metric_specs("2026-09-30")
    assert specs["paid_rate_rep_v1"].status == "unratified"
    assert {n: s.status for n, s in specs.items()} == {n: links[n] for n in specs}


def test_the_declared_filter_columns_are_the_dimensions() -> None:
    for spec in load_metric_specs("2026-09-30").values():
        names = tuple(d.name for d in spec.dimensions)
        assert spec.filter_columns == names
        assert len(set(names)) == len(names), spec.name


def test_a_bad_spec_file_raises(tmp_path: Path) -> None:
    with pytest.raises(KnowledgeError, match="missing knowledge file"):
        load_metric_specs("2026-09-30", tmp_path)
    text = (DEFAULT_KNOWLEDGE_DIR / SPEC_FILE).read_text()
    (tmp_path / SPEC_FILE).write_text(text.replace("display_name:", "label:", 1))
    with pytest.raises(KnowledgeError, match=SPEC_FILE):
        load_metric_specs("2026-09-30", tmp_path)


def test_a_spec_with_no_measure_and_no_knowledge_metric_raises(tmp_path: Path) -> None:
    for name in (SPEC_FILE, "semantic_model.yaml", "metric_links.yaml"):
        text = (DEFAULT_KNOWLEDGE_DIR / name).read_text()
        (tmp_path / name).write_text(text.replace("  paid_rate:\n", "  no_metric:\n"))
    with pytest.raises(KnowledgeError, match="no_metric"):
        load_metric_specs("2026-09-30", tmp_path)
