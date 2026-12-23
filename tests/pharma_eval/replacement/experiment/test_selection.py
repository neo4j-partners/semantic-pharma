"""Every arm selection on each warehouse, checked against a written-out list."""

from collections import Counter
from itertools import combinations
from typing import Literal

import pytest
from pydantic import ValidationError

from pharma_eval.experiment import Manifest, Phase

type Warehouse = Literal["databricks", "snowflake"]

ARMS = "WKDNGS"
SUBSETS = [
    "".join(arms)
    for size in range(1, len(ARMS) + 1)
    for arms in combinations(ARMS, size)
]
# Written out by hand on purpose. Building these from the product's arm rules would
# let a wrong rule pass its own test.
VALID: dict[Warehouse, list[str]] = {
    "databricks": [
        "W",
        "K",
        "D",
        "N",
        "G",
        "WK",
        "WD",
        "WN",
        "WG",
        "KD",
        "KN",
        "KG",
        "DN",
        "DG",
        "NG",
        "WKD",
        "WKN",
        "WKG",
        "WDN",
        "WDG",
        "WNG",
        "KDN",
        "KDG",
        "KNG",
        "DNG",
        "WKDN",
        "WKDG",
        "WKNG",
        "WDNG",
        "KDNG",
        "WKDNG",
    ],
    "snowflake": ["W", "K", "S", "WK", "WS", "KS", "WKS"],
}
SELECTIONS = [(warehouse, arms) for warehouse in VALID for arms in VALID[warehouse]]
SECTIONS = ("morning", "evening")
QUESTIONS = ("Q1", "Q2", "Q3")
PIN = "a" * 64


def _manifest(warehouse: Warehouse, arms: str) -> Manifest:
    return Manifest.model_validate(
        {
            "phase": Phase.model_validate(
                {
                    "name": "P0",
                    "sections": SECTIONS,
                    "questions": QUESTIONS,
                    "arms": tuple(arms),
                    "seed": 7,
                }
            ),
            "platform": warehouse,
            "commit": "b" * 40,
            "lock": PIN,
            "plan": PIN,
            "dataset_hash": PIN,
            "revision": PIN,
            "prompts": PIN,
            "tools": PIN,
            "model": PIN,
            "extractor": PIN,
            "layer": PIN,
            "graph": PIN,
            "analysis": PIN,
        }
    )


def test_every_subset_is_tried_and_the_expected_lists_are_complete() -> None:
    assert len(SUBSETS) == len(set(SUBSETS)) == 63
    assert {warehouse: len(set(arms)) for warehouse, arms in VALID.items()} == {
        "databricks": 31,
        "snowflake": 7,
    }
    assert all(set(arms) <= set(SUBSETS) for arms in VALID.values())


@pytest.mark.parametrize("warehouse", VALID)
def test_warehouse_accepts_only_its_own_arms(warehouse: Warehouse) -> None:
    accepted, rejected = [], []
    for arms in SUBSETS:
        try:
            _manifest(warehouse, arms)
        except ValidationError as error:
            assert "unsupported arm for warehouse" in str(error)
            rejected.append(arms)
        else:
            accepted.append(arms)
    assert accepted == VALID[warehouse]
    assert len(rejected) == {"databricks": 32, "snowflake": 56}[warehouse]


@pytest.mark.parametrize(("warehouse", "arms"), SELECTIONS)
def test_schedule_holds_exactly_the_requested_jobs(
    warehouse: Warehouse, arms: str
) -> None:
    schedule = _manifest(warehouse, arms).phase.schedule()
    jobs = Counter(
        (run.phase, run.section, run.replicate, run.question_id, run.arm)
        for run in schedule
    )
    assert jobs == Counter(
        ("P0", section, replicate, question, arm)
        for section, replicate in (("morning", 1), ("evening", 2))
        for question in QUESTIONS
        for arm in arms
    )
    assert len(schedule) == len({run.run_id for run in schedule}) == 6 * len(arms)


def test_each_selection_has_its_own_manifest_digest() -> None:
    digests = {_manifest(*selection).digest for selection in SELECTIONS}
    assert len(digests) == 38
