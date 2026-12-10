"""SF-002 step 1.5: the warehouse source on the manifest, each record and the report."""

from __future__ import annotations

import argparse
import json
import subprocess  # noqa: TID251 - the tests build a git repo
from dataclasses import replace
from pathlib import Path
from typing import get_args

import pytest

from pharma_eval import bench, records
from pharma_eval.agent import cli, prompts
from pharma_eval.agent import plan as plans
from pharma_eval.agent.config import (
    ConfigError,
    HarnessConfig,
    Principal,
    WarehouseSource,
    load_principals,
)
from pharma_eval.agent.fakes import ScriptedLLM, text_response
from pharma_eval.agent.manifest import check_manifest, write_manifest
from pharma_eval.agent.registry import ToolRegistry
from pharma_eval.agent.runner import Runner
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm, Role, RunRecord, append_run, read_runs
from pharma_eval.scoring.report import one_warehouse

from ._harness_fakes import QUESTIONS, _plan
from ._harness_fakes import no_credentials as no_credentials
from ._harness_fakes import prepared_harness as prepared_harness
from .scores_fixtures import _record

AS_OF = "2026-09-30"
HARNESS = HarnessConfig(model="m", max_turns=25, max_tokens=9)


class StopError(Exception):
    """Ends a command once the stand-in has seen its arguments."""


def test_the_record_values_match_warehouse_source() -> None:
    values = [s.value for s in WarehouseSource]
    assert list(records.WAREHOUSE_NAMES) == values
    assert list(get_args(records.WarehouseName)) == values


def test_a_subcommand_sees_the_warehouse_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[argparse.Namespace] = []

    def fake_run(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setenv("WAREHOUSE_SOURCE", "snowflake")
    monkeypatch.setattr(bench, "cmd_run", fake_run)
    assert bench.main(["run", "--plan", "p.yaml"]) == 0
    assert [a.warehouse_source for a in seen] == [WarehouseSource.SNOWFLAKE]


def test_cmd_run_passes_the_warehouse_source_to_open_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By position, so the stand-ins that take *args alone still fit."""
    calls: list[tuple[object, ...]] = []

    def fake_open_runner(*args: object) -> None:
        calls.append(args)
        raise StopError

    monkeypatch.setattr(cli, "open_runner", fake_open_runner)
    plan = _plan(tmp_path)
    args = argparse.Namespace(plan=plan, resume=None, workers=None)
    args.warehouse_source = WarehouseSource.SNOWFLAKE
    with pytest.raises(StopError):
        bench.cmd_run(args)
    [call] = calls
    assert call[4] is WarehouseSource.SNOWFLAKE


def test_open_runner_stops_a_snowflake_run_until_sf_012(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_credentials: dict[Role, Principal],
) -> None:
    """W passes the arm check, then the stop-gap refuses the unwired backend."""
    monkeypatch.delattr(cli, "databricks_backend")
    plan = plans.load_plan(_plan(tmp_path))
    snowflake = WarehouseSource.SNOWFLAKE
    with (
        pytest.raises(
            ConfigError, match=r"^Snowflake runs are not wired until SF-012$"
        ),
        cli.open_runner(plan, [Arm.WAREHOUSE], [], AS_OF, snowflake),
    ):
        pass


@pytest.mark.parametrize("source", list(WarehouseSource))
def test_the_runner_stamps_its_warehouse_on_each_record(
    root: Path, tmp_path: Path, source: WarehouseSource
) -> None:
    runner = Runner(
        results_dir=tmp_path,
        harness=HARNESS,
        arm_prompts={Arm.WAREHOUSE: "warehouse"},
        registries={Arm.WAREHOUSE: ToolRegistry()},
        principals=load_principals(root / "eval/config/principals.yaml"),
        llm=ScriptedLLM([text_response("Done.")]),
        as_of=AS_OF,
        warehouse_source=source,
    )
    question = load_questions(QUESTIONS).by_id("Q1")
    runner.run_one(plans.RunSpec("B1", Arm.WAREHOUSE, question, 1))
    [record] = read_runs(runner.runs_path)
    assert record.warehouse_source == source.value


def test_a_record_without_a_stamp_reads_as_databricks(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    stamped = replace(_record("R2"), warehouse_source="snowflake")
    old = json.loads(_record("R1").to_json())
    del old["warehouse_source"]
    path.write_text(json.dumps(old) + "\n", encoding="utf-8")
    append_run(path, stamped)
    got = [r.warehouse_source for r in read_runs(path)]
    assert got == ["databricks", "snowflake"]
    bad = json.loads(stamped.to_json()) | {"warehouse_source": "fabric"}
    with pytest.raises(ValueError, match="unknown warehouse_source 'fabric'"):
        RunRecord.from_dict(bad)


def test_the_score_row_carries_the_stamp() -> None:
    columns = records.NEW_SCORES_COLUMNS
    assert columns.index("warehouse_source") < len(columns) - 6


def test_a_report_refuses_mixed_warehouses() -> None:
    old = {"run_id": "R1"}
    assert one_warehouse([old, {"warehouse_source": ""}]) == "databricks"
    assert one_warehouse([{"warehouse_source": "snowflake"}]) == "snowflake"
    rows = [old, {"warehouse_source": "snowflake"}]
    with pytest.raises(ConfigError, match=r"mix warehouses \(1 databricks, 1 snow"):
        one_warehouse(rows)


def _git(repo: Path, *args: str) -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *who, *args], cwd=repo, check=True)  # noqa: S603, S607


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("a", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "tip")
    (tmp_path / "holdout").mkdir()
    (tmp_path / "holdout/H1.yaml").write_text("q1", encoding="utf-8")
    (knowledge := tmp_path / "knowledge").mkdir()
    (knowledge / "k.yaml").write_text("k: 1", encoding="utf-8")
    monkeypatch.setattr(prompts, "REPO_KNOWLEDGE_DIR", knowledge)
    return repo


@pytest.mark.parametrize("written", list(WarehouseSource))
def test_the_manifest_holds_the_warehouse_of_a_snowflake_run(
    tmp_path: Path, repo: Path, written: WarehouseSource
) -> None:
    """A Databricks manifest leaves the field out; check_manifest refuses a manifest
    of the other warehouse."""
    path, holdout = tmp_path / "m.json", tmp_path / "holdout"
    common = (HARNESS, "space", holdout, repo)
    write_manifest(path, *common, as_of=AS_OF, warehouse_source=written)
    stamp = json.loads(path.read_text(encoding="utf-8")).get("warehouse_source")
    assert stamp == (None if written is WarehouseSource.DATABRICKS else "snowflake")
    check_manifest(path, *common, as_of=AS_OF, warehouse_source=written)
    [other] = set(WarehouseSource) - {written}
    with pytest.raises(ConfigError, match="warehouse_source differs"):
        check_manifest(path, *common, as_of=AS_OF, warehouse_source=other)
