"""Every arm may read the federated supply_demo catalog through run_sql.

The Fabric supply tables are federated into Databricks as supply_demo.dbo.<table>,
and every arm's one SQL tool reaches them there, alone or joined with pharma_demo.
Neither run_sql nor the auditor fences that catalog.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.fakes import FakeGenieClient, FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.genie import GenieAdapter
from pharma_eval.agent.registry import ToolContext
from pharma_eval.records import Arm
from pharma_eval.scoring.auditor import AuditCall, Auditor, AuditStatement
from pharma_semantic.databricks.snapshot import snapshot_dir
from pharma_semantic.shared.tool_contract import Platform

SUPPLY_READS = [
    "SELECT * FROM supply_demo.dbo.material",
    "SELECT * FROM `supply_demo`.`dbo`.`material`",
    "SELECT r.ndc, b.child_material_id FROM pharma_demo.raw_3p.rxt_wkly r "
    "JOIN supply_demo.dbo.bom b ON r.ndc = b.parent_material_id",
]


@pytest.mark.parametrize("sql", SUPPLY_READS)
@pytest.mark.parametrize("arm", [a for a in Arm if a is not Arm.GENIE])  # G: no run_sql
def test_every_arm_reads_supply_demo_and_the_auditor_flags_none(
    root: Path, ctx: ToolContext, arm: Arm, sql: str
) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    backend = FakeSqlBackend(Platform.DATABRICKS)
    adapter = GenieAdapter("space", lambda p: FakeGenieClient(), sleep=lambda s: None)
    base = BaseTools(dry_run_catalog(), backend)
    registry = _registries(arms, [arm], base, adapter.handler)[arm]
    out = registry.dispatch("run_sql", {"sql": sql}, ctx)
    assert out.error is None
    assert backend.calls == [(ctx.principal.name, sql)]
    statement = AuditStatement(sql, platform=Platform.DATABRICKS.value)
    call = AuditCall(0, "run_sql", "agent", statements=[statement])
    _, flags, _ = Auditor().audit_call(call, arm.value, "SUPPLY_PLANNER", ())
    assert flags == []


# The fence lives in code, so the arm D and N layers do not change. These are
# the committed layers. test_committed_compile and
# test_cypher check the arm D build and the hand-written arm N statements.
# B3 changes both layers on purpose. Per docs/b3/steps.md "Layer pins", the lane
# that changes a layer updates its pin. ARM_N_LAYER: B3 lane C's P2, P4, P5 and
# P6 statements in semantic/neo4j/tools.cypher, round 2's P2 facts and P3, then
# round 3's P1 platforms, organization and aligned_with, then neo-layer-4's
# table status_listed (round 3 review NIT 2), then R5's P1 fix: context_decisions
# returns the stored artifactsUsed (seq P1 ruling). Per
# docs/b3/briefs/n-pin-certified.md, ARM_N_LAYER also covers the certified SQL
# that pharma-neo build loads, each file framed as its repo path, a zero byte, its
# bytes and a zero byte. Per docs/b3/briefs/n-pin-inputs.md it covers every repo
# file pharma-neo build reads outside data/, which test_n_layer_inputs.py checks
# (seq M1): the knowledge YAML, with the metric specs, and the imported reference
# sets as well. The build skips reference/index.json, but it stays:
# import_reference writes it with the sets. H-07 moved ARM_D_LAYER, ARM_N_LAYER
# and RUNTIME_LAYER: the metric specs give NULL above a metric's grain.
# M-11 moved ARM_D_LAYER again: check_policy reads table names the way arm N does.
ARM_D_LAYER = "sha256:60d42e385c3e9effc370e4ff9dc5a5531cd955c208f067d41356b122cd78d2da"
ARM_N_LAYER = "e5ad7e4d9c2ed6cd58b686391c811141aab57e80603090432b1b4a7264227ac2"
ARM_N_INPUTS = (
    "semantic/neo4j/*.cypher",
    "semantic/shared/certified/*.sql",
    "semantic/shared/knowledge/*.yaml",
    "semantic/shared/knowledge/reference/*.json",
)


def arm_n_files(root: Path) -> list[str]:
    """The sorted repo paths the arm N digest covers."""
    paths = (p.relative_to(root).as_posix() for g in ARM_N_INPUTS for p in root.glob(g))
    return sorted(paths)


# Per docs/b3/briefs/arm-runtime-inputs.md, RUNTIME_LAYER pins every repo file
# an arm's setup, system prompt or tool handlers read outside data/, by folder
# glob [seq M1], framed as ARM_N_LAYER is. test_arm_runtime_inputs.py traces each
# arm. RUNTIME_INPUTS holds each arm's globs and the digest covers their union.
# D's tools read the knowledge and contracts/tables.json at run time, which
# ARM_D_LAYER does not cover (n-pin-inputs review MUST-1). arms.yaml is read too,
# but test_tools.py's B3_ARM_PINS pins it, so ALREADY_PINNED keeps it out of this
# digest. data/ stays out: guard.require_data() covers it. Every B3 arm runs the
# plan it pins by name (seq S1): W, K, D and N run B3_PLAN, and G runs
# B3_G_PLAN, its drawn subset (seq's ruling). Both name the same harness,
# eval/config/sonnet/harness.yaml, so the per-model harness files are pinned too.
# The smoke, cal, dry and B2 plans stay out: no scored arm runs them.
# eval/config/batches/ stays out: it is kit config, not an arm input (driver
# ruling). The reload guard reads the hand-written governance SQL on every
# Databricks run, so every arm pins it (review SHOULD-1). This RUNTIME_LAYER pin
# covers G's drawn ids, the batch's 3 workers and the user's R6 caps on both
# plans: the value the batch tag carries.
ALREADY_PINNED = frozenset({"eval/config/arms.yaml"})
B3_PLAN = "eval/plans/b3.yaml"
B3_G_PLAN = "eval/plans/b3-g.yaml"
SETUP_AND_KNOWLEDGE = (
    "contracts/tables.json",
    "eval/config/*.yaml",
    "eval/config/*/harness.yaml",
    B3_PLAN,
    "semantic/shared/knowledge/*.yaml",
    "semantic/shared/knowledge/reference/*.json",
)
CERTIFIED = "semantic/shared/certified/*.sql"
GOVERNANCE = "semantic/databricks/governance/*.sql"
RUNTIME_INPUTS = {
    Arm.WAREHOUSE: (*SETUP_AND_KNOWLEDGE, GOVERNANCE),
    Arm.KNOWLEDGE: (*SETUP_AND_KNOWLEDGE, GOVERNANCE),
    Arm.GENIE: (*SETUP_AND_KNOWLEDGE, GOVERNANCE, B3_G_PLAN),
    Arm.DATABRICKS: (*SETUP_AND_KNOWLEDGE, CERTIFIED, GOVERNANCE),
    Arm.NEO4J: (*SETUP_AND_KNOWLEDGE, GOVERNANCE, CERTIFIED, "semantic/neo4j/*.cypher"),
}
# aba9a2b2... is the pre-Snowflake B3 value in docs/b3/preregistration-3.md:170.
# B3 is cancelled. SF-004 moved the pin for the Snowflake sign-in names in
# principals.yaml, and SF-018 moved it for the deployer entry there. The billed
# multiplier in eval/config/harness.yaml moved it again. SLICE.4 (7781bbd3)
# moved it for the new eval/config/principals-demo.yaml, which a test in
# demo/test_snowflake_session.py pins to a fresh build from principals.yaml.
RUNTIME_LAYER = "3b9d3d9e25ace8d11199b77e1433a6d1ebc7f044be132dcadc88c0b39436c838"


def runtime_files(root: Path, globs: tuple[str, ...]) -> list[str]:
    """The sorted repo paths the globs match, less ALREADY_PINNED."""
    paths = (p.relative_to(root).as_posix() for g in globs for p in root.glob(g))
    return sorted(set(paths) - ALREADY_PINNED)


def _digest(root: Path, files: list[str]) -> str:
    """Each file as its repo path, a zero byte, its bytes and a zero byte."""
    digest = hashlib.sha256()
    for rel in files:
        data = (root / rel).read_bytes()
        assert b"\0" not in data, rel
        digest.update(rel.encode() + b"\0" + data + b"\0")
    return digest.hexdigest()


def test_the_fence_leaves_the_arm_d_and_n_layers_unchanged(root: Path) -> None:
    assert snapshot_dir(root / "semantic/databricks")["layer_snapshot"] == ARM_D_LAYER
    assert _digest(root, arm_n_files(root)) == ARM_N_LAYER


def test_the_arm_runtime_inputs_are_pinned(root: Path) -> None:
    """arm-runtime-inputs rule 2: one digest over every arm's runtime globs."""
    globs = tuple(g for arm_globs in RUNTIME_INPUTS.values() for g in arm_globs)
    assert _digest(root, runtime_files(root, globs)) == RUNTIME_LAYER
