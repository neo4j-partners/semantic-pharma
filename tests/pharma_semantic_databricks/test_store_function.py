"""D's store function, which P1 reads with its owner's rights (dbx-layer-9b,
the dbx-layer-9 review MUST 3)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import sqlglot
from sqlglot import exp

from pharma_eval.agent import fakes
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import load_arms_config
from pharma_eval.agent.genie import GenieAdapter
from pharma_eval.agent.registry import ToolContext
from pharma_eval.records import Arm
from pharma_eval.warehouse.principals import Principal
from pharma_infra.core.names import PHARMA_ROLES
from pharma_infra.core.templates import sql_statements
from pharma_infra.databricks.grants import GRANTS_PHARMA_SQL
from pharma_semantic.databricks.common import CONTEXT_STORE, JOIN_PATHS_FUNCTION
from pharma_semantic.databricks.common import CONTEXT_STORE_FUNCTION as FN
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
CALLER = (
    *("current_user", "user", "session_user"),
    *("is_member", "is_account_group_member", "current_recipient"),
)
"""seq's caller functions (dbx-layer-9b review SHOULD 1)."""
ALLOWED = (exp.ArrayAgg, exp.JSONFormat, exp.Struct)
FORBIDDEN = (exp.Where, exp.Having, exp.Qualify, exp.Join, exp.Limit)


def _create(compiled: Path, function: str) -> str:
    sql = (compiled / "sql" / "60_functions.sql").read_text(encoding="utf-8")
    [create] = [s for s in sql.split(";\n") if f"FUNCTION {function}(" in s]
    return create


def _refusals(body: str) -> list[str]:
    """What rule 1 refuses in a function body: a filtering node, a function
    other than collect_list, to_json and named_struct, and a caller function
    anywhere, called or bare (dbx-layer-9b review SHOULD 1)."""
    tree = sqlglot.parse_one(body, read="databricks")
    out = [type(n).__name__ for n in tree.find_all(*FORBIDDEN)]
    out += [f.sql() for f in tree.find_all(exp.Func) if not isinstance(f, ALLOWED)]
    return out + re.findall(rf"\b({'|'.join(CALLER)})\b", body.lower())


def test_the_store_function_serves_any_caller_alike(compiled: Path) -> None:
    """Rule 1 [seq C1]: no argument, no filter and no caller function."""
    head, body = _create(compiled, FN).split("\nRETURN\n", 1)
    assert f"CREATE OR REPLACE FUNCTION {FN}(\n\n)" in head
    assert _refusals(body) == []
    tables = sqlglot.parse_one(body, read="databricks").find_all(exp.Table)
    assert {".".join(p.name for p in t.parts) for t in tables} == set(CONTEXT_STORE)


@pytest.mark.parametrize(
    ("clause", "caught"),
    [
        ("HAVING user() IS NOT NULL", ["Having", "USER()", "user"]),
        ("JOIN x AS r ON is_member(r.n)", ["Join", "IS_MEMBER(r.n)", "is_member"]),
        ("QUALIFY current_recipient('k') > 0", ["Qualify", "current_recipient"]),
        ("WHERE session_user = 'a' LIMIT 1", ["Where", "Limit", "session_user"]),
    ],
)
def test_rule_1_refuses_a_caller_filter_anywhere(
    compiled: Path, clause: str, caught: list[str]
) -> None:
    """dbx-layer-9b review SHOULD 1 [seq]: a HAVING or JOIN that calls a caller
    function fails rule 1, not only a WHERE."""
    body = _create(compiled, FN).split("\nRETURN\n", 1)[1]
    refused = _refusals(body.replace("\nUNION ALL", f" {clause}\nUNION ALL", 1))
    assert set(caught) <= set(refused), refused


@pytest.mark.parametrize("role", PHARMA_ROLES)
def test_a_role_that_can_call_join_paths_can_call_the_store(role: str) -> None:
    """Rule 3: the unchanged grants give EXECUTE on the schema of both."""
    schema = JOIN_PATHS_FUNCTION.rpartition(".")[0]
    assert FN.rpartition(".")[0] == schema
    grants = sql_statements(GRANTS_PHARMA_SQL, {"ROLE": role})
    assert any(f"EXECUTE ON SCHEMA {schema} TO `{role}`" in g for g in grants)


@pytest.mark.parametrize("name", [FN, "`" + FN.replace(".", "`.`") + "`"])
def test_every_arm_run_sql_refuses_the_store_function(name: str) -> None:
    """Rule 4 [seq M1]: W, K and N through the policy fence, D through
    ``RUN_SQL_FENCED_ARMS``. A bare or two-part name cannot reach pharma_semantic:
    the session pins the catalog to pharma_demo and the guard allows one SELECT."""
    backend = fakes.FakeSqlBackend(Platform.DATABRICKS)
    base = BaseTools(fakes.dry_run_catalog(), backend)
    genie = GenieAdapter("s", lambda p: fakes.FakeGenieClient(), sleep=lambda s: None)
    config = load_arms_config(ROOT / "eval/config/arms.yaml")
    arms = [Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.NEO4J, Arm.DATABRICKS]
    who = Principal(role=Role.FIELD_SALES, name="sp-test")
    ctx = ToolContext("t", "Q1", Role.FIELD_SALES, who)
    sql = f"SELECT * FROM {name}()"  # noqa: S608 - a fixed function name
    for arm, registry in _registries(config, arms, base, genie.handler).items():
        error = registry.dispatch("run_sql", {"sql": sql}, ctx).error
        assert error and error.startswith("permission denied"), arm
    assert backend.calls == []
