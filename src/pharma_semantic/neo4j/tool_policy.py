"""Evaluate access policies over Neo4j query results."""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import cache
from typing import Any

from pharma_semantic.neo4j.graph import Row
from pharma_semantic.shared.knowledge import (
    REPO_KNOWLEDGE_DIR,
    load_policies,
    match_purpose,
    purpose_context_patterns,
    purpose_keywords,
)
from pharma_semantic.shared.tool_contract import INPUT_WHITESPACE

ANY_PURPOSE = "any"


TABLE_QUOTING = re.compile(r"[`\"\[\]]")


def normalize_table_name(name: str) -> str:
    """A requested table name without quoting or whitespace, in lower case.

    Each dotted part loses ``INPUT_WHITESPACE`` only, as both SQL arms trim it.
    """
    unquoted = TABLE_QUOTING.sub("", name)
    parts = (part.strip(INPUT_WHITESPACE) for part in unquoted.split("."))
    return ".".join(parts).lower()


@cache
def _purpose_rules() -> tuple[dict[str, tuple[str, ...]], dict[str, str]]:
    """The purpose keywords and context patterns in the repository's policies.yaml.

    Arm D's check_policy reads the same rules from ``ref.purpose_keywords``,
    with the patterns built by the same ``phrase_pattern``.
    """
    policies = load_policies(REPO_KNOWLEDGE_DIR)
    return purpose_keywords(policies), purpose_context_patterns(policies)


def purpose_categories(purpose: str) -> list[str]:
    """The purpose categories a free-text purpose signals, sorted by name.

    Each keyword counts only as a whole word or phrase, so "drop" in "the NRx
    drop" is not "drop table".

    Ranking and performance purposes count only when the purpose names reps or
    territories, so "rank payers by volume" is not a rep ranking.
    """
    return match_purpose(purpose, *_purpose_rules())


def evaluate_policies(
    policies: list[Row],
    checked: Mapping[str, str | None],
    role: str,
    categories: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply each policy effect to the checked tables. Returns violations and masks."""
    violations: list[dict[str, Any]] = []
    masking: list[dict[str, Any]] = []

    def violation(p: Row, table: str | None) -> None:
        violations.append(
            {
                "policy": p["policy"],
                "table": table,
                "text": p["text"],
                "source_agreement": p["source_agreement"],
                "alternative": p["alternative"],
            }
        )

    for p in policies:
        applies = role in p["applies_to"]
        purposes = p["purposes"] or []
        purpose_hit = ANY_PURPOSE in purposes or bool(set(purposes) & set(categories))
        match p["effect"]:
            case "deny" if applies and purpose_hit:
                if p["tables"]:
                    for table in sorted(set(p["tables"]) & checked.keys()):
                        violation(p, table)
                elif p["table_status"]:
                    for table in sorted(checked):
                        if checked[table] in p["table_status"]:
                            violation(p, table)
                else:
                    violation(p, None)
            case "allow_only" if applies and role not in p["permits"]:
                for table in sorted(set(p["tables"]) & checked.keys()):
                    violation(p, table)
            case "mask" if applies:
                by_table: dict[str, list[str]] = {}
                for c in p["columns"]:
                    if c["table"] in checked:
                        by_table.setdefault(c["table"], []).append(c["column"])
                for table in sorted(by_table):
                    masking.append(
                        {
                            "policy": p["policy"],
                            "table": table,
                            "columns": by_table[table],
                            "text": p["text"],
                        }
                    )
            case _:
                pass  # the policy does not apply to this role or purpose
    return violations, masking
