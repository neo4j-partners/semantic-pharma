"""UC SQL table functions for arm D's tools.

Each certified query, read by ``pharma_semantic.shared.certified``, becomes one
function named after its file, with the query text as its body. The reference
and policy functions take the same inputs as their arm N tools, and their bodies
are generated here.
"""

from __future__ import annotations

from pharma_semantic.databricks.common import (
    CONTEXT_STORE,
    CONTEXT_STORE_FUNCTION,
    JOIN_PATHS_FUNCTION,
    REF_SCHEMA,
    TABLE_DOCS,
    TABLE_DOCS_FUNCTION,
    CompileError,
    Statement,
    ident,
    sql_str,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.joins import JoinEdge
from pharma_semantic.shared.certified import CertifiedQuery, load_certified
from pharma_semantic.shared.knowledge import (
    KNOWN_ROLES,
    ROLE_SEPARATOR,
    UNKNOWN_ROLE,
)
from pharma_semantic.shared.reference_sql import (
    REFERENCE_COLUMNS,
    reference_select,
    warehouse_set_sql,
)
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    ARM_N_TOOL_SCHEMAS,
    INPUT_WHITESPACE,
)

from .function_definition import (
    FunctionParam as FunctionParam,
)
from .function_definition import (
    UcFunction as UcFunction,
)

_REF_COLUMNS: tuple[tuple[str, str], ...] = tuple(
    (name, "STRING") for name in REFERENCE_COLUMNS
)


def _reference(ctx: BuildContext, edges: list[JoinEdge]) -> UcFunction:
    """The branch builder and the row order are shared with N's get_reference
    [contract 3.8, seq M1]."""
    fn = "get_reference"
    branches = [
        "SELECT r.set_name, r.key_value, r.row_json\n"
        f"  FROM {REF_SCHEMA}.reference_rows AS r\n"
        f"  WHERE r.set_name = {fn}.set_name\n"
        f"    AND ({fn}.key IS NULL OR LOWER(r.key_value) = LOWER({fn}.key))"
    ]
    branches.extend(
        warehouse_set_sql(ws, edges, f"{fn}.set_name", f"{fn}.key")
        for ws in ctx.kb.warehouse_sets
    )
    body = reference_select(branches)
    names = [s.name for s in ctx.kb.imported_sets] + [
        w.name for w in ctx.kb.warehouse_sets
    ]
    comment = (
        "Returns the rows of a reference set "
        "as JSON. The key matches without regard to case. Sets: "
        + ", ".join(names)
        + "."
    )
    return UcFunction(
        fn,
        (
            FunctionParam("set_name", "STRING", True, "string"),
            FunctionParam("key", "STRING", False, "string"),
        ),
        _REF_COLUMNS,
        comment,
        body,
    )


POLICY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("decision", "STRING"),
    ("role", "STRING"),
    ("purpose", "STRING"),
    ("purpose_categories", "ARRAY<STRING>"),
    ("finding", "STRING"),
    ("policy", "STRING"),
    ("table_name", "STRING"),
    ("columns", "ARRAY<STRING>"),
    ("text", "STRING"),
    ("source_agreement", "STRING"),
    ("alternative", "STRING"),
)


def _trimmed(expr: str) -> str:
    """``expr`` with ``INPUT_WHITESPACE`` trimmed from both ends, NULL as ''."""
    chars = ", ".join(f"CHR({ord(c)})" for c in INPUT_WHITESPACE)
    return f"TRIM(BOTH CONCAT({chars}) FROM COALESCE({expr}, ''))"


def _table_name(expr: str) -> str:
    """``expr`` read as arm N's ``normalize_table_name`` reads a table name.

    Backticks, double quotes and brackets are dropped, each dotted part is
    trimmed, and the name is lower-cased.
    """
    parts = f"SPLIT(TRANSLATE({expr}, '`\"[]', ''), '[.]')"
    return f"LOWER(ARRAY_JOIN(TRANSFORM({parts}, x -> {_trimmed('x')}), '.'))"


def _policy() -> UcFunction:
    fn = "check_policy"
    role = "rl.role"
    applies = f"ARRAY_CONTAINS(p.applies_to_roles, {role})"
    purpose_ok = (
        "(ARRAY_CONTAINS(p.purposes, 'any') OR ARRAYS_OVERLAP(p.purposes, c.cats))"
    )
    purpose_text = f"LOWER(COALESCE({fn}.purpose, ''))"
    has_cols = "FILTER(p.columns, x -> STARTSWITH(x, CONCAT(rs.source_table, '.')))"
    viol = (
        "'violation', p.id, rs.uc_table, CAST(NULL AS ARRAY<STRING>), p.text, "
        "p.source_agreement, p.alternative"
    )
    # The unknown-role text is the shared one that arm N raises too.
    unknown_role = (
        f"CONCAT({sql_str(UNKNOWN_ROLE)}, {fn}.role, {sql_str(KNOWN_ROLES)}, rl.known)"
    )
    known_roles = (
        f"ARRAY_JOIN(ARRAY_SORT(COLLECT_LIST(r.role)), {sql_str(ROLE_SEPARATOR)})"
    )
    # An input error is raised from the role column, which every result row
    # carries. The checks run in the order arm N runs them.
    error = f"""CASE
        WHEN {_trimmed(f"{fn}.role")} = '' THEN 'missing required input ''role'''
        WHEN {_trimmed(f"{fn}.purpose")} = ''
          THEN 'missing required input ''purpose'''
        WHEN rl.role IS NULL
          THEN {unknown_role}
      END"""
    # Unity Catalog treats an input inside the body as an outer reference, and
    # rejects an aggregate that mixes it with a table column
    # (AGGREGATE_FUNCTION_MIXED_OUTER_LOCAL_REFERENCES). So the role match puts
    # the input in its WHERE and aggregates only the table column, and the known
    # roles list is a separate subquery with no input at all. Each subquery
    # aggregates without GROUP BY, so rl stays one row.
    body = f"""\
WITH
  rl AS (
    SELECT m.role, k.known
    FROM (
      SELECT MAX(r.role) AS role
      FROM {REF_SCHEMA}.roles AS r
      WHERE UPPER(r.role) = UPPER({_trimmed(f"{fn}.role")})
    ) AS m
    CROSS JOIN (
      SELECT {known_roles} AS known
      FROM {REF_SCHEMA}.roles AS r
    ) AS k
  ),
  checked AS (
    SELECT rl.role, {error} AS error
    FROM rl
  ),
  cats AS (
    SELECT ARRAY_SORT(COLLECT_SET(k.category)) AS cats
    FROM {REF_SCHEMA}.purpose_keywords AS k
    WHERE {purpose_text} RLIKE k.keyword_pattern
      AND (k.context_pattern IS NULL OR {purpose_text} RLIKE k.context_pattern)
  ),
  req AS (
    SELECT EXPLODE({fn}.tables) AS requested
  ),
  resolved AS (
    SELECT r.requested, kt.uc_table, kt.source_table, kt.status
    FROM req AS r
    LEFT JOIN {REF_SCHEMA}.known_tables AS kt ON kt.alias = {_table_name("r.requested")}
  ),
  findings AS (
    SELECT 'summary' AS finding, CAST(NULL AS STRING) AS policy,
      CAST(NULL AS STRING) AS table_name, CAST(NULL AS ARRAY<STRING>) AS columns,
      CONCAT(CAST(SIZE({fn}.tables) AS STRING), ' table(s) requested.') AS text,
      CAST(NULL AS STRING) AS source_agreement, CAST(NULL AS STRING) AS alternative
    UNION ALL
    SELECT 'table_checked', NULL, rs.uc_table, NULL, rs.status, NULL, NULL
    FROM resolved AS rs WHERE rs.uc_table IS NOT NULL
    UNION ALL
    SELECT 'unknown_table', NULL, rs.requested, NULL,
      'Not a contract table.', NULL, NULL
    FROM resolved AS rs WHERE rs.uc_table IS NULL
    UNION ALL
    SELECT {viol}
    FROM resolved AS rs
    JOIN {REF_SCHEMA}.policies AS p
      ON p.effect = 'deny' AND ARRAY_CONTAINS(p.tables, rs.source_table)
    CROSS JOIN cats AS c
    CROSS JOIN rl
    WHERE {applies} AND {purpose_ok}
    UNION ALL
    SELECT {viol}
    FROM resolved AS rs
    JOIN {REF_SCHEMA}.policies AS p
      ON p.effect = 'deny' AND ARRAY_CONTAINS(p.table_status, rs.status)
    CROSS JOIN cats AS c
    CROSS JOIN rl
    WHERE {applies} AND {purpose_ok}
    UNION ALL
    SELECT {viol}
    FROM resolved AS rs
    JOIN {REF_SCHEMA}.policies AS p
      ON p.effect = 'allow_only' AND ARRAY_CONTAINS(p.tables, rs.source_table)
    CROSS JOIN rl
    WHERE NOT ARRAY_CONTAINS(p.permits_roles, {role})
    UNION ALL
    SELECT 'violation', p.id, NULL, NULL, p.text, p.source_agreement, p.alternative
    FROM {REF_SCHEMA}.policies AS p
    CROSS JOIN cats AS c
    CROSS JOIN rl
    WHERE p.effect = 'deny' AND SIZE(p.tables) = 0 AND SIZE(p.table_status) = 0
      AND {applies} AND ARRAYS_OVERLAP(p.purposes, c.cats)
    UNION ALL
    SELECT 'masking', p.id, rs.uc_table,
      TRANSFORM({has_cols}, x -> SUBSTRING_INDEX(x, '.', -1)),
      p.text, p.source_agreement, p.alternative
    FROM resolved AS rs
    JOIN {REF_SCHEMA}.policies AS p
      ON p.effect = 'mask' AND SIZE({has_cols}) > 0
  )
SELECT
  CASE
    WHEN MAX(CASE WHEN f.finding = 'violation' THEN 1 ELSE 0 END) OVER () = 1
      THEN 'deny'
    WHEN MAX(CASE WHEN f.finding = 'unknown_table' THEN 1 ELSE 0 END) OVER () = 1
      THEN 'unknown'
    ELSE 'allow'
  END AS decision,
  CASE WHEN ck.error IS NOT NULL THEN raise_error(ck.error) ELSE ck.role END AS role,
  {fn}.purpose AS purpose, c.cats AS purpose_categories,
  f.finding, f.policy, f.table_name, f.columns, f.text, f.source_agreement,
  f.alternative
FROM findings AS f
CROSS JOIN cats AS c
CROSS JOIN checked AS ck
ORDER BY f.finding, f.policy, f.table_name"""
    comment = (
        "Checks tables against the data-use "
        "policies for a role and a stated purpose. Every row carries the decision: "
        "deny when a policy is violated, else unknown when a table is not a "
        "contract table, else allow. Findings are summary, table_checked, "
        "unknown_table, violation or masking. The check is advisory."
    )
    return UcFunction(
        fn,
        (
            FunctionParam("tables", "ARRAY<STRING>", True, "array"),
            FunctionParam("role", "STRING", True, "string"),
            FunctionParam("purpose", "STRING", True, "string"),
        ),
        POLICY_COLUMNS,
        comment,
        body,
    )


DOC_COLUMNS: tuple[tuple[str, str], ...] = (
    ("column_name", "STRING"),
    ("comment", "STRING"),
)


def docs_function() -> UcFunction:
    """The table docs lookup that ``uc_describe`` calls. It mirrors no arm N tool.

    The roles may execute it but hold no SELECT on the ref schema. A SQL function
    reads its tables with its owner's rights, so the roles see only the docs.
    """
    fn = TABLE_DOCS_FUNCTION.rsplit(".", 1)[1]
    body = (
        "SELECT d.column_name, d.comment\n"
        f"  FROM {TABLE_DOCS} AS d\n"
        f"  WHERE LOWER(d.uc_table) = LOWER({fn}.object_name)\n"
        "ORDER BY d.column_name NULLS FIRST"
    )
    comment = (
        "Table and column descriptions of a ratified table by its full UC name. A "
        "row with a null column_name is the table description. uc_describe uses "
        "them for a foreign catalog table, which cannot hold UC comments."
    )
    out = UcFunction(
        fn,
        (FunctionParam("object_name", "STRING", True, "string"),),
        DOC_COLUMNS,
        comment,
        body,
    )
    if out.fq_name != TABLE_DOCS_FUNCTION:
        raise CompileError(f"docs function {out.fq_name} is not {TABLE_DOCS_FUNCTION}")
    return out


JOIN_PATH_COLUMNS: tuple[tuple[str, str], ...] = (
    ("path", "STRING"),
    ("from_concept", "STRING"),
    ("to_concept", "STRING"),
    ("description", "STRING"),
    ("transform", "STRING"),
    ("max_depth", "INT"),
    ("ordinal", "INT"),
    ("step", "STRING"),
)


def join_paths_function(ctx: BuildContext) -> UcFunction:
    """The approved join paths of the shared knowledge, one row per step in path
    order, as ``uc_join_path`` reads them (contract P4). It mirrors no arm N tool.
    """
    rows = [
        ", ".join(
            [
                *(sql_str(v) for v in (p.name, p.from_concept, p.to_concept)),
                sql_str(p.description),
                sql_str(p.transform) if p.transform else "NULL",
                "NULL" if p.max_depth is None else str(p.max_depth),
                str(i),
                sql_str(step),
            ]
        )
        for p in sorted(ctx.kb.join_paths, key=lambda p: p.name)
        for i, step in enumerate(p.steps, 1)
    ]
    columns = ", ".join(ident(name) for name, _ in JOIN_PATH_COLUMNS)
    values = ",\n  ".join(f"({row})" for row in rows)
    body = f"SELECT * FROM (VALUES\n  {values}\n) AS p({columns})"
    comment = (
        "The approved join paths, one row per step in path order: the path name, "
        "its from and to concepts, its description, its key transform, its "
        "maximum depth and each step column."
    )
    out = UcFunction("join_paths", (), JOIN_PATH_COLUMNS, comment, body)
    if out.fq_name != JOIN_PATHS_FUNCTION:
        raise CompileError(
            f"join path function {out.fq_name} is not {JOIN_PATHS_FUNCTION}"
        )
    return out


STORE_COLUMNS: tuple[tuple[str, str], ...] = (("name", "STRING"), ("body", "STRING"))


def context_store_function() -> UcFunction:
    """D's store, as ``uc_get_context`` reads it (contract P1, dbx-layer-9 review
    MUST 3): one row per ``CONTEXT_STORE`` table, holding its rows as one JSON
    array, so the row limit cannot cut a table short. It takes no argument and
    filters nothing by caller. P1 shapes the rows by role, as N does.
    """
    selects = []
    for table, columns in CONTEXT_STORE.items():
        fields = ", ".join(f"{sql_str(c)}, {ident(c)}" for c in columns.split())
        selects.append(
            f"SELECT {sql_str(table.rpartition('.')[2])} AS name, "
            f"to_json(collect_list(named_struct({fields}))) AS body FROM {table}"
        )
    comment = "One row per store table: its name and its rows as one JSON array."
    body = "\nUNION ALL ".join(selects)
    out = UcFunction("context_store", (), STORE_COLUMNS, comment, body)
    if out.fq_name != CONTEXT_STORE_FUNCTION:
        raise CompileError(f"store function {out.fq_name} is not the P1 store")
    return out


def certified_function(query: CertifiedQuery) -> UcFunction:
    """The UC function for one certified query, named after its file.

    Its inputs are the fields of the tool schema for the query, as STRING. Each
    ``:<input>`` marker in the text reads as ``<function>.<input>``. The
    description is the function comment. The result columns are the query's
    own, so the function declares none.
    """
    fn, body = query.name, query.text
    schema = ARM_N_TOOL_SCHEMAS.get(fn) or ARM_D_FIXED_TOOL_SCHEMAS[f"uc_{fn}"]
    fields = schema.input_schema["properties"]
    # Longest first, so no input name rewrites the start of a longer one.
    for name in sorted(fields, key=len, reverse=True):
        body = body.replace(f":{name}", f"{fn}.{name}")
    required = set(schema.input_schema["required"])
    params = tuple(
        FunctionParam(name, "STRING", name in required, field["type"])
        for name, field in fields.items()
    )
    return UcFunction(fn, params, (), query.description, body)


def compile_functions(ctx: BuildContext, edges: list[JoinEdge]) -> list[UcFunction]:
    """One function per certified query file, then the reference and policy
    functions."""
    queries = load_certified()
    return [*map(certified_function, queries), _reference(ctx, edges), _policy()]


def function_statements(functions: list[UcFunction], section: str) -> list[Statement]:
    return [Statement(section, f.create_sql()) for f in functions]


__all__ = [
    "UcFunction",
    "certified_function",
    "compile_functions",
    "context_store_function",
    "docs_function",
    "function_statements",
    "join_paths_function",
]
