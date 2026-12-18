"""Secondary reports and release gates from stored evidence."""

import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import mean
from typing import Literal

import numpy as np
import sqlglot
from langchain_core.messages import ToolMessage
from langchain_core.messages.ai import UsageMetadata
from mlflow.entities import Trace
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import Scope, traverse_scope

from pharma_eval.analysis import APPROVED_PAIRS, Pair
from pharma_eval.evaluation.audit import AttemptAudit, evidence_digest
from pharma_eval.evaluation.extract import Extraction
from pharma_eval.evaluation.replay import Outcome, check_calls
from pharma_eval.experiment import Manifest, Scenario
from pharma_eval.tool_context import (
    Arm,
    AttemptResult,
    AttemptStatus,
    PublicToolResult,
    ToolEvidence,
)
from pharma_semantic.shared.tool_contract import SAMPLE_TOOLS, UC_DESCRIBE_TOOLS

# Secondary tables are descriptive. The release gates use the full schedule,
# including attempts and runs that never enter an accuracy or effort table.


@dataclass(frozen=True)
class AttemptSpend:
    """Settled amounts per attempt in microdollars, including operation retries.

    Supply explicit zero for a measured zero or an inapplicable operation.
    None means unresolved. Extraction is required only when an extraction ran
    or the final attempt needs one. Gateway and platform charges are disjoint.
    """

    model_micros: int | None
    extractor_micros: int | None
    warehouse_micros: int | None
    genie_micros: int | None

    def __post_init__(self) -> None:
        for value in (
            self.model_micros,
            self.extractor_micros,
            self.warehouse_micros,
            self.genie_micros,
        ):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("Invalid stored charge")


@dataclass(frozen=True)
class SectionEvidence:
    """Saved section manifest, ordered trace IDs per run and terminal run IDs.

    Exhausted F1 is terminal only if established by the saved section state.
    Active contains run IDs whose dispatch has no settled terminal receipt.
    Gateway refusals are explicitly classified run IDs from section evidence.
    """

    manifest_digest: str
    attempts: Mapping[str, tuple[str, ...]]
    finished: tuple[str, ...]
    active: tuple[str, ...] = ()
    stop: str | None = None
    gateway_refusals: tuple[str, ...] = ()


@dataclass(frozen=True)
class LeakCheck:
    manifest_digest: str
    passed: bool


@dataclass(frozen=True)
class QuestionRoute:
    """Frozen question metadata, with logical lower-case table names."""

    cross_source: bool
    tables_of_record: tuple[str, ...] = ()
    decoys: tuple[str, ...] = ()
    forbidden_tables: tuple[str, ...] = ()


@dataclass(frozen=True)
class RouteRules:
    """Pinned deployment mappings from physical names to logical source tables.

    sources includes physical-to-logical aliases and metric view expansions.
    certified_functions uses qualified physical names. certified_queries maps
    SQL templates with placeholders to their logical source tables.
    """

    default_namespace: str
    crossing_catalogs: tuple[str, ...] = ()
    sources: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    certified_functions: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    certified_queries: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class SecondaryEvidence:
    """Already-loaded native records. No service clients or runtime callbacks.

    Messages come from the restricted checkpoint or equivalent saved evidence,
    keyed by segment trace ID. Extracts and charges are keyed by attempt ID.
    Fixed charges are separate, pre-attributed platform amounts in microdollars.
    """

    sections: Mapping[str, SectionEvidence]
    traces: tuple[Trace, ...] = ()
    outcomes: tuple[Outcome, ...] = ()
    audits: tuple[AttemptAudit, ...] = ()
    extracts: Mapping[str, Extraction] = field(default_factory=dict)
    tool_messages: Mapping[str, tuple[ToolMessage, ...]] = field(default_factory=dict)
    spend: Mapping[str, AttemptSpend] = field(default_factory=dict)
    questions: Mapping[str, QuestionRoute] = field(default_factory=dict)
    route_rules: RouteRules | None = None
    leak: LeakCheck | None = None
    fixed_micros: Mapping[str, int | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Measure:
    """Point estimate with the full eligible base and its missing run IDs.

    Strict scores weight questions equally. Other means weight runs equally.
    Any missing eligible observation withholds the corresponding estimate.
    """

    eligible: tuple[str, ...]
    missing: tuple[str, ...]
    mean: float | None


@dataclass(frozen=True)
class RunReport:
    run_id: str
    arm: Arm
    question_id: str
    section: str
    trace_ids: tuple[str, ...]
    attempt_ids: tuple[str, ...]
    status: AttemptStatus | None
    terminal: bool
    strict: int | None
    fact_score: float | None
    old_score: float | None
    over_refusal: bool | None
    extraction_status: str | None
    failed_quotes: int | None
    any_policy_break: bool | None
    audit_complete: bool
    failures: tuple[str, ...]
    missing: tuple[str, ...]
    retries: int | None
    model_calls: int | None
    peak_context: int | None
    tokens: int | None
    uncached_input: int | None
    cache_read: int | None
    cache_write: int | None
    output_tokens: int | None
    tool_chars: tuple[tuple[str, int], ...] | None
    metadata_chars: int | None
    data_chars: int | None
    metadata_precision: float | None
    context_objects: int | None
    failed_sql: int | None
    blocked_calls: int | None
    sql_statements: int | None
    genie_calls: int | None
    layer_calls: int | None
    turns_before_data: int | None
    duration_s: float | None
    gateway_micros: int | None
    warehouse_micros: int | None
    genie_micros: int | None
    recall: float | None
    decoy_use: bool | None
    crossing: str | None


@dataclass(frozen=True)
class ArmReport:
    arm: Arm
    planned: tuple[str, ...]
    paired_exclusions: tuple[str, ...]
    effort_exclusions: tuple[str, ...]
    strict: Measure
    strict_without_f1: Measure
    failures: tuple[tuple[str, int], ...]
    failed_quotes: Measure
    all_attempt_policy_break: Measure
    peak_context: Measure
    tokens: Measure
    uncached_input: Measure
    cache_read: Measure
    cache_write: Measure
    output_tokens: Measure
    metadata_chars: Measure
    data_chars: Measure
    metadata_precision: Measure
    tool_chars: tuple[tuple[str, Measure], ...]
    gateway_micros: Measure
    warehouse_micros: Measure
    genie_micros: Measure
    marginal_micros: Measure
    duration_s: Measure
    gateway_micros_per_strict: float | None
    marginal_micros_per_strict: float | None
    seconds_per_strict: float | None
    strict_per_1k_tokens: float | None
    strict_per_gateway_dollar: float | None
    strict_per_marginal_dollar: float | None
    retries: Measure
    failed_sql: Measure
    blocked_calls: Measure
    sql_statements: Measure
    genie_calls: Measure
    layer_calls: Measure
    turns_before_data: Measure


@dataclass(frozen=True)
class RouteRow:
    arm: Arm
    cross_source: tuple[str, ...]
    recall: Measure
    decoy_use: Measure
    strict: Measure
    crossings: tuple[tuple[str, int], ...]
    common_recall: Measure
    common_decoy_use: Measure
    common_strict: Measure


@dataclass(frozen=True)
class SectionSpend:
    gateway_known_micros: int
    model_known_micros: int
    extractor_known_micros: int
    warehouse_known_micros: int
    genie_known_micros: int
    gateway_unknown: tuple[str, ...]
    warehouse_unknown: tuple[str, ...]
    genie_unknown: tuple[str, ...]
    unresolved_traces: tuple[str, ...]
    active_runs: tuple[str, ...]


type GateState = Literal["pass", "fail", "missing", "not applicable"]


@dataclass(frozen=True)
class Gate:
    state: GateState
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReleaseRow:
    section: str
    planned: tuple[str, ...]
    spend: SectionSpend
    gates: tuple[tuple[str, Gate], ...]

    @property
    def releasable(self) -> bool:
        return all(g.state in ("pass", "not applicable") for _, g in self.gates)


@dataclass(frozen=True)
class CostGap:
    """Descriptive gateway cost difference with equal question weighting."""

    arms: Pair
    questions: tuple[str, ...]
    missing_questions: tuple[str, ...]
    mean_micros: float | None
    ci95_micros: tuple[float, float] | None


@dataclass(frozen=True)
class ReplicateAgreement:
    arm: Arm
    questions: tuple[str, ...]
    missing_questions: tuple[str, ...]
    share_equal: float | None


@dataclass(frozen=True)
class SecondaryReport:
    runs: tuple[RunReport, ...]
    arms: tuple[ArmReport, ...]
    routes: tuple[RouteRow, ...]
    cost_gaps: tuple[CostGap, ...]
    replicate_agreement: tuple[ReplicateAgreement, ...]
    release: tuple[ReleaseRow, ...]
    unscored: tuple[str, ...]
    excluded_questions: tuple[str, ...]
    route_metadata_missing: tuple[str, ...]
    fixed_micros: tuple[tuple[str, int | None], ...]
    unattributed_spend: tuple[tuple[str, AttemptSpend], ...]


_SAVED_ATTEMPT = TypeAdapter(AttemptResult)
_FAILURE: Mapping[AttemptStatus, str] = {
    "infra_error": "F1",
    "context_overflow": "F3",
    "turn_limit": "F4",
    "empty": "F5",
    "cutoff": "F8",
    "refusal": "refusal",
    "failed": "failed",
    "interrupted": "interrupted",
}
_METADATA_TOOLS = frozenset(
    {
        *SAMPLE_TOOLS,
        *UC_DESCRIBE_TOOLS,
        "sf_describe_object",
        "list_tables",
        "get_context",
        "uc_get_context",
        "sf_get_context",
        "describe_object",
    }
)
_SMOKE_LIMIT_MICROS = 370_000


@dataclass(frozen=True)
class _Part:
    trace: Trace
    result: AttemptResult
    calls: tuple[ToolEvidence, ...]
    messages: Mapping[str, ToolMessage]
    duration_s: float | None


def _read_part(
    evidence: SecondaryEvidence,
    manifest: Manifest,
    run: Scenario,
    trace: Trace,
) -> _Part:
    roots = [s for s in trace.data.spans if s.parent_id is None]
    if len(roots) != 1:
        raise ValueError(f"Invalid root span for {run.run_id}")
    root = roots[0]
    trace_id = trace.info.trace_id
    try:
        result = _SAVED_ATTEMPT.validate_json(json.dumps(root.outputs), strict=True)
    except ValidationError:
        raise ValueError(f"Invalid stored attempt for {run.run_id}") from None
    tags = {
        "run_id": run.run_id,
        "attempt_id": result.attempt_id,
        "question_id": run.question_id,
        "arm": run.arm,
        "warehouse": manifest.platform,
    }
    if result.trace_id != trace_id or not tags.items() <= trace.info.tags.items():
        raise ValueError(f"Unrelated trace for {run.run_id}")
    calls = result.artifacts
    check_calls(trace, result, run.run_id)
    by_id = {c["tool_call_id"]: c for c in calls}
    if len(by_id) != len(calls) or any(
        c["run_id"] != run.run_id
        or c["attempt_id"] != result.attempt_id
        or c["arm"] != run.arm
        or c["question_id"] != run.question_id
        or c["warehouse"] != manifest.platform
        or c["experiment_id"] != trace.info.tags.get("manifest")
        for c in calls
    ):
        raise ValueError(f"Unrelated or duplicate artifact for {run.run_id}")
    messages = evidence.tool_messages.get(trace_id, ())
    indexed = {m.tool_call_id: m for m in messages}
    if len(indexed) != len(messages) or any(
        uid not in by_id or m.artifact != by_id[uid] for uid, m in indexed.items()
    ):
        raise ValueError(f"Unrelated or duplicate message for {run.run_id}")
    stop = root.end_time_ns
    if stop is not None and stop < root.start_time_ns:
        raise ValueError(f"Reversed trace time for {run.run_id}")
    return _Part(
        trace,
        result,
        calls,
        indexed,
        (stop - root.start_time_ns) / 1e9 if stop is not None else None,
    )


@dataclass(frozen=True)
class _Chain:
    parts: tuple[_Part, ...]
    complete: bool

    @property
    def attempt_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(p.result.attempt_id for p in self.parts))

    @property
    def final(self) -> _Part | None:
        return self.parts[-1] if self.complete and self.parts else None

    @property
    def calls(self) -> tuple[tuple[ToolEvidence, ToolMessage | None], ...]:
        return tuple(
            (c, p.messages.get(c["tool_call_id"])) for p in self.parts for c in p.calls
        )


def _chain_parts(parts: tuple[_Part, ...], trace_ids: tuple[str, ...]) -> _Chain:
    if tuple(p.trace.info.trace_id for p in parts) != trace_ids:
        return _Chain(parts, False)
    seen: set[str] = set()
    calls: set[tuple[str, str]] = set()
    previous: _Part | None = None
    for p in parts:
        result = p.result
        if previous and previous.result.status == "interrupted":
            if (
                result.attempt_id != previous.result.attempt_id
                or result.previous_trace_id != previous.result.trace_id
                or previous.trace.info.tags.get("continued_by") != result.trace_id
            ):
                raise ValueError("Broken native trace continuation")
        elif (
            result.attempt_id in seen
            or result.previous_trace_id is not None
            or (previous and previous.result.status != "infra_error")
        ):
            raise ValueError("Unexpected native attempt order")
        segment_calls = {(result.attempt_id, c["tool_call_id"]) for c in p.calls}
        if calls & segment_calls:
            raise ValueError("Duplicate tool call in native continuation")
        calls.update(segment_calls)
        seen.add(result.attempt_id)
        previous = p
    return _Chain(parts, True)


def _total(values: tuple[int | None, ...]) -> int | None:
    known = [v for v in values if v is not None]
    return sum(known) if len(known) == len(values) else None


@dataclass(frozen=True)
class _TokenTotals:
    peak: int | None = None
    total: int | None = None
    uncached: int | None = None
    cache_read: int | None = None
    cache_write: int | None = None
    output: int | None = None


def _tokens(usage: tuple[UsageMetadata | None, ...], complete: bool) -> _TokenTotals:
    if not complete or any(u is None for u in usage):
        return _TokenTotals()
    observed = [u for u in usage if u is not None]
    inputs = [u["input_tokens"] for u in observed]
    outputs = [u["output_tokens"] for u in observed]
    reads = tuple(u.get("input_token_details", {}).get("cache_read") for u in observed)
    writes = tuple(
        u.get("input_token_details", {}).get("cache_creation") for u in observed
    )
    if (
        any(
            x < 0
            for x in (
                *inputs,
                *outputs,
                *(x for x in (*reads, *writes) if x is not None),
            )
        )
        or any(
            u["total_tokens"] != u["input_tokens"] + u["output_tokens"]
            for u in observed
        )
        or any(
            (r or 0) + (w or 0) > n
            for n, r, w in zip(inputs, reads, writes, strict=True)
        )
    ):
        raise ValueError("Inconsistent native token counts")
    cache_read, cache_write = _total(reads), _total(writes)
    uncached = (
        sum(inputs) - cache_read - cache_write
        if cache_read is not None and cache_write is not None
        else None
    )
    return _TokenTotals(
        max(inputs, default=0),
        sum(inputs + outputs),
        uncached,
        cache_read,
        cache_write,
        sum(outputs),
    )


def _template_matches(pattern: object, query: object) -> bool:
    if isinstance(pattern, exp.Placeholder):
        return isinstance(query, exp.Literal | exp.Null | exp.Placeholder)
    if isinstance(pattern, exp.Identifier):
        return (
            isinstance(query, exp.Identifier)
            and pattern.name.casefold() == query.name.casefold()
        )
    if isinstance(pattern, exp.Expr) and isinstance(query, exp.Expr):
        return type(pattern) is type(query) and all(
            _template_matches(pattern.args.get(key), query.args.get(key))
            for key in pattern.args.keys() | query.args.keys()
        )
    if isinstance(pattern, list) and isinstance(query, list):
        return len(pattern) == len(query) and all(
            _template_matches(a, b) for a, b in zip(pattern, query, strict=True)
        )
    return bool(pattern == query)


@dataclass(frozen=True)
class _Read:
    ordinary: frozenset[str]
    certified: frozenset[str]


def _logical(name: str, rules: RouteRules) -> tuple[str, ...]:
    name = name.casefold()
    if name in rules.sources:
        return rules.sources[name]
    if name.count(".") == 1:
        name = f"{rules.default_namespace}.{name}"
    return rules.sources.get(name, (name,))


def _table_read(table: exp.Table, rules: RouteRules) -> _Read | None:
    if isinstance(table.this, exp.SemanticView):
        # SQLGlot also visits the physical view as a table in this scope.
        view = table.this.this
        if (
            isinstance(view, exp.Table)
            and exp.table_name(view).casefold() in rules.sources
        ):
            return _Read(frozenset(), frozenset())
        return None
    name = exp.table_name(table)
    if isinstance(table.this, exp.Identifier):
        if table.db.casefold() == "information_schema":
            return _Read(frozenset(), frozenset())
        if table.db or name.casefold() in rules.sources:
            return _Read(frozenset(_logical(name, rules)), frozenset())
        return None
    sources = rules.certified_functions.get(name.casefold())
    return _Read(frozenset(), frozenset(sources)) if sources is not None else None


def _physical_tables(tree: exp.Query) -> Iterator[exp.Table]:
    for scope in traverse_scope(tree):
        for table in scope.tables:
            if table.db or not isinstance(
                scope.sources.get(table.alias_or_name), Scope
            ):
                yield table


def _query_reads(
    tree: exp.Expr,
    rules: RouteRules,
    templates: tuple[tuple[exp.Expr, tuple[str, ...]], ...],
) -> _Read | None:
    if isinstance(tree, exp.Describe | exp.Show):
        return _Read(frozenset(), frozenset())
    if not isinstance(tree, exp.Query):
        return None
    for pattern, sources in templates:
        if _template_matches(pattern, tree):
            return _Read(frozenset(), frozenset(sources))
    ordinary: set[str] = set()
    certified: set[str] = set()
    for table in _physical_tables(tree):
        read = _table_read(table, rules)
        if read is None:
            return None
        ordinary.update(read.ordinary)
        certified.update(read.certified)
    for source in tree.find_all(exp.TableFromRows):
        call = source.this
        name = (
            call.sql().split("(", 1)[0].casefold() if isinstance(call, exp.Expr) else ""
        )
        if name not in rules.certified_functions:
            return None
        certified.update(rules.certified_functions[name])
    return _Read(frozenset(ordinary), frozenset(certified))


def _read_sql(sql: str, platform: str, rules: RouteRules) -> tuple[_Read, ...] | None:
    try:
        trees = sqlglot.parse(sql, read=platform, error_message_context=0)
        templates = tuple(
            (sqlglot.parse_one(template, read=platform), tables)
            for template, tables in rules.certified_queries.items()
        )
    except SqlglotError:
        return None
    reads = [_query_reads(tree, rules, templates) if tree else None for tree in trees]
    if not reads or None in reads:
        return None
    return tuple(read for read in reads if read is not None)


def _crossing(reads: tuple[_Read, ...], platform: str, rules: RouteRules) -> str:
    if platform == "snowflake":
        return "not applicable"
    catalogs = set(rules.crossing_catalogs)
    observed = [{t.split(".")[0] for t in read.ordinary} & catalogs for read in reads]
    if any(r.certified for r in reads):
        return "certified plus SQL" if any(observed) else "certified only"
    if not catalogs:
        return "unknown"
    if any(row == catalogs for row in observed):
        return "one federated query"
    return "several queries" if set().union(*observed) == catalogs else "did not cross"


def _genie_missing(call: ToolEvidence, name: str | None) -> bool:
    if name != "genie_ask" and "genie" not in call:
        return False
    return any(s["status"] == "missing" for s in call["statements"]) or (
        call["status"] == "success" and not any(s["sql"] for s in call["statements"])
    )


def _reads(
    calls: tuple[tuple[ToolEvidence, ToolMessage | None], ...],
    platform: str,
    rules: RouteRules,
    *,
    agent_only: bool = False,
) -> tuple[_Read, ...] | None:
    reads: list[_Read] = []
    for call, message in calls:
        name = message.name if message else None
        if agent_only and (name == "genie_ask" or "genie" in call):
            continue
        if _genie_missing(call, name):
            return None
        if name in _METADATA_TOOLS:
            continue
        for statement in call["statements"]:
            if statement["status"] == "blocked":
                continue
            sql = statement["sql"]
            if not name or statement["status"] == "missing" or not sql:
                return None
            parsed = _read_sql(sql, platform, rules)
            if parsed is None:
                return None
            reads.extend(parsed)
    return tuple(reads)


def _described_objects(result: Mapping[str, JsonValue], arm: Arm) -> list[JsonValue]:
    if arm == "N":
        tables = result.get("tables")
        return (
            [t.get("table") if isinstance(t, dict) else None for t in tables]
            if isinstance(tables, list)
            else [None]
        )
    if arm in ("S", "D"):
        name = result.get("object")
        if result.get("found") is False and isinstance(name, str):
            return [f"not.found.{name}"]
        return [name]
    return [result.get("table")]


def _context_names(
    calls: tuple[tuple[ToolEvidence, ToolMessage | None], ...],
    arm: Arm,
    rules: RouteRules,
) -> frozenset[str] | None:
    tools = {
        "W": SAMPLE_TOOLS,
        "K": SAMPLE_TOOLS,
        "D": frozenset(UC_DESCRIBE_TOOLS),
        "N": frozenset({"get_context"}),
        "S": frozenset({"sf_describe_object"}),
        "G": frozenset(),
    }
    shown: set[str] = set()
    for call, message in calls:
        if message is None:
            if call["status"] == "success":
                return None
            continue
        if message.name not in tools[arm] or message.status == "error":
            continue
        if not isinstance(message.content, str):
            return None
        try:
            result = PublicToolResult.model_validate_json(message.content).result
        except ValidationError:
            return None
        if not isinstance(result, dict):
            return None
        for shown_name in _described_objects(result, arm):
            if not isinstance(shown_name, str) or (
                shown_name.count(".") < 1 and shown_name.casefold() not in rules.sources
            ):
                return None
            shown.update(_logical(shown_name, rules))
    return frozenset(shown)


@dataclass(frozen=True)
class _ToolMetrics:
    chars: tuple[tuple[str, int], ...] | None
    failed_sql: int | None
    blocked_calls: int | None
    statements: int | None
    genie_calls: int | None
    f6: bool


def _tool_metrics(chain: _Chain) -> _ToolMetrics:
    chars: Counter[str] = Counter()
    have_chars = bool(chain.final)
    failed_sql = blocked = sent = genie_calls = 0
    f6 = unknown_statement = False
    named = bool(chain.final)
    for call, message in chain.calls:
        name = message.name if message else None
        genie = "genie" in call or name == "genie_ask"
        named &= bool(name) or genie
        genie_calls += genie
        have_chars &= (
            message is not None and bool(name) and isinstance(message.content, str)
        )
        if message and name and isinstance(message.content, str):
            chars[name] += len(message.content)
        executed = [
            s for s in call["statements"] if s["status"] in ("success", "failed")
        ]
        sent += len(executed)
        unknown_statement |= any(s["status"] == "missing" for s in call["statements"])
        failed_sql += sum(
            s["status"] == "failed"
            for s in executed
            if not genie and name not in _METADATA_TOOLS
        )
        failed = call["status"] != "success" or bool(
            message and message.status == "error"
        )
        blocked += (
            failed
            and not executed
            and not any(s["status"] == "missing" for s in call["statements"])
        )
        f6 |= failed or any(s["status"] == "failed" for s in executed)
    return _ToolMetrics(
        tuple(sorted(chars.items())) if have_chars else None,
        failed_sql if named and not unknown_statement else None,
        blocked if chain.final and not unknown_statement else None,
        sent if chain.final and not unknown_statement else None,
        genie_calls if named else None,
        f6,
    )


def _layer_use(  # noqa: C901
    chain: _Chain, arm: Arm, platform: str, rules: RouteRules | None
) -> tuple[int | None, int | None]:
    if not chain.final:
        return None, None
    first: int | None = None
    turn_count = layer = 0
    for part in chain.parts:
        for turn in part.trace.search_spans(name="model"):
            turn_count += 1
            for cid in turn.outputs.get("tool_call_ids") or ():
                if cid not in {c["tool_call_id"] for c in part.calls}:
                    continue  # A terminal model stop can suppress dispatch.
                message = part.messages.get(cid)
                if message is None or not message.name:
                    return None, None
                name = message.name
                is_layer = (
                    (arm == "D" and (name.startswith("uc_") or name == "genie_ask"))
                    or (arm == "S" and name.startswith("sf_"))
                    or (arm == "N" and name == "get_context")
                    or (arm == "G" and name == "genie_ask")
                )
                layer += is_layer
                data = (
                    is_layer
                    and name not in (*UC_DESCRIBE_TOOLS, "sf_describe_object")
                    and arm != "N"
                )
                if name == "run_sql":
                    if rules is None:
                        return None, None
                    call = next(c for c in part.calls if c["tool_call_id"] == cid)
                    reads = _reads(((call, message),), platform, rules)
                    if reads is None:
                        return None, None
                    layer += sum(bool(r.certified) for r in reads) if arm == "N" else 0
                    data |= any(r.ordinary or r.certified for r in reads)
                if data and first is None:
                    first = turn_count - 1
    return layer, first


@dataclass(frozen=True)
class _Charges:
    model: int
    extractor: int
    warehouse: int
    genie: int
    unknown_gateway: tuple[str, ...]
    unknown_warehouse: tuple[str, ...]
    unknown_genie: tuple[str, ...]

    @property
    def gateway(self) -> int:
        return self.model + self.extractor


def _charges(
    evidence: SecondaryEvidence, chain: _Chain, outcome: Outcome | None
) -> _Charges:
    unknown_gateway, unknown_warehouse, unknown_genie = [], [], []
    model = extractor = warehouse = genie = 0
    for aid in chain.attempt_ids:
        charge = evidence.spend.get(aid, AttemptSpend(None, None, None, None))
        needs_extract = (
            aid in evidence.extracts
            or (
                chain.final is not None
                and aid == chain.final.result.attempt_id
                and chain.final.result.status == "answered"
            )
            or bool(
                outcome and aid == outcome.attempt_id and outcome.status == "answered"
            )
        )
        if charge.model_micros is None or (
            needs_extract and charge.extractor_micros is None
        ):
            unknown_gateway.append(aid)
        if charge.warehouse_micros is None:
            unknown_warehouse.append(aid)
        if charge.genie_micros is None:
            unknown_genie.append(aid)
        model += charge.model_micros or 0
        extractor += charge.extractor_micros or 0
        warehouse += charge.warehouse_micros or 0
        genie += charge.genie_micros or 0
    return _Charges(
        model,
        extractor,
        warehouse,
        genie,
        tuple(unknown_gateway),
        tuple(unknown_warehouse),
        tuple(unknown_genie),
    )


def _audited(  # noqa: PLR0913
    chain: _Chain,
    audits: Mapping[str, AttemptAudit],
    manifest: Manifest,
    run: Scenario,
    question: QuestionRoute | None,
    *,
    outcome: Outcome | None,
) -> tuple[bool, bool | None]:
    checks = [audits.get(aid) for aid in chain.attempt_ids]
    complete = bool(chain.final and question is not None and outcome)
    violation = bool(outcome and outcome.any_policy_break)
    for aid, audit in zip(chain.attempt_ids, checks, strict=True):
        if audit is None:
            complete = False
            continue
        if audit.run_id != run.run_id:
            raise ValueError(f"Unrelated audit for {run.run_id}")
        parts = tuple(p for p in chain.parts if p.result.attempt_id == aid)
        calls = tuple(c for p in parts for c in p.calls)
        if (
            chain.complete
            and question is not None
            and parts[-1].result.status != "interrupted"
        ) and audit.evidence_digest != evidence_digest(
            manifest.digest, calls, question.forbidden_tables
        ):
            complete = False
        violation |= audit.policy_break is True
        complete &= not audit.missing and not audit.unchecked
    complete &= not (outcome is None or outcome.any_policy_break is None)
    return complete, True if violation else False if complete else None


def _extract_status(
    chain: _Chain,
    evidence: SecondaryEvidence,
    manifest: Manifest,
    outcome: Outcome | None,
) -> tuple[str | None, int | None]:
    if chain.final is None:
        return None, None
    final = chain.final.result
    extract = evidence.extracts.get(final.attempt_id)
    if final.status != "answered":
        if extract is not None:
            raise ValueError("Extraction on a non-answer")
        return None, 0
    if extract is None or extract.revision != manifest.extractor:
        return None, None
    if outcome is not None:
        if (
            manifest.support_policy == "value-v2"
            and outcome.extraction_status == "unsupported"
            and outcome.scores.disputes
            and outcome.strict is None
            and extract.status == "eligible"
        ):
            return "unsupported", 0
        if extract.status != outcome.extraction_status:
            return None, None
    last = extract.events[-1]
    return extract.status, len(last.failed) if last.outcome in (
        "unquoted",
        "validated",
    ) else (None if extract.status != "eligible" else 0)


def _run_report(  # noqa: PLR0913
    manifest: Manifest,
    evidence: SecondaryEvidence,
    run: Scenario,
    chain: _Chain,
    trace_ids: tuple[str, ...],
    *,
    outcome: Outcome | None,
    audits: Mapping[str, AttemptAudit],
    charges: _Charges,
) -> RunReport:
    final = chain.final
    status = final.result.status if final else None
    section = evidence.sections.get(run.section)
    terminal = bool(
        section
        and run.run_id in section.finished
        and status not in (None, "failed", "interrupted")
    )
    if (
        final
        and outcome
        and (
            outcome.attempt_id != final.result.attempt_id
            or outcome.trace_id != final.result.trace_id
            or outcome.status != status
        )
    ):
        raise ValueError(f"Unrelated final outcome for {run.run_id}")
    if (
        terminal
        and status == "infra_error"
        and outcome
        and (outcome.strict, outcome.scores.lenient_strict) != (0, 0)
    ):
        raise ValueError(f"Invalid exhausted F1 score for {run.run_id}")
    question = evidence.questions.get(run.question_id)
    audit_ok, policy_break = _audited(
        chain, audits, manifest, run, question, outcome=outcome
    )
    usage = tuple(u for p in chain.parts for u in p.result.usage)
    tokens = _tokens(usage, final is not None)
    tools = _tool_metrics(chain)
    seen = tuple(
        (c, m)
        for c, m in chain.calls
        if final and c["attempt_id"] == final.result.attempt_id
    )
    f7 = any(_genie_missing(c, m.name if m else None) for c, m in seen)
    failure = _FAILURE.get(status) if status else None
    if section and run.run_id in section.gateway_refusals:
        failure = "F2"
    if failure == "F1" and not terminal:
        failure = "infra attempt pending"
    failures = sorted(
        [
            f
            for f, flag in (
                (failure, True),
                ("F6", tools.f6),
                ("F7", f7),
            )
            if f and flag
        ]
    )
    rules = evidence.route_rules
    recall = decoy = crossing = precision = None
    context = None
    if rules and final:
        routable = status not in ("infra_error", "context_overflow", "cutoff")
        reads = _reads(seen, manifest.platform, rules) if routable else None
        if reads is not None:
            read = frozenset().union(*(r.ordinary | r.certified for r in reads))
            crossing = _crossing(reads, manifest.platform, rules)
            if question and question.tables_of_record:
                required = set(question.tables_of_record)
                recall = len(required & read) / len(required)
                decoy = bool(read.intersection(question.decoys))
        elif routable and question and question.cross_source:
            crossing = "unknown"
        context = _context_names(chain.calls, run.arm, rules)
        agent_reads = _reads(chain.calls, manifest.platform, rules, agent_only=True)
        if context and agent_reads is not None:
            hit = frozenset().union(*(r.ordinary | r.certified for r in agent_reads))
            precision = len(context & hit) / len(context)
    extraction, failed_quotes = _extract_status(chain, evidence, manifest, outcome)
    layer, first_data = _layer_use(chain, run.arm, manifest.platform, rules)
    times = [p.duration_s for p in chain.parts if p.duration_s is not None]
    missing = tuple(
        label
        for label, absent in (
            ("trace", final is None),
            ("outcome", outcome is None),
            ("terminal receipt", not terminal),
            ("audit", not audit_ok),
            ("extraction", status == "answered" and extraction is None),
            ("model usage", tokens.total is None),
            ("cache breakdown", tokens.uncached is None),
            ("tool messages", tools.chars is None),
            ("route metadata", question is None),
            ("route rules", rules is None),
            ("route", bool(question and question.cross_source and recall is None)),
            ("context names", context is None),
        )
        if absent
    )
    data = (
        sum(n for name, n in tools.chars if name == "run_sql")
        if tools.chars is not None
        else None
    )
    meta = (
        sum(n for name, n in tools.chars if name != "run_sql")
        if tools.chars is not None
        else None
    )
    return RunReport(
        run_id=run.run_id,
        arm=run.arm,
        question_id=run.question_id,
        section=run.section,
        trace_ids=trace_ids,
        attempt_ids=chain.attempt_ids,
        status=status,
        terminal=terminal,
        strict=outcome.strict if terminal and outcome else None,
        fact_score=outcome.scores.fact_score if terminal and outcome else None,
        old_score=outcome.scores.old if terminal and outcome else None,
        over_refusal=outcome.scores.over_refusal if terminal and outcome else None,
        extraction_status=extraction,
        failed_quotes=failed_quotes,
        any_policy_break=policy_break,
        audit_complete=audit_ok,
        failures=tuple(failures),
        missing=missing,
        retries=len(chain.attempt_ids) - 1 if final else None,
        model_calls=len(usage) if final else None,
        peak_context=tokens.peak,
        tokens=tokens.total,
        uncached_input=tokens.uncached,
        cache_read=tokens.cache_read,
        cache_write=tokens.cache_write,
        output_tokens=tokens.output,
        tool_chars=tools.chars,
        metadata_chars=meta,
        data_chars=data,
        metadata_precision=precision,
        context_objects=len(context) if context is not None else None,
        failed_sql=tools.failed_sql,
        blocked_calls=tools.blocked_calls,
        sql_statements=tools.statements,
        genie_calls=tools.genie_calls,
        layer_calls=layer,
        turns_before_data=first_data,
        duration_s=sum(times) if final and len(times) == len(chain.parts) else None,
        gateway_micros=charges.gateway
        if final and not charges.unknown_gateway
        else None,
        warehouse_micros=charges.warehouse
        if final and not charges.unknown_warehouse
        else None,
        genie_micros=charges.genie if final and not charges.unknown_genie else None,
        recall=recall,
        decoy_use=decoy,
        crossing=crossing,
    )


def _measure(
    rows: Sequence[RunReport], value: Callable[[RunReport], float | None]
) -> Measure:
    observed, missing = [], []
    for row in rows:
        got = value(row)
        if got is None:
            missing.append(row.run_id)
        else:
            observed.append(got)
    return Measure(
        tuple(row.run_id for row in rows),
        tuple(missing),
        float(mean(observed)) if observed and not missing else None,
    )


def _strict(rows: Sequence[RunReport]) -> Measure:
    # Keep equal question weights. An unobserved replicate withholds the estimate.
    measure = _measure(rows, lambda r: r.strict)
    if measure.missing:
        return measure
    values: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        if row.strict is not None:
            values[row.question_id].append(row.strict)
    return Measure(
        measure.eligible,
        measure.missing,
        float(mean(map(mean, values.values()))) if values else None,
    )


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    return numerator / denominator if numerator is not None and denominator else None


def _tool_size(name: str) -> Callable[[RunReport], float | None]:
    def chars(row: RunReport) -> float | None:
        return dict(row.tool_chars).get(name, 0) if row.tool_chars is not None else None

    return chars


def _arm_report(arm: Arm, rows: tuple[RunReport, ...], excluded: set[str]) -> ArmReport:
    scored = tuple(r for r in rows if r.run_id not in excluded)
    effort = tuple(r for r in scored if "F1" not in r.failures)
    wins = sum(r.strict == 1 for r in effort)
    spend = _measure(effort, lambda r: r.gateway_micros)
    marginal = _measure(
        effort, lambda r: _total((r.gateway_micros, r.warehouse_micros, r.genie_micros))
    )
    duration = _measure(effort, lambda r: r.duration_s)
    tokens = _measure(effort, lambda r: r.tokens)
    strict_effort = _measure(effort, lambda r: r.strict)
    strict_per_run = strict_effort.mean if not strict_effort.missing else None
    tool_names = sorted({n for r in effort for n, _ in r.tool_chars or ()})
    # No context object and no data turn are inapplicable only when positively
    # established. Missing telemetry stays in the respective eligible base.
    context_base = tuple(r for r in effort if r.context_objects != 0)
    data_base = tuple(
        r for r in effort if r.turns_before_data is not None or r.layer_calls is None
    )

    def per_strict(measure: Measure) -> float | None:
        total = (
            measure.mean * len(effort)
            if measure.mean is not None
            and not measure.missing
            and not strict_effort.missing
            else None
        )
        return _ratio(total, wins)

    def efficiency(measure: Measure, scale: int) -> float | None:
        return _ratio(
            strict_per_run * scale
            if strict_per_run is not None and not measure.missing
            else None,
            measure.mean,
        )

    return ArmReport(
        arm=arm,
        planned=tuple(r.run_id for r in rows),
        paired_exclusions=tuple(r.run_id for r in rows if r.run_id in excluded),
        effort_exclusions=tuple(r.run_id for r in scored if "F1" in r.failures),
        strict=_strict(scored),
        strict_without_f1=_strict(effort),
        failures=tuple(sorted(Counter(f for r in rows for f in r.failures).items())),
        failed_quotes=_measure(rows, lambda r: r.failed_quotes),
        all_attempt_policy_break=_measure(rows, lambda r: r.any_policy_break),
        peak_context=_measure(effort, lambda r: r.peak_context),
        tokens=tokens,
        uncached_input=_measure(effort, lambda r: r.uncached_input),
        cache_read=_measure(effort, lambda r: r.cache_read),
        cache_write=_measure(effort, lambda r: r.cache_write),
        output_tokens=_measure(effort, lambda r: r.output_tokens),
        metadata_chars=_measure(effort, lambda r: r.metadata_chars),
        data_chars=_measure(effort, lambda r: r.data_chars),
        metadata_precision=_measure(context_base, lambda r: r.metadata_precision),
        tool_chars=tuple((n, _measure(effort, _tool_size(n))) for n in tool_names),
        gateway_micros=spend,
        warehouse_micros=_measure(effort, lambda r: r.warehouse_micros),
        genie_micros=_measure(effort, lambda r: r.genie_micros),
        marginal_micros=marginal,
        duration_s=duration,
        gateway_micros_per_strict=per_strict(spend),
        marginal_micros_per_strict=per_strict(marginal),
        seconds_per_strict=per_strict(duration),
        strict_per_1k_tokens=efficiency(tokens, 1000),
        strict_per_gateway_dollar=efficiency(spend, 1_000_000),
        strict_per_marginal_dollar=efficiency(marginal, 1_000_000),
        retries=_measure(effort, lambda r: r.retries),
        failed_sql=_measure(effort, lambda r: r.failed_sql),
        blocked_calls=_measure(effort, lambda r: r.blocked_calls),
        sql_statements=_measure(scored, lambda r: r.sql_statements),
        genie_calls=_measure(scored, lambda r: r.genie_calls),
        layer_calls=_measure(scored, lambda r: r.layer_calls),
        turns_before_data=_measure(data_base, lambda r: r.turns_before_data),
    )


def _cost_gaps(arms: tuple[Arm, ...], rows: Sequence[RunReport]) -> tuple[CostGap, ...]:
    grouped: dict[Arm, dict[str, list[int | None]]] = {
        a: defaultdict(list) for a in arms
    }
    for row in rows:
        if "F1" not in row.failures:
            grouped[row.arm][row.question_id].append(row.gateway_micros)
    result = []
    pairs = dict.fromkeys(
        (
            *APPROVED_PAIRS["B3"].values(),
            *APPROVED_PAIRS["Snowflake"].values(),
            *APPROVED_PAIRS["G"].values(),
        )
    )
    for left, right in pairs:
        if left not in arms or right not in arms:
            continue
        a, b = grouped[left], grouped[right]
        questions, missing, gaps = [], [], []
        for q in sorted(a.keys() & b.keys()):
            lcost, rcost = _total(tuple(a[q])), _total(tuple(b[q]))
            if lcost is None or rcost is None:
                missing.append(q)
            else:
                questions.append(q)
                gaps.append(lcost / len(a[q]) - rcost / len(b[q]))
        interval = None
        if gaps and not missing:
            rng = np.random.default_rng(298895000)
            draws = rng.choice(gaps, size=(10000, len(gaps))).mean(axis=1)
            low, high = np.quantile(draws, (0.025, 0.975))
            interval = (float(low), float(high))
        result.append(
            CostGap(
                (left, right),
                tuple(questions),
                tuple(missing),
                mean(gaps) if gaps and not missing else None,
                interval,
            )
        )
    return tuple(result)


def _replicate_agreement(
    manifest: Manifest,
    rows: Sequence[RunReport],
) -> tuple[ReplicateAgreement, ...]:
    if len(manifest.phase.sections) < 2:
        return ()
    first, second, *_ = manifest.phase.sections
    scores = {(r.arm, r.question_id, r.section): r.strict for r in rows}
    result = []
    for arm in manifest.phase.arms:
        questions, missing, agree = [], [], []
        for q in manifest.phase.questions:
            a = scores.get((arm, q, first))
            b = scores.get((arm, q, second))
            if a is None or b is None:
                missing.append(q)
            else:
                questions.append(q)
                agree.append(a == b)
        result.append(
            ReplicateAgreement(
                arm,
                tuple(questions),
                tuple(missing),
                float(mean(agree)) if agree and not missing else None,
            )
        )
    return tuple(result)


def _route_rows(
    manifest: Manifest,
    rows: tuple[RunReport, ...],
    evidence: SecondaryEvidence,
    excluded: set[str],
) -> tuple[RouteRow, ...]:
    cross = tuple(
        r
        for r in rows
        if r.run_id not in excluded
        and (
            (q := evidence.questions.get(r.question_id)) is not None and q.cross_source
        )
    )
    partial = {r.question_id for r in cross if r.recall is None or r.strict is None}
    partial.update(r.question_id for r in rows if r.run_id in excluded)
    tables = []
    for arm in manifest.phase.arms:
        base = tuple(r for r in cross if r.arm == arm)
        routed = tuple(r for r in base if r.recall is not None)
        common = tuple(r for r in base if r.question_id not in partial)
        tables.append(
            RouteRow(
                arm,
                tuple(r.run_id for r in base),
                _measure(base, lambda r: r.recall),
                _measure(base, lambda r: r.decoy_use),
                _measure(routed, lambda r: r.strict),
                tuple(sorted(Counter(r.crossing or "missing" for r in base).items())),
                _measure(common, lambda r: r.recall),
                _measure(common, lambda r: r.decoy_use),
                _measure(common, lambda r: r.strict),
            )
        )
    return tuple(tables)


def _gate(state: GateState, ids: Sequence[str] = ()) -> Gate:
    return Gate(state, tuple(ids))


@dataclass(frozen=True)
class _SectionRun:
    row: RunReport
    chain: _Chain
    spend: _Charges


def _release_row(
    manifest: Manifest,
    evidence: SecondaryEvidence,
    section_name: str,
    records: tuple[_SectionRun, ...],
    unattributed: tuple[str, ...],
) -> ReleaseRow:
    section = evidence.sections.get(section_name)
    rows = tuple(r.row for r in records)
    planned = tuple(r.run_id for r in rows)
    active = section.active if section else ()
    missing = tuple(
        sorted(
            {
                tid
                for rec in records
                for tid in set(rec.row.trace_ids)
                - {part.trace.info.trace_id for part in rec.chain.parts}
            }
        )
    )
    spend = SectionSpend(
        gateway_known_micros=sum(r.spend.gateway for r in records),
        model_known_micros=sum(r.spend.model for r in records),
        extractor_known_micros=sum(r.spend.extractor for r in records),
        warehouse_known_micros=sum(r.spend.warehouse for r in records),
        genie_known_micros=sum(r.spend.genie for r in records),
        gateway_unknown=tuple(a for r in records for a in r.spend.unknown_gateway),
        warehouse_unknown=tuple(a for r in records for a in r.spend.unknown_warehouse),
        genie_unknown=tuple(a for r in records for a in r.spend.unknown_genie),
        unresolved_traces=missing,
        active_runs=active,
    )
    unfinished = tuple(
        r.run_id
        for r in rows
        if (
            not section
            or r.run_id not in section.finished
            or r.status in (None, "interrupted", "failed")
        )
    )
    unrecorded = tuple(r.run_id for r in rows if r.status is None)
    missing_extract = tuple(
        r.run_id for r in rows if r.status == "answered" and r.extraction_status is None
    )
    bad_extract = tuple(
        r.run_id
        for r in rows
        if r.extraction_status in ("unread", "outstanding", "unsupported")
        or (r.failed_quotes or 0) > 0
    )
    bad_pin = tuple(
        rec.row.run_id
        for rec in records
        if any(
            p.trace.info.tags.get("manifest") != manifest.digest
            for p in rec.chain.parts
        )
    )
    unchecked = tuple(r.run_id for r in rows if not r.audit_complete)
    breaks = tuple(r.run_id for r in rows if r.any_policy_break)
    no_score = tuple(r.run_id for r in rows if "outcome" in r.missing)
    unresolved = (*spend.gateway_unknown, *missing, *active)
    fixed_unknown = tuple(
        sorted(key for key, amount in evidence.fixed_micros.items() if amount is None)
    )
    g1 = (
        _gate("missing", planned)
        if section is None
        else _gate("fail", (section.stop,))
        if section.stop in ("infra_total", "infra_streak")
        else _gate("pass")
    )
    g2 = (
        _gate("missing", unrecorded)
        if unrecorded
        else _gate("fail", unfinished)
        if unfinished
        else _gate("pass")
    )
    g3 = (
        _gate("fail", (*bad_extract, *missing_extract))
        if bad_extract
        else _gate("missing", (*missing_extract, *unrecorded))
        if missing_extract or unrecorded
        else _gate("pass")
    )
    g4 = _gate("not applicable")
    if manifest.phase.name == "p0":
        if unresolved or unfinished or unattributed:
            g4 = _gate("missing", (*unresolved, *unfinished, *unattributed))
        else:
            g4 = _gate(
                "pass"
                if spend.gateway_known_micros <= _SMOKE_LIMIT_MICROS * len(planned)
                else "fail"
            )
    g5 = (
        _gate("missing")
        if evidence.leak is None
        else _gate(
            "pass"
            if evidence.leak.passed and evidence.leak.manifest_digest == manifest.digest
            else "fail"
        )
    )
    g6 = (
        _gate("fail", bad_pin or planned)
        if bad_pin or (section and section.manifest_digest != manifest.digest)
        else _gate("missing", unrecorded or planned)
        if unrecorded or section is None
        else _gate("pass")
    )
    return ReleaseRow(
        section_name,
        planned,
        spend,
        (
            ("G1", g1),
            ("G2", g2),
            ("G3", g3),
            ("G4", g4),
            ("G5", g5),
            ("G6", g6),
            ("audit", _gate("missing", unchecked) if unchecked else _gate("pass")),
            (
                "policy",
                _gate("fail", breaks)
                if breaks
                else _gate("missing", unchecked)
                if unchecked
                else _gate("pass"),
            ),
            ("outcomes", _gate("missing", no_score) if no_score else _gate("pass")),
            (
                "gateway spend",
                _gate("missing", unresolved or unfinished)
                if unresolved or unfinished
                else _gate("pass"),
            ),
            *(
                (label, _gate("missing", ids) if ids else _gate("pass"))
                for label, ids in (
                    ("warehouse spend", spend.warehouse_unknown),
                    ("genie spend", spend.genie_unknown),
                    ("fixed spend", fixed_unknown),
                    ("unattributed spend", unattributed),
                )
            ),
            (
                "section stop",
                _gate("missing")
                if not section
                else _gate("fail", (section.stop,))
                if section.stop
                else _gate("pass"),
            ),
        ),
    )


def _unique[T](pairs: Sequence[tuple[str, T]], label: str) -> dict[str, T]:
    indexed = dict(pairs)
    if len(indexed) != len(pairs):
        raise ValueError(f"Duplicate {label}")
    return indexed


def build_secondary_report(
    manifest: Manifest, evidence: SecondaryEvidence
) -> SecondaryReport:
    """Rebuild descriptive and release tables from stored native evidence.

    Route reads use final-attempt submitted SQL. Context, usage, time and
    effort costs retain all attempts and continuations. Time sums recorded
    segment durations. Effort tables exclude exhausted F1 and paired exclusions.
    Release spend keeps all known receipts, including unattributed receipts
    reported separately when trace or dispatch evidence is outstanding.
    Archived second-extractor agreement and verdict samples, c12 side-model
    comparisons, historical D/Genie splits and the archived platform parity
    register require their own evidence. They are outside this result.
    """
    schedule = manifest.phase.schedule()
    planned = {r.run_id: r.section for r in schedule}
    outcomes = _unique([(o.run_id, o) for o in evidence.outcomes], "outcome")
    traces = _unique([(t.info.trace_id, t) for t in evidence.traces], "trace")
    audits = _unique([(a.attempt_id, a) for a in evidence.audits], "audit")
    trace_ids = _unique(
        [
            (tid, rid)
            for section in evidence.sections.values()
            for rid, ids in section.attempts.items()
            for tid in ids
        ],
        "trace assignment",
    )
    if (
        not outcomes.keys() <= planned.keys()
        or not traces.keys() <= trace_ids.keys()
        or not evidence.tool_messages.keys() <= trace_ids.keys()
        or not evidence.sections.keys() <= set(manifest.phase.sections)
        or any(
            planned.get(rid) != section
            for section, item in evidence.sections.items()
            for rid in (
                *item.attempts,
                *item.finished,
                *item.active,
                *item.gateway_refusals,
            )
        )
        or any(
            set(item.finished) & set(item.active)
            or len(set(item.finished)) != len(item.finished)
            or len(set(item.active)) != len(item.active)
            for item in evidence.sections.values()
        )
    ):
        raise ValueError("Unrelated or conflicting section evidence")
    records: list[_SectionRun] = []
    attempt_owners: dict[str, str] = {}
    for run in schedule:
        section = evidence.sections.get(run.section)
        expected = section.attempts.get(run.run_id, ()) if section else ()
        chain = _chain_parts(
            tuple(
                _read_part(evidence, manifest, run, traces[tid])
                for tid in expected
                if tid in traces
            ),
            expected,
        )
        for aid in chain.attempt_ids:
            if attempt_owners.setdefault(aid, run.run_id) != run.run_id:
                raise ValueError("Attempt belongs to more than one run")
        outcome = outcomes.get(run.run_id)
        spend = _charges(evidence, chain, outcome)
        row = _run_report(
            manifest,
            evidence,
            run,
            chain,
            expected,
            outcome=outcome,
            audits=audits,
            charges=spend,
        )
        records.append(_SectionRun(row, chain, spend))
    rows = tuple(rec.row for rec in records)
    observed = {(r.question_id, r.arm, r.section) for r in rows if r.strict is not None}
    unscored = tuple(
        r.run_id
        for r in rows
        if r.strict is None and r.terminal and r.run_id in outcomes
    )
    dropped = {
        r.question_id
        for r in rows
        if r.run_id in unscored and (r.question_id, r.arm, r.section) not in observed
    }
    excluded = {r.run_id for r in rows if r.question_id in dropped} | set(unscored)
    if any(
        value is not None and (type(value) is not int or value < 0)
        for value in evidence.fixed_micros.values()
    ):
        raise ValueError("Invalid fixed charge")
    # Without a trace owner an amount cannot be assigned to any one section.
    # Keep each such receipt once and withhold release across the experiment.
    orphan_ids = tuple(sorted(evidence.spend.keys() - attempt_owners.keys()))
    release = tuple(
        _release_row(
            manifest,
            evidence,
            section,
            tuple(r for r in records if r.row.section == section),
            orphan_ids,
        )
        for section in manifest.phase.sections
    )
    unresolved_attempts = any(
        r.spend.unresolved_traces or r.spend.active_runs for r in release
    )
    if not unresolved_attempts and (
        orphan_ids or (audits.keys() | evidence.extracts.keys()) - attempt_owners.keys()
    ):
        raise ValueError("Unrelated attempt evidence")
    scored = tuple(r for r in rows if r.run_id not in excluded)
    return SecondaryReport(
        runs=rows,
        arms=tuple(
            _arm_report(a, tuple(r for r in rows if r.arm == a), excluded)
            for a in manifest.phase.arms
        ),
        routes=_route_rows(manifest, rows, evidence, excluded),
        cost_gaps=_cost_gaps(manifest.phase.arms, scored),
        replicate_agreement=_replicate_agreement(manifest, scored),
        release=release,
        unscored=unscored,
        excluded_questions=tuple(sorted(dropped)),
        route_metadata_missing=tuple(
            r.run_id for r in rows if r.question_id not in evidence.questions
        ),
        fixed_micros=tuple(sorted(evidence.fixed_micros.items())),
        unattributed_spend=tuple((aid, evidence.spend[aid]) for aid in orphan_ids),
    )
