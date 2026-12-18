"""Harness credential setup and question file checks."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from pharma_eval.agent import cli
from pharma_eval.agent.base_tools import TableCatalog
from pharma_eval.agent.config import DatabricksEndpoint, load_harness_config
from pharma_eval.agent.registry import ToolError
from pharma_eval.agent.sql_backends import (
    databricks_backend,
)
from pharma_eval.questions import load_questions
from pharma_eval.warehouse.config import ConfigError, normalize_host
from pharma_eval.warehouse.principals import (
    DATABRICKS_AUTH_TYPE,
    DatabricksCredentials,
    Principal,
    load_principals,
)
from pharma_settings.roles import Role

from ._harness_fakes import HOST, SECRET
from ._harness_fakes import offline_sdk as offline_sdk


def test_principals_yaml_names_env_keys(root: Path) -> None:
    principals = load_principals(root / "eval/config/principals.yaml")
    assert set(principals) == set(Role)
    for role, p in principals.items():
        assert p.databricks == DatabricksCredentials(
            f"PHARMA_DBX_{role.value}_CLIENT_ID",
            f"PHARMA_DBX_{role.value}_CLIENT_SECRET",
        )
        assert p.credential_keys == p.databricks.keys


def test_principals_yaml_rejects_a_partial_block(tmp_path: Path) -> None:
    path = tmp_path / "principals.yaml"
    path.write_text(
        "principals:\n  FIELD_SALES:\n    name: sp\n    databricks: {client_id: ID}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="needs client_id and client_secret"):
        load_principals(path)


def test_databricks_sdk_config_from_env(offline_sdk: Path) -> None:
    creds = DatabricksCredentials("ROLE_ID", "ROLE_SECRET")
    env = {"ROLE_ID": "0000-app-id", "ROLE_SECRET": SECRET, "DATABRICKS_HOST": HOST}
    config = creds.sdk_config(env=env)
    assert config.host == HOST
    assert config.client_id == "0000-app-id"
    assert config.client_secret == SECRET
    assert config.auth_type == DATABRICKS_AUTH_TYPE == "oauth-m2m"
    assert creds.sdk_config("https://other.azuredatabricks.net", env).host == (
        "https://other.azuredatabricks.net"
    )
    assert creds.client_id({"ROLE_ID": " 0000-app-id\n"}) == "0000-app-id"


def test_role_config_ignores_an_exported_admin_profile(
    offline_sdk: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from databricks.sdk.core import Config

    offline_sdk.write_text(
        f"[admin]\nhost = https://admin.azuredatabricks.net\ntoken = {SECRET}-pat\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", "admin")
    monkeypatch.setenv("DATABRICKS_TOKEN", f"{SECRET}-token")
    env = {"ROLE_ID": "0000-app-id", "ROLE_SECRET": SECRET}
    # The control: without auth_type, the exported profile breaks a role config.
    with pytest.raises(ValueError, match="more than one authorization method"):
        Config(host=HOST, client_id="0000-app-id", client_secret=SECRET)
    config = DatabricksCredentials("ROLE_ID", "ROLE_SECRET").sdk_config(HOST, env)
    assert config.auth_type == "oauth-m2m"
    assert config.host == HOST
    assert config.client_id == "0000-app-id"


def test_a_databricks_config_takes_the_given_retry_clock(offline_sdk: Path) -> None:
    from databricks.sdk.clock import RealClock

    env = {"ROLE_ID": "0000-app-id", "ROLE_SECRET": SECRET}
    creds = DatabricksCredentials("ROLE_ID", "ROLE_SECRET")
    clock = RealClock()
    assert creds.sdk_config(HOST, env, clock=clock).clock is clock
    assert isinstance(creds.sdk_config(HOST, env).clock, RealClock)


def test_databricks_config_errors_hide_the_sdk_config_dump(
    offline_sdk: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import databricks.sdk.core

    def refuses(**kwargs: Any) -> Any:
        raise ValueError(
            "validate: more than one authorization method configured: oauth and pat."
            f" Config: host={HOST}, client_id=0000-app-id, profile=admin"
        )

    monkeypatch.setattr(databricks.sdk.core, "Config", refuses)
    env = {"ROLE_ID": "0000-app-id", "ROLE_SECRET": SECRET}
    with pytest.raises(ConfigError) as exc:
        DatabricksCredentials("ROLE_ID", "ROLE_SECRET").sdk_config(HOST, env)
    message = str(exc.value)
    assert message == (
        "Databricks config for ROLE_ID: validate: more than one authorization"
        " method configured: oauth and pat."
    )


def test_databricks_backend_pins_the_data_catalog(
    offline_sdk: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import databricks.sql

    seen: dict[str, Any] = {}

    def connect(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return SimpleNamespace()

    monkeypatch.setattr(databricks.sql, "connect", connect)
    monkeypatch.setenv("ROLE_ID", "0000-app-id")
    monkeypatch.setenv("ROLE_SECRET", SECRET)
    principal = Principal(
        role=Role.FIELD_SALES,
        name="sp-field-sales",
        databricks=DatabricksCredentials("ROLE_ID", "ROLE_SECRET"),
    )
    endpoint = DatabricksEndpoint("adb-1.azuredatabricks.net", "/sql/1.0/warehouses/w")
    databricks_backend(endpoint).connect(principal, 60)
    assert seen["catalog"] == "pharma_demo"
    assert seen["session_configuration"] == {"STATEMENT_TIMEOUT": "60"}


def test_missing_databricks_keys_are_named_without_values(offline_sdk: Path) -> None:
    creds = DatabricksCredentials("ROLE_ID", "ROLE_SECRET")
    with pytest.raises(ConfigError) as exc:
        creds.sdk_config(env={"ROLE_SECRET": SECRET, "ROLE_ID": "  "})
    message = str(exc.value)
    assert "ROLE_ID, DATABRICKS_HOST" in message
    assert "ROLE_SECRET" not in message
    assert SECRET not in message
    assert ".env.sample" in message
    with pytest.raises(ConfigError, match="credentials not set: ROLE_ID"):
        creds.client_id({})


@pytest.mark.parametrize(
    "value",
    [
        "adb-1.azuredatabricks.net",
        "https://adb-1.azuredatabricks.net",
        "https://adb-1.azuredatabricks.net/",
        " HTTPS://adb-1.azuredatabricks.net ",
    ],
)
def test_normalize_host(value: str) -> None:
    assert normalize_host(value) == "adb-1.azuredatabricks.net"


def test_normalize_host_rejects_paths() -> None:
    with pytest.raises(ConfigError):
        normalize_host("https://adb-1.azuredatabricks.net/sql/1.0")


def test_http_path_falls_back_to_warehouse_id(root: Path) -> None:
    harness = load_harness_config(root / "eval/config/harness.yaml")
    host = "https://adb-1.azuredatabricks.net/"
    built = harness.databricks_endpoint(
        {"DATABRICKS_HOST": host, "DATABRICKS_WAREHOUSE_ID": "abc123"}
    )
    assert built.http_path == "/sql/1.0/warehouses/abc123"
    assert built.url == "https://adb-1.azuredatabricks.net"
    given = harness.databricks_endpoint(
        {
            "DATABRICKS_HOST": host,
            "DATABRICKS_HTTP_PATH": "/sql/1.0/warehouses/xyz",
            "DATABRICKS_WAREHOUSE_ID": "abc123",
        }
    )
    assert given.http_path == "/sql/1.0/warehouses/xyz"
    with pytest.raises(ConfigError, match="DATABRICKS_HTTP_PATH or"):
        harness.databricks_endpoint({"DATABRICKS_HOST": host})


# ------------------------------------------------------------ question files


def test_question_sets_mark_holdout_and_refuse_duplicates(root: Path) -> None:
    questions_file = root / "eval/questions/questions.yaml"
    holdout_file = root / "eval/questions/holdout.yaml"
    sets = cli.load_question_sets([questions_file], [holdout_file])
    as_of, questions = cli.merge_question_sets(sets)
    assert as_of == load_questions(questions_file).as_of
    holdout = {q.id for q in questions if q.holdout}
    assert holdout == {q.id for q in load_questions(holdout_file).questions}
    assert not any(q.holdout for q in questions if q.id not in holdout)
    with pytest.raises(ConfigError, match="more than one file"):
        cli.merge_question_sets(cli.load_question_sets([questions_file] * 2, []))


# ------------------------------------------------------------ table catalog


def test_catalog_reads_federated_and_fq_names_and_nullable() -> None:
    catalog = TableCatalog.from_dict(
        {
            "tables": [
                {
                    "fq_name": "pharma_demo.core.account",
                    "name": "account",
                    "columns": [
                        {"name": "acct_id", "type": "string", "nullable": "NO"},
                        {"name": "nm", "type": "string", "nullable": "YES"},
                    ],
                },
                {"fq_name": "pharma_demo.sandbox.account", "name": "account"},
                {
                    "federated_name": "supply_demo.dbo.bom",
                    "fq_name": "SUPPLY_DEMO.dbo.BOM",
                    "name": "BOM",
                },
            ]
        }
    )
    core = catalog.find("core.account")
    assert core.name == "pharma_demo.core.account"
    assert [c.nullable for c in core.columns] == [False, True]
    assert catalog.find("BOM").name == "supply_demo.dbo.bom"
    with pytest.raises(ToolError, match="ambiguous"):
        catalog.find("account")
