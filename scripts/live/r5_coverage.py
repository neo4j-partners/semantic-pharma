"""R5's direct coverage step, after the probes, equality and P1/P7 steps [seq's
coverage ruling after attempt 3].

Each W, K, D and N tool of ``arm_tools`` that no earlier direct call reached
without an error gets one call through the same recording executor, as the
probe principal. G is exempt: only the dev pass calls ``genie_ask``. The tool
list is computed, never a hand list, so a new tool joins the step with no edit
and fails ``no input builder`` until it gets one.

Each input comes from a committed public file or from an earlier output of the
step, and none prints:

- ``list_tables``: no input. It runs at most once per arm, and its first table
  feeds the calls below;
- ``describe_table``, ``describe_object``: that table;
- ``run_sql``: a row count of that table, never the positive control;
- ``check_policy``: that table, the probe principal's role and a fixed neutral
  purpose;
- ``join_path``: the two concepts of the first approved join path by name in
  semantic/shared/knowledge/join_paths.yaml.

D's tools take the same inputs under their ``uc_`` names. A call counts only
without an error. ``list_tables``, ``describe_table``, ``run_sql``,
``describe_object`` and ``join_path`` must also return rows, columns, a found
object or a path, or the tool fails ``empty result``.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pharma_eval.records import Arm
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.tool_contract import ToolResult
from pharma_settings.roles import Role

Executor = Callable[[str, dict[str, Any], Role], ToolResult]
ARMS = (Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.DATABRICKS, Arm.NEO4J)
D_PREFIX = "uc_"
PURPOSE = "tool coverage check"
# The result key each tool but list_tables and check_policy must fill.
MUST_RETURN = {
    "run_sql": "rows",
    "describe_table": "columns",
    "describe_object": "found",
    "join_path": "paths",
}


@dataclass(frozen=True)
class Covered:
    arm: Arm
    tool: str
    ok: bool
    reason: str

    @property
    def name(self) -> str:
        return f"{self.arm} {self.tool}"


class NoInputError(ValueError):
    """An earlier output or a committed file gave no input for the call."""


def _filled(base: str, result: object) -> bool:
    """Whether the result has the rows, columns, found object or path the tool
    must return. check_policy counts on no error alone."""
    if base == "list_tables":
        return isinstance(result, list) and bool(result)
    if (key := MUST_RETURN.get(base)) is None:
        return True
    return isinstance(result, dict) and bool(result.get(key))


def join_ends() -> tuple[str, str]:
    """The from and to concepts of the first approved join path by name."""
    paths = sorted(load_knowledge().join_paths, key=lambda p: p.name)
    if not paths:
        raise NoInputError("no approved join path")
    return paths[0].from_concept, paths[0].to_concept


@dataclass
class _Arm:
    """One arm's calls, with its list_tables result kept for the table."""

    run: Executor
    role: Role
    listed: ToolResult | None = None

    def list_tables(self) -> ToolResult:
        if self.listed is None:
            self.listed = self.run("list_tables", {}, self.role)
        return self.listed

    def table(self) -> str:
        got = self.list_tables()
        match got.result:
            case [{"table_name": str() as name}, *_] if got.error is None:
                return name
        raise NoInputError("no table from list_tables")


def _input(base: str, arm: _Arm) -> dict[str, Any]:
    match base:
        case "describe_table":
            return {"table": arm.table()}
        case "describe_object":
            return {"object": arm.table()}
        case "run_sql":
            # The name is the arm's own list_tables output, not outside text.
            return {"sql": f"SELECT COUNT(*) AS n FROM {arm.table()}"}  # noqa: S608
        case "check_policy":
            return {"tables": [arm.table()], "role": str(arm.role), "purpose": PURPOSE}
        case "join_path":
            start, end = join_ends()
            return {"from": start, "to": end}
    raise NoInputError("no input builder")


def _call(arm: Arm, tool: str, calls: _Arm) -> Covered:
    """One call of the tool, or the input or error that stopped it. Only an
    error's type: its text can quote an input."""
    base = tool.removeprefix(D_PREFIX) if arm == Arm.DATABRICKS else tool
    try:
        if base == "list_tables":
            got = calls.list_tables()
        else:
            got = calls.run(tool, _input(base, calls), calls.role)
    except NoInputError as error:
        return Covered(arm, tool, False, str(error))
    except Exception as error:  # noqa: BLE001 - any live error fails the tool
        return Covered(arm, tool, False, type(error).__name__)
    if got.error is not None:
        return Covered(arm, tool, False, "tool error")
    if not _filled(base, got.result):
        return Covered(arm, tool, False, "empty result")
    return Covered(arm, tool, True, "")


def run_coverage(
    executors: Mapping[Arm, Executor],
    tools: Mapping[Arm, Sequence[str]],
    reached: set[tuple[Arm, str]],
    role: Role,
) -> list[Covered]:
    """One call of each W, K, D and N tool not in ``reached``, in the order of
    ``tools``."""
    found: list[Covered] = []
    for arm in ARMS:
        calls = _Arm(executors[arm], role)
        names = [t for t in tools.get(arm, ()) if (arm, t) not in reached]
        found += [_call(arm, tool, calls) for tool in names]
    return found
