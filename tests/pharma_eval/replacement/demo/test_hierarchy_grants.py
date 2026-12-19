"""Q10 (c): the Snowflake hierarchy read, its links and its check, offline.

Acceptance rules, from rvq's R1-R6 and arq's rulings:

- R1 (a): the PUBLIC-held rows include every row of the Stage A PUBLIC
  fixture, the placeholder applied. A missing row stops, and the error names
  the count, not the rows. Extra rows go through the normal check.
- R1 (b): the rows the reader role holds directly are exactly step b's ten.
- R2: only USAGE on ROLE, DATABASE_ROLE or APPLICATION_ROLE is a membership
  edge. Any other privilege on a role is a normal row and never passes.
- R3: any other granted_on containing ROLE stops, the spaced form included.
- R5: the recorded rows keep only the six modeled columns.
- R6: neither account value appears in an error, a ValidationError's echo
  included, in the record or in the recorded rows.
- rvq A: the record half (parse, placeholder, leak scan) runs apart from the
  check half (types, completeness, links), so the rows can be written before
  a check stops. Only the check half builds a HierarchyGrants.
- rvq B: any field naming either account value, in any case, stops the
  record half without quoting it.
- Linking: every holder is reached from the reader or PUBLIC. A cycle ends.
- ACCEPTED_ROLES ships empty, so each of the 16 role rows still stops.
"""

from __future__ import annotations

import json
import traceback
from pathlib import Path

import pytest

from pharma_eval.warehouse import accepted_rows
from pharma_eval.warehouse.demo import (
    ACCEPTED_GRANTS,
    ACCEPTED_ROLES,
    ACCOUNT_PLACEHOLDER,
    HIERARCHY_COLUMNS,
    HIERARCHY_ROW_LIMIT,
    OTHER_ACCOUNT_PART,
    PUBLIC_BASELINE,
    AcceptedGrant,
    AcceptedRole,
    GrantScopeError,
    HierarchyGrants,
    HierarchyRecording,
    ReaderScope,
    SessionAccount,
    check_hierarchy_grants,
    check_reader_grants,
    link_hierarchy_grants,
    parse_hierarchy_grants,
    record_hierarchy_grants,
)
from pharma_eval.warehouse.principals import SnowflakeEndpoint
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_settings.resources import DEFAULT_NAMES

FIXTURE = Path(__file__).parent / "fixtures" / "snowflake_public_grants.json"
READER = "PHARMA_Q1_MARKET_ACCESS"
LOCATOR = "XY12345"
ACCOUNT_NAME = "PHARMA_TEST_ACCOUNT"
OTHER = "ZZ99999"
ACCOUNT = SessionAccount(locator=LOCATOR, name=ACCOUNT_NAME)
SCOPE = ReaderScope.snowflake(
    SnowflakeEndpoint(ACCOUNT_PLACEHOLDER, "PHARMA_BENCH_WH", "PHARMA_BENCH"),
    SnowflakeNames(DEFAULT_NAMES, "PHARMA_BENCH"),
)
CORTEX = "SNOWFLAKE.CORTEX_USER"
CORTEX_ROW = ("USAGE", "FUNCTION", "SNOWFLAKE.CORTEX.COMPLETE")
PUBLIC_PATH = f"{READER} -> PUBLIC"

Raw = dict[str, object]


def _raw(  # noqa: PLR0913
    holder: str,
    privilege: str,
    on_type: str,
    on_name: str,
    *,
    granted_to: str = "ROLE",
    grant_option: str = "false",
) -> Raw:
    """One SHOW GRANTS row as Session.rows returns it, with all eight columns."""
    return {
        "created_on": "2026-12-19 02:16:58.123 -0800",
        "privilege": privilege,
        "granted_on": on_type,
        "name": on_name,
        "granted_to": granted_to,
        "grantee_name": holder,
        "grant_option": grant_option,
        "granted_by": "ACCOUNTADMIN",
    }


def _public_rows(account_value: str = LOCATOR) -> list[Raw]:
    """The 262 Stage A PUBLIC rows, the ACCOUNT rows naming the session account."""
    rows = json.loads(FIXTURE.read_text())["rows"]
    return [
        _raw(
            r["grantee"],
            r["privilege"],
            r["on_type"],
            account_value if r["on_type"] == "ACCOUNT" else r["on_name"],
        )
        for r in rows
    ]


def _reader_rows() -> list[Raw]:
    return [_raw(READER, *key) for key in sorted(SCOPE.allowed)]


def _read(account_value: str = LOCATOR) -> list[Raw]:
    return [*_reader_rows(), *_public_rows(account_value)]


def _parse(rows: list[Raw]) -> HierarchyGrants:
    return parse_hierarchy_grants(rows, account=ACCOUNT, scope=SCOPE, reader=READER)


def _stop(rows: list[Raw]) -> str:
    with pytest.raises(GrantScopeError) as caught:
        _parse(rows)
    return _all_text(caught.value)


def _all_text(error: BaseException) -> str:
    return "".join(traceback.format_exception(error))


def _role_rows() -> list[tuple[str, str, str]]:
    return list(accepted_rows.Q10_PUBLIC_ROLE_ROWS)


def _accept_all_roles() -> tuple[AcceptedRole, ...]:
    return tuple(
        AcceptedRole("Q10 (c)", "PUBLIC", on_type, on_name)
        for _, on_type, on_name in _role_rows()
    )


def _no_account_values(text: str) -> None:
    assert LOCATOR not in text
    assert ACCOUNT_NAME not in text
    assert "snowflakecomputing" not in text


# --- the baseline ----------------------------------------------------------


def test_the_public_baseline_is_the_stage_a_fixture_row_for_row() -> None:
    fixture = {
        (r["privilege"], r["on_type"], r["on_name"])
        for r in json.loads(FIXTURE.read_text())["rows"]
    }

    assert len(PUBLIC_BASELINE) == 262
    assert frozenset(fixture) == PUBLIC_BASELINE
    assert len(accepted_rows.Q10_PUBLIC_ROLE_ROWS) == 16


def test_accepted_roles_ships_empty() -> None:
    assert ACCEPTED_ROLES == ()


# --- parsing ---------------------------------------------------------------


def test_the_read_parses_and_records_only_the_six_columns() -> None:
    read = _parse(_read())

    assert len(read.rows) == 272
    assert all(set(row.model_dump()) == set(HIERARCHY_COLUMNS) for row in read.recorded)
    assert HIERARCHY_COLUMNS == (
        "privilege",
        "granted_on",
        "name",
        "granted_to",
        "grantee_name",
        "grant_option",
    )
    assert {row.grant_option for row in read.recorded} == {False}


def test_a_row_missing_grantee_name_stops() -> None:
    rows = _read()
    del rows[3]["grantee_name"]

    text = _stop(rows)

    assert "grantee_name" in text
    assert "missing" in text


def test_a_bad_row_never_echoes_its_input_even_through_validation() -> None:
    rows = _read()
    account_rows = [r for r in rows if r["granted_on"] == "ACCOUNT"]
    account_rows[0]["grant_option"] = f"maybe {LOCATOR}"
    account_rows[1]["privilege"] = None

    with pytest.raises(GrantScopeError) as caught:
        _parse(rows)

    text = _all_text(caught.value)
    _no_account_values(text)
    assert "grant_option" in text and "privilege" in text
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_more_than_the_row_limit_stops_before_any_parse() -> None:
    rows = _read()
    filler = [
        _raw("PUBLIC", "SELECT", "TABLE", f"X.Y.T{i}")
        for i in range(HIERARCHY_ROW_LIMIT + 1 - len(rows))
    ]

    text = _stop([*rows, *filler])

    assert f"{HIERARCHY_ROW_LIMIT + 1} rows" in text
    assert HIERARCHY_ROW_LIMIT == 5_000


# --- the account placeholder -------------------------------------------------


@pytest.mark.parametrize("value", [LOCATOR, ACCOUNT_NAME])
def test_the_session_account_becomes_the_placeholder_and_matches_q10_a(
    value: str,
) -> None:
    read = _parse(_read(value))

    account = [r for r in read.rows if r.on_type == "ACCOUNT"]
    assert len(account) == 10
    assert {r.on_name for r in account} == {ACCOUNT_PLACEHOLDER}
    q10_a = [a for a in ACCEPTED_GRANTS if a.answer == "Q10 (a)"]
    assert all(any(a.matches(r) for a in q10_a) for r in account)
    _no_account_values(repr(read))
    _no_account_values(json.dumps([r.model_dump() for r in read.recorded]))
    _no_account_values(json.dumps([r.model_dump() for r in read.rows]))


def test_the_session_account_holder_never_shows_its_values() -> None:
    _no_account_values(repr(ACCOUNT))
    _no_account_values(str(ACCOUNT))


@pytest.mark.parametrize("value", ["", "  "])
def test_an_empty_account_value_is_refused(value: str) -> None:
    with pytest.raises(GrantScopeError):
        SessionAccount(locator=value, name=ACCOUNT_NAME)
    with pytest.raises(GrantScopeError):
        SessionAccount(locator=LOCATOR, name=value)


@pytest.mark.parametrize(
    ("value", "form"),
    [
        (OTHER, OTHER_ACCOUNT_PART),
        (f"MYORG.{ACCOUNT_NAME}", f"{OTHER_ACCOUNT_PART}.{ACCOUNT_PLACEHOLDER}"),
        (f"myorg.{LOCATOR.lower()}", f"{OTHER_ACCOUNT_PART}.{ACCOUNT_PLACEHOLDER}"),
    ],
)
def test_an_account_row_naming_another_form_is_recorded_by_shape_then_stops(
    value: str, form: str
) -> None:
    """Another account, or an org-qualified name, is fail-closed. The record
    keeps only its shape, so a name-form stop can be fixed offline."""
    rows = _read()
    next(r for r in rows if r["granted_on"] == "ACCOUNT")["name"] = value

    recording = record_hierarchy_grants(rows, account=ACCOUNT)
    with pytest.raises(GrantScopeError) as caught:
        link_hierarchy_grants(recording, scope=SCOPE, reader=READER)

    text = _all_text(caught.value)
    assert "another account" in text
    assert repr(form) in text
    assert form in {r.name for r in recording.rows}
    for hidden in (OTHER, "MYORG", "myorg", LOCATOR.lower()):
        assert hidden not in text
        assert hidden not in json.dumps([r.model_dump() for r in recording.rows])
    _no_account_values(text)


def test_the_session_account_matches_in_any_case() -> None:
    assert ACCOUNT.named_in(f"share_{LOCATOR.lower()}_x")
    assert ACCOUNT.named_in(ACCOUNT_NAME.title())
    assert not ACCOUNT.named_in("PHARMA_BENCH")
    read = _parse(_read(LOCATOR.lower()))
    assert {r.on_name for r in read.rows if r.on_type == "ACCOUNT"} == {
        ACCOUNT_PLACEHOLDER
    }


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("name", f"{LOCATOR}.SHARED_DB"),
        ("name", f"listing_{ACCOUNT_NAME.lower()}"),
        ("grantee_name", f"ROLE_{LOCATOR}"),
        ("granted_on", f"INTEGRATION {ACCOUNT_NAME}"),
        ("privilege", f"use {LOCATOR.lower()}"),
        ("granted_to", ACCOUNT_NAME),
    ],
)
def test_an_account_value_in_any_field_stops_the_record_without_quoting_it(
    column: str, value: str
) -> None:
    rows = [*_read(), _raw("PUBLIC", "USAGE", "DATABASE", "X")]
    rows[-1][column] = value

    with pytest.raises(GrantScopeError) as caught:
        record_hierarchy_grants(rows, account=ACCOUNT)

    text = _all_text(caught.value)
    assert f"row {len(rows) - 1} {column}" in text
    assert "session's account" in text
    _no_account_values(text)
    assert LOCATOR.lower() not in text
    assert ACCOUNT_NAME.lower() not in text


def test_record_then_link_is_the_parse() -> None:
    recording = record_hierarchy_grants(_read(), account=ACCOUNT)

    read = link_hierarchy_grants(recording, scope=SCOPE, reader=READER)

    assert read == _parse(_read())
    assert read.recorded == recording.rows
    assert len(recording.rows) == 272


def test_the_record_half_keeps_rows_the_check_half_stops_on() -> None:
    rows = [r for r in _read() if r["grantee_name"] != "PUBLIC"]

    recording = record_hierarchy_grants(rows, account=ACCOUNT)

    assert len(recording.rows) == 10
    with pytest.raises(GrantScopeError, match="262 Stage A PUBLIC rows"):
        link_hierarchy_grants(recording, scope=SCOPE, reader=READER)


def test_a_recording_cannot_be_built_by_hand() -> None:
    recording = record_hierarchy_grants(_read(), account=ACCOUNT)

    with pytest.raises(TypeError):
        HierarchyRecording(rows=recording.rows)  # type: ignore[call-arg]


# --- R1: a short read stops ----------------------------------------------------


@pytest.mark.parametrize(
    "on_type", ["TABLE", "ACCOUNT", "DATABASE_ROLE", "WAREHOUSE", "ROLE"]
)
def test_one_public_row_missing_stops_naming_the_count_only(on_type: str) -> None:
    rows = _read()
    gone = next(
        r for r in rows if r["grantee_name"] == "PUBLIC" and r["granted_on"] == on_type
    )
    rows.remove(gone)

    text = _stop(rows)

    assert "1 of the 262" in text
    assert str(gone["name"]) not in text
    _no_account_values(text)


def test_public_missing_entirely_stops() -> None:
    text = _stop(_reader_rows())

    assert "262 of the 262" in text


def test_one_step_b_grant_missing_stops() -> None:
    rows = _read()
    gone = next(r for r in rows if r["grantee_name"] == READER)
    rows.remove(gone)

    text = _stop(rows)

    assert READER in text
    assert str(gone["name"]) in text


def test_an_extra_grant_held_by_the_reader_stops() -> None:
    rows = [*_read(), _raw(READER, "SELECT", "TABLE", "PHARMA_BENCH.CORE.PRESCRIBER")]

    text = _stop(rows)

    assert "PHARMA_BENCH.CORE.PRESCRIBER" in text


def test_a_step_b_grant_listed_twice_stops() -> None:
    rows = _read()
    rows.append(dict(rows[0]))

    _stop(rows)


def test_an_extra_public_row_parses_and_then_fails_the_check() -> None:
    rows = [*_read(), _raw("PUBLIC", "SELECT", "TABLE", "OTHER_DB.S.T")]
    read = _parse(rows)

    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(SCOPE, read, accepted_roles=_accept_all_roles())

    assert "PUBLIC holds SELECT on TABLE OTHER_DB.S.T" in str(caught.value)


# --- R2 and R3: what is a membership edge ----------------------------------------


def test_ownership_of_a_role_is_not_an_edge() -> None:
    rows = [
        *_read(),
        _raw("PUBLIC", "OWNERSHIP", "ROLE", "OWNED_ROLE"),
        _raw("OWNED_ROLE", "USAGE", "WAREHOUSE", "OTHER_WH"),
    ]

    text = _stop(rows)

    assert "OWNED_ROLE" in text
    assert "not reached" in text


def test_ownership_of_a_role_never_passes_even_with_an_accepted_role() -> None:
    read = _parse([*_read(), _raw("PUBLIC", "OWNERSHIP", "ROLE", "OWNED_ROLE")])
    roles = (
        *_accept_all_roles(),
        AcceptedRole("Q10 (c)", "PUBLIC", "ROLE", "OWNED_ROLE"),
    )

    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(SCOPE, read, accepted_roles=roles)

    assert "PUBLIC holds OWNERSHIP on ROLE OWNED_ROLE" in str(caught.value)
    assert "OWNED_ROLE" not in read.reached


@pytest.mark.parametrize(
    "on_type",
    [
        "SERVICE ROLE",
        "SERVICE_ROLE",
        "INSTANCE_ROLE",
        "CLASS_ROLE",
        "FUTURE_ROLE",
        "database role",
    ],
)
def test_any_other_role_type_stops(on_type: str) -> None:
    rows = [*_read(), _raw("PUBLIC", "USAGE", on_type, "SNOWFLAKE.SOME_ROLE")]

    text = _stop(rows)

    assert repr(on_type) in text


@pytest.mark.parametrize(
    "granted_to", ["INSTANCE_ROLE", "SERVICE ROLE", "USER", "SHARE"]
)
def test_a_holder_of_another_type_stops(granted_to: str) -> None:
    rows = _read()
    rows[-1]["granted_to"] = granted_to

    text = _stop(rows)

    assert repr(granted_to) in text


# --- linking -------------------------------------------------------------------


def test_a_holder_no_edge_reaches_stops_naming_it() -> None:
    rows = [*_read(), _raw("STRAY_ROLE", "USAGE", "WAREHOUSE", "OTHER_WH")]

    text = _stop(rows)

    assert "STRAY_ROLE" in text
    assert "not reached" in text


def test_a_holder_written_without_its_database_stops() -> None:
    rows = [*_read(), _raw("CORTEX_USER", *CORTEX_ROW)]

    text = _stop(rows)

    assert "CORTEX_USER" in text


def test_each_reached_role_with_no_rows_is_held_no_grants_listed() -> None:
    read = _parse(_read())

    assert set(read.held_no_grants) == {name for _, _, name in _role_rows()}
    assert read.reached[READER] == READER
    assert read.reached["PUBLIC"] == PUBLIC_PATH


def test_a_cycle_through_public_ends_and_keeps_the_shortest_path() -> None:
    rows = [
        *_read(),
        _raw(CORTEX, "USAGE", "APPLICATION_ROLE", "SNOWFLAKE.PUBLIC"),
        _raw("SNOWFLAKE.PUBLIC", "USAGE", "ROLE", "PUBLIC"),
        _raw("SNOWFLAKE.PUBLIC", "USAGE", "DATABASE_ROLE", CORTEX),
        _raw(CORTEX, *CORTEX_ROW),
    ]

    read = _parse(rows)

    assert read.reached[CORTEX] == f"{PUBLIC_PATH} -> {CORTEX}"
    assert read.reached["SNOWFLAKE.PUBLIC"] == f"{PUBLIC_PATH} -> SNOWFLAKE.PUBLIC"
    cortex = next(r for r in read.rows if r.on_name == CORTEX_ROW[2])
    assert cortex.inherited_from == f"{PUBLIC_PATH} -> {CORTEX}"


def test_reader_rows_carry_no_path_and_public_rows_carry_theirs() -> None:
    read = _parse(_read())

    assert {r.inherited_from for r in read.rows if r.grantee == READER} == {None}
    assert {r.inherited_from for r in read.rows if r.grantee == "PUBLIC"} == {
        PUBLIC_PATH
    }


def test_a_hierarchy_read_cannot_be_built_by_hand() -> None:
    read = _parse(_read())

    with pytest.raises(TypeError):
        HierarchyGrants(  # type: ignore[call-arg]
            reader=read.reader,
            rows=read.rows,
            recorded=read.recorded,
            reached=read.reached,
            held_no_grants=read.held_no_grants,
        )


# --- the check -----------------------------------------------------------------


def test_with_accepted_roles_empty_each_of_the_16_role_rows_stops() -> None:
    read = _parse(_read())

    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(SCOPE, read)

    text = str(caught.value)
    for _, on_type, on_name in _role_rows():
        assert f"PUBLIC holds USAGE on {on_type} {on_name}" in text
    assert text.count(" holds ") == 16


def test_with_the_roles_accepted_the_q10_a_rows_pass_with_their_paths() -> None:
    read = _parse(_read())

    record = check_hierarchy_grants(SCOPE, read, accepted_roles=_accept_all_roles())

    assert len(record.accepted_grants) == 246
    assert {g.answer for g in record.accepted_grants} == {"Q10 (a)"}
    assert {g.inherited_from for g in record.accepted_grants} == {PUBLIC_PATH}
    assert len(record.accepted_roles) == 16
    assert {r.answer for r in record.accepted_roles} == {"Q10 (c)"}
    assert set(record.held_no_grants) == {name for _, _, name in _role_rows()}
    _no_account_values(record.model_dump_json())


def test_an_accepted_role_and_its_accepted_rows_pass_with_paths() -> None:
    read = _parse([*_read(), _raw(CORTEX, *CORTEX_ROW)])
    accepted = (*ACCEPTED_GRANTS, AcceptedGrant("Q10 (c)", CORTEX, *CORTEX_ROW))

    record = check_hierarchy_grants(
        SCOPE, read, accepted=accepted, accepted_roles=_accept_all_roles()
    )

    cortex = [g for g in record.accepted_grants if g.grantee == CORTEX]
    assert [
        (g.privilege, g.on_type, g.on_name, g.answer, g.inherited_from) for g in cortex
    ] == [(*CORTEX_ROW, "Q10 (c)", f"{PUBLIC_PATH} -> {CORTEX}")]
    role = next(r for r in record.accepted_roles if r.on_name == CORTEX)
    assert (role.grantee, role.inherited_from) == ("PUBLIC", PUBLIC_PATH)
    assert CORTEX not in record.held_no_grants


def test_an_accepted_role_with_one_row_not_accepted_stops_naming_row_and_holder() -> (
    None
):
    read = _parse([*_read(), _raw(CORTEX, *CORTEX_ROW)])

    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(SCOPE, read, accepted_roles=_accept_all_roles())

    text = str(caught.value)
    assert f"{CORTEX} holds USAGE on FUNCTION {CORTEX_ROW[2]}" in text
    assert f"via {PUBLIC_PATH} -> {CORTEX}" in text


def test_a_plain_read_never_passes_a_role_row() -> None:
    read = _parse(_read())

    with pytest.raises(GrantScopeError) as caught:
        check_reader_grants(SCOPE, list(read.rows))

    assert str(caught.value).count(" holds ") == 16


def test_an_accepted_role_matches_only_usage() -> None:
    role = AcceptedRole("Q10 (c)", "PUBLIC", "DATABASE_ROLE", CORTEX)
    read = _parse(_read())
    usage = next(r for r in read.rows if r.on_name == CORTEX)

    assert role.matches(usage)
    assert not role.matches(usage.model_copy(update={"privilege": "OWNERSHIP"}))
    assert not role.matches(usage.model_copy(update={"grantee": "OTHER"}))


@pytest.mark.parametrize("on_type", ["TABLE", "ACCOUNT", "SERVICE_ROLE", "role"])
def test_accepted_role_refuses_a_non_role_type(on_type: str) -> None:
    with pytest.raises(ValueError, match="role"):
        AcceptedRole("Q10 (c)", "PUBLIC", on_type, "X")


def test_accepted_role_refuses_a_bad_answer_and_an_empty_field() -> None:
    with pytest.raises(ValueError, match="answer"):
        AcceptedRole("Q10 c", "PUBLIC", "ROLE", "X")
    with pytest.raises(ValueError, match="empty"):
        AcceptedRole("Q10 (c)", "", "ROLE", "X")


@pytest.mark.parametrize("on_type", ["ROLE", "DATABASE_ROLE", "APPLICATION_ROLE"])
def test_accepted_grant_still_refuses_a_role_type(on_type: str) -> None:
    with pytest.raises(ValueError, match="role"):
        AcceptedGrant("Q10 (c)", "PUBLIC", "USAGE", on_type, "X")
