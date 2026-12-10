"""The warehouse runner arm N's data tools are given, and their inputs.

The graph holds no warehouse rows. A tool that returns data runs its certified
query text on the bench warehouse with the runner the harness passes in, the one
``run_sql`` uses. The runner has the shape of the harness ``SqlBackend``, so
this package imports nothing from the harness.

No input is ever written into SQL text (contract revision 3.1, P5 and P6
binding). The text keeps its ``:name`` markers and the inputs go to the runner
as named parameters: each a ``str``, or ``None`` for a missing optional input,
as lane B sends arm D's. Every input the shared input schema declares is a string.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    ARM_N_TOOL_SCHEMAS,
    ROW_LIMIT,
    TIMEOUT_S,
    Platform,
    StatementStamp,
    ToolMeta,
)


class QueryRows(Protocol):
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


class Runner(Protocol):
    """The shape of the harness ``SqlBackend.execute``. ``principal`` is ``Any``
    because the harness's principal type is narrower than any type this package
    can name, and a protocol parameter must accept it."""

    def execute(
        self,
        sql: str,
        principal: Any,  # noqa: ANN401
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryRows: ...


class _Principal(Protocol):
    @property
    def name(self) -> str: ...


class Context(Protocol):
    """The part of the harness ``ToolContext`` the data tools read."""

    @property
    def principal(self) -> _Principal: ...


@dataclass(frozen=True)
class Input:
    """One certified query input, as the shared input schema declares it."""

    name: str
    required: bool
    type: str = "string"
    """The input's JSON schema type, which ``schema_inputs`` checks is string."""


def schema_inputs(tool: str) -> tuple[Input, ...]:
    """The inputs of ``tool`` in the shared input schema, in schema order. Arm D's
    ``uc_<tool>`` schema serves a tool arm N's schema table does not list, as
    ``databricks/tools.py`` reads it. Raises ``TypeError`` for an input that is
    not a string, since no parameter form is settled for one."""
    schema = (
        ARM_N_TOOL_SCHEMAS.get(tool) or ARM_D_FIXED_TOOL_SCHEMAS[f"uc_{tool}"]
    ).input_schema
    required = set(schema["required"])
    inputs = []
    for name, prop in schema["properties"].items():
        if prop.get("type") != "string":
            raise TypeError(f"{tool}: input {name!r} is not a string")
        inputs.append(Input(name, name in required))
    return tuple(inputs)


@dataclass(frozen=True)
class Warehouse:
    """A runner and the exception types it raises for a failed statement."""

    runner: Runner
    error_types: tuple[type[Exception], ...] = ()

    def run(
        self,
        sql: str,
        parameters: Mapping[str, str | None],
        ctx: Context,
        meta: ToolMeta,
        *,
        shown: str | None = None,
    ) -> QueryRows:
        """Run one statement with its named parameters as the caller's principal
        and stamp it in ``meta``, with ``shown`` as the text the model sees in
        its place, if any. A failed statement is stamped, then its error is
        raised again."""
        stamp = StatementStamp(
            Platform.DATABRICKS, sql, ctx.principal.name, shown=shown
        )
        try:
            out = self.runner.execute(
                sql, ctx.principal, ROW_LIMIT, TIMEOUT_S, parameters=parameters
            )
        except self.error_types as exc:
            meta.sql.append(stamp.failed(str(exc)))
            raise
        meta.rows_returned = (meta.rows_returned or 0) + len(out.rows)
        meta.truncated = meta.truncated or out.truncated
        meta.sql.append(stamp.ok(len(out.rows)))
        return out
