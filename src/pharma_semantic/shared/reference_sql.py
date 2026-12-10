"""Contract P7's reference SQL, inputs and envelope, shared by both arms.

D's compile builds its ``tools.get_reference`` body here, D's handler checks its
inputs here, and N runs the same warehouse branch for one set [contract 3.8,
seq M1]. Moved from ``databricks/functions.py``, ``databricks/joins.py`` and
``databricks/common.py`` with no change to the compiled bytes.

Join edges come from the semantic model relationships and the join paths.
Relationships are structured, so they compile directly. Join path steps are an
ordered list of columns, not a list of join conditions, so each join path is
mapped to its edges here by name. A join path without a mapping is an error,
which keeps new knowledge from being dropped without notice.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pharma_semantic.shared.errors import ConfigError
from pharma_semantic.shared.knowledge import KnowledgeBase, WarehouseSet
from pharma_semantic.shared.manifest import DATABRICKS_PREFIX, FABRIC_NAMESPACE
from pharma_semantic.shared.tool_contract import REFERENCE_SETS
from pharma_settings.resources import DEFAULT_NAMES

REFERENCE_COLUMNS = ("set_name", "key_value", "row_json")
"""The columns of every P7 result row, on both arms [contract 3.9]."""
N_SET_NAME = ":set_name"
N_KEY = "CAST(:key AS STRING)"
"""N's set name and key expressions. The cast makes a ``None`` key a typed
STRING NULL, since the connector sends ``None`` untyped [seq check 1]."""
N_REFERENCE_SHOWN = (
    "SELECT * FROM get_reference(CAST(:set_name AS STRING), CAST(:key AS STRING))"
)
"""The SQL the model sees for N's warehouse P7 call in place of the branch that
ran: D's call after the term map [neo-layer-9 rule 22 R2, seq S1]."""


class SqlBuildError(ConfigError):
    """The shared knowledge cannot be built into SQL."""


class ReferenceInputError(ValueError):
    """A P7 input is missing, has the wrong type or names no reference set."""


def sql_str(value: str) -> str:
    """Quote ``value`` as a Databricks SQL string literal.

    Spark SQL joins adjacent literals, so a doubled quote does not escape. Use
    backslash escapes instead.
    """
    escaped = value.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
    return f"'{escaped}'"


def uc_table(ref: str) -> str:
    """Return the Unity Catalog name for a knowledge table reference.

    Databricks tables keep their name. Fabric tables map to the federated
    ``supply_demo.dbo.<table>`` name in lower case.
    """
    if ref.startswith(f"{FABRIC_NAMESPACE}."):
        return ref.lower()
    if ref.startswith(f"{DATABRICKS_PREFIX}."):
        return ref
    raise SqlBuildError(f"not a contract table reference: {ref}")


def row_json(row: Mapping[str, Any]) -> str:
    """The ``row_json`` text of one imported reference row, on both arms: sorted
    keys and no ASCII escapes [contract 3.9, seq M1]."""
    return json.dumps(row, sort_keys=True, ensure_ascii=False)


MANY_TO_ONE = "MANY_TO_ONE"
MANY_TO_MANY = "MANY_TO_MANY"


@dataclass(frozen=True)
class JoinEdge:
    """One equality join between two contract columns."""

    left: str
    """Fully qualified knowledge column reference on the many side."""
    right: str
    cardinality: str
    source: str
    """The relationship or join path the edge comes from."""
    left_expr: str | None = None
    """A SQL expression over the left alias that replaces the plain column."""
    note: str = ""
    right_alias: str | None = None


_XREF = "SUPPLY_DEMO.dbo.MATERIAL_NDC_XREF"
PRODUCT = "pharma_demo.core.product"

JOIN_PATH_EDGES: dict[str, tuple[JoinEdge, ...]] = {
    "Material to PackagedProduct (cross-platform)": (
        JoinEdge(
            f"{_XREF}.MATERIAL_ID",
            "SUPPLY_DEMO.dbo.MATERIAL.MATERIAL_ID",
            MANY_TO_ONE,
            "",
        ),
        JoinEdge(
            f"{_XREF}.NDC",
            f"{PRODUCT}.prod_ndc11",
            MANY_TO_ONE,
            "",
            left_expr="REPLACE({alias}.`ndc`, '-', '')",
            note="Fabric NDCs are dashed. Strip the dashes before the join.",
        ),
    ),
    "Supplier to finished goods (multi-level BOM)": (
        JoinEdge(
            "SUPPLY_DEMO.dbo.SUPPLIER_MATERIAL.SUPPLIER_ID",
            "SUPPLY_DEMO.dbo.SUPPLIER.SUPPLIER_ID",
            MANY_TO_ONE,
            "",
        ),
        JoinEdge(
            "SUPPLY_DEMO.dbo.SUPPLIER_MATERIAL.MATERIAL_ID",
            "SUPPLY_DEMO.dbo.BOM.CHILD_MATERIAL_ID",
            MANY_TO_MANY,
            "",
            note=(
                "One BOM level only. Use the function "
                f"{DEFAULT_NAMES.semantic_catalog}.tools.trace_supply_exposure "
                "for the full walk."
            ),
        ),
        JoinEdge(
            "SUPPLY_DEMO.dbo.BOM.PARENT_MATERIAL_ID",
            "SUPPLY_DEMO.dbo.MATERIAL.MATERIAL_ID",
            MANY_TO_ONE,
            "",
            note="Keep only current edges: EFF_TO on or after the as-of date.",
        ),
    ),
    "PackagedProduct to customers and payers": (
        JoinEdge(
            "pharma_demo.raw_3p.rxt_wkly.prscrbr_me",
            "pharma_demo.core.prescriber.prscrbr_me",
            MANY_TO_ONE,
            "",
        ),
        JoinEdge(
            "pharma_demo.core.prescriber.account_id",
            "pharma_demo.core.account.account_id",
            MANY_TO_ONE,
            "",
        ),
        JoinEdge(
            "pharma_demo.core.account.parent_account_id",
            "pharma_demo.core.account.account_id",
            MANY_TO_ONE,
            "",
            note="Roll clinics up to their health system.",
            right_alias="parent_account",
        ),
        JoinEdge(
            "pharma_demo.raw_3p.rxt_wkly.plan_id",
            "pharma_demo.core.payer_spine.plan_id",
            MANY_TO_ONE,
            "",
        ),
    ),
    "Prescription to TherapeuticMarket": (
        JoinEdge(
            "pharma_demo.raw_3p.rxt_wkly.prod_ndc11",
            "pharma_demo.biz.mkt_def_driver.prod_ndc11",
            MANY_TO_MANY,
            "",
            note="Keep the market rows whose eff_from to eff_to window holds the week.",
        ),
    ),
    "Claim to ClaimRejection group": (
        JoinEdge(
            "pharma_demo.raw_3p.clmlns_adj.rej_rsn_cd",
            "pharma_demo.ref.rej_code.rej_rsn_cd",
            MANY_TO_ONE,
            "",
        ),
    ),
    "SalesRep to Prescriber": (
        JoinEdge(
            "pharma_demo.core.rep_roster.terr_id",
            "pharma_demo.core.prescriber.terr_id",
            MANY_TO_MANY,
            "",
            note="TEAL and CORAL reps cover the prescribers in their territory.",
        ),
        JoinEdge(
            "pharma_demo.core.prescriber.terr_id",
            "pharma_demo.core.territory.terr_id",
            MANY_TO_ONE,
            "",
        ),
        JoinEdge(
            "pharma_demo.core.rep_roster.district_id",
            "pharma_demo.core.territory.district_id",
            MANY_TO_MANY,
            "",
            note="INDIGO reps cover every territory in their district.",
        ),
    ),
    "DistributionCenter to demand": (
        JoinEdge(
            "SUPPLY_DEMO.dbo.DC_INV.DC_ID",
            "SUPPLY_DEMO.dbo.WHSLR_SHIP.DC_ID",
            MANY_TO_MANY,
            "",
            note="Join on DC_ID and MATERIAL_ID together.",
        ),
        JoinEdge(
            "SUPPLY_DEMO.dbo.DC_INV.MATERIAL_ID",
            "SUPPLY_DEMO.dbo.WHSLR_SHIP.MATERIAL_ID",
            MANY_TO_MANY,
            "",
            note="Join on DC_ID and MATERIAL_ID together.",
        ),
    ),
}


def relationship_edges(kb: KnowledgeBase) -> list[JoinEdge]:
    edges = []
    for model in kb.semantic_models:
        sources = {d.name: d.source for d in model.datasets}
        keys = {d.name: set(d.primary_key) for d in model.datasets}
        for rel in model.relationships:
            for left, right in zip(rel.from_columns, rel.to_columns, strict=True):
                unique = keys[rel.to_dataset] == {right}
                edges.append(
                    JoinEdge(
                        f"{sources[rel.from_dataset]}.{left}",
                        f"{sources[rel.to_dataset]}.{right}",
                        MANY_TO_ONE if unique else MANY_TO_MANY,
                        rel.name,
                    )
                )
    return edges


def join_edges(kb: KnowledgeBase) -> list[JoinEdge]:
    """Every join edge, deduplicated on its two columns and left expression.
    Raises ``SqlBuildError`` for a join path without a mapping."""
    edges = relationship_edges(kb)
    for path in kb.join_paths:
        if path.name not in JOIN_PATH_EDGES:
            raise SqlBuildError(f"join path {path.name!r} has no Databricks mapping")
        edges.extend(
            JoinEdge(
                e.left,
                e.right,
                e.cardinality,
                path.name,
                e.left_expr,
                e.note,
                e.right_alias,
            )
            for e in JOIN_PATH_EDGES[path.name]
        )
    unique: dict[tuple[str, str, str | None], JoinEdge] = {}
    for edge in edges:
        unique.setdefault((edge.left, edge.right, edge.left_expr), edge)
    return list(unique.values())


def _table_pattern(tables: list[str]) -> re.Pattern[str]:
    names = sorted(tables, key=len, reverse=True)
    return re.compile("(" + "|".join(re.escape(t) for t in names) + r")\.(\w+)")


def warehouse_set_sql(
    ws: WarehouseSet, edges: Sequence[JoinEdge], set_name: str, key_input: str
) -> str:
    """One SELECT that reads a warehouse reference set live. ``set_name`` and
    ``key_input`` are the SQL expressions of the two inputs: D's function
    arguments or N's named parameters [seq M1]."""
    tables = [ws.from_table]
    for ref in ws.fields.values():
        table = ref.rpartition(".")[0]
        if table not in tables:
            tables.append(table)
    alias = {t: f"t{i}" for i, t in enumerate(tables)}
    pattern = _table_pattern(tables)

    def rewrite(sql: str) -> str:
        return pattern.sub(lambda m: f"{alias[m.group(1)]}.{m.group(2).lower()}", sql)

    joins = []
    joined = {ws.from_table}
    for table in tables[1:]:
        cond = None
        if ws.join and f"{table}." in ws.join:
            cond = rewrite(ws.join)
        else:
            for e in edges:
                lt, rt = e.left.rpartition(".")[0], e.right.rpartition(".")[0]
                if {lt, rt} == {table} | ({lt, rt} & joined) and lt != rt:
                    cond = rewrite(f"{e.left} = {e.right}")
                    break
        if cond is None:
            raise SqlBuildError(f"reference set {ws.name}: no join to {table}")
        joins.append(f"LEFT JOIN {uc_table(table)} AS {alias[table]} ON {cond}")
        joined.add(table)
    struct = ", ".join(
        f"{sql_str(out)}, {rewrite(ref)}" for out, ref in ws.fields.items()
    )
    key = rewrite(ws.fields[ws.key])
    join_sql = "".join(f"\n  {j}" for j in joins)
    return (
        f"SELECT DISTINCT {sql_str(ws.name)} AS set_name,\n"  # noqa: S608 - names come from the manifest, literals via sql_str, inputs are bound.
        f"    CAST({key} AS STRING) AS key_value,\n"
        f"    TO_JSON(NAMED_STRUCT({struct})) AS row_json\n"
        f"  FROM {uc_table(ws.from_table)} AS t0{join_sql}\n"
        f"  WHERE {set_name} = {sql_str(ws.name)}\n"
        f"    AND ({key_input} IS NULL OR LOWER(CAST({key} AS STRING)) = "
        f"LOWER({key_input}))"
    )


def reference_select(branches: Sequence[str]) -> str:
    """The union of ``branches`` in P7's row order. The row limit and the cut
    flag apply after this order [seq S1]."""
    return (
        "SELECT * FROM (\n  "  # noqa: S608 - branches come from warehouse_set_sql.
        + "\n  UNION ALL\n  ".join(branches)
        + "\n)\nORDER BY set_name, key_value, row_json"
    )


@dataclass(frozen=True)
class ReferenceInput:
    """P7's inputs after the shared checks. An empty key is no key [seq S1]."""

    set_name: str
    key: str | None

    def parameters(self) -> dict[str, str | None]:
        """The named parameters. A missing key is ``None`` [seq check 1]."""
        return {"set_name": self.set_name, "key": self.key}


def unknown_set_error(set_name: str) -> str:
    return (
        f"unknown reference set {set_name}; "
        f"known sets: {', '.join(sorted(REFERENCE_SETS))}"
    )


def reference_input(args: Mapping[str, object]) -> ReferenceInput:
    """Check P7's ``set_name`` and ``key`` against the contract's set list
    [seq S1, check 2]. Other fields are the caller's to check."""
    set_name, key = args.get("set_name"), args.get("key")
    if set_name is None or set_name == "":
        raise ReferenceInputError("missing required input 'set_name'")
    if not isinstance(set_name, str):
        raise ReferenceInputError("input 'set_name' must be a string")
    if key is not None and not isinstance(key, str):
        raise ReferenceInputError("input 'key' must be a string")
    if set_name not in REFERENCE_SETS:
        raise ReferenceInputError(unknown_set_error(set_name))
    return ReferenceInput(set_name, key or None)


def reference_envelope(
    function: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    truncated: bool,
) -> dict[str, Any]:
    """P7's result on both arms [contract 3.9]. It holds no SQL text."""
    return {
        "function": function,
        "columns": list(columns),
        "rows": [dict(zip(columns, r, strict=True)) for r in rows],
        "row_count": len(rows),
        "truncated": truncated,
    }


__all__ = [
    "JOIN_PATH_EDGES",
    "MANY_TO_MANY",
    "MANY_TO_ONE",
    "N_KEY",
    "N_REFERENCE_SHOWN",
    "N_SET_NAME",
    "PRODUCT",
    "REFERENCE_COLUMNS",
    "JoinEdge",
    "ReferenceInput",
    "ReferenceInputError",
    "SqlBuildError",
    "join_edges",
    "reference_envelope",
    "reference_input",
    "reference_select",
    "relationship_edges",
    "row_json",
    "sql_str",
    "uc_table",
    "unknown_set_error",
    "warehouse_set_sql",
]
