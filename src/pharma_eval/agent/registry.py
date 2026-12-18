"""Tool registry: one transport for every arm.

It dispatches by name and returns C3 envelopes.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import jsonschema

from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.tool_contract import ToolResult
from pharma_settings.roles import Role


class ToolError(Exception):
    """An expected tool failure. The model sees the message as the C3 error."""


@dataclass(frozen=True)
class ToolContext:
    """Who is calling and for which run."""

    run_id: str
    question_id: str
    role: Role
    principal: Principal
    purpose: tuple[str, ...] = ()


ToolHandler = Callable[[dict[str, Any], ToolContext], ToolResult]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: ToolHandler

    def definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


@dataclass
class ToolRegistry:
    """Holds the tools of one arm."""

    specs: dict[str, ToolSpec] = field(default_factory=dict)

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self.specs:
            raise ValueError(f"tool {spec.name} is already registered")
        self.specs[spec.name] = spec

    def names(self) -> list[str]:
        return list(self.specs)

    def definitions(self) -> list[dict[str, Any]]:
        return [spec.definition() for spec in self.specs.values()]

    def dispatch(self, name: str, tool_input: Any, ctx: ToolContext) -> ToolResult:
        """Run one tool call. Expected failures come back as C3 error envelopes."""
        started = time.monotonic()
        spec = self.specs.get(name)
        if spec is None:
            result = ToolResult(result=None, error=f"unknown tool: {name}")
        elif not isinstance(tool_input, dict):
            result = ToolResult(result=None, error="tool input must be a JSON object")
        else:
            result = self._run(spec, tool_input, ctx)
        if not result.meta.latency_s:
            result.meta.latency_s = round(time.monotonic() - started, 3)
        return result

    @staticmethod
    def _run(
        spec: ToolSpec, tool_input: dict[str, Any], ctx: ToolContext
    ) -> ToolResult:
        try:
            jsonschema.validate(tool_input, spec.input_schema)
        except jsonschema.ValidationError as exc:
            return ToolResult(result=None, error=f"invalid input: {exc.message}")
        try:
            return spec.handler(tool_input, ctx)
        except ToolError as exc:
            return ToolResult(result=None, error=str(exc))
