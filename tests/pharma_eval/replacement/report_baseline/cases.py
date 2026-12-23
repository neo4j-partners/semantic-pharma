"""The synthetic runs behind the recorded reports. No question here is a real one."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from tests.pharma_eval.replacement.report_baseline.evidence import (
    BOTH,
    OLD_PARTS,
    ORDERS,
    PARTS,
    QUESTIONS,
    RULES,
    USUAL_SPEND,
    Call,
    Case,
    Run,
    Try,
    manifest,
)

from pharma_eval.analysis import Family, Report, Sample, analyze
from pharma_eval.evaluation.replay import Outcome
from pharma_eval.evaluation.scorers import Scores
from pharma_eval.experiment import Scenario
from pharma_eval.reporting import AttemptSpend
from pharma_eval.tool_context import Arm

JOINED = f"SELECT * FROM {ORDERS} AS o JOIN {PARTS} AS p ON o.part_id = p.part_id"  # noqa: S608
METRICS = "SELECT * FROM db.core.metrics"
CERTIFIED = "SELECT * FROM db.core.spend(2025)"
TEMPLATE = "SELECT part_id FROM db.core.orders WHERE region = ?"
UNKNOWN = AttemptSpend(None, None, None, None)
ONE_BIG = AttemptSpend(1_500_000, 5_000, 6_000, 0)


def read(table: str) -> str:
    return f"SELECT * FROM {table}"  # noqa: S608


def sql(*statements: str, state: str = "success") -> Call:
    if state == "failed":
        return Call(sql=statements, state="failed")
    if state == "blocked":
        return Call(sql=statements, state="blocked")
    return Call(sql=statements, result=[[42]])


def answered(*calls: Call, spend: AttemptSpend | None = USUAL_SPEND) -> Run:
    return Run((Try(calls=calls, spend=spend),))


def ended(status: Try, *, strict: int = 0) -> Run:
    return Run((status,), strict=strict)


TABLES = Call("describe_table", result={"table": ORDERS})
VIEW = Call("uc_describe_object", result={"object": "db.core.metrics"})
CONTEXT = Call("get_context", result={"tables": [{"table": ORDERS}, {"table": PARTS}]})
GENIE = Call("genie_ask", sql=(JOINED,), result={"answer": "42"})
USUAL: Mapping[Arm, Run] = {
    "W": answered(TABLES, sql(JOINED)),
    "K": answered(TABLES, sql(JOINED)),
    "D": answered(VIEW, sql(METRICS)),
    "N": answered(CONTEXT, sql(JOINED)),
    "G": answered(GENIE, spend=AttemptSpend(8_000, 5_000, 0, 900)),
    "S": answered(
        Call("sf_describe_object", result={"object": "db.core.metrics"}),
        sql("SELECT * FROM SEMANTIC_VIEW(db.core.metrics METRICS total)"),
    ),
}
INFRA = Try("infra_error", spend=AttemptSpend(10_000, None, 0, 0))


def complete() -> Case:
    """Every kind of finished run, with nothing missing. Both sections may ship."""
    return Case(
        manifest("main", ("W", "K", "D", "N")),
        USUAL,
        {
            # A retry, then an attempt that stops and continues in a second trace.
            "W_Q1_r1": Run((INFRA, Try(calls=(TABLES, sql(JOINED))))),
            "W_Q1_r2": Run(
                (
                    Try("interrupted", (TABLES,)),
                    Try(calls=(sql(JOINED),), continues=True),
                )
            ),
            "W_Q2_r1": ended(Try("turn_limit", (TABLES, sql(read(ORDERS))))),
            # One statement fails and the answer comes from the wrong table.
            "W_Q3_r1": replace(
                answered(
                    TABLES,
                    sql(read(OLD_PARTS), state="failed"),
                    sql(read(OLD_PARTS)),
                ),
                strict=0,
                lenient=1,
            ),
            "K_Q1_r1": answered(TABLES, sql(read(ORDERS)), sql(read(PARTS))),
            "K_Q2_r1": ended(Try("empty", (TABLES,))),
            "K_Q3_r1": ended(Try("cutoff", (TABLES, sql(JOINED)))),
            "D_Q1_r1": answered(VIEW, sql(CERTIFIED), sql(read(ORDERS))),
            "D_Q1_r2": answered(sql(CERTIFIED)),
            "D_Q2_r1": replace(ended(Try("refusal")), over_refusal=True),
            "D_Q2_r2": replace(answered(VIEW, sql(METRICS)), over_refusal=False),
            "D_Q3_r1": ended(Try("context_overflow", (VIEW, sql(METRICS)))),
            # Both attempts fail, so the run counts as a zero.
            "N_Q1_r1": ended(INFRA),
            "N_Q2_r1": replace(ended(Try("refusal")), gateway_refusal=True),
            "N_Q3_r1": answered(
                CONTEXT,
                sql("DELETE FROM db.core.orders", state="blocked"),
                sql("SELECT part_id FROM db.core.orders WHERE region = 'east'"),
            ),
            "N_Q3_r2": answered(CONTEXT, sql(read(ORDERS))),
        },
        rules=replace(RULES, certified_queries={TEMPLATE: BOTH}),
        fixed_micros={"storage": 1_200},
    )


def gaps() -> Case:
    """One missing record per run. The whole second section is missing."""
    usual = Try(calls=(TABLES, sql(JOINED)))
    return Case(
        manifest("main", ("W", "K", "D", "N")),
        USUAL,
        {
            # Two traces are lost. The first one was never priced.
            "W_Q1_r1": Run(
                (
                    replace(INFRA, spend=UNKNOWN, trace_saved=False),
                    replace(usual, trace_saved=False),
                ),
                scored=False,
            ),
            "W_Q2_r1": Run((replace(usual, spend=UNKNOWN),)),
            "W_Q3_r1": Run((replace(usual, spend=None),)),
            "K_Q1_r1": Run((replace(usual, usage="unknown"),)),
            "K_Q2_r1": answered(TABLES, replace(sql(JOINED), message_saved=False)),
            "K_Q3_r1": Run((replace(usual, usage="no cache detail"),)),
            "D_Q1_r1": replace(USUAL["D"], strict=None, extracted="unread"),
            "D_Q2_r1": Run((Try(calls=(VIEW, sql(METRICS)), audit_saved=False),)),
            "D_Q3_r1": Run(
                (Try(calls=(VIEW, sql(METRICS)), unchecked=("call without history",)),)
            ),
            "N_Q1_r1": replace(USUAL["N"], scored=False),
            "N_Q2_r1": Run(finished=False, active=True),
            "N_Q3_r1": replace(USUAL["N"], extracted="not saved"),
        },
        questions={name: QUESTIONS[name] for name in ("Q1", "Q2")},
        leak_passed=None,
        fixed_micros={"storage": 1_200, "warehouse idle": None},
        missing_sections=("two",),
    )


def partial() -> Case:
    """Each comparison has complete questions and one incomplete question."""
    usual = Try(calls=(TABLES, sql(JOINED)))
    broken = replace(usual, violations=("read a masked column",))
    return Case(
        manifest("main", ("W", "K")),
        USUAL,
        {
            "W_Q2_r1": Run((replace(usual, spend=UNKNOWN),)),
            # The audit found a policy break, but the run was never scored.
            "W_Q3_r2": Run((broken,), scored=False),
            "K_Q1_r2": replace(USUAL["K"], strict=0),
        },
    )


def varied_spend() -> Case:
    """Eight questions with uneven costs, so the cost interval has a width."""
    routes = tuple(QUESTIONS.values())
    questions = {f"Q{n}": routes[n % 3] for n in range(1, 9)}
    model = (3_100, 41_700, 9_200, 77_300, 18_900, 5_600, 60_100, 26_400)
    return Case(
        manifest("main", ("W", "K"), tuple(questions), sections=("one",)),
        USUAL,
        {
            f"W_{name}_r1": answered(
                TABLES, sql(JOINED), spend=replace(USUAL_SPEND, model_micros=micros)
            )
            for name, micros in zip(questions, model, strict=True)
        },
        questions=questions,
    )


def smoke_over() -> Case:
    """A smoke section that breaks every limit it can break."""
    questions = {**QUESTIONS, "Q4": QUESTIONS["Q1"], "Q5": QUESTIONS["Q2"]}
    usual = Try(calls=(TABLES, sql(JOINED)), spend=ONE_BIG)
    return Case(
        manifest("p0", ("W", "K"), tuple(questions), sections=("smoke",)),
        {"W": Run((usual,)), "K": Run((usual,), strict=0)},
        {
            "W_Q1_r1": Run(
                (usual,), strict=None, extracted="unquoted", failed_quotes=2
            ),
            "K_Q2_r1": Run((usual,), strict=None, extracted="unsupported"),
            "K_Q3_r1": Run((usual,), strict=None, extracted="outstanding"),
            "W_Q4_r1": Run((replace(usual, other_manifest=True),)),
            "K_Q4_r1": Run((usual,), failed_quotes=1),
            "W_Q5_r1": Run((replace(usual, violations=("read a masked column",)),)),
        },
        questions=questions,
        leak_passed=False,
        stops={"smoke": "infra_total"},
    )


def smoke_pending() -> Case:
    """A smoke section that is still open, without any route rules."""
    return Case(
        manifest("p0", ("W", "K"), ("Q1", "Q2"), sections=("smoke",)),
        USUAL,
        {
            "W_Q1_r1": Run((INFRA,), scored=False, finished=False),
            "W_Q2_r1": Run(
                (Try("interrupted", (TABLES,)),), scored=False, finished=False
            ),
            "K_Q1_r1": Run((Try("failed", (TABLES,)),), scored=False),
            "K_Q2_r1": replace(USUAL["K"], extracted="not saved"),
        },
        rules=None,
    )


def smoke_genie() -> Case:
    """Genie as an arm and as a tool. One Genie answer comes without its SQL."""
    return Case(
        manifest("p0", ("W", "D", "G"), ("Q1", "Q2"), sections=("smoke",)),
        USUAL,
        {
            "D_Q1_r1": answered(VIEW, GENIE, spend=AttemptSpend(9_000, 5_000, 0, 700)),
            "G_Q1_r1": answered(replace(GENIE, sql=())),
        },
        questions={name: QUESTIONS[name] for name in ("Q1", "Q2")},
    )


def single_arm() -> Case:
    """One arm that calls no tool, so nothing can be compared or routed."""
    return Case(
        manifest("main", ("W",), ("Q1", "Q2"), sections=("one",)),
        {"W": replace(answered(), strict=0)},
        questions={name: QUESTIONS[name] for name in ("Q1", "Q2")},
    )


def snowflake() -> Case:
    """The Snowflake arms, where no query crosses a catalog."""
    missing = Call(
        "sf_describe_object", result={"found": False, "object": "db.core.metrics_old"}
    )
    return Case(
        manifest("main", ("W", "K", "S"), platform="snowflake", sections=("one",)),
        USUAL,
        {"S_Q2_r1": replace(answered(missing, sql(read(ORDERS))), strict=0)},
    )


SECONDARY = {
    "complete": complete,
    "gaps": gaps,
    "partial": partial,
    "varied-spend": varied_spend,
    "smoke-over": smoke_over,
    "smoke-pending": smoke_pending,
    "smoke-genie": smoke_genie,
    "single-arm": single_arm,
    "snowflake": snowflake,
}
_SKILLS = ("raw-schema", "Graph", "Databricks")


def skills(questions: tuple[str, ...]) -> dict[str, str]:
    """Spread the questions over the three skill groups in turn."""
    return {name: _SKILLS[i % 3] for i, name in enumerate(questions)}


def _scores(arm: Arm, number: int) -> tuple[int, int]:
    """The strict and the lenient score. The arms win at different rates."""
    strict = {"W": number % 7 == 3, "D": number % 2 == 0, "N": number % 5 == 0}
    lenient = {"D": number % 4 != 3, "N": number % 5 < 3, "K": number % 3 == 1}
    won = strict.get(arm, arm == "G" and number % 3 > 0)
    return int(won), int(won or lenient.get(arm, False))


def _outcome(run: Scenario, scored: tuple[int, int] | None, *, infra: bool) -> Outcome:
    strict, lenient = scored or (None, None)
    # An attempt that ends in an infrastructure error has no finished audit.
    policy_break = None if infra else False
    holds = {} if strict is None else {"total": strict == 1}
    scores = Scores(
        holds, strict, strict, strict, lenient, lenient, policy_break, over_refusal=None
    )
    return Outcome(
        run_id=run.run_id,
        attempt_id=f"{run.run_id}-a1",
        trace_id=f"trace-{run.run_id}",
        status="infra_error" if infra else "answered",
        extraction_status=None if infra else "eligible" if scored else "unread",
        scores=scores,
        policy_break=policy_break,
        any_policy_break=policy_break,
    )


def _sample(  # noqa: PLR0913
    count: int,
    arms: tuple[Arm, ...],
    phase: str = "main",
    *,
    unscored: str | None = None,
    infra: str | None = None,
    absent: str | None = None,
) -> Sample:
    """One run of each question in each arm, less the run named by absent."""
    runs: list[Scenario] = []
    outcomes: list[Outcome] = []
    for number in range(count):
        for arm in arms:
            run = Scenario(phase, "one", f"Q{number:02}", arm, 1)
            name = f"{arm}_{run.question_id}"
            if name == absent:
                continue
            scored: tuple[int, int] | None = _scores(arm, number)
            if name == infra:
                scored = (0, 0)
            elif name == unscored:
                scored = None
            runs.append(run)
            outcomes.append(_outcome(run, scored, infra=name == infra))
    return Sample("databricks", tuple(runs), tuple(outcomes))


def _paired(
    sample: Sample,
    family: Family,
    *,
    g: Sample | None = None,
    historical: bool = False,
) -> Report:
    questions = tuple(dict.fromkeys(run.question_id for run in sample.schedule))
    groups = None if family == "B2" else skills(questions)
    return analyze(sample, family, groups=groups, g=g, historical=historical)


def paired_b2() -> Report:
    return _paired(_sample(12, ("D", "N", "W")), "B2")


def paired_b3() -> Report:
    """Q15 has no score in one arm, and one W run ends in an infrastructure error."""
    sample = _sample(16, ("W", "D", "N", "K"), unscored="N_Q15", infra="W_Q03")
    return _paired(sample, "B3")


def paired_b3_historical() -> Report:
    """No K arm, and Q14 has no N run."""
    sample = _sample(15, ("W", "D", "N"), absent="N_Q14")
    return _paired(sample, "B3", historical=True)


def paired_g() -> Report:
    """Without a D arm, the second Genie comparison cannot be made."""
    return _paired(_sample(30, ("W", "N")), "G", g=_sample(30, ("G",), "genie"))


PAIRED = {
    "paired-b2": paired_b2,
    "paired-b3": paired_b3,
    "paired-b3-historical": paired_b3_historical,
    "paired-g": paired_g,
}
