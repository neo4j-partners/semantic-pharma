"""No text that reaches arm D names arm N, Neo4j or an arm N tool.

The text is what the compile writes for Databricks: the SQL string literals and
comments (UC comments, function and schema COMMENTs, reference rows), the Genie
space JSON, the knowledge pages and the arm D prompt. The Python code that
builds them may still name arm N in ``#`` comments and docstrings.

Arm D's UC functions reuse four arm N tool names, so a tool name is allowed as
a qualified function name (``pharma_semantic.tools.check_policy``), as a SQL
parameter reference (``check_policy.role``), with the ``uc_`` prefix of arm D's
harness tools, or in "the check_policy function".
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import Mock

from pharma_eval.arms import compose_arm
from pharma_eval.tool_context import Arm
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_semantic.neo4j.tools import NeoTools
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.tool_contract import ARM_N_TOOLS as CONTRACT_TOOLS
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

ARM_N_WORDS = re.compile(r"\barm N\b|neo4j|mirrors the", re.IGNORECASE)
ARM_N_TOOLS = re.compile(
    r"(?<![\w.])(get_context|trace_supply_exposure|get_lead_times|get_reference"
    r"|check_policy)\b(?!\.\w|\(| function)"
)
SHARED_KNOWLEDGE = (
    # A certified query's file name is arm D's function name. Both arms read it.
    "the certified query `trace_supply_exposure`",
)
CERTIFIED_ROWS = tuple(f"'{q.name}'" for q in load_certified())
"""Each certified query's name as a whole SQL literal: its row in
ref.certified_queries, whose rows equal what P1 serves (dbx-layer-8 rule 1)."""
SQL_TEXT = re.compile(r"'(?:[^'\\]|\\.|'')*'|--[^\n]*")


def _strings(value: Any) -> Iterator[str]:
    """Every string in a JSON value, keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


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


def _arm_d_text(compiled: Path) -> dict[str, list[str]]:
    """The text each compiled file gives arm D, by file name."""
    out: dict[str, list[str]] = {"arm D prompt": [_prompt("D")]}
    for path in sorted((compiled / "sql").glob("*.sql")):
        out[path.name] = SQL_TEXT.findall(path.read_text())
    for path in (
        compiled / "genie" / "serialized_space.json",
        compiled / "genie" / "space.json",
        compiled / "knowledge" / "pages.json",
    ):
        data = json.loads(path.read_text())
        if path.name == "space.json":
            # The create request holds the serialized space as one JSON string.
            data["serialized_space"] = json.loads(data["serialized_space"])
        out[path.name] = list(_strings(data))
    return out


def _findings(text: str) -> list[str]:
    if text in CERTIFIED_ROWS:
        return []
    for allowed in SHARED_KNOWLEDGE:
        text = text.replace(allowed, "")
    return [
        m.group(0) for m in (*ARM_N_WORDS.finditer(text), *ARM_N_TOOLS.finditer(text))
    ]


def test_no_arm_d_text_names_arm_n(compiled: Path) -> None:
    texts = _arm_d_text(compiled)
    assert all(texts.values()), [name for name, t in texts.items() if not t]
    found = {
        name: sorted({f for text in t for f in _findings(text)})
        for name, t in texts.items()
    }
    assert not any(found.values()), {k: v for k, v in found.items() if v}


def test_the_scan_sees_each_kind_of_arm_n_mention() -> None:
    for text in (
        "Mirrors the arm N tool get_lead_times.",
        "Loaded from Neo4j.",
        "Use get_context first.",
        "Use check_policy before a query.",
        "Mirrors trace_supply_exposure.",
        # A certified query's name inside a longer literal is not its row.
        "'Use trace_supply_exposure first.'",
        "-- Mirrors 'trace_supply_exposure'.",
    ):
        assert _findings(text), text
    for text in (
        "Call pharma_semantic.tools.check_policy(...).",
        "WHERE r.set_name = get_reference.set_name",
        "Use uc_get_reference.",
        "The check_policy function reads it.",
        "Walk the BOM; use the certified query `trace_supply_exposure`.",
        # The whole literal is the name in its ref.certified_queries row.
        "'trace_supply_exposure'",
    ):
        assert not _findings(text), text


def test_the_knowledge_names_no_tool_arm_n_lacks(arm_n: NeoTools) -> None:
    knowledge = Path(__file__).resolve().parents[2] / "semantic" / "shared"
    text = " ".join(p.read_text() for p in (knowledge / "knowledge").glob("*.yaml"))
    for allowed in SHARED_KNOWLEDGE:
        assert allowed in text, allowed
    gone = ({"get_lead_times"} | set(CONTRACT_TOOLS)) - set(arm_n.registry())
    assert gone == {"get_lead_times", "trace_supply_exposure"}
    text = re.sub(r"the certified query `\w+`", "", text)
    assert not [w for w in sorted(gone) if re.search(rf"\b{w}\b", text)]
