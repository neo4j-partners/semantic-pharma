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
- rvq Q10 (c) (2): names compare in Snowflake's identifier form. A part in
  quotes may hold dots and keeps them. SNOWFLAKE."CORTEX-MODEL-ROLE-ALL" and
  SNOWFLAKE.CORTEX-MODEL-ROLE-ALL are one role; CORTEX_USER and
  SNOWFLAKE.CORTEX_USER are not.
- rvq Q10 (c) (1): a SHARE holder passes the link only when a reached role
  holds USAGE on a DATABASE that SHOW DATABASES, read as the reader, lists as
  an IMPORTED DATABASE from that share. Any other share stops. A linked
  share's rows pass the check only row for row through AcceptedShareGrant,
  never through AcceptedGrant, and ACCEPTED_SHARE_GRANTS ships empty.
- The databases read is recorded with name, kind and origin only. Each
  provider part of an origin is written by shape, like an ACCOUNT row, and
  every field is scanned for the account.
- rvq Q10 (c) (1b): USAGE on an INSTANCE_ROLE passes the link but always
  stops the check as a named row: the read does not list what an instance
  role holds, and no accepted row of any class can pass it.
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
    ACCEPTED_SHARE_GRANTS,
    ACCOUNT_PLACEHOLDER,
    HIERARCHY_COLUMNS,
    HIERARCHY_ROW_LIMIT,
    OTHER_ACCOUNT_PART,
    PUBLIC_BASELINE,
    AcceptedGrant,
    AcceptedRole,
    AcceptedShareGrant,
    GrantScopeError,
    HierarchyGrants,
    HierarchyRecording,
    ReaderScope,
    SessionAccount,
    canonical_name,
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
DATABASES = Path(__file__).parent / "fixtures" / "snowflake_reader_databases.json"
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
SAMPLE = "SAMPLE_DATA"
SECURE = "SAMPLE_DATA_SNOWFLAKE_SECURE_SHARE_1741023697192"
PROVIDER = ("PROVIDER_ORG", "PROVIDER_ACCT")
"""The raw provider parts the test puts where the fixture writes <other>."""
CORTEX_ALL = 'SNOWFLAKE."CORTEX-MODEL-ROLE-ALL"'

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


def _parse(rows: list[Raw], databases: list[Raw] | None = None) -> HierarchyGrants:
    return parse_hierarchy_grants(
        rows,
        account=ACCOUNT,
        scope=SCOPE,
        reader=READER,
        databases=_databases() if databases is None else databases,
    )


def _databases() -> list[Raw]:
    """SHOW DATABASES as the session returns it: every column, raw provider
    parts in each origin."""
    rows = json.loads(DATABASES.read_text())["rows"]
    out: list[Raw] = []
    for r in rows:
        parts = r["origin"].split(".")
        origin = ".".join([*PROVIDER[: len(parts) - 1], parts[-1]])
        out.append(_database(r["name"], r["kind"], origin if r["origin"] else ""))
    return out


def _database(name: str, kind: str, origin: str | None) -> Raw:
    return {
        "created_on": "2026-12-19 02:16:58.123 -0800",
        "name": name,
        "is_default": "N",
        "is_current": "N",
        "origin": origin,
        "owner": "",
        "comment": "",
        "options": "",
        "retention_time": "1",
        "kind": kind,
    }


def _share_rows() -> list[Raw]:
    """Rows two shares hold, as the hierarchy read lists them: on the
    provider's database names, held by the share."""
    return [
        _raw(SAMPLE, "USAGE", "DATABASE", "SAMPLE_PUBLIC", granted_to="SHARE"),
        _raw(SAMPLE, "SELECT", "TABLE", "SAMPLE_PUBLIC.PUBLIC.T1", granted_to="SHARE"),
        _raw(SECURE, "USAGE", "DATABASE", "SAMPLE_DATA", granted_to="SHARE"),
        _raw(
            SECURE, "SELECT", "TABLE", "SAMPLE_DATA.TPCDS.WEB_SITE", granted_to="SHARE"
        ),
    ]


def _accept_shares() -> tuple[AcceptedShareGrant, ...]:
    return tuple(
        AcceptedShareGrant(
            "Q10 (c)",
            str(r["grantee_name"]),
            str(r["privilege"]),
            str(r["granted_on"]),
            str(r["name"]),
        )
        for r in _share_rows()
    )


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
    "granted_to", ["INSTANCE_ROLE", "SERVICE ROLE", "USER", "share"]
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
            shares=read.shares,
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


# --- rvq Q10 (c) (2): Snowflake's identifier form --------------------------------


def test_the_quoted_and_bare_forms_of_cortex_model_role_all_are_one_name() -> None:
    """The exact pair the step h read held: the edge quotes, the holder not."""
    assert canonical_name(CORTEX_ALL) == CORTEX_ALL
    assert canonical_name("SNOWFLAKE.CORTEX-MODEL-ROLE-ALL") == CORTEX_ALL


@pytest.mark.parametrize(
    ("name", "form"),
    [
        ("SNOWFLAKE.CORTEX_USER", "SNOWFLAKE.CORTEX_USER"),
        ('"SNOWFLAKE"."CORTEX_USER"', "SNOWFLAKE.CORTEX_USER"),
        ('"A.B".C', '"A.B".C'),
        ("A.B.C", "A.B.C"),
        ('"a""b".C', '"a""b".C'),
        ("lower_case", '"lower_case"'),
        ("PUBLIC", "PUBLIC"),
        ("SHARE$1", "SHARE$1"),
        ("<other>.<other>.SAMPLE_DATA", '"<other>"."<other>".SAMPLE_DATA'),
    ],
)
def test_each_name_has_one_identifier_form(name: str, form: str) -> None:
    assert canonical_name(name) == form


def test_a_quoted_dot_is_part_of_the_name_not_a_separator() -> None:
    assert canonical_name('"A.B".C') != canonical_name("A.B.C")
    assert canonical_name("CORTEX_USER") != canonical_name(CORTEX)


@pytest.mark.parametrize("name", ['A."B', '"A"B', "A..B", "", "A.", ".A", '""'])
def test_a_name_that_does_not_split_stops_without_quoting_it(name: str) -> None:
    with pytest.raises(GrantScopeError) as caught:
        canonical_name(name)

    assert "name" in str(caught.value)
    if name:
        assert repr(name) not in str(caught.value)


def test_a_holder_written_bare_is_reached_by_its_quoted_edge() -> None:
    """The live read: PUBLIC holds USAGE on the quoted form, and the role's
    own rows name it bare. They link, and its path uses the quoted form."""
    row = ("USAGE", "FUNCTION", "SNOWFLAKE.CORTEX.COMPLETE")
    rows = [
        *_read(),
        _raw("SNOWFLAKE.CORTEX-MODEL-ROLE-ALL", *row, granted_to="APPLICATION_ROLE"),
    ]

    read = _parse(rows)

    held = next(r for r in read.rows if r.on_name == row[2])
    assert held.grantee == "SNOWFLAKE.CORTEX-MODEL-ROLE-ALL"
    assert held.inherited_from == f"{PUBLIC_PATH} -> {CORTEX_ALL}"
    assert CORTEX_ALL not in read.held_no_grants


# --- rvq Q10 (c) (1): share holders --------------------------------------------


def test_ACCEPTED_SHARE_GRANTS_ships_empty() -> None:  # noqa: N802
    assert ACCEPTED_SHARE_GRANTS == ()


def test_a_share_linked_through_an_imported_database_passes_the_link() -> None:
    read = _parse([*_read(), *_share_rows()])

    sample_db = f"{PUBLIC_PATH} -> SNOWFLAKE_SAMPLE_DATA"
    assert dict(read.shares) == {
        SAMPLE: f"{sample_db} (imported from share {SAMPLE})",
        SECURE: f"{PUBLIC_PATH} -> TPCDS_10TB (imported from share {SECURE})",
    }
    paths = {r.on_name: r.inherited_from for r in read.rows if r.grantee == SECURE}
    assert set(paths.values()) == {read.shares[SECURE]}
    assert SAMPLE not in read.reached
    assert SECURE not in read.held_no_grants


def test_the_databases_read_is_recorded_by_shape_and_never_names_a_provider() -> None:
    rows = [*_databases(), _database("OWN_SHARED", "IMPORTED DATABASE", f"{LOCATOR}.S")]
    recording = record_hierarchy_grants(_read(), account=ACCOUNT, databases=rows)

    origins = {d.name: d.origin for d in recording.databases}
    assert origins["SNOWFLAKE_SAMPLE_DATA"] == "<other>.<other>.SAMPLE_DATA"
    assert origins["TPCDS_10TB"] == f"<other>.<other>.{SECURE}"
    assert origins["OWN_SHARED"] == f"{ACCOUNT_PLACEHOLDER}.S"
    assert origins["DEMO_DB"] == ""
    dumped = json.dumps([d.model_dump() for d in recording.databases])
    for hidden in (*PROVIDER, LOCATOR):
        assert hidden not in dumped
    assert set(json.loads(dumped)[0]) == {"name", "kind", "origin"}


def test_a_null_origin_and_a_single_part_origin_are_kept_as_read() -> None:
    rows = [
        _database("NO_ORIGIN", "STANDARD", None),
        _database("GONE", "IMPORTED DATABASE", "<revoked>"),
    ]
    recording = record_hierarchy_grants(_read(), account=ACCOUNT, databases=rows)

    assert [d.origin for d in recording.databases] == [None, "<revoked>"]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("name", f"DB_{LOCATOR}"),
        ("kind", ACCOUNT_NAME),
        ("origin", f"P.share_{LOCATOR.lower()}"),
    ],
)
def test_an_account_value_in_a_database_field_stops_without_quoting_it(
    column: str, value: str
) -> None:
    rows = _databases()
    rows[2][column] = value

    with pytest.raises(GrantScopeError) as caught:
        record_hierarchy_grants(_read(), account=ACCOUNT, databases=rows)

    text = _all_text(caught.value)
    assert f"database 2 {column}" in text
    assert "databases read names the session's account" in text
    _no_account_values(text)
    assert LOCATOR.lower() not in text


def test_a_bad_database_row_stops_without_echoing_it() -> None:
    rows = _databases()
    rows[1]["kind"] = None
    rows[1]["name"] = 7

    with pytest.raises(GrantScopeError) as caught:
        record_hierarchy_grants(_read(), account=ACCOUNT, databases=rows)

    text = _all_text(caught.value)
    assert "the databases read has 1 rows that do not fit" in text
    assert "row 1:" in text


def test_a_databases_read_over_the_limit_stops() -> None:
    rows = [_database(f"D{i}", "STANDARD", "") for i in range(HIERARCHY_ROW_LIMIT + 1)]

    with pytest.raises(GrantScopeError, match="databases read returned"):
        record_hierarchy_grants(_read(), account=ACCOUNT, databases=rows)


def _unlinked(rows: list[Raw], databases: list[Raw]) -> str:
    with pytest.raises(GrantScopeError) as caught:
        _parse(rows, databases)
    _no_account_values(_all_text(caught.value))
    text = str(caught.value)
    assert "share holders not linked" in text
    return text


def test_a_share_with_no_databases_read_stops() -> None:
    text = _unlinked([*_read(), *_share_rows()], [])

    assert text.endswith(f": {SAMPLE}; {SECURE}")


def test_a_share_whose_database_is_not_imported_stops() -> None:
    databases = [
        _database(str(d["name"]), "STANDARD", str(d["origin"]))
        if d["name"] == "TPCDS_10TB"
        else d
        for d in _databases()
    ]

    text = _unlinked([*_read(), *_share_rows()], databases)

    assert text.endswith(f": {SECURE}")


def test_a_share_imported_from_another_share_name_stops() -> None:
    databases = [
        _database("TPCDS_10TB", "IMPORTED DATABASE", "P.A.OTHER_SHARE")
        if d["name"] == "TPCDS_10TB"
        else d
        for d in _databases()
    ]

    assert _unlinked([*_read(), *_share_rows()], databases).endswith(f": {SECURE}")


def test_a_share_no_reached_role_uses_stops() -> None:
    databases = [
        _database("UNUSED_IMPORT", "IMPORTED DATABASE", f"P.A.{SECURE}")
        if d["name"] == "TPCDS_10TB"
        else d
        for d in _databases()
    ]

    text = _unlinked([*_read(), *_share_rows()], databases)

    assert text.endswith(f": {SECURE}")


def test_only_usage_on_the_database_links_a_share() -> None:
    rows = [
        *_read(),
        _raw("PUBLIC", "MONITOR", "DATABASE", "SHARED_VIA_MONITOR"),
        _raw("ONLY_MONITOR", "SELECT", "TABLE", "P.S.T", granted_to="SHARE"),
    ]
    databases = [
        *_databases(),
        _database("SHARED_VIA_MONITOR", "IMPORTED DATABASE", "P.A.ONLY_MONITOR"),
    ]

    assert _unlinked(rows, databases).endswith(": ONLY_MONITOR")


def test_a_share_named_like_a_reached_role_is_still_unlinked() -> None:
    """Shares and roles are apart: PUBLIC the role being reached does not
    link a share also called PUBLIC."""
    rows = [*_read(), _raw("PUBLIC", "SELECT", "TABLE", "P.S.T", granted_to="SHARE")]

    assert _unlinked(rows, _databases()).endswith(": PUBLIC")


def test_a_quoted_share_part_links_its_bare_holder() -> None:
    rows = [
        *_read(),
        _raw("SAMPLE-DATA", "SELECT", "TABLE", "P.S.T", granted_to="SHARE"),
    ]
    databases = [
        _database("SNOWFLAKE_SAMPLE_DATA", "IMPORTED DATABASE", 'P.A."SAMPLE-DATA"')
        if d["name"] == "SNOWFLAKE_SAMPLE_DATA"
        else d
        for d in _databases()
    ]

    read = _parse(rows, databases)

    assert read.shares['"SAMPLE-DATA"'].endswith('(imported from share "SAMPLE-DATA")')


def test_with_the_shares_linked_each_share_row_stops_the_check() -> None:
    read = _parse([*_read(), *_share_rows()])

    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(SCOPE, read, accepted_roles=_accept_all_roles())

    text = str(caught.value)
    assert text.count(" holds ") == 4
    held = "SELECT on TABLE SAMPLE_DATA.TPCDS.WEB_SITE"
    path = f"{PUBLIC_PATH} -> TPCDS_10TB (imported from share {SECURE})"
    assert f"{SECURE} holds {held} via {path}" in text


def test_share_rows_pass_only_row_for_row_and_are_recorded() -> None:
    read = _parse([*_read(), *_share_rows()])

    record = check_hierarchy_grants(
        SCOPE,
        read,
        accepted_roles=_accept_all_roles(),
        accepted_shares=_accept_shares(),
    )

    assert len(record.accepted_share_grants) == 4
    first = record.accepted_share_grants[0]
    assert (first.share, first.privilege, first.answer) == (SAMPLE, "USAGE", "Q10 (c)")
    assert first.inherited_from == read.shares[SAMPLE]
    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(
            SCOPE,
            read,
            accepted_roles=_accept_all_roles(),
            accepted_shares=_accept_shares()[1:],
        )
    assert str(caught.value).count(" holds ") == 1


def test_an_accepted_grant_never_passes_a_share_row() -> None:
    read = _parse([*_read(), *_share_rows()])
    as_grants = tuple(
        AcceptedGrant("Q10 (c)", s.share, s.privilege, s.on_type, s.on_name)
        for s in _accept_shares()
    )

    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(
            SCOPE,
            read,
            accepted=(*ACCEPTED_GRANTS, *as_grants),
            accepted_roles=_accept_all_roles(),
        )

    assert str(caught.value).count(" holds ") == 4


def test_an_accepted_share_grant_never_passes_a_role_row() -> None:
    read = _parse([*_read(), _raw(CORTEX, *CORTEX_ROW)])
    share = AcceptedShareGrant("Q10 (c)", CORTEX, *CORTEX_ROW)

    with pytest.raises(GrantScopeError, match=r"SNOWFLAKE\.CORTEX_USER holds"):
        check_hierarchy_grants(
            SCOPE, read, accepted_roles=_accept_all_roles(), accepted_shares=(share,)
        )


@pytest.mark.parametrize(
    "on_type", ["ROLE", "DATABASE_ROLE", "APPLICATION_ROLE", "INSTANCE_ROLE"]
)
def test_an_accepted_share_grant_refuses_a_role_type(on_type: str) -> None:
    with pytest.raises(ValueError, match="role"):
        AcceptedShareGrant("Q10 (c)", SAMPLE, "USAGE", on_type, "X")


def test_an_accepted_share_grant_refuses_a_bad_answer_and_an_empty_field() -> None:
    with pytest.raises(ValueError, match="answer"):
        AcceptedShareGrant("Q10 c", SAMPLE, "USAGE", "DATABASE", "X")
    with pytest.raises(ValueError, match="empty"):
        AcceptedShareGrant("Q10 (c)", "", "USAGE", "DATABASE", "X")


# --- rvq Q10 (c) (1b): an instance role is a named stop --------------------------

INSTANCE = "SNOWFLAKE.LOCAL.PERFORMANCE_EXPLORER.USER"


def test_usage_on_an_instance_role_links_but_always_stops_the_check() -> None:
    rows = [*_read(), _raw("PUBLIC", "USAGE", "INSTANCE_ROLE", INSTANCE)]
    read = _parse(rows)

    with pytest.raises(GrantScopeError) as caught:
        check_hierarchy_grants(SCOPE, read, accepted_roles=_accept_all_roles())

    text = str(caught.value)
    assert (
        f"PUBLIC holds USAGE on INSTANCE_ROLE {INSTANCE} via {PUBLIC_PATH}, "
        "an instance role whose grants the read does not list"
    ) in text
    assert text.count(" holds ") == 1
    assert INSTANCE not in read.reached


def test_no_accepted_row_of_any_class_can_name_an_instance_role() -> None:
    with pytest.raises(ValueError, match="role"):
        AcceptedGrant("Q10 (c)", "PUBLIC", "USAGE", "INSTANCE_ROLE", INSTANCE)
    with pytest.raises(ValueError, match="role"):
        AcceptedRole("Q10 (c)", "PUBLIC", "INSTANCE_ROLE", INSTANCE)
