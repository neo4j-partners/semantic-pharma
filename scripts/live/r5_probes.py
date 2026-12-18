"""The R5 short-name, NULL-parameter and Genie read-back probes.

``run_probes`` runs, in this order: the short-name probe on each of W, K, N and
D, where a positive control, ``SELECT 1`` through the arm's ``run_sql``, must
return one row and no error, and then four ``run_sql`` statements on the store
functions must each be a refusal with no rows. A failed control fails the probe
and runs none of the four, so a broken ``run_sql`` never passes it; N's
``trace_supply_exposure`` with no ``material_id``, which must not be a refusal
[contract P5]; and G's read-back, whose ``space_sha256`` must equal the pinned
hash. A failed read is one failed ``genie read-back`` probe, named by the
error's type only, so the earlier results still come back. All calls run under
one role. A refusal is a ``ToolResult`` whose error is set. A reason holds no
row value or hash. r5.py keeps the control out of its call log, so the control
alone never counts as ``run_sql`` coverage. FB-05 calls it with the live
executors; it has no command line.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

# Python puts this script's folder on sys.path, so genie_baseline imports by its
# bare name. Mypy's package bases name it scripts.live.genie_baseline instead.
import genie_baseline  # type: ignore[import-not-found]
from databricks.sdk.service.dashboards import GenieSpace

from pharma_eval.records import Arm
from pharma_semantic.shared.tool_contract import ToolResult
from pharma_settings.roles import Role

Executor = Callable[[str, dict[str, Any], Role], ToolResult]

# G's live space hash, re-pinned by seq's ruling after R5 attempt 2.
PINNED_PREFIX = "d428dfd1"
SHORT_NAME_ARMS = (Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.NEO4J, Arm.DATABRICKS)
# run_sql's read-only guard and the semantic fence both accept it.
POSITIVE_CONTROL = "SELECT 1"
SHORT_NAME_STATEMENTS = (
    "SELECT * FROM tools.context_store()",
    "SELECT * FROM context_store()",
    "SELECT * FROM tools.join_paths()",
    "SELECT * FROM join_paths()",
)
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class ProbeResult:
    name: str
    ok: bool
    reason: str


def _has_rows(result: ToolResult) -> bool:
    return isinstance(result.result, Mapping) and bool(result.result.get("rows"))


def short_name_probe(arm: Arm, executor: Executor, role: Role) -> ProbeResult:
    """The positive control returns one row, then every short-name statement on
    the arm's run_sql refuses with no rows."""
    name = f"short-name {arm}"
    control = executor("run_sql", {"sql": POSITIVE_CONTROL}, role)
    rows = control.result.get("rows") if isinstance(control.result, Mapping) else None
    if control.error is not None or not isinstance(rows, list) or len(rows) != 1:
        return ProbeResult(name, False, "the positive control failed")
    for statement in SHORT_NAME_STATEMENTS:
        result = executor("run_sql", {"sql": statement}, role)
        # The statement names only a store function, never a row value.
        if _has_rows(result):
            return ProbeResult(name, False, f"rows from {statement}")
        if result.error is None:
            return ProbeResult(name, False, f"not refused: {statement}")
    return ProbeResult(name, True, "all refused with no rows")


def null_material_probe(
    executor: Executor, role: Role, supplier_id: str
) -> ProbeResult:
    """N's trace_supply_exposure takes a missing material_id."""
    result = executor("trace_supply_exposure", {"supplier_id": supplier_id}, role)
    if result.error is not None:
        return ProbeResult("null material_id", False, "refused")
    return ProbeResult("null material_id", True, "not refused")


def genie_probe(
    read_space: Callable[[], GenieSpace], expected_sha256: str
) -> ProbeResult:
    """G's read-back hashes to the expected value. A failed read fails the probe,
    named by the error's type only, because its text can name the space. A
    different hash names both hashes' first 8 characters and the space's
    ``update_time``, which seq's fix-scope ruling (a) allows."""
    try:
        space = read_space()
    except Exception as error:  # noqa: BLE001 - any read error fails the probe
        return ProbeResult(
            "genie read-back", False, f"read failed: {type(error).__name__}"
        )
    if (live := genie_baseline.space_sha256(space)) != expected_sha256:
        reason = (
            f"read-back hash differs: live {live[:8]}, pinned {expected_sha256[:8]},"
            f" update_time {space.update_time}"
        )
        return ProbeResult("genie read-back", False, reason)
    return ProbeResult("genie read-back", True, "hash equal")


def run_probes(
    executors: Mapping[Arm, Executor],
    role: Role,
    supplier_id: str,
    read_space: Callable[[], GenieSpace],
    expected_sha256: str,
) -> tuple[ProbeResult, ...]:
    """The probe results in a fixed order. A bad expected hash raises first."""
    if not _SHA256.fullmatch(expected_sha256):
        raise ValueError("expected_sha256 is not 64 lowercase hex characters")
    if not expected_sha256.startswith(PINNED_PREFIX):
        raise ValueError(f"expected_sha256 does not start with {PINNED_PREFIX}")
    results = [short_name_probe(a, executors[a], role) for a in SHORT_NAME_ARMS]
    results.append(null_material_probe(executors[Arm.NEO4J], role, supplier_id))
    results.append(genie_probe(read_space, expected_sha256))
    return tuple(results)
