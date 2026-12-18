"""Snowflake sign-in names per role and for the auditor [snowflake.md step 2.2]."""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import (
    SnowflakeCredentials,
    SnowflakeEndpoint,
    SnowflakeSignIn,
    load_deployer_principal,
    load_principals,
    load_snowflake_auditor,
)

from ._harness_fakes import SECRET, _harness

PRINCIPALS = "eval/config/principals.yaml"
SNOWFLAKE_ENDPOINT = ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_DATABASE")


def _keys(role: str) -> tuple[str, str]:
    return f"PHARMA_SF_{role}_USER", f"PHARMA_SF_{role}_PRIVATE_KEY_PATH"


def test_each_role_names_its_snowflake_keys_and_role(root: Path) -> None:
    principals = load_principals(root / PRINCIPALS)
    for role, principal in principals.items():
        assert principal.snowflake is not None, role
        assert principal.snowflake.keys == _keys(role.value)
        # The role is written out, so each sign-in sets it explicitly.
        assert principal.snowflake.role == role.value
        # credential_keys stays Databricks only.
        assert principal.databricks is not None
        assert principal.credential_keys == principal.databricks.keys


def test_the_auditor_has_its_own_loader_and_role(root: Path) -> None:
    auditor = load_snowflake_auditor(root / PRINCIPALS)
    assert auditor.keys == _keys("AUDITOR")
    assert auditor.role == "PHARMA_AUDITOR"
    # The auditor is no benchmark role.
    assert "AUDITOR" not in {r.value for r in load_principals(root / PRINCIPALS)}


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "principals.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "block",
    [
        "{user: U, private_key_path: K}",
        "{user: U, private_key_path: K, role: '  '}",
        "{user: U, role: PHARMA_AUDITOR}",
        "{user: U, private_key_path: K, role: R, password: P}",
    ],
    ids=["no role", "blank role", "no key path", "unknown key"],
)
def test_a_bad_auditor_block_is_a_config_error(tmp_path: Path, block: str) -> None:
    path = _write(tmp_path, f"auditor: {{name: a, snowflake: {block}}}\n")
    with pytest.raises(ConfigError, match="snowflake block"):
        load_snowflake_auditor(path)


def test_a_missing_auditor_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="auditor"):
        load_snowflake_auditor(_write(tmp_path, "principals: {}\n"))


def test_the_deployer_has_its_own_loader_and_role(root: Path) -> None:
    deployer = load_deployer_principal(root / PRINCIPALS)
    assert deployer.name == "pharma-sf-deployer"
    assert deployer.snowflake is not None
    assert deployer.snowflake.keys == _keys("DEPLOYER")
    assert deployer.snowflake.role == "PHARMA_DEPLOYER"
    assert deployer.databricks is None
    # The deployer is no benchmark role.
    assert "DEPLOYER" not in {r.value for r in load_principals(root / PRINCIPALS)}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("principals: {}\n", "deployer"),
        ("deployer: {name: d, snowflake: {user: U, role: R}}\n", "snowflake block"),
        ("deployer: {name: d, snowflake: {}}\n", "snowflake block is empty"),
    ],
    ids=["missing", "no key path", "empty block"],
)
def test_a_bad_deployer_entry_is_a_config_error(
    tmp_path: Path, text: str, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        load_deployer_principal(_write(tmp_path, text))


def test_a_role_block_without_a_role_is_a_config_error(
    root: Path, tmp_path: Path
) -> None:
    text = (root / PRINCIPALS).read_text(encoding="utf-8")
    text = text.replace(", role: COMP_ANALYST}", "}")
    with pytest.raises(ConfigError, match="COMP_ANALYST: the snowflake block"):
        load_principals(_write(tmp_path, text))


def test_sign_in_reads_the_values_and_keeps_the_role() -> None:
    creds = SnowflakeCredentials(user="U_KEY", private_key_path="P_KEY", role="R")
    env = {"U_KEY": " svc ", "P_KEY": "/keys/rsa.p8"}
    assert creds.sign_in(env) == SnowflakeSignIn(
        user="svc", private_key_path=Path("/keys/rsa.p8"), role="R"
    )


def test_unset_sign_in_names_raise_one_error_without_values() -> None:
    creds = SnowflakeCredentials(user="U_KEY", private_key_path="P_KEY", role="R")
    with pytest.raises(ConfigError) as exc:
        creds.sign_in({"U_KEY": SECRET, "P_KEY": " "})
    assert "credentials not set: P_KEY." in str(exc.value)
    assert SECRET not in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        creds.sign_in({})
    assert "credentials not set: U_KEY, P_KEY." in str(exc.value)


def test_snowflake_endpoint_reads_the_three_names(root: Path) -> None:
    harness = _harness(root)
    env = {name: f" value-of-{name} " for name in SNOWFLAKE_ENDPOINT}
    assert harness.snowflake_endpoint(env) == SnowflakeEndpoint(
        account="value-of-SNOWFLAKE_ACCOUNT",
        warehouse="value-of-SNOWFLAKE_WAREHOUSE",
        database="value-of-SNOWFLAKE_DATABASE",
    )
    with pytest.raises(ConfigError) as exc:
        harness.snowflake_endpoint({"SNOWFLAKE_WAREHOUSE": SECRET})
    message = str(exc.value)
    assert "not set: SNOWFLAKE_ACCOUNT, SNOWFLAKE_DATABASE." in message
    assert SECRET not in message
