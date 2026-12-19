"""The run record carries every named exception the checks matched.

SLICE.4 acceptance rules for the scope record:

- Each grant and endpoint row a named exception passed is in the record,
  with the answer that approved it. With none, the record says "none".
- On Databricks the record says what the server-side checks leave out:
  system.ai EXECUTE is unreadable, so AI Functions on system models are
  covered client-side only.
- On Snowflake there is no endpoint check, so endpoints read "not
  applicable". Passing endpoint rows on Snowflake, or none on Databricks, is
  a programming error.
"""

from __future__ import annotations

import json

import pytest

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    SYSTEM_AI_NOT_CHECKED,
    AcceptedEndpointRow,
    AcceptedGrantRow,
    ReaderScopeRecord,
    reader_scope_record,
)
from pharma_semantic.shared.tool_contract import Platform

GRANT = AcceptedGrantRow(
    grantee="account users",
    privilege="USE_CATALOG",
    on_type="CATALOG",
    on_name="partner_demo_workspace_v2",
    answer="Q12 (a)",
)
ENDPOINT = AcceptedEndpointRow(
    endpoint="databricks-claude-opus-5-5", level="CAN_QUERY", answer="Q13 (a2)"
)


def dumped(record: ReaderScopeRecord) -> dict[str, object]:
    data: dict[str, object] = json.loads(record.model_dump_json())
    return data


def test_matched_rows_appear_in_the_written_record() -> None:
    record = reader_scope_record(Platform.DATABRICKS, [GRANT], [ENDPOINT])
    assert dumped(record) == {
        "accepted_grants": [
            {
                "grantee": "account users",
                "privilege": "USE_CATALOG",
                "on_type": "CATALOG",
                "on_name": "partner_demo_workspace_v2",
                "answer": "Q12 (a)",
                "inherited_from": None,
            }
        ],
        "accepted_endpoints": [
            {
                "endpoint": "databricks-claude-opus-5-5",
                "level": "CAN_QUERY",
                "answer": "Q13 (a2)",
            }
        ],
        "not_checked": [SYSTEM_AI_NOT_CHECKED],
    }


def test_no_matched_rows_reads_none() -> None:
    record = reader_scope_record(Platform.DATABRICKS, [], [])
    assert dumped(record)["accepted_grants"] == "none"
    assert dumped(record)["accepted_endpoints"] == "none"


def test_the_databricks_record_names_the_unchecked_ai_functions() -> None:
    assert SYSTEM_AI_NOT_CHECKED == (
        "system.ai AI Functions: not checked server-side. system.ai EXECUTE is "
        "unreadable; AI Functions on system models are covered client-side only"
    )


def test_a_snowflake_record_has_no_endpoint_check() -> None:
    record = reader_scope_record(Platform.SNOWFLAKE, [GRANT], None)
    assert dumped(record)["accepted_endpoints"] == "not applicable"
    assert dumped(record)["not_checked"] == []
    assert dumped(record)["accepted_grants"] == [GRANT.model_dump()]


def test_endpoint_rows_must_match_the_platform() -> None:
    with pytest.raises(ConfigError, match="endpoint"):
        reader_scope_record(Platform.SNOWFLAKE, [], [])
    with pytest.raises(ConfigError, match="endpoint"):
        reader_scope_record(Platform.DATABRICKS, [], None)
