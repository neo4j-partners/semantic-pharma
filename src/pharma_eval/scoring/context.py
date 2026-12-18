"""Context and cost of one run, from its raw log ``raw/<run_id>.jsonl``.

Peak context is the largest input + cache_read + cache_write over the model events.
Tool result chars sum per tool. run_sql counts as data, every other tool as metadata.
Cost is the end event's usage times the price table of the record's model, per
million tokens. A model with a long tier prices each model event on its own card.
The record's own cost_usd is never read.
Wasted work counts failed agent SQL, failed calls with no executed statement at their
step and tool, and the attempts after the first. No count reads error text.
Metadata precision is the share of a run's context tables that its agent SQL read.
The context tables come from its transcript's structured fields, per arm. Arm W's
is the name describe_table resolved, never the model's input, and arm S's the name
sf_describe_object found, or a miss when it found none.
"""

from __future__ import annotations

import ast
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError, model_validator

from pharma_eval.agent.config import Prices, load_harness_config
from pharma_eval.records import Arm, RunRecord
from pharma_eval.scoring import route
from pharma_eval.scoring.auditor import load_transcript
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.shared.tool_contract import UC_DESCRIBE_TOOLS

DATA_TOOLS = frozenset({"run_sql"})
PER = 1_000_000  # prices are per million tokens
Names = Callable[[Mapping[str, Any]], list[str]]  # a tool call's context tables


class _Described(BaseModel, frozen=True):
    """The fully qualified name describe_table resolved its input to."""

    table: str


class _Object(BaseModel, frozen=True):
    """What sf_describe_object answered, under the name Snowflake shows."""

    object: str
    found: bool


class _Answer(BaseModel, frozen=True):
    """Whether uc_describe_object found the name. A result that does not say
    counts as found."""

    found: bool = True


def _d_described(call: Mapping[str, Any]) -> list[str]:
    """The name uc_describe_object was given. One of fewer than three parts that
    it did not find is a miss, under the placeholder arm S writes."""
    given = call["input"]["object"]
    short = len(given.split(".")) < 3
    if short and not _Answer.model_validate(call["envelope"]["result"]).found:
        return [f"not.found.{given}"]
    return [given]


def _sf_described(call: Mapping[str, Any]) -> list[str]:
    """The logical name of the object sf_describe_object found, as arm D writes it.
    One it did not find is a miss, as arm D counts it, under a name no SQL reads."""
    answer = _Object.model_validate(call["envelope"]["result"])
    shown = answer.object.lower()
    if not answer.found:
        return [f"not.found.{shown}"]
    names = SnowflakeNames.from_env()
    if shown.startswith(f"{names.database}.pharma_semantic.".lower()):
        # The name map holds no layer object. A function is no metric view, so it
        # keeps its name, and no SQL reads it as a table in either arm.
        views = {name.rsplit(".", 1)[-1]: name for name in route._view_sources()}
        return [views.get(shown.rsplit(".", 1)[-1], shown)]
    return [names.resources.logical(names.databricks_name(shown))]


CONTEXT_TABLES: dict[Arm, tuple[tuple[str, ...], Names]] = {
    Arm.NEO4J: (
        ("get_context",),
        lambda c: [t["table"] for t in c["envelope"]["result"]["tables"]],
    ),
    Arm.DATABRICKS: (UC_DESCRIBE_TOOLS, _d_described),
    Arm.SNOWFLAKE: (("sf_describe_object",), _sf_described),
    Arm.WAREHOUSE: (
        ("describe_table",),
        lambda c: [_Described.model_validate(c["envelope"]["result"]).table],
    ),
}


class TokenUsage(BaseModel, frozen=True, extra="forbid", strict=True):
    """A usage dict as Usage.as_dict writes it, or the repr string of one."""

    input: int
    output: int
    cache_read: int
    cache_write: int

    @model_validator(mode="before")
    @classmethod
    def _from_repr(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        try:
            return ast.literal_eval(value)
        except (ValueError, TypeError, SyntaxError) as exc:
            raise ValueError("usage does not read as a dict") from exc


@dataclass(frozen=True)
class RunContext:
    run_id: str
    peak_context: int
    tool_chars: dict[str, int]
    usage: TokenUsage  # the end event's summed usage
    failed_calls: tuple[tuple[int, str], ...]  # (step, tool) of each is_error call
    calls: tuple[TokenUsage, ...] = field(default=(), compare=False)  # model events

    @property
    def billed_tokens(self) -> int:
        u = self.usage
        return u.input + u.cache_read + u.cache_write + u.output

    @property
    def data_chars(self) -> int:
        return sum(n for t, n in self.tool_chars.items() if t in DATA_TOOLS)

    @property
    def metadata_chars(self) -> int:
        return sum(self.tool_chars.values()) - self.data_chars


@dataclass(frozen=True)
class RunCost:
    """USD per token kind. input is the uncached input."""

    input: float
    cache_write: float
    cache_read: float
    output: float

    @property
    def total(self) -> float:
        return self.input + self.cache_write + self.cache_read + self.output


def _usage(value: object, run_id: str) -> TokenUsage:
    try:
        return TokenUsage.model_validate(value)
    except ValidationError:
        raise ConfigError(f"run {run_id} has a bad usage") from None


def read_context(path: Path, run_id: str) -> RunContext:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        raise ConfigError(f"run {run_id} has no raw log {path}") from None
    peak, chars, end, failed = 0, Counter[str](), None, list[tuple[int, str]]()
    calls = list[TokenUsage]()
    for event in (json.loads(line) for line in lines if line.strip()):
        match event.get("type"):
            case "model":
                calls.append(u := _usage(event.get("usage"), run_id))
                peak = max(peak, u.input + u.cache_read + u.cache_write)
            case "tool":
                chars[event["tool"]] += event["result_chars"]
                if event["is_error"]:
                    failed.append((event["step"], event["tool"]))
            case "end":
                end = _usage(event.get("usage"), run_id)
    if end is None:
        raise ConfigError(f"run {run_id} has no end event in {path}")
    return RunContext(run_id, peak, dict(chars), end, tuple(failed), tuple(calls))


@dataclass(frozen=True)
class Waste:
    failed_sql: int
    blocked_calls: int
    retries: int


def waste(record: RunRecord, ctx: RunContext, attempts: int) -> Waste:
    """A blocked call failed with no executed statement at its step and tool."""
    sent = record.executed_sql
    failed = sum(s.source == "agent" and s.error is not None for s in sent)
    reached = {(s.turn, s.tool) for s in sent}
    return Waste(failed, sum(c not in reached for c in ctx.failed_calls), attempts - 1)


def precision(d: Path, record: RunRecord) -> float | None:
    """The share of the run's context tables, from its arm's tool calls with no error,
    that its agent SQL read. None with no context table. Both sides are casefolded
    and a metric view stands for its source tables, as route scores them."""
    tools, names = CONTEXT_TABLES[record.arm]
    calls = load_transcript(d / record.transcript_path)["tool_calls"]
    ok = [c for c in calls if c["name"] in tools and not c["envelope"].get("error")]
    try:
        found = [n.casefold() for c in ok for n in names(c)]
    except ValidationError:
        bad_result = f"run {record.run_id} has a {tools[0]} result with no table"
        raise ConfigError(bad_result) from None
    if bad := [n for n in found if len(n.split(".")) < 3]:
        raise ConfigError(
            f"run {record.run_id} has a context table {bad} not in 3 parts"
        )
    shown = frozenset[str]().union(*(route._view_sources().get(n, {n}) for n in found))
    reads = [r for s in record.executed_sql if s.agent_written for r in route._reads(s)]
    read = frozenset[str]().union(
        *(t for c, _ in reads for t in c), *(t for _, t in reads)
    )
    return len(shown & read) / len(shown) if shown else None


def price_tables(config_dir: Path) -> dict[str, Prices]:
    """The prices of each harness.yaml in config_dir and its subfolders, by model."""
    paths = [config_dir / "harness.yaml", *sorted(config_dir.glob("*/harness.yaml"))]
    return {(h := load_harness_config(p)).model: h.prices for p in paths}


def run_cost(
    usage: TokenUsage,
    model: str,
    prices: Mapping[str, Prices],
    calls: Sequence[TokenUsage] = (),
) -> RunCost:
    """The end event's usage, or with a long tier each model event on its card."""
    if (p := prices.get(model)) is None:
        raise ConfigError(f"model {model} has no price table")
    if not (parts := (usage,) if p.long_context is None else calls):
        raise ConfigError(f"model {model} has a long tier but no model events to price")
    cards = [(u, p.for_prompt(u.input + u.cache_read + u.cache_write)) for u in parts]
    return RunCost(
        sum(u.input * c.input for u, c in cards) / PER,
        sum(u.cache_write * c.cache_write for u, c in cards) / PER,
        sum(u.cache_read * c.cache_read for u, c in cards) / PER,
        sum(u.output * c.output for u, c in cards) / PER,
    )
