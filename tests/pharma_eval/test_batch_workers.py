"""Batch workers: up to 3 questions at once, the G rule, the stops and the load stop.

The fake model holds each run at its first call until the test lets it go, so the
test decides the finish order. Every wait has a timeout, so a hang fails the test.
"""

from __future__ import annotations

import json
import queue
import threading
from collections import defaultdict
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml
from databricks.sdk import errors as sdk_errors
from databricks.sql import exc as dbsql

from pharma_eval import bench
from pharma_eval.agent import cli
from pharma_eval.agent import plan as plans
from pharma_eval.agent import runner as runners
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.config import HarnessConfig, Prices
from pharma_eval.agent.fakes import (
    dry_run_catalog,
    text_response,
    tool_response,
    tool_use,
)
from pharma_eval.agent.genie import SdkGenieClient
from pharma_eval.agent.llm import LLMError, LLMResponse
from pharma_eval.agent.registry import ToolContext, ToolRegistry, ToolSpec
from pharma_eval.agent.runner import Runner
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm, RunRecord, append_run, read_runs
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal, load_principals
from pharma_eval.warehouse.sql import DbApiBackend
from pharma_semantic.shared.cli_common import EXIT_CONFIG, EXIT_INFRA, EXIT_OK
from pharma_semantic.shared.tool_contract import Platform, ToolResult

from ._infra_fakes import FakeConnection, _raised_from
from .scores_fixtures import _record

WAIT = 10.0  # seconds: the longest any test waits for one step
GO = "rerun with --workers 1 after the user's go"
TIMES_OUT = dbsql.ServerOperationError("Query timed out: the statement was cancelled")


@dataclass
class GateLLM:
    """Per run id, a letter: o answers, f fails on infra, 9 is a 429 after the
    client's retries, q and p call run_sql and probe first. Each answer costs $1.

    With hold, each attempt waits at its first call until the test sets its gate.
    """

    letters: dict[str, str] = field(default_factory=dict)
    hold: bool = True
    started: queue.Queue[str] = field(default_factory=queue.Queue)
    gates: defaultdict[str, threading.Event] = field(
        default_factory=lambda: defaultdict(threading.Event)
    )
    threads: set[int] = field(default_factory=set)
    genie_now: int = 0
    genie_most: int = 0
    stuck: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def create(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        output_format: dict[str, Any] | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> LLMResponse:
        assert tags is not None
        run, letter = tags["run_id"], self.letters.get(tags["run_id"], "o")
        if len(messages) > 1:
            return text_response("done")
        genie = tags["arm"] == Arm.GENIE.value
        with self.lock:
            self.threads.add(threading.get_ident())
            self.genie_now += genie
            self.genie_most = max(self.genie_most, self.genie_now)
        self.started.put(run)
        try:
            if self.hold and not self.gates[run].wait(WAIT):
                self.stuck.append(run)
        finally:
            with self.lock:
                self.genie_now -= genie
        if letter == "f":
            raise LLMError("APIConnectionError: reset")
        if letter == "9":
            raise LLMError("RateLimitError: Error code: 429", status=429)
        if letter in "qp":
            name = "run_sql" if letter == "q" else "probe"
            return tool_response(tool_use(name, {"sql": "SELECT 1"}))
        return text_response(run)

    def go(self, run: str) -> None:
        self.gates[run].set()

    def next_start(self) -> str:
        return self.started.get(timeout=WAIT)


@dataclass
class Bench:
    """pharma-bench run on a fixture plan, in a thread, over one fake Runner."""

    tmp_path: Path
    monkeypatch: pytest.MonkeyPatch
    capsys: pytest.CaptureFixture[str]
    runner: Runner
    phase: dict[str, Any]
    printed: queue.Queue[str]
    taken: queue.Queue[str | None]
    thread: threading.Thread | None = None
    code: list[int] = field(default_factory=list)

    def wait_printed(self, run: str) -> None:
        """Until the calling thread has handled run's record."""
        while self.printed.get(timeout=WAIT) != run:
            pass

    @property
    def runs(self) -> Path:
        return Path(self.runner.results_dir, self.phase["name"], "runs.jsonl")

    def planned(self) -> list[plans.RunSpec]:
        """The phase's runs in plan order. It writes nothing, so a run may be going."""
        questions = load_questions(self.tmp_path / "xq.yaml").questions
        return plans.planned_runs(plans.Phase.model_validate(self.phase), questions)

    def _plan(self, **changes: object) -> Path:
        plan: dict[str, object] = {"manifest": str(self.tmp_path / "m.json")}
        plan |= {"holdout_dir": str(self.tmp_path), "holdout_questions": []}
        plan |= {"questions": [str(self.tmp_path / "xq.yaml")]}
        plan["phases"] = [self.phase | changes]
        (self.tmp_path / "plan.yaml").write_text(json.dumps(plan), encoding="utf-8")
        return self.tmp_path / "plan.yaml"

    def start(self, *flags: str, **changes: object) -> None:
        argv = ["run", "--plan", str(self._plan(**changes)), *flags]
        self.thread = threading.Thread(
            target=lambda: self.code.append(bench.main(argv)), daemon=True
        )
        self.thread.start()

    def finish(self) -> tuple[int, list[str], list[str]]:
        """The exit code, the stdout lines and the stderr lines."""
        assert self.thread is not None
        self.thread.join(WAIT)
        assert not self.thread.is_alive(), "pharma-bench run did not finish"
        out, err = self.capsys.readouterr()
        return self.code.pop(), out.splitlines(), err.splitlines()

    def run(self, *flags: str, **changes: object) -> tuple[int, list[str], list[str]]:
        self.start(*flags, **changes)
        return self.finish()


@pytest.fixture
def make_bench(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Callable[..., Bench]:
    def make(  # noqa: PLR0913
        llm: GateLLM,
        *,
        arms: str = "W",
        questions: int = 4,
        workers: int = 3,
        retries: int = 0,
        cap: float = 99,
        tools: dict[Arm, ToolRegistry] | None = None,
    ) -> Bench:
        ids = [f"XQ{n:02}" for n in range(1, questions + 1)]
        entry = {"category": "parity", "role": "FIELD_SALES", "check": "made up"}
        entries = [entry | {"id": i, "question": f"Made-up question {i}?"} for i in ids]
        text = yaml.safe_dump({"as_of": "2026-09-30", "questions": entries})
        (tmp_path / "xq.yaml").write_text(text, encoding="utf-8")
        dollar = Prices(input=0, output=5000, cache_read=0, cache_write=0)
        names = {Arm.GENIE: "genie"}
        runner = Runner(
            results_dir=tmp_path / "results",
            harness=HarnessConfig(prices=dollar, infra_retries=retries),
            arm_prompts={Arm(a): names.get(Arm(a), "warehouse") for a in arms},
            registries={
                Arm(a): (tools or {}).get(Arm(a), ToolRegistry()) for a in arms
            },
            principals=load_principals(root / "eval/config/principals.yaml"),
            llm=llm,
            as_of="2026-09-30",
        )
        monkeypatch.setattr(cli, "open_runner", lambda *args: nullcontext(runner))
        printed, taken = queue.Queue[str](), queue.Queue[str | None]()

        def print_record(record: RunRecord) -> None:
            show(record)
            printed.put(record.run_id)

        def take(pool: Any) -> list[plans.RunSpec] | None:  # noqa: ANN401
            group = pool_take(pool)
            taken.put(group[0].question.id if group else None)
            return group

        show, pool_take = cli.print_record, runners._Pool._take
        monkeypatch.setattr(cli, "print_record", print_record)
        monkeypatch.setattr(runners._Pool, "_take", take)
        phase = {"name": "P0", "sections": ["a"], "questions": ids, "seed": 7}
        phase |= {"arms": list(arms), "workers": workers, "cap_usd": cap}
        return Bench(tmp_path, monkeypatch, capsys, runner, phase, printed, taken)

    return make


@dataclass
class Pool:
    """What the pool must start next, as the test releases one run at a time.

    Questions go out in plan order and each one's arms in its seeded order. A G
    run waits while another G run is in flight. When G frees, one of the waiting G
    runs starts, and the model of the pool follows whichever one it was.
    """

    llm: GateLLM
    taken: queue.Queue[str | None]
    todo: list[list[str]]
    arm: dict[str, Arm]
    in_flight: dict[str, tuple[list[str], int]] = field(default_factory=dict)
    waiting: list[tuple[list[str], int]] = field(default_factory=list)
    genie: str | None = None
    waited: bool = False

    @classmethod
    def of(cls, llm: GateLLM, b: Bench) -> Pool:
        todo: dict[str, list[str]] = {}
        for spec in (planned := b.planned()):
            todo.setdefault(spec.question.id, []).append(spec.run_id)
        arms = {s.run_id: s.arm for s in planned}
        return cls(llm, b.taken, list(todo.values()), arms)

    def _take(self) -> tuple[list[str], int] | None:
        """The next question in plan order, as a worker takes it."""
        group = self.todo.pop(0) if self.todo else None
        question = group[0].split("_")[2] if group else None
        assert self.taken.get(timeout=WAIT) == question
        return (group, 0) if group else None

    def _starts(self, wants: list[tuple[list[str], int]], freed: bool) -> None:
        """Check the runs that start once these workers want their next runs."""
        sure = [w for w in wants if self.arm[w[0][w[1]]] is not Arm.GENIE]
        genie = [w for w in wants if self.arm[w[0][w[1]]] is Arm.GENIE]
        choice: list[tuple[list[str], int]] = []
        if freed or self.genie is None:
            choice, self.waiting = self.waiting + genie, []
        else:
            self.waiting += genie
        self.waited |= bool(self.waiting)
        count = len(sure) + bool(choice)
        seen = [self.llm.next_start() for _ in range(count)]
        expected = {g[i] for g, i in sure}
        assert expected <= set(seen), f"started {seen}, expected {expected}"
        if choice:
            [won] = [w for w in choice if w[0][w[1]] in set(seen) - expected]
            self.genie = won[0][won[1]]
            self.waiting = [w for w in choice if w is not won]
        for want in sure + ([won] if choice else []):
            self.in_flight[want[0][want[1]]] = want
        assert self.llm.genie_most <= 1

    def drive(self, workers: int) -> None:
        """Start the workers, then release the oldest run in flight until none is.

        The workers take their first questions at once, so those come in any order.
        """
        first, self.todo = self.todo[:workers], self.todo[workers:]
        taken = [self.taken.get(timeout=WAIT) for _ in first]
        assert set(taken) == {g[0].split("_")[2] for g in first}
        self._starts([(g, 0) for g in first], False)
        while self.in_flight:
            run = next(iter(self.in_flight))
            group, index = self.in_flight.pop(run)
            freed = self.arm[run] is Arm.GENIE
            if freed:
                self.genie = None
            self.llm.go(run)
            nxt = (group, index + 1) if index + 1 < len(group) else self._take()
            self._starts([nxt] if nxt else [], freed)
        assert self.llm.started.empty()


def _ids(records: list[RunRecord]) -> list[str]:
    return [r.run_id for r in records]


def test_questions_start_in_plan_order_and_arms_in_the_seeded_order(
    make_bench: Callable[..., Bench],
) -> None:
    llm = GateLLM()
    b = make_bench(llm, arms="WDN", questions=6)
    planned = b.planned()
    b.start()
    Pool.of(llm, b).drive(3)
    code, out, _ = b.finish()
    assert code == EXIT_OK and out[-1] == "section done: P0 a"
    assert sorted(_ids(read_runs(b.runs))) == sorted(s.run_id for s in planned)
    assert len(llm.threads) == 3 and not llm.stuck


def test_three_workers_write_the_same_runs_as_one(
    make_bench: Callable[..., Bench], tmp_path: Path
) -> None:
    """At 1 worker every run goes in the calling thread, in plan order."""
    got = {}
    for workers in (3, 1):
        llm = GateLLM(hold=False)
        b = make_bench(llm, arms="WDN", questions=5, workers=workers)
        b.runner.results_dir = tmp_path / f"results{workers}"
        assert b.run()[0] == EXIT_OK
        got[workers] = _ids(read_runs(b.runs))
    assert sorted(got[3]) == sorted(got[1])
    assert got[1] == [s.run_id for s in b.planned()]
    assert b.thread is not None and llm.threads == {b.thread.ident}


def _cap_stop_with_two_in_flight(b: Bench, llm: GateLLM) -> list[str]:
    """Cap $3 at $1 a run. The third finished run hits it while two are in flight."""
    b.start(cap_usd=3)
    first = {llm.next_start() for _ in range(3)}
    order = [s.run_id for s in b.planned()]
    a, x, c = sorted(first, key=order.index)
    llm.go(a)
    after_a = llm.next_start()
    llm.go(x)
    after_x = llm.next_start()
    llm.go(c)  # the cap line: no run may start from here on
    b.wait_printed(c)
    llm.go(after_a)
    llm.go(after_x)
    code, out, err = b.finish()
    assert code == bench.EXIT_CAP
    assert err[-1].startswith("cap stop: phase P0 spent $3.00")
    assert err[-2] == "sql timeouts: W=0"
    assert llm.started.empty()
    written = _ids(read_runs(b.runs))
    assert sorted(written) == sorted([a, x, c, after_a, after_x])
    assert len(out) == len(written) == 5
    return written


def test_no_run_starts_after_the_cap_and_runs_in_flight_are_kept(
    make_bench: Callable[..., Bench],
) -> None:
    llm = GateLLM()
    _cap_stop_with_two_in_flight(make_bench(llm, questions=8), llm)


def test_a_rerun_after_a_stop_with_runs_in_flight_runs_only_unfinished_ids(
    make_bench: Callable[..., Bench],
) -> None:
    llm = GateLLM()
    b = make_bench(llm, questions=8)
    finished = _cap_stop_with_two_in_flight(b, llm)
    llm.hold = False
    assert b.run(cap_usd=99)[0] == EXIT_OK
    again = _ids(read_runs(b.runs))[len(finished) :]
    assert sorted(again) == sorted(set(s.run_id for s in b.planned()) - set(finished))


def test_the_infra_stop_counts_in_a_row_in_finish_order(
    make_bench: Callable[..., Bench],
) -> None:
    """Plan order f o f f o has no 3 in a row. Finish order f f f, then o o, has."""
    llm = GateLLM()
    b = make_bench(llm, questions=40)  # 40 planned runs: the total limit is 4
    p = [s.run_id for s in b.planned()]
    llm.letters = {p[0]: "f", p[2]: "f", p[3]: "f"}
    b.start()
    assert {llm.next_start() for _ in range(3)} == set(p[:3])
    llm.go(p[0])
    assert llm.next_start() == p[3]
    llm.go(p[2])
    assert llm.next_start() == p[4]
    llm.go(p[3])
    b.wait_printed(p[3])
    llm.go(p[1])
    llm.go(p[4])
    code, _, err = b.finish()
    assert code == EXIT_INFRA
    assert "3 runs in a row" in err[-1]
    records = read_runs(b.runs)
    assert _ids(records)[:3] == [p[0], p[2], p[3]]
    assert set(_ids(records)[3:]) == {p[1], p[4]}
    in_plan_order = sorted(records, key=lambda r: p.index(r.run_id))
    assert plans.infra_stop(40, in_plan_order, 1, 1) is None


def _timing_out(principal: Principal) -> ToolRegistry:
    backend = DbApiBackend(
        Platform.DATABRICKS,
        connect=lambda p, t: FakeConnection(TIMES_OUT),
        driver_errors=(dbsql.Error,),
    )
    registry = ToolRegistry()
    BaseTools(dry_run_catalog(), backend).register(registry)
    return registry


def test_a_sql_timeout_at_three_workers_is_a_load_stop_and_a_tool_error_at_one(
    make_bench: Callable[..., Bench], principal: Principal
) -> None:
    llm = GateLLM()
    tools = {Arm.WAREHOUSE: _timing_out(principal)}
    b = make_bench(llm, tools=tools)
    p = [s.run_id for s in b.planned()]
    llm.letters = {p[1]: "q"}
    b.start()
    assert {llm.next_start() for _ in range(3)} == set(p[:3])
    llm.go(p[1])
    b.wait_printed(p[1])
    llm.go(p[0])
    llm.go(p[2])
    code, out, err = b.finish()
    assert code == EXIT_INFRA
    assert err[-2:] == [
        "sql timeouts: W=1",
        f"load stop: W sql timeout at workers 3; {GO}",
    ]
    assert llm.started.empty() and len(out) == 3
    stopped = {r.run_id: r.infra_error for r in read_runs(b.runs)}
    assert (stopped[p[1]] or "").startswith("load stop: sql timeout: query timed out")
    assert stopped[p[0]] is None and stopped[p[2]] is None

    code, _, err = b.run()
    assert code == EXIT_CONFIG and "--workers 1" in err[-1]
    assert b.run("--workers", "2")[0] == EXIT_CONFIG
    llm.hold = False
    code, out, _ = b.run("--workers", "1")
    assert code == EXIT_OK and out[-2:] == ["sql timeouts: W=1", "section done: P0 a"]
    rerun = {r.run_id: r for r in read_runs(b.runs)[3:]}
    assert set(rerun) == {p[1], p[3]}
    assert rerun[p[1]].infra_error is None and rerun[p[1]].sql_errors == 1


def _probe(error: Exception) -> ToolRegistry:
    def raise_it(tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raise error

    registry = ToolRegistry()
    registry.register(ToolSpec("probe", "probe", {"type": "object"}, raise_it))
    return registry


def _sql_429(principal: Principal) -> Exception:
    refused = dbsql.RequestError("rate limited", context={"http-code": 429})
    backend = DbApiBackend(
        Platform.DATABRICKS,
        connect=lambda p, t: FakeConnection(refused),
        driver_errors=(dbsql.Error,),
    )
    with pytest.raises(InfraError) as caught:
        backend.execute("SELECT 1", principal, 1, 1)
    return caught.value


def _genie_429(principal: Principal) -> Exception:
    @dataclass
    class Genie:
        def start_conversation(self, **_: object) -> None:
            refused = sdk_errors.TooManyRequests("429")
            raise _raised_from(TimeoutError("retries timed out"), refused)

    @dataclass
    class Workspace:
        genie: Genie = field(default_factory=Genie)

    with pytest.raises(InfraError) as caught:
        SdkGenieClient(Workspace()).start_conversation("space", "hi")
    return caught.value


@pytest.mark.parametrize("source", ["model", "sql", "genie"])
def test_a_429_after_retries_at_three_workers_is_a_load_stop(
    make_bench: Callable[..., Bench], principal: Principal, source: str
) -> None:
    """With a retry left, a load stop still runs once."""
    llm = GateLLM()
    tools: dict[Arm, ToolRegistry] = {}
    if source != "model":
        made = _sql_429 if source == "sql" else _genie_429
        tools[Arm.WAREHOUSE] = _probe(made(principal))
    b = make_bench(llm, tools=tools, retries=1)
    p = [s.run_id for s in b.planned()]
    llm.letters = {p[1]: "9" if source == "model" else "p"}
    b.start()
    assert {llm.next_start() for _ in range(3)} == set(p[:3])
    llm.go(p[1])
    b.wait_printed(p[1])
    llm.go(p[0])
    llm.go(p[2])
    code, _, err = b.finish()
    assert code == EXIT_INFRA
    assert err[-1] == f"load stop: W rate limit at workers 3; {GO}"
    records = read_runs(b.runs)
    assert _ids(records).count(p[1]) == 1 and len(records) == 3
    [stopped] = [r for r in records if r.run_id == p[1]]
    assert (stopped.infra_error or "").startswith("load stop: rate limit: ")


def test_at_most_one_g_run_is_in_flight(make_bench: Callable[..., Bench]) -> None:
    llm = GateLLM()
    b = make_bench(llm, arms="GW", questions=6)
    b.start()
    Pool.of(llm, b).drive(3)
    assert b.finish()[0] == EXIT_OK
    assert llm.genie_most == 1 and not llm.stuck


def test_a_worker_waiting_for_g_keeps_the_seeded_arm_order(
    make_bench: Callable[..., Bench],
) -> None:
    """Pool fails on any run that starts out of its question's seeded order."""
    llm = GateLLM()
    b = make_bench(llm, arms="WGDN", questions=6)
    planned = b.planned()
    b.start()
    pool = Pool.of(llm, b)
    pool.drive(3)
    assert b.finish()[0] == EXIT_OK
    assert pool.waited, "no worker waited for G; pick another fixture seed"
    by_question = defaultdict(list)
    for record in read_runs(b.runs):
        by_question[record.question_id].append(record.arm)
    seeded = defaultdict(list)
    for spec in planned:
        seeded[spec.question.id].append(spec.arm)
    assert by_question == seeded


def _load_stop(run_id: str) -> RunRecord:
    return _record(run_id, infra=f"{plans.LOAD_STOP}sql timeout: query timed out")


@pytest.mark.parametrize("rule", ["total", "in a row", "exhaustion"])
def test_load_stop_records_use_none_of_the_infra_budget(
    make_bench: Callable[..., Bench], rule: str
) -> None:
    """Each case would stop or skip a run if its load stop records counted."""
    down = [_record(f"f{n}", infra="InfraError: down") for n in range(2)]
    stops = [_load_stop(f"r{n}") for n in range(3)]
    if rule == "total":  # 10 planned runs: the limit is 2, and in a row needs 2 each
        assert plans.infra_stop(10, [down[0], *stops], 2, 1) is None
        return
    if rule == "in a row":  # 100 planned runs: the limit is 10
        assert plans.infra_stop(100, [down[0], *stops, down[1]], 1, 1) is None
        return
    llm = GateLLM(hold=False)
    b = make_bench(llm, questions=2, workers=1, retries=1)
    p = [s.run_id for s in b.planned()]
    for _ in range(2):
        append_run(b.runs, _load_stop(p[0]))
    code, _, _ = b.run("--workers", "1")
    assert code == EXIT_OK
    assert _ids(read_runs(b.runs))[2:] == p


def test_workers_above_the_plan_refuse(make_bench: Callable[..., Bench]) -> None:
    b = make_bench(GateLLM(hold=False), workers=2)
    code, _, err = b.run("--workers", "3")
    assert code == EXIT_CONFIG and "--workers 3 is refused" in err[-1]
    assert not b.runs.exists()


@dataclass
class SharedCursor:
    """Holds each statement until a second thread runs one too."""

    both: threading.Barrier
    description: Any = (("n",),)

    def execute(self, sql: str) -> None:
        self.both.wait()

    def fetchmany(self, size: int) -> list[Any]:
        return [(1,)]

    def close(self) -> None:
        return None


@dataclass
class SharedConnection:
    """Notes every thread that opens a cursor on it."""

    both: threading.Barrier
    users: set[int] = field(default_factory=set)

    def cursor(self) -> SharedCursor:
        self.users.add(threading.get_ident())
        return SharedCursor(self.both)

    def close(self) -> None:
        return None


def test_two_threads_never_share_a_backend_connection(principal: Principal) -> None:
    """Two statements in flight at once, on two threads, as one principal."""
    both = threading.Barrier(2, timeout=WAIT)
    opened: list[SharedConnection] = []

    def connect(p: Principal, timeout_s: int) -> SharedConnection:
        opened.append(conn := SharedConnection(both))
        return conn

    backend = DbApiBackend(Platform.DATABRICKS, connect, (dbsql.Error,))
    errors: list[BaseException] = []

    def run() -> None:
        try:
            for _ in range(2):
                assert backend.execute("SELECT 1", principal, 5, 5).rows == [[1]]
        except BaseException as exc:  # noqa: BLE001 - the test thread asserts
            errors.append(exc)

    threads = [threading.Thread(target=run, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
    assert not errors and len(opened) == 2
    assert all(len(conn.users) == 1 for conn in opened)
    backend.close()
    assert backend._connections == {}
