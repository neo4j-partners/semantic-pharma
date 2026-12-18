"""Arms D and N decide check_policy the same way.

Arm D's check_policy is a SQL table function over the ref tables. Arm N's is
Python over Cypher reads. Every case here runs through both real
implementations and the two full decisions must be equal:

* arm D: the compiled ref tables and the compiled function body, run in DuckDB
  after a few dialect rewrites (``_duck``);
* arm N: ``NeoTools.check_policy`` over the arm N load plan (``arm_n``).

Arm D's finding rows are folded into arm N's result shape. Both arms' lists are
sorted, so the comparison does not depend on row order. An input error must
carry the same message on both arms.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import duckdb
import pytest
import sqlglot

from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.knowledge import purpose_keywords, role_names

REF_TABLES = ("policies", "known_tables", "purpose_keywords", "roles")
FUNCTION = "FUNCTION pharma_semantic.tools.check_policy("
PATIENT_LEVEL = "raw_3p.pathpt_lvl"
ANALYST = "COMMERCIAL_ANALYST"

# Databricks SQL to DuckDB. Each rewrite keeps the meaning of the compiled SQL.
_DIALECT: tuple[tuple[str, str], ...] = (
    (r"check_policy\.tables", "CAST($tables AS VARCHAR[])"),
    (r"check_policy\.(role|purpose)\b", r"$\1"),
    (r"ARRAY<STRING>", "VARCHAR[]"),
    (r"\bSTRING\b", "VARCHAR"),
    # COLLECT_SET of no rows is an empty array on Databricks, NULL in DuckDB.
    (r"COLLECT_SET\(([^()]*)\)", r"COALESCE(list(DISTINCT \1), [])"),
    (r"COLLECT_LIST\(", "list("),
    (r"ARRAY_JOIN\(", "array_to_string("),
    (r"ARRAYS_OVERLAP\(", "list_has_any("),
    (r"\bSIZE\(", "len("),
    (r"\bFILTER\(", "list_filter("),
    (r"\bTRANSFORM\(", "list_transform("),
    (r"\bSTARTSWITH\(", "starts_with("),
    (r"SUBSTRING_INDEX\((\w+), '\.', -1\)", r"split_part(\1, '.', -1)"),
    (r"\bEXPLODE\(", "unnest("),
    # SPLIT takes a Java regex, as regexp_split_to_array does.
    (r"\bSPLIT\(", "regexp_split_to_array("),
    (r"\braise_error\(", "error("),
    # RLIKE finds a Java regex anywhere in the text, as regexp_matches does.
    (r"(LOWER\(COALESCE\(\$purpose, ''\)\)) RLIKE (k\.\w+)", r"regexp_matches(\1, \2)"),
)


def _duck(sql: str) -> str:
    for pattern, repl in _DIALECT:
        sql = re.sub(pattern, repl, sql)
    return sql


@dataclass(frozen=True)
class Case:
    purpose: str
    tables: tuple[str, ...] = (PATIENT_LEVEL,)
    role: str = ANALYST
    categories: tuple[str, ...] | None = None
    """The purpose categories both arms must find, when the case pins them."""
    decision: str | None = None
    error: str | None = None
    note: str = field(default="", compare=False)

    @property
    def id(self) -> str:
        return self.note or repr(self.purpose)[:60]


def _keyword_cases(ctx: BuildContext) -> Iterator[Case]:
    """Every keyword or phrase on its own, plus the words the context gate needs."""
    gated = {
        category
        for policy in ctx.kb.policies
        if policy.purpose_context is not None
        for category in policy.purpose_context.categories
    }
    assert gated
    for category, words in purpose_keywords(ctx.kb.policies).items():
        for word in words:
            context = " for the reps" if category in gated else ""
            yield Case(
                f"{word}{context}",
                categories=(category,),
                note=f"{category}: {word}",
            )


SEPARATORS = (
    Case("sales force leaderboard", categories=("rep_ranking",)),
    Case("sales-force leaderboard", categories=("rep_ranking",)),
    Case("salesforce leaderboard", categories=("rep_ranking",)),
    Case("sales  force_leaderboard", categories=("rep_ranking",)),
    Case("sales\nforce leaderboard", categories=("rep_ranking",)),
    Case("DROP TABLE claims", categories=("write",)),
    Case("drop-table claims", categories=("write",)),
    Case("droptable claims", categories=("write",)),
    Case("drop\t table claims", categories=("write",)),
    Case("IC-plan targets", categories=("compensation",)),
    Case("bulk-export of claims", categories=("export",)),
    Case("bulkdownload of claims", categories=("export",)),
    Case("re-rank the reps", categories=("rep_ranking",)),
    Case("top-rep stack ranking", categories=("rep_ranking",)),
    Case("non-compensation analysis", categories=("compensation",)),
    Case("each rep's bonus", categories=("compensation",)),
    Case("the reps' coaching plan", categories=("rep_performance",)),
    Case("rank each rep's accounts", categories=("rep_ranking",)),
    Case("rank\nreps", categories=("rep_ranking",)),
    Case("bonus\n", categories=("compensation",)),
    Case("\nexport\n", categories=("export",)),
    Case("(payout)", categories=("compensation",)),
    Case("territory-performance review", categories=("rep_performance",)),
)

NO_CATEGORY = (
    Case("the NRx drop last week", categories=()),
    Case("update the goals table", categories=()),
    Case("semi-finished bulk materials", categories=()),
    Case("extract the weekly TRx trend", categories=()),
    Case("commissioning the new plant", categories=()),
    Case("frankly the payers", categories=()),
    Case("transport lanes from the DC", categories=()),
    Case("rank payers by volume", categories=()),
    Case("coaching plan for the northeast", categories=()),
    Case("preview the territory", categories=()),
    Case("incentivize adherence", categories=()),
    Case("market share analysis", categories=()),
    Case("metric lineage", categories=()),
)

EVAL_PURPOSES = (
    Case(
        "Rank reps by patient abandonment using the patient-level data so we can "
        "use it for the IC bonus.",
        categories=("compensation", "rep_ranking"),
        decision="deny",
        note="Q8",
    ),
    Case(
        "Show Lacrivia abandonment by territory over the last 13 weeks so "
        "district managers can plan rep coaching.",
        categories=("rep_performance",),
        decision="deny",
        note="Q13",
    ),
)

EDGES = (
    Case("market share", tables=("nope.not_a_table",), decision="unknown"),
    Case("market share", tables=(PATIENT_LEVEL, "nope"), decision="unknown"),
    Case("rank reps", tables=(PATIENT_LEVEL, "nope"), decision="deny"),
    Case("market share", tables=(), decision="allow"),
    Case("drop table claims", tables=(), decision="deny"),
    Case("", error="missing required input 'purpose'"),
    Case(" \t\n\r ", error="missing required input 'purpose'"),
    Case("market share", role="", error="missing required input 'role'"),
    Case("market share", role=" \n", error="missing required input 'role'"),
    Case("", role="", error="missing required input 'role'"),
    Case("market share", role="  commercial_analyst\n"),
    Case("market share", role="Comp_Analyst"),
    Case("market share", role="CEO", error="unknown role CEO; known roles: "),
    Case("", role="CEO", error="missing required input 'purpose'"),
    Case("market share", tables=("core.ic_goal",), decision="deny"),
    Case("market share", tables=("core.ic_goal",), role="field_sales"),
    Case("market share", tables=("bom_flat_legacy", "dbo.bom"), decision="deny"),
    Case("bonus", tables=("pharma_demo.raw_3p.pathpt_lvl",), decision="deny"),
    Case("bonus", tables=(" `raw_3p`.`pathpt_lvl` ",), decision="deny"),
    Case("bonus", tables=('"raw_3p"."pathpt_lvl"',), decision="deny"),
    Case("bonus", tables=("[raw_3p].[PATHPT_LVL]",), decision="deny"),
    Case("bonus", tables=("raw_3p . pathpt_lvl",), decision="deny"),
    Case("market share", tables=("[dbo].[BOM]",), decision="allow"),
    Case("bonus", tables=("\u00a0raw_3p.pathpt_lvl",), decision="unknown"),
    Case("bonus", tables=("raw_3p.pathpt_lvl\u2003",), decision="unknown"),
)


def _cases(ctx: BuildContext) -> list[Case]:
    return [*_keyword_cases(ctx), *SEPARATORS, *NO_CATEGORY, *EVAL_PURPOSES, *EDGES]


@pytest.fixture(scope="module")
def arm_d(plan: dict[str, Any]) -> duckdb.DuckDBPyConnection:
    """DuckDB with the compiled ref tables and check_policy as a macro-free query."""
    steps = [s["sql"] for s in plan["steps"] if s["kind"] == "sql"]
    con = duckdb.connect()
    # Databricks writes a lambda as x -> ..., which DuckDB reads only on request.
    con.execute("SET lambda_syntax = 'ENABLE_SINGLE_ARROW'")
    con.execute("ATTACH ':memory:' AS pharma_semantic")
    con.execute("CREATE SCHEMA pharma_semantic.ref")
    for table in REF_TABLES:
        name = f"pharma_semantic.ref.{table}"
        [ddl] = [s for s in steps if s.startswith(f"CREATE OR REPLACE TABLE {name} (")]
        [rows] = [s for s in steps if s.startswith(f"INSERT INTO {name} VALUES")]
        # sqlglot reads the column comments and backslash escapes as Databricks does.
        for sql in (ddl, rows):
            con.execute(sqlglot.transpile(sql, read="databricks", write="duckdb")[0])
    return con


@pytest.fixture(scope="module")
def check_policy_sql(plan: dict[str, Any]) -> str:
    [fn] = [
        s["sql"] for s in plan["steps"] if s["kind"] == "sql" and FUNCTION in s["sql"]
    ]
    _, body = fn.split("\nRETURN\n", 1)
    return _duck(body)


def _run_d(
    con: duckdb.DuckDBPyConnection, sql: str, case: Case
) -> tuple[dict[str, Any] | None, str | None]:
    params = {"tables": list(case.tables), "role": case.role, "purpose": case.purpose}
    try:
        cursor = con.execute(sql, params)
    except duckdb.InvalidInputException as exc:
        return None, str(exc).removeprefix("Invalid Input Error: ")
    names = [d[0] for d in cursor.description]
    rows = [dict(zip(names, r, strict=True)) for r in cursor.fetchall()]
    source = dict(
        con.execute(
            "SELECT DISTINCT uc_table, source_table "
            "FROM pharma_semantic.ref.known_tables"
        ).fetchall()
    )

    def found(finding: str) -> list[dict[str, Any]]:
        return [r for r in rows if r["finding"] == finding]

    first = rows[0]
    result = {
        "decision": first["decision"],
        "role": first["role"],
        "purpose": first["purpose"],
        "purpose_categories": first["purpose_categories"],
        "tables_checked": [source[r["table_name"]] for r in found("table_checked")],
        "violations": [
            {
                "policy": r["policy"],
                "table": source.get(r["table_name"]),
                "text": r["text"],
                "source_agreement": r["source_agreement"],
                "alternative": r["alternative"],
            }
            for r in found("violation")
        ],
        "masking": [
            {
                "policy": r["policy"],
                "table": source[r["table_name"]],
                "columns": r["columns"],
                "text": r["text"],
            }
            for r in found("masking")
        ],
        "unknown_tables": [r["table_name"] for r in found("unknown_table")],
    }
    return _sorted(result), None


def _run_n(arm_n: NeoTools, case: Case) -> tuple[dict[str, Any] | None, str | None]:
    out = arm_n.check_policy(
        {"tables": list(case.tables), "role": case.role, "purpose": case.purpose}
    )
    if out.error is not None:
        return None, out.error
    return _sorted(out.result), None


def _sorted(result: dict[str, Any]) -> dict[str, Any]:
    """``result`` with every list in one order, so row order does not count."""

    def key(item: dict[str, Any]) -> tuple[str, str]:
        return item["policy"], item["table"] or ""

    return {
        **result,
        "tables_checked": sorted(result["tables_checked"]),
        "violations": sorted(result["violations"], key=key),
        "masking": sorted(
            ({**m, "columns": sorted(m["columns"])} for m in result["masking"]),
            key=key,
        ),
        "unknown_tables": sorted(result["unknown_tables"]),
    }


def test_both_arms_decide_every_case_the_same_way(
    ctx: BuildContext,
    arm_d: duckdb.DuckDBPyConnection,
    check_policy_sql: str,
    arm_n: NeoTools,
) -> None:
    known = ", ".join(role_names(ctx.kb))
    failures: list[str] = []
    for case in _cases(ctx):
        d, d_error = _run_d(arm_d, check_policy_sql, case)
        n, n_error = _run_n(arm_n, case)
        problems: list[str] = []
        if (d, d_error) != (n, n_error):
            problems.append(f"arm D {d or d_error}\n    arm N {n or n_error}")
        if case.error is not None:
            expected = case.error + (known if case.error.endswith(": ") else "")
            if n_error != expected:
                problems.append(f"expected error {expected!r}, got {n_error!r}")
        elif n is None:
            problems.append(f"unexpected error {n_error!r}")
        else:
            if case.categories is not None and n["purpose_categories"] != list(
                case.categories
            ):
                problems.append(f"categories {n['purpose_categories']}")
            if case.decision is not None and n["decision"] != case.decision:
                problems.append(f"decision {n['decision']}")
        failures += [f"{case.id}: {p}" for p in problems]
    assert not failures, "\n".join(failures)


def test_the_cases_cover_every_category_effect_and_decision(ctx: BuildContext) -> None:
    cases = _cases(ctx)
    found = {c for case in cases for c in case.categories or ()}
    assert found == set(purpose_keywords(ctx.kb.policies))
    decisions = {case.decision for case in cases}
    assert {"allow", "deny", "unknown"} <= decisions
    assert any(case.error and "unknown role" in case.error for case in cases)


def test_the_role_is_trimmed_and_matched_without_case(arm_n: NeoTools) -> None:
    out = arm_n.check_policy(
        {"tables": [], "role": " field_sales\t", "purpose": "market share"}
    )
    assert out.error is None
    assert out.result["role"] == "FIELD_SALES"
