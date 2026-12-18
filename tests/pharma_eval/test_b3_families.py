from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from pytest import CaptureFixture, MonkeyPatch

from pharma_eval.records import SCORES_COLUMNS
from pharma_eval.scoring import report
from pharma_eval.scoring.cli import main as score_main
from pharma_eval.scoring.report import OUTSIDE, Rows, families, family_rows, holm
from pharma_eval.scoring.scores import CHECK_FILE, SAMPLE_FILE, check_item, write_jsonl
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import EXIT_CONFIG

from .scores_fixtures import QIDS
from .test_scores_report import CALM, PAIRS, _cell, _report_args

PREREG = dict(A1="DW", A2="NW", A3="KW", A4="DN", A5="DK", A6="NK")
Values = Mapping[str, Sequence[Sequence[object]]]
Scores = Mapping[str, Sequence[Sequence[int]]]
Metrics = Mapping[str, tuple[float, float]]
GROUP, NOTE = report.SKILL_GROUPS, report.GROUP_NOTE


def _rows(values: Values, cols: str = "lenient_strict strict") -> list[dict[str, str]]:
    blank = dict.fromkeys(SCORES_COLUMNS, "0") | {"failure": "", "over_refusal": ""}
    return [
        blank
        | {"agent": a, "question": f"Q{q:02d}", "run_id": f"{a}{q}r{n}"}
        | dict.fromkeys(cols.split(), str(v))
        for a, got in values.items()
        for q, runs in enumerate(got)
        for n, v in enumerate(runs)
    ]


def _cells(
    rows: Rows, m: Metrics | None = None, groups: Mapping[str, str] | None = None
) -> dict[str, list[str]]:
    """Table rows by id, by "measure a - b" with no id, by measure for a median, or by
    skill group. By default the groups take turns, from raw-schema at Q00."""
    turns = {(q := r["question"]): GROUP[int(q[1:]) % 3] for r in rows}
    m = m or dict.fromkeys((r["run_id"] for r in rows), (0, 0))
    lines = families(rows, m, groups or turns)
    cut = (c for line in lines if len(c := line[2:-2].split(" | ")) > 1)
    return {f"{c[2]} {c[1]}" if c[0] == "-" else c[0]: c for c in cut}


def _gap(a: Sequence[Sequence[int]], b: Sequence[Sequence[int]]) -> np.ndarray:
    """Per question both arms ran, a's mean minus b's."""
    pairs = zip(a, b, strict=True)
    return np.array([np.mean(x) - np.mean(y) for x, y in pairs if x and y])


def _two_sided(boots: np.ndarray) -> float:
    return min(1.0, 2 * min(float(np.mean(boots <= 0)), float(np.mean(boots >= 0))))


def _range(values: np.ndarray, boots: np.ndarray) -> str:
    low, high = np.quantile(boots, [0.025, 0.975])
    return f"{values.mean():.3f} [{low:.3f}, {high:.3f}]"


ONE, ZERO = [[1]] * 12, [[0]] * 12
FRAGILE, NONE = "passes, not robust to strict scoring", "no difference shown"
METHOD: list[tuple[Scores, Scores | None, str, str]] = []
METHOD += [(dict(W=ZERO, K=ZERO, D=ONE, N=ZERO), None, "A1", "passes")]
METHOD += [(dict(W=ONE, K=ONE, D=ZERO, N=ONE), None, "A1", "fails")]
METHOD += [(dict(W=ZERO, K=ZERO, D=ZERO, N=[[1], *ZERO[1:]]), None, "A2", NONE)]
METHOD += [(dict(W=ZERO, K=ZERO, D=ONE, N=ZERO), None, "A4", "differs, D higher")]
METHOD += [(dict(W=ZERO, K=ZERO, D=ONE, N=ONE), None, "A4", NONE)]
METHOD += [(METHOD[0][0], dict.fromkeys("WKDN", ZERO), "A1", FRAGILE)]
CEILING = dict(W=[[1], *ZERO[1:]], K=ZERO, D=[[], *ONE[1:]], N=ZERO)
METHOD += [(CEILING, None, "A1", "passes")]


@pytest.mark.parametrize(("lenient", "strict", "row", "want"), METHOD)
def test_family_a(lenient: Scores, strict: Scores | None, row: str, want: str) -> None:
    """12 questions put 4 in each skill group, so every row resamples unstratified.
    The last case's ceiling counts W's Q00, which arm D lacks."""
    pairs = zip(_rows(lenient), _rows(strict or lenient), strict=True)
    got = _cells([r | {"strict": s["strict"]} for r, s in pairs])
    tested = [f for f in family_rows() if f.id != "-"]
    assert [(f.id, f.a + f.b) for f in tested] == [*PREREG.items()]
    gaps = [_gap(lenient[f.a], lenient[f.b]) for f in tested]
    want_p = [f"{p:.4f}" for p in holm([_two_sided(_cell(g)[1]) for g in gaps])]
    assert [got[i][7] for i in PREREG] == want_p  # lenient p only
    assert {c[7] for i, c in got.items() if " - " in i} == {"-"}  # no id, no p
    assert got[row][8] == want
    note = report.AIMING.format(w := np.mean(lenient["W"]), 1 - w)
    note += report.LIMITED * (want == NONE)
    assert (got[row][9].split("; ")[0] == note) == (row in ("A1", "A2", "A3"))


def test_family_b_gaps_and_medians_leave_out_f1_runs() -> None:
    n = dict(W=1, D=2, N=4, K=5)  # each arm's base value
    rows = _rows({a: [[10 * b] * 2] * 3 for a, b in n.items()}, "latency_s model_turns")
    for r in (rows[7], rows[10], rows[11]):  # D0r1, D2r0 and D2r1
        r |= {"failure": "F1", "latency_s": "1000", "model_turns": "1000"}
    arm = {r["run_id"]: 1e6 if r["failure"] else n[r["agent"]] for r in rows}
    got = _cells(rows, {i: (100.0 * b, b / 100) for i, b in arm.items()})
    want = {"latency_s D - N": -20, "recorded cost N - W": 0.03, "context N - W": 300}
    want["recorded cost K - W"] = 0.04
    assert {i: float(got[i][5].split(" [")[0]) for i in want} == pytest.approx(want)
    cost = ["3", "N 6, W 6", "0.030 [0.030, 0.030]", "-", "-", OUTSIDE]
    assert got["latency_s D - N"][3:5] == ["2", "D 3, N 4"]
    assert got["recorded cost N - W"][3:9] == cost
    assert [got[c][1] for c in report.MEDIANS] == [
        "20.000",
        "0.020",
        "200.000",
        "20.000",
    ]


BREAKS = {"N": [[True]] + [[False]] * 5, "W": [[True]] * 3 + [[False]] * 3}
COUNTS = [("policy_break N - W", ["6", "N 6, W 6", "-0.333", "Events: N 1, W 3."])]
COUNTS += [("over_refusal N - W", ["3", "N 3, W 3", "-0.333", "Events: N 1, W 2."])]
REFUSE: Values = dict(
    N=[[1], [0], [0], [0], [""], [""]], W=[[1], [1], [0], [""], [""], [""]]
)


@pytest.mark.parametrize(("row", "want"), COUNTS)
def test_family_c_bases_and_events(row: str, want: list[str]) -> None:
    rows = _rows(BREAKS, "policy_break")
    for r, s in zip(rows, _rows(REFUSE, "over_refusal"), strict=True):
        r["over_refusal"] = s["over_refusal"]  # "" past each arm's base
    got = _cells(rows + _rows(dict.fromkeys("DK", ZERO[:6]), "policy_break"))[row]
    assert [*got[3:5], got[5].split(" [")[0], got[9]] == want


FIVES = {f"Q{q:02d}": GROUP[q % 3] for q in range(15)}  # 5 in each skill group
SMALL = {f"Q{q:02d}": GROUP[(q > 5) + (q > 10)] for q in range(15)}  # Databricks 4
ZERO15 = [[0]] * 15


@pytest.mark.parametrize(("groups", "stratified"), [(FIVES, True), (SMALL, False)])
def test_b3_rows_resample_inside_skill_groups(
    groups: dict[str, str], stratified: bool
) -> None:
    """D - N is 1 on the raw-schema questions and 0 elsewhere. With 5 per group each
    resample keeps every group's count, so A4's range collapses to its gap and its p
    is 0. With a group of 4, every row resamples unstratified."""
    gap = np.array([float(g == GROUP[0]) for g in groups.values()])
    lenient = dict(W=ZERO15, K=ZERO15, N=ZERO15, D=[[int(v)] for v in gap])
    got = _cells(_rows(lenient), groups=groups)["A4"]
    boots = np.full(1, gap.mean()) if stratified else _cell(gap)[1]
    assert got[5:7] == [_range(gap, boots), f"{_two_sided(boots):.4f}"]


@pytest.mark.parametrize("groups", [FIVES, SMALL])
def test_d_minus_n_by_skill_group(groups: dict[str, str]) -> None:
    """N lacks Q14, so A4 and the Databricks row pair 14 and 4 questions. Each group's
    gap and range come from its slice of A4's own resamples."""
    d, n = np.random.default_rng(7).integers(0, 2, (2, 15))
    lenient = dict(W=ZERO15, K=ZERO15, D=[[int(v)] for v in d])
    lenient["N"] = [*([int(v)] for v in n[:14]), []]
    got = _cells(_rows(lenient), groups=groups)
    labels, gap = np.array(list(groups.values())[:14]), (d - n)[:14]
    if groups == SMALL:
        assert [got[g][1:] for g in GROUP] == [["-", report.NOT_COMPUTED, NOTE]] * 3
        return
    idx = report._draw(labels)
    assert (labels[idx] == labels).all()  # each column stays in its group
    pooled = gap[idx].mean(axis=1)
    at = {g: labels == g for g in GROUP}
    slices = {g: gap[idx[:, m]].mean(axis=1) for g, m in at.items()}
    weighted = sum(m.sum() * slices[g] for g, m in at.items()) / gap.size
    assert pooled == pytest.approx(weighted)
    assert got["A4"][3:6:2] == ["14", _range(gap, pooled)]
    for g, m in at.items():
        assert got[g][1:] == [str(m.sum()), _range(gap[m], slices[g]), NOTE]


NO_D = dict(W=ZERO, K=ONE, N=ZERO, S=ONE)  # Round 3 runs no arm D


def test_a_row_with_an_arm_that_did_not_run_is_not_run() -> None:
    """A1, A4 and A5 compare arm D. With no arm D they print "not run", never a
    verdict, and the Holm family holds only A2, A3 and A6."""
    got = _cells(_rows(NO_D))
    for row in ("A1", "A4", "A5"):
        assert got[row][3] == "0", row
        assert got[row][6:9] == ["-", "-", report.NOT_RUN], row
        assert got[row][9] == report.NO_PAIRS, row
    assert {got[r][8] for r in ("A2", "A3", "A6")}.isdisjoint({report.NOT_RUN})
    holm_p = {r: got[r][7] for r in ("A2", "A3", "A6")}
    # Holm over 3 rows, not 6: the smallest p is multiplied by 3
    want = holm([float(got[r][6]) for r in ("A2", "A3", "A6")])
    assert [float(v) for v in holm_p.values()] == pytest.approx(want, abs=1e-4)


def test_the_families_say_which_rows_the_correction_counted() -> None:
    text = "\n".join(families(_rows(NO_D), dict.fromkeys(_ids(NO_D), (0, 0)), _turns()))
    family = report.HOLM_FAMILY.format(3, 6, "A2, A3, A6")
    assert family in text


def test_d_minus_n_by_skill_group_is_not_run_without_arm_d() -> None:
    got = _cells(_rows(NO_D))
    assert [got[g][1:] for g in GROUP] == [["-", report.NOT_RUN, report.NO_PAIRS]] * 3


def _ids(values: Scores) -> list[str]:
    return [r["run_id"] for r in _rows(values)]


def _turns() -> dict[str, str]:
    return {f"Q{q:02d}": GROUP[q % 3] for q in range(12)}


@pytest.mark.parametrize(("extra", "bare"), [("", QIDS), ("K", ()), ("K", ["S40"])])
def test_report_adds_the_families_only_for_arm_k(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    capsys: CaptureFixture[str],
    extra: str,
    bare: Sequence[str],
) -> None:
    built, one = not (extra and bare), SimpleNamespace(peak_context=1.0, total=2.0)
    monkeypatch.setattr(report, "table_25", lambda _d, _rows, _prices: [])
    priced = lambda _d, rows, _p: {r["run_id"]: (0, one, one) for r in rows}  # noqa: E731
    monkeypatch.setattr(report, "_priced", priced)
    strict = CALM | dict.fromkeys(extra, PAIRS)
    code = score_main(_report_args(tmp_path, strict, bare=bare))
    named = "questions ['S40'] have no skill_group" in capsys.readouterr().err
    assert (code, named) == ((0, False) if built else (EXIT_CONFIG, True))
    text = (tmp_path / "report.md").read_text() if built else ""
    heads = ("## B3 families", "## Extractor check", "## D - N by skill group")
    assert [h in text for h in heads] == [extra == "K" and built] * 3


GOOD = "item,verdict\na,right\nb,wrong\n"
VERDICT_FILES = [(GOOD, ""), (GOOD + "c,right\n", r"unknown items \['c'\]")]
VERDICT_FILES += [(GOOD.replace("wrong", "unsure"), "a right or wrong verdict")]
VERDICT_FILES += [(GOOD[:-8], r"items \['b'\] have no verdict")]


@pytest.mark.parametrize(("text", "error"), VERDICT_FILES)
def test_verdicts_cover_each_sampled_item(
    tmp_path: Path, text: str, error: str
) -> None:
    (path := tmp_path / CHECK_FILE).write_text(text)
    with pytest.raises(ConfigError, match=error) if error else nullcontext():
        assert report.read_verdicts(path, ["a", "b"]) == {"a": False, "b": True}


NOT = "not checked | not checked"
CHECKED = [
    ({"W0r0": "wrong", "W1r0": "right", "K0r0": "right"}, ["0 | 0.000", "1 | 0.500"])
]
CHECKED += [({}, [NOT, NOT])]


@pytest.mark.parametrize(("verdicts", "cells"), CHECKED)
def test_extractor_check_table(
    tmp_path: Path, verdicts: dict[str, str], cells: list[str]
) -> None:
    """Failed quotes sum over every run of the arm; an empty cell counts 0."""
    rows = _rows(dict(W=[[1], [0]], K=[[2], [""]]), "failed_quotes")
    write_jsonl(
        tmp_path / SAMPLE_FILE, [{"run_id": i} for i in ("W0r0", "W1r0", "K0r0")]
    )
    lines = [f"{check_item(i)},{v}\n" for i, v in verdicts.items()]
    if verdicts:
        (tmp_path / CHECK_FILE).write_text("item,verdict\n" + "".join(lines))
    got = report.extractor_check(tmp_path, rows)
    assert got[-2:] == [f"| K | 1 | {cells[0]} | 2 |", f"| W | 2 | {cells[1]} | 1 |"]


def test_the_families_leave_unread_runs_out() -> None:
    """D's runs on Q00 are unread, with a policy break and a slow run time. Q00 then
    reads as if no arm ran it."""
    values = dict.fromkeys("WKDN", ONE)
    unread = dict.fromkeys(("strict", "lenient_strict", "over_refusal"), "")
    unread |= {"verdict": "unread", "policy_break": "true", "latency_s": "99"}
    rows = [r | unread if r["run_id"] == "D0r0" else r for r in _rows(values)]
    m = dict.fromkeys(_ids(values), (0, 0))
    kept = [r for r in rows if r["question"] != "Q00"]
    assert families(rows, m, _turns()) == families(kept, m, _turns())
