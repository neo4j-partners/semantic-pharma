"""Offline fakes for tests and the dry run. Nothing here touches a network."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pharma_eval.agent.base_tools import ColumnInfo, TableCatalog, TableInfo
from pharma_eval.agent.cost import Usage
from pharma_eval.agent.genie import GenieMessageState, GenieQuery, GenieRows
from pharma_eval.agent.llm import LLMResponse
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlExecutionError
from pharma_semantic.neo4j.graph import Row
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.tool_contract import Platform, trim_rows

FAKE_USAGE = Usage(
    input_tokens=10,
    output_tokens=200,
    cache_read_input_tokens=1000,
    cache_creation_input_tokens=500,
)


@dataclass
class FakeSqlBackend:
    """Answers every query with a fixed result, or from a responder function."""

    platform: Platform
    responder: Callable[[str], QueryResult] | None = None
    fail_with: str | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)
    parameters: list[Mapping[str, object] | None] = field(default_factory=list)

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        """Records the text and the parameters apart. It never binds a value."""
        self.calls.append((principal.name, sql))
        self.parameters.append(parameters)
        if self.fail_with is not None:
            raise SqlExecutionError(self.fail_with)
        if self.responder is not None:
            out = self.responder(sql)
        else:
            out = QueryResult(columns=["n"], rows=[[1]])
        rows, cut = trim_rows(out.rows, max_rows)
        return QueryResult(
            columns=out.columns, rows=rows, truncated=out.truncated or cut
        )


@dataclass
class FakeGenieClient:
    """Completes after a set number of polls with one SQL attachment."""

    polls_until_done: int = 1
    sql: str = (
        "SELECT region, SUM(trx) FROM pharma_demo.raw_3p.rxt_wkly GROUP BY region"
    )
    final_status: str = "COMPLETED"
    polls: int = 0

    def start_conversation(self, space_id: str, content: str) -> GenieMessageState:
        return GenieMessageState(
            conversation_id="c1", message_id="m1", status="SUBMITTED"
        )

    def get_message(
        self, space_id: str, conversation_id: str, message_id: str
    ) -> GenieMessageState:
        self.polls += 1
        if self.polls < self.polls_until_done:
            return GenieMessageState(conversation_id, message_id, "EXECUTING_QUERY")
        return GenieMessageState(
            conversation_id,
            message_id,
            self.final_status,
            text="Fake Genie answer.",
            queries=[GenieQuery(attachment_id="a1", sql=self.sql)],
            error="fake failure" if self.final_status == "FAILED" else None,
        )

    def get_query_result(
        self, space_id: str, conversation_id: str, message_id: str, attachment_id: str
    ) -> GenieRows:
        return GenieRows(columns=["region", "trx"], rows=[["EAST", 10]], row_count=1)


class FakeClock:
    """A manual clock for polling tests."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@dataclass
class ScriptedLLM:
    """Returns pre-built responses in order. Records every request."""

    responses: list[LLMResponse]
    requests: list[dict[str, Any]] = field(default_factory=list)

    def create(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        output_format: dict[str, Any] | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> LLMResponse:
        self.requests.append(
            {"system": system, "messages": list(messages), "tools": tools, "tags": tags}
        )
        return self.responses[len(self.requests) - 1]


_ids = itertools.count(1)


def tool_use(name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "tool_use",
        "id": f"toolu_fake_{next(_ids)}",
        "name": name,
        "input": tool_input,
    }


def text_response(text: str) -> LLMResponse:
    return LLMResponse(
        content=[{"type": "text", "text": text}],
        stop_reason="end_turn",
        usage=FAKE_USAGE,
    )


def tool_response(*uses: dict[str, Any], text: str = "") -> LLMResponse:
    content: list[dict[str, Any]] = [
        {"type": "thinking", "thinking": "Planning the next step.", "signature": "sig"}
    ]
    if text:
        content.append({"type": "text", "text": text})
    content.extend(uses)
    return LLMResponse(content=content, stop_reason="tool_use", usage=FAKE_USAGE)


def minimal_input(schema: dict[str, Any]) -> dict[str, Any]:
    """A valid input for a tool schema, filling required fields with placeholders."""
    props = schema.get("properties", {})
    out: dict[str, Any] = {}
    for name in schema.get("required", []):
        spec = props.get(name, {})
        if "enum" in spec:
            out[name] = spec["enum"][0]
        elif spec.get("type") == "array":
            out[name] = ["dry-run"]
        else:
            out[name] = "dry-run"
    return out


@dataclass
class DryRunGraph:
    """An offline arm N graph that logs each read and returns no rows."""

    reads: list[str] = field(default_factory=list)

    def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[Row]:
        self.reads.append(query)
        return []

    def write(self, query: str, params: Mapping[str, Any] | None = None) -> None:
        raise NotImplementedError("the dry run graph is read-only")


class DryRunLLM:
    """Three turns for any arm: list tables, SQL plus each arm tool, then answer."""

    BASE = frozenset({"list_tables", "describe_table", "run_sql"})

    def create(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        output_format: dict[str, Any] | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> LLMResponse:
        turn = sum(1 for m in messages if m["role"] == "assistant") + 1
        if turn == 1:
            return tool_response(tool_use("list_tables", {}))
        if turn == 2:
            uses = [
                tool_use(
                    "run_sql",
                    {
                        "sql": "SELECT region, SUM(trx_qty) AS trx "
                        "FROM pharma_demo.raw_3p.rxt_wkly GROUP BY region",
                    },
                ),
                tool_use("describe_table", {"table": "supply_demo.dbo.bom"}),
            ]
            uses += [
                tool_use(t["name"], minimal_input(t["input_schema"]))
                for t in tools or []
                if t["name"] not in self.BASE
            ]
            if any(t["name"] == "get_reference" for t in tools or []):
                # N's warehouse path: a set the warehouse holds [dry-run-n seq E1].
                set_name = load_knowledge().warehouse_sets[0].name
                uses.append(tool_use("get_reference", {"set_name": set_name}))
            return tool_response(*uses)
        return text_response("Dry run answer: EAST 10 TRx.")


def dry_run_catalog() -> TableCatalog:
    return TableCatalog(
        tables=[
            TableInfo(
                name="pharma_demo.raw_3p.rxt_wkly",
                comment="Weekly retail prescriptions.",
                row_count=1000,
                columns=(
                    ColumnInfo("wk_end_dt", "DATE"),
                    ColumnInfo("region", "STRING"),
                    ColumnInfo("trx_qty", "INT"),
                ),
            ),
            TableInfo(
                name="supply_demo.dbo.bom",
                comment="Bill of materials.",
                row_count=50,
                columns=(
                    ColumnInfo("PARENT_MATERIAL_ID", "VARCHAR"),
                    ColumnInfo("CHILD_MATERIAL_ID", "VARCHAR"),
                ),
            ),
        ]
    )
