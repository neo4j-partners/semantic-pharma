"""D's layer snapshot covers its reference load and its tools functions [S5].

So a change to a store row, a join path or a certified query changes the
snapshot a run records, as a change to the metadata or the metric views does.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from pharma_semantic.databricks import functions
from pharma_semantic.databricks.common import MEMORY_SCHEMA, REF_SCHEMA
from pharma_semantic.databricks.compile import compile_all
from pharma_semantic.databricks.context import BuildContext, load_context
from pharma_semantic.databricks.function_definition import UcFunction
from pharma_semantic.databricks.snapshot import SQL_PARTS, snapshot_dir
from pharma_semantic.shared.errors import ConfigError
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR

from .conftest import COMMITTED, DEV_QUESTIONS, FIXTURES


def _snapshot(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((path / "snapshot.json").read_text())
    return data


def _moved(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    assert after["layer_snapshot"] != before["layer_snapshot"]
    return {k for k, v in after["parts"].items() if before["parts"][k] != v}


def test_the_sql_parts_are_the_reference_load_and_the_functions() -> None:
    assert SQL_PARTS == ("reference_load", "functions")
    assert set(SQL_PARTS) <= _snapshot(COMMITTED)["parts"].keys()


def test_a_changed_store_row_moves_the_snapshot(
    ctx: BuildContext, compiled: Path, tmp_path: Path
) -> None:
    first, *rest = ctx.reference["prior_decisions"]
    row = first | {"answer": first["answer"] + " Changed."}
    reference = ctx.reference | {"prior_decisions": [row, *rest]}
    compile_all(dataclasses.replace(ctx, reference=reference), tmp_path, DEV_QUESTIONS)
    assert _moved(_snapshot(compiled), _snapshot(tmp_path)) == {"reference_load"}


def test_a_changed_tools_function_body_moves_the_snapshot(
    ctx: BuildContext,
    compiled: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = functions.join_paths_function

    def changed(build: BuildContext) -> UcFunction:
        fn = built(build)
        return dataclasses.replace(fn, body=fn.body + "\nORDER BY 1")

    monkeypatch.setattr(functions, "join_paths_function", changed)
    compile_all(ctx, tmp_path, DEV_QUESTIONS)
    assert _moved(_snapshot(compiled), _snapshot(tmp_path)) == {"functions"}


def test_a_one_byte_change_in_the_context_store_body_moves_the_snapshot(
    ctx: BuildContext,
    compiled: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dbx-layer-10 review MUST 1: the store function 9b added is hashed too."""
    built = functions.context_store_function

    def changed() -> UcFunction:
        fn = built()
        return dataclasses.replace(fn, body=fn.body + " ")

    monkeypatch.setattr(functions, "context_store_function", changed)
    compile_all(ctx, tmp_path, DEV_QUESTIONS)
    assert _moved(_snapshot(compiled), _snapshot(tmp_path)) == {"functions"}


def test_a_one_byte_change_in_a_reference_load_file_moves_the_snapshot(
    compiled: Path, tmp_path: Path
) -> None:
    """dbx-layer-10 review MUST 1: a knowledge file, read through load_context."""
    knowledge = shutil.copytree(DEFAULT_KNOWLEDGE_DIR, tmp_path / "knowledge")
    rules = knowledge / "business_rules.yaml"
    text = rules.read_text()
    assert text.count("Accounts are served") == 1
    rules.write_text(text.replace("Accounts are served", "accounts are served"))
    changed = load_context(FIXTURES / "manifest.json", knowledge, FIXTURES)
    compile_all(changed, tmp_path / "out", DEV_QUESTIONS)
    assert "reference_load" in _moved(_snapshot(compiled), _snapshot(tmp_path / "out"))


def test_each_sql_part_hashes_every_statement_of_its_plan_section(
    compiled: Path, plan: dict[str, Any]
) -> None:
    """Hashed here without sql_parts, so a part that leaves a statement out
    fails (dbx-layer-10 review MUST 1)."""
    found = {
        part: [s["sql"] for s in plan["steps"] if s.get("section") == part]
        for part in SQL_PARTS
    }
    loads = "\n".join(found["reference_load"])
    assert "CREATE OR REPLACE TABLE" in loads
    assert f"{REF_SCHEMA}.certified_queries" in loads
    assert f"{MEMORY_SCHEMA}." in loads
    assert "context_store" in "\n".join(found["functions"])
    parts = _snapshot(compiled)["parts"]
    for part, sql in found.items():
        text = json.dumps(sql, separators=(",", ":"), ensure_ascii=False)
        assert parts[part] == hashlib.sha256(text.encode()).hexdigest(), part


def _change_a_function(out: Path) -> None:
    plan = json.loads((out / "deploy_plan.json").read_text())
    step = next(s for s in plan["steps"] if s.get("section") == "functions")
    step["sql"] += "\n"
    (out / "deploy_plan.json").write_text(json.dumps(plan))


def test_snapshot_dir_hashes_the_sql_parts_from_the_plan(
    compiled: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    shutil.copytree(compiled, out)
    assert snapshot_dir(out) == _snapshot(compiled)
    (out / "snapshot.json").unlink()
    _change_a_function(out)
    assert _moved(_snapshot(compiled), snapshot_dir(out)) == {"functions"}


def test_a_plan_that_disagrees_with_the_record_raises(
    compiled: Path, tmp_path: Path
) -> None:
    """A git-ignored plan left by an older compile does not beat the committed
    record (dbx-layer-10 review SHOULD 1)."""
    out = tmp_path / "out"
    shutil.copytree(compiled, out)
    _change_a_function(out)
    with pytest.raises(ConfigError, match=r"deploy_plan\.json"):
        snapshot_dir(out)


def test_without_a_plan_snapshot_dir_takes_the_recorded_sql_parts(
    compiled: Path, tmp_path: Path
) -> None:
    """The committed layer has no plan, which is git-ignored. Its SQL parts are
    the recorded ones, which test_committed_compile ties to a fresh compile."""
    out = tmp_path / "out"
    shutil.copytree(compiled, out)
    (out / "deploy_plan.json").unlink()
    assert snapshot_dir(out) == _snapshot(compiled)
    recorded = _snapshot(compiled)
    del recorded["parts"]["functions"]
    (out / "snapshot.json").write_text(json.dumps(recorded))
    with pytest.raises(ConfigError, match="functions"):
        snapshot_dir(out)
