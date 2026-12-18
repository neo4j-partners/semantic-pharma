"""Offline section transitions with synthetic attempt receipts."""

import hashlib
from collections.abc import Callable
from pathlib import Path
from threading import Barrier, Lock
from time import sleep

import mlflow
import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.messages.ai import UsageMetadata
from langgraph.checkpoint.sqlite import SqliteSaver

from pharma_eval import budget
from pharma_eval.arms import ArmInputs
from pharma_eval.benchmark import (
    Dispatch,
    Price,
    Receipt,
    SectionReport,
    SectionRules,
    create_attempt_store,
    run_attempt,
    run_section,
)
from pharma_eval.experiment import Manifest, Phase
from pharma_eval.graph import build_agent
from pharma_eval.tool_context import Arm, AttemptContext, AttemptStatus


def plan(n: int = 1, arms: tuple[Arm, ...] = ("W",)) -> Manifest:
    phase = Phase(
        name="b3-dry",
        sections=("d1",),
        questions=tuple(f"KQ{i + 1:02}" for i in range(n)),
        arms=arms,
        seed=647153806,
        workers=3,
    )
    return Manifest(
        phase=phase,
        platform="databricks",
        commit="0" * 40,
        lock="1" * 64,
        plan="2" * 64,
        dataset_hash="3" * 64,
        revision="4" * 64,
        prompts="5" * 64,
        tools="6" * 64,
        model="7" * 64,
        extractor="8" * 64,
        layer="9" * 64,
        graph="a" * 64,
        analysis="b" * 64,
    )


def result(job: Dispatch, status: AttemptStatus = "answered", cost: int = 0) -> Receipt:
    return Receipt(
        attempt_id=job.attempt_id,
        trace_id="trace-" + job.attempt_id,
        checkpoint_id="checkpoint-" + job.attempt_id,
        status=status,
        billed_micros=cost,
    )


def test_retry(tmp_path: Path) -> None:
    manifest = plan()
    rules = SectionRules(cap_micros=50000, infra_retries=1)
    calls = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job.attempt_id)
        return (
            result(job, "infra_error", 20000)
            if len(calls) == 1
            else result(job, "answered", 30000)
        )

    db = tmp_path / "section.db"
    report = run_section(db, manifest, "d1", rules, execute, workers=1)
    assert report.stop == "cap"
    assert report.billed_micros == 50000
    assert len(set(calls)) == 2
    assert report.attempts == {"b3-dry_W_KQ01_r1": tuple("trace-" + i for i in calls)}
    again = run_section(db, manifest, "d1", rules, execute, workers=1, resume=True)
    assert again.attempts == report.attempts and len(calls) == 2


RULES = SectionRules(cap_micros=5_000_000, infra_retries=1)


def saved(path: Path) -> SectionReport:
    with SqliteSaver.from_conn_string(str(path)) as store:
        snap = store.get({"configurable": {"thread_id": "section"}})
        assert snap
        return SectionReport.model_validate_json(snap["channel_values"]["report"])


@pytest.mark.parametrize("workers", [1, 2, 3])
def test_order(tmp_path: Path, workers: int) -> None:
    manifest = plan(7, ("W", "G", "D", "N"))
    started: list[str] = []
    first = Barrier(workers, timeout=5)
    genie = Lock()

    def execute(job: Dispatch) -> Receipt:
        started.append(job.scenario.run_id)
        if len(started) <= workers:
            first.wait()
        if job.scenario.arm == "G":
            assert genie.acquire(blocking=False)
            sleep(0.005)
            genie.release()
        return result(job)

    report = run_section(
        tmp_path / "order", manifest, "d1", RULES, execute, workers=workers
    )
    assert report.stop is None
    assert sorted(started) == sorted(report.planned)
    if workers == 1:
        assert started == list(report.planned)
    for question in manifest.phase.questions:
        assert [r for r in started if question in r] == [
            s.run_id for s in manifest.phase.schedule() if s.question_id == question
        ]


@pytest.mark.parametrize("signal", ["sql_timeout", "rate_limit"])
def test_load(tmp_path: Path, signal: str) -> None:
    db = tmp_path / "section"
    manifest = plan(5)
    runs = [s.run_id for s in manifest.phase.schedule()]
    start = Barrier(3, timeout=5)

    def execute(job: Dispatch) -> Receipt:
        start.wait()
        if job.scenario.run_id == runs[1]:
            return result(job, "infra_error", 100).model_copy(
                update={
                    "sql_timeouts": int(signal == "sql_timeout"),
                    "rate_limited": signal == "rate_limit",
                }
            )
        for _ in range(200):
            if saved(db).stop:
                return result(job, cost=200)
            sleep(0.01)
        raise AssertionError

    report = run_section(db, manifest, "d1", RULES, execute)
    assert report.stop == signal and report.billed_micros == 500
    assert report.finished[0].run_id == runs[1]
    assert {r.run_id for r in report.finished} == set(runs[:3])
    assert saved(db) == report
    with pytest.raises(ValueError, match="one worker"):
        run_section(db, manifest, "d1", RULES, result, resume=True, workers=2)

    def recover(job: Dispatch) -> Receipt:
        return result(job).model_copy(update={"sql_timeouts": 1})

    done = run_section(db, manifest, "d1", RULES, recover, resume=True, workers=1)
    assert done.stop is None and len(done.attempts[runs[1]]) == 2
    assert done.sql_timeouts == {"W": 3 + int(signal == "sql_timeout")}
    assert [r.run_id for r in done.finished[3:]] == [runs[1], *runs[3:]]


def test_windows(tmp_path: Path) -> None:
    db = tmp_path / "windows"
    manifest = plan(5)

    def down(job: Dispatch) -> Receipt:
        return result(job, "infra_error", 100)

    stopped = run_section(db, manifest, "d1", RULES, down, workers=1)
    assert stopped.stop == "infra_total" and len(stopped.finished) == 2

    def expensive(job: Dispatch) -> Receipt:
        return result(job, cost=25_000_000)

    for size in (4, 6):
        section = run_section(
            db, manifest, "d1", RULES, expensive, resume=True, workers=1
        )
        assert section.stop == "cap" and len(section.finished) == size
    final = run_section(db, manifest, "d1", RULES, expensive, resume=True, workers=1)
    assert final.stop is None and final.billed_micros == 125_000_200
    assert [len(ids) for ids in final.attempts.values()] == [3, 1, 1, 1, 1]


def test_b3(tmp_path: Path) -> None:
    manifest = plan().model_copy(
        update={
            "phase": Phase(
                name="b3",
                sections=("s1",),
                questions=tuple(f"PQ{i:02}" for i in range(1, 91)),
                arms=("W", "K", "D", "N"),
                workers=3,
                seed=1542980334,
            )
        }
    )
    rules = SectionRules(cap_micros=78_000_000, infra_retries=0)
    db = tmp_path / "b3"

    def down(job: Dispatch) -> Receipt:
        return result(job, "infra_error")

    report = run_section(db, manifest, "s1", rules, down)
    assert len(report.planned) == 360 and report.stop == "infra_streak"
    # Independent shuffle of the public b3.yaml identifiers, in section order.
    assert hashlib.sha256("\n".join(report.planned).encode()).hexdigest() == (
        "01fdd50d3c2331fbfdb84990676f45ae8d72542ceb74cf6e0b9619f205b09ac3"
    )
    assert report.planned[:4] == tuple(f"b3_{arm}_PQ23_r1" for arm in "NDWK")
    assert {row.run_id for row in report.finished} >= {
        "b3_N_PQ23_r1",
        "b3_W_PQ57_r1",
        "b3_K_PQ32_r1",
    }


def test_dry(tmp_path: Path) -> None:
    manifest = plan(1, ("W", "K", "D", "N", "G"))
    db = tmp_path / "dry"
    report = run_section(db, manifest, "d1", RULES, result)
    assert [row.run_id for row in report.finished] == [
        f"b3-dry_{a}_KQ01_r1" for a in "GNDWK"
    ]
    with pytest.raises(ValueError, match="Changed manifest"):
        run_section(
            db,
            manifest.model_copy(update={"dataset_hash": "f" * 64}),
            "d1",
            RULES,
            result,
            resume=True,
        )
    with pytest.raises(ValueError, match="Changed manifest"):
        run_section(
            db,
            manifest,
            "d1",
            RULES.model_copy(update={"cap_micros": 1}),
            result,
            resume=True,
        )


@pytest.mark.parametrize(
    "failure", ["unknown", "wrong", "raised", "duplicate", "interrupted", "failed"]
)
def test_uncertain(tmp_path: Path, failure: str) -> None:
    db = tmp_path / "closed"
    manifest = plan(3)
    seen = []

    def execute(job: Dispatch) -> Receipt:
        seen.append(job.attempt_id)
        if failure == "raised":
            raise TimeoutError
        if failure == "unknown":
            return result(job).model_copy(update={"billed_micros": None})
        if failure == "wrong":
            return result(job).model_copy(update={"attempt_id": "foreign"})
        if failure == "duplicate":
            return result(job).model_copy(update={"trace_id": "duplicate"})
        return result(job, "interrupted" if failure == "interrupted" else "failed")

    report = run_section(db, manifest, "d1", RULES, execute, workers=1)
    assert report.stop == ("fatal" if failure == "failed" else "reconcile")
    with pytest.raises(ValueError, match="reconciliation"):
        run_section(db, manifest, "d1", RULES, execute, workers=1, resume=True)
    assert len(seen) == (2 if failure == "duplicate" else 1)


def test_priced(tmp_path: Path) -> None:
    db = tmp_path / "priced"
    manifest = plan(2)
    ledger = budget.initialize(tmp_path / "ledger")
    price = Price(ledger, budget.Service.GATEWAY, 30_000_000)

    def execute(job: Dispatch) -> Receipt:
        with pytest.raises(budget.BudgetStopError, match="unsettled"):
            budget.reserve(ledger, "another", price.service, 1)
        return result(job, cost=25_000_000)

    with pytest.raises(ValueError, match="worker"):
        run_section(db, manifest, "d1", RULES, execute, price=price)
    rules = SectionRules(cap_micros=78_000_000, infra_retries=1)
    report = run_section(db, manifest, "d1", rules, execute, workers=1, price=price)
    assert report.stop == "budget" and report.billed_micros == 25_000_000
    with pytest.raises(budget.BudgetStopError, match="cumulative"):
        budget.reserve(ledger, "another", price.service, 30_000_000)


def test_owner(tmp_path: Path) -> None:
    db = tmp_path / "owned"
    manifest = plan(2)

    def execute(job: Dispatch) -> Receipt:
        assert job.scenario.run_id in saved(db).active
        with pytest.raises(BlockingIOError):
            run_section(db, manifest, "d1", RULES, result, resume=True)
        return result(job, cost=5_000_000)

    for resume in (False, True):
        report = run_section(
            db, manifest, "d1", RULES, execute, workers=1, resume=resume
        )
        assert len(report.finished) == 1 + resume and not report.active


def test_exhaustion(tmp_path: Path) -> None:
    manifest = plan()
    db = tmp_path / "retry"
    rules = SectionRules(cap_micros=1_000_000, infra_retries=0)

    def down(job: Dispatch) -> Receipt:
        return result(job, "infra_error")

    failed = run_section(db, manifest, "d1", rules, down)
    assert failed.stop is None and failed.finished[0].receipt.status == "infra_error"
    assert run_section(db, manifest, "d1", rules, result) == failed
    done = run_section(db, manifest, "d1", rules, result, resume=True)
    assert [row.receipt.status for row in done.finished] == ["infra_error", "answered"]


def test_trace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    eid = mlflow.create_experiment(
        "sections", artifact_location=(tmp_path / "artifacts").as_uri()
    )
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", eid)
    manifest = plan()
    create_attempt_store(tmp_path / "attempt", experiment_id=manifest.digest)
    try:
        with SqliteSaver.from_conn_string(str(tmp_path / "attempt")) as store:
            model = FakeMessagesListChatModel(
                responses=[
                    AIMessage(
                        "42",
                        usage_metadata=UsageMetadata(
                            input_tokens=4, output_tokens=1, total_tokens=5
                        ),
                    )
                ]
            )
            agent = build_agent(
                model,
                inputs=ArmInputs(
                    "Answer", (), None, "W", "databricks", "FIELD_SALES", "example"
                ),
                checkpointer=store,
                thread_limit=2,
            )

            def execute(job: Dispatch) -> Receipt:
                run = job.scenario
                context = AttemptContext(
                    run.run_id,
                    "FIELD_SALES",
                    (),
                    "databricks",
                    "example",
                    job.attempt_id,
                    run.arm,
                    run.question_id,
                    job.manifest_digest,
                )
                attempt = run_attempt(
                    agent,
                    question="How many units in the example batch?",
                    context=context,
                )
                return Receipt(
                    attempt_id=attempt.attempt_id,
                    trace_id=attempt.trace_id,
                    checkpoint_id=attempt.checkpoint_id,
                    status=attempt.status,
                    billed_micros=0,
                )

            report = run_section(tmp_path / "section", manifest, "d1", RULES, execute)
            assert report.stop is None
            (row,) = report.finished
            assert row.receipt.status == "answered"
            state = agent.get_state(
                {"configurable": {"thread_id": row.receipt.attempt_id}}
            )
            assert (
                state.config["configurable"]["checkpoint_id"]
                == row.receipt.checkpoint_id
            )
            trace = mlflow.get_trace(report.attempts[row.run_id][0])
            assert trace and trace.info.tags["manifest"] == manifest.digest
            assert trace.info.tags["attempt_id"] == row.receipt.attempt_id
    finally:
        reset()


def test_refill_and_drain(tmp_path: Path) -> None:
    """The second slot exhausts three runs while earlier slots are still busy."""
    manifest = plan(40)
    runs = [s.run_id for s in manifest.phase.schedule()]
    db = tmp_path / "streak"
    start = Barrier(3, timeout=5)

    def execute(job: Dispatch) -> Receipt:
        index = runs.index(job.scenario.run_id)
        if index < 3:
            start.wait()
        if index in (0, 2):
            for _ in range(200):
                if saved(db).stop == "infra_streak":
                    return result(job)
                sleep(0.01)
            raise AssertionError
        return result(job, "infra_error")

    report = run_section(
        db, manifest, "d1", SectionRules(cap_micros=1_000_000, infra_retries=0), execute
    )
    assert report.stop == "infra_streak"
    assert [r.run_id for r in report.finished[:3]] == [runs[1], runs[3], runs[4]]
    assert sorted(r.run_id for r in report.finished) == sorted(runs[:5])


def test_interrupted_dispatch(tmp_path: Path) -> None:
    class Crash(BaseException):
        pass

    db = tmp_path / "crash"
    manifest = plan()
    price = Price(budget.initialize(tmp_path / "ledger"), budget.Service.GATEWAY, 5000)

    def execute(job: Dispatch) -> Receipt:
        raise Crash

    with pytest.raises(Crash):
        run_section(db, manifest, "d1", RULES, execute, price=price, workers=1)
    assert saved(db).active == ("b3-dry_W_KQ01_r1",)
    with pytest.raises(ValueError, match="reconciliation"):
        run_section(
            db, manifest, "d1", RULES, result, price=price, workers=1, resume=True
        )
    with pytest.raises(budget.BudgetStopError, match="unsettled"):
        budget.reserve(price.ledger, "different", price.service, 1)
