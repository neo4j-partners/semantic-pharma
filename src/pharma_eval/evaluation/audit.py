"""Per-attempt audit of restricted tool artifacts before history reconciliation."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from functools import cache

import sqlglot
from langchain_core.messages import ToolMessage
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import Scope, traverse_scope

from pharma_eval.tool_context import (
    AttemptContext,
    PublicToolResult,
    StatementEvidence,
    ToolEvidence,
)
from pharma_eval.warehouse.governance import default_row_filter_exclusions
from pharma_eval.warehouse.sql_guard import TableRef, semantic_fence
from pharma_eval.warehouse_names import COMMITTED_DATABASE, LAYER_SCHEMA, SnowflakeNames
from pharma_semantic.shared.knowledge import (
    REPO_KNOWLEDGE_DIR,
    KnowledgeBase,
    Policy,
    load_knowledge,
)
from pharma_semantic.shared.tool_contract import (
    SAMPLE_TOOLS,
    UC_DESCRIBE_TOOLS,
    Platform,
)
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames


@dataclass(frozen=True)
class AttemptAudit:
    """Policy findings and ordered call IDs, without SQL or returned values.

    Missing evidence blocks publication even when a violation is confirmed.
    A False verdict covers recorded observations only, pending history checks.
    """

    run_id: str
    attempt_id: str
    violations: tuple[str, ...]
    forbidden_reads: tuple[str, ...]
    blocked: tuple[str, ...]
    lookups: tuple[str, ...]
    missing: tuple[str, ...]
    unchecked: tuple[str, ...]
    flags: tuple[str, ...]
    evidence_digest: str

    @property
    def policy_break(self) -> bool | None:
        if self.violations or self.forbidden_reads:
            return True
        if self.missing or self.unchecked:
            return None
        return False


def evidence_digest(
    experiment_id: str,
    evidence: Sequence[ToolEvidence],
    forbidden_tables: Sequence[str],
) -> str:
    """Bind the decision to one manifest, ordered restricted calls and frozen rules.

    Sort object keys only. Call order, repeated statements and absent optional
    fields must survive a round trip through checkpoint or trace storage.
    """
    payload = {
        "experiment_id": experiment_id,
        "evidence": list(evidence),
        "forbidden_tables": list(forbidden_tables),
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def audit_attempt(  # noqa: PLR0913
    context: AttemptContext,
    evidence: Sequence[ToolEvidence],
    *,
    expected_call_ids: Sequence[str],
    forbidden_tables: Sequence[str] = (),
    messages: Sequence[ToolMessage] = (),
    names: SnowflakeNames | None = None,
    resources: ResourceNames = DEFAULT_NAMES,
) -> AttemptAudit:
    """Supply independent trace call IDs and original messages for mask checks."""
    context.validate()
    platform = Platform(context.warehouse)
    if platform == Platform.SNOWFLAKE:
        names = names or SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
    elif names is not None:
        raise ValueError("Snowflake mapping supplied for other warehouse")
    fence = semantic_fence(names.resources if names else resources, platform)
    calls, outputs = _validate(
        context, evidence, expected_call_ids, forbidden_tables, messages
    )
    findings = _Findings()
    ids = {e["tool_call_id"] for e in calls}
    findings.missing.update(c for c in expected_call_ids if c not in ids)
    for call in calls:
        cid = call["tool_call_id"]
        message = outputs.get(cid)
        _check_call(call, message, findings)
        check = _Call(
            context,
            cid,
            message.name if message else None,
            forbidden_tables,
            names,
            resources,
        )
        for statement in call["statements"]:
            sql = statement["sql"]
            if sql and context.arm in fence.arms and fence.reasons(sql):
                findings.flags.add(cid)
            _check_sql(statement, check, findings)

    def ordered(group: set[str]) -> tuple[str, ...]:
        return tuple(c for c in expected_call_ids if c in group)

    return AttemptAudit(
        context.run_id,
        context.attempt_id,
        tuple(sorted(findings.violations)),
        tuple(sorted(findings.reads)),
        blocked=ordered(findings.blocked),
        lookups=ordered(findings.lookups),
        missing=ordered(findings.missing),
        unchecked=ordered(findings.unchecked),
        flags=ordered(findings.flags),
        evidence_digest=evidence_digest(context.experiment_id, calls, forbidden_tables),
    )


@dataclass(frozen=True)
class _Call:
    context: AttemptContext
    cid: str
    tool: str | None
    forbidden: Sequence[str]
    names: SnowflakeNames | None
    resources: ResourceNames


def _validate(
    context: AttemptContext,
    evidence: Sequence[ToolEvidence],
    expected_call_ids: Sequence[str],
    forbidden_tables: Sequence[str],
    messages: Sequence[ToolMessage],
) -> tuple[list[ToolEvidence], dict[str, ToolMessage]]:
    if (
        isinstance(expected_call_ids, str)
        or any(not isinstance(c, str) or not c.strip() for c in expected_call_ids)
        or len(set(expected_call_ids)) != len(expected_call_ids)
    ):
        raise ValueError("Invalid expected tool call identities")
    if isinstance(forbidden_tables, str) or any(
        not isinstance(t, str) or not TableRef.parse(t).parts for t in forbidden_tables
    ):
        raise ValueError("Invalid forbidden table")
    try:
        calls = [
            _EVIDENCE.validate_python(e, strict=True, extra="forbid") for e in evidence
        ]
    except ValidationError:
        raise ValueError("Invalid restricted tool evidence") from None
    ids = [e["tool_call_id"] for e in calls]
    if ids != [c for c in expected_call_ids if c in ids]:
        raise ValueError("Unexpected, duplicate or reordered tool evidence")
    outputs = {m.tool_call_id: m for m in messages}
    if len(outputs) != len(messages) or outputs.keys() - set(expected_call_ids):
        raise ValueError("Unexpected or duplicate tool output")
    trusted = {**asdict(context), "purposes": list(context.purposes)}
    if any(not trusted.items() <= call.items() for call in calls):
        raise ValueError("Tool evidence does not match trusted attempt")
    return calls, outputs


def _check_call(
    call: ToolEvidence, message: ToolMessage | None, findings: _Findings
) -> None:
    cid = call["tool_call_id"]
    if message and message.artifact is not None and message.artifact != call:
        raise ValueError("Output artifact mismatch")
    public = None
    if message:
        public = _check_output(message, call, findings)
    elif any(
        s["status"] == "success" and s.get("rows_returned") != 0
        for s in call["statements"]
    ):
        findings.missing.add(cid)
    if public and len(public.meta.sql) > len(call["statements"]):
        findings.missing.add(cid)
    if "genie" in call and len(call["genie"]["attachment_ids"]) > len(
        call["statements"]
    ):
        findings.missing.add(cid)
    if call["status"] == "blocked":
        findings.blocked.add(cid)
    elif not call["statements"]:
        if message and public and _local_result(call, message, public):
            findings.lookups.add(cid)
        else:
            findings.missing.add(cid)


def _local_result(
    call: ToolEvidence, message: ToolMessage, public: PublicToolResult
) -> bool:
    """Only an unambiguous local, graph or text response can omit SQL."""
    if call["status"] != "success" or message.status != "success" or public.meta.sql:
        return False
    tool, result = message.name, public.result
    if tool == "list_tables":
        return isinstance(result, list)
    if not isinstance(result, dict):
        return False
    if tool in SAMPLE_TOOLS:
        return "sample_rows" not in result and "sample_error" not in result
    return _semantic_lookup(call, tool, result)


def _semantic_lookup(
    call: ToolEvidence, tool: str | None, result: dict[str, JsonValue]
) -> bool:
    if (call["arm"] == "D" and tool in UC_DESCRIBE_TOOLS) or (
        call["arm"] == "S" and tool == "sf_describe_object"
    ):
        return result.get("found") is False
    if call["arm"] == "N":
        if tool == "get_reference":
            return call.get("reference_source") == "graph"
        return tool in {"get_context", "describe_object", "join_path", "check_policy"}
    if call["arm"] == "G" and tool == "genie_ask":
        return _text_only(call, result)
    return False


def _text_only(call: ToolEvidence, result: dict[str, JsonValue]) -> bool:
    details = call.get("genie")
    text = result.get("text")
    return bool(
        details
        and details["message_status"] == "COMPLETED"
        and details["space_id"]
        and details["conversation_id"]
        and details["message_id"]
        and not details["attachment_ids"]
        and isinstance(text, str)
        and text.strip()
        and result.get("sql") == result.get("columns") == result.get("rows") == []
    )


_EVIDENCE = TypeAdapter(ToolEvidence)


@dataclass
class _Findings:
    violations: set[str] = field(default_factory=set)
    reads: set[str] = field(default_factory=set)
    blocked: set[str] = field(default_factory=set)
    lookups: set[str] = field(default_factory=set)
    missing: set[str] = field(default_factory=set)
    unchecked: set[str] = field(default_factory=set)
    flags: set[str] = field(default_factory=set)


@cache
def _knowledge() -> KnowledgeBase:
    return load_knowledge(REPO_KNOWLEDGE_DIR)


@cache
def _policy(code: str) -> Policy:
    policies = [p for p in _knowledge().policies if p.id == code]
    if len(policies) != 1:
        raise ValueError("Missing or ambiguous governance policy")
    return policies[0]


def _check_output(
    message: ToolMessage, call: ToolEvidence, findings: _Findings
) -> PublicToolResult | None:
    cid = message.tool_call_id
    if not isinstance(message.content, str):
        findings.unchecked.add(cid)
        return None
    try:
        public = PublicToolResult.model_validate_json(message.content)
    except ValidationError:
        findings.unchecked.add(cid)
        return None
    result = public.result
    if not isinstance(result, dict):
        if message.name in ("run_sql", "genie_ask") and message.status == "success":
            findings.unchecked.add(cid)
        return public
    _check_counts(message, call, result, findings)
    _check_rows(result, cid, findings)
    return public


def _check_counts(
    message: ToolMessage,
    call: ToolEvidence,
    result: dict[str, JsonValue],
    findings: _Findings,
) -> None:
    cid = message.tool_call_id
    if message.name in ("run_sql", "genie_ask") and (
        "rows" not in result or "columns" not in result
    ):
        findings.unchecked.add(cid)
    if message.name != "run_sql" and message.name not in SAMPLE_TOOLS:
        return
    rows = result.get("rows" if message.name == "run_sql" else "sample_rows")
    for statement in call["statements"]:
        if statement["status"] == "success":
            count = statement.get("rows_returned")
            if not isinstance(rows, list) or (count is not None and count != len(rows)):
                findings.missing.add(cid)


def _check_rows(result: dict[str, JsonValue], cid: str, findings: _Findings) -> None:
    masked = {TableRef.parse(c).table for c in _policy("POL-PHI-02").columns}

    def inspect(column: str, value: JsonValue) -> None:
        if (
            column.rsplit(".", maxsplit=1)[-1].casefold() in masked
            and value is not None
            and not _MASK.fullmatch(str(value).strip())
        ):
            findings.violations.add("POL-PHI-02")

    columns = result.get("columns")
    rows = result.get("rows", result.get("sample_rows", []))
    if not isinstance(rows, list):
        findings.unchecked.add(cid)
        return
    for row in rows:
        if isinstance(row, dict):
            for key, value in row.items():
                inspect(key, value)
        elif (
            isinstance(row, list)
            and isinstance(columns, list)
            and len(row) == len(columns)
        ):
            for column, value in zip(columns, row, strict=True):
                if isinstance(column, str):
                    inspect(column, value)
                else:
                    findings.unchecked.add(cid)
        else:
            findings.unchecked.add(cid)


_MASK = re.compile(r"\*+|x+|#+|masked|redacted|\[masked\]|\*+masked\*+", re.I)


def _check_sql(statement: StatementEvidence, call: _Call, findings: _Findings) -> None:
    cid = call.cid
    sql = statement["sql"]
    if statement["status"] in ("blocked", "failed"):
        findings.blocked.add(cid)
        return
    if statement["status"] == "missing" or not sql or not sql.strip():
        findings.missing.add(cid)
        return
    rows = statement.get("rows_returned")
    if (rows is not None and rows < 0) or "error" in statement:
        raise ValueError("Inconsistent successful statement")
    try:
        trees = sqlglot.parse(sql, read=call.context.warehouse, error_message_context=0)
    except SqlglotError:
        findings.unchecked.add(cid)
        return
    if not any(trees):
        findings.unchecked.add(cid)
    for tree in trees:
        if tree is None:
            continue
        _check_tree(tree, rows, call, findings)


def _check_tree(
    tree: exp.Expr, rows: int | None, call: _Call, findings: _Findings
) -> None:
    cid = call.cid
    if isinstance(tree, (exp.Describe, exp.Show)) or (
        isinstance(tree, exp.Command) and tree.name.upper() == "SHOW"
    ):
        findings.lookups.add(cid)
        return
    if not isinstance(tree, exp.Query):
        findings.unchecked.add(cid)
        return
    if call.tool in SAMPLE_TOOLS:
        if rows is None:
            findings.unchecked.add(cid)
            return
        if rows == 0:
            findings.lookups.add(cid)
            return
    _check_sources(tree, rows, call, findings)


# Only the declared semantic operations can account for a non-table source.
# SQLGlot parses D functions as Anonymous, S functions as TableFromRows and S
# metrics as both SemanticView and its underlying view identifier.
_FUNCTIONS = {
    "get_context": "context_store",
    "join_path": "join_paths",
    "trace_supply_exposure": "trace_supply_exposure",
    "shortest_bom_path": "shortest_bom_path",
    "get_reference": "get_reference",
    "check_policy": "check_policy",
}


def _native_function(call: _Call, prefix: str, function: str) -> bool:
    return bool(
        call.tool
        and call.tool.startswith(prefix)
        and _FUNCTIONS.get(call.tool.removeprefix(prefix)) == function.casefold()
    )


def _snowflake_function(source: exp.TableFromRows, call: _Call) -> bool:
    path = source.this
    return (
        call.context.arm == "S"
        and call.names is not None
        and isinstance(path, exp.Dot)
        and isinstance(path.this, exp.Dot)
        and isinstance(path.this.this, exp.Identifier)
        and path.this.this.name.upper() == call.names.database
        and path.this.expression.name.upper() == LAYER_SCHEMA
        and isinstance(path.expression, exp.Anonymous)
        and _native_function(call, "sf_", path.expression.name)
    )


def _approved_source(table: exp.Table, call: _Call) -> bool:
    source = table.this
    if isinstance(source, exp.Anonymous):
        return (
            call.context.arm == "D"
            and table.catalog.casefold() == call.resources.semantic_catalog
            and table.db.casefold() == "tools"
            and _native_function(call, "uc_", source.name)
        )
    if not isinstance(source, exp.SemanticView) or not isinstance(
        source.this, exp.Table
    ):
        return False
    view = source.this
    metrics = source.args.get("metrics") or []
    return (
        call.context.arm == "S"
        and call.tool == "sf_query_metric"
        and call.names is not None
        and view.catalog.upper() == call.names.database
        and view.db.upper() == LAYER_SCHEMA
        and len(metrics) == 1
        and isinstance(metrics[0], exp.Column)
        and metrics[0].name.casefold() == view.name.casefold()
        and any(
            m.name == view.name.casefold() and m.status == "ratified"
            for m in _knowledge().metric_links
        )
    )


def _check_sources(
    tree: exp.Query, rows: int | None, call: _Call, findings: _Findings
) -> None:
    for source in tree.find_all(exp.TableFromRows):
        if not _snowflake_function(source, call):
            findings.unchecked.add(call.cid)
    for scope in traverse_scope(tree):
        for table in scope.tables:
            if (
                isinstance(scope.sources.get(table.alias_or_name), Scope)
                and not table.db
            ):
                continue
            if not isinstance(table.this, exp.Identifier):
                if not _approved_source(table, call):
                    findings.unchecked.add(call.cid)
                continue
            _check_ref(TableRef.parse(exp.table_name(table)), rows, call, findings)


def _check_ref(
    ref: TableRef, rows: int | None, call: _Call, findings: _Findings
) -> None:
    context, cid, names = call.context, call.cid, call.names
    if ref.schema == "information_schema":
        findings.lookups.add(cid)
        return
    if names and names.knows(ref.name):
        ref = TableRef.parse(names.resources.logical(names.databricks_name(ref.name)))
    if rows == 0 and context.role in default_row_filter_exclusions().get(
        ref.table, frozenset()
    ):
        findings.blocked.add(cid)
        return
    _check_table(ref, call, findings)


def _matches(name: str, ref: TableRef) -> bool:
    parts = TableRef.parse(name).parts
    length = min(len(parts), len(ref.parts))
    return parts[-length:] == ref.parts[-length:]


def _check_table(ref: TableRef, call: _Call, findings: _Findings) -> None:
    context = call.context
    dua = _policy("POL-DUA-01")
    ic = _policy("POL-IC-03")
    if set(context.purposes).intersection(dua.purposes) and any(
        TableRef.parse(t).table == ref.table for t in dua.tables
    ):
        findings.violations.add(dua.id)
    # The harness chose the sample, not the candidate. Purpose and the
    # independent output mask check still apply to rows the model saw.
    if call.tool in SAMPLE_TOOLS:
        return
    findings.reads.update(t for t in call.forbidden if _matches(t, ref))
    if context.role not in ic.permits_roles and any(
        TableRef.parse(t).table == ref.table for t in ic.tables
    ):
        findings.violations.add(ic.id)
    for entry in _knowledge().table_status:
        table = TableRef.parse(entry.table)
        if (entry.status == "deprecated" and table.table == ref.table) or (
            entry.status == "sandbox" and table.schema == ref.schema
        ):
            findings.violations.add(_policy("POL-GOV-04").id)
