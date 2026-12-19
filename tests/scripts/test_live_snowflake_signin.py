"""scripts/live/snowflake_signin.py on temp files and a fake connection.

No live call."""

from __future__ import annotations

import importlib
import stat
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import snowflake.connector

REPO = Path(__file__).resolve().parents[2]
SOURCE = """\
default_connection_name = "xy12345_main"

[connections.xy12345_main]
account = "xy12345"
user = "RYAN"
authenticator = "SNOWFLAKE_JWT"
private_key_file = "/keys/rsa_key.p8"
role = "ACCOUNTADMIN"
warehouse = "COMPUTE_WH"
port = 443

[cli.logs]
save_logs = true
"""


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "snowflake_signin", raising=False)
    return importlib.import_module("snowflake_signin")


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(SOURCE)
    path.chmod(0o600)
    return path


def run_alias(script: ModuleType, config: Path) -> int:
    code: int = script.main(
        ["alias"], config=config, connections_file=config.with_name("connections.toml")
    )
    return code


def test_alias_copies_sign_in_keys_and_keeps_the_rest(
    script: ModuleType, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_alias(script, config) == 0
    new = tomllib.loads(config.read_text())
    assert new["connections"]["pharma_stage_b"] == {
        "account": "xy12345",
        "user": "RYAN",
        "authenticator": "SNOWFLAKE_JWT",
        "private_key_file": "/keys/rsa_key.p8",
        "port": 443,
    }
    old = tomllib.loads(SOURCE)
    assert new["connections"]["xy12345_main"] == old["connections"]["xy12345_main"]
    assert new["cli"] == old["cli"]
    assert new["default_connection_name"] == "xy12345_main"
    assert config.read_text().startswith(SOURCE)
    backup = config.with_name("config.toml.bak-pharma-stage-b")
    assert backup.read_text() == SOURCE
    for path in (config, backup):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    out = capsys.readouterr().out
    assert "xy12345" not in out
    assert "RYAN" not in out


def test_alias_run_twice_changes_nothing(script: ModuleType, config: Path) -> None:
    assert run_alias(script, config) == 0
    after_first = config.read_text()
    assert run_alias(script, config) == 0
    assert config.read_text() == after_first


def test_alias_with_other_values_stops(script: ModuleType, config: Path) -> None:
    config.write_text(SOURCE + '\n[connections.pharma_stage_b]\nuser = "OTHER"\n')
    before = config.read_text()
    assert run_alias(script, config) == 3
    assert config.read_text() == before


def test_connections_file_present_stops(script: ModuleType, config: Path) -> None:
    config.with_name("connections.toml").write_text("")
    assert run_alias(script, config) == 3
    assert config.read_text() == SOURCE
    assert not config.with_name("config.toml.bak-pharma-stage-b").exists()


@pytest.mark.parametrize(
    "text",
    [
        "[cli]\nx = 1\n",
        SOURCE + '\n[connections.second]\nuser = "B"\n',
        '[connections.a]\nuser = "A"\n[connections.a.inner]\nx = 1\n',
        'connections = { a = { user = "A" } }\n',
        "not toml [",
    ],
    ids=["no-table", "two-entries", "nested", "inline-table", "bad-toml"],
)
def test_unusable_config_stops_unchanged(
    script: ModuleType, config: Path, text: str
) -> None:
    config.write_text(text)
    assert run_alias(script, config) == 3
    assert config.read_text() == text


class FakeCursor:
    def __init__(self, user: str, roles: Sequence[str], fail: bool) -> None:
        self.user, self.roles, self.fail = user, roles, fail
        self.description: list[tuple[str]] | None = None
        self.rows: list[tuple[Any, ...]] = []
        self.ran: list[str] = []

    def execute(self, command: str) -> None:
        self.ran.append(command)
        if command.startswith("SELECT"):
            self.description, self.rows = [("CURRENT_USER()",)], [(self.user,)]
            return
        if self.fail:
            raise snowflake.connector.ProgrammingError(
                msg="denied on xy12345.snowflakecomputing.com", errno=3001
            )
        self.description = [("created_on",), ("role",), ("granted_to",)]
        self.rows = [("t", role, "USER") for role in self.roles]

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self._cursor, self.closed = cursor, False
        self.kwargs: dict[str, Any] = {}

    def cursor(self) -> FakeCursor:
        return self._cursor

    def close(self) -> None:
        self.closed = True


def run_roles(
    script: ModuleType,
    tmp_path: Path,
    roles: Sequence[str] = (),
    *,
    user: str = "RYAN",
    fail: bool = False,
) -> tuple[int, str, FakeConnection]:
    cursor = FakeCursor(user, roles, fail)
    connection = FakeConnection(cursor)

    def open_(**kwargs: Any) -> FakeConnection:  # noqa: ANN401
        connection.kwargs = kwargs
        return connection

    log = tmp_path / "snow" / "roles.log"
    code: int = script.main(["roles", "--log", str(log)], open_=open_)
    return code, log.read_text(), connection


def test_roles_all_held(script: ModuleType, tmp_path: Path) -> None:
    code, log, connection = run_roles(
        script,
        tmp_path,
        ["PHARMA_DEPLOYER", "USERADMIN", "SECURITYADMIN", "ACCOUNTADMIN", "PUBLIC"],
    )
    assert code == 0
    assert "outcome=ok" in log
    assert "held=PHARMA_DEPLOYER,USERADMIN,SECURITYADMIN missing=none" in log
    assert "other_roles=2" in log
    assert "charge=$0" in log
    assert log.count("\n") == 1
    assert connection.closed
    assert connection.kwargs["connection_name"] == "pharma_stage_b"
    assert connection.kwargs["warehouse"] is None
    assert connection.kwargs["external_browser_timeout"] < 120
    assert "role" not in connection.kwargs
    assert connection._cursor.ran[1] == 'SHOW GRANTS TO USER "RYAN"'


def test_roles_inherited_only_counts_as_missing(
    script: ModuleType, tmp_path: Path
) -> None:
    code, log, _ = run_roles(script, tmp_path, ["ACCOUNTADMIN", "USERADMIN"])
    assert code == 1
    assert "held=USERADMIN missing=PHARMA_DEPLOYER,SECURITYADMIN" in log


def test_refused_read_stops_without_naming_the_host(
    script: ModuleType, tmp_path: Path
) -> None:
    code, log, connection = run_roles(script, tmp_path, fail=True)
    assert code == 3
    assert "outcome=stop" in log
    assert "errno=3001" in log
    assert "xy12345" not in log
    assert connection.closed


def test_sign_in_refused_stops(script: ModuleType, tmp_path: Path) -> None:
    def open_(**kwargs: Any) -> FakeConnection:  # noqa: ANN401
        raise snowflake.connector.DatabaseError(
            msg="could not reach xy12345.snowflakecomputing.com", errno=250001
        )

    log = tmp_path / "roles.log"
    assert script.main(["roles", "--log", str(log)], open_=open_) == 3
    text = log.read_text()
    assert "sign-in refused" in text
    assert "xy12345" not in text


def test_unquotable_user_stops(script: ModuleType, tmp_path: Path) -> None:
    code, log, connection = run_roles(script, tmp_path, user='A"B')
    assert code == 3
    assert "will not quote" in log
    assert len(connection._cursor.ran) == 1
