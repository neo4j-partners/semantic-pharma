"""Environment requirements by evaluation arm and role."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_eval import bench
from pharma_eval.agent import arm_adapters, cli
from pharma_eval.agent.config import (
    NEO4J_KEYS,
    ArmConfig,
    ArmToolConfig,
    ConfigError,
    Principal,
    Service,
    load_arms_config,
    load_principals,
    require_environment,
    resolve_application_ids,
)
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm, Role

from ._harness_fakes import (
    DBX_PATH,
    ENDPOINTS,
    EVERY_ROLE,
    EVERYTHING,
    HOST,
    PHASE,
    QUESTIONS,
    SECRET,
    _harness,
    _keys_of,
    _plan,
    _role_env,
)
from ._harness_fakes import no_credentials as no_credentials
from ._harness_fakes import prepared_harness as prepared_harness


def test_require_environment_names_every_missing_key(root: Path) -> None:
    principals = load_principals(root / "eval/config/principals.yaml")
    harness = _harness(root)
    env = (
        _role_env(principals)
        | ENDPOINTS
        | {key: f"value-of-{key}" for key in NEO4J_KEYS}
    )
    require_environment(EVERYTHING, principals, harness, env)
    for key in (
        "PHARMA_DBX_FIELD_SALES_CLIENT_SECRET",
        "NEO4J_PASSWORD",
        "DATABRICKS_HOST",
    ):
        del env[key]
    with pytest.raises(ConfigError) as exc:
        require_environment(EVERYTHING, principals, harness, env)
    message = str(exc.value)
    # Each service's endpoint, then its keys, in Service order.
    assert message.startswith(
        "environment variables not set: DATABRICKS_HOST, "
        "PHARMA_DBX_FIELD_SALES_CLIENT_SECRET, NEO4J_PASSWORD. "
    )
    assert "value-of-" not in message


def test_endpoints_are_required_only_for_needed_services(root: Path) -> None:
    principals = load_principals(root / "eval/config/principals.yaml")
    harness = _harness(root)
    creds = _role_env(principals) | {key: SECRET for key in NEO4J_KEYS}
    cases = {
        Service.DATABRICKS_SQL: {"DATABRICKS_HOST", DBX_PATH},
        Service.GENIE: {"DATABRICKS_HOST", "PHARMA_GENIE_SPACE_ID"},
        Service.NEO4J: None,
        Service.AI_GATEWAY: {"DATABRICKS_HOST", "DATABRICKS_CONFIG_PROFILE"},
    }
    for service, expected in cases.items():
        needs = {service: EVERY_ROLE}
        if expected is None:
            require_environment(needs, principals, harness, creds)
            continue
        with pytest.raises(ConfigError) as exc:
            require_environment(needs, principals, harness, creds)
        # Exactly this service's endpoint names, none of another service's.
        assert _keys_of(str(exc.value)) == expected, service
        require_environment(needs, principals, harness, creds | ENDPOINTS)


@pytest.mark.parametrize(
    "path", [{"DATABRICKS_HTTP_PATH": "/sql/x"}, {"DATABRICKS_WAREHOUSE_ID": "abc"}]
)
def test_either_warehouse_setting_meets_the_path(
    root: Path, path: dict[str, str]
) -> None:
    principals = load_principals(root / "eval/config/principals.yaml")
    env = _role_env(principals) | {"DATABRICKS_HOST": HOST} | path
    needs = {Service.DATABRICKS_SQL: EVERY_ROLE}
    require_environment(needs, principals, _harness(root), env)
    # A blank value counts as unset, as it does for credentials.
    blank = {key: "  " for key in path}
    with pytest.raises(ConfigError) as exc:
        require_environment(needs, principals, _harness(root), env | blank)
    assert _keys_of(str(exc.value)) == {DBX_PATH}


def test_endpoint_names_follow_harness_yaml(root: Path) -> None:
    harness = replace(
        _harness(root),
        databricks={"host_env": "MY_HOST", "genie_space_id_env": "MY_SPACE"},
    )
    assert harness.endpoint_env(Service.GENIE) == (("MY_HOST",), ("MY_SPACE",))
    assert harness.endpoint_env(Service.DATABRICKS_SQL) == (
        ("MY_HOST",),
        ("DATABRICKS_HTTP_PATH", "DATABRICKS_WAREHOUSE_ID"),
    )
    assert harness.endpoint_env(Service.NEO4J) == ()
    assert harness.endpoint_env(Service.AI_GATEWAY) == (("MY_HOST",),)


def test_resolve_application_ids_reads_only_the_given_roles(root: Path) -> None:
    principals = load_principals(root / "eval/config/principals.yaml")
    env = {"PHARMA_DBX_FIELD_SALES_CLIENT_ID": "0000-app-id"}
    resolved = resolve_application_ids(principals, env, roles={Role.FIELD_SALES})
    assert resolved[Role.FIELD_SALES].application_id == "0000-app-id"
    assert resolved[Role.SUPPLY_PLANNER].application_id is None
    every = resolve_application_ids(principals, _role_env(principals))
    expected = "value-of-PHARMA_DBX_FIELD_SALES_CLIENT_ID"
    assert every[Role.FIELD_SALES].application_id == expected


# ------------------------------------------------------------ needed services


def _arms(root: Path) -> dict[Arm, ArmConfig]:
    return load_arms_config(root / "eval/config/arms.yaml")


def test_run_needs_signs_in_as_the_question_roles(root: Path) -> None:
    roles = {Role.FIELD_SALES}
    # Every run calls the model through the AI Gateway, which signs in as no role.
    assert cli.run_needs(_arms(root), [Arm.WAREHOUSE], roles) == {
        Service.AI_GATEWAY: frozenset(),
        Service.DATABRICKS_SQL: frozenset(roles),
    }
    # Arm D's governance guard reads Unity Catalog as every principal.
    assert cli.run_needs(_arms(root), [Arm.DATABRICKS], roles) == {
        Service.AI_GATEWAY: frozenset(),
        Service.DATABRICKS_SQL: EVERY_ROLE,
    }


@pytest.mark.parametrize("missing", NEO4J_KEYS)
def test_neo4j_keys_match_what_the_graph_settings_require(missing: str) -> None:
    env = {key: "x" for key in NEO4J_KEYS if key != missing}
    with pytest.raises(ConfigError, match=missing):
        arm_adapters.neo4j_settings(env)


def test_needed_services_follow_the_arms_config(root: Path, tmp_path: Path) -> None:
    path = tmp_path / "arms.yaml"
    path.write_text(
        "arms:\n"
        "  W:\n    prompt: warehouse\n    platforms: [databricks]\n    tools:\n"
        "      - {name: genie_ask, impl: genie}\n"
        "  D:\n    prompt: databricks\n    platforms: [databricks]\n    tools:\n"
        "      - {name: get_context, impl: stub}\n"
        "  N:\n    prompt: neo4j\n    platforms: [databricks]\n    tools: []\n",
        encoding="utf-8",
    )
    arms = load_arms_config(path)
    roles = {Role.COMP_ANALYST}
    assert Service.GENIE in cli.run_needs(arms, [Arm.WAREHOUSE], roles)
    assert Service.GENIE not in cli.run_needs(arms, [Arm.DATABRICKS], roles)
    # Arm N reads its catalog from Neo4j at start-up, with or without its tools.
    assert Service.NEO4J in cli.run_needs(arms, [Arm.NEO4J], roles)
    unknown = ArmConfig(
        Arm.WAREHOUSE, "warehouse", (ArmToolConfig("x", "py:some.module:factory"),)
    )
    with pytest.raises(ConfigError, match="TOOL_IMPL_SERVICES"):
        cli.run_needs({Arm.WAREHOUSE: unknown}, [Arm.WAREHOUSE], roles)


def test_a_principal_without_a_needed_block_is_named(
    root: Path, principal: Principal
) -> None:
    with pytest.raises(ConfigError, match=f"{principal.name} for the Databricks"):
        require_environment(
            {Service.DATABRICKS_SQL: frozenset({principal.role})},
            {principal.role: principal},
            _harness(root),
            {},
        )


DBX = {"DATABRICKS_HOST", DBX_PATH, "DATABRICKS_CONFIG_PROFILE"}
DBX_SPACE = {"DATABRICKS_CONFIG_PROFILE", "PHARMA_GENIE_SPACE_ID"}


@pytest.mark.parametrize(
    "case",
    [
        ("W", [], DBX),
        ("N", [], DBX | set(NEO4J_KEYS)),
        (
            "D",
            ["DATABRICKS_HOST", "DATABRICKS_HTTP_PATH"],
            {"DATABRICKS_CONFIG_PROFILE"},
        ),
        ("G", [], DBX_SPACE | {"DATABRICKS_HOST"}),
    ],
)
def test_run_requires_only_what_its_arm_uses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_credentials: dict[Role, Principal],
    case: tuple[str, list[str], set[str]],
) -> None:
    """One error names every unset setting and key, and no set value. Arms W and N
    sign in as Q1's role, and arm D's guard signs in as every role."""
    arm, set_names, expected = case
    for name in set_names:
        monkeypatch.setenv(name, SECRET)
    role = load_questions(QUESTIONS).by_id("Q1").role
    signs_in = no_credentials.values() if arm == "D" else [no_credentials[role]]
    plan = _plan(tmp_path, phases=[PHASE | {"arms": [arm]}])
    with pytest.raises(ConfigError) as exc:
        bench.cmd_run(bench.build_parser().parse_args(["run", "--plan", str(plan)]))
    keys = {k for p in signs_in for k in p.credential_keys}
    assert _keys_of(str(exc.value)) == expected | keys
    assert SECRET not in str(exc.value)
