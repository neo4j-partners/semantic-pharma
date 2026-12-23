"""Record what the offline section does today, as the baseline for the refactor.

Rebuild the committed files after an intended change, from the repository root:

    uv run python -m tests.pharma_eval.replacement.baseline.record

Everything here is synthetic. The demo cases run the real agent, tools, audit,
extraction, checkpoints and scoring against a scripted model and warehouse. The
cost cases run the section scheduler with priced receipts.

These values change between runs or machines, so the recorder injects them:

- Clock: the statement times, history windows and trace durations. Each read
  moves the clock forward by one millisecond.
- Package versions: the mlflow, langchain and langgraph versions in the
  manifest's lock pin. A dependency update must not change every attempt ID.

These values come from random generators inside MLflow and LangGraph, so the
recorder replaces each one with a name, everywhere it occurs:

- trace_id, in the attempts file and in each receipt
- checkpoint_id, in each receipt
- dataset_id, in the dataset file

Each distinct system prompt is saved once, in its own text file. A request names
its file, which carries a digest of the text.

Four saved values are left out. pause.sha256 and the evidence digest on each
score cover the random IDs above, and the resume and replay steps already check
them. tracking.db and checkpoints.db are SQLite
files. Their receipts and scores are read back and recorded instead.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import JsonValue, TypeAdapter

from pharma_eval import candidate
from pharma_eval.benchmark import (
    Dispatch,
    Execute,
    Receipt,
    SectionReport,
    SectionRules,
    run_section,
)
from pharma_eval.experiment import Manifest, Phase, Scenario
from pharma_eval.tool_context import AttemptStatus

RECORDED = Path(__file__).parent / "recorded"

# File name to text.
type Files = dict[str, str]
type Step = Literal["init", "resume", "replay"]
STEPS: tuple[Step, ...] = ("init", "resume", "replay")
_JSON = TypeAdapter[JsonValue](JsonValue)
_DATASET = TypeAdapter(dict[str, str])
# The probe replaces this name in the module while it records.
_simulate = candidate._simulate


@dataclass(frozen=True)
class StepRecord:
    """One start, resume or replay of a section."""

    executor_calls: tuple[str, ...]
    result: JsonValue
    section: SectionReport
    model_requests: tuple[JsonValue, ...] = ()
    files: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class Recording:
    """A whole section: its schedule, each step in order and the final scores."""

    manifest_digest: str
    schedule: tuple[Scenario, ...]
    steps: Mapping[str, StepRecord]
    # The score saved on each trace, in schedule order.
    scores: Mapping[str, tuple[JsonValue, ...]] = field(default_factory=dict)


_RECORDING = TypeAdapter(Recording)


class _Clock:
    """Stands in for datetime and time_ns. Each read is one millisecond later."""

    def __init__(self) -> None:
        self._at = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)

    def now(self, tz: tzinfo) -> datetime:
        self._at += timedelta(milliseconds=1)
        return self._at.astimezone(tz)

    def time_ns(self) -> int:
        return round(self.now(UTC).timestamp() * 1000) * 1_000_000


@contextmanager
def _isolated(root: Path) -> Iterator[pytest.MonkeyPatch]:
    """Point MLflow at an empty store and inject the clock and the versions."""
    prefixes = candidate._TRACKING_PREFIXES + candidate._CREDENTIAL_PREFIXES
    clock = _Clock()
    with pytest.MonkeyPatch.context() as patch:
        for key in tuple(os.environ):
            if key.startswith(prefixes):
                patch.delenv(key)
        for key, value in {
            "MLFLOW_DISABLE_TELEMETRY": "true",
            "MLFLOW_ENABLE_OTLP_EXPORTER": "false",
            "MLFLOW_ENABLE_ASYNC_TRACE_LOGGING": "false",
            "MLFLOW_TRACKING_URI": f"sqlite:///{root}/tracking.db",
            "MLFLOW_EXPERIMENT_ID": "0",
            "LANGCHAIN_OPENAI_TCP_KEEPALIVE": "0",
            "LANGSMITH_TRACING": "false",
        }.items():
            patch.setenv(key, value)
        # MLflow reads its telemetry setting on import.
        import mlflow  # noqa: PLC0415

        reset: Callable[[], None] = mlflow.tracing.reset
        patch.chdir(root)
        patch.setattr("pharma_eval.candidate.datetime", clock)
        patch.setattr("pharma_semantic.shared.tool_contract.datetime", clock)
        patch.setattr("opentelemetry.sdk.trace.time_ns", clock.time_ns)
        patch.setattr("pharma_eval.rehearsal.version", lambda package: f"{package}-0")
        reset()
        try:
            yield patch
        finally:
            reset()


@dataclass
class _Probe:
    """Counts the executor and model calls of one step."""

    wrong: str | None = None
    jobs: list[Dispatch] = field(default_factory=list)
    requests: list[JsonValue] = field(default_factory=list)
    prompts: Files = field(default_factory=dict)

    def section(
        self,
        path: Path,
        manifest: Manifest,
        section: str,
        rules: SectionRules,
        execute: Execute,
        **options: Any,  # noqa: ANN401
    ) -> SectionReport:
        """run_section, with its executor counted."""

        def counted(job: Dispatch) -> Receipt:
            self.jobs.append(job)
            return execute(job)

        return run_section(path, manifest, section, rules, counted, **options)

    def model(self, request: httpx.Request) -> httpx.Response:
        """The demo's scripted model. It answers 42 for the run named by wrong."""
        run_id = self.jobs[-1].scenario.run_id
        body = json.loads(request.content)
        response = _simulate(request)
        last = body["messages"][-1]["role"]
        system = body["messages"][0]
        prompt = system["content"]
        name = f"system-{hashlib.sha256(prompt.encode()).hexdigest()[:12]}.txt"
        self.prompts[name] = prompt
        system["content"] = {"file": name}
        self.requests.append({"run_id": run_id, "body": body})
        if run_id == self.wrong and last == "tool":
            reply = response.json()
            reply["choices"][0]["message"]["content"] = candidate.ANSWER
            return httpx.Response(200, json=reply)
        return response

    def step(
        self,
        result: JsonValue,
        section: SectionReport,
        files: Mapping[str, JsonValue] | None = None,
    ) -> StepRecord:
        record = StepRecord(
            executor_calls=tuple(job.scenario.run_id for job in self.jobs),
            result=result,
            section=section,
            model_requests=tuple(self.requests),
            files=files or {},
        )
        self.jobs, self.requests = [], []
        return record


def _checkpoint(root: Path) -> SectionReport:
    with SqliteSaver.from_conn_string(str(root / "section.db")) as store:
        saved = store.get({"configurable": {"thread_id": "section"}})
    if saved is None:
        raise ValueError("Missing section checkpoint")
    return SectionReport.model_validate_json(saved["channel_values"]["report"])


def _names(recording: Recording) -> dict[str, str]:
    """A stable name for each random ID, taken from the last step."""
    last = recording.steps["replay"]
    dataset = _DATASET.validate_python(last.files["dataset.json"])
    names = {dataset["dataset_id"]: "dataset-1"}
    for row in last.section.finished:
        for key, value in (
            ("trace", row.receipt.trace_id),
            ("checkpoint", row.receipt.checkpoint_id),
        ):
            if value in names:
                raise ValueError(f"Repeated {key} ID")
            names[value] = f"{key}-{row.run_id}"
    return names


def demo(name: str, *, wrong: str | None = None) -> Files:
    """Pause the demo section after one case, resume it, then replay it."""
    probe = _Probe(wrong=wrong)
    steps: dict[str, StepRecord] = {}
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        with _isolated(root) as patch:
            import mlflow  # noqa: PLC0415

            patch.setattr("pharma_eval.benchmark.run_section", probe.section)
            patch.setattr("pharma_eval.candidate._simulate", probe.model)
            for step in STEPS:
                # Through JSON, because the report holds tuples.
                result = _JSON.validate_json(json.dumps(candidate._demo(root, step)))
                files = {
                    path.name: _JSON.validate_json(path.read_bytes())
                    for path in sorted(root.glob("*.json"))
                }
                steps[step] = probe.step(result, _checkpoint(root), files)
            manifest = Manifest.model_validate_json(
                (root / "manifest.json").read_bytes()
            )
            section = steps["replay"].section
            scores: dict[str, tuple[JsonValue, ...]] = {}
            for row in section.finished:
                trace = mlflow.get_trace(row.receipt.trace_id)
                if trace is None:
                    raise ValueError(f"Missing trace for {row.run_id}")
                scores[row.run_id] = tuple(
                    {
                        "name": item.name,
                        "value": item.value,
                        "source": item.source.source_id,
                    }
                    for item in trace.info.assessments
                )
    recording = Recording(manifest.digest, manifest.phase.schedule(), steps, scores)
    text = _render(recording, _names(recording))
    return {f"{name}.json": text, **probe.prompts}


def _render(recording: Recording, names: Mapping[str, str]) -> str:
    """The recording as JSON, with each random ID replaced by its name."""
    text = _RECORDING.dump_json(recording, indent=2).decode() + "\n"
    for value, name in names.items():
        text = text.replace(value, name)
    return text


def _priced(
    receipts: Mapping[tuple[str, int], tuple[AttemptStatus, int | None]],
) -> Callable[[Dispatch], Receipt]:
    """An executor that returns the status and cost listed for each try."""
    tries: Counter[str] = Counter()

    def execute(job: Dispatch) -> Receipt:
        run_id = job.scenario.run_id
        tries[run_id] += 1
        status, cost = receipts[run_id, tries[run_id]]
        return Receipt(
            attempt_id=job.attempt_id,
            trace_id=f"trace-{run_id}-{tries[run_id]}",
            checkpoint_id=f"checkpoint-{run_id}-{tries[run_id]}",
            status=status,
            billed_micros=cost,
        )

    return execute


def _priced_manifest() -> Manifest:
    pins = {
        name: digit * 64
        for name, digit in zip(
            (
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
            ),
            "123456789ab",
            strict=True,
        )
    }
    return Manifest.model_validate(
        {
            "phase": Phase(
                name="costs",
                sections=("one",),
                questions=("Q1", "Q2", "Q3"),
                arms=("W", "K"),
                seed=7,
            ),
            "platform": "databricks",
            "commit": "0" * 40,
            **pins,
        }
    )


def _spend(section: SectionReport) -> JsonValue:
    try:
        billed: JsonValue = section.billed_micros
    except ValueError as error:
        billed = str(error)
    return {"stop": section.stop, "billed_micros": billed}


def costs(name: str, *, unknown: bool = False) -> Files:
    """Price every attempt, pause after three runs and resume.

    The second run fails once and is charged for both tries. With unknown, the
    third run returns no bill. The section then stops, and a resume is refused.
    """
    manifest = _priced_manifest()
    runs = [run.run_id for run in manifest.phase.schedule()]
    receipts: dict[tuple[str, int], tuple[AttemptStatus, int | None]] = {
        (run, 1): ("answered", 1_000 * number) for number, run in enumerate(runs, 1)
    }
    receipts[runs[1], 1] = ("infra_error", 250)
    receipts[runs[1], 2] = ("answered", 2_000)
    if unknown:
        receipts[runs[2], 1] = ("answered", None)
    rules = SectionRules(cap_micros=1_000_000, infra_retries=1)
    probe = _Probe()
    steps: dict[str, StepRecord] = {}
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        execute = _priced(receipts)
        for step in STEPS[:2]:
            try:
                section = probe.section(
                    root / "section.db",
                    manifest,
                    "one",
                    rules,
                    execute,
                    workers=1,
                    resume=step == "resume",
                    stop_after=3 if step == "init" else None,
                )
                result = _spend(section)
            except ValueError as error:
                result = {"refused": str(error)}
            steps[step] = probe.step(result, _checkpoint(root))
    recording = Recording(manifest.digest, manifest.phase.schedule(), steps)
    return {f"{name}.json": _render(recording, {})}


# K gives the first question's total as its answer to the second question.
WRONG = "demo_K_Q2_r1"
CASES: Mapping[str, Callable[[str], Files]] = {
    "demo": demo,
    "demo-wrong-answer": lambda name: demo(name, wrong=WRONG),
    "costs": costs,
    "costs-unknown": lambda name: costs(name, unknown=True),
}


def build() -> Files:
    """Every recorded file, built from the current code."""
    return {
        file: text
        for name, record in CASES.items()
        for file, text in record(name).items()
    }


def load(text: str) -> Recording:
    return _RECORDING.validate_json(text)


def main() -> int:
    files = build()
    RECORDED.mkdir(exist_ok=True)
    for old in RECORDED.iterdir():
        if old.name not in files:
            old.unlink()
    for name, text in files.items():
        (RECORDED / name).write_text(text, encoding="utf-8", newline="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
