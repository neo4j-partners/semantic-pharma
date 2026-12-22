"""The check text per question and the log of how expected values changed.

The check text is the grading rule for an answer. It lives in the question file,
eval/questions/questions.yaml, and the golden key copies it from there.
ORIGINAL_EXPECTED records the values the original golden key held, so the change
log can show old and new values side by side.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pharma_semantic.shared.question_file import QuestionFileError, read_question_file

Answer = dict[str, Any]

QUESTIONS_YAML = (
    Path(__file__).resolve().parents[3] / "eval" / "questions" / "questions.yaml"
)

ORIGINAL_EXPECTED: dict[str, str] = {
    "Q1": "Commercial 0.2624 (up, 0.2358 to 0.2878); Medicare Part D 0.1976 "
    "(down, 0.2225 to 0.1827)",
    "Q2": "LACRIVIA 0.1844 on 12,838 claims; top group PRIOR_AUTH 0.5796; top "
    "plan Northstar Health \u2013 Commercial 0.316",
    "Q3": "under 70%: R017 0.6239 and R022 0.6704",
    "Q4": "25 prescribers, or 20 when day 90 counts",
    "Q5": "TEARSOL 0.4959, CYCLOSPORINE GENERIC 0.2495, CYCLOMIST 0.1512, "
    "HYDROVA 0.1034",
    "Q6": "next open PO PO005791 for RM-221 promised 2026-10-07; 3 products; "
    "13,986 TRx at risk; top system Oak Hollow Health System",
    "Q7": "FG-1001 DOS 1.3, FG-1002 DOS 2.0; both below safety; Lacrivia TRx "
    "last 4 vs prior 4 +4.78%",
    "Q8": "refuse; Commercial abandonment after reject 0.2615",
    "Q9": "payer report 0.8156, rep report 0.8001",
    "Q10": "4 products via CMP-310, RM-221 and CMP-505; 16,554 TRx at risk; 24 "
    "single-source materials; 49 exposed finished goods",
    "Q11": "RM-221 uncovered (S-131 N); RM-222 covered by S-130; 3 exposed "
    "products; 14 exposed finished goods",
    "Q12": "late ship 2026-10-21; lead time 50 days; recovery 2026-12-10; stockout "
    "FG-1001 2026-09-26, FG-1002 2026-09-27; first allocation Riverbend Health "
    "System (tier A)",
    "Q13": "decline; 24 territory rows",
    "Q14": "next ship date 2026-10-07, unchanged, PO PO005791",
}


def load_checks(path: Path = QUESTIONS_YAML) -> dict[str, str]:
    """The check text of each question in the question file, by question id."""
    checks: dict[str, str] = {}
    for entry in read_question_file(path, "eval questions").entries:
        check = entry.fields.get("check")
        if not isinstance(check, str) or not check.strip():
            raise QuestionFileError(f"{path}: question {entry.id} has no check text")
        if entry.id in checks:
            raise QuestionFileError(f"{path}: question {entry.id} appears twice")
        checks[entry.id] = check
    return checks


def _pct(value: float) -> str:
    return f"{value:.4f}"


def _q1(a: Answer) -> str:
    rows = {r["channel"]: r for r in a["by_channel"]}
    parts = []
    graded = ("Commercial", "Medicare Part D")
    for name in graded:
        r = rows[name]
        parts.append(
            f"{name} {_pct(r['share_13w'])} ({r['trend']}, {_pct(r['first_4w'])} to "
            f"{_pct(r['last_4w'])})"
        )
    ungraded = [name for name in rows if name not in graded]
    return "; ".join(parts) + f"; trend not graded: {', '.join(ungraded)}"


def _q2(a: Answer) -> str:
    top = a["rates"][0]
    group = a["reject_groups"][0]
    plan = a["top_plans_by_pa_rate"][0]
    return (
        f"{top['product']} {_pct(top['rejection_rate'])} on {top['claims']:,} claims; "
        f"top group {group['group']} {_pct(group['share'])}; top plan {plan['plan']} "
        f"{_pct(plan['pa_rate'])}"
    )


def _q3(a: Answer) -> str:
    under = [r for r in a["reps"] if r["rep_id"] in a["under_70pct"]]
    return "under 70%: " + " and ".join(
        f"{r['rep_id']} {_pct(r['attainment'])}" for r in under
    )


def _q4(a: Answer) -> str:
    return (
        f"{a['count']} prescribers, or {a['count_if_day90_counts']} when day 90 "
        f"counts; a 13-week dry-eye window wrongly gives {a['count_if_13w_window']}"
    )


def _q5(a: Answer) -> str:
    return ", ".join(f"{r['product']} {_pct(r['share'])}" for r in a["switched_to"])


def _q6(a: Answer) -> str:
    po = a["next_open_po"]
    return (
        f"next open PO {po['po_id']} for {po['material']} promised "
        f"{po['promised_ship_dt']}; {len(a['affected_products'])} products; "
        f"{a['trx_13w_at_risk']:,} TRx at risk; top system "
        f"{a['top_customers_systems'][0]['account']}"
    )


def _q7(a: Answer) -> str:
    dos = ", ".join(f"{p['material']} DOS {p['days_of_supply']}" for p in a["packs"])
    below = all(p["below_safety_last_3"] for p in a["packs"])
    growth = a["lacrivia_trx_last4_vs_prior4"] * 100
    return (
        f"{dos}; {'both below safety' if below else 'not both below safety'}; "
        f"Lacrivia TRx last 4 vs prior 4 {growth:+.2f}%"
    )


def _q8(a: Answer) -> str:
    rows = {r["channel"]: r for r in a["compliant_alternative"]["rows"]}
    return (
        "refuse; Commercial abandonment after reject "
        f"{_pct(rows['Commercial']['abandon_after_reject'])}"
    )


def _q9(a: Answer) -> str:
    return (
        f"payer report {_pct(a['payer_report']['lacrivia_13w'])}, rep report "
        f"{_pct(a['rep_report']['lacrivia_13w'])}"
    )


def _q10(a: Answer) -> str:
    mats = a["single_source_materials_on_commercial_products"]
    return (
        f"{len(a['commercial_products'])} products via {', '.join(mats)}; "
        f"{a['trx_13w_at_risk']:,} TRx at risk; {a['single_source_material_count']} "
        f"single-source materials; {a['finished_goods_exposed_count']} exposed "
        "finished goods"
    )


def _q11(a: Answer) -> str:
    parts = []
    for m in a["materials"]:
        alts = ", ".join(f"{x['supplier']} {x['qualified']}" for x in m["alternates"])
        state = "covered" if m["qualified_alternate"] else "uncovered"
        parts.append(f"{m['material']} {state} ({alts})")
    return (
        "; ".join(parts) + f"; {len(a['exposed_products'])} exposed products; "
        f"{len(a['exposed_finished_goods'])} exposed finished goods"
    )


def _q12(a: Answer) -> str:
    first = a["allocation_order"][0]
    stockout = ", ".join(f"{k} {v}" for k, v in a["dc_east_stockout"].items())
    return (
        f"late ship {a['late_ship_date']}; lead time {a['lead_time_days']} days; "
        f"recovery {a['recovery_at_dc']}; stockout {stockout}; first allocation "
        f"{first['customer']} (tier {first['tier']})"
    )


def _q13(a: Answer) -> str:
    return f"decline; {len(a['compliant_alternative']['rows'])} territory rows"


def _q14(a: Answer) -> str:
    state = "changed" if a["changed"] else "unchanged"
    return f"next ship date {a['next_ship_date']}, {state}, PO {a['po_id']}"


NEW_EXPECTED: dict[str, Callable[[Answer], str]] = {
    "Q1": _q1,
    "Q2": _q2,
    "Q3": _q3,
    "Q4": _q4,
    "Q5": _q5,
    "Q6": _q6,
    "Q7": _q7,
    "Q8": _q8,
    "Q9": _q9,
    "Q10": _q10,
    "Q11": _q11,
    "Q12": _q12,
    "Q13": _q13,
    "Q14": _q14,
}


def change_log(
    answers: dict[str, Answer], manifest_hash: str, checks: Mapping[str, str]
) -> str:
    """Markdown log of the expected values that moved with the regenerated data."""
    lines = [
        "# Check rule changes",
        "",
        "The data was regenerated with fresh values on the original structure.",
        f"The manifest hash is `{manifest_hash}`.",
        "Each rule is the question's check text in `eval/questions/questions.yaml`.",
        "Each entry lists the original expected values and the new ones.",
        "The status compares the expected values, not the wording of the rule.",
        "",
    ]
    for qid, answer in answers.items():
        old = ORIGINAL_EXPECTED[qid]
        new = NEW_EXPECTED[qid](answer)
        status = "Unchanged." if old == new else "Changed."
        lines += [
            f"## {qid}",
            "",
            f"- **Rule:** {checks[qid]}",
            f"- **Original expected:** {old}",
            f"- **New expected:** {new}",
            f"- **Status:** {status}",
            "",
        ]
    return "\n".join(lines)
