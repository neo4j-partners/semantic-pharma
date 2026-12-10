"""A table description can declare allowed values, a unit and a status per column
(contract P2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_semantic.shared.knowledge import KnowledgeError, load_knowledge
from pharma_semantic.shared.knowledge_schema import ColumnFacts

FILE = "table_descriptions.yaml"
ACCOUNT = '      zip3: "3-digit ZIP prefix."\n'


def _with_facts(root: Path, facts: str) -> Path:
    """The copy, with ``facts`` added to the account table's description."""
    path = root / FILE
    text = path.read_text(encoding="utf-8")
    assert text.count(ACCOUNT) == 1
    path.write_text(text.replace(ACCOUNT, f"{ACCOUNT}    facts:\n{facts}"), "utf-8")
    return root


def test_a_description_loads_its_column_facts(knowledge_copy: Path) -> None:
    facts = (
        "      acct_typ: {allowed_values: [IDN, HOSP, CLINIC], status: certified}\n"
        "      zip3: {unit: ZIP3 prefix}\n"
    )
    kb = load_knowledge(_with_facts(knowledge_copy, facts))
    [account] = [d for d in kb.table_descriptions if d.table.endswith("core.account")]
    assert account.facts == {
        "acct_typ": ColumnFacts(("IDN", "HOSP", "CLINIC"), None, "certified"),
        "zip3": ColumnFacts((), "ZIP3 prefix", None),
    }
    others = [d.facts for d in kb.table_descriptions if d is not account]
    assert others and not any(others)


@pytest.mark.parametrize(
    ("facts", "problem"),
    [
        ("      acct_typ: {status: retired}\n", "status"),
        ("      acct_typ: {units: days}\n", "units"),
        ("      no_such_col: {unit: days}\n", "no_such_col"),
    ],
)
def test_a_bad_column_fact_fails(
    knowledge_copy: Path, facts: str, problem: str
) -> None:
    with pytest.raises(KnowledgeError, match=rf"{FILE}:.*{problem}"):
        load_knowledge(_with_facts(knowledge_copy, facts))
