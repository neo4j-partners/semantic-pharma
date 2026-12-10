"""P2's tags and constraints from the shared knowledge, contract revision 3.1."""

from __future__ import annotations

import pytest

from pharma_semantic.shared.knowledge import KnowledgeBase
from pharma_semantic.shared.manifest import Manifest
from pharma_semantic.shared.tags_constraints import (
    CERTIFICATION_TAG,
    JOIN_PATH_KEYS,
    ColumnTag,
    ForeignKey,
    Tag,
    TagsAndConstraints,
    UnknownNameError,
    _knowledge_tables,
    tags_and_constraints,
)

CERTIFIED = Tag(CERTIFICATION_TAG, "certified")
NOTHING = TagsAndConstraints((), (), (), ())


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param(
            "pharma_demo.raw_3p.pathpt_lvl",
            TagsAndConstraints(
                (
                    Tag("pharma_policy_pol_dua_01", "deny"),
                    Tag("pharma_policy_pol_phi_02", "mask"),
                ),
                (ColumnTag("pat_key", "pharma_policy_pol_phi_02", "mask"),),
                (),
                (),
            ),
            id="policy-tags",
        ),
        pytest.param(
            "pharma_demo.core.prescriber",
            TagsAndConstraints(
                (CERTIFIED,),
                (),
                ("prscrbr_me",),
                (
                    ForeignKey("account_id", "pharma_demo.core.account"),
                    ForeignKey("terr_id", "pharma_demo.core.territory"),
                ),
            ),
            id="certified-with-join-path-keys",
        ),
        pytest.param(
            "pharma_demo.core.account",
            TagsAndConstraints((CERTIFIED,), (), ("account_id",), ()),
            id="key-only-from-a-join-path",
        ),
        pytest.param(
            "pharma_demo.raw_3p.rxt_wkly",
            TagsAndConstraints(
                (CERTIFIED,),
                (),
                (),
                (
                    ForeignKey("plan_id", "pharma_demo.core.payer_spine"),
                    ForeignKey("prod_ndc11", "pharma_demo.core.product"),
                    ForeignKey("prscrbr_me", "pharma_demo.core.prescriber"),
                ),
            ),
            id="relationship-keys",
        ),
        pytest.param(
            "pharma_demo.sandbox.pull_for_jen",
            TagsAndConstraints(
                (
                    Tag("pharma_policy_pol_gov_04", "deny"),
                    Tag(CERTIFICATION_TAG, "deprecated"),
                ),
                (),
                (),
                (),
            ),
            id="deprecated",
        ),
        pytest.param(
            "paid_rate", TagsAndConstraints((CERTIFIED,), (), (), ()), id="metric"
        ),
        pytest.param("paid_rate_rep_v1", NOTHING, id="unratified-metric"),
    ],
)
def test_tags_and_constraints_of_one_object(
    kb: KnowledgeBase, name: str, expected: TagsAndConstraints
) -> None:
    assert tags_and_constraints(kb, name) == expected


def test_a_metric_is_known_by_its_knowledge_name(kb: KnowledgeBase) -> None:
    assert "paid_rate_rep_v1" in kb.metrics()
    assert tags_and_constraints(kb, "paid_rate").tag(CERTIFICATION_TAG) == "certified"
    assert tags_and_constraints(kb, "paid_rate").tag("missing") is None


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("PHARMA_DEMO.core.prescriber", id="table-case-only"),
        pytest.param("supply_demo.dbo.material", id="fabric-table-case-only"),
        pytest.param("PAID_RATE", id="metric-case-only"),
        pytest.param(" pharma_demo.core.prescriber", id="leading-space"),
        pytest.param("no.such.table", id="unknown"),
    ],
)
def test_only_the_exact_knowledge_name_is_accepted(
    kb: KnowledgeBase, name: str
) -> None:
    with pytest.raises(UnknownNameError, match="not a knowledge table or metric"):
        tags_and_constraints(kb, name)


def test_the_exact_names_of_the_case_only_cases_are_known(kb: KnowledgeBase) -> None:
    assert (
        tags_and_constraints(kb, "SUPPLY_DEMO.dbo.MATERIAL").tag(CERTIFICATION_TAG)
        == "certified"
    )
    assert tags_and_constraints(kb, "pharma_demo.core.prescriber").primary_key == (
        "prscrbr_me",
    )


def test_the_knowledge_table_set_is_the_manifest_s_tables(
    kb: KnowledgeBase, manifest: Manifest
) -> None:
    """p2-shared recheck NIT: the names P2 accepts as tables are exactly the
    manifest's 43 tables, so no table falls out and no extra name gets in."""
    tables = {t.fq_name for t in manifest.tables}
    assert len(tables) == 43
    assert _knowledge_tables(kb) == tables
    for name in sorted(tables):
        tags_and_constraints(kb, name)


def test_every_join_path_key_name_is_a_knowledge_join_path(kb: KnowledgeBase) -> None:
    paths = {p.name for p in kb.join_paths}
    assert JOIN_PATH_KEYS
    assert set(JOIN_PATH_KEYS) <= paths, sorted(set(JOIN_PATH_KEYS) - paths)
