"""Arm D tools: ``uc_describe_object``, ``uc_get_context``, ``uc_join_path`` and one
tool per UC function.

Each handler takes the C3 tool input and a tool context, runs a ``SELECT`` on
the Databricks SQL backend as the context's principal, and returns a C3
``ToolResult``. ``uc_describe_object`` (contract P2) reads only the object's UC type and
takes the rest from the shared knowledge. ``uc_get_context`` (contract P1) reads D's
ref and memory tables through the compiled ``context_store`` function in one
``SELECT`` and shapes them as N's ``get_context``.
``uc_join_path`` (contract P4) reads the approved join paths from the compiled
``join_paths`` function and applies the join path rule in Python.
``uc_query_metric`` (contract P3) runs ``MEASURE()`` over a ratified metric's
view, grouped and filtered by the dimensions lane A's shared spec declares.
A UC function tool takes the input of the arm N tool of the same name, or its own
arm D schema when there is none, and returns the function's result rows. The two
certified query tools (P5 and P6) pass their inputs as native named parameters,
never in the SQL text.

The harness owns the SQL backend. This module sees it only through the
``SqlExecutor`` protocol, so it does not import the harness. The harness calls
``configure`` with its Databricks backend and its SQL error type, and names
``tool_handler`` in ``eval/config/arms.yaml``.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from itertools import pairwise, permutations, product
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pharma_semantic.databricks.common import (
    CONTEXT_STORE,
    CONTEXT_STORE_FUNCTION,
    JOIN_PATHS_FUNCTION,
    METRICS_SCHEMA,
    TOOLS_SCHEMA,
    sql_str,
    uc_table,
)
from pharma_semantic.shared.certified import (
    CertifiedQuery,
    CertifiedQueryError,
    load_certified,
)
from pharma_semantic.shared.concept_match import ConceptTerms, match_concepts
from pharma_semantic.shared.context_shape import (
    concept_entry,
    context_policies,
    context_table,
    keyed,
    knowledge_keys,
    platform_entry,
    prior_decisions,
)
from pharma_semantic.shared.contracts import FROZEN_TABLES_PATH
from pharma_semantic.shared.knowledge import (
    load_knowledge,
    role_names,
    unknown_role_error,
)
from pharma_semantic.shared.knowledge_schema import RATIFIED, ColumnFacts
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.reference_sql import (
    ReferenceInputError,
    reference_envelope,
    reference_input,
)
from pharma_semantic.shared.tags_constraints import (
    object_description,
    tags_and_constraints,
)
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    ARM_N_TOOL_SCHEMAS,
    INPUT_WHITESPACE,
    ROW_LIMIT,
    TIMEOUT_S,
    TOOL_PAIRS,
    Platform,
    StatementStamp,
    ToolMeta,
    ToolResult,
)
from pharma_settings.resources import ResourceNames


class QueryRows(Protocol):
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


class SqlExecutor(Protocol):
    """The shape of the harness ``SqlBackend`` for Databricks. ``parameters``
    holds the values of the statement's ``:<name>`` markers, which run as
    native named parameters."""

    def execute(
        self,
        sql: str,
        principal: Any,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryRows: ...


class _Principal(Protocol):
    @property
    def name(self) -> str: ...


class Context(Protocol):
    """The part of the harness ``ToolContext`` these tools read."""

    @property
    def principal(self) -> _Principal: ...


Handler = Callable[[dict[str, Any], Context], ToolResult]


class ToolInputError(ValueError):
    """The tool input does not match the tool's input shape."""


@dataclass(frozen=True)
class Param:
    name: str
    json_type: str
    required: bool

    @property
    def type(self) -> str:
        """The input type, as the shared ``object_description`` reads it."""
        return self.json_type


@dataclass(frozen=True)
class MirroredTool:
    tool: str
    function: str
    params: tuple[Param, ...]
    certified: bool = False
    """Whether the function runs the certified query of the same name."""

    @property
    def fq_function(self) -> str:
        return f"{TOOLS_SCHEMA}.{self.function}"


def input_params(schema: dict[str, Any]) -> tuple[Param, ...]:
    """The input fields of a C3 tool schema, in schema order."""
    required = set(schema["required"])
    return tuple(
        Param(name, prop["type"], name in required)
        for name, prop in schema["properties"].items()
    )


def _uc_tool(function: str, *, certified: bool = False) -> MirroredTool:
    """The ``uc_<function>`` tool. Its input fields are those of the arm N tool
    named ``function``, or of its own arm D schema when arm N has no such tool."""
    tool = f"uc_{function}"
    schema = ARM_N_TOOL_SCHEMAS.get(function) or ARM_D_FIXED_TOOL_SCHEMAS[tool]
    return MirroredTool(tool, function, input_params(schema.input_schema), certified)


_GET_REFERENCE = _uc_tool("get_reference")
MIRRORED: tuple[MirroredTool, ...] = (
    _uc_tool("trace_supply_exposure", certified=True),
    _uc_tool("shortest_bom_path", certified=True),
    _GET_REFERENCE,
    _uc_tool("check_policy"),
)
"""Tool names follow ``eval/config/arms.yaml``. The first two run the certified
queries. ``uc_get_reference`` has its own handler."""

UC_DESCRIBE = "uc_describe_object"
_UC_DESCRIBE_PARAMS = input_params(ARM_D_FIXED_TOOL_SCHEMAS[UC_DESCRIBE].input_schema)
UC_GET_CONTEXT = "uc_get_context"
_UC_GET_CONTEXT_PARAMS = input_params(TOOL_PAIRS["P1"].d.input_schema)
"""Contract P1 inputs, N's ``get_context`` inputs (arms-wire rule 8)."""
UC_JOIN_PATH = "uc_join_path"
_UC_JOIN_PATH_PARAMS = input_params(TOOL_PAIRS["P4"].d.input_schema)
UC_QUERY_METRIC = "uc_query_metric"
TOOL_NAMES = (
    UC_DESCRIBE,
    *(t.tool for t in MIRRORED),
    UC_GET_CONTEXT,
    UC_QUERY_METRIC,
    UC_JOIN_PATH,
)


def check_input(tool_input: dict[str, Any], params: Sequence[Param]) -> None:
    known = {p.name for p in params}
    if extra := sorted(set(tool_input) - known):
        raise ToolInputError(f"unknown input fields: {', '.join(extra)}")
    for p in params:
        value = tool_input.get(p.name)
        if value is None:
            if p.required:
                raise ToolInputError(f"{p.name} is required")
            continue
        if p.json_type == "string" and not isinstance(value, str):
            raise ToolInputError(f"{p.name} must be a string")
        if p.json_type == "array" and not (
            isinstance(value, list) and all(isinstance(v, str) for v in value)
        ):
            raise ToolInputError(f"{p.name} must be a list of strings")


def literal(value: Any) -> str:
    """A SQL literal for a validated tool input value."""
    match value:
        case None:
            return "NULL"
        case str():
            return sql_str(value)
        case list():
            if not value:
                return "CAST(ARRAY() AS ARRAY<STRING>)"
            return f"ARRAY({', '.join(sql_str(v) for v in value)})"
    raise ToolInputError(f"unsupported input value {value!r}")


def function_sql(tool: MirroredTool, tool_input: dict[str, Any]) -> str:
    args = ", ".join(literal(tool_input.get(p.name)) for p in tool.params)
    function = ResourceNames.from_env().physical(tool.fq_function)
    return f"SELECT * FROM {function}({args})"


@functools.cache
def certified_queries() -> dict[str, CertifiedQuery]:
    """The certified queries by name, parsed once per process."""
    return {q.name: q for q in load_certified()}


def certified_query(name: str) -> CertifiedQuery:
    """The certified query ``name``. A missing one is a failed read, so it raises."""
    if (query := certified_queries().get(name)) is None:
        raise CertifiedQueryError(f"no certified query named {name}")
    return query


_SQL_TYPES = {"string": "STRING"}
"""The SQL type of each certified query input type in the shared input schema."""


def certified_inputs(
    tool_input: dict[str, Any], params: Sequence[Param]
) -> dict[str, str | None]:
    """Contract revision 3.1, "P5 and P6 inputs": the named parameter value of
    each input, in schema order. An empty string counts as missing. A missing
    required input is an error, and a missing optional one is ``None``."""
    given = {k: None if v == "" else v for k, v in tool_input.items()}
    check_input(given, params)
    if any(p.json_type not in _SQL_TYPES for p in params):
        raise ToolInputError("a certified query input is not a string")
    return {p.name: given.get(p.name) for p in params}


def certified_call_sql(tool: MirroredTool) -> str:
    """Revision 3.1, "P5 and P6 binding": the call of a certified query's
    function, each input a ``:<name>`` marker cast to its declared type, so a
    ``None`` parameter is a typed NULL and no input is written into the text."""
    args = ", ".join(
        f"CAST(:{p.name} AS {_SQL_TYPES[p.json_type]})" for p in tool.params
    )
    function = ResourceNames.from_env().physical(tool.fq_function)
    return f"SELECT * FROM {function}({args})"


class _MetricModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False
    )


class MetricFilter(_MetricModel):
    """Revision 3.3, "P3 filter ops": one filter on a declared dimension. A
    boolean is not a number here, as in JSON. Lane B round 2 review N1: inf
    and NaN are no value."""

    column: str = Field(min_length=1)
    op: Literal["=", "!=", "<", "<=", ">", ">="]
    value: str | int | float = Field(union_mode="left_to_right")


class MetricInput(_MetricModel):
    """The P3 input object."""

    metric: str = Field(min_length=1)
    role: str = Field(min_length=1)
    dimensions: list[str] | None = None
    filters: list[MetricFilter] | None = None


def metric_input(tool_input: Mapping[str, Any]) -> MetricInput:
    """The validated P3 input, or a ``ToolInputError`` naming each bad field."""
    try:
        return MetricInput.model_validate(tool_input)
    except ValidationError as exc:
        raise ToolInputError(
            "; ".join(
                f"input {'.'.join(map(str, e['loc']))!r}: {e['msg']}"
                for e in exc.errors()
            )
        ) from None


_SPEC_DATE = "2000-01-01"
"""The as-of date fills only a spec's source and text, never its name, status or
dimensions, so any valid date gives the dimensions P3 reads."""


@functools.cache
def ratified_dimensions() -> dict[str, tuple[str, ...]]:
    """Each ratified metric's declared dimensions, from lane A's shared specs,
    which D's metric views compile from. Read once per process."""
    specs = load_metric_specs(_SPEC_DATE)
    return {n: s.filter_columns for n, s in specs.items() if s.status == "ratified"}


@functools.cache
def _roles() -> tuple[str, ...]:
    return tuple(role_names(load_knowledge()))


def known_role(requested: str) -> str:
    """Revision 3.3: the org.yaml role ``requested`` names, trimmed and matched
    without case as ``check_policy`` matches it, else the unknown-role error."""
    wanted = requested.strip(INPUT_WHITESPACE).upper()
    for role in _roles():
        if role.upper() == wanted:
            return role
    raise ToolInputError(unknown_role_error(requested, _roles()))


def _quoted(name: str) -> str:
    return f"`{name}`"


def metric_sql(given: MetricInput) -> tuple[str, dict[str, str]]:
    """Contract P3 on D: ``MEASURE()`` over the metric view, with the named
    parameters ``f0``, ``f1`` and so on, one per filter in input order.

    Revision 3.4: names match with case, and each value is STRING text, a
    number's as ``json.dumps`` gives it. Revision 3.3 [seq S2]: the columns are
    the dimensions in the order given, repeats dropped, then the metric.
    """
    if (declared := ratified_dimensions().get(given.metric)) is None:
        raise ToolInputError(f"{given.metric} is not a ratified metric")
    asked = list(dict.fromkeys(given.dimensions or ()))
    filters = given.filters or []
    if bad := [n for n in [*asked, *(f.column for f in filters)] if n not in declared]:
        raise ToolInputError(
            f"{given.metric} does not declare {', '.join(dict.fromkeys(bad))}; "
            f"its dimensions are: {', '.join(declared)}"
        )
    measure = _quoted(given.metric)
    view = ResourceNames.from_env().physical(f"{METRICS_SCHEMA}.{given.metric}")
    select = [*map(_quoted, asked), f"MEASURE({measure}) AS {measure}"]
    lines = ["SELECT " + ", ".join(select), f"FROM {view}"]
    if filters:
        where = [f"{_quoted(f.column)} {f.op} :f{i}" for i, f in enumerate(filters)]
        lines.append("WHERE " + " AND ".join(where))
    if asked:
        lines.append("GROUP BY " + ", ".join(map(_quoted, asked)))
        lines.append("ORDER BY " + ", ".join(map(_quoted, asked)))
    parameters = {
        f"f{i}": f.value if isinstance(f.value, str) else json.dumps(f.value)
        for i, f in enumerate(filters)
    }
    return "\n".join(lines), parameters


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class _FrozenColumn(_Frozen):
    name: str
    type: str
    nullable: Literal["YES", "NO"]
    comment: str | None


class _FrozenTable(_Frozen):
    fq_name: str
    comment: str | None
    columns: tuple[_FrozenColumn, ...]


class _FrozenTables(_Frozen):
    tables: tuple[_FrozenTable, ...]


@functools.cache
def _frozen_tables() -> dict[str, _FrozenTable]:
    """The frozen ``contracts/tables.json`` by knowledge name, read once."""
    frozen = _FrozenTables.model_validate_json(
        FROZEN_TABLES_PATH.read_text(encoding="utf-8")
    )
    return {t.fq_name: t for t in frozen.tables}


P2Name = tuple[int, str, str]
"""A P2 object's rank in ``TYPES``, its UC name and its exact knowledge name."""
_P2_RANKS = {"METRIC_VIEW": 1, "FUNCTION": 2}
"""Contract revision 3.1, "P2 type": the P2 rank of each UC type ``type_sql``
returns. Any other UC table type is a TABLE."""


def p2_lookup(named: Iterable[P2Name]) -> dict[str, P2Name]:
    """Contract revision 3, "P2": each UC name in lower case to its first entry,
    so a table wins a tie. Two names of one rank that differ only in case raise,
    so neither hides the other (dbx-layer-4 review NIT 2)."""
    out: dict[str, P2Name] = {}
    for entry in named:
        seen = out.setdefault(entry[1].lower(), entry)
        if seen[0] == entry[0] and seen != entry:
            raise ValueError(
                f"knowledge names differ only in case: {seen[2]}, {entry[2]}"
            )
    return out


@functools.cache
def p2_names() -> dict[str, P2Name]:
    """What N's ``describe_object`` finds: the frozen tables, the ratified
    metrics and the certified queries."""
    kb = load_knowledge()
    ratified = {m.name for m in kb.metric_links if m.status == RATIFIED}
    named = [(0, uc_table(t), t) for t in _frozen_tables()]
    named += [(1, f"{METRICS_SCHEMA}.{m}", m) for m in kb.metrics() if m in ratified]
    named += [(2, t.fq_function, t.function) for t in MIRRORED if t.certified]
    return p2_lookup(named)


def type_sql(uc: str) -> str:
    """One ``SELECT`` of the object's UC table type, or ``FUNCTION``. It reads
    no UC comment: P2's text comes from the shared knowledge [revision 3, 3.6]."""
    physical = ResourceNames.from_env().physical(uc.lower())
    cat, sch, name = (sql_str(p) for p in physical.split("."))
    return (
        "SELECT table_type FROM system.information_schema.tables WHERE "
        f"table_catalog = {cat} AND table_schema = {sch} AND table_name = {name}\n"
        "UNION ALL SELECT 'FUNCTION' FROM system.information_schema.routines WHERE "
        f"specific_catalog = {cat} AND specific_schema = {sch} "
        f"AND specific_name = {name}"
    )


_NO_ROW: dict[str, Any] = {"comment": None, "warehouse_comment": None}
_NO_ROW |= {"columns": [], "definition": None}


def _table_row(table: str) -> dict[str, Any]:
    """Revisions 3, 3.6 and 3.8: the curated description, else the frozen
    comment, the ``warehouse_metadata.yaml`` comment, and the frozen columns
    in order with lane A's facts, as N's catalog builds its Table node."""
    kb = load_knowledge()
    frozen = _frozen_tables()[table]
    described = next((d for d in kb.table_descriptions if d.table == table), None)
    meta = kb.metadata_of(table)
    columns = []
    for c in frozen.columns:
        facts = (described.facts.get(c.name) if described else None) or ColumnFacts()
        columns.append(
            {
                "name": c.name,
                "data_type": c.type,
                "not_null": c.nullable == "NO",
                "description": described.columns.get(c.name) if described else None,
                "comment": c.comment,
                "allowed_values": list(facts.allowed_values),
                "unit": facts.unit,
                "status": facts.status,
            }
        )
    return {
        "description": described.description if described else None,
        "comment": frozen.comment,
        "warehouse_comment": meta.comment if meta else None,
        "columns": columns,
        "definition": None,
    }


def p2_description(entry: P2Name, names: ResourceNames) -> dict[str, Any]:
    """Contract P2 of a found object through the shared ``object_description``
    (dbx-layer-11 rule 10). A metric's ``definition`` is its shared spec's
    measure, a certified query's its shared SQL text with its shared inputs
    [revisions 3, 3.1]. Names are the run's UC names (steps.md "Lane C round 4
    review")."""
    rank, uc, name = entry
    head = {"rank": rank, "name": names.physical(uc)}
    if rank == 2:
        query = certified_query(name)
        [tool] = [t for t in MIRRORED if t.function == name]
        definition = names.physical(query.text)
        row = _NO_ROW | head | {"description": query.description}
        return object_description(uc, row | {"definition": definition}, tool.params)
    kb = load_knowledge()
    if rank == 1:
        measure = load_metric_specs(_SPEC_DATE)[name].measure
        body = {"description": kb.metrics()[name].description, "definition": measure}
        row = _NO_ROW | body
    else:
        row = _table_row(name)
    out = object_description(uc, row | head, facts=tags_and_constraints(kb, name))
    for key in out["constraints"]:
        if key["references"]:
            key["references"] = names.physical(uc_table(key["references"]))
    return out


def visible_object_description(
    requested: str, entry: P2Name, rows: QueryRows, names: ResourceNames
) -> dict[str, Any]:
    """Describe the object only when the role can see its expected UC type."""
    if entry[0] not in {_P2_RANKS.get(str(row[0]), 0) for row in rows.rows}:
        return object_description(requested, None)
    return p2_description(entry, names) | {"truncated": rows.truncated}


Store = dict[str, list[dict[str, Any]]]
"""Each ``CONTEXT_STORE`` table's rows, by bare table name."""


UcName = Callable[[str], str]
"""The name a store's ``replaced_by`` gives a catalog table. A Databricks store
names it by UC name. A Snowflake store uses one form, so it passes ``str``."""


class ContextStoreError(LookupError):
    """D's store did not return every table P1 reads."""


def context_sql() -> str:
    """P1's one ``SELECT``, over the compiled store function, which reads the
    store with its owner's rights (dbx-layer-9 review MUST 3)."""
    function = ResourceNames.from_env().physical(CONTEXT_STORE_FUNCTION)
    return f"SELECT name, body FROM {function}()"


def context_store(out: QueryRows) -> Store:
    """The rows of each table from the ``context_sql`` result, each with all its
    columns, null when absent: Spark's ``to_json`` leaves out null fields and
    DuckDB's keeps them (dbx-layer-9 review MUST 2). Struct fields inside a
    column are not filled: they hold no null, and the null-field test drops
    nested nulls too. An empty table has a null body on some engines."""
    bodies = {name: json.loads(body or "[]") for name, body in out.rows}
    tables = {t.rpartition(".")[2]: c.split() for t, c in CONTEXT_STORE.items()}
    if out.truncated:
        raise ContextStoreError("the store result was truncated")
    if missing := sorted(tables.keys() - bodies.keys()):
        raise ContextStoreError(f"the store result has no table {missing}")
    return {
        t: [{c: row.get(c) for c in columns} for row in bodies[t]]
        for t, columns in tables.items()
    }


def _by(rows: list[dict[str, Any]], key: str = "name") -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: r[key])


def _pick(row: dict[str, Any], keys: str) -> dict[str, Any]:
    return {k: row[k] for k in keys.split()}


def context_terms(s: Store) -> list[ConceptTerms]:
    """The matcher's terms for each concept, sorted by name, as N's
    ``context_terms`` builds them."""
    catalog = {t["table"] for t in s["catalog_tables"]}
    terms = []
    for c in _by(s["concepts"]):
        name = c["name"]
        metrics = [m["name"] for m in _by(s["metric_links"]) if m["measures"] == name]
        tables = sorted(m["table"] for m in c["maps_to"] if m["table"] in catalog)
        products = _by(s["data_products"], "id")
        reports = (r["name"] for r in s["reports"] if set(r["metrics"]) & {*metrics})
        terms.append(
            ConceptTerms(
                name,
                tuple(c["synonyms"] or ()),
                tuple(c["id_prefixes"] or ()),
                tuple(metrics),
                tuple(t.rpartition(".")[2] for t in tables),
                tuple(p["name"] for p in products if name in p["realizes"]),
                tuple(sorted(set(reports))),
            )
        )
    return terms


def _table_states(s: Store, uc_name: UcName) -> dict[str, dict[str, Any]]:
    """Each catalog table's status, knowledge replacement and reason. A table
    without a table status entry is ratified (dbx-layer-9, table status)."""
    knowledge = {uc_name(t["table"]): t["table"] for t in s["catalog_tables"]}
    listed = {r["source_table"]: r for r in s["table_status"]}
    return {
        t: {
            "status": r.get("status") or RATIFIED,
            "replaced_by": knowledge.get(r.get("replaced_by") or ""),
            "reason": r.get("reason"),
        }
        for t in knowledge.values()
        for r in [listed.get(t, {})]
    }


def _metric_rows(s: Store, concept: str) -> list[dict[str, Any]]:
    """The metrics that measure ``concept``, as N's ``context_concepts`` lists them."""
    models = {m["name"]: (sm, m) for sm in s["semantic_models"] for m in sm["metrics"]}
    rows = []
    for link in _by(s["metric_links"]):
        if link["measures"] != concept:
            continue
        model, metric = models[link["name"]]
        reports = (r["name"] for r in s["reports"] if link["name"] in r["metrics"])
        rows.append(
            _pick(link, "name status ratified_by")
            | _pick(metric, "description expression")
            | {"model": model["name"], "instructions": model["instructions"]}
            | {"variant_of": [link["variant_of"]] if link["variant_of"] else []}
            | {"reported_in": sorted(reports)}
        )
    return rows


def concept_rows(s: Store, names: Sequence[str]) -> list[dict[str, Any]]:
    """The named concepts with their rules, metrics, mapped columns, join paths,
    relationships and standard terms (dbx-layer-7 rules 1 and 4)."""
    catalog = {t["table"]: t["columns"] for t in s["catalog_tables"]}
    standards = {x["key"]: x for x in s["standards"]}
    rows = []
    for c in (c for c in s["concepts"] if c["name"] in names):
        name = c["name"]
        maps = (m for m in _by(c["maps_to"], "table") if m["table"] in catalog)
        aligned = sorted((k, t) for k, t in c["aligned_with"])
        rows.append(
            _pick(c, "id name area definition")
            | {"synonyms": c["synonyms"] or [], "id_prefixes": c["id_prefixes"] or []}
            | {"metrics": _metric_rows(s, name)}
            | {
                "business_rules": [
                    _pick(r, "id name owner text")
                    for r in _by(s["business_rules"], "id")
                    if name in r["concepts"]
                ],
                "maps_to": [
                    {"table": t, "columns": [x for x in catalog[t] if x in cols]}
                    for t, cols in ((m["table"], m["columns"]) for m in maps)
                ],
                "join_paths": [
                    _pick(j, "name description transform steps platforms max_depth")
                    for j in _by(s["join_paths"])
                    if name in (j["from_concept"], j["to_concept"])
                ],
                "relationships": [
                    [r["source"], r["type"], r["target"]]
                    for r in s["concept_relationships"]
                    if name in (r["source"], r["target"])
                ],
                "aligned_with": [
                    {"standard": k, **_pick(standards[k], "name uri"), "term": t}
                    for k, t in aligned
                ],
            }
        )
    return rows


def product_rows(s: Store, names: Sequence[str]) -> list[dict[str, Any]]:
    """The data products that realize a named concept, with the reports that
    read their tables."""
    rows = []
    for p in _by(s["data_products"]):
        if not set(p["realizes"]) & {*names}:
            continue
        reports = _by([r for r in s["reports"] if set(r["reads"]) & set(p["tables"])])
        rows.append(
            _pick(p, "id name owner status description")
            | {"realizes": sorted(p["realizes"]), "tables": sorted(p["tables"])}
            | {"reports": [_pick(r, "name owner description") for r in reports]}
        )
    return rows


def table_rows(
    s: Store, names: Sequence[str], uc_name: UcName = uc_table
) -> list[dict[str, Any]]:
    """The named tables and the tables they replace. A ratified table lists each
    column a ratified metric is computed from or a policy restricts."""
    catalog = {t["table"]: t for t in s["catalog_tables"]}
    states = _table_states(s, uc_name)
    found = {t for t in names if t in catalog}
    found |= {t for t, st in states.items() if st["replaced_by"] in found}
    metrics = [m for m in _by(s["metric_links"]) if m["status"] == RATIFIED]
    policies = _by(s["policies"], "id")
    rows = []
    for fq in sorted(found):
        t, state = catalog[fq], states[fq]
        columns = []
        for col in t["columns"] if state["status"] == RATIFIED else ():
            full = f"{fq}.{col}"
            used = [m["name"] for m in metrics if full in (m["computed_from"] or ())]
            limits = [
                {"id": p["id"], "effect": p["effect"]}
                for p in policies
                if full in (p["columns"] or ())
            ]
            if used or limits:
                columns.append({"column": col, "metrics": used, "policies": limits})
        row = _pick(t, "table platform description comment status_listed")
        rows.append(row | state | {"columns": columns})
    return rows


def policy_rows(s: Store, uc_name: UcName = uc_table) -> list[dict[str, Any]]:
    """Each policy as N's ``policy_rules`` returns it, sorted by id."""
    states = sorted(_table_states(s, uc_name).items())
    rows = []
    for p in _by(s["policies"], "id"):
        named = p["table_status"] or []
        columns = (c.rpartition(".") for c in sorted(p["columns"] or ()))
        rows.append(
            _pick(p, "name effect text source_agreement alternative purposes")
            | {
                "policy": p["id"],
                "table_status": named,
                "tables": sorted(p["tables"] or ()),
                "columns": [{"table": t, "column": c} for t, _, c in columns],
                "status_tables": [
                    {"table": t, "status": st["status"]}
                    for t, st in states
                    if st["status"] in named
                ],
                "applies_to": sorted(p["applies_to_roles"] or ()),
                "permits": sorted(p["permits_roles"] or ()),
            }
        )
    return rows


def decision_rows(s: Store) -> list[dict[str, Any]]:
    """Every prior decision with the artifacts and SQL it used, sorted by id."""
    return [
        _pick(d, "id question answer role when")
        | {"used": d["artifacts_used"] or [], "sql": d["sql"] or []}
        for d in _by(s["prior_decisions"], "id")
    ]


def platform_rows(s: Store) -> list[dict[str, Any]]:
    """Each described platform with its schemas' and federated namespace's names."""
    rows = []
    for p in _by(s["platforms"]):
        if p["description"] is None:
            continue
        names = [f"{p['namespace_prefix']}.{x}" for x in p["schemas"]]
        federated = [p["federated_namespace"]] if p["federated_namespace"] else []
        physical = {"physical_names": names + federated}
        rows.append({"name": p["name"], "description": p["description"]} | physical)
    return rows


def get_context(
    s: Store,
    question: str,
    role: str,
    focus: list[str],
    uc_name: UcName = uc_table,
) -> dict[str, Any]:
    """P1 over the store rows, shaped by the shared helpers as N shapes it."""
    terms = context_terms(s)
    names = list(match_concepts(terms, question, role, focus))
    roles = [
        {"name": r["role"], "team": r["team"], "description": r["description"]}
        for r in _by(s["roles"], "role")
    ]
    result: dict[str, Any] = {
        "platforms": list(map(platform_entry, platform_rows(s))),
        "organization": {
            "teams": [keyed(t, "teams") for t in _by(s["teams"])],
            "roles": [keyed(r, "roles") for r in roles],
        },
    }
    if not names:
        empty = ("concepts", "data_products", "tables", "prior_decisions")
        result |= {key: [] for key in (*empty, "certified_queries")}
        result["policies"] = context_policies(policy_rows(s, uc_name), [], role)
        return result | {"knowledge_keys": knowledge_keys(result)}
    concepts = list(map(concept_entry, concept_rows(s, names)))
    concepts.sort(key=lambda c: names.index(c["name"]))
    products = [keyed(p, "data_products", "id") for p in product_rows(s, names)]
    table_names = sorted(
        {m["table"] for c in concepts for m in c["maps_to"]}
        | {t for p in products for t in p["tables"]}
    )
    tables = [context_table(row) for row in table_rows(s, table_names, uc_name)]
    prefixes = {p for t in terms for p in t.id_prefixes}
    artifacts = (
        set(names)
        | {t["table"] for t in tables}
        | {p["name"] for p in products}
        | {m["name"] for c in concepts for m in c["metrics"]}
    )
    found = {t["table"] for t in tables}
    certified = [
        _pick(q, "name description inputs text")
        for q in _by(s["certified_queries"])
        if found & set(q["tables"])
    ]
    text = f"{question} {' '.join(focus)}"
    result |= {
        "concepts": concepts,
        "data_products": products,
        "tables": tables,
        "policies": context_policies(policy_rows(s, uc_name), tables, role),
        "prior_decisions": prior_decisions(text, prefixes, artifacts, decision_rows(s)),
        "certified_queries": [keyed(q, "certified_queries") for q in certified],
    }
    return result | {"knowledge_keys": knowledge_keys(result)}


class NoJoinPathError(LookupError):
    """No approved join path links the two ends (contract P4, step 3)."""


@dataclass(frozen=True)
class ApprovedPath:
    """One approved join path as the compiled ``join_paths`` function serves it.
    Its fields are the keys of a P4 path in contract revision 3."""

    name: str
    from_concept: str
    to_concept: str
    description: str
    steps: tuple[str, ...]
    transform: str | None
    max_depth: int | None

    @property
    def tables(self) -> frozenset[str]:
        """The tables its steps read, case folded."""
        return frozenset(s.rpartition(".")[0].casefold() for s in self.steps)

    def ends(self, name: str) -> frozenset[str]:
        """The ends ``name`` matches. A concept matches its own end. A table one
        of the steps reads matches both ends. Both compare case folded."""
        folded = name.casefold()
        if "." in name:
            return frozenset({"from", "to"} if folded in self.tables else ())
        ends = (("from", self.from_concept), ("to", self.to_concept))
        return frozenset(end for end, c in ends if c.casefold() == folded)


MAX_CHAIN = 3


def choose_paths(
    paths: Sequence[ApprovedPath], start: str, end: str
) -> tuple[bool, list[ApprovedPath]]:
    """Contract P4: every direct path sorted by name, else the shortest chain of
    up to three paths with the smallest tuple of names, else an error. The flag
    says whether the paths form a chain. Revision 3.1: ``start`` equal to ``end``
    after case folding is an error, a chain never uses a path twice, and names
    sort by code point. Revision 3.2: both are stripped of surrounding spaces,
    and one that is empty after stripping is an error."""
    start, end = start.strip(), end.strip()
    if not start or not end or start.casefold() == end.casefold():
        raise NoJoinPathError("no approved join path")
    direct = [
        p
        for p in paths
        if {("from", "to"), ("to", "from")} & set(product(p.ends(start), p.ends(end)))
    ]
    if direct:
        return False, sorted(direct, key=lambda p: p.name)
    for size in range(2, MAX_CHAIN + 1):
        chains = [
            chain
            for chain in permutations(paths, size)
            if chain[0].ends(start)
            and chain[-1].ends(end)
            and all(a.tables & b.tables for a, b in pairwise(chain))
        ]
        if chains:
            return True, list(min(chains, key=lambda c: tuple(p.name for p in c)))
    raise NoJoinPathError("no approved join path")


def join_paths_sql() -> str:
    """The fixed read of every approved join path step, ordered by path and
    ordinal. No tool input reaches it."""
    function = ResourceNames.from_env().physical(JOIN_PATHS_FUNCTION)
    return (
        "SELECT path, from_concept, to_concept, description, transform, max_depth, "
        f"ordinal, step FROM {function}() ORDER BY path, ordinal"
    )


def approved_paths(rows: Sequence[Sequence[Any]]) -> list[ApprovedPath]:
    """Group ``join_paths_sql`` rows, ordered by path and ordinal, into paths."""
    out: list[ApprovedPath] = []
    for path, start, end, description, transform, depth, _, step in rows:
        if out and out[-1].name == path:
            out[-1] = replace(out[-1], steps=(*out[-1].steps, step))
        else:
            out.append(
                ApprovedPath(path, start, end, description, (step,), transform, depth)
            )
    return out


def approved_join_result(rows: QueryRows, start: str, end: str) -> dict[str, Any]:
    """Shape P4 from the complete ordered read of approved paths."""
    if rows.truncated:
        raise NoJoinPathError("the approved join paths were truncated")
    chained, chosen = choose_paths(approved_paths(rows.rows), start, end)
    return {
        "from": start,
        "to": end,
        "chained": chained,
        "paths": [{**asdict(path), "steps": [*path.steps]} for path in chosen],
    }


@dataclass
class DatabricksTools:
    """The arm D handlers over one Databricks SQL executor."""

    executor: SqlExecutor
    error_types: tuple[type[Exception], ...] = ()
    """Exception types the executor raises for a failed statement."""

    def _execute(
        self,
        sql: str,
        ctx: Context,
        meta: ToolMeta,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryRows:
        """Run one statement and stamp it in ``meta``. A failed statement is
        stamped, then its error is raised again. ``parameters`` go to the
        executor only when given, so a statement without markers runs as
        before."""
        stamp = StatementStamp(Platform.DATABRICKS, sql, ctx.principal.name)
        args = (sql, ctx.principal, ROW_LIMIT, TIMEOUT_S)
        try:
            if parameters is None:
                out = self.executor.execute(*args)
            else:
                out = self.executor.execute(*args, parameters=parameters)
        except self.error_types as exc:
            meta.sql.append(stamp.failed(str(exc)))
            raise
        meta.rows_returned = (meta.rows_returned or 0) + len(out.rows)
        meta.truncated = meta.truncated or out.truncated
        meta.sql.append(stamp.ok(len(out.rows)))
        return out

    def _run(
        self,
        sql: str,
        ctx: Context,
        shape: Callable[[list[str], list[list[Any]], bool], Any],
        parameters: Mapping[str, object] | None = None,
    ) -> ToolResult:
        meta = ToolMeta(platform=Platform.DATABRICKS)
        try:
            out = self._execute(sql, ctx, meta, parameters)
        except self.error_types as exc:
            return ToolResult(result=None, meta=meta, error=str(exc))
        return ToolResult(result=shape(out.columns, out.rows, out.truncated), meta=meta)

    def mirrored(self, tool: MirroredTool) -> Handler:
        """A certified query returns contract P5 and P6's shape, naming the query
        and giving its certified text, and runs with its inputs as named
        parameters. Any other mirrored tool names its function. A certified
        tool whose query is missing raises here, when the handler is built, so
        ``configure`` fails before any paid turn [lane B recheck R2]. P7 is
        ``uc_get_reference``, D's one handler for it [neo-layer-9 rule 21]."""
        if tool == _GET_REFERENCE:
            return self.uc_get_reference
        query = certified_query(tool.function) if tool.certified else None

        def handler(tool_input: dict[str, Any], ctx: Context) -> ToolResult:
            parameters: dict[str, str | None] | None = None
            try:
                if query is None:
                    check_input(tool_input, tool.params)
                    sql = function_sql(tool, tool_input)
                else:
                    parameters = certified_inputs(tool_input, tool.params)
                    sql = certified_call_sql(tool)
            except ToolInputError as exc:
                return ToolResult(
                    result=None,
                    meta=ToolMeta(platform=Platform.DATABRICKS),
                    error=str(exc),
                )

            def shape(
                columns: list[str], rows: list[list[Any]], truncated: bool
            ) -> Any:
                head = (
                    {"function": tool.fq_function}
                    if query is None
                    else {
                        "certified_query": query.name,
                        "sql": ResourceNames.from_env().physical(query.text),
                    }
                )
                return {
                    **head,
                    "columns": columns,
                    "rows": [dict(zip(columns, r, strict=True)) for r in rows],
                    "row_count": len(rows),
                    "truncated": truncated,
                }

            return self._run(sql, ctx, shape, parameters)

        return handler

    def uc_describe_object(
        self, tool_input: dict[str, Any], ctx: Context
    ) -> ToolResult:
        """Contract P2 in revision 3's shape (dbx-layer-11). The object is found
        case-free among the knowledge tables, ratified metrics and certified
        queries. An unknown name is ``found: false`` and runs no SQL. One
        ``SELECT`` checks that UC holds the object as its P2 type [revision 3.1,
        "P2 type"]; the rest comes from the shared knowledge."""
        meta = ToolMeta(platform=Platform.DATABRICKS)
        try:
            check_input(tool_input, _UC_DESCRIBE_PARAMS)
        except ToolInputError as exc:
            return ToolResult(result=None, meta=meta, error=str(exc))
        if not (obj := tool_input["object"].strip(INPUT_WHITESPACE)):
            return ToolResult(result=None, meta=meta, error="object is required")
        names = ResourceNames.from_env()
        entry = p2_names().get(names.logical(obj.lower()))
        if entry is None:
            return ToolResult(object_description(obj, None), meta)
        try:
            out = self._execute(type_sql(entry[1]), ctx, meta)
        except self.error_types as exc:
            return ToolResult(result=None, meta=meta, error=str(exc))
        return ToolResult(visible_object_description(obj, entry, out, names), meta)

    def uc_get_context(self, tool_input: dict[str, Any], ctx: Context) -> ToolResult:
        """Contract P1 from D's store in one statement, in N's ``get_context``
        shape (dbx-layer-7 rules 1 to 7, dbx-layer-9)."""
        meta = ToolMeta(platform=Platform.DATABRICKS)
        try:
            check_input(tool_input, _UC_GET_CONTEXT_PARAMS)
            for name in ("question", "role"):
                if not tool_input[name]:
                    raise ToolInputError(f"{name} is required")
            store = context_store(self._execute(context_sql(), ctx, meta))
        except (ToolInputError, ContextStoreError) + self.error_types as exc:  # noqa: RUF005 - mypy rejects the unpack
            return ToolResult(result=None, meta=meta, error=str(exc))
        question, role = tool_input["question"], tool_input["role"]
        focus: list[str] = tool_input.get("focus") or []
        return ToolResult(result=get_context(store, question, role, focus), meta=meta)

    def uc_query_metric(self, tool_input: dict[str, Any], ctx: Context) -> ToolResult:
        """Contract P3 as the run's principal [revision 3.3, seq S1]: the
        ``role`` argument must be a known role and is otherwise unused."""
        meta = ToolMeta(platform=Platform.DATABRICKS)
        try:
            given = metric_input(tool_input)
            known_role(given.role)
            sql, parameters = metric_sql(given)
            out = self._execute(sql, ctx, meta, parameters)
        except (ToolInputError,) + self.error_types as exc:  # noqa: RUF005 - mypy rejects the unpack
            return ToolResult(result=None, meta=meta, error=str(exc))
        result = {
            "metric": given.metric,
            "sql": sql,
            "columns": out.columns,
            "rows": [dict(zip(out.columns, r, strict=True)) for r in out.rows],
            "row_count": len(out.rows),
            "truncated": out.truncated,
        }
        return ToolResult(result=result, meta=meta)

    def uc_join_path(self, tool_input: dict[str, Any], ctx: Context) -> ToolResult:
        """Contract P4 over the approved join paths of the compiled layer only."""
        meta = ToolMeta(platform=Platform.DATABRICKS)
        try:
            check_input(tool_input, _UC_JOIN_PATH_PARAMS)
            rows = self._execute(join_paths_sql(), ctx, meta)
            result = approved_join_result(rows, tool_input["from"], tool_input["to"])
        except (ToolInputError, NoJoinPathError) + self.error_types as exc:  # noqa: RUF005 - mypy rejects the unpack
            return ToolResult(result=None, meta=meta, error=str(exc))
        return ToolResult(result=result, meta=meta)

    def uc_get_reference(self, tool_input: dict[str, Any], ctx: Context) -> ToolResult:
        """Contract P7 with N's input checks and unknown-set error, and the set
        name and key as named parameters [contract 3.1, 3.8, seq S1, check 1]."""
        try:
            given = reference_input(tool_input)
            check_input(tool_input, _GET_REFERENCE.params)
        except (ToolInputError, ReferenceInputError) as exc:
            meta = ToolMeta(platform=Platform.DATABRICKS)
            return ToolResult(result=None, meta=meta, error=str(exc))

        def shape(columns: list[str], rows: list[list[Any]], truncated: bool) -> Any:
            function = _GET_REFERENCE.fq_function
            return reference_envelope(function, columns, rows, truncated)

        sql = certified_call_sql(_GET_REFERENCE)
        return self._run(sql, ctx, shape, given.parameters())

    def handlers(self) -> dict[str, Handler]:
        out: dict[str, Handler] = {UC_DESCRIBE: self.uc_describe_object}
        out.update({t.tool: self.mirrored(t) for t in MIRRORED})
        out[UC_GET_CONTEXT] = self.uc_get_context
        out[UC_QUERY_METRIC] = self.uc_query_metric
        out[UC_JOIN_PATH] = self.uc_join_path
        return out


_configured: DatabricksTools | None = None


def configure(
    executor: SqlExecutor, error_types: tuple[type[Exception], ...] = ()
) -> DatabricksTools:
    """Set the executor that ``tool_handler`` uses."""
    global _configured
    built = DatabricksTools(executor, error_types)
    built.handlers()  # a missing certified query raises before any paid turn
    _configured = built
    return _configured


def tool_handler(name: str) -> Handler:
    """The ``py:`` factory for ``eval/config/arms.yaml``.

    The handler looks up the configured executor when it is called. Without
    one it returns a C3 error envelope.
    """
    if name not in TOOL_NAMES:
        raise KeyError(f"no arm D tool named {name}")

    def handler(tool_input: dict[str, Any], ctx: Context) -> ToolResult:
        if _configured is None:
            return ToolResult(
                result=None,
                meta=ToolMeta(platform=Platform.DATABRICKS),
                error=f"{name}: no Databricks executor is configured",
            )
        return _configured.handlers()[name](tool_input, ctx)

    return handler


__all__ = [
    "MIRRORED",
    "TOOL_NAMES",
    "UC_JOIN_PATH",
    "UC_QUERY_METRIC",
    "ApprovedPath",
    "Context",
    "DatabricksTools",
    "MetricFilter",
    "MetricInput",
    "MirroredTool",
    "NoJoinPathError",
    "SqlExecutor",
    "ToolInputError",
    "approved_paths",
    "choose_paths",
    "configure",
    "join_paths_sql",
    "known_role",
    "metric_input",
    "metric_sql",
    "p2_description",
    "p2_lookup",
    "ratified_dimensions",
    "tool_handler",
]
