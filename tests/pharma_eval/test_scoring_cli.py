from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from pharma_eval.agent.config import LLMRoute, Prices, load_harness_config
from pharma_eval.agent.cost import Usage
from pharma_eval.agent.fakes import FAKE_USAGE
from pharma_eval.agent.llm import AnthropicMessagesClient
from pharma_eval.agent.manifest import holdout_sha256
from pharma_eval.bench import EXIT_CAP
from pharma_eval.records import CONTEXT_TOO_LONG, Arm, RunRecord, append_run
from pharma_eval.scoring import cli as score_cli
from pharma_eval.scoring.cli import main as score_main
from pharma_eval.scoring.report import question_tags
from pharma_eval.scoring.scores import CHECK_SHEET, SAMPLE_FILE, read_jsonl, write_jsonl
from pharma_eval.scoring.scoring_files import load_key_with_manifest
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import EXIT_CONFIG, EXIT_INFRA, EXIT_OK

from ._gateway_fakes import HOST, _ask
from .scores_fixtures import TAGS, _record
from .test_extract import _LLM, GOOD, OUTAGE
from .test_scores_report import _hashed, _schema_files

KEY_TEXT = "KEY-TEXT-7"
GOOD_KEY = {"Q1": {"answer": KEY_TEXT}, "H6": {"answer": None}}


@pytest.mark.parametrize(
    ("doc", "named"),
    [
        ({"answers": GOOD_KEY | {"H7": None}}, "['H7']"),
        ({"answers": GOOD_KEY | {"H8": {"answr": KEY_TEXT}}}, "['H8']"),
        ({"answers": GOOD_KEY | {"H9": KEY_TEXT}}, "['H9']"),
        ({"answer": GOOD_KEY}, "['answers']"),
    ],
)
def test_a_bad_key_never_shows_a_value(tmp_path: Path, doc: object, named: str) -> None:
    path = tmp_path / "key.json"
    path.write_text(json.dumps({"manifest_hash": "h", "answers": GOOD_KEY}))
    assert load_key_with_manifest(path) == ({"Q1": KEY_TEXT, "H6": None}, "h")
    path.write_text(json.dumps(doc))
    with pytest.raises(ConfigError) as caught:
        load_key_with_manifest(path)
    assert str(path) in (message := str(caught.value)) and named in message
    assert "Q1" not in message and KEY_TEXT not in message
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


TAGGED = "w_answerable skill skill platforms platforms platforms hop_count author "
TAGGED += "hop_count tool_shaped tool_shaped file file answer_schema"
BAD = [None, None, 1, "fabric", [], ["aws"], 5, "AI", True, None, "yes", "", "[a]", []]


@pytest.mark.parametrize(("tag", "bad"), [*zip(TAGGED.split(), BAD, strict=True)])
def test_question_tags_need_every_tag(tmp_path: Path, tag: str, bad: object) -> None:
    """S01 has a null tool_shaped. A bad of None leaves the tag out. A bad file
    text that is empty or a list is not a mapping."""
    good = TAGS["S01"].model_dump(mode="json")
    (tmp_path / "Q1.yaml").write_text(yaml.safe_dump(good))
    assert question_tags(tmp_path, ["Q1"]) == {"Q1": TAGS["S01"]}
    doc = {k: v for k, v in good.items() if k != tag}
    doc |= {} if bad is None else {tag: bad}
    text = str(bad) if tag == "file" else yaml.safe_dump(doc)
    (tmp_path / "Q1.yaml").write_text(text)
    with pytest.raises(ConfigError, match=rf"tags \['{tag}'\] are missing or wrong"):
        question_tags(tmp_path, ["Q1"])


@pytest.mark.parametrize("case", ["extract", "scores", "mismatch", "beside", "lost"])
def test_a_bad_holdout_or_schema_file_stops_before_any_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    """A holdout hash the manifest lacks names both hashes, a lost manifest its path."""
    append_run(tmp_path / "runs.jsonl", _record("B1_W_Q1_r1"))
    append_run(tmp_path / "runs.jsonl", _record("B1_W_Q2_r1", qid="Q2"))
    schemas = _schema_files((holdout := tmp_path / "holdout") / "schemas", ["Q1"])
    (holdout / "holdout.yaml").write_text("a")
    args = _hashed(schemas)
    args[-1] += ".lost" if case == "lost" else ""
    was = holdout_sha256(holdout)
    _schema_files(schemas, ["Q3"] if case == "mismatch" else [])
    (holdout / "holdout.yaml").write_text("b" if case == "beside" else "a")
    more = ["--max-calls", "5", "--plan", "p.yaml"] if case == "extract" else []
    command = [case if case == "extract" else "scores", "--results-dir", str(tmp_path)]
    assert score_main([*command, *args, *more]) == EXIT_CONFIG
    err = capsys.readouterr().err
    new = f"{holdout} hashes to {holdout_sha256(holdout)}, not {was}"
    want = {"mismatch": new, "beside": new}
    want["lost"] = f"cannot read manifest {args[-1]}"
    assert want.get(case, "runs ['B1_W_Q2_r1'] questions ['Q2'] have no file in") in err
    assert "B1_W_Q1_r1" not in err
    assert not any((tmp_path / f).exists() for f in ("extract.jsonl", "scores.csv"))


ANSWER = "Shipped 4,217 units."
RUNS = {
    "new": replace(_record("B1_W_Q1_r1"), final_answer=ANSWER),
    "e1": replace(_record("B1_W_Q1_r2"), final_answer=ANSWER),
    "done": replace(_record("B1_W_Q1_r3"), final_answer=ANSWER),
    "infra": _record("B1_W_Q1_r4", infra="LLMError: x"),
    "too_long": replace(_record("B1_W_Q1_r5"), stop_reason=CONTEXT_TOO_LONG),
    "empty": replace(_record("B1_W_Q1_r6"), final_answer=""),
}
DONE_ROW = {"run_id": "B1_W_Q1_r3", "values": {}, "failed": [], "calls": 1}
DONE_ROW["usage"] = asdict(FAKE_USAGE)
IDS = "new run,has row,E1 run,skipped,max-calls,under cap,at cap,crosses cap,old rows"


@pytest.mark.parametrize(
    ("kinds", "steps", "max_calls", "cap", "code", "rows", "calls"),
    [
        (["new"], [GOOD], 1, 25, EXIT_OK, ["new"], 1),
        (["done", "new"], [GOOD], 1, 25, EXIT_OK, ["done", "new"], 1),
        (["e1", "new"], [OUTAGE] * 3 + [GOOD], 2, 25, EXIT_INFRA, ["new"], 4),
        (["infra", "too_long", "empty", "new"], [GOOD], 1, 25, EXIT_OK, ["new"], 1),
        (["new", "e1"], [GOOD, GOOD], 1, 25, EXIT_CONFIG, [], 0),
        (["e1", "new"], [GOOD, GOOD], 2, 0.21, EXIT_OK, ["e1", "new"], 2),
        (["e1", "new"], [GOOD, GOOD], 2, 0.2, EXIT_CAP, [], 0),
        (["e1", "new"], [GOOD, GOOD], 2, 0.205, EXIT_CAP, ["e1"], 1),
        (["done", "new"], [GOOD], 1, 0.205, EXIT_CAP, ["done"], 0),
    ],
    ids=IDS.split(","),
)
def test_extract_writes_one_row_per_run(  # noqa: PLR0913, PLR0917
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kinds: list[str],
    steps: list[str | Exception],
    max_calls: int,
    cap: float,
    code: int,
    rows: list[str],
    calls: int,
) -> None:
    """An E1 run gets no row, so a rerun extracts only that run. The caps here are
    list prices, so the harness bills at 1.0 times them."""
    monkeypatch.chdir(root)
    llm = _LLM(list(steps))
    monkeypatch.setattr(
        score_cli,
        "load_harness_config",
        lambda path: replace(load_harness_config(path), billed_multiplier=1.0),
    )
    monkeypatch.setattr(score_cli, "_messages_client", lambda harness: llm)
    for kind in kinds:
        append_run(tmp_path / "runs.jsonl", RUNS[kind])
    if "done" in kinds:
        write_jsonl(tmp_path / "extract.jsonl", [DONE_ROW])
    schemas = str(_schema_files(tmp_path / "h/schemas", ["Q1"]))
    args = ["extract", "--results-dir", str(tmp_path), *_hashed(schemas)]
    args += ["--max-calls", str(max_calls), "--config-dir", str(root / "eval/config")]
    args += ["--plan", str(_plan(tmp_path / "plan.yaml", cap_usd=cap))]
    assert (score_main(args), len(llm.requests)) == (code, calls)
    assert capsys.readouterr().err.count("cap stop: phase B1 ") == (code == EXIT_CAP)
    written = read_jsonl(tmp_path / "extract.jsonl")
    assert sorted(written) == sorted(RUNS[kind].run_id for kind in rows)
    assert "done" not in kinds or written[str(DONE_ROW["run_id"])] == DONE_ROW
    if "new" in rows:
        new = DONE_ROW | {"run_id": "B1_W_Q1_r1", "values": {"units": 4217}}
        new |= {"usage": asdict(FAKE_USAGE), "model": "claude-opus-5-5"}
        assert written["B1_W_Q1_r1"] == new


def test_extract_counts_the_billed_spend_against_the_cap(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The cap of the case that finishes at list price stops the run, since the
    shipped harness bills at 1.651 times the list price."""
    monkeypatch.chdir(root)
    llm = _LLM([GOOD, GOOD])
    monkeypatch.setattr(score_cli, "_messages_client", lambda harness: llm)
    for kind in ("e1", "new"):
        append_run(tmp_path / "runs.jsonl", RUNS[kind])
    schemas = str(_schema_files(tmp_path / "h/schemas", ["Q1"]))
    args = ["extract", "--results-dir", str(tmp_path), *_hashed(schemas)]
    args += ["--max-calls", "2", "--config-dir", str(root / "eval/config")]
    args += ["--plan", str(_plan(tmp_path / "plan.yaml", cap_usd=0.21))]
    assert score_main(args) == EXIT_CAP
    assert capsys.readouterr().err.count("cap stop: phase B1 ") == 1


@pytest.mark.parametrize(("max_calls", "code", "calls"), [(1, EXIT_OK, 1), (0, 2, 0)])
def test_extract_redoes_a_run_with_an_unread_fact(  # noqa: PLR0913, PLR0917
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    max_calls: int,
    code: int,
    calls: int,
) -> None:
    """The new row replaces the unread one and carries both extractions' calls and
    usage. Over --max-calls it stops before the call."""
    monkeypatch.chdir(root)
    llm = _LLM([GOOD])
    monkeypatch.setattr(score_cli, "_messages_client", lambda harness: llm)
    append_run(tmp_path / "runs.jsonl", RUNS["done"])
    unread = DONE_ROW | {"values": {"units": None}, "failed": ["units"]}
    write_jsonl(tmp_path / "extract.jsonl", [unread])
    schemas = str(_schema_files(tmp_path / "h/schemas", ["Q1"]))
    args = ["extract", "--results-dir", str(tmp_path), *_hashed(schemas)]
    args += ["--max-calls", str(max_calls), "--config-dir", str(root / "eval/config")]
    args += ["--plan", str(_plan(tmp_path / "plan.yaml"))]
    assert (score_main(args), len(llm.requests)) == (code, calls)
    row = read_jsonl(tmp_path / "extract.jsonl")[str(DONE_ROW["run_id"])]
    if not calls:
        assert row == unread
        return
    both = Usage(**asdict(FAKE_USAGE))
    both.add(FAKE_USAGE)
    assert (row["values"], row["failed"]) == ({"units": 4217}, [])
    assert (row["calls"], row["usage"]) == (2, asdict(both))


def _plan(path: Path, name: str = "B1", cap_usd: float = 25) -> Path:
    phase = {"name": name, "sections": ["a", "b"], "questions": ["Q1"], "seed": 7}
    phase |= {"arms": ["W", "N"], "workers": 1, "cap_usd": cap_usd}
    doc = {"manifest": "m.json", "phases": [phase], "holdout_dir": "h"}
    doc |= {"holdout_questions": [], "questions": ["q.yaml"]}
    path.write_text(yaml.safe_dump(doc))
    return path


def _sampled(arm: str, rep: int, i: int, infra: str | None = None) -> RunRecord:
    qid = f"Q{i:02d}"
    run = _record(f"p0_{arm}_{qid}_r{rep}", arm=Arm(arm), qid=qid, infra=infra)
    return replace(run, batch="p0", replicate=rep, final_answer=ANSWER)


SIZES = {("W", 1): 10, ("N", 1): 10, ("W", 2): 10, ("N", 2): 3}
SAMPLED = [_sampled(a, s, i) for (a, s), n in SIZES.items() for i in range(n)]
SAMPLED += [_sampled("N", 2, 9, infra="LLMError: x")]
SONNET_ROW = DONE_ROW | {"values": {"units": 4217}, "usage": asdict(FAKE_USAGE)}
SONNET_ROW |= {"model": (SONNET := "system.ai.claude-sonnet-5-5")}


@pytest.mark.parametrize(("name", "calls"), [("extract.jsonl", 27), (SAMPLE_FILE, 22)])
def test_extract_sample_draws_8_runs_per_section_and_arm(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, calls: int
) -> None:
    """A group under 8 gives all its runs, never the infra run. A rerun draws the same
    runs, skips the drawn runs with a row, and never reads or writes extract.jsonl."""
    monkeypatch.chdir(root)
    llm = _LLM([GOOD] * 60, model=SONNET)
    monkeypatch.setattr(score_cli, "_messages_client", lambda harness: llm)
    plan = _plan(tmp_path / "plan.yaml", "p0")
    schemas = _schema_files(tmp_path / "h/s", {r.question_id for r in SAMPLED})
    first, second = tmp_path / "first", tmp_path / "second"
    for record in SAMPLED:
        append_run(first / "runs.jsonl", record)
        append_run(second / "runs.jsonl", record)
    args = f"{' '.join(_hashed(schemas))} --max-calls 27 --sample {plan} --config-dir"
    args += f" eval/config/sonnet --plan {plan} --results-dir"
    assert score_main(["extract", *args.split(), str(first)]) == EXIT_OK
    drawn = read_jsonl(first / SAMPLE_FILE)
    sizes = Counter(i.split("_")[1] + i[-1] for i in drawn)
    assert sizes == {"W1": 8, "N1": 8, "W2": 8, "N2": 3}
    assert all(row == SONNET_ROW | {"run_id": i} for i, row in drawn.items())
    assert not (first / "extract.jsonl").exists()
    full = [DONE_ROW | {"run_id": r.run_id} for r in SAMPLED]
    write_jsonl(second / name, full if name != SAMPLE_FILE else [*drawn.values()][:5])
    before, llm.requests = read_jsonl(second / "extract.jsonl"), []
    assert score_main(["extract", *args.split(), str(second)]) == EXIT_OK
    assert (read_jsonl(second / SAMPLE_FILE), len(llm.requests)) == (drawn, calls)
    assert read_jsonl(second / "extract.jsonl") == before


TOOLED = [
    replace(_sampled(a, 1, i), final_answer=f"Via get_context: {ANSWER}")
    for i, a in enumerate("WNW")
]
HIDDEN: dict[str, Callable[[RunRecord], str]] = {"run id": lambda r: r.run_id}
HIDDEN |= {"arm": lambda r: f'"{r.arm.value}"', "question id": lambda r: r.question_id}
HIDDEN["tool name"] = lambda _: "get_context"


@pytest.mark.parametrize("hidden", HIDDEN.values(), ids=list(HIDDEN))
def test_check_sheet_shows_each_sampled_answer_blind(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    hidden: Callable[[RunRecord], str],
) -> None:
    """One row per sampled run, by item, with the scrubbed answer and no arm trace."""
    monkeypatch.chdir(root)
    for record in TOOLED:
        append_run(tmp_path / "runs.jsonl", record)
    drawn = TOOLED[:2]  # the third run is not sampled
    write_jsonl(
        tmp_path / SAMPLE_FILE, [SONNET_ROW | {"run_id": r.run_id} for r in drawn]
    )
    schemas = _schema_files(tmp_path / "h/s", {r.question_id for r in TOOLED})
    args = ["check-sheet", "--results-dir", str(tmp_path), *_hashed(schemas)]
    assert score_main(args) == EXIT_OK
    lines = (tmp_path / CHECK_SHEET).read_text().splitlines()
    facts = [{"name": "units", "prompt": "How many?", "value": 4217}]
    items = sorted(sha256(r.run_id.encode()).hexdigest()[:12] for r in drawn)
    rest = {"answer": f"Via [tool]: {ANSWER}", "facts": facts}
    want = [{"item": item} | rest for item in items]
    assert [json.loads(line) for line in lines] == want
    assert not [r.run_id for r in TOOLED for line in lines if hidden(r) in line]


def test_the_sonnet_harness_differs_only_in_model_prices_and_billing(
    root: Path,
) -> None:
    sonnet = load_harness_config(root / "eval/config/sonnet/harness.yaml")
    opus = load_harness_config(root / "eval/config/harness.yaml")
    assert (sonnet.model, sonnet.llm.endpoint) == ("claude-sonnet-5-5", SONNET)
    assert sonnet.prices == Prices(2.0, 10.0, 0.1, 2.5)  # input, output, cache r/w
    same = replace(sonnet, model=opus.model, llm=opus.llm, prices=opus.prices)
    assert replace(same, billed_multiplier=opus.billed_multiplier) == opus


@pytest.mark.parametrize(
    ("route", "sent", "fence"),
    [
        (LLMRoute.GATEWAY, "system.ai.claude-opus-5-5", "Gateway"),
        (LLMRoute.ANTHROPIC, "claude-opus-5-5", "HTTP"),
    ],
)
def test_the_extractor_client_follows_the_route_offline(
    root: Path, monkeypatch: pytest.MonkeyPatch, route: LLMRoute, sent: str, fence: str
) -> None:
    for name in ("DATABRICKS_HOST", "DATABRICKS_CONFIG_PROFILE", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, HOST)
    opus = load_harness_config(root / "eval/config/harness.yaml")
    harness = replace(opus, llm=replace(opus.llm, route=route))
    spy = Mock(wraps=getattr(AnthropicMessagesClient, f"for_{route}"))
    monkeypatch.setattr(AnthropicMessagesClient, f"for_{route}", spy)
    with pytest.raises(BaseException, match=f"live {fence} in tests"):
        _ask(score_cli._messages_client(harness))
    kwargs = spy.call_args.kwargs
    assert (kwargs["model"], kwargs["max_tokens"]) == (sent, opus.max_tokens)
