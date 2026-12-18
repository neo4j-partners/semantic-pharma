"""A valid graph digest cannot authorize an unqualified Snowflake N run."""

import json

import pytest
from pydantic import ValidationError

from pharma_eval.experiment import Manifest


def test_frozen_snowflake_schedule_rejects_n_even_with_databricks_graph_pin() -> None:
    # Use the external manifest boundary. Keep every field but platform and
    # candidate arms fixed, including the graph digest accepted for Databricks.
    digest = "a" * 64
    manifest = Manifest.model_validate_json(
        json.dumps(
            {
                "phase": {
                    "name": "synthetic",
                    "sections": ["s"],
                    "questions": ["q"],
                    "arms": ["N"],
                    "seed": 7,
                },
                "platform": "databricks",
                "commit": "b" * 40,
                "lock": digest,
                "plan": digest,
                "dataset_hash": digest,
                "revision": digest,
                "prompts": digest,
                "tools": digest,
                "model": digest,
                "extractor": digest,
                "layer": digest,
                "graph": digest,
                "analysis": digest,
            }
        )
    )
    raw = manifest.model_dump(mode="json")
    raw["platform"] = "snowflake"
    raw["phase"]["arms"] = ["W", "K", "S"]
    assert Manifest.model_validate_json(json.dumps(raw)).phase.arms == ("W", "K", "S")
    for arms in (["N"], ["W", "K", "S", "N"]):
        raw["phase"]["arms"] = arms
        with pytest.raises(ValidationError, match="unsupported arm for warehouse"):
            Manifest.model_validate_json(json.dumps(raw))
