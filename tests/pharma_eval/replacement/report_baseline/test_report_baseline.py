"""The recorded reports are complete, and the current code still produces them."""

from __future__ import annotations

import json
import re
import types
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Literal, TypeAliasType, Union, get_args, get_origin, get_type_hints

import numpy as np
import pytest
from pydantic import JsonValue
from tests.pharma_eval.replacement.baseline.record import _isolated, _Probe
from tests.pharma_eval.replacement.report_baseline.record import (
    RECORDED,
    Reports,
    build,
    files,
    plain,
    render,
)

from pharma_eval import candidate
from pharma_eval.analysis import Report
from pharma_eval.benchmark import SectionReport
from pharma_eval.reporting import (
    AttemptSpend,
    CostGap,
    ReplicateAgreement,
    SecondaryReport,
)

type Shape = Literal["none", "value", "true", "false", "empty", "filled"]


@pytest.fixture(scope="module")
def built() -> Mapping[str, Reports]:
    return build()


def _flat(value: JsonValue, path: str = "") -> Iterator[tuple[str, JsonValue]]:
    """Each value of a file under its full path, for a readable difference."""
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _flat(item, f"{path}.{key}")
    elif isinstance(value, list) and value:
        for index, item in enumerate(value):
            yield from _flat(item, f"{path}[{index}]")
    else:
        yield path, value


def _recorded() -> dict[str, str]:
    return {path.name: path.read_text("utf-8") for path in RECORDED.iterdir()}


def test_recorded_reports_match_the_code(built: Mapping[str, Reports]) -> None:
    fresh, recorded = files(built), _recorded()
    assert fresh.keys() == recorded.keys()
    for name, text in fresh.items():
        assert dict(_flat(json.loads(text))) == dict(_flat(json.loads(recorded[name])))
    assert fresh == recorded


def _walk(value: object) -> Iterator[object]:
    """Every report object inside a value, including the value itself."""
    if isinstance(value, Mapping):
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, tuple | list):
        for item in value:
            yield from _walk(item)
    elif is_dataclass(value):
        yield value
        for item in fields(value):
            yield from _walk(getattr(value, item.name))


def _expected(hint: object) -> set[Shape]:
    """The kinds of value that a field of this type should have shown."""
    if isinstance(hint, TypeAliasType):
        return _expected(hint.__value__)
    simple: dict[object, set[Shape]] = {
        bool: {"true", "false"},
        type(None): {"none"},
    }
    if hint in simple:
        return simple[hint]
    origin = get_origin(hint)
    if origin in (Union, types.UnionType):
        return set().union(*(_expected(part) for part in get_args(hint)))
    if origin is tuple and get_args(hint)[-1] is not ...:
        return {"filled"}
    if origin in (dict, Mapping, tuple):
        return {"empty", "filled"}
    return {"value"}


def _shape(value: object) -> Shape:
    match value:
        case None:
            return "none"
        case bool():
            return "true" if value else "false"
        case tuple() | Mapping():
            return "filled" if value else "empty"
        case _:
            return "value"


def _report_types(kind: type, found: dict[type, dict[str, object]]) -> None:
    """Collect every dataclass that a report of this type can hold."""
    if kind in found:
        return
    found[kind] = get_type_hints(kind)

    def visit(hint: object) -> None:
        if isinstance(hint, TypeAliasType):
            visit(hint.__value__)
        elif isinstance(hint, type) and is_dataclass(hint):
            _report_types(hint, found)
        for part in get_args(hint):
            visit(part)

    for hint in found[kind].values():
        visit(hint)


# A finished report always has a planned run and a scored question.
_NEVER_EMPTY = {
    "ArmReport.planned",
    "Estimate.gaps",
    "Estimate.left_means",
    "Estimate.questions",
    "Estimate.right_means",
    "ReleaseRow.gates",
    "ReleaseRow.planned",
    "Report.included",
    "SecondaryReport.arms",
    "SecondaryReport.release",
    "SecondaryReport.routes",
    "SecondaryReport.runs",
}


def test_each_field_is_recorded_in_every_form(built: Mapping[str, Reports]) -> None:
    """An optional field also appears as None, a flag both ways and a list empty."""
    hints: dict[type, dict[str, object]] = {}
    for kind in (Report, SecondaryReport):
        _report_types(kind, hints)
    seen: dict[str, set[Shape]] = {
        f"{kind.__name__}.{name}": set() for kind in hints for name in hints[kind]
    }
    for reports in built.values():
        for item in _walk((reports.paired, reports.secondary)):
            for name in hints[type(item)]:
                seen[f"{type(item).__name__}.{name}"].add(_shape(getattr(item, name)))
    absent = {
        f"{kind.__name__}.{name}": gap
        for kind in hints
        for name, hint in hints[kind].items()
        if (gap := _expected(hint) - seen[f"{kind.__name__}.{name}"])
    }
    assert absent == {name: {"empty"} for name in _NEVER_EMPTY}


def _secondary(built: Mapping[str, Reports]) -> list[SecondaryReport]:
    return [item.secondary for item in built.values() if item.secondary is not None]


def test_every_failure_and_crossing_is_recorded(built: Mapping[str, Reports]) -> None:
    runs = [run for report in _secondary(built) for run in report.runs]
    assert {code for run in runs for code in run.failures} == {
        "F1",
        "F2",
        "F3",
        "F4",
        "F5",
        "F6",
        "F7",
        "F8",
        "failed",
        "infra attempt pending",
        "interrupted",
        "refusal",
    }
    assert {run.crossing for run in runs} == {
        None,
        "certified only",
        "certified plus SQL",
        "did not cross",
        "not applicable",
        "one federated query",
        "several queries",
        "unknown",
    }
    assert {run.extraction_status for run in runs} == {
        None,
        "eligible",
        "outstanding",
        "unread",
        "unsupported",
    }
    assert {label for run in runs for label in run.missing} == {
        "audit",
        "cache breakdown",
        "context names",
        "extraction",
        "model usage",
        "outcome",
        "route",
        "route metadata",
        "route rules",
        "terminal receipt",
        "tool messages",
        "trace",
    }


def test_every_gate_is_recorded_in_each_state(built: Mapping[str, Reports]) -> None:
    states: dict[str, set[str]] = {}
    releasable = set()
    for report in _secondary(built):
        for row in report.release:
            releasable.add(row.releasable)
            for name, gate in row.gates:
                states.setdefault(name, set()).add(gate.state)
    checked = {"pass", "missing"}
    failing = {*checked, "fail"}
    assert states == {
        **dict.fromkeys(("G1", "G2", "G3", "G5", "G6"), failing),
        "G4": {*failing, "not applicable"},
        "audit": checked,
        "policy": failing,
        "outcomes": checked,
        "gateway spend": checked,
        "warehouse spend": checked,
        "genie spend": checked,
        "fixed spend": checked,
        "unattributed spend": checked,
        "section stop": failing,
    }
    assert releasable == {True, False}


def test_paired_reports_cover_each_family(built: Mapping[str, Reports]) -> None:
    refused = {
        name: item.paired
        for name, item in built.items()
        if isinstance(item.paired, str)
    }
    assert refused == {
        "gaps": "Duplicate, missing or mixed phase evidence",
        "partial": "Duplicate, missing or mixed phase evidence",
        "smoke-pending": "Duplicate, missing or mixed phase evidence",
        "smoke-genie": "Wrong platform or arms for family",
    }
    reports = [i.paired for i in built.values() if not isinstance(i.paired, str)]
    assert {report.family for report in reports} == {"B2", "B3", "G", "Snowflake"}
    assert any(report.omitted for report in reports)
    assert any(report.dropped and report.excluded for report in reports)
    assert any(len(report.effort) < len(report.included) for report in reports)


# The tests below state values worked out by hand from cases.py. They still hold
# the reports to the rules when someone records the files again.


def _named(built: Mapping[str, Reports], name: str) -> SecondaryReport:
    report = built[name].secondary
    assert report is not None
    return report


def test_a_missing_score_is_none_and_not_zero(built: Mapping[str, Reports]) -> None:
    report = _named(built, "gaps")
    strict = {run.run_id: run.strict for run in report.runs}
    # Unread answer, outcome not saved, both traces lost, run still active.
    for run_id in ("main_D_Q1_r1", "main_N_Q1_r1", "main_W_Q1_r1", "main_N_Q2_r1"):
        assert strict[run_id] is None
    # Only the first one was graded, so only it takes its question out.
    assert report.unscored == ("main_D_Q1_r1",)
    assert report.excluded_questions == ("Q1",)


def test_an_incomplete_question_withholds_the_estimate(
    built: Mapping[str, Reports],
) -> None:
    report = _named(built, "partial")
    # W has no known cost for Q2 and no score for the second run of Q3.
    assert report.cost_gaps == (CostGap(("K", "W"), ("Q1", "Q3"), ("Q2",), None, None),)
    assert report.replicate_agreement == (
        ReplicateAgreement("W", ("Q1", "Q2"), ("Q3",), None),
        ReplicateAgreement("K", ("Q1", "Q2", "Q3"), (), 2 / 3),
    )


def test_an_unknown_cost_is_none_and_leaves_the_known_total(
    built: Mapping[str, Reports],
) -> None:
    report = _named(built, "gaps")
    runs = {run.run_id: run for run in report.runs}
    # One attempt has a receipt without amounts, the other has no receipt.
    for run_id in ("main_W_Q2_r1", "main_W_Q3_r1"):
        run = runs[run_id]
        assert (run.gateway_micros, run.warehouse_micros, run.genie_micros) == (
            None,
            None,
            None,
        )
    spend = report.release[0].spend
    # Eight runs with a known cost: 20,000 model, 5,000 extractor, 6,000 warehouse.
    assert spend.gateway_known_micros == 8 * 25_000
    assert spend.model_known_micros == 8 * 20_000
    assert spend.extractor_known_micros == 8 * 5_000
    assert spend.warehouse_known_micros == 8 * 6_000
    assert set(spend.gateway_unknown) == {"main_W_Q2_r1-a1", "main_W_Q3_r1-a1"}
    assert spend.active_runs == ("main_N_Q2_r1",)
    # The lost traces leave two receipts that belong to no known run.
    assert report.unattributed_spend == (
        ("main_W_Q1_r1-a1", AttemptSpend(None, None, None, None)),
        ("main_W_Q1_r1-a2", AttemptSpend(20_000, 5_000, 6_000, 0)),
    )
    assert report.fixed_micros == (("storage", 1_200), ("warehouse idle", None))


def test_a_known_cost_gap_has_a_mean_and_an_interval(
    built: Mapping[str, Reports],
) -> None:
    (gap,) = _named(built, "varied-spend").cost_gaps
    # The model costs of W add up to 242,300 over 8 questions. K pays 20,000 each.
    assert gap.mean_micros == 20_000 - 242_300 / 8
    assert gap.ci95_micros is not None
    low, high = gap.ci95_micros
    assert low < gap.mean_micros < high


def test_an_audited_policy_break_counts_without_a_score(
    built: Mapping[str, Reports],
) -> None:
    runs = {run.run_id: run for run in _named(built, "partial").runs}
    run = runs["main_W_Q3_r2"]
    assert (run.strict, run.any_policy_break) == (None, True)


def test_an_omitted_comparison_is_named(built: Mapping[str, Reports]) -> None:
    """A comparison is left out by name when one of its arms did not run."""
    omitted = {
        name: item.paired.omitted
        for name, item in built.items()
        if not isinstance(item.paired, str) and item.paired.omitted
    }
    only_k_w = ("A1", "A2", "A4", "A5", "A6")
    assert omitted == {
        "demo": only_k_w,
        "demo-wrong-answer": only_k_w,
        "smoke-over": only_k_w,
        "varied-spend": only_k_w,
        "single-arm": ("A1", "A2", "A3", "A4", "A5", "A6"),
        "snowflake": ("N-W", "S-N", "N-K"),
        "paired-b3-historical": ("A3", "A5", "A6"),
        "paired-g": ("G2",),
    }


def _publish(root: Path) -> dict[str, JsonValue]:
    """Run the offline section and return the summary that it saves."""
    probe = _Probe()
    with _isolated(root) as patch:
        patch.setattr("pharma_eval.benchmark.run_section", probe.section)
        patch.setattr("pharma_eval.candidate._simulate", probe.model)
        candidate._demo(root, "init")
        candidate._demo(root, "resume")
    summary: dict[str, JsonValue] = json.loads((root / "report.json").read_text())
    return summary


def test_the_summary_names_the_omitted_comparisons(tmp_path: Path) -> None:
    assert _publish(tmp_path)["omitted"] == ["A1", "A2", "A4", "A5", "A6"]


def test_the_summary_shows_that_the_offline_section_was_free(tmp_path: Path) -> None:
    billed = _publish(tmp_path)["billed_micros"]
    assert (type(billed), billed) == (int, 0)


def test_a_charge_in_the_offline_section_stops_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(SectionReport, "billed_micros", property(lambda _: 1))
    with pytest.raises(ValueError, match="Unexpected charge"):
        _publish(tmp_path)
    assert not (tmp_path / "report.json").exists()


def test_a_second_build_is_identical(built: Mapping[str, Reports]) -> None:
    assert files(build()) == files(built)


def test_no_machine_value_is_recorded() -> None:
    """No laptop path, home folder, address or random trace ID."""
    text = "".join(_recorded().values())
    assert not re.findall(r"/(?:Users|home|private|tmp|var)/|https?://|@", text)
    traces = {int(found, 16) for found in re.findall(r"tr-([0-9a-f]+)", text)}
    assert traces
    assert max(traces) < 1_000


@dataclass(frozen=True)
class _Row:
    name: str
    cost: int | None = None

    @property
    def known(self) -> bool:
        return self.cost is not None

    @property
    def _private(self) -> str:
        raise AssertionError


@dataclass(frozen=True)
class _WiderRow(_Row):
    extra: tuple[int, ...] = ()


def test_plain_keeps_every_field_and_public_property() -> None:
    assert plain(_Row("a")) == {"name": "a", "cost": None, "known": False}
    assert plain(_WiderRow("a", 0, (1, 2))) == {
        "name": "a",
        "cost": 0,
        "extra": [1, 2],
        "known": True,
    }


def test_plain_rounds_only_the_last_digits() -> None:
    assert plain((0.1 + 0.2, 1 / 3, 1e-9, 250_000.5)) == [
        0.3,
        0.333333333333,
        1e-9,
        250_000.5,
    ]


@pytest.mark.parametrize("value", [{1}, b"a", Path("a"), {1: "a"}, np.float64(1.5)])
def test_plain_refuses_an_unknown_value(value: object) -> None:
    with pytest.raises(TypeError):
        plain(value)


def test_the_files_keep_numbers_apart_from_missing_values() -> None:
    """None, zero, false and an empty list stay four different values."""
    saved = json.loads(json.dumps(plain((None, 0, False, ()))))
    assert [type(item) for item in saved] == [type(None), int, bool, list]


def test_a_refused_comparison_keeps_its_reason() -> None:
    assert json.loads(render(Reports("No scored questions"))) == {
        "paired": {"refused": "No scored questions"}
    }
