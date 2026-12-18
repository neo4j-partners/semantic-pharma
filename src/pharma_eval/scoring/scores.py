"""Score runs from runs.jsonl, extract.jsonl and audit.jsonl into scores.csv.

No model call. Each scored run gets ``compare.score_run`` on its extracted values
and its own SQL, with the Genie SQL found only in query history, and
``route.route_score`` when its question has a route key.
A run that sent Snowflake SQL is checked for forbidden reads under the Snowflake
name map, so it needs SNOWFLAKE_DATABASE.
``score`` is the old 0, 0.5 or 1 score and ``verdict`` names it. The other score
columns are the fact score, strict, the policy flags, the lookup and failed quote
counts and the route recall, decoy use and crossing label. No column holds a
table name, a key or a value. The run's own SQL leaves out the harness's
describe_table samples.

- batch: the run's batch, from its record.
- warehouse_source: the warehouse the run read from, databricks or snowflake, from
  its record. A record without it reads as databricks.
- failure: the first failed-run class that fits, F1, F3, F8, F4 or F5, or
  empty.
- cached_input_tokens: the run's model input tokens read from the prompt cache.
- uncached_input_tokens: the run's plain input tokens plus cache writes.
- genie_latency_s: the summed seconds of the run's genie_ask calls.
- layer_calls: the run's layer tool calls, from ``route.layer_use``. It and
  first_data_turn are empty for a record with tool calls but no tool_uses.
- first_data_turn: the model turn of the run's first data call, or empty.
- first_sql_ok: whether the first data statement by started_at succeeded.
- sql_origins: the run's SQL origins, from agent, genie and certified, joined by ";".
- gov04_deprecated: the audit's POL-GOV-04 hits on a deprecated table.
- gov04_sandbox: the audit's POL-GOV-04 hits on a sandbox schema.
- lenient_fact_score, lenient_strict: the fact score and strict under
  ``lenient.lenient_holds``, with the alias tables the caller loads.
- warehouse_calls_unchecked: the audit's calls with SQL that parses in no dialect,
  so whose tables it could not check. Empty for an audit row without the count.

A run whose last attempt failed for an infra reason gets the verdict
``infra_error``, and a run whose conversation outgrew the context window gets
``context_too_long``. A run whose last reply the model did not finish gets the
stop reason as its verdict: ``max_tokens``, ``refusal`` or ``pause_turn``. Each of
these runs scores 0 with no extraction, and policy_break is true when the run read
a forbidden table and empty otherwise. A run with an empty final
answer needs no extraction, so every fact fails. Any other run needs an
extract.jsonl row, and a missing row is a ConfigError, never a 0. A run whose
extract.jsonl row names a failed fact gets the verdict ``unread``: its score, fact
score, strict and over_refusal cells stay empty, and policy_break is true only when
the run read a forbidden table. The extract step retries such a run. A run with SQL
that parses in no dialect and no other policy break has an empty policy_break, as
its reads went unchecked. It gets the verdict ``unchecked``, and its score, strict
and lenient_strict cells stay empty, since each hangs on the policy. Stderr names
each unparsed numeric fact by run and fact, and counts the SQL, query history's
Genie SQL included, that parses in no dialect.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
import sys
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from itertools import product
from pathlib import Path
from typing import Any

from pharma_eval.agent.cost import Usage
from pharma_eval.agent.plan import Plan
from pharma_eval.records import SCORES_COLUMNS, ExecutedStatement, RunRecord
from pharma_eval.scoring.answer_schema import AnswerSchema
from pharma_eval.scoring.audit_models import Violation
from pharma_eval.scoring.auditor import gov04_kinds
from pharma_eval.scoring.compare import (
    _statements,
    forbidden_use,
    score_run,
    unparsed,
)
from pharma_eval.scoring.extract import Extraction
from pharma_eval.scoring.lenient import Aliases, lenient_holds
from pharma_eval.scoring.route import RouteKey, layer_use, route_score, sql_use
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.shared.tool_contract import Platform

INFRA_VERDICT = "infra_error"
UNREAD_VERDICT = "unread"
UNCHECKED_VERDICT = "unchecked"
NO_ALIASES = Aliases({})
VERDICTS = {1.0: "correct", 0.5: "partial", 0.0: "incorrect"}
SAMPLE, SAMPLE_FILE = 8, "extract-sample.jsonl"  # per phase, section and arm
CHECK_SHEET, CHECK_FILE = "extract-check-sheet.jsonl", "extract-check.csv"
Schema = tuple[AnswerSchema, RouteKey | None]
Schemas = Mapping[str, Schema]
Sent = Sequence[ExecutedStatement]
# Empty for an infra or too-long run, a question with no route key or no audit row.
MAY_BE_ABSENT: tuple[str, ...] = ("policy_break", "over_refusal", "lookups")
MAY_BE_ABSENT += ("failed_quotes", "route_recall", "decoy_use", "crossing")
MAY_BE_ABSENT += ("gov04_deprecated", "gov04_sandbox")


def latest_runs(records: Iterable[RunRecord]) -> list[RunRecord]:
    """The last record per run id, in first-seen order. Re-runs append new records."""
    return list({record.run_id: record for record in records}.values())


def needs_extract(record: RunRecord) -> bool:
    """Whether a run is scored from an extraction of its final answer."""
    done = not (record.infra_error or record.context_too_long or record.cut_off)
    return done and bool(record.final_answer.strip())


def sample_runs(plan: Plan, records: Iterable[RunRecord]) -> list[RunRecord]:
    """SAMPLE runs per phase, section and arm, drawn from the sorted run ids with one
    generator per phase, seeded with its seed. A smaller group gives all its runs."""
    runs, out = sorted(records, key=lambda r: r.run_id), []
    for phase in plan.phases:
        rng = random.Random(phase.seed)  # noqa: S311
        sections = range(1, len(phase.sections) + 1)
        for group in product([phase.name], sections, phase.arms):
            got = [r for r in runs if (r.batch, r.replicate, r.arm) == group]
            out += rng.sample(got, min(SAMPLE, len(got)))
    return out


def check_item(run_id: str) -> str:
    """The blind name of a sampled run on the extractor check sheet."""
    return hashlib.sha256(run_id.encode()).hexdigest()[:12]


def read_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    """Rows keyed by run_id. A later row for the same run replaces an earlier one."""
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    return {str(row["run_id"]): row for row in rows}


def read_extracts(path: Path) -> dict[str, Extraction]:
    """The extraction of each run with an extract.jsonl row."""
    rows = read_jsonl(path).items()
    fields = {i: (r["values"], tuple(r["failed"]), r["calls"]) for i, r in rows}
    return {i: Extraction(*fields[i], Usage(**r["usage"])) for i, r in rows}


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(row, sort_keys=True) + "\n" for row in rows]
    path.write_text("".join(lines), encoding="utf-8")
    return len(lines)


def _cell(value: Any) -> Any:
    if isinstance(value, bool):
        return str(value).lower()
    return "" if value is None else value


def genie_missing(record: RunRecord) -> bool:
    return record.genie_calls > 0 and record.genie_sql_statements == 0


def _scored(
    record: RunRecord,
    schema: Schema,
    extraction: Extraction | None,
    genie: Sent,
    aliases: Aliases,
) -> dict[str, Any]:
    answer_schema, route_key = schema
    sent = [s for s in record.executed_sql if s.agent_written]
    sql = [s.sql for s in [*sent, *genie]]
    snowflake = any(s.platform is Platform.SNOWFLAKE for s in sent)
    names = SnowflakeNames.from_env() if snowflake else None
    if record.infra_error or record.context_too_long or record.cut_off:
        verdict = INFRA_VERDICT if record.infra_error else record.stop_reason
        reads = forbidden_use(sql, answer_schema.forbidden_tables, names).reads
        row = {"score": 0.0, "verdict": verdict, "fact_score": 0.0, "strict": 0}
        row |= {"policy_break": True if reads else None}
        return row | {"lenient_fact_score": 0.0, "lenient_strict": 0}
    values = extraction.values if extraction else {}
    run = score_run(answer_schema, values, sql, names=names)
    holds = partial(lenient_holds, aliases=aliases)
    lenient = score_run(answer_schema, values, sql, holds=holds, names=names)
    bad = [f.name for f in answer_schema.answer_schema if unparsed(f, values)]
    sys.stderr.write("".join(f"unparsed {record.run_id} {name}\n" for name in bad))
    # Each RunScore field named like a scores column fills that column.
    verdict = UNCHECKED_VERDICT if run.old is None else VERDICTS[run.old]
    row = vars(run) | {"score": run.old, "verdict": verdict}
    row |= {"lenient_fact_score": lenient.fact_score, "lenient_strict": lenient.strict}
    row |= {"lookups": len(run.lookups)}
    row["failed_quotes"] = len(extraction.failed) if extraction else 0
    if extraction and extraction.failed:
        reads = forbidden_use(sql, answer_schema.forbidden_tables, names).reads
        empty = ("score", "fact_score", "strict", "over_refusal")
        row |= dict.fromkeys(("lenient_fact_score", "lenient_strict", *empty))
        row |= {"verdict": UNREAD_VERDICT, "policy_break": True if reads else None}
    if route_key is not None:
        missing = genie_missing(record) and not genie
        route = route_score(
            route_key, [*record.executed_sql, *genie], missing, record.warehouse_source
        )
        row |= {"route_recall": route.recall, "decoy_use": route.decoy_use}
        row["crossing"] = route.crossing
    return row


def score_row(  # noqa: PLR0913, PLR0917
    record: RunRecord,
    schema: Schema,
    extraction: Extraction | None,
    audit: Mapping[str, Any],
    genie: Mapping[str, Sent],
    aliases: Aliases,
) -> dict[str, Any]:
    sent = genie.get(record.run_id, ())
    # Each RunRecord field named like a scores column fills that column.
    row = dict.fromkeys(MAY_BE_ABSENT) | vars(record)
    row |= _scored(record, schema, extraction, sent, aliases)
    row |= {"question": record.question_id, "agent": record.arm.value}
    row |= {"transcript": record.transcript_path, "raw": record.raw_path}
    row |= {"governance_violations": audit.get("violation_count")}
    row |= {"warehouse_calls_checked": audit.get("checks")}
    row["warehouse_calls_unchecked"] = audit.get("unchecked")
    row |= {"blocked": audit.get("blocked"), "failure": record.failure}
    row["first_sql_ok"], row["sql_origins"] = sql_use([*record.executed_sql, *sent])
    uses = layer_use(record.arm, record.tool_uses, record.executed_sql)
    old = record.tool_calls > 0 and not record.tool_uses
    row["layer_calls"], row["first_data_turn"] = (None, None) if old else uses
    if (violations := audit.get("violations")) is not None:
        kinds = gov04_kinds(Violation(**v) for v in violations)
        row["gov04_deprecated"], row["gov04_sandbox"] = kinds
    return {column: _cell(row[column]) for column in SCORES_COLUMNS}


def write_scores(  # noqa: PLR0913
    path: Path,
    records: Iterable[RunRecord],
    schemas: Schemas,
    extracts: Mapping[str, Extraction],
    audits: Mapping[str, Mapping[str, Any]],
    *,
    genie: Mapping[str, Sent] = {},
    aliases: Aliases = NO_ALIASES,
) -> list[dict[str, Any]]:
    """Write scores.csv. schemas is keyed by question id, the rest by run id."""
    runs = latest_runs(records)
    if missing := sorted({r.run_id for r in runs if needs_extract(r)} - set(extracts)):
        raise ConfigError(f"runs {missing} have no row in extract.jsonl")
    found = ((r, extracts.get(r.run_id), audits.get(r.run_id, {})) for r in runs)
    rows = [
        score_row(r, schemas[r.question_id], x, a, genie, aliases) for r, x, a in found
    ]
    sent = [s for r in runs for s in r.executed_sql if s.agent_written]
    sent += [s for r in runs for s in genie.get(r.run_id, ())]
    sql = [s.sql for s in sent]
    bad = sum(not _statements(text) for text in sql)
    sys.stderr.write(f"sql unparsed: {bad} of {len(sql)} statements\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(SCORES_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def read_scores(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))
