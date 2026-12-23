"""Compare the offline section with its recorded baseline.

record.py lists the recorded values and the command that rebuilds the files.
"""

import re
from collections import Counter

import pytest
from pydantic import JsonValue
from tests.pharma_eval.replacement.baseline.record import (
    CASES,
    RECORDED,
    WRONG,
    Files,
    Recording,
    build,
    load,
)

from pharma_eval.benchmark import SectionReport

SOURCE = "pharma_eval.strict.v2"
DEMO_RUNS = ("demo_W_Q1_r1", "demo_K_Q1_r1", "demo_K_Q2_r1", "demo_W_Q2_r1")


@pytest.fixture(scope="module")
def built() -> Files:
    return build()


def recorded(name: str) -> Recording:
    return load((RECORDED / f"{name}.json").read_text(encoding="utf-8"))


def attempts(report: SectionReport) -> list[str]:
    return [row.receipt.attempt_id for row in report.finished]


def test_the_recorded_files_match_a_fresh_build(built: Files) -> None:
    assert {path.name for path in RECORDED.iterdir()} == set(built)
    for name, text in built.items():
        assert (RECORDED / name).read_bytes().decode() == text, name


def test_a_second_build_changes_nothing(built: Files) -> None:
    assert build() == built


@pytest.mark.parametrize("name", CASES)
def test_the_recorded_files_hold_no_machine_or_random_value(name: str) -> None:
    text = (RECORDED / f"{name}.json").read_text(encoding="utf-8")

    assert not re.search(r"/Users/|/home/|/private/|/var/folders/|/tmp", text)
    assert not re.search(r"\btr-[0-9a-f]{32}\b", text)
    # UUIDs, which LangGraph uses for its checkpoints.
    assert not re.search(r"\b[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", text)


@pytest.mark.parametrize("name", ["demo", "demo-wrong-answer"])
def test_a_resumed_demo_runs_only_the_unfinished_cases(name: str) -> None:
    demo = recorded(name)
    init, resume, replay = (demo.steps[step] for step in ("init", "resume", "replay"))

    assert tuple(run.run_id for run in demo.schedule) == DEMO_RUNS
    assert init.section.stop == "paused"
    assert init.executor_calls == DEMO_RUNS[:1]
    assert resume.section.stop is None
    assert resume.executor_calls == DEMO_RUNS[1:]
    assert resume.section.finished[:1] == init.section.finished
    assert replay.executor_calls == ()
    assert replay.model_requests == ()
    assert replay.section == resume.section
    assert replay.result == resume.result


def test_a_resumed_section_repeats_no_finished_or_retried_run() -> None:
    costs = recorded("costs")
    init, resume = costs.steps["init"], costs.steps["resume"]
    planned = [run.run_id for run in costs.schedule]
    failed = planned[1]

    # Three runs before the pause. The second one fails once.
    assert init.executor_calls == (planned[0], failed, failed, planned[2])
    assert resume.executor_calls == tuple(planned[3:])
    calls = Counter(init.executor_calls + resume.executor_calls)
    assert calls == {run: 2 if run == failed else 1 for run in planned}
    assert resume.section.finished[:4] == init.section.finished
    assert len(set(attempts(resume.section))) == 7


def test_the_section_cost_includes_the_failed_attempt() -> None:
    costs = recorded("costs")

    assert costs.steps["init"].result == {
        "stop": "paused",
        "billed_micros": 1_000 + 250 + 2_000 + 3_000,
    }
    assert costs.steps["resume"].result == {
        "stop": None,
        "billed_micros": 1_000 + 250 + 2_000 + 3_000 + 4_000 + 5_000 + 6_000,
    }


def test_an_unknown_cost_stops_the_section_and_stays_unknown() -> None:
    costs = recorded("costs-unknown")
    init, resume = costs.steps["init"], costs.steps["resume"]

    assert init.result == {"stop": "reconcile", "billed_micros": "Unresolved spend"}
    assert init.section.finished[-1].receipt.billed_micros is None
    assert resume.result == {"refused": "Section requires reconciliation"}
    assert resume.executor_calls == ()
    assert resume.section == init.section


def test_the_scores_tell_a_wrong_answer_from_a_right_one() -> None:
    def strict(value: int) -> tuple[JsonValue, ...]:
        return ({"name": "strict", "value": value, "source": SOURCE},)

    right, wrong = recorded("demo"), recorded("demo-wrong-answer")

    assert right.scores == {run: strict(1) for run in DEMO_RUNS}
    assert wrong.scores == {run: strict(int(run != WRONG)) for run in DEMO_RUNS}
    # The answer changes the score, never the plan or the attempts.
    assert wrong.manifest_digest == right.manifest_digest
    assert wrong.schedule == right.schedule
    assert wrong.steps["replay"].section == right.steps["replay"].section


def test_every_attempt_sends_a_saved_prompt_and_the_tools_in_order() -> None:
    demo = recorded("demo")
    sent: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
    for step in demo.steps.values():
        for request in step.model_requests:
            match request:
                case {
                    "run_id": str(run),
                    "body": {
                        "messages": [{"content": {"file": str(file)}}, *_],
                        "tools": list(tools),
                    },
                }:
                    names = tuple(re.findall(r"'name': '(\w+)'", str(tools)))
                    sent.setdefault(run, []).append((file, names))
                case _:
                    pytest.fail(f"Unexpected request: {request}")

    order = ("list_tables", "describe_table", "run_sql")
    assert tuple(sent) == DEMO_RUNS
    prompts = {}
    for run, requests in sent.items():
        # Two agent requests, then one extraction request without tools.
        assert [names for _, names in requests] == [order, order, ()]
        prompts[run] = [file for file, _ in requests]
        assert prompts[run][0] == prompts[run][1]
        assert all((RECORDED / file).stat().st_size for file in prompts[run])
    first_w, first_k, second_k, second_w = (prompts[run] for run in DEMO_RUNS)
    assert first_w == second_w
    assert first_k == second_k
    assert first_w[0] != first_k[0]
    assert first_w[2] == first_k[2]
