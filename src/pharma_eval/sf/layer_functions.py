"""SQL table functions for the shared tool pairs. All UNTESTED on Snowflake.

Each runs with owner's rights, so a role needs only USAGE on the function. The
row and masking policies read CURRENT_ROLE, which stays the caller's session role.
"""

# ruff: noqa: S608  (the SQL is built from committed names and knowledge)

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from pharma_eval.sf.layer_names import Layer
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.shared.certified import CertifiedQuery
from pharma_semantic.shared.knowledge import (
    KNOWN_ROLES,
    ROLE_SEPARATOR,
    UNKNOWN_ROLE,
)
from pharma_semantic.shared.native import NativeKnowledge
from pharma_semantic.shared.reference_sql import (
    REFERENCE_COLUMNS,
    join_edges,
    reference_select,
    sql_str,
    warehouse_set_sql,
)
from pharma_semantic.shared.tool_contract import INPUT_WHITESPACE

# The inputs of each certified query, in the tool's order; True means required.
_CERTIFIED: dict[str, tuple[tuple[str, bool], ...]] = {
    "trace_supply_exposure": (("supplier_id", True), ("material_id", False)),
    "shortest_bom_path": (("material_id", True), ("finished_good", True)),
}
# Reference fields named after a platform, renamed as trace_supply_exposure names them.
_FIELDS = {"'fabric_ndc'": "'ndc_dashed'", "'databricks_ndc11'": "'ndc11'"}
# Result columns that are not VARCHAR.
_RESULT_TYPES = {
    "single_source": "BOOLEAN",
    "in_commercial_db": "BOOLEAN",
    "depth": "INT",
    "step": "INT",
    "example_path": "ARRAY",
    "ended": "DATE",
}


@dataclass(frozen=True)
class Function:
    name: str
    params: tuple[str, ...]  # "p_name TYPE", optionally "DEFAULT NULL"
    returns: tuple[tuple[str, str], ...]
    comment: str
    body: str

    def create_sql(self, layer: Layer) -> str:
        if "$$" in self.body:
            raise ValueError(f"{self.name}: the body holds $$")
        returns = ", ".join(f'"{c.upper()}" {t}' for c, t in self.returns)
        return (
            f"CREATE OR REPLACE FUNCTION {layer.own(self.name)}"
            f"({', '.join(self.params)})\n"
            f"RETURNS TABLE ({returns})\n"
            f"LANGUAGE SQL\nCOMMENT = {sql_str(self.comment)}\n"
            f"AS\n$$\n{self.body}\n$$"
        )

    def signature(self) -> str:
        """The argument types, as GRANT names a function."""
        return ", ".join(p.split()[1] for p in self.params)


def _certified(layer: Layer, query: CertifiedQuery) -> Function:
    inputs = _CERTIFIED[query.name]
    body = query.text.strip().rstrip(";")
    # p_ keeps a parameter apart from the column of the same name. Longest first,
    # so no input name rewrites the start of a longer one.
    for name, _ in sorted(inputs, key=lambda i: -len(i[0])):
        body = body.replace(f":{name}", f"p_{name}")
    tree = sqlglot.parse_one(body, read="snowflake")
    if not isinstance(tree, exp.Query):
        raise TypeError(f"{query.name}: not a query")
    columns = [n.lower() for n in tree.named_selects]
    if columns == ["*"]:
        inner = tree.args["from_"].this.this
        columns = [n.lower() for n in inner.named_selects]
    params = tuple(
        f"p_{name} VARCHAR" + ("" if required else " DEFAULT NULL")
        for name, required in inputs
    )
    returns = tuple((c, _RESULT_TYPES.get(c, "VARCHAR")) for c in columns)
    comment = layer.native(query.description)
    return Function(query.name, params, returns, comment, body)


def _get_reference(layer: Layer, ctx: BuildContext) -> Function:
    rows = layer.own("reference_rows")
    branches = [
        "SELECT r.set_name, r.key_value, r.row_json\n"
        f"  FROM {rows} AS r\n"
        "  WHERE LOWER(r.set_name) = LOWER(p_set_name)\n"
        "    AND (p_key IS NULL OR LOWER(r.key_value) = LOWER(p_key))"
    ]
    edges = join_edges(ctx.kb)
    for spec in ctx.kb.warehouse_sets:
        sql = warehouse_set_sql(spec, edges, "p_set_name", "p_key")
        for old, new in _FIELDS.items():
            sql = sql.replace(old, new)
        # Snowflake builds a JSON object with OBJECT_CONSTRUCT, keys in ABC order.
        branches.append(layer.native(sql.replace("NAMED_STRUCT", "OBJECT_CONSTRUCT")))
    sets = sorted(
        [s.name for s in ctx.kb.imported_sets] + [s.name for s in ctx.kb.warehouse_sets]
    )
    comment = (
        "Returns the rows of a reference set as JSON. The key matches without "
        f"regard to case. Sets: {', '.join(sets)}."
    )
    return Function(
        "get_reference",
        ("p_set_name VARCHAR", "p_key VARCHAR DEFAULT NULL"),
        tuple((c, "VARCHAR") for c in REFERENCE_COLUMNS),
        comment,
        reference_select(branches),
    )


def _table_name(expr: str) -> str:
    """``expr`` read as arm N's ``normalize_table_name`` reads a table name.

    Backticks, double quotes and brackets are dropped, ``INPUT_WHITESPACE`` is
    trimmed from each dotted part, and the name is lower-cased. Trimming the whole
    name and the run around each dot trims every part.
    """
    space = sql_str(INPUT_WHITESPACE)
    around_dot = sql_str(f"[{INPUT_WHITESPACE}]*[.][{INPUT_WHITESPACE}]*")
    unquoted = f"TRANSLATE({expr}, '`\"[]', '')"
    return f"LOWER(TRIM(REGEXP_REPLACE({unquoted}, {around_dot}, '.'), {space}))"


def _check_policy(layer: Layer) -> Function:
    """Arm D's check. Snowflake SQL cannot raise, so an input error returns one
    row with the finding ``error`` and no decision. The caller must raise it."""
    t = layer.own
    space = sql_str(INPUT_WHITESPACE)
    role = f"TRIM(COALESCE(p_role, ''), {space})"
    purpose = f"TRIM(COALESCE(p_purpose, ''), {space})"
    text = "LOWER(COALESCE(p_purpose, ''))"
    applies = "ARRAY_CONTAINS(rl.role::VARIANT, p.applies_to_roles)"
    purpose_ok = (
        "(ARRAY_CONTAINS('any'::VARIANT, p.purposes) "
        "OR ARRAYS_OVERLAP(p.purposes, c.cats))"
    )
    violation = (
        "SELECT 'violation', p.id, rs.uc_table, NULL, p.text, p.source_agreement,\n"
        "      p.alternative\n    FROM resolved AS rs"
    )

    def by(effect: str, match: str, extra: str) -> str:
        return (
            f"{violation}\n    JOIN {t('policies')} AS p\n"
            f"      ON p.effect = '{effect}' AND ARRAY_CONTAINS({match})\n"
            f"    {extra}"
        )

    deny = f"CROSS JOIN cats AS c CROSS JOIN rl\n    WHERE {applies} AND {purpose_ok}"
    branches = [
        "SELECT 'summary' AS finding, NULL AS policy, NULL AS table_name,\n"
        "      NULL AS columns, CONCAT(ARRAY_SIZE(p_tables), ' table(s) requested.')"
        " AS text,\n      NULL AS source_agreement, NULL AS alternative",
        "SELECT 'table_checked', NULL, rs.uc_table, NULL, rs.status, NULL, NULL\n"
        "    FROM resolved AS rs WHERE rs.uc_table IS NOT NULL",
        "SELECT 'unknown_table', NULL, rs.requested, NULL, 'Not a contract table.',\n"
        "      NULL, NULL\n    FROM resolved AS rs WHERE rs.uc_table IS NULL",
        by("deny", "rs.source_table::VARIANT, p.tables", deny),
        by("deny", "rs.status::VARIANT, p.table_status", deny),
        by(
            "allow_only",
            "rs.source_table::VARIANT, p.tables",
            "CROSS JOIN rl\n    WHERE NOT "
            "ARRAY_CONTAINS(rl.role::VARIANT, p.permits_roles)",
        ),
        "SELECT 'violation', p.id, NULL, NULL, p.text, p.source_agreement,\n"
        f"      p.alternative\n    FROM {t('policies')} AS p\n"
        "    CROSS JOIN cats AS c CROSS JOIN rl\n"
        "    WHERE p.effect = 'deny' AND ARRAY_SIZE(p.tables) = 0\n"
        "      AND ARRAY_SIZE(p.table_status) = 0\n"
        f"      AND {applies} AND ARRAYS_OVERLAP(p.purposes, c.cats)",
        "SELECT 'masking', p.id, rs.uc_table,\n"
        "      ARRAY_AGG(pc.column_name) WITHIN GROUP (ORDER BY pc.ordinal),\n"
        "      p.text, p.source_agreement, p.alternative\n"
        "    FROM resolved AS rs\n"
        f"    JOIN {t('policy_columns')} AS pc ON pc.source_table = rs.source_table\n"
        f"    JOIN {t('policies')} AS p ON p.id = pc.policy_id AND p.effect = 'mask'\n"
        "    GROUP BY p.id, rs.uc_table, rs.requested, p.text, p.source_agreement,\n"
        "      p.alternative",
    ]
    findings = "\n    UNION ALL\n    ".join(branches)
    body = f"""\
WITH
  rl AS (
    SELECT MAX(r.role) AS role FROM {t("roles")} AS r
    WHERE UPPER(r.role) = UPPER({role})
  ),
  known AS (
    SELECT LISTAGG(r.role, {sql_str(ROLE_SEPARATOR)})
      WITHIN GROUP (ORDER BY r.role) AS known
    FROM {t("roles")} AS r
  ),
  checked AS (
    SELECT rl.role, CASE
        WHEN {role} = '' THEN 'missing required input ''role'''
        WHEN {purpose} = '' THEN 'missing required input ''purpose'''
        WHEN rl.role IS NULL
          THEN CONCAT({sql_str(UNKNOWN_ROLE)}, p_role, {sql_str(KNOWN_ROLES)},
            k.known)
      END AS error
    FROM rl CROSS JOIN known AS k
  ),
  cats AS (
    SELECT ARRAY_AGG(DISTINCT k.category)
      WITHIN GROUP (ORDER BY k.category) AS cats
    FROM {t("purpose_keywords")} AS k
    WHERE REGEXP_INSTR({text}, k.keyword_pattern) > 0
      AND (k.context_pattern IS NULL
        OR REGEXP_INSTR({text}, k.context_pattern) > 0)
  ),
  req AS (
    SELECT f.value::VARCHAR AS requested
    FROM TABLE(FLATTEN(INPUT => p_tables)) AS f
  ),
  resolved AS (
    SELECT r.requested, kt.uc_table, kt.source_table, kt.status
    FROM req AS r
    LEFT JOIN {t("known_tables")} AS kt ON kt.alias = {_table_name("r.requested")}
  ),
  findings AS (
    {findings}
  )
SELECT * FROM (
  SELECT
    CASE
      WHEN MAX(IFF(f.finding = 'violation', 1, 0)) OVER () = 1 THEN 'deny'
      WHEN MAX(IFF(f.finding = 'unknown_table', 1, 0)) OVER () = 1 THEN 'unknown'
      ELSE 'allow'
    END AS decision,
    ck.role AS role, p_purpose AS purpose, c.cats AS purpose_categories,
    f.finding, f.policy, f.table_name, f.columns, f.text, f.source_agreement,
    f.alternative
  FROM findings AS f
  CROSS JOIN cats AS c
  CROSS JOIN checked AS ck
  WHERE ck.error IS NULL
  UNION ALL
  SELECT NULL, NULL, p_purpose, NULL, 'error', NULL, NULL, NULL, ck.error, NULL, NULL
  FROM checked AS ck
  WHERE ck.error IS NOT NULL
)
ORDER BY finding NULLS FIRST, policy NULLS FIRST, table_name NULLS FIRST"""
    comment = (
        "Checks tables against the data-use policies for a role and a stated "
        "purpose. Every row carries the decision: deny when a policy is violated, "
        "else unknown when a table is not a contract table, else allow. Findings "
        "are summary, table_checked, unknown_table, violation or masking, or one "
        "error row for a bad input. The check is advisory."
    )
    arrays = {"purpose_categories", "columns"}
    names = [
        "decision",
        "role",
        "purpose",
        "purpose_categories",
        "finding",
        "policy",
        "table_name",
        "columns",
        "text",
        "source_agreement",
        "alternative",
    ]
    return Function(
        "check_policy",
        ("p_tables ARRAY", "p_role VARCHAR", "p_purpose VARCHAR"),
        tuple((n, "ARRAY" if n in arrays else "VARCHAR") for n in names),
        comment,
        body,
    )


def _lookups(layer: Layer, native: NativeKnowledge) -> list[Function]:
    """table_docs, context_store and join_paths, which mirror no arm N tool."""
    docs = Function(
        "table_docs",
        ("p_object_name VARCHAR",),
        (("column_name", "VARCHAR"), ("comment", "VARCHAR")),
        "The comment of a table and of each of its documented columns.",
        f"SELECT d.column_name, d.comment FROM {layer.own('table_doc_rows')} AS d\n"
        "WHERE UPPER(d.uc_table) = UPPER(TRIM(p_object_name))\n"
        "ORDER BY d.column_name NULLS FIRST",
    )
    store = Function(
        "context_store",
        (),
        (("name", "VARCHAR"), ("body", "VARCHAR")),
        "One row per store table: its name and its rows as one JSON array.",
        f"SELECT s.name, s.body FROM {layer.own('context_rows')} AS s",
    )
    columns = ("path", "from_concept", "to_concept", "description", "transform")
    types = {c: "VARCHAR" for c in columns} | {"max_depth": "INT", "ordinal": "INT"}
    types["step"] = "VARCHAR"
    rows = []
    for p in sorted(native.knowledge.join_paths, key=lambda p: p.name):
        for i, step in enumerate(p.steps, 1):
            values = [p.name, p.from_concept, p.to_concept, p.description]
            row = [sql_str(layer.native(v)) for v in values]
            row.append(sql_str(layer.native(p.transform)) if p.transform else "NULL")
            row += ["NULL" if p.max_depth is None else str(p.max_depth), str(i)]
            row.append(sql_str(layer.native(step)))
            rows.append(f"  ({', '.join(row)})")
    header = ", ".join(f'"{c.upper()}"' for c in types)
    paths = Function(
        "join_paths",
        (),
        tuple(types.items()),
        "The approved join paths, one row per step in path order.",
        "SELECT * FROM (VALUES\n" + ",\n".join(rows) + f"\n) AS p({header})",
    )
    return [docs, store, paths]


def functions(
    layer: Layer, ctx: BuildContext, native: NativeKnowledge
) -> list[Function]:
    return [
        *(_certified(layer, q) for q in native.certified),
        _get_reference(layer, ctx),
        _check_policy(layer),
        *_lookups(layer, native),
    ]
