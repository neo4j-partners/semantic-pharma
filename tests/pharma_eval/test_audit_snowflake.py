"""The Snowflake query history in the audit [snowflake.md step 5.2b].

Two recorded Snowflake runs ran at once as one shared service user, so only the role
name tells their history apart. The history is the hand-written result in
tests/fixtures/snowflake/audit. The real Snowflake backend class runs on a fake
driver connection. Nothing here connects to Snowflake.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import snowflake.connector

from pharma_eval.records import Arm, append_run
from pharma_eval.scoring import cli
from pharma_eval.scoring.audit_evidence import history_calls
from pharma_eval.scoring.audit_history import (
    SNOWFLAKE_HISTORY_LIMIT,
    HistoryStatement,
    SnowflakeQueryHistory,
    StaticQueryHistory,
)
from pharma_eval.scoring.auditor import run_history
from pharma_eval.warehouse.principals import (
    AUDITOR_BORROWED_ROLE,
    SnowflakeEndpoint,
    load_auditor_principal,
)
from pharma_eval.warehouse.sql import snowflake_backend
from pharma_eval.warehouse_names import COMMITTED_DATABASE, USE_LAYER_READER
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG
from pharma_semantic.shared.tool_contract import ROW_LIMIT, TIMEOUT_S, Platform
from pharma_settings.roles import Role

from .audit_fixtures import START
from .scores_fixtures import _record

FIXTURE = Path(__file__).parents[1] / "fixtures/snowflake/audit"
RUNS = {"B1_W_S1_r1": Role.FIELD_SALES, "B1_W_S2_r1": Role.MARKET_ACCESS}
ROLE_KEYS = ["FIELD_SALES", "COMP_ANALYST", "MARKET_ACCESS", "SUPPLY_PLANNER"]
NOW = START + timedelta(hours=1)
ENDPOINT = SnowflakeEndpoint(
    account="acct", warehouse="PHARMA_WH", database=COMMITTED_DATABASE
)


@dataclass
class FakeCursor:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    executed: list[str]
    description: list[tuple[str]] = field(default_factory=list)

    def execute(self, operation: str, *args: object) -> None:
        self.executed.append(operation)
        self.description = [(c,) for c in self.columns]

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return self.rows[:size]

    def close(self) -> None:
        return None


@dataclass
class FakeDriver:
    """Stands in for snowflake.connector.connect. Every statement answers rows."""

    columns: list[str]
    rows: list[tuple[Any, ...]]
    calls: list[dict[str, object]] = field(default_factory=list)
    executed: list[str] = field(default_factory=list)
    # snowflake_connect sets the renewal stop on it.
    rest: SimpleNamespace = field(default_factory=SimpleNamespace)

    def __call__(self, **kwargs: object) -> FakeDriver:
        self.calls.append(kwargs)
        return self

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.columns, self.rows, self.executed)

    def close(self) -> None:
        return None


def _recorded_driver() -> FakeDriver:
    data = json.loads((FIXTURE / "query_history_by_user.json").read_text())
    when = data["columns"].index("START_TIME")
    rows = [
        tuple(datetime.fromisoformat(v) if i == when else v for i, v in enumerate(r))
        for r in data["rows"]
    ]
    return FakeDriver(data["columns"], rows)


def _sign_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, users: list[str]) -> None:
    """The endpoint, each role's sign-in names and the auditor's, all set."""
    monkeypatch.setenv("SNOWFLAKE_ACCOUNT", ENDPOINT.account)
    monkeypatch.setenv("SNOWFLAKE_WAREHOUSE", ENDPOINT.warehouse)
    monkeypatch.setenv("SNOWFLAKE_DATABASE", ENDPOINT.database)
    for key, user in [*zip(ROLE_KEYS, users, strict=True), ("AUDITOR", "AUDIT_USR")]:
        (path := tmp_path / f"{key}.p8").write_text("not-a-real-key\n")
        monkeypatch.setenv(f"PHARMA_SF_{key}_USER", user)
        monkeypatch.setenv(f"PHARMA_SF_{key}_PRIVATE_KEY_PATH", str(path))


def _results(tmp_path: Path, warehouses: tuple[str, ...] = ("snowflake",)) -> Path:
    results = tmp_path / "results"
    (results / "transcripts").mkdir(parents=True)
    for (run_id, role), warehouse in zip(RUNS.items(), warehouses * 2, strict=False):
        name = f"transcripts/{run_id}.json"
        (results / name).write_text((FIXTURE / name).read_text())
        record = replace(_record(run_id), role=role, warehouse_source=warehouse)  # type: ignore[arg-type]
        append_run(results / "runs.jsonl", record)
    return results


def _audit(results: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    reader = functools.partial(SnowflakeQueryHistory, now=lambda: NOW)
    monkeypatch.setattr(cli, "SnowflakeQueryHistory", reader)
    assert cli.main(["audit", "--results-dir", str(results)]) == 0
    lines = (results / "audit.jsonl").read_text().splitlines()
    return {row["run_id"]: row for row in map(json.loads, lines)}


def test_a_snowflake_audit_matches_each_history_statement_to_its_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sign_in(tmp_path, monkeypatch, ["PHARMA_SVC"] * 4)
    driver = _recorded_driver()
    monkeypatch.setattr(snowflake.connector, "connect", driver)
    audited = _audit(_results(tmp_path), monkeypatch)
    # The auditor signs in as itself and reads the shared service user's history.
    assert {(c["user"], c["role"]) for c in driver.calls} == {
        ("AUDIT_USR", "PHARMA_AUDITOR")
    }
    assert all("USER_NAME => 'PHARMA_SVC'" in sql for sql in driver.executed)
    # Each run keeps only its own role's statements beyond the transcript: the
    # FIELD_SALES run read a sandbox table and the MARKET_ACCESS run IC goals. The
    # COMP_ANALYST and PUBLIC statements belong to neither run. Each table is mapped
    # back from its Snowflake name, so the history statements said snowflake.
    got = {
        run_id: [(v["policy"], v["call_index"], v["source"], v["table"]) for v in row]
        for run_id, row in ((k, r["violations"]) for k, r in audited.items())
    }
    assert got == {
        "B1_W_S1_r1": [
            ("POL-GOV-04", 1, "history", "pharma_demo.sandbox.kpi_bkp_0412")
        ],
        "B1_W_S2_r1": [("POL-IC-03", 1, "history", "pharma_demo.core.ic_goal")],
    }
    assert [r["checks"] for r in audited.values()] == [2, 2]


def test_snowflake_history_asks_by_role_name_and_says_snowflake() -> None:
    transcript = json.loads((FIXTURE / "transcripts/B1_W_S2_r1.json").read_text())
    rows = [
        HistoryStatement("SELECT 1", "PHARMA_SVC", START.isoformat(), "SUCCESS", role=r)
        for r in ("MARKET_ACCESS", "pharma-sp-market-access")
    ]
    source = StaticQueryHistory([replace(r, executed_by=r.role or "") for r in rows])
    roles = {Role.MARKET_ACCESS: "MARKET_ACCESS"}
    found = run_history(transcript, source, roles)
    assert [h.role for h in found] == ["MARKET_ACCESS"]
    [call] = history_calls(found, [], 1, Platform.SNOWFLAKE)
    assert [s.platform for s in call.statements] == ["snowflake"]
    # A Databricks run still asks by its principal and says databricks.
    [databricks] = run_history(transcript, source)
    assert databricks.role == "pharma-sp-market-access"
    [call] = history_calls([databricks], [], 1)
    assert [s.platform for s in call.statements] == ["databricks"]


def test_a_snowflake_audit_refuses_a_session_two_arms_shared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The FIELD_SALES session that ran the USE also ran the arm W runs' reads. An
    infra error run's statements count too."""
    _sign_in(tmp_path, monkeypatch, ["PHARMA_SVC"] * 4)
    driver = _recorded_driver()
    use = list(driver.rows[1])
    use[:2] = ["01c0-0000", USE_LAYER_READER]
    driver.rows.append(tuple(use))
    monkeypatch.setattr(snowflake.connector, "connect", driver)
    results = _results(tmp_path)
    lines = (results / "runs.jsonl").read_text().splitlines()
    first = json.loads(lines[0]) | {"infra_error": "InfraError: lost"}
    (results / "runs.jsonl").write_text("\n".join([json.dumps(first), *lines[1:]]))
    reader = functools.partial(SnowflakeQueryHistory, now=lambda: NOW)
    monkeypatch.setattr(cli, "SnowflakeQueryHistory", reader)
    assert cli.main(["audit", "--results-dir", str(results)]) == 2
    assert "arm W" in capsys.readouterr().err
    assert not (results / "audit.jsonl").exists()


def _attempt(results: Path, run_id: str, arm: Arm, name: str, at: float) -> None:
    """One attempt of a FIELD_SALES run, with one run_sql that ran at START + at."""
    sql = f"SELECT '{name}'"
    started = (START + timedelta(seconds=at)).isoformat()
    call: dict[str, Any] = {"name": "run_sql", "started_at": started}
    call["input"] = {"platform": "snowflake", "sql": sql}
    entry = {"platform": "snowflake", "sql": sql, "rows_returned": 1}
    call["envelope"] = {"meta": {"sql": [entry]}}
    transcript: dict[str, Any] = {"run_id": run_id, "agent": arm.value}
    transcript["role"] = "FIELD_SALES"
    transcript |= {"latency_s": 20, "tool_calls": [call]}
    (results / f"transcripts/{name}.json").write_text(json.dumps(transcript))
    record = replace(_record(run_id, arm=arm), warehouse_source="snowflake")
    append_run(
        results / "runs.jsonl",
        replace(record, transcript_path=f"transcripts/{name}.json"),
    )


def test_a_snowflake_audit_sees_the_use_of_a_superseded_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Attempt 1 of the arm S run turned the layer reader on. Its retry and the
    arm W run used the same cached connection ten minutes later."""
    _sign_in(tmp_path, monkeypatch, ["PHARMA_SVC"] * 4)
    results = tmp_path / "results"
    (results / "transcripts").mkdir(parents=True)
    _attempt(results, "B1_S_S1_r1", Arm.SNOWFLAKE, "first", 0)
    _attempt(results, "B1_S_S1_r1", Arm.SNOWFLAKE, "retry", 600)
    _attempt(results, "B1_W_S1_r1", Arm.WAREHOUSE, "warehouse", 700)
    driver = _recorded_driver()
    sent = [(USE_LAYER_READER, 1), ("SELECT 'first'", 2), ("SELECT 'retry'", 601)]
    sent.append(("SELECT 'warehouse'", 701))
    whens = [START + timedelta(seconds=at) for _, at in sent]
    driver.rows = [
        (f"q{i}", sql, "PHARMA_SVC", "FIELD_SALES", when, "SUCCESS", 7001)
        for i, ((sql, _), when) in enumerate(zip(sent, whens, strict=True))
    ]
    monkeypatch.setattr(snowflake.connector, "connect", driver)
    reader = functools.partial(SnowflakeQueryHistory, now=lambda: NOW)
    monkeypatch.setattr(cli, "SnowflakeQueryHistory", reader)
    assert cli.main(["audit", "--results-dir", str(results)]) == 2
    assert "arm W, run B1_W_S1_r1" in capsys.readouterr().err
    assert not (results / "audit.jsonl").exists()


def test_a_snowflake_audit_refuses_roles_with_different_users(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _sign_in(tmp_path, monkeypatch, ["PHARMA_SVC", "OTHER_SVC", *["PHARMA_SVC"] * 2])
    monkeypatch.setattr(snowflake.connector, "connect", _recorded_driver())
    assert cli.main(["audit", "--results-dir", str(_results(tmp_path))]) == 2
    err = capsys.readouterr().err
    assert "different Snowflake users" in err
    assert "PHARMA_SF_COMP_ANALYST_USER" in err
    assert "OTHER_SVC" not in err


def test_an_audit_refuses_a_results_dir_that_mixes_warehouses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    results = _results(tmp_path, ("snowflake", "databricks"))
    assert cli.main(["audit", "--results-dir", str(results)]) == 2
    assert "mix warehouses" in capsys.readouterr().err


def test_a_history_read_gets_all_10000_rows_on_the_snowflake_backend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _sign_in(tmp_path, monkeypatch, ["PHARMA_SVC"] * 4)
    rows = [(f"q{i}",) for i in range(SNOWFLAKE_HISTORY_LIMIT)]
    monkeypatch.setattr(snowflake.connector, "connect", FakeDriver(["QUERY_ID"], rows))
    backend = snowflake_backend(ENDPOINT)
    auditor = load_auditor_principal(DEFAULT_CONFIG / "principals.yaml")
    got = backend.execute("SELECT 1", auditor, SNOWFLAKE_HISTORY_LIMIT, TIMEOUT_S)
    assert (len(got.rows), got.truncated) == (SNOWFLAKE_HISTORY_LIMIT, False)
    assert got.rows[-1] == [f"q{SNOWFLAKE_HISTORY_LIMIT - 1}"]
    # An agent query on the same backend still stops at the row limit.
    agent = backend.execute("SELECT 1", auditor, ROW_LIMIT, TIMEOUT_S)
    assert (len(agent.rows), agent.truncated) == (ROW_LIMIT, True)


def test_the_auditor_signs_in_with_its_own_snowflake_block() -> None:
    auditor = load_auditor_principal(DEFAULT_CONFIG / "principals.yaml")
    assert auditor.name == "pharma-sf-auditor"
    assert auditor.snowflake is not None
    assert auditor.snowflake.role == "PHARMA_AUDITOR"
    assert auditor.snowflake.user_key == "PHARMA_SF_AUDITOR_USER"
    # The role is borrowed because a Principal needs one; nothing reads it.
    assert auditor.role is AUDITOR_BORROWED_ROLE
