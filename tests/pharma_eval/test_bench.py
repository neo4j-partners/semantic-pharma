"""pharma-bench run: the start checks, the phase order, resume and the stops."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from pharma_eval import bench
from pharma_eval.agent import cli
from pharma_eval.agent import plan as plans
from pharma_eval.agent.config import HarnessConfig, Prices
from pharma_eval.agent.fakes import text_response, tool_response, tool_use
from pharma_eval.agent.llm import LLMError, LLMRequestError, LLMResponse
from pharma_eval.agent.manifest import Manifest, run_setup
from pharma_eval.agent.registry import ToolRegistry
from pharma_eval.agent.runner import Runner
from pharma_eval.bench import EXIT_CAP
from pharma_eval.records import Arm, append_run, read_runs
from pharma_eval.warehouse.principals import Principal, load_principals
from pharma_semantic.shared.cli_common import EXIT_CONFIG, EXIT_INFRA, EXIT_OK
from pharma_settings.roles import Role

from ._harness_fakes import ENDPOINTS, PHASE, QUESTIONS, SECRET, _plan
from ._harness_fakes import no_credentials as no_credentials
from ._harness_fakes import prepared_harness as prepared_harness
from .scores_fixtures import _record

P0 = {"sections": ["a", "b"], "questions": ["Q1", "Q2", "Q3", "Q4"]}


@pytest.mark.parametrize(
    "case",
    [
        ({"phases": [PHASE | {"workers": 4}]}, "phases.0.workers"),
        ({"phases": [PHASE | {"questions": ["Q1", "Q99"]}]}, "ids ['Q99']"),
        ({"manifest": "none.json"}, "cannot read none.json"),
        ({}, "manifest stop: holdout_dir differs"),
    ],
)
def test_run_checks_the_plan_and_the_manifest_before_any_backend(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    no_credentials: dict[Role, Principal],
    case: tuple[dict[str, Any], str],
) -> None:
    """Exit 2, reason last. The manifest names another holdout than the plan."""
    changes, reason = case
    keys = {k for p in no_credentials.values() for k in p.credential_keys}
    for key in keys | ENDPOINTS.keys():
        monkeypatch.setenv(key, SECRET)
    fields: dict[str, object] = {"commit": "a" * 40, "genie_space_id": SECRET}
    fields |= {"holdout_dir": "/x", "holdout_sha256": "b" * 64}
    fields |= {"knowledge_snapshot": "sha256:" + "c" * 64, "knowledge_chars": 1}
    fields["run_setup"] = run_setup(cli.load_harness_config(Path()))
    (tmp_path / "m.json").write_text(Manifest.model_validate(fields).model_dump_json())
    monkeypatch.delattr(cli, "databricks_backend")
    plan = _plan(tmp_path, **changes)
    assert bench.main(["run", "--plan", str(plan)]) == EXIT_CONFIG
    assert reason in capsys.readouterr().err.splitlines()[-1]


@dataclass
class OutcomeLLM:
    """Per call: o answers for $1, t uses a tool for $1, f fails on infra, r refused."""

    letters: str
    calls: int = 0

    def create(self, **kwargs: object) -> LLMResponse:
        self.calls += 1
        if (letter := self.letters[self.calls - 1]) in "fr":
            raise LLMError("reset") if letter == "f" else LLMRequestError("403")
        if letter == "t":
            return tool_response(tool_use("x", {}))
        return text_response(str(self.calls))


def _fake_setup(  # noqa: PLR0913, PLR0917
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    letters: str,
    old: str,
    retries: int = 0,
    billed: float = 1.0,
) -> Path:
    """Earlier records of section a: o for $1 at list price, f one infra attempt.
    The harness bills billed times the list price."""
    runs = tmp_path / "results/P0/runs.jsonl"
    for n, letter in enumerate(old, start=1):
        record = _record(f"P0_W_Q{n}_r1", infra="InfraError" if letter == "f" else None)
        append_run(runs, replace(record, cost_usd=float(letter == "o")))
    dollar = Prices(input=0, output=5000, cache_read=0, cache_write=0)
    runner = Runner(
        results_dir=tmp_path / "results",
        harness=HarnessConfig(
            prices=dollar, infra_retries=retries, billed_multiplier=billed
        ),
        arm_prompts={Arm.WAREHOUSE: "warehouse"},
        registries={Arm.WAREHOUSE: ToolRegistry()},
        principals=load_principals(root / "eval/config/principals.yaml"),
        llm=OutcomeLLM(letters),
        as_of="2026-10-01",
    )
    monkeypatch.setattr(cli, "open_runner", lambda *args: nullcontext(runner))
    return runs


def test_phases_run_in_order_and_a_rerun_starts_no_finished_run(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    phases = [PHASE | {"sections": ["a", "b"]}, PHASE | {"name": "P1"}]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "H").write_text("holdout: true\n" + QUESTIONS.read_text())
    plan = str(_plan(tmp_path, phases=phases, questions=[], holdout_questions=["H"]))
    _fake_setup(root, tmp_path, monkeypatch, "ooo", "")
    done = [f"section done: {s}" for s in ("P0 a", "P0 b", "P1 a")] + ["plan done"]
    for last in done:
        assert bench.main(["run", "--plan", plan]) == EXIT_OK
        assert capsys.readouterr().out.splitlines()[-1] == last
    runs = [read_runs(tmp_path / "results" / p / "runs.jsonl") for p in ("P0", "P1")]
    assert [[r.final_answer for r in phase] for phase in runs] == [["1", "2"], ["3"]]
    assert {r.holdout for phase in runs for r in phase} == {True}


@pytest.mark.parametrize(
    "case",
    [
        ("oo", "", bench.EXIT_CAP, "cap stop: phase P0 spent $2.00", 0),
        ("o", "ooo", bench.EXIT_CAP, "cap stop: phase P0 spent $2.00", 1),
        ("", "ffo", EXIT_INFRA, "infra stop: 2 infra attempts", 2),
        ("f", "fo", EXIT_INFRA, "infra stop: 2 infra attempts", 1),
        ("ff", "", EXIT_INFRA, "infra stop: 2 infra attempts", 0),
        ("", "fr", EXIT_CONFIG, "model request refused", 2),
        ("oooo", "oo", bench.EXIT_CAP, "cap stop: phase P0 spent $2.00", 2),
        ("", "tftf", bench.EXIT_CAP, "cap stop: phase P0 spent $2.00", 2),
    ],
)
def test_a_phase_stops_at_its_cap_and_its_infra_limit(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: tuple[str, str, int, str, int],
) -> None:
    earlier, letters, code, stop, new = case
    runs = _fake_setup(root, tmp_path, monkeypatch, letters, earlier)
    plan = _plan(tmp_path, phases=[PHASE | P0 | {"cap_usd": 2}])
    assert bench.main(["run", "--plan", str(plan)]) == code
    out, err = capsys.readouterr()
    assert stop in err.splitlines()[-1]
    assert len(read_runs(runs)) - len(earlier) == len(out.splitlines()) == new


def test_a_phase_cap_counts_the_billed_spend(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Runs of $1 list price billed at 1.5 times reach the $3 cap on the second."""
    runs = _fake_setup(root, tmp_path, monkeypatch, "ooo", "", billed=1.5)
    plan = _plan(tmp_path, phases=[PHASE | P0 | {"cap_usd": 3}])
    assert bench.main(["run", "--plan", str(plan)]) == bench.EXIT_CAP
    out, err = capsys.readouterr()
    assert "cap stop: phase P0 spent $3.00" in err.splitlines()[-1]
    assert len(read_runs(runs)) == len(out.splitlines()) == 2


@pytest.mark.parametrize(
    "case",
    [
        ("fooo", [], "oooo", EXIT_OK, "section done: P0 b", 4, 0),
        ("fooo", [], "oooo", EXIT_OK, "section done: P0 a", 1, 1),
        ("fooo", ["--resume", "a"], "o", EXIT_OK, "section done: P0 a", 1, 0),
        ("fo", ["--resume", "a"], "ooo", EXIT_CAP, "P0 reserve spent $2.00", 2, 0),
        ("ff", ["--resume", "a"], "oo", EXIT_CAP, "P0 reserve spent $2.00", 2, 0),
        ("ffooooo", ["--resume", "a"], "oo", EXIT_CAP, "P0 reserve spent $2.00", 2, 0),
        ("o", ["--resume", "zz"], "", EXIT_CONFIG, "has no section zz", 0, 0),
    ],
)
def test_only_a_resume_reruns_an_exhausted_run(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: tuple[str, list[str], str, int, str, int, int],
) -> None:
    earlier, resume, letters, code, last, new, retries = case
    runs = _fake_setup(root, tmp_path, monkeypatch, letters, earlier, retries)
    monkeypatch.setattr(plans, "RESERVE_USD", 2)
    plan = _plan(tmp_path, phases=[PHASE | P0 | {"cap_usd": 5}])
    assert bench.main(["run", "--plan", str(plan), *resume]) == code
    out, err = capsys.readouterr()
    assert last in (err or out).splitlines()[-1]
    assert len(read_runs(runs)) - len(earlier) == new
