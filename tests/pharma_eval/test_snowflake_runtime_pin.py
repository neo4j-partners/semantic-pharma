"""Pin the Snowflake inputs an arm reads at run time (snowflake.md step 5.2a)."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

SNOWFLAKE_GLOBS = (
    "eval/config/tables.snowflake.json",
    "semantic/shared/knowledge/snowflake/*.yaml",
)
SNOWFLAKE_FILES = (
    "eval/config/tables.snowflake.json",
    "semantic/shared/knowledge/snowflake/domain.yaml",
    "semantic/shared/knowledge/snowflake/join_paths.yaml",
    "semantic/shared/knowledge/snowflake/metric_specs.yaml",
    "semantic/shared/knowledge/snowflake/platforms.yaml",
    "semantic/shared/knowledge/snowflake/semantic_model.yaml",
)
# SNOWFLAKE_RUNTIME_LAYER pins the Snowflake knowledge overlays and the
# Snowflake table catalog, framed as RUNTIME_LAYER frames its files.
# RUNTIME_LAYER does not cover them. A change to any of these files needs a
# new pin, set before the MVP pilot runs on it.
SNOWFLAKE_RUNTIME_LAYER = (
    "b29b66c1a3e7b1cbc4f590181fe37618563071f4cc2c4c227fe5ba9f994ee1c1"
)


def snowflake_files(root: Path) -> list[str]:
    """The sorted repo paths SNOWFLAKE_GLOBS match."""
    paths = (
        p.relative_to(root).as_posix() for g in SNOWFLAKE_GLOBS for p in root.glob(g)
    )
    return sorted(set(paths))


def _digest(root: Path, files: list[str]) -> str:
    """Each file as its repo path, a zero byte, its bytes and a zero byte."""
    digest = hashlib.sha256()
    for rel in files:
        data = (root / rel).read_bytes()
        assert b"\0" not in data, rel
        digest.update(rel.encode() + b"\0" + data + b"\0")
    return digest.hexdigest()


def test_the_snowflake_runtime_inputs_are_pinned(root: Path) -> None:
    assert _digest(root, snowflake_files(root)) == SNOWFLAKE_RUNTIME_LAYER


def test_the_snowflake_globs_find_every_covered_file(root: Path) -> None:
    assert snowflake_files(root) == list(SNOWFLAKE_FILES)


def test_a_changed_or_missing_file_breaks_the_pin(root: Path, tmp_path: Path) -> None:
    for rel in SNOWFLAKE_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, tmp_path / rel)
    pinned = _digest(tmp_path, snowflake_files(tmp_path))
    for rel in SNOWFLAKE_FILES:
        original = (tmp_path / rel).read_bytes()
        (tmp_path / rel).write_bytes(original + b"\n")
        assert _digest(tmp_path, snowflake_files(tmp_path)) != pinned, rel
        (tmp_path / rel).unlink()
        assert snowflake_files(tmp_path) != list(SNOWFLAKE_FILES), rel
        (tmp_path / rel).write_bytes(original)
    assert _digest(tmp_path, snowflake_files(tmp_path)) == pinned
