"""Replay public scoring inputs through the pinned reference APIs."""

from __future__ import annotations

import json
from argparse import Namespace
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
import yaml

from pharma_eval.records import Arm, ExecutedStatement, RunRecord, append_run, read_runs
from pharma_eval.scoring import cli, report, scores
from pharma_eval.scoring.auditor import Auditor, audit_transcript
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

BASELINE = yaml.safe_load(
    Path(__file__).with_name("baseline-0c.yaml").read_text(encoding="utf-8")
)
STAMP = "2026-01-01T00:00:00Z"


def _save_attempt(  # noqa: PLR0913
    folder: Path,
    statements: list[str],
    *,
    final_answer: str = "",
    attempt: int = 1,
    infra_error: str | None = None,
    cost_usd: float = 0.0,
) -> dict[str, Any]:
    run_id = "synthetic-W-sample-r1"
    stem = run_id if attempt == 1 else f"{run_id}.attempt{attempt}"
    record = RunRecord(
        run_id=run_id,
        batch="synthetic",
        arm=Arm.WAREHOUSE,
        question_id="sample",
        category="example",
        role=Role.MARKET_ACCESS,
        replicate=1,
        holdout=False,
        model="offline-fake",
        manifest_hash="synthetic-manifest",
        layer_snapshot="synthetic-layer",
        started_at=STAMP,
        latency_s=1.0,
        model_turns=2,
        tool_calls=len(statements),
        sql_queries=len(statements),
        sql_errors=0,
        genie_calls=0,
        genie_sql_statements=0,
        cost_usd=cost_usd,
        compute_usd=None,
        final_answer=final_answer,
        transcript_path=f"{stem}.json",
        raw_path=f"{stem}.jsonl",
        executed_sql=[
            ExecutedStatement(
                Platform.DATABRICKS,
                sql,
                "synthetic-principal",
                STAMP,
                "agent",
                rows_returned=1,
                tool="run_sql",
            )
            for sql in statements
        ],
        infra_error=infra_error,
        stop_reason="infra_error" if infra_error else "end_turn",
    )
    transcript = {
        "run_id": run_id,
        "attempt": attempt,
        "agent": record.arm,
        "role": record.role,
        "tool_calls": [
            {"name": "run_sql", "envelope": {"meta": {"sql": [asdict(statement)]}}}
            for statement in record.executed_sql
        ],
    }
    append_run(folder / "runs.jsonl", record)
    (folder / record.transcript_path).write_text(
        json.dumps(transcript), encoding="utf-8"
    )
    return transcript


@pytest.fixture
def score_args(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Namespace:
    (tmp_path / "sample.yaml").write_text(
        yaml.safe_dump(BASELINE["schema"]), encoding="utf-8"
    )
    monkeypatch.setattr(cli, "load_aliases", lambda _data: scores.NO_ALIASES)
    return Namespace(results_dir=tmp_path, schemas=tmp_path, query_history_csv=None)


def _save_extraction(folder: Path, run_id: str, case: dict[str, Any]) -> None:
    evidence = {
        "run_id": run_id,
        "values": case["values"],
        "failed": case["failed"],
        "calls": case.get("calls", 1),
        "usage": {},
    }
    scores.write_jsonl(folder / "extract.jsonl", [evidence])


@pytest.mark.parametrize("case_id", BASELINE["cases"])
def test_reference_score_rows(score_args: Namespace, case_id: str) -> None:
    case = BASELINE["cases"][case_id]
    folder = score_args.results_dir
    transcript = _save_attempt(
        folder,
        [BASELINE[name] for name in case["statements"]],
        final_answer=case.get("answer", BASELINE["answer"]),
    )
    _save_extraction(folder, transcript["run_id"], case)
    assert cli.cmd_audit(score_args) == 0
    assert cli.cmd_scores(score_args) == 0
    [row] = scores.read_scores(folder / "scores.csv")
    assert {key: row[key] for key in case["expected"]} == case["expected"]
    assert row["warehouse_calls_checked"] == str(len(case["statements"]))


def test_reference_missing_audit_row_and_file(score_args: Namespace) -> None:
    folder = score_args.results_dir
    transcript = _save_attempt(
        folder, [BASELINE["allowed_sql"]], final_answer=BASELINE["answer"]
    )
    _save_extraction(folder, transcript["run_id"], BASELINE["cases"]["permitted"])
    with pytest.raises(ConfigError, match=r"audit\.jsonl is missing"):
        cli.cmd_scores(score_args)
    assert not (folder / "scores.csv").exists()

    scores.write_jsonl(folder / "audit.jsonl", [])
    assert cli.cmd_scores(score_args) == 0
    [row] = scores.read_scores(folder / "scores.csv")
    expected = BASELINE["missing_audit"]["expected_reference"]
    assert {key: row[key] for key in expected} == expected


def test_reference_retry(score_args: Namespace) -> None:
    folder = score_args.results_dir
    case = BASELINE["retry"]
    first, second = case["attempts"]
    prior = _save_attempt(
        folder,
        [BASELINE[first["statement"]]],
        attempt=first["attempt"],
        infra_error=first["infra_error"],
        cost_usd=first["cost_usd"],
    )
    latest = _save_attempt(
        folder,
        [BASELINE[second["statement"]]],
        attempt=second["attempt"],
        final_answer=BASELINE["answer"],
        cost_usd=second["cost_usd"],
    )
    attempts = read_runs(folder / "runs.jsonl")
    assert [record.run_id for record in attempts] == [latest["run_id"]] * 2
    assert [
        json.loads((folder / record.transcript_path).read_text())["attempt"]
        for record in attempts
    ] == [first["attempt"], second["attempt"]]
    assert len({record.transcript_path for record in attempts}) == 2
    assert sum(record.cost_usd for record in attempts) == pytest.approx(
        case["expected_total_cost_usd"]
    )
    first_audit = audit_transcript(prior, Auditor())
    assert [item.policy for item in first_audit.violations] == [
        case["expected_first_attempt_policy"]
    ]

    _save_extraction(folder, latest["run_id"], BASELINE["cases"]["permitted"])
    assert cli.cmd_audit(score_args) == 0
    audits = scores.read_jsonl(folder / "audit.jsonl")
    assert len(audits) == case["expected_reference_emitted_audit_rows"]
    assert audits[latest["run_id"]]["violation_count"] == 0

    assert cli.cmd_scores(score_args) == 0
    [row] = scores.read_scores(folder / "scores.csv")
    assert row["strict"] == case["expected_final_strict"]
    assert row["transcript"] == attempts[-1].transcript_path


def test_reference_repeats_and_pairing() -> None:
    case = BASELINE["paired"]
    rows = [
        {
            "run_id": f"{question}-{arm}-{replicate}",
            "question": question,
            "agent": arm,
            "batch": "synthetic",
            "replicate": str(replicate),
            "verdict": {"0": "incorrect", "1": "correct"}.get(result, result),
            "strict": result if result in {"0", "1"} else "",
            "stratum": "",
        }
        for question, arm, replicate, result in case["rows"]
    ]
    scored = report.scored(rows)
    assert list(scored.unread) == case["expected_unread"]
    assert list(scored.unchecked) == case["expected_unchecked"]
    assert list(scored.dropped) == case["expected_dropped"]
    questions, means = report._question_means(scored.rows)
    assert questions == case["expected_questions"]
    assert means[Arm.WAREHOUSE].tolist() == case["expected_w_means"]
    knowledge = Arm("K")
    assert means[knowledge].tolist() == case["expected_k_means"]
    gap, _, _ = report._paired(
        scored.rows, report.FamilyRow("example", "strict", knowledge, Arm.WAREHOUSE)
    )
    assert gap.tolist() == case["expected_k_minus_w"]
    assert float(gap.mean()) == case["expected_equal_question_average"]
