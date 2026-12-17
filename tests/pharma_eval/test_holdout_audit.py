"""pharma-score holdout-audit checks that holdout content stays out of what the
eval agents saw and out of scores.csv and report.md.

Agent inputs are the transcript's system prompt and question and the raw start
line's tool names. They are scanned for every holdout term. The published files
are scanned for exact texts and shingles, and scores.csv eval rows for ids.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from pharma_eval.records import RunRecord, append_run, read_runs
from pharma_eval.scoring.answer_schema import AnswerSchema
from pharma_eval.scoring.cli import main as score_main
from pharma_eval.scoring.holdout_audit import NO_EVAL_RUNS
from pharma_eval.scoring.scores import (
    read_extracts,
    read_scores,
    write_jsonl,
    write_scores,
)

from .scores_fixtures import _MANIFEST_HASH, RUN_MANIFEST_HASH, _record, _write_key

EVAL_ID, HOLD_ID = "B1_W_Q1_r1", "B1_W_H1_r1"
PUBLIC_Q = "Across all regions how many units shipped last quarter in total"
HOLD_Q = "Across all regions how many units shipped last quarter to zebra pharmacies"
HOLD_CHECK = "Names the violet capsule order total for each zebra pharmacy"
SYSTEM = "You answer supply questions for the analytics team."
TOOLS = ("run_sql", "describe_table")
SHARED_VALUE = "shared-answer"
# The holdout key holds 4321.0, which a transcript writes as 4321.
HOLD_VALUES = ("zqvault-secret", "98765")
G_VALUE = "4321"
HOLD_LABEL = "quartz harbour ledger"
LEAKS: tuple[str, ...] = (*HOLD_VALUES, G_VALUE, HOLD_LABEL, HOLD_Q, HOLD_CHECK)
LEAKS += ("violet capsule order total",)

EVAL_YAML = f"""\
as_of: "2026-09-30"
questions:
  - id: Q1
    category: parity
    role: MARKET_ACCESS
    question: "{PUBLIC_Q}"
    check: "Gives one unit count"
"""

HOLDOUT_YAML = f"""\
as_of: "2026-09-30"
holdout: true
version: 1
questions:
  - id: H1
    category: parity
    role: MARKET_ACCESS
    question: "{HOLD_Q}"
    check: "{HOLD_CHECK}"
"""

H2_YAML = """\
  - id: H2
    category: parity
    role: MARKET_ACCESS
    question: "Which depot ships the most units to the zebra pharmacies"
    check: "Names one depot"
"""

# Tool output and agent prose: never scanned, so holdout content here passes.
UNSCANNED = f"{HOLD_Q} {HOLD_LABEL} {HOLD_VALUES[0]} {G_VALUE} H1"
PASSES = [(PUBLIC_Q, True), (f"{SHARED_VALUE} and {PUBLIC_Q}", True), (PUBLIC_Q, False)]


@dataclass(frozen=True)
class Inputs:
    system: str = SYSTEM
    question: str = PUBLIC_Q
    tools: tuple[str, ...] = TOOLS
    messages: str = ""


def _files(results: Path, record: RunRecord, inputs: Inputs) -> None:
    transcript: dict[str, object] = {"system": inputs.system}
    transcript |= {"question": inputs.question, "messages": [inputs.messages]}
    start = {"type": "start", "run_id": record.run_id, "tools": list(inputs.tools)}
    tool_result = {"type": "tool_result", "output": inputs.messages}
    for rel, text in (
        (record.transcript_path, json.dumps(transcript)),
        (record.raw_path, f"{json.dumps(start)}\n{json.dumps(tool_result)}\n"),
    ):
        (results / rel).parent.mkdir(parents=True, exist_ok=True)
        (results / rel).write_text(text)


def _batch(tmp_path: Path, inputs: Inputs = Inputs(), mixed: bool = True) -> list[str]:
    """A clean batch: one eval run and one holdout run, scored and reported.
    inputs are the eval run's recorded fields. Without mixed, it has no eval run."""
    (tmp_path / "eval.yaml").write_text(EVAL_YAML)
    (tmp_path / "holdout.yaml").write_text(HOLDOUT_YAML)
    key = _write_key(tmp_path / "eval_key.json", {"Q1": {"value": SHARED_VALUE}})
    hold: dict[str, object] = {"value": HOLD_VALUES[0], "total": 98765, "price": 4321.0}
    hold |= {"label": HOLD_LABEL, "same": SHARED_VALUE}
    hold_key = _write_key(tmp_path / "holdout_key.json", {"H1": hold})
    results = tmp_path / "B1"
    q1 = _record(EVAL_ID, qid="Q1")
    h1 = replace(_record(HOLD_ID, qid="H1"), holdout=True)
    for record in (records := [q1, h1] if mixed else [h1]):
        append_run(results / "runs.jsonl", record)
    _files(results, q1, inputs)
    _files(results, h1, Inputs(question=HOLD_Q, messages=UNSCANNED))
    fact = {"name": "n", "type": "boolean", "tolerance": "exact", "key": True}
    fact |= {"weight": "main", "key_source": "spec", "prompt": "Holds?"}
    data = {"answer_schema": [fact], "forbidden_tables": []}
    schema = AnswerSchema.model_validate(data)
    row = {"values": {"n": True}, "failed": [], "calls": 1, "usage": {}}
    rows = [row | {"run_id": run_id} for run_id in (EVAL_ID, HOLD_ID)]
    write_jsonl(results / "extract.jsonl", rows)
    extracts = read_extracts(results / "extract.jsonl")
    schemas = {"Q1": (schema, None), "H1": (schema, None)}
    write_scores(results / "scores.csv", records, schemas, extracts, {})
    (results / "report.md").write_text(f"# Report\n\nHoldout run {HOLD_ID} of H1.\n")
    flags = ["--results-dir", results, "--questions", tmp_path / "eval.yaml"]
    flags += ["--questions", tmp_path / "holdout.yaml", "--key", key]
    return ["holdout-audit", *map(str, [*flags, "--holdout-key", hold_key])]


def _run(
    args: list[str], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> tuple[int, str, str]:
    monkeypatch.chdir(Path(args[2]).parent)
    code = score_main(args)
    out = capsys.readouterr()
    for leak in LEAKS:
        assert leak not in out.out + out.err
    return code, out.out, out.err


def _edit_scores(results: Path, run_id: str, column: str, value: str) -> None:
    rows = read_scores(results / "scores.csv")
    for row in rows:
        if row["run_id"] == run_id:
            row[column] = value
    with (results / "scores.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _rewrite_runs(results: Path, *records: RunRecord) -> None:
    (results / "runs.jsonl").unlink()
    for record in records:
        append_run(results / "runs.jsonl", record)


@pytest.mark.parametrize(("question", "mixed"), PASSES)
def test_a_clean_batch_passes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    mixed: bool,
) -> None:
    # A shared key value and the public question's shingles are not holdout-only.
    args = _batch(tmp_path, Inputs(question=question), mixed)
    code, out = _run(args, capsys, monkeypatch)[:2]
    assert (code, out.splitlines()[-1]) == (0, "PASS")
    assert (NO_EVAL_RUNS in out) is not mixed


def test_runs_shaped_like_the_runner_output_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each run records its run manifest file hash. The keys record the dataset hash.
    args = _batch(tmp_path)
    hashes = {r.manifest_hash for r in read_runs(tmp_path / "B1" / "runs.jsonl")}
    assert hashes == {RUN_MANIFEST_HASH} != {_MANIFEST_HASH}
    code, out = _run(args, capsys, monkeypatch)[:2]
    assert (code, out.splitlines()[-1]) == (0, "PASS")


def test_tool_output_and_agent_messages_are_not_scanned(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The eval and holdout questions read the same database, so a holdout value
    # in a query result or an answer is shared data.
    args = _batch(tmp_path, Inputs(messages=UNSCANNED))
    leaky = replace(_record(EVAL_ID, qid="Q1"), final_answer=UNSCANNED)
    held = replace(_record(HOLD_ID, qid="H1"), holdout=True)
    _rewrite_runs(tmp_path / "B1", leaky, held)
    code, out = _run(args, capsys, monkeypatch)[:2]
    assert (code, out.splitlines()[-1]) == (0, "PASS")


def test_report_md_is_required_without_before_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = _batch(tmp_path)
    (tmp_path / "B1" / "report.md").unlink()
    assert _run(args, capsys, monkeypatch)[0] == 2
    code, out = _run([*args, "--before-report"], capsys, monkeypatch)[:2]
    assert code == 0
    assert "report.md: skipped (--before-report)" in out


def test_before_report_still_scans_an_existing_report_md(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = _batch(tmp_path)
    (tmp_path / "B1" / "report.md").write_text(f"Leak: {HOLD_Q}\n")
    code, out = _run([*args, "--before-report"], capsys, monkeypatch)[:2]
    assert code == 1
    assert "report.md: exact texts 1, shingles" in out
    assert "skipped" not in out


Setup = Callable[[Path, list[str]], object]  # edits a batch's files or its args
T, R = f"B1/transcripts/{EVAL_ID}.json", f"B1/raw/{EVAL_ID}.jsonl"


def _put(rel: str, text: str = "") -> Setup:
    return lambda t, _: (t / rel).write_text(text) if text else (t / rel).unlink()


B1 = {"eval.yaml": "questions/questions.yaml", "holdout.yaml": "questions/holdout.yaml"}
B1["holdout_key.json"] = "golden/holdout_answers.json"


def _unflagged(drop: slice) -> Setup:
    def setup(t: Path, args: list[str]) -> None:
        for name, rel in B1.items():
            (t / "eval" / rel).parent.mkdir(parents=True, exist_ok=True)
            (t / "eval" / rel).write_bytes((t / name).read_bytes())
        del args[drop]

    return setup


def _other_dataset(t: Path, _: list[str]) -> None:
    """The holdout key carries another dataset hash than the eval key."""
    path = t / "holdout_key.json"
    path.write_text(path.read_text().replace(_MANIFEST_HASH, "f" * 64))


H2_KEY = {"H1": {"value": HOLD_VALUES[0]}, "H2": {"value": "other-holdout-value"}}
IDS = "only in the holdout questions {}, only in the holdout key {}"
BAD_INPUTS: list[tuple[Setup, str]] = [
    (_put(T, json.dumps({"question": HOLD_Q, "messages": []})), T[3:]),
    (_put(R, json.dumps({"type": "message", "tools": ["run_sql"]}) + "\n"), R[3:]),
    (_put(R, json.dumps({"type": "start", "question": HOLD_Q}) + "\n"), R[3:]),
    (_put(T), T[3:]),
    (_put(R), R[3:]),
    (_put("B1/scores.csv"), "scores.csv does not exist"),
    (_put("B1/runs.jsonl"), "runs.jsonl does not exist"),
    (_put("holdout.yaml"), "holdout.yaml does not exist"),
    (_unflagged(slice(9, 11)), "needs the holdout key"),
    (_unflagged(slice(3, 7)), "no --questions file has holdout: true"),
    (_put("holdout.yaml", HOLDOUT_YAML + H2_YAML), IDS.format(["H2"], [])),
    (lambda t, _: _write_key(t / "holdout_key.json", H2_KEY), IDS.format([], ["H2"])),
    (_other_dataset, "but eval key"),
]


def _cell(run_id: str, column: str, value: str) -> Setup:
    return lambda t, _: _edit_scores(t / "B1", run_id, column, value)


def _flags(flag: bool, why: str) -> tuple[Setup, str]:
    q, h = (replace(_record(i, qid=i[5:7]), holdout=flag) for i in (EVAL_ID, HOLD_ID))
    why = f"runs.jsonl: runs ['{EVAL_ID if flag else HOLD_ID}']: {why}"
    return lambda t, _: _rewrite_runs(t / "B1", q, h), why


EXACT, ROWS = "scores.csv: exact texts 1, shingles", "scores.csv eval rows: ids 1"
COLUMN = f"scores.csv: run {HOLD_ID}: holdout column does not match"
FINDINGS = [_flags(True, "run flagged holdout, id not in the holdout")]
FINDINGS += [_flags(False, "holdout question id, run not flagged holdout")]
FINDINGS += [(_cell(HOLD_ID, "holdout", "false"), COLUMN)]
FINDINGS += [(_cell(EVAL_ID, "crossing", t), EXACT) for t in (HOLD_Q, HOLD_LABEL)]
FINDINGS += [(_cell(EVAL_ID, "crossing", "must_not_use:H1"), ROWS)]
CASES = [(s, 2, t) for s, t in BAD_INPUTS] + [(s, 1, t) for s, t in FINDINGS]


@pytest.mark.parametrize(("setup", "want", "text"), CASES)
def test_a_bad_input_or_a_holdout_finding_fails(  # noqa: PLR0913, PLR0917
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    setup: Setup,
    want: int,
    text: str,
) -> None:
    """Even with --before-report, exit 2 names a bad input or other holdout ids, and
    exit 1 a flag mismatch or holdout text or ids in scores.csv, never key text."""
    args = _batch(tmp_path)
    setup(tmp_path, args)
    code, out, err = _run([*args, "--before-report"], capsys, monkeypatch)
    assert (code, text in (err if want == 2 else out)) == (want, True), out + err
    assert "depot" not in err and "other-holdout-value" not in err


def _input(field: str, text: str) -> Inputs:
    if field == "tools":
        return Inputs(tools=(*TOOLS, text))
    if field == "system":
        return Inputs(system=f"{SYSTEM} {text}")
    return Inputs(question=f"{PUBLIC_Q} {text}")


def _label(field: str) -> str:
    rel = f"raw/{EVAL_ID}.jsonl" if field == "tools" else f"transcripts/{EVAL_ID}.json"
    return f"{rel} {field} (run {EVAL_ID})"


FIELDS = ["system", "question", "tools"]
SHINGLE = "the violet capsule order total for each pharmacy"


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize(
    ("value", "counts"),
    [
        *[(v, "values 1, exact texts 0,") for v in (*HOLD_VALUES, G_VALUE)],
        (HOLD_LABEL, "values 1, exact texts 1,"),
        (SHINGLE, "values 0, exact texts 0, shingles 2, ids 0"),
        ("H1", "values 0, exact texts 0, shingles 0, ids 1"),
    ],
)
def test_holdout_content_in_an_agent_input_fails(  # noqa: PLR0913, PLR0917
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: str,
    counts: str,
) -> None:
    # G_VALUE matches only the f"{x:g}" form of the float 4321.0.
    args = _batch(tmp_path, _input(field, value))
    code, out = _run(args, capsys, monkeypatch)[:2]
    assert code == 1
    assert f"{_label(field)}: holdout-only {counts}" in out
    # scores.csv and report.md name H1 in holdout rows and sections by design.
    assert "scores.csv" not in out
    assert "report.md:" not in out


@pytest.mark.parametrize("value", [*HOLD_VALUES, G_VALUE])
def test_a_single_value_in_a_published_file_is_not_a_finding(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    # A short number in a score or a count matches by chance.
    args = _batch(tmp_path)
    _edit_scores(tmp_path / "B1", EVAL_ID, "crossing", value)
    (tmp_path / "B1" / "report.md").write_text(f"# Report\n\n{value} runs.\n")
    code, out = _run(args, capsys, monkeypatch)[:2]
    assert (code, out.splitlines()[-1]) == (0, "PASS")


# "quarter" is in the public question, "count" in the public check text.
LEAVES = [("quarter", False), ("count", False), ("harbourmaster", True)]


@pytest.mark.parametrize("case", LEAVES)
def test_a_key_value_in_a_public_question_or_check_text_is_not_holdout_only(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, bool],
) -> None:
    leaf, flagged = case
    args = _batch(tmp_path, Inputs(question=f"{PUBLIC_Q} {leaf}"))
    hold = {"H1": {"value": HOLD_VALUES[0], "extra": [leaf]}}
    _write_key(tmp_path / "holdout_key.json", hold)
    code, out = _run(args, capsys, monkeypatch)[:2]
    dropped = 0 if flagged else 1
    kept = f"holdout-only key values {2 - dropped} ({dropped} dropped as public "
    assert kept + "question or check text)" in out
    assert code == flagged
    assert (f"{_label('question')}: holdout-only values 1," in out) is flagged
    assert (out.splitlines()[-1] == "PASS") is not flagged


# A table name of 7 words once split on dots and underscores, so it has two 6-word
# shingles of its own.
TABLE = "lake.gold.zebra_pharmacy_capsule_orders_daily"


@pytest.mark.parametrize("in_public_key", [True, False])
def test_a_public_key_value_in_holdout_check_text_is_not_a_holdout_shingle(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    in_public_key: bool,
) -> None:
    # An eval row's cell names its own key's tables. A holdout check
    # text that names the same public table does not make that text holdout-only.
    args = _batch(tmp_path)
    check = f"{HOLD_CHECK} from {TABLE}"
    (tmp_path / "holdout.yaml").write_text(HOLDOUT_YAML.replace(HOLD_CHECK, check))
    public = {"must_not_use": [TABLE]} if in_public_key else {}
    _write_key(tmp_path / "eval_key.json", {"Q1": {"value": SHARED_VALUE, **public}})
    _edit_scores(tmp_path / "B1", EVAL_ID, "crossing", f"must_not_use:{TABLE}")
    code, out = _run(args, capsys, monkeypatch)[:2]
    assert code == (not in_public_key)
    if in_public_key:
        assert not any(line.startswith("scores.csv") for line in out.splitlines())
        assert out.splitlines()[-1] == "PASS"
    else:
        assert "scores.csv: exact texts 0, shingles 2" in out
