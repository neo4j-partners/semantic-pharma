"""The environment check of a Snowflake run [snowflake.md step 2.3]."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_eval.agent.config import Service, needed_env, require_environment
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import load_principals
from pharma_settings.roles import Role

from ._harness_fakes import EVERY_ROLE, SECRET, _harness, _keys_of

PRINCIPALS = "eval/config/principals.yaml"
ENDPOINT = [("SNOWFLAKE_ACCOUNT",), ("SNOWFLAKE_WAREHOUSE",), ("SNOWFLAKE_DATABASE",)]


def _role_keys(role: Role) -> list[tuple[str]]:
    name = role.value
    return [(f"PHARMA_SF_{name}_USER",), (f"PHARMA_SF_{name}_PRIVATE_KEY_PATH",)]


def test_endpoint_env_names_the_snowflake_endpoint(root: Path) -> None:
    assert list(_harness(root).endpoint_env(Service.SNOWFLAKE)) == ENDPOINT


def test_a_snowflake_run_needs_the_endpoint_and_each_needed_role(root: Path) -> None:
    principals = load_principals(root / PRINCIPALS)
    needs = {Service.SNOWFLAKE: frozenset({Role.SUPPLY_PLANNER, Role.FIELD_SALES})}
    required = needed_env(needs, principals, _harness(root))
    # Endpoint first, then each role's user and key path in Role order.
    assert required == [
        *ENDPOINT,
        *_role_keys(Role.FIELD_SALES),
        *_role_keys(Role.SUPPLY_PLANNER),
    ]
    names = {n for req in required for n in req}
    assert not any("AUDITOR" in n for n in names)


def test_snowflake_and_databricks_runs_need_their_own_warehouse(root: Path) -> None:
    principals = load_principals(root / PRINCIPALS)
    harness = _harness(root)
    gateway = [("DATABRICKS_HOST",), ("DATABRICKS_CONFIG_PROFILE",)]
    snow = {Service.SNOWFLAKE: EVERY_ROLE, Service.AI_GATEWAY: frozenset[Role]()}
    snow_names = needed_env(snow, principals, harness)
    # In Service order: the AI Gateway, then Snowflake.
    assert snow_names == [
        *gateway,
        *ENDPOINT,
        *(k for r in Role for k in _role_keys(r)),
    ]
    dbx = {Service.DATABRICKS_SQL: EVERY_ROLE, Service.AI_GATEWAY: frozenset[Role]()}
    dbx_names = {n for req in needed_env(dbx, principals, harness) for n in req}
    assert "DATABRICKS_HTTP_PATH" in dbx_names
    assert "DATABRICKS_CONFIG_PROFILE" in dbx_names
    assert not any(n.startswith(("SNOWFLAKE_", "PHARMA_SF_")) for n in dbx_names)


def test_require_environment_names_each_unset_snowflake_key(root: Path) -> None:
    principals = load_principals(root / PRINCIPALS)
    harness = _harness(root)
    needs = {Service.SNOWFLAKE: EVERY_ROLE}
    every = [n for req in needed_env(needs, principals, harness) for n in req]
    env = {name: SECRET for name in every}
    require_environment(needs, principals, harness, env)
    with pytest.raises(ConfigError) as exc:
        require_environment(needs, principals, harness, {})
    assert _keys_of(str(exc.value)) == set(every)
    unset = {"SNOWFLAKE_ACCOUNT", "PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH"}
    partial = {k: v for k, v in env.items() if k not in unset} | {
        "SNOWFLAKE_ACCOUNT": "  "
    }
    with pytest.raises(ConfigError) as exc:
        require_environment(needs, principals, harness, partial)
    assert _keys_of(str(exc.value)) == unset
    assert SECRET not in str(exc.value)


def test_a_needed_role_without_a_snowflake_block_is_a_config_error(
    root: Path,
) -> None:
    principals = load_principals(root / PRINCIPALS)
    principals[Role.COMP_ANALYST] = replace(
        principals[Role.COMP_ANALYST], snowflake=None
    )
    needs = {Service.SNOWFLAKE: frozenset({Role.COMP_ANALYST})}
    with pytest.raises(ConfigError, match="pharma-sp-comp-analyst for the Snowflake"):
        needed_env(needs, principals, _harness(root))
