"""The input manifest a run checks. Its hash is the SHA-256 of the file's bytes."""

from __future__ import annotations

import hashlib
import subprocess  # noqa: TID251 - the tree check reads git's own output
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pharma_eval.agent.config import HarnessConfig, WarehouseSource
from pharma_eval.agent.prompts import knowledge_snapshot, knowledge_text
from pharma_eval.warehouse.config import ConfigError

OUTSIDE_DOCS = ("--", ":/", ":(top,exclude)docs")


class RunSetup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    effort: str
    max_turns: int
    max_tokens: int
    llm_endpoint: str


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    commit: str = Field(pattern="^[0-9a-f]{40}$")
    run_setup: RunSetup
    genie_space_id: str
    holdout_dir: str = Field(pattern="^/")  # an absolute path
    holdout_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    knowledge_chars: int
    knowledge_snapshot: str = Field(pattern="^sha256:[0-9a-f]{64}$")
    # Written only for a Snowflake run, so a Databricks manifest keeps its bytes. A
    # manifest without it reads as databricks.
    warehouse_source: WarehouseSource | None = Field(
        None, exclude_if=lambda v: v is None
    )


def run_setup(harness: HarnessConfig) -> RunSetup:
    names = ("model", "effort", "max_turns", "max_tokens")
    setup = {name: getattr(harness, name) for name in names}
    return RunSetup(**setup, llm_endpoint=harness.llm.endpoint)


def holdout_sha256(folder: Path) -> str:
    """One hash over each file's path under folder and its bytes, in path order."""
    if not folder.is_dir():
        raise ConfigError(f"manifest stop: holdout {folder} is not a folder")
    digest = hashlib.sha256()
    files = sorted((p.relative_to(folder).as_posix(), p) for p in folder.rglob("*"))
    for name, data in ((n, p.read_bytes()) for n, p in files if p.is_file()):
        digest.update(f"{name}\0{len(data)}\0".encode() + data)
    return digest.hexdigest()


def first_error(exc: ValidationError) -> str:
    error = exc.errors()[0]
    return f"{'.'.join(map(str, error['loc']))}: {error['msg']}"


def _git(root: Path, *args: str) -> list[str]:
    git = ["git", *args]
    run = subprocess.run(git, cwd=root, capture_output=True, text=True, check=False)  # noqa: S603
    if run.returncode:
        raise ConfigError(f"manifest stop: git {args[0]}: {run.stderr.strip()}")
    return run.stdout.splitlines()


def _refuse_tree_changes(root: Path, commit: str) -> None:
    """Stop on a file outside docs/ that differs from commit, or is untracked."""
    names = _git(root, "diff", "--name-only", commit, *OUTSIDE_DOCS)
    names += _git(root, "ls-files", "--others", "--exclude-standard", *OUTSIDE_DOCS)
    if names:
        raise ConfigError(f"manifest stop: {names[0]} differs from commit {commit}")


def check_manifest(  # noqa: PLR0913
    path: Path,
    harness: HarnessConfig,
    genie_space_id: str,
    holdout: Path,
    root: Path,
    *,
    as_of: str,
    warehouse_source: WarehouseSource = WarehouseSource.DATABRICKS,
) -> str:
    """The manifest hash, once the run setup, the holdout and the tree match."""
    try:
        data = path.read_bytes()
        manifest = Manifest.model_validate_json(data)
    except OSError as exc:
        raise ConfigError(f"manifest stop: cannot read {path}: {exc}") from exc
    except ValidationError as exc:
        raise ConfigError(f"manifest stop: {path} {first_error(exc)}") from exc
    recorded = {f"run_setup.{k}": v for k, v in manifest.run_setup} | dict(manifest)
    old = manifest.warehouse_source or WarehouseSource.DATABRICKS
    recorded["warehouse_source"] = old
    current = {f"run_setup.{k}": v for k, v in run_setup(harness)} | {
        "genie_space_id": genie_space_id,
        "holdout_dir": str(holdout.resolve()),
        "holdout_sha256": holdout_sha256(holdout),
        "knowledge_chars": len(
            knowledge_text(as_of, warehouse_source=warehouse_source)
        ),
        "knowledge_snapshot": knowledge_snapshot(
            as_of, warehouse_source=warehouse_source
        ),
        "warehouse_source": warehouse_source,
    }
    if changed := [k for k, v in current.items() if recorded[k] != v]:
        raise ConfigError(f"manifest stop: {changed[0]} differs from {path}")
    _refuse_tree_changes(root, manifest.commit)
    return hashlib.sha256(data).hexdigest()


def write_manifest(  # noqa: PLR0913
    path: Path,
    harness: HarnessConfig,
    genie_space_id: str,
    holdout: Path,
    root: Path,
    *,
    as_of: str,
    warehouse_source: WarehouseSource = WarehouseSource.DATABRICKS,
) -> Manifest:
    """Write the manifest for HEAD. Refuses when the tree outside docs/ changed."""
    [commit] = _git(root, "rev-parse", "HEAD")
    databricks = warehouse_source is WarehouseSource.DATABRICKS
    _refuse_tree_changes(root, commit)
    manifest = Manifest(
        commit=commit,
        run_setup=run_setup(harness),
        genie_space_id=genie_space_id,
        holdout_dir=str(holdout.resolve()),
        holdout_sha256=holdout_sha256(holdout),
        knowledge_chars=len(knowledge_text(as_of, warehouse_source=warehouse_source)),
        knowledge_snapshot=knowledge_snapshot(as_of, warehouse_source=warehouse_source),
        warehouse_source=None if databricks else warehouse_source,
    )
    path.write_text(manifest.model_dump_json(indent=1) + "\n", encoding="utf-8")
    return manifest
