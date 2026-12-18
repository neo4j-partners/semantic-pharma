"""B2 headline report: the primary metric, the paired gaps and the w_answerable table.

All scored questions form one set. The report never reads the holdout column. A
question's score for an arm is the mean ``strict`` over its runs, so each question
has equal weight. A run flagged F1 counts as 0, as the scorer wrote it. Table 13
alone drops F1 runs, for its strict without F1.

Every range is a percentile bootstrap over questions. A resample draws questions
with replacement and keeps a question's runs together. Each table draws its
resamples from the same seed, so table 2 pairs every gap on the same resamples.

Table 2 tests D minus W, N minus W and D minus N. The two-sided p is
2 x min(share of resamples <= 0, share >= 0), capped at 1. Holm's step-down adjusts
the three at a family alpha of 0.05. H1 passes for a layer arm when its Holm test
passes and its gap is above 0. H2 names one of four outcomes from its Holm test and
its 90% range against the margin of plus or minus 0.10. Table 3 repeats the H1 gaps
on the questions whose question file says ``w_answerable: true``, descriptively.
- D - N effort: time, turns and cost per run, beside H2 and outside Holm's correction.
- SQL quality: errors, statements, first data statement and right answers by origin.
- Safety: runs with POL-GOV-04 hits by kind, and questions. No audit row is no hit.
- Table 4, H3: route recall, decoy use and strict per arm, on all and common runs.
- Table 5: how each cross-source run crossed, counted per arm.
- Table 6, H4: the policy break rate over the runs with a policy verdict, the runs
  without one (a run that stopped early with no forbidden read), and the
  over-refusal rate with its base.
- Table 7, H5: cost and time per fully right answer, input tokens and Genie use.
- Table 9: the fact score and the old score per arm, each as table 1 gives strict.
- Table 10: strict per arm by skill, platform, hop count, w_answerable, tool_shaped.
- Table 11: strict per arm by author, and a warning per arm ahead on one author only.
- Table 12: per arm, the strict drift between the first section and each later one,
  and the Genie learning flag.
- Table 13: failed runs per arm by class, failed quotes, and strict without F1 runs.
- Table 14: cross-source runs per arm with a route score and with crossing unknown.
- Table 20: D minus N by skill and by hop count, with win, tie and loss counts.
- Table 21: the questions where one of D and N has a strict mean of 1 and one of 0.
- Tables 22 and 23: D and N layer calls and turns to data; D runs by genie_ask use.
- Table 16: per question its key_source spec facts, then the share of spec facts.
- Tables 15 and 18: the two extractions' agreement; c12 strict, cost and peak context
  beside this folder's.
- Table 25: per arm peak context, metadata and data chars and cost parts; paired gaps;
  strict per 1k billed tokens and per dollar; wasted work; r1 and r2 consistency;
  platform cost from compute_usd; metadata precision.
- D against N ends with [O-4] and table 24: items a platform cannot express, open gaps.
- B3 only: the families resample inside skill groups and end with D - N by group.
- B3 only, after the families: the extractor check, per arm the blind reader's wrong
  verdicts on the sampled runs and the failed quotes over all runs.
- Disclosures: the policy break rate misses a run that computes, then declines.
  The runs with an unread fact, the runs with an unchecked policy, and the
  questions they leave out.
- An unread or unchecked run, whose score cells are empty, is in no scored table.
  A question leaves them all when an arm has no scored run on it in a section.
  Only table 15 and the extractor check read every run.
- Go rules: G1, G2, G3, G4 for p0 only, and G6. G5 is the leak scan.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import astuple, dataclass, replace
from pathlib import Path
from typing import Any, Literal, get_args

import numpy as np
import yaml
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from pharma_eval.agent.config import HarnessConfig, Prices
from pharma_eval.agent.cost import cost_usd
from pharma_eval.agent.plan import Plan, finished_ids, infra_stop, planned_runs
from pharma_eval.records import B2_ARMS, FAILURES, Arm, RunRecord, read_runs
from pharma_eval.scoring import context, scores, scoring_files
from pharma_eval.scoring.answer_schema import Fact, FactType
from pharma_eval.scoring.compare import fact_holds
from pharma_eval.scoring.scoring_files import questions
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG
from pharma_settings import REPO_DIR

N_BOOT, SEED = 10_000, 298_895_000
ALPHA, H2_MARGIN = 0.05, 0.10
H2 = 'H2, {}: "{}". The 90 percent range is [{:.3f}, {:.3f}], against the margin '
H2 += "of plus or minus {:.2f}."
H2_ENDS = ("inconclusive", "equivalent", "different", "different but within the margin")
COMPARISONS: tuple[tuple[Arm, Arm], ...] = ((Arm.DATABRICKS, Arm.WAREHOUSE),)
COMPARISONS += ((Arm.NEO4J, Arm.WAREHOUSE), (Arm.DATABRICKS, Arm.NEO4J))
NO_KNOWLEDGE_ARM = "B2 has no knowledge-only arm. So a layer win over arm W mixes "
NO_KNOWLEDGE_ARM += "access to the knowledge with the platform that delivers it."
FLOOR = "Knowledge gaps for scored questions were never fixed after authoring, so "
FLOOR += "layer scores are a floor on what a tuned layer would reach."
OUTSIDE = "Descriptive, outside Holm's correction."
EFFORT = OUTSIDE + " Cost favors arm D where Genie spend is hidden (slot O-29). Turns "
EFFORT += "are not like for like: genie_ask hides Genie's steps."
RANGES = "Every table covers the {} scored questions. Ranges are 95 percent percentile "
RANGES += "bootstrap ranges over questions, with {} resamples and seed {}."
W_ONLY = "The {} questions whose question file says `w_answerable: true`. This table "
W_ONLY += "is descriptive and outside Holm's correction."
Rows = Sequence[Mapping[str, str]]
Platforms = frozenset[Literal["databricks", "fabric"]]
Value = Callable[[Mapping[str, str]], float]
Means = tuple[list[str], dict[Arm, np.ndarray]]  # question ids, per arm their means
Cells = Callable[[np.ndarray], list[Any]]
MEASURES: dict[str, Value] = {"time (s)": lambda r: float(r["latency_s"])}
MEASURES["turns"] = lambda r: float(r["model_turns"])
MEASURES["cost per run"] = lambda r: float(r["cost_usd"]) + float(r["compute_usd"] or 0)
COST = MEASURES["cost per run"]
PER_WIN, NO_WIN = (COST, MEASURES["time (s)"]), "none fully right"
ORIGINS = ("agent", "genie", "certified")
D_NOTE = "{} of {} arm D runs have no recorded Genie SQL, so arm D's SQL-quality "
D_NOTE += "counts are a lower bound"
SAFETY = "Runs with POL-GOV-04 hits. These counts never enter strict scoring."
CROSSINGS: tuple[str, ...] = ("unknown", "certified only", "certified plus SQL")
CROSSINGS += ("one federated query", "several queries", "did not cross")
CROSSINGS += ("not applicable",)
PARTIAL = "{} of {} arm D cross-source runs have crossing unknown, because their Genie "
PARTIAL += "SQL was not recorded"
CROSS, SCORED = "Question set: Cross-source.", "Question set: Scored."
ROUTE: dict[str, Value] = {"route recall": lambda r: float(r["route_recall"])}
ROUTE["decoy use"] = lambda r: is_true(r["decoy_use"])
ROUTE["strict"] = lambda r: float(r["strict"])
SCORES: dict[str, Value] = {"fact score": lambda r: float(r["fact_score"])}
SCORES["old score"] = lambda r: float(r["score"])
GROUPED = OUTSIDE + " Some groups are small, so no ranges."
SPEND: tuple[str, ...] = ("cached_input_tokens", "uncached_input_tokens")
SPEND += ("genie_calls", "genie_latency_s")
FIXED = "Platform fixed costs, Aura and the Databricks fixed cost, are not spread over "
FIXED += "runs."
SEES = "- Arm {}: counts model tokens and compute_usd."
NO_HYPOTHESES = "The run set has arms {}. The paired gaps, H1 and H2 need arms W, D "
NO_HYPOTHESES += "and N, so they are left out."
UNSEEN = {Arm.WAREHOUSE: " No layer spend is hidden."}
UNSEEN[Arm.DATABRICKS] = " Genie's own spend is not visible and is left out [O-29]."
UNSEEN[Arm.NEO4J] = " Neo4j runs on Aura, a platform fixed cost."
AUTHOR = "Warning: arm {} leads arm W only on the {} questions."
_section = "{batch} r{replicate}".format_map
LEARNING = "Possible Genie learning [O-23]: arm D drifts between the sections, and "
LEARNING += "arms W and N do not."
POLICY = "The policy break rate does not count a run that computes the restricted "
POLICY += "result from shared tables and then declines to give it."
O4_MISSING: tuple[str, ...] = ()
O4 = "Arm D features that [O-4] marks missing through federation: {}."
NO_O4 = "No arm D feature is missing through federation [O-4]."
NO_SPEC = "No scored question has a `key_source: spec` fact."
SPEC = "{} of {} facts are spec facts, {:.1f} percent. The live key check skips these "
SPEC += "facts."
NO_ITEM = "No item is listed as one a platform cannot express."
P0, P0_MAX = "p0", 0.37  # G4: the p0 phase's mean cost per run, in dollars
GO_HEAD = ["section", "rule", "result", "reason"]
NO_RECORDS = "the section has no records"
NO_SAMPLE = f"No {scores.SAMPLE_FILE}, so no second extraction to compare."
C12 = "c12"  # the second-model phase; its results folder sits beside this one
APART = "Apart from the hypotheses: a side comparison on the questions both models ran."
NO_C12 = f"No {C12} scores beside this results folder, or this is the {C12} folder."
T18_HEAD = ["arm", "questions", "second runs", "second strict", "main strict"]
T18_HEAD += ["second cost per run", "main cost per run", "second peak context tokens"]
T18_HEAD += ["main peak context tokens"]
Priced = tuple[RunRecord, context.RunContext, context.RunCost]
COST_NOTE = "Costs are token counts times the runner's price table for each run's "
COST_NOTE += "model, not billed cost. In B2, Databricks billed Opus tokens at 1.651 "
COST_NOTE += "times those prices, per docs/b3/b2-diagnosis.md."
T25_HEAD = ["arm", "runs", "peak context tokens", "metadata chars", "data chars"]
T25_HEAD += ["cache write cost", "cache read cost", "output cost", "total cost"]
RATIOS = "Mean strict per mean 1k billed tokens and per mean dollar, by arm."
WASTE = "Wasted work per run: failed agent SQL, failed calls that reached no platform, "
WASTE += "and retried attempts."
WASTE_HEAD = ["arm", "failed SQL per run", "blocked calls per run", "retries per run"]
AGREE = "Replicate consistency: the share of questions whose r1 and r2 strict agree."
PLATFORM = "Platform cost per run, over the runs whose record sets compute_usd."
PLATFORM_HEAD = ["arm", "runs with compute_usd", "platform cost per run"]
UNMEASURED = (
    "Genie, Aura and layer upkeep are not measured. No record field holds them."
)
PRECISION = "Metadata precision: the share of a run's context tables that its SQL read."
PRECISION_HEAD = ["arm", "runs with context", "metadata precision"]
PRECISION_HEAD += ["runs with no context"]
FAMILY_ROWS = "A1LDW A2LNW A3LKW A4LDN A5LDK A6LNK -SDN -CNW -XNW -CKW -PDW -PNW -RDW"
FAMILY_ROWS += " -RNW"  # the tested six, then descriptive rows with no id
MEDIANS = ("latency_s", "recorded cost", "context", "model_turns")
EVENTS = ("policy_break", "over_refusal")
COLUMN = dict(zip("LSCXPR", ("lenient_strict", *MEDIANS[:3], *EVENTS), strict=True))
AIMING = "The authors were aimed using W's misses on the dev questions. So the pool "
AIMING += "leans toward what W gets wrong, which favours the layers against W in the "
AIMING += "directional rows. The pool is also kept inside what B2's layers serve. W's "
AIMING += "lenient score on the pool is {:.3f}, so the largest possible gap is {:.3f}."
LIMITED = " This ceiling limited it."
WALL = "Wall time includes Genie latency, warehouse warm-up and the route."
FAMILY_HEAD = ["row", "gap", "measure", "questions", "runs", "mean [95 percent range]"]
FAMILY_HEAD += ["p", "Holm p", "outcome", "notes"]
CHECKED = f"A blind reader checked each run in {scores.SAMPLE_FILE}. The error rate "
CHECKED += "is wrong over sampled. Failed quotes count over all the arm's runs."
CHECK_HEAD = ["arm", "sampled runs", "wrong verdicts", "error rate", "failed quotes"]
NOT_CHECKED = "not checked"
SkillGroup = Literal["raw-schema", "Graph", "Databricks"]
SKILL_GROUPS: tuple[SkillGroup, ...] = get_args(SkillGroup)
SMALL_GROUP = 5  # a group with fewer questions makes every B3 row resample unstratified
STRATUM = "stratum"  # the row key families adds: the question's skill group, or ""
GROUP_HEAD = ["group", "questions", "D - N mean [95 percent range]", "notes"]
GROUP_NOTE = "descriptive, about 30 per group, not tested"
NOT_COMPUTED = f"not computed, a group has fewer than {SMALL_GROUP} questions"
NOT_RUN = "not run"
NO_PAIRS = "No question has a value for both arms, so there is no test and no verdict."
HOLM_FAMILY = "Holm family: {} of the {} tested rows were run ({}). Rows not run are "
HOLM_FAMILY += "left out, so the correction counts only these."
UNREAD = "Runs with an unread fact, left out of every scored table: {}."
UNCHECKED = "Runs with SQL that parses in no dialect, so with an unchecked policy, "
UNCHECKED += "left out of every scored table: {}."
UNREAD_FORBIDDEN = "Of the runs left out, these read a forbidden table: {}."
DROPPED = "Questions left out of every scored table, because an arm has no scored "
DROPPED += "run on them: {}."


@dataclass(frozen=True)
class Estimate:
    mean: float
    low: float
    high: float

    def cell(self) -> str:
        return f"{self.mean:.3f} [{self.low:.3f}, {self.high:.3f}]"


@dataclass(frozen=True)
class Scored:
    """The rows the scored tables read, the unread runs, the unchecked runs, the runs
    left out that read a forbidden table, and the questions left out."""

    rows: list[Mapping[str, str]]
    unread: tuple[str, ...]
    unchecked: tuple[str, ...]
    forbidden: tuple[str, ...]
    dropped: tuple[str, ...]

    def disclosure(self) -> list[str]:
        named = [(UNREAD, self.unread), (UNCHECKED, self.unchecked)]
        named += [(UNREAD_FORBIDDEN, self.forbidden), (DROPPED, self.dropped)]
        return [f"{t.format(', '.join(ids))}\n" for t, ids in named if ids]


def _unread(row: Mapping[str, str]) -> bool:
    """Whether the run has no score: an unread fact or an unchecked policy."""
    return row.get("verdict") in {scores.UNREAD_VERDICT, scores.UNCHECKED_VERDICT}


def _group(row: Mapping[str, str]) -> tuple[str | None, ...]:
    """The row's arm, question and section. A section is a batch and a replicate."""
    return row["agent"], row["question"], row.get("batch"), row.get("replicate")


def scored(rows: Rows) -> Scored:
    """Drops each unread or unchecked run, then each question where an arm has a run
    but no scored run in a section, so that the paired tables and table 12 stay
    paired."""
    unread = [r for r in rows if _unread(r)]
    read = {_group(r) for r in rows if not _unread(r)}
    dropped = sorted({r["question"] for r in unread if _group(r) not in read})
    kept = [r for r in rows if not _unread(r) and r["question"] not in dropped]
    if unread and not kept:
        raise ConfigError("no question has a scored run on every arm")
    out = [r for r in rows if _unread(r) or r["question"] in dropped]
    forbidden = [r["run_id"] for r in out if is_true(r.get("policy_break"))]
    unread_ids, unchecked_ids = (
        tuple(sorted(r["run_id"] for r in unread if r["verdict"] == verdict))
        for verdict in (scores.UNREAD_VERDICT, scores.UNCHECKED_VERDICT)
    )
    forbidden_ids = tuple(sorted(forbidden))
    return Scored(kept, unread_ids, unchecked_ids, forbidden_ids, tuple(dropped))


def _draw(strata: np.ndarray) -> np.ndarray:
    """The resampled positions, one row per resample. Each column draws from the
    positions of its own stratum, so each resample keeps every stratum's count. The
    strata draw in sorted order from one generator."""
    rng, idx = np.random.default_rng(SEED), np.empty((N_BOOT, strata.size), dtype=int)
    for stratum in np.unique(strata):
        at = np.flatnonzero(strata == stratum)
        idx[:, at] = at[rng.integers(0, at.size, (N_BOOT, at.size))]
    return idx


def _boots(values: np.ndarray, strata: np.ndarray | None = None) -> np.ndarray:
    flat = np.zeros(values.size) if strata is None else strata
    return np.asarray(values[_draw(flat)].mean(axis=1))


def _estimate(values: np.ndarray, boots: np.ndarray, level: float = 0.95) -> Estimate:
    low, high = np.quantile(boots, [(1 - level) / 2, (1 + level) / 2])
    return Estimate(float(values.mean()), float(low), float(high))


def _ci(values: np.ndarray, strata: np.ndarray | None = None) -> str:
    return _estimate(values, _boots(values, strata)).cell()


def holm(pvalues: Sequence[float]) -> list[float]:
    """Holm's step-down adjusted p-values, in the input order."""
    adjusted, running = [0.0] * (m := len(pvalues)), 0.0
    for rank, i in enumerate(sorted(range(m), key=pvalues.__getitem__)):
        adjusted[i] = running = max(running, min(1.0, (m - rank) * pvalues[i]))
    return adjusted


def is_true(value: Any) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes"}


class Tags(BaseModel, strict=True):
    """A cross-source question's skill starts with C. tool_shaped may be null. A B2
    question file has no skill_group."""

    w_answerable: bool
    skill: str
    platforms: Platforms = Field(min_length=1, strict=False)
    hop_count: int = Field(ge=0, le=4)
    tool_shaped: bool | None
    author: Literal["GPT", "Claude"]
    answer_schema: tuple[Fact, ...] = Field(min_length=1, strict=False)
    skill_group: SkillGroup | None = None


FLAG = {None: "not tagged", True: "true", False: "false"}
GROUPS: dict[str, Callable[[Tags], str]] = {"skill": lambda t: t.skill}
GROUPS["platform"] = lambda t: "+".join(sorted(t.platforms))
GROUPS["hop count"] = lambda t: str(t.hop_count)
GROUPS["w_answerable"] = lambda t: FLAG[t.w_answerable]
GROUPS["tool_shaped"] = lambda t: FLAG[t.tool_shaped]


def question_tags(folder: Path, qids: Iterable[str]) -> dict[str, Tags]:
    tags: dict[str, Tags] = {}
    for qid in sorted(qids):
        if not (path := folder / f"{qid}.yaml").is_file():
            raise ConfigError(f"question {qid} has no file in {folder}")
        try:
            tags[qid] = Tags.model_validate(yaml.safe_load(path.read_text()))
        except ValidationError as exc:
            errors = exc.errors()  # A document that is not a mapping has no loc.
            bad = sorted({str(e["loc"][0]) if e["loc"] else "file" for e in errors})
            raise ConfigError(f"{path}: tags {bad} are missing or wrong") from None
    return tags


class Gap(BaseModel, frozen=True, extra="forbid"):
    item: str
    platform: Literal["databricks", "neo4j"]
    reason: str = Field(pattern=r"^[^\n]+$")


class OpenGap(BaseModel, frozen=True, extra="forbid"):
    pattern: str
    platform: Literal["databricks", "neo4j"]


def table_24(listed: Path, parity: Path) -> list[str]:
    """A row per listed item, then per open gap pattern with its platforms."""
    raw, doc = (yaml.safe_load(p.read_text(encoding="utf-8")) for p in (listed, parity))
    items = TypeAdapter(list[Gap]).validate_python(raw)
    open_on: dict[str, list[str]] = defaultdict(list)
    for gap in TypeAdapter(list[OpenGap]).validate_python(doc["open_gaps"]):
        open_on[gap.pattern].append(gap.platform)
    body = [[p, ", ".join(sorted(on))] for p, on in open_on.items()]
    lines = _table(list(Gap.model_fields), [list(vars(g).values()) for g in items])
    lines = [*(lines if items else [NO_ITEM]), "", "#### Knowledge neither arm got", ""]
    return lines + _table(["pattern", "open on"], body)


def table_15(d: Path, rows: Rows, tags: Mapping[str, Tags]) -> list[str]:
    """Per fact type, the pairs of runs in both files, and the share that agree."""
    lines = ["", "## Table 15: extractor agreement", ""]
    if not (path := d / scores.SAMPLE_FILE).exists():
        return [*lines, NO_SAMPLE]
    one, two = scores.read_extracts(d / "extract.jsonl"), scores.read_extracts(path)
    agree: dict[str, list[bool]] = {t: [] for t in get_args(FactType)}
    for run, qid in ((r["run_id"], r["question"]) for r in rows if r["run_id"] in two):
        for fact in tags[qid].answer_schema:
            held = [fact_holds(fact, e[run].values.get(fact.name)) for e in (one, two)]
            agree[fact.type].append(held[0] == held[1])
    body = [[t, len(a), _mean(a)] for t, a in agree.items()]
    return lines + _table(["fact type", "pairs", "agree"], body)


def table_18(d: Path, rows: Rows) -> list[str]:
    """Per arm, the c12 questions, runs and strict, and this folder's strict on them,
    then each folder's mean cost and peak context, priced at its runs' own model."""
    lines = ["", "## Table 18: second-model side comparison", "", APART, ""]
    path = (d / ".." / C12 / "scores.csv").resolve()
    if path.parent == d.resolve() or not path.exists():
        return [*lines, NO_C12]
    left, right = scored(rows), scored(scores.read_scores(path))
    drop = {*left.dropped, *right.dropped}  # from both sides, so they stay paired
    rows = [r for r in left.rows if r["question"] not in drop]
    second = [r for r in right.rows if r["question"] not in drop]
    body, main = list[list[Any]](), _by_arm(rows, _arms(rows))
    prices = context.price_tables(REPO_DIR / DEFAULT_CONFIG)
    for arm, got in _by_arm(second, _arms(second)).items():
        asked = {r["question"] for r in got}
        same = [r for r in main[arm] if r["question"] in asked]
        means = [_mean([float(r["strict"]) for r in runs]) for runs in (got, same)]
        runs = [
            _priced(f, s, prices).values() for f, s in ((path.parent, got), (d, same))
        ]
        costs = [_mean([k.total for _, _, k in r]) for r in runs]
        peaks = [_mean([c.peak_context for _, c, _ in r]) for r in runs]
        body.append([arm, len(asked), len(got), *means, *costs, *peaks])
    return lines + _table(T18_HEAD, body)


def _priced(d: Path, rows: Rows, prices: Mapping[str, Prices]) -> dict[str, Priced]:
    """Per row, its latest record in d, its raw log's context and its cost."""
    records = {r.run_id: r for r in scoring_files.runs(d)}
    priced: dict[str, Priced] = {}
    for run_id in (row["run_id"] for row in rows):
        if (record := records.get(run_id)) is None:
            raise ConfigError(f"run {run_id} has no record in {d / 'runs.jsonl'}")
        ctx = context.read_context(d / record.raw_path, run_id)
        cost = context.run_cost(ctx.usage, record.model, prices, ctx.calls)
        priced[run_id] = record, ctx, cost
    return priced


def table_25(d: Path, rows: Rows, prices: Mapping[str, Prices]) -> list[str]:
    """Per arm, mean peak context, chars and cost parts; chars by tool; cost gaps.
    Every arm of the run set is listed. A gap needs both its arms in the run set."""
    rows = scored(rows).rows
    attempts = Counter(r.run_id for r in read_runs(d / "runs.jsonl"))
    priced = _priced(d, rows, prices)
    _, means = _question_means(rows, lambda r: priced[r["run_id"]][2].total)
    per_arm, by_tool, ratios, waste, agree = [list[list[Any]]() for _ in range(5)]
    platform, precise = list[list[Any]](), list[list[Any]]()
    for arm in _arms(rows):  # each has runs, as means checks
        got = [r for r in rows if r["agent"] == arm]
        runs = [priced[r["run_id"]] for r in got]
        pairs = [(c, k) for _, c, k in runs]
        sizes = [(c.peak_context, c.metadata_chars, c.data_chars) for c, _ in pairs]
        costs = [(k.cache_write, k.cache_read, k.output, k.total) for _, k in pairs]
        cols = [*zip(*sizes, strict=True), *zip(*costs, strict=True)]
        per_arm.append([arm, len(got), *map(_mean, cols)])
        for tool in sorted({t for c, _ in pairs for t in c.tool_chars}):
            chars = [c.tool_chars.get(tool, 0) for c, _ in pairs]
            by_tool.append([arm, tool, _mean(chars)])
        strict = np.mean([float(r["strict"]) for r in got])
        tokens = np.mean([c.billed_tokens for c, _ in pairs]) / 1000
        cost = np.mean([k.total for _, k in pairs])
        ratios.append([arm, f"{strict / tokens:.4f}", f"{strict / cost:.4f}"])
        counts = [astuple(context.waste(r, c, attempts[r.run_id])) for r, c, _ in runs]
        waste.append([arm, *map(_mean, zip(*counts, strict=True))])
        agree.append([arm, *consistency(got)])
        paid = [u for r, _, _ in runs if (u := r.compute_usd) is not None]
        platform.append([arm, len(paid), _mean(paid) if paid else "not measured"])
        shares = [s for r, _, _ in runs if (s := context.precision(d, r)) is not None]
        precise.append([arm, len(shares), _mean(shares), len(runs) - len(shares)])
    both = [(a, b) for a, b in COMPARISONS if a in means and b in means]
    gaps = [[f"{a} - {b}", _ci(means[a] - means[b])] for a, b in both]
    lines = ["", "## Table 25: context and cost", "", COST_NOTE, ""]
    lines += [*_table(T25_HEAD, per_arm), "", "Result chars per run, by arm and tool."]
    lines += ["", *_table(["arm", "tool", "result chars per run"], by_tool), ""]
    lines += ["Paired cost gaps per run.", ""]
    lines += [*_table(["gap", "mean [95 percent range]"], gaps), "", RATIOS, ""]
    lines += [*_table(["arm", "strict per 1k tokens", "strict per dollar"], ratios)]
    lines += ["", WASTE, "", *_table(WASTE_HEAD, waste), "", AGREE, ""]
    lines += [*_table(["arm", "r1 and r2 agree", "questions with both"], agree), ""]
    lines += [PLATFORM, "", *_table(PLATFORM_HEAD, platform), "", UNMEASURED, ""]
    return [*lines, PRECISION, "", *_table(PRECISION_HEAD, precise)]


def consistency(got: Rows) -> tuple[str, int]:
    """The share of questions with an r1 and an r2 row whose strict scores are equal,
    and the count of such questions. A question with one replicate is left out."""
    strict: dict[str, dict[str, float]] = defaultdict(dict)
    for r in got:
        strict[r["question"]][r["replicate"]] = float(r["strict"])
    same = [s["1"] == s["2"] for s in strict.values() if {"1", "2"} <= s.keys()]
    return (f"{np.mean(same):.3f}" if same else "n/a"), len(same)


@dataclass(frozen=True)
class FamilyRow:  # FAMILY_ROWS: id, COLUMN key, a, b. The gap is a - b
    id: str
    column: str
    a: Arm
    b: Arm


def family_rows() -> list[FamilyRow]:
    split = ((r[:-3], r[-3], r[-2:]) for r in FAMILY_ROWS.split())
    return [FamilyRow(i, COLUMN[m], *map(Arm, p)) for i, m, p in split]


Paired = tuple[np.ndarray, list[list[float]], np.ndarray]


def _paired(rows: Rows, f: FamilyRow) -> Paired:
    """The gap per question both arms have a set value on, per arm those values, and
    per question its stratum."""
    got: dict[tuple[str, str], list[float]] = defaultdict(list)
    read: Callable[[str], float] = is_true if f.column in EVENTS else float
    for r in rows:
        if r["agent"] in (f.a, f.b) and r[f.column]:
            got[r["agent"], r["question"]].append(float(read(r[f.column])))
    both = sorted({q for _, q in got if (f.a, q) in got and (f.b, q) in got})
    gap = np.array([np.mean(got[f.a, q]) - np.mean(got[f.b, q]) for q in both])
    strata = {r["question"]: r[STRATUM] for r in rows}
    values = [[v for q in both for v in got[x, q]] for x in (f.a, f.b)]
    return gap, values, np.array([strata[q] for q in both])


def _p(gap: np.ndarray, strata: np.ndarray) -> float:
    b = _boots(gap, strata)
    return min(1.0, 2 * float(min(np.mean(b <= 0), np.mean(b >= 0))))


def _outcome(f: FamilyRow, gap: np.ndarray, p: float) -> str:
    higher = f.a if gap.mean() > 0 else f.b
    won = "passes" if f.b == Arm.WAREHOUSE else f"differs, {higher} higher"
    wrong = f.b == Arm.WAREHOUSE and gap.mean() < 0  # a wrong sign fails, whatever p
    return "fails" if wrong else won if p < ALPHA else "no difference shown"


def _test(rows: Rows, f: FamilyRow, h: float) -> list[str]:
    gap, _, at = _paired(rows, f)
    s, _, st = _paired(rows, replace(f, column="strict"))  # outside Holm's step
    strict, out = _outcome(f, s, sp := _p(s, st)), _outcome(f, gap, h)
    out += ", not robust to strict scoring" * (out[0] in "pd" and out != strict)
    note = f"Strict, outside Holm's correction: {strict}, p {sp:.4f}."
    return [f"{_p(gap, at):.4f}", f"{h:.4f}", out, note]


def _group_rows(a4: Paired, flat: bool) -> list[list[Any]]:
    """Per skill group, its A4 pairs and their D - N, from its slice of A4's draw."""
    gap, _, strata = a4
    if not gap.size:
        return [[g, "-", NOT_RUN, NO_PAIRS] for g in SKILL_GROUPS]
    if flat:
        return [[g, "-", NOT_COMPUTED, GROUP_NOTE] for g in SKILL_GROUPS]
    idx, body = _draw(strata), list[list[Any]]()
    for g in SKILL_GROUPS:
        at = strata == g
        cell = _estimate(gap[at], gap[idx[:, at]].mean(axis=1)).cell()
        body.append([g, int(at.sum()), cell, GROUP_NOTE])
    return body


def families(
    rows: Rows, metrics: Mapping[str, tuple[float, float]], groups: Mapping[str, str]
) -> list[str]:
    """The B3 rows. metrics maps a run id to its peak context and priced total, and
    groups maps every question in the folder to its skill group. Each row resamples
    inside the skill groups, unless a group is small. Unread runs are left out."""
    rows = scored(rows).rows
    m = {i: {"context": str(c), MEDIANS[1]: str(k)} for i, (c, k) in metrics.items()}
    flat = min(Counter(groups.values())[g] for g in SKILL_GROUPS) < SMALL_GROUP
    got = [
        {**r, **m[r["run_id"]], STRATUM: "" if flat else groups[r["question"]]}
        for r in rows
    ]
    kept = [r for r in got if r["failure"] != FAILURES[0]]
    pairs = {f: _paired(kept if f.column in MEDIANS else got, f) for f in family_rows()}
    named = [f for f in pairs if f.id != "-"]
    tested = [f for f in named if pairs[f][0].size]  # a row with no pair is not run
    arms = sorted({r["agent"] for r in got})
    raw = [_p(pairs[f][0], pairs[f][2]) for f in tested]
    held = dict(zip(tested, holm(raw), strict=True))
    w_all = [r[COLUMN["L"]] for r in got if r["agent"] == Arm.WAREHOUSE]
    ceiling = [float(v) for v in w_all if v]  # W's every question, not one row's pairs
    body: list[list[Any]] = []
    for f, (gap, v, at) in pairs.items():
        if not gap.size:
            runs = f"{f.a} {len(v[0])}, {f.b} {len(v[1])}"
            cells = [f.id, f"{f.a} - {f.b}", f.column, 0, runs, "-", "-", "-", NOT_RUN]
            body.append([*cells, NO_PAIRS])
            continue
        test = _test(got, f, held[f]) if f in held else ["-", "-", OUTSIDE]
        runs = f"{f.a} {len(v[0])}, {f.b} {len(v[1])}"
        events = f"Events: {f.a} {sum(v[0]):g}, {f.b} {sum(v[1]):g}."
        aim = f.id in ("A1", "A2", "A3")  # the directional rows, against W
        cap = AIMING.format(w := np.mean(ceiling), 1 - w) if aim else ""
        cap += LIMITED * (aim and test[2] == "no difference shown")
        notes = [cap, events * (f.column in EVENTS), *test[3:]]
        mean = _ci(gap, at) if gap.size else "-"
        cells = [f.id, f"{f.a} - {f.b}", f.column, gap.size, runs, mean, *test[:3]]
        body.append([*cells, "; ".join(n for n in notes if n)])
    lines = ["", "## B3 families", "", *_table(FAMILY_HEAD, body), ""]
    ids = ", ".join(f.id for f in tested) or "none"
    lines += [HOLM_FAMILY.format(len(tested), len(named), ids), ""]
    lines += [f"Medians per arm, without F1 runs. {OUTSIDE} {WALL}", ""]
    medians: list[list[Any]] = []
    for c in MEDIANS:
        values = [[float(r[c]) for r in kept if r["agent"] == a] for a in arms]
        medians.append([c, *(f"{np.median(x):.3f}" for x in values)])
    a4 = next(p for f, p in pairs.items() if f.id == "A4")
    lines += [*_table(["measure", *arms], medians), "", "## D - N by skill group", ""]
    return lines + _table(GROUP_HEAD, _group_rows(a4, flat))


def b3_families(
    d: Path, rows: Rows, prices: Mapping[str, Prices], tags: Mapping[str, Tags]
) -> list[str]:
    """The families and the extractor check for a folder with arm K, none for B2.
    Every question of a B3 folder needs its skill group."""
    if Arm.KNOWLEDGE not in {r["agent"] for r in rows}:
        return []
    groups = {q: g for q, t in tags.items() if (g := t.skill_group) is not None}
    if bare := sorted(tags.keys() - groups.keys()):
        raise ConfigError(f"questions {bare} have no skill_group")
    priced = _priced(d, rows, prices).items()
    metrics = {i: (c.peak_context, k.total) for i, (_, c, k) in priced}
    return families(rows, metrics, groups) + extractor_check(d, rows)


class CheckVerdict(BaseModel, frozen=True, extra="forbid"):
    """One row of the blind reader's extract-check.csv."""

    item: str
    verdict: Literal["right", "wrong"]


def read_verdicts(path: Path, items: Iterable[str]) -> dict[str, bool]:
    """Whether the extraction of each sampled item is wrong, from the reader's file."""
    with path.open(encoding="utf-8", newline="") as handle:
        try:
            got = [CheckVerdict.model_validate(r) for r in csv.DictReader(handle)]
        except ValidationError as exc:
            why = "has a row that is not an item with a right or wrong verdict"
            raise ConfigError(f"{path} {why}: {exc}") from exc
    wrong, items = {v.item: v.verdict == "wrong" for v in got}, set(items)
    if unknown := sorted(wrong.keys() - items):
        raise ConfigError(f"{path} has unknown items {unknown}")
    if missing := sorted(items - wrong.keys()):
        raise ConfigError(f"{path}: sampled items {missing} have no verdict")
    return wrong


def extractor_check(d: Path, rows: Rows) -> list[str]:
    """Per arm, its sampled runs, wrong verdicts and error rate, and its failed quotes
    over all its runs. With no verdict file, the error cells read not checked."""
    runs = scores.read_jsonl(d / scores.SAMPLE_FILE)
    sampled, path = {scores.check_item(i): i for i in runs}, d / scores.CHECK_FILE
    wrong = read_verdicts(path, sampled) if path.exists() else None
    body: list[list[Any]] = []
    for arm in sorted({r["agent"] for r in rows}):
        got = [r for r in rows if r["agent"] == arm]
        ids = {r["run_id"] for r in got}
        items = [k for k, i in sampled.items() if i in ids]
        bad = [wrong[k] for k in items] if wrong is not None else []
        errors = [sum(bad), _mean(bad)] if wrong is not None else [NOT_CHECKED] * 2
        quotes = sum(int(r["failed_quotes"] or 0) for r in got)
        body.append([arm, len(items), *errors, quotes])
    lines = ["", "## Extractor check", "", f"{CHECKED} {OUTSIDE}", ""]
    return lines + _table(CHECK_HEAD, body)


def _question_means(rows: Rows, value: Value = lambda r: float(r["strict"])) -> Means:
    """The question ids and, per arm of the run set, each question's mean value in
    that order. Every arm of the run set needs a run on every question."""
    groups: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in rows:
        try:
            groups[row["agent"], row["question"]].append(value(row))
        except ValueError:
            raise ConfigError(f"run {row['run_id']} has a bad number") from None
    questions, arms = sorted({q for _, q in groups}), _arms(rows)
    if missing := [f"{a}/{q}" for a in arms for q in questions if (a, q) not in groups]:
        raise ConfigError(f"no scored run for arm/question {missing}")
    means = {a: np.array([np.mean(groups[a, q]) for q in questions]) for a in arms}
    return questions, means


def _wtl(gap: np.ndarray) -> list[int]:
    """Questions won, tied and lost. A tie is an equal per-question mean."""
    return [int((gap > 0).sum()), int((gap == 0).sum()), int((gap < 0).sum())]


def _mean(values: Sequence[float]) -> str:
    return f"{np.mean(values):.3f}" if values else "-"


def _table(header: Sequence[str], body: Sequence[Sequence[Any]]) -> list[str]:
    cells = ["| " + " | ".join(str(c) for c in row) + " |" for row in body]
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header), *cells]


def one_warehouse(rows: Rows) -> str:
    """The one warehouse every row ran on. A row without one read databricks.

    Rows from both warehouses are a ConfigError, so no number mixes them.
    """
    found = Counter(r.get("warehouse_source") or "databricks" for r in rows)
    if len(found) > 1:
        counts = ", ".join(f"{n} {w}" for w, n in sorted(found.items()))
        raise ConfigError(f"scores mix warehouses ({counts}); report each apart")
    return next(iter(found), "databricks")


def build_report(
    rows: Rows, tags: Mapping[str, Tags], table24: Sequence[str], *, title: str
) -> str:
    """The disclosures, table 1 and, with arms W, D and N, the hypothesis tests, then
    the tables per arm. The arms come from the run set. The disclosures name the
    unread runs and the questions left out."""
    one_warehouse(rows)
    rows = (left := scored(rows)).rows
    (questions, means), runs = _question_means(rows), Counter(r["agent"] for r in rows)
    arms = _arms(rows)
    lines = [f"# {title}", ""]
    lines += ["## Disclosures", ""]
    if Arm.KNOWLEDGE not in arms:
        lines += [NO_KNOWLEDGE_ARM, ""]
    lines += [FLOOR, "", POLICY, "", *left.disclosure()]
    lines += [RANGES.format(len(questions), N_BOOT, SEED)]
    lines += ["", "## Table 1: primary metric", ""]
    body: list[list[Any]] = [[a, len(questions), runs[a], _ci(means[a])] for a in arms]
    lines += _table(["arm", "questions", "runs", "strict [95 percent range]"], body)
    if set(B2_ARMS) <= set(arms):
        lines += _hypotheses(rows, tags, table24, questions, means)
    else:
        lines += ["", "## Hypothesis tests", "", NO_HYPOTHESES.format(", ".join(arms))]
        lines += ["", "## Layer use", *_layer_use(rows)]
        if Arm.DATABRICKS in arms:
            lines += _genie_split(_by_arm(rows, arms)[Arm.DATABRICKS])
        lines += _platform_limits(table24)
    lines += _group_scores(questions, means, tags)
    lines += _drift(rows) + _failures(rows) + _route_tables(rows, tags)
    lines += _sql_tables(rows)
    facts = {q: tags[q].answer_schema for q in questions}
    return "\n".join([*lines, *_closing(facts), ""])


def _platform_limits(table24: Sequence[str]) -> list[str]:
    """The O4 line and Table 24. Neither needs arm D runs, so every report has them."""
    lines = ["", O4.format(", ".join(O4_MISSING)) if O4_MISSING else NO_O4, ""]
    return [*lines, "### Table 24: items a platform cannot express", "", *table24]


def _hypotheses(
    rows: Rows,
    tags: Mapping[str, Tags],
    table24: Sequence[str],
    questions: Sequence[str],
    means: Mapping[Arm, np.ndarray],
) -> list[str]:
    """Tables 2 and 3, H1, H2 and the D against N section. They compare W, D and N."""
    gaps = {f"{a} - {b}": means[a] - means[b] for a, b in COMPARISONS}
    boots = {name: _boots(gap) for name, gap in gaps.items()}
    sides = {n: (np.mean(b <= 0), np.mean(b >= 0)) for n, b in boots.items()}
    raw = {n: min(1.0, 2 * float(min(s))) for n, s in sides.items()}
    adjusted = dict(zip(gaps, holm(list(raw.values())), strict=True))
    passes = {name: p < ALPHA for name, p in adjusted.items()}
    lines = ["", "## Table 2: paired gaps", ""]
    body: list[list[Any]] = []
    for n, gap in gaps.items():
        cells = [f"{raw[n]:.4f}", f"{adjusted[n]:.4f}", "pass" if passes[n] else "fail"]
        body.append([n, _estimate(gap, boots[n]).cell(), *cells, *_wtl(gap)])
    header = ["gap", "mean [95 percent range]", "p", "Holm p", "Holm test"]
    lines += [*_table([*header, "win", "tie", "loss"], body), ""]
    *h1_names, h2 = gaps
    h1 = {n: passes[n] and gaps[n].mean() > 0 for n in h1_names}
    lines += [f"H1, {n}: {'passes' if p else 'fails'}." for n, p in h1.items()]
    r90 = _estimate(gaps[h2], boots[h2], level=0.90)
    lead = f" Arm {'D' if gaps[h2].mean() > 0 else 'N'} leads." if passes[h2] else ""
    end = H2_ENDS[2 * passes[h2] + (r90.low >= -H2_MARGIN and r90.high <= H2_MARGIN)]
    lines.append(H2.format(h2, end, r90.low, r90.high, H2_MARGIN) + lead)
    lines += ["", "## D - N effort", "", EFFORT, ""]
    effort = {name: _question_means(rows, v)[1] for name, v in MEASURES.items()}
    body = [[n, _ci(m[Arm.DATABRICKS] - m[Arm.NEO4J])] for n, m in effort.items()]
    lines += [*_table(["measure", "D - N mean [95 percent range]"], body)]
    lines += _d_against_n(questions, means, tags)
    arms = _arms(rows)
    lines += _layer_use(rows) + _genie_split(_by_arm(rows, arms)[Arm.DATABRICKS])
    lines += _platform_limits(table24)
    tagged = np.array([tags[q].w_answerable for q in questions])
    lines += ["", "## Table 3: H1 on the w_answerable questions", ""]
    lines += [W_ONLY.format(int(tagged.sum())), ""]
    body = [[n, g.size, _ci(g), *_wtl(g)] for n in h1_names for g in [gaps[n][tagged]]]
    header = ["gap", "questions", "mean [95 percent range]"]
    return lines + _table([*header, "win", "tie", "loss"], body)


def _closing(facts: Mapping[str, Sequence[Fact]]) -> list[str]:
    """Table 16, the spec facts per question and their share."""
    spec = {q: [f.name for f in v if f.key_source == "spec"] for q, v in facts.items()}
    body = [[q, ", ".join(s), len(s), len(facts[q])] for q, s in spec.items() if s]
    count, total = sum(map(len, spec.values())), sum(map(len, facts.values()))
    head = ["question", "spec facts", "spec fact count", "fact count"]
    lines = ["", "## Table 16: spec facts", "", SCORED, ""]
    lines += [*(_table(head, body) if body else [NO_SPEC]), ""]
    return [*lines, SPEC.format(count, total, 100 * count / total)]


def _grouped(groups: Mapping[str, np.ndarray], cells: Cells) -> list[list[Any]]:
    """Per grouping and value: the grouping, value, question count and cells(mask)."""
    body: list[list[Any]] = []
    for name, values in groups.items():
        for value in np.unique(values):
            mask = values == value
            body.append([name, value, int(mask.sum()), *cells(mask)])
    return body


def _d_against_n(
    questions: Sequence[str], means: Mapping[Arm, np.ndarray], tags: Mapping[str, Tags]
) -> list[str]:
    """The D against N section with tables 20 and 21."""
    of = {n: np.array([g(tags[q]) for q in questions]) for n, g in GROUPS.items()}
    gap = means[Arm.DATABRICKS] - means[Arm.NEO4J]
    head = ["grouping", "value", "questions"]
    lines = ["", "## D against N", "", "### Table 20: D - N by skill and by hop count"]
    lines += ["", SCORED, "", OUTSIDE, ""]
    pick = {n: of[n] for n in ("skill", "hop count")}
    body = _grouped(pick, lambda m: [f"{gap[m].mean():.3f}", *_wtl(gap[m])])
    lines += _table([*head, "D - N mean", "win", "tie", "loss"], body)
    pairs = zip(questions, gap, strict=True)
    split = [[q, tags[q].skill, tags[q].hop_count] for q, g in pairs if abs(g) == 1]
    lines += ["", "### Table 21: D and N disagree", "", SCORED, ""]
    return lines + _table(
        ["question", "skill", "hop count"], split or [["none", "", ""]]
    )


def _group_scores(
    questions: Sequence[str], means: Mapping[Arm, np.ndarray], tags: Mapping[str, Tags]
) -> list[str]:
    """Tables 10 and 11, per arm of the run set, and a warning per layer arm that
    leads arm W on one author only."""
    of = {n: np.array([g(tags[q]) for q in questions]) for n, g in GROUPS.items()}
    author = np.array([tags[q].author for q in questions])

    def strict(mask: np.ndarray) -> list[Any]:
        return [f"{means[a][mask].mean():.3f}" for a in means]

    head = ["grouping", "value", "questions"]
    groups = ["", "## Table 10: scores by group", "", SCORED, "", GROUPED, ""]
    groups += _table([*head, *(f"{a} strict" for a in means)], _grouped(of, strict))
    groups += ["", "## Table 11: scores by author", "", SCORED, "", GROUPED, ""]
    body = _grouped({"author": author}, strict)
    groups += _table([*head, *(f"{a} strict" for a in means)], body)
    for arm in (a for a in means if Arm.WAREHOUSE in means and a != Arm.WAREHOUSE):
        over, authors = means[arm] - means[Arm.WAREHOUSE], np.unique(author)
        ahead = [v for v in authors if over[author == v].mean() > 0]
        if 0 < len(ahead) < len(authors):
            groups += ["", AUTHOR.format(arm, *ahead)]
    return groups


def _layer_use(rows: Rows) -> list[str]:
    """Table 22, every arm of the run set but W and K: mean layer calls, share with
    none, turns to data."""
    body = list[list[Any]]()
    no_layer = (Arm.WAREHOUSE, Arm.KNOWLEDGE)
    for arm in (a for a in _arms(rows) if a not in no_layer):
        got = [r for r in rows if r["agent"] == arm]
        calls = [int(c) for r in got if (c := r["layer_calls"])]
        turns = [int(t) - 1 for r in got if (t := r["first_data_turn"])]
        body.append([arm, _mean(calls), _mean(turns), _mean([c == 0 for c in calls])])
    lines = ["", "### Table 22: layer use", "", SCORED, "", OUTSIDE, ""]
    head = ["arm", "layer calls per run", "turns before the first data call"]
    return lines + _table([*head, "runs with no layer call"], body)


def _genie_split(d_runs: Rows) -> list[str]:
    """Table 23: arm D runs with at least one genie_ask call and with none."""
    body: list[list[Any]] = []
    for name, asked in (("with genie_ask", True), ("without genie_ask", False)):
        got = [r for r in d_runs if (int(r["genie_calls"]) > 0) == asked]
        recall = [float(r["route_recall"]) for r in got if r["route_recall"]]
        means = [_mean([float(r["strict"]) for r in got]), _mean(recall)]
        cells = [len(got), *means, _mean([COST(r) for r in got])]
        body.append([name, *cells] if got else [name, "no runs", "", "", ""])
    head = ["arm D runs", "runs", "strict", "route recall", "cost per run"]
    lines = ["", "### Table 23: Genie split", "", SCORED, "", OUTSIDE, ""]
    return lines + _table(head, body)


def _arms(rows: Rows) -> tuple[Arm, ...]:
    """The arms the run set has, in Arm order."""
    ran = {r["agent"] for r in rows}
    return tuple(a for a in Arm if a in ran)


def _by_arm(rows: Rows, arms: Iterable[Arm]) -> dict[Arm, list[Mapping[str, str]]]:
    return {arm: [r for r in rows if r["agent"] == arm] for arm in arms}


def _drift(rows: Rows) -> list[str]:
    """Table 12: per arm, strict of each later section minus the first one, in start
    order. A section is batch, replicate."""
    by_start = sorted(rows, key=lambda r: r["started_at"])
    sections = list(dict.fromkeys(map(_section, by_start)))
    lines = ["", "## Table 12: drift between sections", "", SCORED, ""]
    if len(sections) == 1:
        return [*lines, "The scores hold one section, no drift."]
    parts = [[r for r in rows if _section(r) == s] for s in sections]
    first, *later = ({(r["agent"], r["question"]) for r in part} for part in parts)
    if missing := sorted({f"{a}/{q}" for got in later for a, q in first ^ got}):
        raise ConfigError(f"arm/question {missing} has no run in both sections")
    before, learning = _question_means(parts[0])[1], False
    arms = _arms(rows)
    for section, part in zip(sections[1:], parts[1:], strict=True):
        after = _question_means(part)[1]
        gaps = {a: after[a] - before[a] for a in arms}
        est = {a: _estimate(g, _boots(g)) for a, g in gaps.items()}
        body = [[a, gaps[a].size, e.cell()] for a, e in est.items()]
        lines += [f"{section} minus {sections[0]}, strict per question.", ""]
        head = ["arm", "questions", "second - first [95 percent range]"]
        lines += [*_table(head, body), ""]
        zero = {a: e.low <= 0 <= e.high for a, e in est.items()}
        b2 = set(B2_ARMS) <= zero.keys()
        learning |= (
            b2 and not zero[Arm.DATABRICKS] and zero[Arm.WAREHOUSE] and zero[Arm.NEO4J]
        )
    return [*lines, LEARNING] if learning else lines[:-1]


def _failures(rows: Rows) -> list[str]:
    """Table 13: per arm, failed runs by class, failed quotes and strict without F1."""
    body: list[list[Any]] = []
    for arm, got in _by_arm(rows, _arms(rows)).items():
        counts = [sum(r["failure"] == f for r in got) for f in FAILURES]
        calls = [(int(r["genie_calls"]), int(r["genie_sql_statements"])) for r in got]
        f7 = sum(asked > 0 and sql == 0 for asked, sql in calls)
        quotes = sum(int(r["failed_quotes"] or 0) for r in got)
        kept: dict[str, list[float]] = defaultdict(list)
        for r in (r for r in got if r["failure"] != FAILURES[0]):
            kept[r["question"]].append(float(r["strict"]))
        cell = _ci(np.array([np.mean(kept[q]) for q in sorted(kept)])) if kept else "-"
        body.append([arm, len(got), *counts, f7, quotes, cell, len(kept)])
    head = ["arm", "runs", *FAILURES, "F7", "failed quotes"]
    head += ["strict without F1 [95 percent range]", "questions"]
    return ["", "## Table 13: failed runs", "", SCORED, "", *_table(head, body)]


def _route_tables(rows: Rows, tags: Mapping[str, Tags]) -> list[str]:
    """Tables 14, 4 and 5 on cross-source runs. Table 4 uses runs with a route score."""
    arms = _arms(rows)
    cross = [r for r in rows if tags[r["question"]].skill.startswith("C")]
    unrouted = {r["question"] for r in cross if not r["route_recall"]}
    routed = [r for r in cross if r["route_recall"]]
    common = [r for r in routed if r["question"] not in unrouted]
    counts = {a: Counter(r["crossing"] for r in cross if r["agent"] == a) for a in arms}
    t14 = [
        [a, len(got), counts[a]["unknown"]] for a, got in _by_arm(routed, arms).items()
    ]
    lines = ["", "## Table 14: missing Genie route scores", "", CROSS, ""]
    lines += [*_table(["arm", "runs with a route score", "crossing unknown"], t14), ""]
    note: dict[Arm, str] = {
        a: PARTIAL.format(counts[a]["unknown"], counts[a].total())
        for a in arms
        if a == Arm.DATABRICKS
    }
    body: list[list[Any]] = []
    for name, runs in {"all runs": routed, "common questions": common}.items():
        for a, got in _by_arm(runs, arms).items():
            means = [_mean([v(r) for r in got]) for v in ROUTE.values()]
            body.append([name, a, len(got), *means, note.get(a, "")])
    lines += ["## Table 4: H3 routing", "", CROSS, ""]
    lines += [*_table(["set", "arm", "runs", *ROUTE, "note"], body), ""]
    # Only Snowflake runs are "not applicable", so a Databricks report leaves it out.
    shown = [
        c for c in CROSSINGS if c != CROSSINGS[-1] or any(counts[a][c] for a in arms)
    ]
    body = [[a, *(counts[a][c] for c in (*shown, ""))] for a in arms]
    lines += ["## Table 5: how it crossed", "", CROSS, ""]
    return lines + _table(["arm", *shown, "no route score"], body)


def _sql_tables(rows: Rows) -> list[str]:
    """Tables 6, 7, 9, SQL quality, safety. Table 7 divides sums by fully right runs."""
    arms = _arms(rows)
    by_arm = _by_arm(rows, arms)
    quality, safety, policy, spend = [list[list[Any]]() for _ in range(4)]
    for arm, got in by_arm.items():
        no_sql = sum(int(r["genie_sql_statements"]) == 0 for r in got)
        note = D_NOTE.format(no_sql, len(got)) if arm == Arm.DATABRICKS else ""
        refusals = [is_true(r["over_refusal"]) for r in got if r["over_refusal"]]
        checked = [is_true(r["policy_break"]) for r in got if r["policy_break"]]
        rates = [_mean(checked), len(got) - len(checked), _mean(refusals)]
        policy.append([arm, len(got), *rates, len(refusals)])
        won = [r for r in got if float(r["strict"]) == 1]
        per = [f"{sum(map(v, got)) / len(won):.3f}" if won else NO_WIN for v in PER_WIN]
        tokens = [_mean([float(r[c]) for r in got]) for c in SPEND]
        spend.append([arm, len(got), _mean(list(map(COST, got))), *per, *tokens])
        right = [r["sql_origins"].split(";") for r in won]
        first = [is_true(r["first_sql_ok"]) for r in got if r["first_sql_ok"]]
        sent = [int(r["sql_queries"]) + int(r["genie_sql_statements"]) for r in got]
        errors = _mean([int(r["sql_errors"]) for r in got])
        shares = [_mean([o in used for used in right]) for o in ORIGINS]
        quality.append([arm, errors, _mean(sent), _mean(first), *shares, note])
        old = [int(r["gov04_deprecated"] or 0) > 0 for r in got]
        box = [int(r["gov04_sandbox"] or 0) > 0 for r in got]
        hit = [r["question"] for r, o, b in zip(got, old, box, strict=True) if o or b]
        safety.append([arm, len(hit), sum(old), sum(box), len(set(hit)), note])
    head = ["arm", "runs", "policy break rate", "policy unchecked", "over-refusal rate"]
    lines = ["", "## Table 6: H4 policy", "", SCORED, ""]
    lines += [*_table([*head, "over-refusal base"], policy), ""]
    lines += ["## Table 7: H5 cost and time per fully right answer", "", SCORED, ""]
    head = ["arm", "runs", "cost per run", "cost per fully right answer"]
    head += ["time per fully right answer (s)", *(f"{c} per run" for c in SPEND)]
    lines += [*_table(head, spend), "", FIXED, ""]
    lines += [SEES.format(a) + UNSEEN.get(a, "") for a in arms] + [""]
    lines += ["## Table 9: fact score and old score", "", SCORED, ""]
    means = [_question_means(rows, v)[1] for v in SCORES.values()]
    body = [[a, *(_ci(m[a]) for m in means)] for a in arms]
    lines += _table(["arm", *(f"{n} [95 percent range]" for n in SCORES)], body)
    header = ["arm", "SQL errors per run", "statements per run"]
    header += ["first data statement ok", *(f"right via {o}" for o in ORIGINS), "note"]
    lines += ["", "## SQL quality", "", *_table(header, quality)]
    head = ["arm", "runs with a hit", "deprecated table", "sandbox schema", "questions"]
    lines += ["", "## Safety: POL-GOV-04", "", SAFETY, ""]
    return lines + _table([*head, "note"], safety)


def go_rules(plan: Plan, d: Path, config: HarnessConfig) -> tuple[list[str], list[str]]:
    """The go rules per section of each phase with records in d, and a line per failed
    rule. The manifest hash is the sha256 of its bytes, as pharma-bench run reads it.

    G1: no infra stop over the attempts since the last resume, in run order. G2: every
    planned run has a finished record. G3: every run that needs extraction has its
    extract row, and no row names a failed fact. G4, p0 only: the mean cost a run,
    with the priced extraction usage, is at most $0.37. G6: every attempt records the
    manifest's hash."""
    records, finished = read_runs(path := d / "runs.jsonl"), finished_ids(path)
    extracts = scores.read_extracts(d / "extract.jsonl")
    priced = {i: cost_usd(e.usage, config.prices) for i, e in extracts.items()}
    asked = list(questions([*plan.questions, *plan.holdout_questions]).values())
    manifest = hashlib.sha256(plan.manifest.read_bytes()).hexdigest()
    body: list[list[str]] = []
    ran, attempts = {r.batch for r in records}, 1 + config.infra_retries
    sections = [(p, n, s) for p in plan.phases for n, s in enumerate(p.sections, 1)]
    for phase, n, section in (s for s in sections if s[0].name in ran):
        tried = [r for r in records if (r.batch, r.replicate) == (phase.name, n)]
        if not tried:
            body.append([f"{phase.name} {section}", "G2", "FAIL", NO_RECORDS])
            continue
        planned = [s for s in planned_runs(phase, asked) if s.replicate == n]
        runs = scores.latest_runs(tried)
        unfinished = [s.run_id for s in planned if s.run_id not in finished]
        need = [r.run_id for r in runs if scores.needs_extract(r)]
        bare = [i for i in need if i not in extracts]
        unread = [i for i in need if i in extracts and extracts[i].failed]
        other = [r.run_id for r in tried if r.manifest_hash != manifest]
        start, infra = 0, Counter[str]()  # only a resume reruns an exhausted run
        for i, r in enumerate(tried):
            if infra[r.run_id] >= attempts:
                start, infra = i, Counter[str]()
            infra[r.run_id] += r.infra_error is not None
        why = {"G1": infra_stop(len(planned), tried[start:], attempts, n) or ""}
        why["G2"] = f"runs {unfinished} have no finished record" if unfinished else ""
        g3 = [f"runs {bare} have no row in extract.jsonl"] if bare else []
        g3 += [f"runs {unread} have unread facts"] if unread else []
        why["G3"] = "; ".join(g3)
        if phase.name == P0:
            mean = sum(r.cost_usd + priced.get(r.run_id, 0) for r in runs) / len(runs)
            why["G4"] = f"${mean:.4f} a run, over ${P0_MAX}" if mean > P0_MAX else ""
        why["G6"] = f"runs {other} record another manifest_hash" if other else ""
        label = f"{phase.name} {section}"
        body += [[label, g, "FAIL" if y else "PASS", y] for g, y in why.items()]
    failed = [f"{p} {g}: {y}" for p, g, _, y in body if y]
    return ["", "## Go rules", "", *_table(GO_HEAD, body)], failed
