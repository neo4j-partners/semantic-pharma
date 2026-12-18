from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from pharma_eval.records import Arm, ExecutedStatement, RunRecord
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "results.schema.json"


@pytest.fixture
def validator() -> jsonschema.Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.FormatChecker()
    )


def _record(**overrides: Any) -> RunRecord:
    values: dict[str, Any] = {
        "run_id": "run-0001",
        "batch": "eval_20261201T0900",
        "arm": Arm.NEO4J,
        "question_id": "Q12",
        "category": "supply",
        "role": Role.SUPPLY_PLANNER,
        "replicate": 1,
        "holdout": False,
        "model": "claude-opus-5-5",
        "manifest_hash": "f16d05ec",
        "layer_snapshot": "neo4j-2026-12-01",
        "started_at": "2026-12-01T09:00:00+00:00",
        "latency_s": 41.2,
        "model_turns": 6,
        "tool_calls": 9,
        "sql_queries": 4,
        "sql_errors": 1,
        "genie_calls": 0,
        "genie_sql_statements": 0,
        "cost_usd": 0.82,
        "compute_usd": None,
        "final_answer": "DC-EAST runs out on 2026-10-19.",
        "transcript_path": "runs/eval/N_Q12.jsonl",
        "raw_path": "runs/eval/N_Q12.json",
        "executed_sql": [
            ExecutedStatement(
                platform=Platform.FABRIC,
                sql="SELECT 1",
                principal="sp-eval-n",
                started_at="2026-12-01T09:00:05+00:00",
                source="agent",
                rows_returned=1,
            )
        ],
    }
    values.update(overrides)
    return RunRecord(**values)


def test_serialized_record_validates(
    validator: jsonschema.Draft202012Validator,
) -> None:
    validator.validate(json.loads(_record().to_json()))


def test_record_with_genie_and_infra_error_validates(
    validator: jsonschema.Draft202012Validator,
) -> None:
    record = _record(
        arm=Arm.DATABRICKS,
        compute_usd=0.05,
        executed_sql=[],
        infra_error="warehouse timeout",
    )
    validator.validate(json.loads(record.to_json()))


@pytest.mark.parametrize(
    ("field", "value"),
    [("arm", "X"), ("role", "COMMERCIAL_ANALYST"), ("replicate", "1"), ("extra", 1)],
)
def test_invalid_records_fail(
    validator: jsonschema.Draft202012Validator, field: str, value: Any
) -> None:
    payload = json.loads(_record().to_json())
    payload[field] = value
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_bad_statement_source_fails(
    validator: jsonschema.Draft202012Validator,
) -> None:
    payload = json.loads(_record().to_json())
    payload["executed_sql"][0]["source"] = "tool"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)
