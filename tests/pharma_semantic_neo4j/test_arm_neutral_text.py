"""No text that reaches arm N names arm D, Genie, Unity Catalog or an arm D tool.

The text is every string arm N's graph holds (each node and relationship
property of the full load plan), the strings arm N's tool code puts in a result,
the tool Cypher without its comments, and the arm N prompt. "Databricks" names a
platform both arms query, so it is allowed. A Database node's description that is
its platforms.yaml text is a shared platform fact both arms serve, so the scan
skips it (steps.md "Platform text").
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from pharma_eval.arms import compose_arm
from pharma_eval.tool_context import Arm
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_semantic.neo4j import cypher, tools
from pharma_semantic.neo4j.build import BuildInputs
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

ARM_D_WORDS = re.compile(
    r"\barm D\b|\bgenie\b|unity catalog|mirrors the|\bpharma_semantic\.\w+"
    r"|\b(?:genie_ask|uc_describe|uc_trace_supply_exposure|uc_get_lead_times"
    r"|uc_get_reference|uc_check_policy)\b",
    re.IGNORECASE,
)
CYPHER_COMMENT = re.compile(r"//[^\n]*")


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


def _plan_text(plan: LoadPlan, platform_text: set[str] | None = None) -> Iterator[str]:
    for label, rows in plan.nodes.items():
        for row in rows.values():
            props = row["props"]
            if label == "Database" and props.get("description") in (
                platform_text or ()
            ):
                props = {k: v for k, v in props.items() if k != "description"}
            yield from _strings({**row, "props": props})
    for rows in plan.rels.values():
        yield from _strings(list(rows.values()))


def _code_strings() -> Iterator[str]:
    """The string literals of the tool code, without docstrings."""
    tree = ast.parse(Path(tools.__file__).read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            yield node.value


def _prompt(arm: Arm) -> str:
    """The system prompt compose_arm gives the arm, on offline fakes."""
    backend = Mock(spec=SqlBackend, platform=Platform.DATABRICKS, layer_reader=False)
    catalog = TableCatalog.model_validate(
        {"tables": ({"name": "t", "platform": Platform.DATABRICKS, "columns": ()},)}
    )
    composed = compose_arm(
        arm,
        backend=backend,
        principal=Principal(Role.FIELD_SALES, "sp-test"),
        as_of=date(2026, 9, 30),
        catalog=catalog,
        graph=Mock() if arm == "N" else None,
    )
    backend.execute.assert_not_called()
    return composed.system_prompt


def _findings(texts: Iterator[str]) -> list[str]:
    return sorted({m.group(0) for text in texts for m in ARM_D_WORDS.finditer(text)})


def _platform_text(inputs: BuildInputs) -> set[str]:
    return {p.description for p in inputs.kb.platforms}


def test_no_arm_n_graph_text_names_arm_d(plan: LoadPlan, inputs: BuildInputs) -> None:
    texts = list(_plan_text(plan, _platform_text(inputs)))
    assert len(texts) > 1000
    assert not _findings(iter(texts))


@pytest.mark.parametrize(
    ("label", "key", "text", "found"),
    [
        ("Database", "pharma_demo", None, False),
        ("Database", "pharma_demo", "Tables in Unity Catalog.", True),
        ("Team", "Supply Chain", None, True),
    ],
)
def test_only_the_platforms_yaml_text_on_a_database_is_skipped(
    inputs: BuildInputs, label: str, key: str, text: str | None, found: bool
) -> None:
    """steps.md "Platform text": the one exception is a Database node whose
    description is its platforms.yaml text; any other text still fails."""
    shared = _platform_text(inputs)
    (named,) = [t for t in shared if _findings(iter([t]))]
    plan = LoadPlan()
    plan.node(label, key, {"description": text or named})
    assert bool(_findings(_plan_text(plan, shared))) is found


def test_no_arm_n_tool_text_names_arm_d() -> None:
    queries = [CYPHER_COMMENT.sub("", q) for q in cypher.all_statements().values()]
    assert queries
    assert not _findings(iter(queries))
    assert not _findings(_code_strings())
    assert not _findings(iter([_prompt("N")]))


def test_the_scan_sees_each_kind_of_arm_d_mention() -> None:
    for text in (
        "Ask Genie.",
        "Mirrors the arm N tool.",
        "Use uc_check_policy.",
        "See pharma_semantic.tools.table_docs.",
        "Tags in Unity Catalog.",
    ):
        assert _findings(iter([text])), text
    assert not _findings(iter(["The Databricks table pharma_demo.core.ic_goal."]))
