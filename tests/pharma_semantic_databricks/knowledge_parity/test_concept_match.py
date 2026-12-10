"""The shared question matcher both layers call for P1 (tool contract P1).

The fixture questions are written from the shared knowledge's concept names,
synonyms, id prefixes, tables and metrics, never from a pool or B2 question.
"""

from __future__ import annotations

from dataclasses import asdict

import pytest

from pharma_semantic.neo4j.tool_context import rank_concepts
from pharma_semantic.shared.concept_match import concept_terms, match_concepts
from pharma_semantic.shared.knowledge import load_knowledge

CASES = [
    # A synonym ("brand"), a synonym plus part of a metric name ("market
    # share"), and half of the data product name Market Access for the five
    # concepts it realizes.
    (
        "Which glaucoma brand has the highest market share?",
        "MARKET_ACCESS",
        (),
        (
            "Claim",
            "ClaimRejection",
            "Formulary",
            "MedicinalProduct",
            "Payer",
            "Plan",
            "TherapeuticMarket",
        ),
    ),
    # An id prefix (FG), a concept name in the focus list, a table name (PLANT),
    # and half of a table name (SUPPLIER_MATERIAL) for Supplier.
    (
        "Which plants make FG-100?",
        "SUPPLY_PLANNER",
        ("bill of materials",),
        ("BillOfMaterials", "Material", "Plant", "Supplier"),
    ),
    # Nine concepts match: the top eight by score are kept, ties by name, so
    # Supplier (3.0) and Wholesaler (1.5) drop.
    (
        "List each doctor, customer, insurer, vendor, BOM, DC, PO, inventory"
        " and script.",
        "COMP_ANALYST",
        (),
        (
            "Account",
            "BillOfMaterials",
            "DistributionCenter",
            "InventorySnapshot",
            "Payer",
            "Prescriber",
            "Prescription",
            "PurchaseOrder",
        ),
    ),
    # Metric names count, and half of a two-word name is enough.
    (
        "What is the late ship rate?",
        "SUPPLY_PLANNER",
        (),
        ("Claim", "ClaimRejection", "PurchaseOrder", "Shipment"),
    ),
    # Plurals and upper case: "packs" is "pack", "NDC11" is "ndc11".
    (
        "How many NDC11 packs did Medicaid pay for?",
        "MARKET_ACCESS",
        (),
        ("Channel", "PackagedProduct"),
    ),
    ("Tell me a joke.", "FIELD_SALES", (), ()),
]


@pytest.mark.parametrize(("question", "role", "focus", "expected"), CASES)
def test_the_matcher_pins_each_fixture_question(
    question: str, role: str, focus: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    terms = concept_terms(load_knowledge())
    assert match_concepts(terms, question, role, focus) == expected


@pytest.mark.parametrize(("question", "role", "focus", "expected"), CASES)
def test_the_matcher_agrees_with_n_s_ranking(
    question: str, role: str, focus: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    """N's rank_concepts over the same terms keeps the same concepts."""
    terms = concept_terms(load_knowledge())
    ranked = rank_concepts(f"{question} {' '.join(focus)}", list(map(asdict, terms)))
    assert tuple(sorted(ranked)) == match_concepts(terms, question, role, focus)


def test_the_role_does_not_change_the_match() -> None:
    terms, question = concept_terms(load_knowledge()), CASES[0][0]
    roles = ("FIELD_SALES", "COMP_ANALYST", "MARKET_ACCESS", "SUPPLY_PLANNER")
    assert len({match_concepts(terms, question, r) for r in roles}) == 1


def test_the_terms_come_from_the_shared_knowledge() -> None:
    """One entry per concept, with its tables' bare names, the metrics that
    measure it, the data products that realize it and the reports of those
    metrics, as N's context_terms statement returns them."""
    kb = load_knowledge()
    terms = {t.concept: t for t in concept_terms(kb)}
    assert sorted(terms) == sorted(c.name for c in kb.concepts)
    claim, supplier = terms["Claim"], terms["Supplier"]
    assert claim.metrics == ("paid_rate", "paid_rate_rep_v1")
    assert claim.tables == ("clmlns_adj",)
    assert claim.products == ("Market Access",)
    assert claim.reports == ("Payer Report", "Rep Report")
    assert claim.synonyms == ("paid rate", "adjudication")
    assert supplier.tables == ("SUPPLIER", "SUPPLIER_MATERIAL")
    assert supplier.id_prefixes == ("S",)
