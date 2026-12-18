"""``pharma-infra env migrate|check`` over a temporary secrets dir and .env."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from pharma_infra import cli, env
from pharma_infra.core.context import InfraConfigError
from pharma_settings import read_env_file

DATABRICKS_CFG = """\
[role_field_sales]
host = https://adb-1.azuredatabricks.net/
client_id = dbx-fs
client_secret = dbx-fs-secret

[role_comp_analyst]
host = https://adb-1.azuredatabricks.net/
client_id = dbx-ca
client_secret = dbx-ca-secret
"""


@pytest.fixture
def secrets(tmp_path: Path) -> Path:
    folder = tmp_path / "secrets"
    folder.mkdir()
    (folder / "databrickscfg").write_text(DATABRICKS_CFG)
    (folder / "fabric_principals.env").write_text(
        "AZURE_TENANT_ID=tenant-1\n"
        "PHARMA_FABRIC_FIELD_SALES_CLIENT_ID=fab-fs\n"
        "PHARMA_FABRIC_FIELD_SALES_CLIENT_SECRET=fab-fs-secret\n"
        "UNRELATED=skip\n"
    )
    (folder / "aura.env").write_text(
        "AURA_INSTANCE_ID=inst-1\nNEO4J_URI=neo4j+s://inst-1.databases.neo4j.io\n"
        "NEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=aura-pw\n"
    )
    return folder


def test_migrate_copies_every_old_file(make_ctx, secrets, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert env.migrate(make_ctx(), secrets, overwrite=False) == 0
    values = read_env_file(tmp_path / ".env")
    assert values["PHARMA_DBX_FIELD_SALES_CLIENT_ID"] == "dbx-fs"
    assert values["PHARMA_DBX_COMP_ANALYST_CLIENT_SECRET"] == "dbx-ca-secret"
    assert values["DATABRICKS_HOST"] == "https://adb-1.azuredatabricks.net/"
    assert values["PHARMA_FABRIC_FIELD_SALES_CLIENT_SECRET"] == "fab-fs-secret"
    assert values["NEO4J_PASSWORD"] == "aura-pw"
    assert "UNRELATED" not in values
    assert (secrets / "aura.env").exists()
    captured = capsys.readouterr()
    assert "secret" not in captured.out
    assert "-secret" not in captured.err and "aura-pw" not in captured.err


def test_migrate_keeps_existing_values(make_ctx, secrets, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".env").write_text(
        "NEO4J_URI=bolt://127.0.0.1:47687\nNEO4J_PASSWORD=local-pw\n"
        "DATABRICKS_HOST=https://adb-2.azuredatabricks.net\n"
    )
    env.migrate(make_ctx(), secrets, overwrite=False)
    values = read_env_file(tmp_path / ".env")
    assert values["NEO4J_URI"] == "bolt://127.0.0.1:47687"
    assert values["NEO4J_PASSWORD"] == "local-pw"
    assert values["DATABRICKS_HOST"] == "https://adb-2.azuredatabricks.net"
    assert values["AURA_INSTANCE_ID"] == "inst-1"
    err = capsys.readouterr().err
    assert "Kept the values already in .env for: NEO4J_PASSWORD, NEO4J_URI" in err
    assert "differs from the role profiles' host" in err


def test_migrate_overwrite_replaces_values(make_ctx, secrets, tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".env").write_text("NEO4J_PASSWORD=local-pw\n")
    env.migrate(make_ctx(), secrets, overwrite=True)
    assert read_env_file(tmp_path / ".env")["NEO4J_PASSWORD"] == "aura-pw"


def test_migrate_warns_for_a_missing_role_profile(make_ctx, secrets, capsys) -> None:  # type: ignore[no-untyped-def]
    env.migrate(make_ctx(), secrets, overwrite=False)
    err = capsys.readouterr().err
    assert "databrickscfg has no [role_field_sales] profile" not in err
    assert "databrickscfg has no [role_" in err


def test_migrate_refuses_a_malformed_databrickscfg(make_ctx, secrets, tmp_path) -> None:  # type: ignore[no-untyped-def]
    (secrets / "databrickscfg").write_text("client_id = no-section\n")
    with pytest.raises(InfraConfigError, match="cannot parse"):
        env.migrate(make_ctx(), secrets, overwrite=False)
    assert not (tmp_path / ".env").exists()


def test_migrate_dry_run_writes_nothing(make_ctx, secrets, tmp_path) -> None:  # type: ignore[no-untyped-def]
    env.migrate(make_ctx(dry_run=True), secrets, overwrite=False)
    assert not (tmp_path / ".env").exists()


def test_check_passes_a_private_file(make_ctx, shell, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".env").write_text("A=a\n")
    (tmp_path / ".env").chmod(0o600)
    ctx = make_ctx({"A": "shell", "PHARMA_SECRETS_DIR": str(tmp_path / "none")})
    assert env.check(ctx) == 0
    out = capsys.readouterr().out
    assert "The shell overrides these .env names: A" in out
    assert "shell" not in out.replace("The shell overrides", "")
    # The check makes no git call, so a .env outside the repo passes.
    assert not shell.ran("git")


def test_check_fails_a_loose_file(make_ctx, tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".env").write_text("A=a\n")
    (tmp_path / ".env").chmod(0o644)
    assert env.check(make_ctx({"PHARMA_SECRETS_DIR": str(tmp_path)})) == 1


def test_check_fails_a_missing_file(make_ctx) -> None:  # type: ignore[no-untyped-def]
    assert env.check(make_ctx()) == 1


TODAY = date(2027, 2, 8)
EXPIRES = "PHARMA_DBX_FIELD_SALES_SECRET_EXPIRES"


def _check_expiry(make_ctx, shell, tmp_path, expires: str) -> int:  # type: ignore[no-untyped-def]
    """Run check over a private .env with FIELD_SALES's secret set."""
    (tmp_path / ".env").write_text(
        f"PHARMA_DBX_FIELD_SALES_CLIENT_SECRET=fs-secret\n{EXPIRES}={expires}\n"
    )
    (tmp_path / ".env").chmod(0o600)
    ctx = make_ctx({"PHARMA_SECRETS_DIR": str(tmp_path / "none")})
    return env.check(ctx, today=TODAY)


def test_check_passes_a_secret_far_from_expiry(  # type: ignore[no-untyped-def]
    make_ctx, shell, tmp_path, capsys
) -> None:
    assert _check_expiry(make_ctx, shell, tmp_path, "2027-02-23") == 0
    out = capsys.readouterr().out
    assert f"RESULT PASS: {EXPIRES}: the secret expires in 15 days" in out
    assert "fs-secret" not in out


@pytest.mark.parametrize(
    ("expires", "left"), [("2027-02-22", "14 days"), ("2027-02-09", "1 day")]
)
def test_check_warns_near_expiry(  # type: ignore[no-untyped-def]
    make_ctx, shell, tmp_path, capsys, expires, left
) -> None:
    assert _check_expiry(make_ctx, shell, tmp_path, expires) == 0
    out = capsys.readouterr().out
    assert f"RESULT WARN: {EXPIRES}: the secret expires in {left}. Empty " in out
    assert "fs-secret" not in out


def test_check_fails_an_expired_secret(make_ctx, shell, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert _check_expiry(make_ctx, shell, tmp_path, "2027-02-05") == 1
    out = capsys.readouterr().out
    assert f"RESULT FAIL: {EXPIRES}: the secret expired 3 days ago. Empty " in out


@pytest.mark.parametrize("expires", ["2027-02-30", "2027-2-22", "20270222", "soon"])
def test_check_fails_a_malformed_expiry(  # type: ignore[no-untyped-def]
    make_ctx, shell, tmp_path, capsys, expires
) -> None:
    assert _check_expiry(make_ctx, shell, tmp_path, expires) == 1
    out = capsys.readouterr().out
    assert f"RESULT FAIL: {EXPIRES} is not a date in YYYY-MM-DD form or never." in out
    assert expires not in out


def test_check_fails_a_secret_that_expires_today(  # type: ignore[no-untyped-def]
    make_ctx, shell, tmp_path, capsys
) -> None:
    assert _check_expiry(make_ctx, shell, tmp_path, TODAY.isoformat()) == 1
    out = capsys.readouterr().out
    assert f"RESULT FAIL: {EXPIRES}: the secret expires today. Empty " in out


def test_check_lists_an_empty_expiry(make_ctx, shell, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert _check_expiry(make_ctx, shell, tmp_path, "") == 0
    out = capsys.readouterr().out
    assert (
        f"RESULT INFO: {EXPIRES} is empty. Run pharma-infra databricks principals "
        "create to fill it." in out
    )


def test_check_lists_a_secret_that_never_expires(  # type: ignore[no-untyped-def]
    make_ctx, shell, tmp_path, capsys
) -> None:
    assert _check_expiry(make_ctx, shell, tmp_path, "never") == 0
    out = capsys.readouterr().out
    assert f"RESULT INFO: {EXPIRES}: the secret never expires." in out


def test_check_skips_a_role_with_no_secret(make_ctx, shell, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    """Only FIELD_SALES has a secret, so no other role's expiry is reported."""
    assert _check_expiry(make_ctx, shell, tmp_path, "2027-03-01") == 0
    out = capsys.readouterr().out
    expiry_lines = [line for line in out.splitlines() if "_SECRET_EXPIRES:" in line]
    assert expiry_lines == [f"RESULT PASS: {EXPIRES}: the secret expires in 21 days"]


FABRIC_EXPIRES = "PHARMA_FABRIC_FIELD_SALES_SECRET_EXPIRES"
FABRIC_SECRET = "PHARMA_FABRIC_FIELD_SALES_CLIENT_SECRET"


def _check_fabric_expiry(make_ctx, tmp_path, expires: str) -> int:  # type: ignore[no-untyped-def]
    """Run check over a private .env with FIELD_SALES's Fabric secret set."""
    (tmp_path / ".env").write_text(
        f"{FABRIC_SECRET}=fabric-secret\n{FABRIC_EXPIRES}={expires}\n"
    )
    (tmp_path / ".env").chmod(0o600)
    ctx = make_ctx({"PHARMA_SECRETS_DIR": str(tmp_path / "none")})
    return env.check(ctx, today=TODAY)


def test_check_passes_a_fabric_secret_far_from_expiry(  # type: ignore[no-untyped-def]
    make_ctx, tmp_path, capsys
) -> None:
    assert _check_fabric_expiry(make_ctx, tmp_path, "2027-02-23") == 0
    out = capsys.readouterr().out
    assert f"RESULT PASS: {FABRIC_EXPIRES}: the secret expires in 15 days" in out
    assert "fabric-secret" not in out


def test_check_warns_before_a_fabric_secret_expires(  # type: ignore[no-untyped-def]
    make_ctx, tmp_path, capsys
) -> None:
    assert _check_fabric_expiry(make_ctx, tmp_path, "2027-02-22") == 0
    out = capsys.readouterr().out
    assert (
        f"RESULT WARN: {FABRIC_EXPIRES}: the secret expires in 14 days. Empty "
        f"{FABRIC_SECRET} in .env and run pharma-infra fabric principals create "
        "for a new secret." in out
    )
    assert "fabric-secret" not in out


def test_check_fails_an_expired_fabric_secret(make_ctx, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert _check_fabric_expiry(make_ctx, tmp_path, "2027-02-05") == 1
    out = capsys.readouterr().out
    assert (
        f"RESULT FAIL: {FABRIC_EXPIRES}: the secret expired 3 days ago. Run "
        "pharma-infra fabric principals create for a new secret." in out
    )


def test_check_fails_a_fabric_secret_that_never_expires(  # type: ignore[no-untyped-def]
    make_ctx, tmp_path, capsys
) -> None:
    """An Entra secret always has an end date, and create would replace this one."""
    assert _check_fabric_expiry(make_ctx, tmp_path, "never") == 1
    out = capsys.readouterr().out
    assert f"RESULT FAIL: {FABRIC_EXPIRES} is not a date in YYYY-MM-DD form." in out


def test_check_fails_a_malformed_fabric_expiry(make_ctx, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert _check_fabric_expiry(make_ctx, tmp_path, "soon") == 1
    out = capsys.readouterr().out
    assert f"RESULT FAIL: {FABRIC_EXPIRES} is not a date in YYYY-MM-DD form" in out


def test_check_lists_an_empty_fabric_expiry(make_ctx, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert _check_fabric_expiry(make_ctx, tmp_path, "") == 0
    out = capsys.readouterr().out
    assert (
        f"RESULT INFO: {FABRIC_EXPIRES} is empty. Run pharma-infra fabric "
        "principals create to fill it." in out
    )


def test_cli_parses_env() -> None:
    args = cli.build_parser().parse_args(["env", "migrate", "--from", "/x"])
    assert (args.command, args.source) == ("migrate", Path("/x"))
