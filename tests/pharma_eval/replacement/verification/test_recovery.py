"""Phase 5A. Reopen section, conversation and billing stores after interruptions."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from typing import Literal
from unittest.mock import patch

import mlflow
import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from tests.pharma_eval.replacement.attempts.test_recovery import (
    CTX,
    USAGE,
    inputs,
    request,
)
from tests.pharma_eval.replacement.attempts.test_recovery import tracking as tracking
from tests.pharma_eval.replacement.sections.test_section import (
    RULES,
    plan,
    result,
    saved,
)

from pharma_eval import budget
from pharma_eval.benchmark import (
    Dispatch,
    Price,
    Receipt,
    SectionRules,
    create_attempt_store,
    run_attempt,
    run_section,
)
from pharma_eval.experiment import Manifest
from pharma_eval.graph import build_agent


@pytest.mark.usefixtures("tracking")
@pytest.mark.parametrize("pause", ["before_model", "after_tools"])
def test_continue_once(
    tmp_path: Path, pause: Literal["before_model", "after_tools"]
) -> None:
    calls: list[str] = []
    model = FakeMessagesListChatModel(
        responses=[request("read"), AIMessage("42", usage_metadata=USAGE)]
    )
    db = str(
        create_attempt_store(tmp_path / "attempt.db", experiment_id=CTX.experiment_id)
    )
    with (
        patch.object(type(model), "bind_tools", return_value=model),
        patch.object(type(model), "_generate", wraps=model._generate) as generate,
    ):
        with SqliteSaver.from_conn_string(db) as store:
            agent = build_agent(
                model, inputs=inputs(calls), checkpointer=store, thread_limit=2
            )
            first = run_attempt(agent, question="Total?", context=CTX, pause=pause)
        assert first.status == "interrupted"
        assert calls == ([] if pause == "before_model" else ["read"])
        assert generate.call_count == len(calls)
        incomplete = mlflow.get_trace(first.trace_id)
        assert incomplete and incomplete.data.spans
        incomplete.data.spans.clear()
        with SqliteSaver.from_conn_string(db) as store:
            agent = build_agent(
                model, inputs=inputs(calls), checkpointer=store, thread_limit=2
            )
            with (
                patch.object(mlflow, "get_trace", return_value=incomplete),
                pytest.raises(ValueError, match="Missing attempt trace"),
            ):
                run_attempt(
                    agent, question=None, context=CTX, resume_from=first.trace_id
                )
            with pytest.raises(ValueError):
                run_attempt(
                    agent,
                    question=None,
                    context=replace(CTX, role="MARKET_ACCESS"),
                    resume_from=first.trace_id,
                )
            last = run_attempt(
                agent, question=None, context=CTX, resume_from=first.trace_id
            )
            assert last.status == "answered" and last.answer == "42"
            assert (
                last.attempt_id == first.attempt_id
                and last.previous_trace_id == first.trace_id
            )
            assert last.checkpoint_id != first.checkpoint_id
            for trace in (first.trace_id, last.trace_id):
                with pytest.raises(ValueError, match="reconciliation"):
                    run_attempt(agent, question=None, context=CTX, resume_from=trace)
        assert calls == ["read"] and generate.call_count == 2
        assert first.usage + last.usage == (USAGE, USAGE)
        (read,) = first.artifacts + last.artifacts
        assert read["statements"][0]["statement_id"] == "read-1"


def charges(price: Price) -> list[tuple[str, int | None]]:
    with closing(sqlite3.connect(price.ledger.path)) as db:
        return db.execute(
            "SELECT operation, actual FROM charges ORDER BY rowid"
        ).fetchall()


@pytest.mark.usefixtures("tracking")
def test_lost_completion(tmp_path: Path) -> None:
    """A completed trace and settled ledger survive a failed section checkpoint."""
    path = tmp_path / "section"
    price = Price(budget.initialize(tmp_path / "ledger"), budget.Service.GATEWAY, 100)
    manifest = plan(2)
    create_attempt_store(tmp_path / "conversation", experiment_id=manifest.digest)
    completed: list[Receipt] = []

    def execute(job: Dispatch) -> Receipt:
        context = replace(
            CTX,
            attempt_id=job.attempt_id,
            run_id=job.scenario.run_id,
            question_id=job.scenario.question_id,
            experiment_id=job.manifest_digest,
        )
        model = FakeMessagesListChatModel(
            responses=[AIMessage("42", usage_metadata=USAGE)]
        )
        with (
            SqliteSaver.from_conn_string(str(tmp_path / "conversation")) as store,
            patch.object(type(model), "bind_tools", return_value=model),
        ):
            agent = build_agent(
                model, inputs=inputs([]), checkpointer=store, thread_limit=2
            )
            answer = run_attempt(agent, question="Total?", context=context)
        receipt = Receipt(
            attempt_id=answer.attempt_id,
            trace_id=answer.trace_id,
            checkpoint_id=answer.checkpoint_id,
            status=answer.status,
            billed_micros=80,
        )
        completed.append(receipt)
        with closing(sqlite3.connect(path)) as db:
            db.execute("""CREATE TRIGGER crash BEFORE INSERT ON checkpoints
                        BEGIN SELECT RAISE(FAIL,'lost checkpoint'); END""")
        return receipt

    with pytest.raises(sqlite3.IntegrityError, match="lost checkpoint"):
        run_section(path, manifest, "d1", RULES, execute, workers=1, price=price)
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TRIGGER crash")
    (receipt,) = completed
    assert receipt.status == "answered"
    trace = mlflow.get_trace(receipt.trace_id)
    assert trace and trace.info.tags["attempt_id"] == receipt.attempt_id
    assert saved(path).active == (manifest.phase.schedule()[0].run_id,)
    for resume in (False, True, True):
        with pytest.raises(ValueError, match="reconciliation"):
            run_section(
                path,
                manifest,
                "d1",
                RULES,
                execute,
                workers=1,
                price=price,
                resume=resume,
            )
    assert completed == [receipt] and charges(price) == [(receipt.attempt_id, 80)]


@pytest.mark.parametrize("fault", ["unknown", "overrun", "settlement", "dispatch"])
def test_uncertain_spend(tmp_path: Path, fault: str) -> None:
    path = tmp_path / "section"
    price = Price(budget.initialize(tmp_path / "ledger"), budget.Service.GATEWAY, 100)
    manifest = plan(2)
    calls: list[str] = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job.attempt_id)
        if fault == "dispatch":
            raise TimeoutError
        if fault == "settlement":
            with closing(sqlite3.connect(price.ledger.path)) as db:
                db.execute("""CREATE TRIGGER crash BEFORE UPDATE ON charges
                        BEGIN SELECT RAISE(FAIL,'lost settlement'); END""")
        return result(job, "infra_error", 101 if fault == "overrun" else 80).model_copy(
            update={"billed_micros": None} if fault == "unknown" else {}
        )

    report = run_section(path, manifest, "d1", RULES, execute, workers=1, price=price)
    assert report == saved(path) and report.stop == "reconcile"
    (attempt,) = calls
    if fault == "dispatch":
        assert report.active == report.planned[:1] and not report.finished
    else:
        (row,) = report.finished
        assert row.receipt.attempt_id == attempt
    if fault in ("dispatch", "unknown"):
        with pytest.raises(ValueError, match="Unresolved spend"):
            _ = report.billed_micros
    for resume in (False, True, True):
        with pytest.raises(ValueError, match="reconciliation"):
            run_section(
                path,
                manifest,
                "d1",
                RULES,
                execute,
                workers=1,
                price=price,
                resume=resume,
            )
    with pytest.raises(budget.BudgetStopError, match=r"exceeded|unsettled"):
        budget.reserve(price.ledger, "other", budget.Service.SNOWFLAKE_SQL, 1)
    assert calls == [attempt] and charges(price) == [
        (attempt, 101 if fault == "overrun" else None)
    ]


@pytest.mark.parametrize(
    "pin",
    [
        "commit",
        "lock",
        "plan",
        "dataset_hash",
        "revision",
        "prompts",
        "tools",
        "model",
        "extractor",
        "layer",
        "graph",
        "analysis",
        "seed",
        "rules",
        "ledger",
        "ceiling",
        "service",
    ],
)
def test_resume_pins(tmp_path: Path, pin: str) -> None:
    path = tmp_path / "section"
    manifest = plan(2)
    price = Price(budget.initialize(tmp_path / "ledger"), budget.Service.GATEWAY, 100)
    calls: list[str] = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job.attempt_id)
        return result(job, cost=50)

    paused = run_section(
        path, manifest, "d1", RULES, execute, workers=1, price=price, stop_after=1
    )
    assert paused.stop == "paused"
    changed = manifest.model_dump()
    new_price = price
    rules = RULES
    match pin:
        case "seed":
            changed["phase"]["seed"] += 1
        case "ledger":
            new_price = replace(price, ledger=budget.initialize(tmp_path / "other"))
        case "ceiling":
            new_price = replace(price, ceiling_micros=101)
        case "service":
            new_price = replace(price, service=budget.Service.DATABRICKS_SQL)
        case "rules":
            rules = SectionRules(cap_micros=RULES.cap_micros, infra_retries=0)
        case _:
            changed[pin] = "f" * len(changed[pin])
    candidate = Manifest.model_validate(changed)
    with pytest.raises(ValueError, match="Changed manifest or section rules"):
        run_section(
            path,
            candidate,
            "d1",
            rules,
            execute,
            workers=1,
            price=new_price,
            resume=True,
        )
    assert saved(path) == paused and len(calls) == 1
    done = run_section(
        path, manifest, "d1", RULES, execute, workers=1, price=price, resume=True
    )
    assert done.stop is None and not done.pending()
    assert [row.run_id for row in done.finished] == list(paused.planned)
    assert len(set(calls)) == len(calls) == 2
    assert charges(price) == [(attempt, 50) for attempt in calls]


def test_cumulative_cap(tmp_path: Path) -> None:
    path = tmp_path / "section"
    manifest = plan(3)
    price = Price(
        budget.initialize(tmp_path / "ledger"), budget.Service.GATEWAY, 25_000_000
    )
    calls: list[str] = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job.attempt_id)
        return result(job, "infra_error" if len(calls) == 1 else "answered", 25_000_000)

    first = run_section(path, manifest, "d1", RULES, execute, workers=1, price=price)
    assert first.stop == "cap" and first.billed_micros == 25_000_000
    assert (
        run_section(path, manifest, "d1", RULES, execute, workers=1, price=price)
        == first
    )
    stopped = run_section(
        path, manifest, "d1", RULES, execute, workers=1, price=price, resume=True
    )
    assert stopped.stop == "budget" and stopped.billed_micros == 50_000_000
    assert stopped.pending() == list(first.planned[1:])
    assert [r.run_id for r in stopped.finished] == [first.planned[0]] * 2
    for _ in range(2):
        with pytest.raises(ValueError, match="reconciliation"):
            run_section(
                path,
                manifest,
                "d1",
                RULES,
                execute,
                workers=1,
                price=price,
                resume=True,
            )
    assert len(set(calls)) == len(calls) == 2
    assert charges(price) == [(attempt, 25_000_000) for attempt in calls]


@pytest.mark.parametrize("signal", ["sql_timeout", "rate_limit"])
def test_drain_and_resume(tmp_path: Path, signal: str) -> None:
    """B3 seed and arms with four invented questions and simulated receipts."""
    path = tmp_path / "section"
    base = plan(4, ("W", "K", "D", "N"))
    phase = base.phase.model_copy(
        update={"name": "b3", "sections": ("s1",), "seed": 1542980334}
    )
    manifest = base.model_copy(update={"phase": phase})
    expected = [
        f"b3_{arm}_KQ0{q}_r1"
        for q, arms in ((1, "KNDW"), (3, "WNDK"), (2, "WDNK"), (4, "NWKD"))
        for arm in arms
    ]
    start = Barrier(3, timeout=10)
    calls: list[Dispatch] = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job)
        if job.workers == 1:
            # The historical resume reserve applies only to this window.
            return result(job, cost=25_000_000 if len(calls) <= 5 else 100)
        start.wait()
        if job.scenario.run_id == expected[4]:
            return result(job, "infra_error", 200).model_copy(
                update={
                    "sql_timeouts": int(signal == "sql_timeout"),
                    "rate_limited": signal == "rate_limit",
                }
            )
        deadline = monotonic() + 10
        while saved(path).stop != signal:
            if monotonic() > deadline:
                pytest.fail("load stop never reached durable checkpoint")
            sleep(0.01)
        return result(job, cost=100)

    paused = run_section(path, manifest, "s1", RULES, execute)
    assert paused == saved(path) and paused.stop == signal and not paused.active
    assert list(paused.planned) == expected
    assert paused.finished[0].run_id == expected[4]
    assert {row.run_id for row in paused.finished} == set(expected[::4][:3])
    assert paused.billed_micros == 400
    with pytest.raises(ValueError, match="one worker"):
        run_section(path, manifest, "s1", RULES, execute, workers=3, resume=True)
    assert len(calls) == 3
    capped = run_section(path, manifest, "s1", RULES, execute, workers=1, resume=True)
    assert capped.stop == "cap" and capped.billed_micros == 50_000_400
    assert capped.finished[:3] == paused.finished and len(calls) == 5
    done = run_section(path, manifest, "s1", RULES, execute, workers=1, resume=True)
    assert not done.pending() and done.stop is None and not done.active
    again = run_section(path, manifest, "s1", RULES, execute, workers=1, resume=True)
    assert again.finished == done.finished and again.billed_micros == 50_001_600
    assert again.sql_timeouts["W"] == int(signal == "sql_timeout")
    assert [j.scenario.run_id for j in calls[3:]] == [
        r for r in expected if r not in (expected[0], expected[8])
    ]
    assert len({j.attempt_id for j in calls}) == len(calls) == 17
    assert again.attempts[expected[4]] == tuple(
        "trace-" + j.attempt_id for j in calls if j.scenario.run_id == expected[4]
    )


def test_retry_window(tmp_path: Path) -> None:
    """Reopening does not reset exhausted retries. Explicit resume retains charges."""
    path = tmp_path / "section"
    manifest = plan(3)
    calls: list[Dispatch] = []

    def execute(job: Dispatch) -> Receipt:
        calls.append(job)
        return result(job, "infra_error" if len(calls) in (2, 3) else "answered", 100)

    first = run_section(path, manifest, "d1", RULES, execute, workers=1)
    one, two, three = first.planned
    assert first.stop == "infra_total" and first.pending() == [three]
    assert first.billed_micros == 300
    assert run_section(path, manifest, "d1", RULES, execute, workers=1) == first
    assert len(calls) == 3
    for _ in range(2):
        done = run_section(path, manifest, "d1", RULES, execute, workers=1, resume=True)
        assert done.stop is None and not done.pending() and done.billed_micros == 500
        assert done.finished[:3] == first.finished
        assert [j.scenario.run_id for j in calls] == [one, two, two, two, three]
        assert len({j.attempt_id for j in calls}) == 5
        assert len(done.attempts[two]) == 3
