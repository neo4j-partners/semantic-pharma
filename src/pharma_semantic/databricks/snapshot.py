"""The C4 layer snapshot hash for the Databricks layer.

The hash covers the Genie ``serialized_space``, the UC metadata, the metric
view YAML, and the SQL of the reference load and the ``tools`` functions [S5].
Each part is hashed as canonical JSON, then the part hashes are hashed
together. A run records the hash so a result can be tied to the exact layer it
ran against.

A live deploy of the whole plan writes ``deployed.json`` beside the plan, with
the hash of the layer it applied. Arm D's run refuses to start unless that
record matches the compiled ``snapshot.json``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pharma_semantic.shared.errors import ConfigError

SQL_PARTS = ("reference_load", "functions")
"""Plan sections hashed as parts: the ref and memory rows, and the functions."""
SNAPSHOT_PARTS = ("genie_space", "metric_views", "uc_metadata", *SQL_PARTS)
DEPLOY_RECORD = "deployed.json"


class DeployRecord(BaseModel):
    """The layer a live deploy of the whole plan applied."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    layer_snapshot: str = Field(pattern="^sha256:[0-9a-f]{64}$")


def canonical(data: Any) -> bytes:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256(data: Any) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


def sql_parts(statements: Iterable[tuple[str, str]]) -> dict[str, str]:
    """The hash of each SQL part's statements, in plan order, from
    ``(section, sql)`` pairs."""
    pairs = list(statements)
    found = {part: [sql for s, sql in pairs if s == part] for part in SQL_PARTS}
    if empty := [part for part, sql in found.items() if not sql]:
        raise ConfigError(f"no statements for the snapshot's SQL parts {empty}")
    return {part: sha256(sql) for part, sql in found.items()}


def layer_snapshot(
    space: dict[str, Any],
    uc_metadata: dict[str, Any],
    metric_views: dict[str, str],
    sql: dict[str, str],
) -> dict[str, Any]:
    """Part hashes and the combined ``sha256:`` layer snapshot. ``sql`` holds
    the SQL part hashes that ``sql_parts`` gives."""
    parts = {
        "genie_space": sha256(space),
        "metric_views": sha256(metric_views),
        "uc_metadata": sha256(uc_metadata),
        **{part: sql[part] for part in SQL_PARTS},
    }
    return {"parts": parts, "layer_snapshot": f"sha256:{sha256(parts)}"}


def _recorded_sql(out: Path) -> dict[str, str]:
    """The SQL parts ``snapshot.json`` records. The committed layer has no
    ``deploy_plan.json``, which is git-ignored, so its SQL is not on disk."""
    recorded = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
    if missing := [p for p in SQL_PARTS if p not in recorded.get("parts", {})]:
        raise ConfigError(f"{out}/snapshot.json records no SQL parts {missing}")
    return {part: recorded["parts"][part] for part in SQL_PARTS}


def snapshot_dir(out: Path, serialized_space: Path | None = None) -> dict[str, Any]:
    """The snapshot of a compiled directory.

    The Genie, UC metadata and metric view parts are hashed from the compiled
    files. With ``serialized_space`` the Genie part is hashed from that file
    instead, for example a ``serialized_space`` exported from a live space.
    The SQL parts are hashed from ``deploy_plan.json``. Without a plan they are
    copied from ``snapshot.json``, not recomputed. With both, a plan whose SQL
    parts differ from the record is stale and raises [dbx-layer-10 review
    SHOULD 1].
    """
    space_path = serialized_space or out / "genie" / "serialized_space.json"
    text = space_path.read_text(encoding="utf-8")
    space = json.loads(text)
    if isinstance(space, dict) and isinstance(space.get("serialized_space"), str):
        space = json.loads(space["serialized_space"])
    uc = json.loads((out / "uc_metadata.json").read_text(encoding="utf-8"))
    views = {
        p.stem: p.read_text(encoding="utf-8")
        for p in sorted((out / "metric_views").glob("*.yaml"))
    }
    plan = out / "deploy_plan.json"
    if plan.is_file():
        steps = json.loads(plan.read_text(encoding="utf-8"))["steps"]
        sql = sql_parts((s["section"], s["sql"]) for s in steps if s["kind"] == "sql")
        if (out / "snapshot.json").is_file() and sql != _recorded_sql(out):
            raise ConfigError(
                f"{plan} is stale: its SQL parts differ from snapshot.json"
            )
    else:
        sql = _recorded_sql(out)
    return layer_snapshot(space, uc, views, sql)


__all__ = [
    "DEPLOY_RECORD",
    "SNAPSHOT_PARTS",
    "SQL_PARTS",
    "DeployRecord",
    "canonical",
    "layer_snapshot",
    "sha256",
    "snapshot_dir",
    "sql_parts",
]
