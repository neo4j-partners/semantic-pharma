"""pharma-bench: run a benchmark plan, and write the input manifest it checks.

pharma-bench run --plan <plan.yaml> [--resume <section>] [--workers N]
                                                          runs one section, then exits
pharma-bench manifest --plan <plan.yaml>

The plan file names the manifest, the question files, the holdout folder and the
phases. run runs the first section, in plan order, with a pending run, under
eval/results/<phase>/, and prints "section done: <phase> <section>" last, or "plan
done" when no run is pending. A run is exhausted when all 1 + infra_retries attempts
failed on infra. Only --resume reruns it, with its section's unfinished runs. The
records that call writes alone count for its stops, and RESERVE_USD is its cap.
A cap stop exits 4 and an infra stop 3, per section, with the stop line last. Both
commands load the plan's harness file, so its manifest pins its model.

The section runs on the phase's workers, or fewer with --workers, never more. Above
1 worker, a SQL timeout or a rate-limit refusal is a load stop: the run's record has
infra_error starting "load stop: ", the section stops and exits 3. Such records count
toward no infra limit. A section whose records hold one runs again only with
--workers 1. At each section's end and at any stop, a line counts the block's SQL
timeouts per arm, before the last line.
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

from pharma_eval.agent import cli
from pharma_eval.agent import plan as plans
from pharma_eval.agent.config import WarehouseSource, load_harness_config
from pharma_eval.agent.manifest import write_manifest
from pharma_eval.agent.runner import Runner, sql_timeouts
from pharma_eval.records import RunRecord, read_runs
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import EXIT_INFRA, EXIT_OK

EXIT_CAP = 4


class PhaseStopError(Exception):
    """A phase stop: its line and its exit code."""


def _workers(
    phase: plans.Phase, records: list[RunRecord], place: int, workers: int | None
) -> int:
    """The section's worker count: the phase's, or a lower --workers."""
    if workers is not None and not 1 <= workers <= phase.workers:
        why = f"phase {phase.name} runs at most {phase.workers} workers"
        raise ConfigError(f"--workers {workers} is refused: {why}")
    held = any(plans.is_load_stop(r) for r in records if r.replicate == place)
    if held and workers != 1:
        section = f"section {phase.sections[place - 1]} of phase {phase.name}"
        raise ConfigError(f"{section} holds a load stop; rerun it with --workers 1")
    return phase.workers if workers is None else workers


def _timeouts(phase: plans.Phase, records: list[RunRecord]) -> str:
    counts = Counter[str]()
    for record in records:
        counts[record.arm.value] += sql_timeouts(record)
    return "sql timeouts: " + " ".join(
        f"{a.value}={counts[a.value]}" for a in phase.arms
    )


def _run_phase(
    phase: plans.Phase,
    planned: list[plans.RunSpec],
    root: Runner,
    resume: str | None,
    workers: int | None,
) -> bool:
    def check(*new: RunRecord) -> None:
        for record in new:
            cli.print_record(record)
        records.extend(new)
        for record in filter(plans.is_load_stop, new):
            kind = (record.infra_error or "").removeprefix(plans.LOAD_STOP)
            why = f"{record.arm.value} {kind.partition(':')[0]} at workers {count}"
            go = "rerun with --workers 1 after the user's go"
            raise PhaseStopError(f"{plans.LOAD_STOP}{why}; {go}", EXIT_INFRA)
        mine = records[old:] if resume else records
        cap, spent = (reserve, mine) if resume else (phase, records)
        if line := plans.cap_stop(cap, spent, place, root.harness.billed_multiplier):
            raise PhaseStopError(line, EXIT_CAP)
        if line := plans.infra_stop(len(section), mine, attempts, place):
            raise PhaseStopError(line, EXIT_INFRA)

    runner = replace(root, results_dir=root.results_dir / phase.name)
    records = read_runs(runner.runs_path) if runner.runs_path.exists() else []
    old, attempts = len(records), 1 + runner.harness.infra_retries
    failed = Counter(
        r.run_id for r in records if r.infra_error and not plans.is_load_stop(r)
    )
    done = {i for i, n in failed.items() if n >= attempts and not resume}
    done |= {r.run_id for r in records if r.infra_error is None}
    if resume:
        place = phase.sections.index(resume) + 1
    elif left := plans.pending_runs(planned, done):
        place = left[0].replicate
    else:
        return False
    count = _workers(phase, records, place, workers)
    runner = replace(runner, workers=count)
    spend = {"name": f"{phase.name} reserve", "cap_usd": plans.RESERVE_USD}
    reserve = phase.model_copy(update=spend)
    section = [s for s in planned if s.replicate == place]
    try:
        check()
        runner.run_all(plans.pending_runs(section, done), on_record=check)
    except BaseException:
        print(_timeouts(phase, records[old:]), file=sys.stderr)
        raise
    print(_timeouts(phase, records[old:]))
    print(f"section done: {phase.name} {phase.sections[place - 1]}")
    return True


def cmd_run(args: argparse.Namespace) -> int:
    # run_main sets warehouse_source; a parser used without it reads databricks.
    source = getattr(args, "warehouse_source", WarehouseSource.DATABRICKS)
    plan = plans.load_plan(args.plan)
    sets = cli.load_question_sets(plan.questions, plan.holdout_questions)
    as_of, questions = cli.merge_question_sets(sets)
    by_id = {q.id: q for q in questions}
    named = list(dict.fromkeys(i for p in plan.phases for i in p.questions))
    if unknown := [i for i in named if i not in by_id]:
        raise ConfigError(f"plan {args.plan} names unknown question ids {unknown}")
    arms = list(dict.fromkeys(a for p in plan.phases for a in p.arms))
    used = [by_id[i] for i in named]
    if not (phases := [p for p in plan.phases if args.resume in (None, *p.sections)]):
        raise ConfigError(f"plan {args.plan} has no section {args.resume}")
    try:
        with cli.open_runner(plan, arms, used, as_of, source) as r:
            for phase in phases:
                planned = plans.planned_runs(phase, used)
                if _run_phase(phase, planned, r, args.resume, args.workers):
                    return EXIT_OK
    except PhaseStopError as stop:
        print(stop.args[0], file=sys.stderr)
        return int(stop.args[1])
    print("plan done")
    return EXIT_OK


def cmd_manifest(args: argparse.Namespace) -> int:
    plan = plans.load_plan(args.plan)
    harness = load_harness_config(plan.harness)
    # run_main sets warehouse_source; a parser used without it reads databricks.
    source = getattr(args, "warehouse_source", WarehouseSource.DATABRICKS)
    # A Snowflake run has no Genie space, so its manifest records "".
    space = cli.genie_space_id(harness, source)
    sets = cli.load_question_sets(plan.questions, plan.holdout_questions)
    as_of, _ = cli.merge_question_sets(sets)
    write_manifest(
        plan.manifest,
        harness,
        space,
        plan.holdout_dir,
        Path.cwd(),
        as_of=as_of,
        warehouse_source=source,
    )
    print(plan.manifest)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pharma-bench")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (("run", cmd_run), ("manifest", cmd_manifest)):
        command = sub.add_parser(name)
        command.add_argument("--plan", type=Path, required=True)
        command.set_defaults(func=func)
    sub.choices["run"].add_argument("--resume", metavar="SECTION")
    sub.choices["run"].add_argument("--workers", type=int, metavar="N")
    return parser


def main(argv: list[str] | None = None) -> int:
    return cli.run_main("pharma-bench", build_parser(), argv)
