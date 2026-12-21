"""SF-012: the Snowflake preflight and the live catalog check
[snowflake.md steps 5.1 and 5.2]. Snowflake is a recorded fake throughout."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter
from snowflake.connector import errors as sf

from pharma_eval.sf import cli as sf_cli
from pharma_eval.sf import preflight as snowflake_preflight
from pharma_eval.sf.compile import COMPILED_DIR
from pharma_eval.sf.layer_names import SCHEMA
from pharma_eval.sf.plan import PLAN_FILE, load_plan
from pharma_eval.warehouse import sql as sql_backends
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeCredentials,
    load_principals,
)
from pharma_eval.warehouse_names import LAYER_SCHEMA, SnowflakeNames
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG, EXIT_CONFIG, EXIT_OK
from pharma_settings.resources import ResourceNames
from pharma_settings.roles import Role

from ._snowflake_fixtures import SEMANTIC_VIEWS, SemanticViewRow
from ._snowflake_fixtures import load as load_shared

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/snowflake/preflight"
DATABASE = "NEO4J_FIELD_SEMANTIC_PHARMA"
SF_ROLES = ("FIELD_SALES", "COMP_ANALYST", "MARKET_ACCESS", "SUPPLY_PLANNER")
AUDITOR_KEYS = ("PHARMA_SF_AUDITOR_USER", "PHARMA_SF_AUDITOR_PRIVATE_KEY_PATH")
ENDPOINT = {
    "SNOWFLAKE_ACCOUNT": "acct",
    "SNOWFLAKE_WAREHOUSE": "WH",
    "SNOWFLAKE_DATABASE": DATABASE,
}
MASK_SQL = (
    f"SELECT COUNT(*) FROM {DATABASE}.RAW_3P.PATHPT_LVL "  # noqa: S608 - recorded SQL
    "WHERE PAT_KEY IS DISTINCT FROM '***MASKED***'"
)
IC_GOAL_SQL = f"SELECT COUNT(*) FROM {DATABASE}.CORE.IC_GOAL"  # noqa: S608 - recorded SQL
COLUMNS_SQL = (
    "SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE "  # noqa: S608 - recorded SQL
    f"FROM {DATABASE}.INFORMATION_SCHEMA.COLUMNS "
    "WHERE TABLE_SCHEMA <> 'INFORMATION_SCHEMA'"
)
LAYER = f"{DATABASE}.PHARMA_SEMANTIC"
SHOW_SQL = f"SHOW SEMANTIC VIEWS IN SCHEMA {LAYER}"
USE_LAYER_READER = "USE SECONDARY ROLES PHARMA_LAYER_READER"
LAYER_READER = "PHARMA_LAYER_READER"
SECONDARY_SQL = "SELECT CURRENT_SECONDARY_ROLES()"
VIEW_SQL = (
    f"SELECT * FROM SEMANTIC_VIEW({LAYER}.PAID_RATE METRICS metric_rows.paid_rate)"  # noqa: S608 - recorded SQL
)
SF_NOT_AUTHORIZED = 2003
SF_UNKNOWN_FUNCTION = 2143  # seen live on 2026-12-16


def _call(function: str, args: str = "") -> str:
    return f"SELECT * FROM TABLE({LAYER}.{function}({args}))"  # noqa: S608 - recorded SQL


class Statement(BaseModel):
    """One recorded statement: the role it ran as and what Snowflake returned."""

    model_config = ConfigDict(extra="forbid")

    role: str
    sql: str
    columns: list[str]
    rows: list[list[Any]]


class HandWritten(BaseModel):
    """Answers written by hand, which no live Snowflake has given."""

    model_config = ConfigDict(extra="forbid")

    fixture_status: Literal["UNTESTED"]
    statements: list[Statement]


class _Cursor:
    def __init__(self, fake: FakeSnowflake, role: str) -> None:
        self.fake, self.role = fake, role
        self.session: _Connection
        self.description: list[tuple[str]] | None = None
        self.rows: list[list[Any]] = []

    def execute(self, operation: str, parameters: object = None, /) -> None:
        self.fake.executed.append(operation)
        self.session.statements.append(operation)
        if operation == USE_LAYER_READER:
            if self.fake.use_error is not None:
                raise self.fake.use_error
            self.session.layer = True
            self.description, self.rows = [("status",)], []
            return
        if operation == SECONDARY_SQL:
            active = LAYER_READER if self.session.layer else ""
            active = self.fake.secondary.get((self.role, self.session.layer), active)
            self.description = [("CURRENT_SECONDARY_ROLES()",)]
            self.rows = [[json.dumps({"roles": active, "value": ""})]]
            return
        if (
            operation == "SELECT CURRENT_ROLE()"
            and self.session.layer
            and self.role in self.fake.layer_current_role
        ):
            self.description = [("CURRENT_ROLE()",)]
            self.rows = [[self.fake.layer_current_role[self.role]]]
            return
        refusal = self.fake.plain_refusal
        if f"TABLE({LAYER}." in operation:
            refusal = self.fake.plain_function_refusal
        if LAYER in operation and not self.session.layer and refusal is not None:
            raise sf.ProgrammingError("not authorized", errno=refusal)
        if f"FROM {DATABASE}.GOVERNANCE." in operation:
            if self.role not in self.fake.base_readers:
                errno = self.fake.base_refusal
                raise sf.ProgrammingError("not authorized", errno=errno)
            self.description, self.rows = [("COUNT(*)",)], [[54]]
            return
        if (answer := self.fake.answers.get((self.role, operation))) is None:
            raise sf.ProgrammingError(f"SQL compilation error: {operation}")
        self.description = [(c,) for c in answer.columns]
        self.rows = answer.rows

    def fetchmany(self, size: int) -> list[Any]:
        return self.rows[:size]

    def close(self) -> None:
        pass


class _Connection:
    def __init__(self, fake: FakeSnowflake, role: str) -> None:
        self.fake, self.role = fake, role
        self.statements: list[str] = []
        self.layer = False

    def cursor(self) -> _Cursor:
        cursor = _Cursor(self.fake, self.role)
        cursor.session = self
        return cursor

    def close(self) -> None:
        pass


class FakeSnowflake:
    """snowflake_connect over the recorded statements. Each session answers as
    the role it signed in with."""

    def __init__(self) -> None:
        recorded = (FIXTURES / "recorded.json").read_bytes()
        statements = TypeAdapter(list[Statement]).validate_json(recorded)
        fingerprints = (FIXTURES / "fingerprints.snowflake.json").read_bytes()
        statements += HandWritten.model_validate_json(fingerprints).statements
        layer = (FIXTURES / "layer.snowflake.json").read_bytes()
        statements += HandWritten.model_validate_json(layer).statements
        views = load_shared(SEMANTIC_VIEWS, SemanticViewRow).result
        statements += [
            Statement(role=r, sql=SHOW_SQL, columns=views.columns, rows=views.rows)
            for r in SF_ROLES
        ]
        self.answers = {(s.role, s.sql): s for s in statements}
        self.connects: list[str] = []
        self.sessions: list[_Connection] = []
        self.executed: list[str] = []
        # What Snowflake answers a session with no layer reader that asks for the
        # layer. None means it lets the session read it.
        self.plain_refusal: int | None = SF_NOT_AUTHORIZED
        self.plain_function_refusal: int | None = SF_UNKNOWN_FUNCTION
        self.use_error: sf.Error | None = None
        # What Snowflake answers a read of a table behind a secure view, and
        # the roles that read one anyway.
        self.base_refusal: int = SF_NOT_AUTHORIZED
        self.base_readers: set[str] = set()
        self.secondary: dict[tuple[str, bool], str] = {}
        self.layer_current_role: dict[str, str] = {}

    def connect(
        self, credentials: SnowflakeCredentials, endpoint: object, timeout_s: int
    ) -> _Connection:
        credentials.sign_in()
        self.connects.append(credentials.role)
        self.sessions.append(_Connection(self, credentials.role))
        return self.sessions[-1]

    def answer(self, role: str, sql: str, rows: list[list[Any]]) -> None:
        self.answers[role, sql] = self.answers[role, sql].model_copy(
            update={"rows": rows}
        )


def _sign_in_env(principals: dict[Role, Principal]) -> dict[str, str]:
    keys = [k for p in principals.values() if p.snowflake for k in p.snowflake.keys]
    return {k: f"value-of-{k}" for k in (*keys, *AUDITOR_KEYS)} | ENDPOINT


@pytest.fixture
def principals() -> dict[Role, Principal]:
    return load_principals(DEFAULT_CONFIG / "principals.yaml")


@pytest.fixture
def snowflake(
    monkeypatch: pytest.MonkeyPatch, principals: dict[Role, Principal]
) -> FakeSnowflake:
    """Every Snowflake name set, and every connection on the recording."""
    monkeypatch.delenv("WAREHOUSE_SOURCE", raising=False)
    for key, value in _sign_in_env(principals).items():
        monkeypatch.setenv(key, value)
    fake = FakeSnowflake()
    monkeypatch.setattr(sql_backends, "snowflake_connect", fake.connect)
    catalog = FIXTURES / "tables.snowflake.json"
    monkeypatch.setattr(snowflake_preflight, "SNOWFLAKE_CATALOG", catalog)
    return fake


def _preflight(
    capsys: pytest.CaptureFixture[str],
    manifest: Path = FIXTURES / "manifest.json",
    plan_dir: Path | None = None,
) -> tuple[int, str]:
    layer = [] if plan_dir is None else ["--plan-dir", str(plan_dir)]
    code = sf_cli.main(["preflight", "--manifest", str(manifest), *layer])
    out, err = capsys.readouterr()
    return code, out + err


# ------------------------------------------------------------ step 5.1


def test_the_recorded_snowflake_passes(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _preflight(capsys)
    assert code == EXIT_OK, out
    assert "snowflake preflight passed: 4 roles and the auditor, 3 row counts" in out
    assert sorted(snowflake.connects) == sorted([*SF_ROLES, "PHARMA_AUDITOR"])


def test_a_changed_row_count_stops_with_exit_2(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    manifest["tables"][0]["row_count"] = 13
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    shutil.copy(FIXTURES / "fingerprints.json", tmp_path)
    code, out = _preflight(capsys, path)
    assert code == EXIT_CONFIG
    assert f"{DATABASE}.CORE.PRODUCT: 12 rows, data/manifest.json has 13" in out


def test_a_renamed_databricks_catalog_passes(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The manifest keeps the committed names, and the name map has the renamed
    ones. Snowflake's names stay the same."""
    monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "renamed_demo")
    code, out = _preflight(capsys)
    assert code == EXIT_OK, out
    assert "3 row counts" in out


@pytest.mark.parametrize(
    "resources",
    [
        ResourceNames(data_catalog="renamed_demo"),
        ResourceNames(lakehouse="RENAMED", foreign_catalog="renamed_supply"),
    ],
    ids=["data-catalog", "supply"],
)
def test_row_counts_are_keyed_by_snowflake_name_after_a_rename(
    resources: ResourceNames, tmp_path: Path
) -> None:
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    product = manifest["tables"][0]
    bom = product | {"platform": "fabric", "namespace": "SUPPLY_DEMO.dbo"}
    manifest["tables"] = [product, bom | {"name": "BOM", "row_count": 7}]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    names = SnowflakeNames(resources, DATABASE)
    assert snowflake_preflight.expected_row_counts(path, names) == {
        f"{DATABASE}.CORE.PRODUCT": 12,
        f"{DATABASE}.SUPPLY.BOM": 7,
    }


def test_a_missing_mask_stops_with_exit_2(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    for role in SF_ROLES:
        snowflake.answer(role, MASK_SQL, [[128961]])
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    for role in SF_ROLES:
        assert f"{role}: {DATABASE}.RAW_3P.PATHPT_LVL.PAT_KEY shows 128961" in out


def test_a_missing_row_filter_stops_with_exit_2(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.answer("SUPPLY_PLANNER", IC_GOAL_SQL, [[54]])
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"SUPPLY_PLANNER: {DATABASE}.CORE.IC_GOAL shows 54 rows, not 0" in out
    assert "MARKET_ACCESS" not in out


def test_an_allowed_role_that_misses_rows_stops_with_exit_2(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.answer("COMP_ANALYST", IC_GOAL_SQL, [[0]])
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"COMP_ANALYST: {DATABASE}.CORE.IC_GOAL shows 0 rows, not 54" in out


def test_a_role_that_reads_a_table_behind_a_view_stops_with_exit_2(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.base_readers = {"MARKET_ACCESS"}
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    for table in ("PATHPT_LVL", "IC_GOAL"):
        name = f"{DATABASE}.GOVERNANCE.{table}"
        assert f"MARKET_ACCESS: {name}: the role reads the table behind" in out
    assert "FIELD_SALES" not in out


def test_a_table_refused_for_another_reason_stops_with_exit_2(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.base_refusal = 604  # cancelled, so it proves nothing
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"{DATABASE}.GOVERNANCE.IC_GOAL: refused for another reason" in out


def test_a_session_on_another_role_stops_with_exit_2(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.answer("MARKET_ACCESS", "SELECT CURRENT_ROLE()", [["PUBLIC"]])
    snowflake.answer("PHARMA_AUDITOR", "SELECT CURRENT_ROLE()", [["PUBLIC"]])
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert "MARKET_ACCESS: CURRENT_ROLE() is PUBLIC" in out
    assert "auditor: CURRENT_ROLE() is [['PUBLIC']], not PHARMA_AUDITOR" in out


@pytest.mark.parametrize("key", AUDITOR_KEYS)
def test_a_missing_auditor_name_or_key_stops_before_any_connection(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    key: str,
) -> None:
    monkeypatch.delenv(key)
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"credentials not set: {key}" in out
    assert snowflake.connects == []


def test_a_missing_role_name_stops_before_any_connection(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PHARMA_SF_COMP_ANALYST_PRIVATE_KEY_PATH")
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert "PHARMA_SF_COMP_ANALYST_PRIVATE_KEY_PATH" in out
    assert snowflake.connects == []


def test_a_bad_database_name_exits_2_with_one_stderr_line(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "NOT AN IDENTIFIER")
    code = sf_cli.main(["preflight", "--manifest", str(FIXTURES / "manifest.json")])
    _, err = capsys.readouterr()
    assert code == EXIT_CONFIG
    assert err.splitlines() == [
        "config error: SNOWFLAKE_DATABASE must be a SQL identifier."
    ]


def test_a_refused_auditor_sign_in_is_a_problem_line(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def connect(
        credentials: SnowflakeCredentials, endpoint: object, timeout_s: int
    ) -> object:
        if credentials.role == snowflake_preflight.AUDITOR_ROLE:
            raise sf.DatabaseError("JWT token is invalid")
        return snowflake.connect(credentials, endpoint, timeout_s)

    monkeypatch.setattr(sql_backends, "snowflake_connect", connect)
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert "auditor: cannot sign in: JWT token is invalid" in out
    assert "Traceback" not in out


# ------------------------------------------------------------ step 5.2


def _columns_without(snowflake: FakeSnowflake, drop: str) -> list[list[Any]]:
    rows = snowflake.answers["FIELD_SALES", COLUMNS_SQL].rows
    return [r for r in rows if ".".join(r[1:3]) != drop and r[1] != drop]


def test_a_missing_table_stops_and_is_named(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.answer("FIELD_SALES", COLUMNS_SQL, _columns_without(snowflake, "IC_GOAL"))
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"{DATABASE}.CORE.IC_GOAL: table missing" in out


def test_a_missing_column_stops_and_is_named(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = _columns_without(snowflake, "PRODUCT.MOLECULE")
    snowflake.answer("FIELD_SALES", COLUMNS_SQL, rows)
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"{DATABASE}.CORE.PRODUCT.MOLECULE: column missing" in out


def test_a_changed_type_stops_and_is_named(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = snowflake.answers["FIELD_SALES", COLUMNS_SQL].rows
    changed = [[*r[:3], "TEXT"] if r[2] == "TRX_GOAL" else r for r in rows]
    snowflake.answer("FIELD_SALES", COLUMNS_SQL, changed)
    code, out = _preflight(capsys)
    assert code == EXIT_CONFIG
    assert f"{DATABASE}.CORE.IC_GOAL.TRX_GOAL: type TEXT, catalog has NUMBER" in out


# ------------------------------------------------------------ step 9.1, the layer


def _layer(capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    return _preflight(capsys, plan_dir=COMPILED_DIR)


def test_without_a_plan_dir_the_layer_is_not_read(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    """Round 1 runs the preflight before any deploy."""
    code, out = _preflight(capsys)
    assert code == EXIT_OK, out
    assert "the semantic layer was not checked (no --plan-dir)" in out
    assert not [sql for sql in snowflake.executed if "PHARMA_SEMANTIC" in sql]


def test_a_deployed_layer_passes_and_every_role_calls_every_function(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _layer(capsys)
    assert code == EXIT_OK, out
    assert "10 semantic views and 7 functions for each role" in out
    assert snowflake.executed.count(SHOW_SQL) == len(SF_ROLES)
    # One refused call on a plain session and one read on an arm S session.
    assert snowflake.executed.count(_call("JOIN_PATHS")) == 2 * len(SF_ROLES)
    assert snowflake.executed.count(VIEW_SQL) == 2 * len(SF_ROLES)
    readers = [s for s in snowflake.sessions if s.layer]
    assert sorted(s.role for s in readers) == sorted(SF_ROLES)
    for session in readers:
        assert session.statements[0] == USE_LAYER_READER
        assert {"SELECT CURRENT_ROLE()", SECONDARY_SQL, SHOW_SQL, VIEW_SQL} <= set(
            session.statements
        )
    plain = [s for s in snowflake.sessions if s.role in SF_ROLES and not s.layer]
    assert sorted(s.role for s in plain) == sorted(SF_ROLES)
    for session in plain:
        assert USE_LAYER_READER not in session.statements
        assert {SECONDARY_SQL, VIEW_SQL, _call("JOIN_PATHS")} <= set(session.statements)
        assert SHOW_SQL not in session.statements


def test_every_function_of_the_compiled_plan_has_a_preflight_call() -> None:
    plan = load_plan(COMPILED_DIR / PLAN_FILE)
    created = {
        s.name.rsplit(".", 1)[1]
        for s in plan.statements
        if s.sql.startswith("CREATE OR REPLACE FUNCTION ")
    }
    assert created == set(snowflake_preflight.LAYER_CALLS)
    assert LAYER_SCHEMA == SCHEMA


def test_a_semantic_view_a_role_cannot_see_stops_and_is_named(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = snowflake.answers["MARKET_ACCESS", SHOW_SQL].rows
    snowflake.answer(
        "MARKET_ACCESS", SHOW_SQL, [r for r in rows if r[1] != "PAID_RATE"]
    )
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"MARKET_ACCESS: {LAYER}.PAID_RATE: semantic view missing" in out
    assert out.count("semantic view missing") == 1


def test_a_function_a_role_cannot_run_stops_and_is_named(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    del snowflake.answers["COMP_ANALYST", _call("CONTEXT_STORE")]
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"COMP_ANALYST: {LAYER}.CONTEXT_STORE: cannot run: " in out
    assert out.count("cannot run") == 1


def test_a_function_that_returns_no_rows_stops(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    sql = _call("TRACE_SUPPLY_EXPOSURE", "'S-104', NULL::VARCHAR")
    snowflake.answer("FIELD_SALES", sql, [])
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"FIELD_SALES: {LAYER}.TRACE_SUPPLY_EXPOSURE: returned no rows" in out


def test_a_check_policy_error_row_stops_with_its_text(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    args = (
        f"ARRAY_CONSTRUCT('{DATABASE}.CORE.PRODUCT'), "
        "'SUPPLY_PLANNER', 'preflight check'"
    )
    error = [[None, "error", "unknown role SUPPLY_PLANNER"]]
    snowflake.answer("SUPPLY_PLANNER", _call("CHECK_POLICY", args), error)
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"SUPPLY_PLANNER: {LAYER}.CHECK_POLICY: unknown role SUPPLY_PLANNER" in out


def test_an_account_with_no_layer_says_so_once_per_role(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    for role in SF_ROLES:
        del snowflake.answers[role, SHOW_SQL]
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert out.count(f"cannot list {LAYER}, is the layer deployed?") == len(SF_ROLES)
    assert "Traceback" not in out
    ran = [sql for s in snowflake.sessions if s.layer for sql in s.statements]
    assert not [sql for sql in ran if f"TABLE({LAYER}." in sql]


# ------------------------------------------------- only arm S reads the layer
# UNTESTED: no live Snowflake has given these answers or error codes.


def test_a_plain_session_that_reads_the_layer_stops_the_preflight(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.plain_refusal = None
    snowflake.plain_function_refusal = None
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    for role in SF_ROLES:
        for name in ("PAID_RATE", "JOIN_PATHS"):
            line = f"{role}: {LAYER}.{name}: a session with no secondary roles reads it"
            assert line in out


@pytest.mark.parametrize("errno", [904, 630, 2141])
def test_a_plain_refusal_for_another_reason_stops_the_preflight(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str], errno: int
) -> None:
    snowflake.plain_refusal = errno
    snowflake.plain_function_refusal = errno
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"FIELD_SALES: {LAYER}.PAID_RATE: refused for another reason: " in out
    assert f"FIELD_SALES: {LAYER}.JOIN_PATHS: refused for another reason: " in out


def test_insufficient_privileges_is_a_refusal(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.plain_refusal = 3001
    snowflake.plain_function_refusal = 3001
    code, out = _layer(capsys)
    assert code == EXIT_OK, out


def test_an_unknown_function_code_does_not_refuse_the_semantic_view(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.plain_refusal = SF_UNKNOWN_FUNCTION
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"FIELD_SALES: {LAYER}.PAID_RATE: refused for another reason: " in out
    assert f"{LAYER}.JOIN_PATHS" not in out


@pytest.mark.parametrize(
    ("layer", "active", "message"),
    [
        (False, "PUBLIC", "a plain session has secondary roles 'PUBLIC'"),
        (True, "", "an arm S session has secondary roles ''"),
        (True, "PHARMA_LAYER_READER,SYSADMIN", "an arm S session has secondary roles"),
    ],
)
def test_wrong_secondary_roles_stop_the_preflight(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    layer: bool,
    active: str,
    message: str,
) -> None:
    snowflake.secondary["MARKET_ACCESS", layer] = active
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"MARKET_ACCESS: {message}" in out
    assert "FIELD_SALES" not in out


def test_an_arm_s_session_on_another_role_stops_the_preflight(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.layer_current_role["MARKET_ACCESS"] = LAYER_READER
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    line = f"MARKET_ACCESS: arm S session: CURRENT_ROLE() is {LAYER_READER}"
    assert line in out


def test_a_refused_layer_reader_stops_the_preflight_for_each_role(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    snowflake.use_error = sf.ProgrammingError("Role is not granted", errno=3013)
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    for role in SF_ROLES:
        assert f"{role}: no arm S session: {USE_LAYER_READER}: " in out
    assert "Traceback" not in out
    assert SHOW_SQL not in snowflake.executed


def test_a_semantic_view_arm_s_cannot_read_stops(
    snowflake: FakeSnowflake, capsys: pytest.CaptureFixture[str]
) -> None:
    del snowflake.answers["COMP_ANALYST", VIEW_SQL]
    code, out = _layer(capsys)
    assert code == EXIT_CONFIG
    assert f"COMP_ANALYST: {LAYER}.PAID_RATE: cannot run: " in out


def test_the_probe_view_and_function_are_in_the_compiled_plan() -> None:
    plan = load_plan(COMPILED_DIR / PLAN_FILE)
    sql = {s.name: s.sql for s in plan.statements if s.sql.startswith("CREATE OR ")}
    view = sql[f"{LAYER}.{snowflake_preflight.PROBE_VIEW}"]
    assert f"metric_rows.{snowflake_preflight.PROBE_METRIC} AS " in view
    layer = snowflake_preflight.layer_objects(COMPILED_DIR, DATABASE)
    assert snowflake_preflight.PROBE_VIEW in layer.semantic_views
    assert snowflake_preflight.PROBE_FUNCTION in layer.functions
    assert snowflake_preflight.LAYER_CALLS[snowflake_preflight.PROBE_FUNCTION] == ""


def _plan_dir(tmp_path: Path, old: str, new: str) -> Path:
    """The committed plan with ``old`` replaced by ``new``."""
    text = (COMPILED_DIR / PLAN_FILE).read_text(encoding="utf-8")
    (tmp_path / PLAN_FILE).write_text(text.replace(old, new), encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (('"statements"', '"other"'), "cannot read the plan"),
        ((DATABASE, "OTHER_DB"), "is compiled for OTHER_DB"),
        (("JOIN_PATHS", "NEW_FUNCTION"), "no preflight call for NEW_FUNCTION"),
        (("GRANT SELECT ON SEMANTIC VIEW ", "GRANT "), "grants no semantic view"),
        (("OR REPLACE FUNCTION ", "FUNCTION "), "creates no function"),
    ],
)
def test_a_plan_the_checks_cannot_use_stops_before_any_connection(
    snowflake: FakeSnowflake,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    edit: tuple[str, str],
    message: str,
) -> None:
    code, out = _preflight(capsys, plan_dir=_plan_dir(tmp_path, *edit))
    assert code == EXIT_CONFIG
    assert message in out
    assert snowflake.connects == []
