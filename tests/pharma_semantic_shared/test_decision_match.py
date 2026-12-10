"""The shared prior-decision rule (brief p1-decisions, steps.md "Lane C round 3
merged", SHOULD 1): N's rank_decisions, moved unchanged."""

from __future__ import annotations

import pytest

from pharma_semantic.shared.decision_match import (
    DECISION_LIMIT,
    PriorDecision,
    RelatedDecision,
    related_decisions,
)

SUPPLIER = "SUPPLY_DEMO.dbo.SUPPLIER"


def decision(id: str, question: str, *used: str) -> PriorDecision:
    return PriorDecision(id=id, question=question, used=used)


def test_two_shared_terms_relate_a_decision() -> None:
    found = related_decisions(
        "Which supplier ships late?",
        frozenset(),
        frozenset(),
        [decision("D-1", "Is the supplier late again?")],
    )
    assert found == (RelatedDecision("D-1", ()),)


@pytest.mark.parametrize(
    ("artifacts", "expected"),
    [
        (frozenset({SUPPLIER, "other"}), (RelatedDecision("D-1", (SUPPLIER,)),)),
        (frozenset({"other"}), ()),
    ],
)
def test_one_shared_term_needs_a_shared_artifact(
    artifacts: frozenset[str], expected: tuple[RelatedDecision, ...]
) -> None:
    found = related_decisions(
        "Which supplier ships late?",
        frozenset(),
        artifacts,
        [decision("D-1", "Supplier rating trend", SUPPLIER)],
    )
    assert found == expected


def test_decisions_rank_by_shared_terms_and_artifacts_then_id() -> None:
    decisions = [
        decision("D-3", "supplier late"),
        decision("D-2", "supplier late shipment", SUPPLIER),
        decision("D-1", "supplier late"),
        decision("D-0", "nothing in common"),
    ]
    found = related_decisions(
        "Which supplier shipment is late?",
        frozenset(),
        frozenset({SUPPLIER}),
        decisions,
    )
    assert [d.id for d in found] == ["D-2", "D-1", "D-3"]
    assert found[0].shared_artifacts == (SUPPLIER,)


def test_at_most_the_decision_limit_is_returned() -> None:
    decisions = [decision(f"D-{i}", "supplier late") for i in range(5)]
    found = related_decisions("late supplier", frozenset(), frozenset(), decisions)
    assert DECISION_LIMIT == 3
    assert [d.id for d in found] == ["D-0", "D-1", "D-2"]


@pytest.mark.parametrize(
    ("prefixes", "other", "expected"),
    [
        (frozenset({"S"}), "S-104 status", ["D-1"]),
        (frozenset(), "S-104 status", []),
        (frozenset({"S"}), "S-1045 status", []),
    ],
)
def test_an_id_is_a_term_whole_and_only_with_a_known_prefix(
    prefixes: frozenset[str], other: str, expected: list[str]
) -> None:
    # "status" is one shared word; the id is the second term only when its
    # prefix is known and the whole id matches.
    found = related_decisions(
        "S-104 status", prefixes, frozenset(), [decision("D-1", other)]
    )
    assert [d.id for d in found] == expected
