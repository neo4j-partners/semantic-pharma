"""docs/b3/briefs/n-pin-inputs.md: a knowledge byte N uses moves D's pin (seq M2)."""

from __future__ import annotations

import shutil
from pathlib import Path

from pharma_semantic.databricks.compile import compile_all
from pharma_semantic.databricks.context import load_context
from pharma_semantic.databricks.snapshot import snapshot_dir
from pharma_semantic.neo4j.build import BuildInputs, build_plan
from pharma_semantic.neo4j.catalog import ManifestCatalogReader
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.manifest import load_manifest
from pharma_semantic.shared.reference import load_imported

MEASURE = "THEN trx_qty ELSE 0 END) / NULLIF(SUM(trx_qty), 0)"


def _n_plan(knowledge: Path, manifest: Path) -> LoadPlan:
    kb = load_knowledge(knowledge)
    m = load_manifest(manifest)
    return build_plan(BuildInputs(m, kb, ManifestCatalogReader(m), load_imported(kb)))


def test_a_metric_measure_byte_moves_both_the_n_plan_and_the_d_snapshot(
    root: Path, tmp_path: Path
) -> None:
    """seq M2. One byte in the trx_share_by_market measure moves both the N load
    plan and D's layer_snapshot."""
    data = root / "tests/pharma_semantic_shared/fixtures"
    manifest = data / "manifest.json"
    knowledge = tmp_path / "knowledge"
    shutil.copytree(root / "semantic/shared/knowledge", knowledge)

    def d_snapshot(name: str) -> str:
        out = tmp_path / name
        ctx = load_context(manifest, knowledge, data)
        compile_all(ctx, out, root / "eval/questions/dev.yaml")
        return str(snapshot_dir(out)["layer_snapshot"])

    before_n, before_d = _n_plan(knowledge, manifest), d_snapshot("before")
    specs = knowledge / "metric_specs.yaml"
    text = specs.read_text(encoding="utf-8")
    specs.write_text(text.replace(MEASURE, MEASURE.replace("0 END", "1 END")), "utf-8")
    assert _n_plan(knowledge, manifest) != before_n
    assert d_snapshot("after") != before_d
