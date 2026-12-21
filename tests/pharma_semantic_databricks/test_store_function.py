"""D's store function, which P1 reads with its owner's rights (dbx-layer-9b,
the dbx-layer-9 review MUST 3)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import sqlglot
from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from sqlglot import exp
from tests._sql_fakes import FakeSqlBackend

from pharma_eval.tool_context import Arm, AttemptContext
from pharma_eval.tools.warehouse import make_run_sql
from pharma_eval.warehouse.principals import Principal
from pharma_infra.core.names import PHARMA_ROLES
from pharma_infra.core.templates import sql_statements
from pharma_infra.databricks.grants import GRANTS_PHARMA_SQL
from pharma_semantic.databricks.common import CONTEXT_STORE, JOIN_PATHS_FUNCTION
from pharma_semantic.databricks.common import CONTEXT_STORE_FUNCTION as FN
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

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
    """Rule 4 [seq M1]: W, K, N and D through run_sql's semantic fence. A bare or
    two-part name cannot reach pharma_semantic: the session pins the catalog to
    pharma_demo and the guard allows one SELECT."""
    backend = FakeSqlBackend(Platform.DATABRICKS)
    who = Principal(role=Role.FIELD_SALES, name="sp-test")
    sql = f"SELECT * FROM {name}()"  # noqa: S608 - a fixed function name
    arms: tuple[Arm, ...] = ("W", "K", "N", "D")
    for arm in arms:
        context = AttemptContext(
            "t", who.role.value, (), Platform.DATABRICKS.value, who.name, "a", arm, "Q1"
        )
        runtime: ToolRuntime[AttemptContext] = ToolRuntime(
            state={},
            context=context,
            config={},
            stream_writer=lambda _: None,
            tool_call_id="call",
            store=None,
        )
        run_sql = make_run_sql(backend, who, arm=arm)
        out = run_sql.invoke({"runtime": runtime, "sql": sql})
        assert isinstance(out, ToolMessage), arm
        assert out.status == "error" and out.artifact["status"] == "blocked", arm
    assert backend.calls == []
