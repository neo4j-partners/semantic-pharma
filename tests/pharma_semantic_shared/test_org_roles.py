"""Every role the harness knows or asks as is a role in org.yaml.

org.yaml may hold more roles than the harness uses. COMMERCIAL_ANALYST is one:
policies name it, but no question is asked as it and it has no principal.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from pharma_semantic.shared.knowledge import KnowledgeBase, role_names
from pharma_settings.roles import Role

REPO = Path(__file__).resolve().parents[2]
QUESTION_FILES = sorted((REPO / "eval" / "questions").glob("*.yaml"))
PRINCIPALS = REPO / "eval" / "config" / "principals.yaml"


def _load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", QUESTION_FILES, ids=lambda p: p.name)
def test_every_question_role_is_in_org_yaml(kb: KnowledgeBase, path: Path) -> None:
    roles = {q["role"] for q in _load(path)["questions"]}
    assert roles
    assert roles <= set(role_names(kb))


def test_every_principal_role_is_in_org_yaml(kb: KnowledgeBase) -> None:
    roles = set(_load(PRINCIPALS)["principals"])
    assert roles
    assert roles <= set(role_names(kb))


def test_every_harness_role_is_in_org_yaml(kb: KnowledgeBase) -> None:
    assert {r.value for r in Role} <= set(role_names(kb))
