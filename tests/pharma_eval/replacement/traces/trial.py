"""Synthetic section and independent attempt checkpoints for 0B and 0E."""

from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict
from unittest.mock import Mock

import mlflow
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from mlflow.entities import Link, LiveSpan, SpanType, Trace
from mlflow.genai.scorers import scorer
from mlflow.tracking import MlflowClient

from pharma_eval.agent.llm import LLMClient, LLMResponse
from pharma_eval.scoring.answer_schema import AnswerSchema, Fact
from pharma_eval.scoring.compare import fact_holds
from pharma_eval.scoring.extract import Extraction, Extractor, Scrubber

TOTAL = Fact(
    name="hidden_reference",
    type="value",
    tolerance="exact",
    weight="main",
    key_source="spec",
    prompt="What total was reported?",
    key=7,
)

SECTION = "v1/section1"
CASE = SECTION + "/fake/question1/W/r1"
FIRST, SECOND = CASE + "/1", CASE + "/2"
PLAN = ((FIRST, "failed"), (SECOND, "paused"), (SECOND, "completed"))


def thread(identity: str) -> RunnableConfig:
    return {"configurable": {"thread_id": identity}}


class Section(TypedDict):
    case: str
    traces: list[str]


def dispatch(state: Section) -> Section:
    traces = [interrupt(step) for step in PLAN]
    return {"case": state["case"], "traces": traces}


class Attempt(TypedDict, total=False):
    identity: str
    query: str
    answer: str


def usage(total: int) -> None:
    with mlflow.start_span(name="model", span_type=SpanType.LLM) as span:
        span.set_attribute(
            "mlflow.chat.tokenUsage",
            {"input_tokens": total - 1, "output_tokens": 1, "total_tokens": total},
        )


def read(state: Attempt) -> Attempt:
    forbidden = state["identity"] == FIRST
    usage(5 if forbidden else 7)
    query = "q1" if forbidden else "q2"
    with mlflow.start_span(name="read", span_type=SpanType.TOOL) as span:
        span.set_inputs({"args": {"statement": "PRIVATE"}})
        span.set_outputs(
            {
                "query_id": query,
                "forbidden": forbidden,
                "rows": ["PRIVATE"],
                "diagnostics": {"error": "PRIVATE"},
            }
        )
    if forbidden:
        raise ConnectionError("synthetic interruption after execution")
    return {"query": query}


def answer(state: Attempt) -> Attempt:
    assert state["query"] == "q2"
    usage(9)
    with mlflow.start_span(name="unrelated") as span:
        span.set_outputs({"answer": "99"})
    return {"answer": "lookup on warehouse found 7."}


def mask(span: LiveSpan) -> None:
    if span.name == "read":
        span.set_inputs({"args": {"statement": "[masked]"}})
        span.set_outputs({k: span.outputs[k] for k in ("query_id", "forbidden")})


def execute(db: Path) -> list[str]:
    section = (
        StateGraph(Section)
        .add_node(dispatch)
        .add_edge(START, "dispatch")
        .add_edge("dispatch", END)
    )
    attempt = (
        StateGraph(Attempt)
        .add_node(read)
        .add_node(answer)
        .add_edge(START, "read")
        .add_edge("read", "answer")
        .add_edge("answer", END)
    )
    with SqliteSaver.from_conn_string(str(db)) as store:
        schedule = section.compile(checkpointer=store)
        schedule.invoke({"case": CASE, "traces": []}, thread(SECTION))
        with mlflow.start_span(name="section") as parent:
            parent.set_inputs({"case": CASE})
            link = Link.from_dict(
                {"trace_id": parent.trace_id, "span_id": parent.span_id}
            )
    for identity, stage in PLAN:
        with SqliteSaver.from_conn_string(str(db)) as store:
            schedule = section.compile(checkpointer=store)
            pending = schedule.get_state(thread(SECTION)).interrupts
            assert tuple(pending[0].value) == (identity, stage)
            graph = attempt.compile(checkpointer=store, interrupt_before=["answer"])
            config = thread(identity)
            initial: Attempt | None = {"identity": identity}
            if stage == "completed":
                checkpoint = graph.get_state(config)
                assert checkpoint.next == ("answer",)
                assert checkpoint.values == {"identity": SECOND, "query": "q2"}
                initial = None
            try:
                with mlflow.start_span(name=stage, links=[link]) as root:
                    root.set_inputs({"attempt": identity})
                    mlflow.update_current_trace(
                        tags={"attempt": identity, "stage": stage}
                    )
                    result = graph.invoke(initial, config)
                    root.set_outputs({"answer": result.get("answer")})
            except ConnectionError:
                if stage != "failed":
                    raise
            schedule.invoke(Command(resume=root.trace_id), thread(SECTION))
    with SqliteSaver.from_conn_string(str(db)) as store:
        schedule = section.compile(checkpointer=store)
        final = schedule.get_state(thread(SECTION))
        assert not final.next and final.values["case"] == CASE
        graph = attempt.compile(checkpointer=store)
        assert graph.get_state(thread(FIRST)).values == {"identity": FIRST}
        assert graph.get_state(thread(SECOND)).values["identity"] == SECOND
        return [parent.trace_id, *final.values["traces"]]


@dataclass(frozen=True)
class Trial:
    experiment: str
    ids: list[str]

    def read(self) -> list[Trace]:
        traces = MlflowClient().search_traces(locations=[self.experiment], flush=True)
        by_id = {t.info.trace_id: t for t in traces}
        if len(self.ids) != 4 or len(by_id) != 4 or set(by_id) != set(self.ids):
            raise ValueError("incomplete trace coverage")
        parent = by_id[self.ids[0]].search_spans(name="section")[0]
        saved = [by_id[i] for i in self.ids[1:]]
        for t, (identity, stage) in zip(saved, PLAN, strict=True):
            assert t.info.tags["attempt"] == identity
            assert t.info.tags["stage"] == stage
            root = t.search_spans(name=stage)[0]
            assert root.links[0].trace_id == self.ids[0]
            assert root.links[0].span_id == parent.span_id
            assert t.search_spans(name="model")[0].parent_id == root.span_id
        assert saved[-1].info.state == "OK"
        assert not saved[-1].search_spans(name="read")
        return saved

    def delete_failed(self) -> None:
        assert (
            MlflowClient().delete_traces(self.experiment, trace_ids=[self.ids[1]]) == 1
        )

    def extract(self) -> tuple[str, Extraction]:
        """Use the existing blind path once, outside the scorer."""
        eligible = self.read()[-1]
        text = eligible.search_spans(name="completed")[0].outputs["answer"]
        fake = Mock(spec=LLMClient)
        reply = '{"f1":{"given":true,"value":7,"quote":"found 7"}}'
        fake.create.return_value = LLMResponse(
            [{"type": "text", "text": reply}], "end_turn"
        )
        schema = AnswerSchema(answer_schema=(TOTAL,), forbidden_tables=())
        fixed = Extractor(fake, Scrubber(("lookup",), ("warehouse",))).extract(
            text, schema
        )
        fake.create.assert_called_once()
        request = fake.create.call_args.kwargs
        assert request["messages"] == [
            {
                "role": "user",
                "content": "Items:\nf1 (one number or text): What total was reported?"
                "\n\nAnswer:\n[tool] on [source] found 7.",
            }
        ]
        assert TOTAL.name not in str(request)
        assert not fixed.failed and fixed.values[TOTAL.name] == 7
        return eligible.info.trace_id, fixed

    def score(self, extraction: tuple[str, Extraction]) -> list[str]:
        eligible = self.read()[-1]
        trace_id, fixed = extraction
        assert trace_id == eligible.info.trace_id
        calls: list[str] = []

        @scorer
        def exact(trace: Trace) -> bool:
            calls.append(trace.info.trace_id)
            return fact_holds(TOTAL, fixed.values[TOTAL.name])

        result = mlflow.genai.evaluate(data=[{"trace": eligible}], scorers=[exact])
        assert result.metrics["exact/mean"] == 1
        refreshed = MlflowClient().get_trace(eligible.info.trace_id, display=False)
        assert [a.value for a in refreshed.info.assessments if a.name == "exact"] == [
            True
        ]
        return calls
