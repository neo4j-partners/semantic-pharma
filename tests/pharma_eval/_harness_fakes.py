"""Offline harness settings and credential fixtures."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from pharma_eval.agent import cli
from pharma_eval.agent.config import (
    NEO4J_KEYS,
    HarnessConfig,
    Service,
    load_harness_config,
)
from pharma_eval.warehouse.principals import Principal, load_principals
from pharma_settings.roles import Role

SECRET = "s3cr3t-value-never-logged"


# ------------------------------------------------------------ credentials


HOST = "https://adb-1.azuredatabricks.net"
# Auth settings a developer's shell may export. The SDK reads each of them.
SDK_AUTH_ENV = (
    "DATABRICKS_CONFIG_PROFILE",
    "DATABRICKS_CONFIG_FILE",
    "DATABRICKS_HOST",
    "DATABRICKS_TOKEN",
    "DATABRICKS_CLIENT_ID",
    "DATABRICKS_CLIENT_SECRET",
    "DATABRICKS_AUTH_TYPE",
)


def _role_env(principals: dict[Role, Principal]) -> dict[str, str]:
    """A value for every credential key, named after the key."""
    return {
        key: f"value-of-{key}" for p in principals.values() for key in p.credential_keys
    }


@pytest.fixture
def offline_sdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A databricks-sdk Config that builds without a network or the user's files.

    Host metadata discovery and the OIDC lookup are the only network calls a
    Config makes before its first request. The returned path is an empty
    databrickscfg the test may fill.
    """
    from databricks.sdk.config import Config
    from databricks.sdk.oauth import OidcEndpoints

    for name in SDK_AUTH_ENV:
        monkeypatch.delenv(name, raising=False)
    config_file = tmp_path / "databrickscfg"
    config_file.write_text("", encoding="utf-8")
    monkeypatch.setenv("DATABRICKS_CONFIG_FILE", str(config_file))
    monkeypatch.setattr(Config, "_resolve_host_metadata", lambda self: None)
    endpoints = OidcEndpoints(
        authorization_endpoint=f"{HOST}/oidc/v1/authorize",
        token_endpoint=f"{HOST}/oidc/v1/token",
    )
    monkeypatch.setattr(
        Config, "databricks_oidc_endpoints", property(lambda self: endpoints)
    )
    return config_file


EVERY_ROLE = frozenset(Role)
# A run never needs both warehouses, so Snowflake is left out.
EVERYTHING = dict.fromkeys(set(Service) - {Service.SNOWFLAKE}, EVERY_ROLE)
# The endpoint settings harness.yaml names, and the AI Gateway's sign-in profile,
# each with a value named after it.
ENDPOINT_NAMES = (
    "DATABRICKS_HOST",
    "DATABRICKS_HTTP_PATH",
    "DATABRICKS_WAREHOUSE_ID",
    "PHARMA_GENIE_SPACE_ID",
    "DATABRICKS_CONFIG_PROFILE",
)
ENDPOINTS = {name: f"value-of-{name}" for name in ENDPOINT_NAMES}
DBX_PATH = "DATABRICKS_HTTP_PATH or DATABRICKS_WAREHOUSE_ID"


def _keys_of(message: str) -> set[str]:
    """The names a missing_credentials_error from require_environment lists."""
    prefix = "environment variables not set: "
    assert message.startswith(prefix)
    listed = message.removeprefix(prefix).split(". ", 1)[0]
    return set(listed.split(", "))


def _harness(root: Path) -> HarnessConfig:
    return load_harness_config(root / "eval/config/harness.yaml")


QUESTIONS = Path(__file__).resolve().parents[2] / "eval/questions/questions.yaml"
PHASE: dict[str, object] = {"name": "P0", "sections": ["a"], "questions": ["Q1"]}
PHASE |= {"arms": ["W"], "seed": 7, "workers": 1, "cap_usd": 9}


def _plan(tmp_path: Path, **changes: Any) -> Path:
    plan: dict[str, object] = {"manifest": str(tmp_path / "m.json")}
    plan |= {"holdout_dir": str(tmp_path), "questions": [str(QUESTIONS)]}
    plan |= {"holdout_questions": [], "phases": [PHASE]} | changes
    (tmp_path / "plan.yaml").write_text(json.dumps(plan), encoding="utf-8")
    return tmp_path / "plan.yaml"


@pytest.fixture
def prepared_harness(root: Path, tmp_path: Path) -> HarnessConfig:
    """harness.yaml with an empty table catalog. no_credentials makes cmd_run
    load it."""
    catalog = tmp_path / "tables.json"
    catalog.write_text(json.dumps({"tables": []}), encoding="utf-8")
    return replace(_harness(root), table_catalog=str(catalog))


@pytest.fixture
def no_credentials(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    prepared_harness: HarnessConfig,
) -> dict[Role, Principal]:
    """cmd_run up to its environment check: no endpoint setting or key is set."""
    principals = load_principals(root / "eval/config/principals.yaml")
    for key in {k for p in principals.values() for k in p.credential_keys}:
        monkeypatch.delenv(key, raising=False)
    for key in (*NEO4J_KEYS, *ENDPOINT_NAMES):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(cli, "load_harness_config", lambda path: prepared_harness)
    return principals
