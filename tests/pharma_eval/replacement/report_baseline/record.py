"""Record the complete report of each saved case, before reporting is split up.

Rebuild the committed files after an intended change, from the repository root:

    uv run python -m tests.pharma_eval.replacement.report_baseline.record

Everything here is synthetic. The demo cases run the offline section and keep the
two reports that it builds. The other cases build evidence in cases.py and report
on it. Each file holds up to three reports:

- paired: the comparisons between arms, or the reason that they were refused
- secondary: the measurements, routes, spend and release gates
- public: the part of secondary that the section publishes

Every field of a report is saved, and so are the public properties, such as
releasable and omitted_arms. A value of an unknown type stops the recorder.

The recorder injects the clock and the package versions, as the section baseline
does. It also counts trace IDs up from one instead of drawing them at random,
because a report sorts some of its rows by trace ID.

One value is changed. Numbers with a decimal part keep 12 significant digits, so
the last bit of a sum may differ between processors.
"""

from __future__ import annotations

import inspect
import itertools
import json
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import JsonValue
from tests.pharma_eval.replacement.baseline.record import WRONG, _isolated, _Probe
from tests.pharma_eval.replacement.report_baseline.cases import (
    PAIRED,
    SECONDARY,
    skills,
)
from tests.pharma_eval.replacement.report_baseline.evidence import Case, gather

from pharma_eval import candidate
from pharma_eval.analysis import Family, Report, Sample, analyze
from pharma_eval.experiment import Manifest
from pharma_eval.rehearsal import _public_secondary
from pharma_eval.reporting import (
    SecondaryEvidence,
    SecondaryReport,
    build_secondary_report,
)

RECORDED = Path(__file__).parent / "recorded"
_WIDTH = 120
_INDENT = "  "

# File name to text.
type Files = dict[str, str]


@dataclass(frozen=True)
class Reports:
    """The reports of one case. A refused comparison is saved as its message."""

    paired: Report | str
    secondary: SecondaryReport | None = None


def plain(value: object) -> JsonValue:
    """Every field and public property of a report, as JSON data."""
    if value is None or type(value) in (bool, int, str):
        return value  # type: ignore[return-value]
    if type(value) is float:
        return float(f"{value:.12g}")
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise TypeError(f"Expected text keys, not {sorted(map(repr, value))}")
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [plain(item) for item in value]
    if is_dataclass(value) and not isinstance(value, type):
        names = [item.name for item in fields(value)]
        names += [
            name
            for name, _ in inspect.getmembers(
                type(value), lambda member: isinstance(member, property)
            )
            if not name.startswith("_")
        ]
        return {name: plain(getattr(value, name)) for name in names}
    raise TypeError(f"Cannot record a {type(value).__name__}")


def _fill(items: list[str], indent: str) -> str:
    """Join short items with commas, with as many on each line as fit."""
    lines = [items[0]]
    for item in items[1:]:
        if len(indent) + len(lines[-1]) + len(item) + 3 > _WIDTH:
            lines.append(item)
        else:
            lines[-1] += f", {item}"
    return f",\n{indent}".join(lines)


def _write(value: JsonValue, indent: str = "", used: int = 0) -> str:
    """JSON with short lists and objects on one line, to keep the files readable."""
    line = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if not isinstance(value, dict | list) or not value:
        return line
    if len(indent) + used + len(line) < _WIDTH:
        return line
    inner = indent + _INDENT
    if isinstance(value, dict):
        rows = []
        for key, item in value.items():
            label = f"{json.dumps(key, ensure_ascii=False)}: "
            rows.append(label + _write(item, inner, len(label)))
        body, start, end = f",\n{inner}".join(rows), "{", "}"
    else:
        rows = [_write(item, inner) for item in value]
        nested = any(isinstance(item, dict | list) for item in value)
        body = f",\n{inner}".join(rows) if nested else _fill(rows, inner)
        start, end = "[", "]"
    return f"{start}\n{inner}{body}\n{indent}{end}"


def render(reports: Reports) -> str:
    paired = reports.paired
    saved: dict[str, JsonValue] = {
        "paired": {"refused": paired} if isinstance(paired, str) else plain(paired)
    }
    if reports.secondary is not None:
        saved["secondary"] = plain(reports.secondary)
        saved["public"] = plain(_public_secondary(reports.secondary))
    return _write(saved) + "\n"


@contextmanager
def _numbered_traces(root: Path) -> Iterator[pytest.MonkeyPatch]:
    """An isolated MLflow store whose trace IDs count up from one."""
    ids = itertools.count(1)
    with _isolated(root) as patch:
        patch.setattr(
            "opentelemetry.sdk.trace.id_generator.RandomIdGenerator.generate_trace_id",
            lambda _: next(ids),
        )
        yield patch


def demo(*, wrong: str | None = None) -> Reports:
    """Run the offline section and keep the reports that it builds."""
    probe = _Probe(wrong=wrong)
    paired: list[Report] = []
    secondary: list[SecondaryReport] = []

    def compare(sample: Sample, family: Family, **options: Any) -> Report:  # noqa: ANN401
        paired.append(analyze(sample, family, **options))
        return paired[-1]

    def measure(manifest: Manifest, evidence: SecondaryEvidence) -> SecondaryReport:
        secondary.append(build_secondary_report(manifest, evidence))
        return secondary[-1]

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        with _numbered_traces(root) as patch:
            patch.setattr("pharma_eval.benchmark.run_section", probe.section)
            patch.setattr("pharma_eval.candidate._simulate", probe.model)
            patch.setattr("pharma_eval.rehearsal.analyze", compare)
            patch.setattr("pharma_eval.rehearsal.build_secondary_report", measure)
            candidate._demo(root, "init")
            candidate._demo(root, "resume")
    ((first,), (second,)) = (paired, secondary)
    return Reports(first, second)


def synthetic(case: Case) -> Reports:
    """Save the evidence of one case and build both reports from it."""
    plan = case.manifest
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        with _numbered_traces(root):
            evidence = gather(case)
            secondary = build_secondary_report(plan, evidence)
    sample = Sample(plan.platform, plan.phase.schedule(), evidence.outcomes)
    family: Family = "B3" if plan.platform == "databricks" else "Snowflake"
    paired: Report | str
    try:
        paired = analyze(sample, family, groups=skills(plan.phase.questions))
    except ValueError as error:
        paired = str(error)
    return Reports(paired, secondary)


def _synthetic(make: Callable[[], Case]) -> Callable[[], Reports]:
    return lambda: synthetic(make())


def _paired(make: Callable[[], Report]) -> Callable[[], Reports]:
    return lambda: Reports(make())


CASES: Mapping[str, Callable[[], Reports]] = {
    "demo": demo,
    "demo-wrong-answer": lambda: demo(wrong=WRONG),
    **{name: _synthetic(make) for name, make in SECONDARY.items()},
    **{name: _paired(make) for name, make in PAIRED.items()},
}


def build() -> dict[str, Reports]:
    """The reports of every case, built by the current code."""
    return {name: record() for name, record in CASES.items()}


def files(built: Mapping[str, Reports]) -> Files:
    return {f"{name}.json": render(reports) for name, reports in built.items()}


def main() -> int:
    recorded = files(build())
    RECORDED.mkdir(exist_ok=True)
    for old in RECORDED.iterdir():
        if old.name not in recorded:
            old.unlink()
    for name, text in recorded.items():
        (RECORDED / name).write_text(text, encoding="utf-8", newline="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
