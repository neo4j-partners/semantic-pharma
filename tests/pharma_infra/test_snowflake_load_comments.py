"""The table comments in snowflake_load.sql match contracts/tables.json.

``pharma-sf catalog`` refuses a live table that lacks a comment the contract has
[snowflake.md step 6.2], so the load script must set every one.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOAD_SQL = REPO / "infra" / "snowflake" / "snowflake_load.sql"
CONTRACT = REPO / "contracts" / "tables.json"

_TABLE = re.compile(
    r'CREATE OR REPLACE TABLE "\w+"\."(\w+)"\."(\w+)" \(\n.*?\n\)'
    r"(?:\nCOPY GRANTS)?"
    r"(?:\nCOMMENT = '((?:[^']|'')*)')?;",
    re.DOTALL,
)


# The script loads these into GOVERNANCE, and a secure view takes the old name.
BEHIND_VIEWS = {
    "GOVERNANCE.PATHPT_LVL": "RAW_3P.PATHPT_LVL",
    "GOVERNANCE.IC_GOAL": "CORE.IC_GOAL",
}


def script_comments() -> dict[str, str | None]:
    """Each table the script creates, under the name arms read it by, with its
    comment or None."""
    return {
        BEHIND_VIEWS.get(f"{schema}.{table}", f"{schema}.{table}"): (
            comment.replace("''", "'") if comment else None
        )
        for schema, table, comment in _TABLE.findall(LOAD_SQL.read_text("utf-8"))
    }


def contract_comments() -> dict[str, str | None]:
    """The commercial tables. The supply tables load from another script and the
    contract gives them no comment."""
    tables = json.loads(CONTRACT.read_text("utf-8"))["tables"]
    assert not [t for t in tables if t["platform"] == "fabric" and t["comment"]]
    return {
        ".".join(t["fq_name"].split(".")[1:]).upper(): t["comment"]
        for t in tables
        if t["platform"] == "databricks"
    }


def test_the_load_script_sets_each_table_comment_of_the_contract() -> None:
    assert script_comments() == contract_comments()


def test_the_governed_tables_load_behind_their_views() -> None:
    script = LOAD_SQL.read_text("utf-8")
    created = {f"{schema}.{table}" for schema, table, _ in _TABLE.findall(script)}
    assert set(BEHIND_VIEWS) <= created
    assert not set(BEHIND_VIEWS.values()) & created
    schema = 'CREATE SCHEMA IF NOT EXISTS "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE";'
    assert script.index(schema) < script.index('."GOVERNANCE"."IC_GOAL"')
    # A reload keeps the grant the view's owner reads the table with.
    assert script.count("\n)\nCOPY GRANTS") == len(BEHIND_VIEWS)
