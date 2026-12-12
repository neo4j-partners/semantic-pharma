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
    r"(?:\nCOMMENT = '((?:[^']|'')*)')?;",
    re.DOTALL,
)


def script_comments() -> dict[str, str | None]:
    """Each table the script creates, with its comment or None."""
    return {
        f"{schema}.{table}": comment.replace("''", "'") if comment else None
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
