"""The shipped exceptions are exactly the rows Ryan's answers accept.

Acceptance rules for ACCEPTED_GRANTS and ACCEPTED_ENDPOINTS:

- Q10 (a): every PUBLIC row in exception-rows-q10.md except the 16 role
  rows, keyed "Q10 (a)", row for row with the doc and with the Stage A
  fixture. No role, database role or application role row is shipped.
- With the shipped list, all 262 recorded PUBLIC rows still stop the run,
  and the error names exactly the 16 role rows. Without the role rows the
  recorded grants pass, and each is returned for the run record.
- Q12 (a): the 11 account users rows in exception-rows-azure.md section Q12,
  keyed "Q12 (a)": the 7 default-catalog rows and the 4 read-only rows. The
  unread catalogs and EXECUTE on system.ai are never rows.
- No other answer key is shipped.
- Q13 (a1): one "exact" rule keyed "Q13 (a1)" with exactly the 25 names in
  section Q13. CAN_QUERY on each passes. CAN_MANAGE never passes. A new
  databricks-* endpoint stops the run, even one the operator lists with no id.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharma_eval.warehouse.demo import (
    ACCEPTED_ENDPOINTS,
    ACCEPTED_GRANTS,
    AcceptedEndpoint,
    AcceptedEndpointRow,
    EndpointPermissionRow,
    EndpointScopeError,
    GrantRow,
    GrantScopeError,
    ReaderScope,
    check_endpoint_permissions,
    check_reader_grants,
)
from pharma_eval.warehouse.principals import SnowflakeEndpoint
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_settings.resources import DEFAULT_NAMES

ROOT = Path(__file__).resolve().parents[4]
DOCS = ROOT / "replacement-project" / "next-assignements"


def find_doc(name: str) -> Path:
    """The one file called name under DOCS, so moving it needs no test edit."""
    matches = sorted(DOCS.rglob(name))
    if len(matches) != 1:
        raise AssertionError(f"expected one {name} under {DOCS}, found {matches}")
    return matches[0]


Q10_DOC = find_doc("exception-rows-q10.md")
AZURE_DOC = find_doc("exception-rows-azure.md")
FIXTURE = Path(__file__).parent / "fixtures" / "snowflake_public_grants.json"
ROLE_TYPES = frozenset({"ROLE", "DATABASE_ROLE", "APPLICATION_ROLE"})

ENDPOINT = SnowflakeEndpoint("HIYSSHM-EXAMPLE", "PHARMA_BENCH_WH", "PHARMA_BENCH")
SNOWFLAKE = ReaderScope.snowflake(
    ENDPOINT, SnowflakeNames(DEFAULT_NAMES, "PHARMA_BENCH")
)
DATABRICKS = ReaderScope.databricks("pharma_demo")

Row = tuple[str, str, str, str]


def shipped(answer: str) -> list[Row]:
    return [
        (a.grantee, a.privilege, a.on_type, a.on_name)
        for a in ACCEPTED_GRANTS
        if a.answer == answer
    ]


def section(text: str, heading: str, end: str | None) -> str:
    start = text.index(heading)
    stop = text.index(end, start) if end else len(text)
    return text[start:stop]


def q10_doc_rows() -> list[Row]:
    """Every PUBLIC table row in exception-rows-q10.md, in doc order."""
    rows: list[Row] = []
    for line in Q10_DOC.read_text().splitlines():
        if not line.startswith("| PUBLIC |"):
            continue
        cells = [c.strip().strip("`") for c in line.strip("|").split("|")]
        grantee, privilege, on_type, on_name, _path = cells
        rows.append((grantee, privilege, on_type, on_name))
    return rows


def azure_text_rows(heading: str, end: str | None) -> list[list[str]]:
    """The pipe rows inside the text blocks of one exception-rows-azure section."""
    rows: list[list[str]] = []
    inside = False
    for line in section(AZURE_DOC.read_text(), heading, end).splitlines():
        if line.startswith("```"):
            inside = not inside
            continue
        if inside and " | " in line:
            rows.append([c.strip() for c in line.split("|")])
    return rows


def q12_doc_rows() -> list[Row]:
    return [
        (principal, privilege, on_type, name)
        for privilege, on_type, name, principal, _via in azure_text_rows(
            "## Q12.", "## Q13."
        )
        if privilege != "unread"
    ]


def q13_doc_names() -> list[str]:
    return [
        cells[2]
        for cells in azure_text_rows("## Q13.", None)
        if cells[0] == "permission_level: unread"
    ]


def fixture_rows() -> list[GrantRow]:
    data = json.loads(FIXTURE.read_text())
    return [GrantRow.model_validate(r) for r in data["rows"]]


def grant(row: Row) -> GrantRow:
    grantee, privilege, on_type, on_name = row
    return GrantRow(
        grantee=grantee, privilege=privilege, on_type=on_type, on_name=on_name
    )


def refused_text(row: GrantRow) -> str:
    return f"{row.grantee} holds {row.privilege} on {row.on_type} {row.on_name}"


# Q10 (a): the Snowflake PUBLIC rows.


def test_q10_rows_are_the_non_role_rows_of_the_doc_row_for_row() -> None:
    doc = q10_doc_rows()
    assert len(doc) == 262
    expected = [r for r in doc if r[2] not in ROLE_TYPES]
    assert len(expected) == 246
    assert sorted(shipped("Q10 (a)")) == sorted(expected)
    assert len(set(shipped("Q10 (a)"))) == 246


def test_q10_rows_are_the_non_role_rows_of_the_stage_a_fixture() -> None:
    expected = {
        (r.grantee, r.privilege, r.on_type, r.on_name)
        for r in fixture_rows()
        if r.on_type not in ROLE_TYPES
    }
    assert set(shipped("Q10 (a)")) == expected


def test_no_role_row_is_shipped() -> None:
    assert not [a for a in ACCEPTED_GRANTS if a.on_type in ROLE_TYPES]


def test_the_recorded_public_rows_still_stop_on_exactly_the_role_rows() -> None:
    rows = fixture_rows()
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(SNOWFLAKE, rows)
    message = str(raised.value)
    roles = [r for r in rows if r.on_type in ROLE_TYPES]
    assert len(roles) == 16
    assert all(refused_text(r) in message for r in roles)
    assert message.count(" holds ") == 16


def test_the_recorded_non_role_rows_pass_and_are_recorded() -> None:
    rows = [r for r in fixture_rows() if r.on_type not in ROLE_TYPES]
    matched = check_reader_grants(SNOWFLAKE, rows)
    assert len(matched) == 246
    assert {m.answer for m in matched} == {"Q10 (a)"}
    assert [(m.privilege, m.on_type, m.on_name) for m in matched] == [
        (r.privilege, r.on_type, r.on_name) for r in rows
    ]


# Q12 (a): the Databricks account users rows.


def test_q12_rows_are_the_eleven_doc_rows() -> None:
    doc = q12_doc_rows()
    assert len(doc) == 11
    assert {r[0] for r in doc} == {"account users"}
    assert shipped("Q12 (a)") == doc


def test_the_q12_rows_pass_and_are_recorded() -> None:
    rows = [grant(r) for r in q12_doc_rows()]
    matched = check_reader_grants(DATABRICKS, rows)
    assert len(matched) == 11
    assert {m.answer for m in matched} == {"Q12 (a)"}


@pytest.mark.parametrize(
    "row",
    [
        ("account users", "USE_CATALOG", "CATALOG", "samples"),
        ("account users", "USE_CATALOG", "CATALOG", "system"),
        ("account users", "USE_CATALOG", "CATALOG", "boeing_test"),
        ("account users", "USE_CATALOG", "CATALOG", "wc_2026"),
        ("account users", "EXECUTE", "SCHEMA", "system.ai"),
        ("account users", "CREATE_TABLE", "SCHEMA", "supplychain.information_schema"),
    ],
)
def test_rows_outside_the_q12_answer_still_stop_the_run(row: Row) -> None:
    with pytest.raises(GrantScopeError) as raised:
        check_reader_grants(DATABRICKS, [grant(row)])
    assert refused_text(grant(row)) in str(raised.value)


def test_only_the_q10_and_q12_answers_are_shipped() -> None:
    assert {a.answer for a in ACCEPTED_GRANTS} == {"Q10 (a)", "Q12 (a)"}
    assert len(ACCEPTED_GRANTS) == 246 + 11


# Q13 (a1): the 25 pay-per-token endpoints.


def test_q13_is_one_exact_rule_on_the_25_doc_names() -> None:
    names = q13_doc_names()
    assert len(names) == 25
    assert (
        AcceptedEndpoint("Q13 (a1)", "exact", frozenset(names)),
    ) == ACCEPTED_ENDPOINTS


def test_can_query_on_each_of_the_25_passes_and_is_recorded() -> None:
    rows = [
        EndpointPermissionRow(endpoint=n, level="CAN_QUERY", system_endpoint=True)
        for n in q13_doc_names()
    ]
    assert check_endpoint_permissions(rows) == [
        AcceptedEndpointRow(endpoint=r.endpoint, level="CAN_QUERY", answer="Q13 (a1)")
        for r in rows
    ]


def test_can_manage_on_an_accepted_name_stops_the_run() -> None:
    row = EndpointPermissionRow(
        endpoint="databricks-claude-opus-5-5", level="CAN_MANAGE", system_endpoint=True
    )
    with pytest.raises(EndpointScopeError, match="CAN_MANAGE"):
        check_endpoint_permissions([row])


def test_a_new_system_endpoint_stops_the_run() -> None:
    row = EndpointPermissionRow(
        endpoint="databricks-claude-opus-6", level="CAN_QUERY", system_endpoint=True
    )
    with pytest.raises(EndpointScopeError, match="databricks-claude-opus-6"):
        check_endpoint_permissions([row])
