"""0E. Synthetic finish order, load stop and serial recovery."""

from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future
from contextvars import Context
from pathlib import Path
from queue import Queue
from threading import Barrier, Event
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.func import task
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

SECTION = "v1/section2"
GENIE, SQL, WAITING, OTHER, LAST = PLAN = [
    f"{SECTION}/fake/q{i}/{arm}/r1/1" for i, arm in enumerate("GWGND")
]
RETRY = SQL[:-1] + "2"


def thread(identity: str) -> RunnableConfig:
    return {"configurable": {"thread_id": identity}}


def test_stop_and_restore(tmp_path: Path) -> None:
    db = str(tmp_path / "checkpoints.db")
    calls: list[str] = []
    config = thread(SECTION)
    other = thread("v1/section1")
    sibling = SQL.replace(SECTION, "v1/section1")
    with SqliteSaver.from_conn_string(db) as store:
        graph = workflow(store, calls)
        graph.invoke({"pending": PLAN, "finished": []}, config)
        stopped = graph.get_state(config)
        assert stopped.interrupts[0].value == "sql timeout"
        assert stopped.values == {
            "pending": [RETRY, WAITING, LAST],
            "finished": [SQL, OTHER, GENIE],
        }
        assert Counter(calls) == Counter([GENIE, SQL, OTHER])
        sibling_graph = workflow(store, [])
        sibling_graph.invoke({"pending": [sibling], "finished": []}, other)
        assert not sibling_graph.get_state(other).next
        assert graph.get_state(config).values == stopped.values

    with SqliteSaver.from_conn_string(db) as store:
        graph = workflow(store, calls)
        graph.invoke(Command(resume=3), config)
        assert graph.get_state(config).interrupts[0].value == "resume with one worker"
        assert Counter(calls) == Counter([GENIE, SQL, OTHER])
        graph.invoke(Command(resume=1), config)
        final = graph.get_state(config)
        assert not final.next
        assert final.values == {
            "pending": [],
            "finished": [SQL, OTHER, GENIE, RETRY, WAITING, LAST],
        }
        assert Counter(calls) == Counter([*PLAN, RETRY])
        assert calls[3:] == [RETRY, WAITING, LAST]
        assert graph.get_state(other).values == {"pending": [], "finished": [sibling]}
        for identity in [*calls, sibling]:
            saved = attempt.compile(checkpointer=store).get_state(thread(identity))
            assert saved.values == {
                "identity": identity,
                "result": "sql timeout" if identity == SQL else "ok",
            }


class Attempt(TypedDict, total=False):
    identity: str
    result: str


def query(state: Attempt) -> Attempt:
    return {"result": "sql timeout" if state["identity"] == SQL else "ok"}


attempt = (
    StateGraph(Attempt).add_node(query).add_edge(START, "query").add_edge("query", END)
)


class Section(TypedDict):
    pending: list[str]
    finished: list[str]


def admit(pending: list[str], active: list[str]) -> list[str]:
    batch: list[str] = []
    for identity in pending.copy():
        if len(active) + len(batch) == 3:
            break
        if "/G/" in identity and any("/G/" in item for item in active + batch):
            continue
        pending.remove(identity)
        batch.append(identity)
    return batch


def dispatch_attempts(
    state: Section, run: Callable[[str], Future[str]], release: dict[str, Event]
) -> Section:
    pending = state["pending"].copy()
    finished: list[str] = []
    active: dict[Future[str], str] = {}
    completed: Queue[Future[str]] = Queue()
    retry: list[str] = []
    while active or (pending and not retry):
        if not retry:
            for identity in admit(pending, list(active.values())):
                future = run(identity)
                active[future] = identity
                future.add_done_callback(completed.put)
        done = completed.get(timeout=10)
        identity = active.pop(done)
        finished.append(identity)
        if done.result() == "sql timeout":
            retry.append(identity[:-1] + "2")
        # Release the synthetic stragglers only after consuming each result.
        if identity == SQL:
            release[OTHER].set()
        if identity == OTHER:
            release[GENIE].set()
    return {"pending": retry + pending, "finished": finished}


def workflow(
    store: SqliteSaver, calls: list[str]
) -> CompiledStateGraph[Section, None, Section, Section]:
    child = attempt.compile(checkpointer=store)
    started = Barrier(3, timeout=5)
    release = {OTHER: Event(), GENIE: Event()}

    @task
    def run(identity: str) -> str:
        calls.append(identity)
        if identity in (GENIE, SQL, OTHER):
            started.wait()
            if identity in release:
                assert release[identity].wait(5)
        # Independent attempt thread, outside the section's checkpoint namespace.
        result = Context().run(
            lambda: child.invoke(Attempt(identity=identity), thread(identity))
        )
        return str(result["result"])

    def dispatch(state: Section) -> Section:
        return dispatch_attempts(state, run, release)

    def recover(state: Section) -> Section:
        # A rejected resume is replayed on re-entry. Ask again at a new interrupt.
        workers = interrupt("sql timeout")
        while workers != 1:
            workers = interrupt("resume with one worker")
        finished = state["finished"].copy()
        for identity in state["pending"]:
            outcome = run(identity).result()
            assert outcome == "ok"
            finished.append(identity)
        return {"pending": [], "finished": finished}

    return (
        StateGraph(Section)
        .add_node(dispatch)
        .add_node(recover)
        .add_edge(START, "dispatch")
        .add_conditional_edges(
            "dispatch", lambda state: "recover" if state["pending"] else END
        )
        .add_edge("recover", END)
        .compile(checkpointer=store)
    )
