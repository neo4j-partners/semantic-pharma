"""Contract C3: the tool input schemas and the JSON envelope every agent tool returns.

Every tool, for every arm, takes a JSON object and returns ``ToolResult.to_dict()``:
a ``result``, an optional ``error`` and a ``meta`` block that records the
platform, latency, rows returned and every SQL statement executed. The
``*_TOOL_SCHEMAS`` maps are the one definition of each tool's description and
input schema; the harness registry and the arm D mirrored functions derive from them.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, NamedTuple

from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

ROW_LIMIT = 200
RESULT_CHAR_LIMIT = 50_000
"""The most characters of row JSON one run_sql result returns, so one large cell
cannot pass the row limit. The largest result seen so far was about 34,000."""
TIMEOUT_S = 60
INPUT_WHITESPACE = " \t\n\r"
"""The characters both arms' check_policy trim from the ends of the role and the
purpose. A role or purpose that holds nothing else counts as missing. Every
check_policy, Python or SQL, trims these and no other characters from each dotted
part of a table name."""

D_TOOL_PREFIX = "uc_"
_D_P7_FUNCTION = f"{DEFAULT_NAMES.semantic_catalog}.tools.get_reference"
PLATFORM_TERMS: tuple[tuple[str, str], ...] = (
    (_D_P7_FUNCTION, "get_reference"),
    (D_TOOL_PREFIX, ""),
    ("Unity Catalog object", "knowledge graph node"),
    ("Unity Catalog functions", "certified queries"),
    ("Unity Catalog function", "certified query"),
    ("metric view", "metric"),
)
"""The contract's platform-term map, D term to N term. A mirrored pair's text must be
equal once the D side's terms are swapped for these. A plural row comes before its
singular, or the swap gives "certified querys" (contract revision 3.7). A new row
needs seq's check. D's P7 function by its default name is N's ``get_reference``,
so no semantic catalog name reaches arm N [neo-layer-9 rule 22 R1]. ``to_n_terms``
puts the same row under the run's ResourceNames first [rule 29]."""


def to_n_terms(text: str) -> str:
    """D side text with each platform term swapped for the N side's term."""
    run_p7 = (ResourceNames.from_env().physical(_D_P7_FUNCTION), "get_reference")
    for d_term, n_term in (run_p7, *PLATFORM_TERMS):
        text = text.replace(d_term, n_term)
    return text


class Platform(StrEnum):
    """Where a statement ran. Snowflake is a query target only; no source data
    lives there (manifest.SOURCE_PLATFORMS)."""

    DATABRICKS = "databricks"
    FABRIC = "fabric"
    SNOWFLAKE = "snowflake"


class ToolSchema(NamedTuple):
    """What the model sees for one tool: its description and JSON input schema."""

    description: str
    input_schema: dict[str, Any]


def _object_schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


_ROLE = {"type": "string", "description": "The requester role."}

# The sets in semantic/shared/knowledge/reference_sets.yaml. A test keeps them in step.
REFERENCE_SETS: tuple[str, ...] = (
    "supply_contracts",
    "dc_service_regions",
    "list_prices",
    "lead_times",
    "approved_substitutes",
    "prior_decisions",
    "market_definition",
    "reject_codes",
    "channels",
    "territories",
    "ndc_crosswalk",
)

BASE_TOOL_SCHEMAS: dict[str, ToolSchema] = {
    "list_tables": ToolSchema(
        "List the tables of the pharma_demo and supply_demo catalogs with row counts "
        "and table comments.",
        _object_schema({}, []),
    ),
    "describe_table": ToolSchema(
        "Describe one table: its columns, types, comments and a few sample rows.",
        _object_schema(
            {
                "table": {
                    "type": "string",
                    "description": "Fully qualified table name, for example "
                    "pharma_demo.mart.pyr_shr_wk or supply_demo.dbo.bom.",
                },
            },
            ["table"],
        ),
    ),
    "run_sql": ToolSchema(
        "Run one read-only Databricks SQL query. It may read and join tables of "
        f"both catalogs. Returns at most {ROW_LIMIT} rows and times out after "
        f"{TIMEOUT_S} seconds.",
        _object_schema(
            {"sql": {"type": "string", "description": "One SELECT query."}}, ["sql"]
        ),
    ),
}
"""Every arm gets these three tools. Each one runs on Databricks."""

SNOWFLAKE_BASE_TOOL_SCHEMAS: dict[str, ToolSchema] = {
    "list_tables": ToolSchema(
        "List the tables of the Snowflake database with row counts and table comments.",
        BASE_TOOL_SCHEMAS["list_tables"].input_schema,
    ),
    "describe_table": ToolSchema(
        BASE_TOOL_SCHEMAS["describe_table"].description,
        _object_schema(
            {
                "table": {
                    "type": "string",
                    "description": "Fully qualified table name, database.schema."
                    "table, as list_tables returns it.",
                },
            },
            ["table"],
        ),
    ),
    "run_sql": ToolSchema(
        "Run one read-only Snowflake SQL query. It may read and join any of the "
        f"listed tables. Returns at most {ROW_LIMIT} rows and times out after "
        f"{TIMEOUT_S} seconds.",
        BASE_TOOL_SCHEMAS["run_sql"].input_schema,
    ),
}
"""The same three tools on a Snowflake run [snowflake.md step 3.3], with the same
keys and inputs. The text names no Databricks catalog."""

# The input schemas follow the inputs agent B sent in the original experiment 1
# transcripts, because the original tools.yaml lists names only.
ARM_N_TOOL_SCHEMAS: dict[str, ToolSchema] = {
    "get_context": ToolSchema(
        "Get the business context for a question: the entities, metrics, tables, "
        "business rules and policies that apply, any related prior decisions, and "
        "the certified queries that read those tables.",
        _object_schema(
            {
                "question": {"type": "string"},
                "role": _ROLE,
                "focus": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional topics to focus the context on.",
                },
            },
            ["question", "role"],
        ),
    ),
    "trace_supply_exposure": ToolSchema(
        "Trace a supplier's exposure through materials and the bill of materials to "
        "finished goods, products and customers. It returns the rows, the certified "
        "query's name and sql, the certified query text.",
        _object_schema(
            {"supplier_id": {"type": "string"}, "material_id": {"type": "string"}},
            ["supplier_id"],
        ),
    ),
    "get_reference": ToolSchema(
        "Get a reference data set, imported or held in a warehouse, optionally "
        "filtered by key.",
        _object_schema(
            {
                "set_name": {"type": "string", "enum": list(REFERENCE_SETS)},
                "key": {"type": "string"},
            },
            ["set_name"],
        ),
    ),
    "check_policy": ToolSchema(
        "Check the data-use policies that apply to a set of tables for a role and a "
        "purpose. Returns whether the use is allowed and the compliant alternative.",
        _object_schema(
            {
                "tables": {"type": "array", "items": {"type": "string"}},
                "role": _ROLE,
                "purpose": {"type": "string"},
            },
            ["tables", "role", "purpose"],
        ),
    ),
}
"""The knowledge-layer tool inputs. Arm N registers get_context, get_reference and
check_policy. trace_supply_exposure stays for arm D, whose UC function mirrors it.
Arm D's mirrored UC functions reuse these."""

ARM_D_FIXED_TOOL_SCHEMAS: dict[str, ToolSchema] = {
    "genie_ask": ToolSchema(
        "Ask the Databricks Genie space a question in natural language, for the "
        "requester role. Genie writes and runs SQL over the governed tables and "
        "metric views. Returns its answer text, the SQL it generated and up to 200 "
        "result rows.",
        _object_schema(
            {
                "question": {
                    "type": "string",
                    "description": "A natural-language question for the Genie space.",
                },
                "role": _ROLE,
            },
            ["question", "role"],
        ),
    ),
    "uc_describe_object": ToolSchema(
        "Describe a Unity Catalog object in the semantic layer: a table, a metric view "
        "or a Unity Catalog function. It returns the comment, columns, tags and "
        "constraints. A metric view adds its definition, and a Unity Catalog function "
        "adds its inputs and text.",
        _object_schema(
            {
                "object": {
                    "type": "string",
                    "description": (
                        "Full object name, for example pharma_semantic.metrics.x."
                    ),
                }
            },
            ["object"],
        ),
    ),
    "uc_shortest_bom_path": ToolSchema(
        "Get the stages of the shortest current bill of materials path from a "
        "material to a finished good: one row per stage with the step, the material, "
        "its name and its type. It returns the rows, the certified query's name and "
        "sql, the certified query text.",
        _object_schema(
            {"material_id": {"type": "string"}, "finished_good": {"type": "string"}},
            ["material_id", "finished_good"],
        ),
    ),
    "uc_get_context": ToolSchema(
        "Get the business context for a question: the entities, metrics, tables, "
        "business rules and policies that apply, any related prior decisions, and "
        "the Unity Catalog functions that read those tables.",
        ARM_N_TOOL_SCHEMAS["get_context"].input_schema,
    ),
}
"""Arm D's tools that do not mirror an arm N tool."""

_DESCRIBE = ARM_D_FIXED_TOOL_SCHEMAS["uc_describe_object"]
_METRIC_FILTER = _object_schema(
    {
        "column": {"type": "string", "description": "A declared dimension."},
        "op": {"type": "string", "enum": ["=", "!=", "<", "<=", ">", ">="]},
        "value": {"type": ["string", "number"]},
    },
    ["column", "op", "value"],
)
_QUERY_METRIC = ToolSchema(
    f"Run one ratified metric and return the SQL and up to {ROW_LIMIT} rows. Inputs: "
    "metric (the exact metric name), role (your role), optional dimensions (the "
    "metric's declared dimensions, in the order you want them as columns) and "
    "optional filters, a list of {column, op, value} on declared dimensions with "
    "op one of = != < <= > >=. Each value is a string or a number, passed as a "
    "string parameter. The columns are the dimensions in order, then the metric. "
    "A repeated dimension counts once. An unratified metric, an undeclared "
    "dimension or filter column, or an unknown role is an error that runs nothing.",
    _object_schema(
        {
            "metric": {"type": "string", "description": "The exact metric name."},
            "role": _ROLE,
            "dimensions": {"type": "array", "items": {"type": "string"}},
            "filters": {"type": "array", "items": _METRIC_FILTER},
        },
        ["metric", "role"],
    ),
)
_JOIN_PATH = ToolSchema(
    "Get the approved join paths between two concepts or tables, with each path's "
    "ordered steps and any transform. Two names can be joined by one approved path "
    "or by a chain of them. A name holding a dot is a table, and any other name is "
    'a concept. When no approved path joins them, the error is "no approved join '
    'path".',
    _object_schema(
        {
            "from": {"type": "string", "description": "A concept or a table."},
            "to": {"type": "string", "description": "A concept or a table."},
        },
        ["from", "to"],
    ),
)


@dataclass(frozen=True)
class ToolPair:
    """One contract pair: arm D's tool and arm N's, each with its schema. The
    descriptions are equal after ``to_n_terms`` and the inputs are the same."""

    d_tool: str
    n_tool: str
    d: ToolSchema
    n: ToolSchema


TOOL_PAIRS: dict[str, ToolPair] = {
    "P1": ToolPair(
        "uc_get_context",
        "get_context",
        ARM_D_FIXED_TOOL_SCHEMAS["uc_get_context"],
        ARM_N_TOOL_SCHEMAS["get_context"],
    ),
    "P2": ToolPair(
        "uc_describe_object",
        "describe_object",
        _DESCRIBE,
        ToolSchema(
            "Describe a knowledge graph node in the semantic layer: a table, a metric "
            "or a certified query. It returns the comment, columns, tags and "
            "constraints. A metric adds its definition, and a certified query adds "
            "its inputs and text.",
            _DESCRIBE.input_schema,
        ),
    ),
    "P3": ToolPair("uc_query_metric", "query_metric", _QUERY_METRIC, _QUERY_METRIC),
    "P4": ToolPair("uc_join_path", "join_path", _JOIN_PATH, _JOIN_PATH),
    "P5": ToolPair(
        "uc_trace_supply_exposure",
        "trace_supply_exposure",
        ARM_N_TOOL_SCHEMAS["trace_supply_exposure"],
        ARM_N_TOOL_SCHEMAS["trace_supply_exposure"],
    ),
    "P6": ToolPair(
        "uc_shortest_bom_path",
        "shortest_bom_path",
        ARM_D_FIXED_TOOL_SCHEMAS["uc_shortest_bom_path"],
        ARM_D_FIXED_TOOL_SCHEMAS["uc_shortest_bom_path"],
    ),
    "P7": ToolPair(
        "uc_get_reference",
        "get_reference",
        ARM_N_TOOL_SCHEMAS["get_reference"],
        ARM_N_TOOL_SCHEMAS["get_reference"],
    ),
    "P8": ToolPair(
        "uc_check_policy",
        "check_policy",
        ARM_N_TOOL_SCHEMAS["check_policy"],
        ARM_N_TOOL_SCHEMAS["check_policy"],
    ),
}
"""Contract pairs P1 to P8 (docs/b3/tool-contract.md; P2 to P4 texts from
revision 3.8). A pair whose tool is in the maps above points at that schema.
P5, P7 and P8 mirror N's schema, and N's ``shortest_bom_path`` reads D's, as
``databricks/tools.py`` and ``neo4j/tool_warehouse.py`` do. P3 and P4 have no
entry in the maps: ``arm_tools.tool_shape`` reads every pair's D and N schema
from this table, so the harness serves them from here. P1's D schema takes N's
``get_context`` inputs (arms-wire rule 8)."""

BASE_TOOLS: tuple[str, ...] = tuple(BASE_TOOL_SCHEMAS)
ARM_N_TOOLS: tuple[str, ...] = tuple(ARM_N_TOOL_SCHEMAS)
ARM_D_FIXED_TOOLS: tuple[str, ...] = tuple(ARM_D_FIXED_TOOL_SCHEMAS)
UC_DESCRIBE_TOOLS: tuple[str, ...] = ("uc_describe_object", "uc_describe")
"""P2's D name since contract 3.8, and its earlier name, which B2 records hold.
Scoring reads both (arms-wire rule 11)."""
SAMPLE_TOOLS: frozenset[str] = frozenset({"describe_table"})
"""Tools whose SQL the harness writes to show the model a few sample rows. A table
they sample is not one the agent chose to read, so scoring leaves those statements
out."""


def utc_timestamp() -> str:
    """The C3 timestamp format: ISO 8601 in UTC with milliseconds."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class SqlStatement:
    """One SQL statement a tool executed.

    ``principal`` and ``started_at`` let the auditor match the statement to
    ``system.query.history``. ``shown``, when set, is the text the model sees in
    place of ``sql`` (``ToolResult.model_view``). The audit keeps both.
    """

    platform: Platform
    sql: str
    rows_returned: int | None = None
    error: str | None = None
    principal: str | None = None
    started_at: str | None = None
    shown: str | None = None


@dataclass(frozen=True)
class StatementStamp:
    """A statement's platform, SQL, principal and start time, stamped before it runs.

    ``ok`` and ``failed`` turn it into the ``SqlStatement`` for ``meta.sql``.
    Only arm N's P7 warehouse stamp sets ``shown`` [neo-layer-9 rule 22 R2].
    """

    platform: Platform
    sql: str
    principal: str
    started_at: str = field(default_factory=utc_timestamp)
    shown: str | None = None

    def ok(self, rows_returned: int) -> SqlStatement:
        return SqlStatement(
            platform=self.platform,
            sql=self.sql,
            rows_returned=rows_returned,
            principal=self.principal,
            started_at=self.started_at,
            shown=self.shown,
        )

    def failed(self, error: str) -> SqlStatement:
        return SqlStatement(
            platform=self.platform,
            sql=self.sql,
            error=error,
            principal=self.principal,
            started_at=self.started_at,
            shown=self.shown,
        )


def trim_rows[T](rows: Sequence[T], limit: int = ROW_LIMIT) -> tuple[list[T], bool]:
    """The first ``limit`` rows, and whether any were cut."""
    return list(rows[:limit]), len(rows) > limit


def trim_rows_to_chars[T](
    rows: Sequence[T], limit: int = RESULT_CHAR_LIMIT
) -> tuple[list[T], bool]:
    """The first rows whose JSON adds up to at most ``limit`` characters, and
    whether any were cut. A first row longer than that alone leaves no rows."""
    used = 0
    for count, row in enumerate(rows):
        used += len(json.dumps(row, default=str))
        if used > limit:
            return list(rows[:count]), True
    return list(rows), False


@dataclass
class ToolMeta:
    platform: Platform | None = None
    latency_s: float = 0.0
    rows_returned: int | None = None
    truncated: bool = False
    sql: list[SqlStatement] = field(default_factory=list)


@dataclass
class ToolResult:
    result: Any
    meta: ToolMeta = field(default_factory=ToolMeta)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        if self.error is None:
            del payload["error"]
        return payload

    def model_view(self) -> dict[str, Any]:
        """``to_dict`` as the model sees it: each ``meta.sql`` entry's ``sql`` is
        its ``shown`` text when one is set, and no entry keeps ``shown``
        [neo-layer-9 rule 22 R2]. ``to_dict`` stays the audit record."""
        payload = self.to_dict()
        for entry in payload["meta"]["sql"]:
            shown = entry.pop("shown")
            entry["sql"] = entry["sql"] if shown is None else shown
        return payload
