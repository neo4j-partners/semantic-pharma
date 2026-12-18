"""pharma-score: extract, audit, score and report a batch.

pharma-score extract --results-dir <d> --schemas <s> --manifest <m> --max-calls 74
    --plan <plan>
pharma-score extract ... --plan <plan> --sample <plan> --config-dir eval/config/sonnet
pharma-score check-sheet --results-dir <d> --schemas <s> --manifest <m>
pharma-score audit --results-dir <d> [--query-history-csv history.csv]
pharma-score scores --results-dir <d> --schemas <s> --manifest <m> [--query-history-csv]
pharma-score report --results-dir <d> --schemas <s> --manifest <m> --plan <plan>
pharma-score holdout-audit --results-dir <d>

extract calls the model once per run that needs it, until the run's section spends
its --plan cap; nothing else calls a model. The calls go on the route harness.yaml
llm.route names, the AI Gateway or the Anthropic API, as the runs' calls do.
<d> is a results folder such as eval/results/B1. <s> holds one ``<qid>.yaml`` question
file per question; the folder that holds <s> must match the holdout_sha256 of <m>.
report also reads the parity files, extract-sample.jsonl, ../c12/scores.csv, the raw
logs and each harness.yaml under eval/config. It exits 1 when a go rule fails, after it
writes the whole report.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import sys
from collections.abc import Iterator
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from pharma_eval.agent.cli_check import model_client
from pharma_eval.agent.config import HarnessConfig, load_harness_config
from pharma_eval.agent.cost import Usage, cost_usd
from pharma_eval.agent.llm import AnthropicMessagesClient, LLMError, LLMRequestError
from pharma_eval.agent.manifest import Manifest, holdout_sha256
from pharma_eval.agent.plan import cap_stop, load_plan
from pharma_eval.records import read_runs
from pharma_eval.scoring import auditor as audit
from pharma_eval.scoring import (
    context,
    report,
    scores,
    scoring_files,
    session_audit,
)
from pharma_eval.scoring.audit_history import (
    HistoryStatement,
    QueryHistorySource,
    SnowflakeQueryHistory,
    StaticQueryHistory,
)
from pharma_eval.scoring.extract import ExtractionError, Extractor, Scrubber
from pharma_eval.scoring.holdout_audit import AuditInputs, holdout_audit
from pharma_eval.scoring.lenient import load_aliases
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import load_auditor_principal, load_principals
from pharma_eval.warehouse.sql import snowflake_backend
from pharma_semantic.shared import cli_common as common
from pharma_settings import EnvFileError
from pharma_settings.roles import Role

SCRUB = Path("eval/grader/scrub.yaml")
NOT_EXPRESSIBLE = Path("semantic/shared/parity/not_expressible.yaml")
PARITY = Path("tests/pharma_semantic_databricks/knowledge_parity/item_parity.yaml")
DATA = Path("data")
EXIT_CAP = 4  # the cap stop code, as pharma_eval.bench.EXIT_CAP, which sits above here


def _messages_client(harness: HarnessConfig) -> AnthropicMessagesClient:
    return model_client(harness, max_tokens=harness.max_tokens)


def cmd_extract(args: argparse.Namespace) -> int:
    """One extraction per latest run that needs one, or per run --sample draws, with no
    row in its file or a row with a failed fact. Over --max-calls, it stops before any
    call. A run whose calls all fail gets no row. A redone run's new row adds its calls
    and usage to the old row's."""
    records = scoring_files.runs(d := args.results_dir)
    question_schemas = scoring_files.schemas(args.schemas, records)
    todo = [r for r in records if scores.needs_extract(r)]
    if sample := args.sample:
        todo = scores.sample_runs(load_plan(sample), todo)
    name = scores.SAMPLE_FILE if sample else "extract.jsonl"
    done = scores.read_jsonl(out_path := d / name)
    todo = [r for r in todo if not (row := done.get(r.run_id)) or row["failed"]]
    if len(todo) > (cap := args.max_calls):
        raise ConfigError(f"{len(todo)} runs to extract, more than --max-calls {cap}")
    phases = {p.name: p for p in load_plan(args.plan).phases}
    if lost := sorted({r.batch for r in todo} - phases.keys()):
        raise ConfigError(f"plan {args.plan} has no phase {lost}")
    harness = load_harness_config(args.config_dir / "harness.yaml")
    files = [scores.read_extracts(d / n) for n in ("extract.jsonl", scores.SAMPLE_FILE)]
    used = [(r, e[r.run_id].usage) for e in files for r in records if r.run_id in e]
    ran = read_runs(d / "runs.jsonl")
    stops: list[str] = []
    llm, scrubber, failed = _messages_client(harness), Scrubber.load(SCRUB), 0
    with out_path.open("a", encoding="utf-8") as handle:
        for record in todo:
            priced = [replace(r, cost_usd=cost_usd(u, harness.prices)) for r, u in used]
            section = [r for r in [*ran, *priced] if r.batch == record.batch]
            phase = phases[record.batch]
            if line := cap_stop(
                phase, section, record.replicate, harness.billed_multiplier
            ):
                stops.append(line)
                continue
            scrub = scrubber.for_resources(scoring_files._run_resources(d, record))
            schema = question_schemas[record.question_id][0]
            try:
                extraction = Extractor(llm, scrub).extract(record.final_answer, schema)
            except ExtractionError as exc:
                failed += 1
                print(f"{record.run_id}: {exc}", file=sys.stderr)
                continue
            row = asdict(extraction) | {"run_id": record.run_id}
            row["model"] = llm.model
            if (old := done.get(record.run_id)) is not None:
                usage = Usage(**old["usage"])
                usage.add(extraction.usage)
                row["calls"] = old["calls"] + extraction.calls
                row["usage"] = asdict(usage)
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")
            handle.flush()
            used.append((record, extraction.usage))
    extracted = len(todo) - failed - len(stops)
    print(f"extracted {extracted} runs, {failed} failed, into {out_path}")
    sys.stderr.write("".join(f"{line}\n" for line in dict.fromkeys(stops)))
    return EXIT_CAP if stops else common.EXIT_INFRA if failed else common.EXIT_OK


def cmd_check_sheet(args: argparse.Namespace) -> int:
    """The blind reader's sheet: per sampled run, its item, its answer scrubbed as the
    extractor saw it, and each fact's name, prompt and sampled value, sorted by item."""
    if not (path := (d := args.results_dir) / scores.SAMPLE_FILE).exists():
        raise ConfigError(f"{path} is missing")
    sample = scores.read_extracts(path)
    records = [r for r in scoring_files.runs(d) if r.run_id in sample]
    if lost := sorted(sample.keys() - {r.run_id for r in records}):
        raise ConfigError(f"runs {lost} in {path} have no record")
    question_schemas = scoring_files.schemas(args.schemas, records)
    scrubber, rows = Scrubber.load(SCRUB), list[dict[str, object]]()
    for r in records:
        scrub = scrubber.for_resources(scoring_files._run_resources(d, r)).scrub
        got, facts = sample[r.run_id].values, question_schemas[r.question_id][0]
        row: dict[str, object] = {
            "item": scores.check_item(r.run_id),
            "answer": scrub(r.final_answer),
        }
        row["facts"] = [
            {"name": f.name, "prompt": f.prompt, "value": got.get(f.name)}
            for f in facts.answer_schema
        ]
        rows.append(row)
    rows.sort(key=lambda row: str(row["item"]))
    count = scores.write_jsonl(out := d / scores.CHECK_SHEET, rows)
    print(f"wrote {count} rows to {out}")
    return common.EXIT_OK


def _check_schemas(manifest: Path, folder: Path) -> None:
    """Stops unless the holdout folder hashes to the manifest's holdout_sha256."""
    try:
        want = Manifest.model_validate_json(manifest.read_bytes()).holdout_sha256
    except (OSError, ValidationError) as exc:
        raise ConfigError(f"cannot read manifest {manifest}: {exc}") from exc
    if (got := holdout_sha256(folder)) != want:
        raise ConfigError(f"{folder} hashes to {got}, not {want} as in {manifest}")


def _history_csv(path: Path) -> StaticQueryHistory:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = [
            HistoryStatement(
                row["statement_text"],
                row["executed_by"],
                row["start_time"],
                row["execution_status"],
            )
            for row in csv.DictReader(handle)
        ]
    return StaticQueryHistory(rows)


@contextlib.contextmanager
def _snowflake_history(
    config: Path,
) -> Iterator[tuple[SnowflakeQueryHistory, dict[Role, str]]]:
    """The Snowflake history reader and each role's Snowflake role name. The
    reader signs in as the auditor and reads the one service user the four roles
    sign in as. Roles that sign in as different users are refused."""
    principals = load_principals(config / "principals.yaml")
    if lost := sorted(r for r, p in principals.items() if p.snowflake is None):
        raise ConfigError(f"roles {lost} have no snowflake block in principals.yaml")
    creds = {r: p.snowflake for r, p in principals.items() if p.snowflake}
    users = {r: c.sign_in().user for r, c in creds.items()}
    if len(set(users.values())) > 1:
        keys = ", ".join(sorted(c.user_key for c in creds.values()))
        raise ConfigError(
            f"the roles sign in as different Snowflake users ({keys}); the audit "
            "reads the history of one shared service user"
        )
    auditor = load_auditor_principal(config / "principals.yaml")
    harness = load_harness_config(config / "harness.yaml")
    backend = snowflake_backend(harness.snowflake_endpoint())
    with contextlib.closing(backend):
        [user] = set(users.values())
        reader = SnowflakeQueryHistory(backend, auditor, user)
        yield reader, {r: c.role for r, c in creds.items()}


def cmd_audit(args: argparse.Namespace) -> int:
    """Audit every run. A Snowflake results folder reads its query history from
    Snowflake as the auditor. --query-history-csv is a Databricks export."""
    auditor, d, h = audit.Auditor(), args.results_dir, args.query_history_csv
    records = scoring_files.runs(d)
    warehouses = [{"warehouse_source": r.warehouse_source} for r in records]
    snowflake = report.one_warehouse(warehouses) == "snowflake"
    if snowflake and h is not None:
        raise ConfigError("--query-history-csv holds Databricks history, not Snowflake")
    runs = [r for r in records if not r.infra_error]
    with contextlib.ExitStack() as stack:
        history: QueryHistorySource | None = None if h is None else _history_csv(h)
        roles: dict[Role, str] | None = None
        if snowflake:
            sf = _snowflake_history(common.DEFAULT_CONFIG)
            history, roles = stack.enter_context(sf)
        # Every attempt's statements ran, a superseded one's too, and a cached
        # connection outlives the attempt that turned the layer reader on.
        every: list[dict[str, Any]] = []
        if history is not None:
            paths = dict.fromkeys(
                r.transcript_path for r in read_runs(d / "runs.jsonl")
            )
            every = [audit.load_transcript(d / p) for p in paths]
        if history is not None and roles is not None:
            session_audit.check_sessions(every, history, roles)
        transcripts = [audit.load_transcript(d / r.transcript_path) for r in runs]
        results = audit.audit_batch(transcripts, every, auditor, history, roles)
    rows = [r.to_dict() for r in results]
    count = scores.write_jsonl(d / "audit.jsonl", rows)
    lost = list(dict.fromkeys(u for r in results for u in r.unattributed))
    print(
        f"audited {count} runs, {sum(r['violation_count'] for r in rows)} violations, "
        f"{len(lost)} unattributed history rows"
    )
    if ids := [u.statement_id for u in lost if u.statement_id]:
        print(f"unattributed statement ids: {', '.join(ids)}")
    return common.EXIT_OK


def cmd_scores(args: argparse.Namespace) -> int:
    """Every latest run's scores, with no model call. A run with no question file, or
    with no extract.jsonl row when it needs one, or a missing audit.jsonl stops it
    before it writes."""
    records = scoring_files.runs(d := args.results_dir)
    schemas = scoring_files.schemas(args.schemas, records)
    extracts = scores.read_extracts(d / "extract.jsonl")
    if not (audit_file := d / "audit.jsonl").exists():
        raise ConfigError(f"{audit_file} is missing")
    audits, h = scores.read_jsonl(audit_file), args.query_history_csv
    genie = scoring_files.genie_history(d, records, _history_csv(h)) if h else {}
    found, aliases = (schemas, extracts, audits), load_aliases(DATA)
    out = d / "scores.csv"
    rows = scores.write_scores(out, records, *found, genie=genie, aliases=aliases)
    print(f"wrote {len(rows)} rows to {out}")
    return common.EXIT_OK


def cmd_report(args: argparse.Namespace) -> int:
    """Writes the whole report, the go rules last, then one stderr line per failed
    rule. Any failed rule exits EXIT_FAILED."""
    rows = scores.read_scores((d := args.results_dir) / "scores.csv")
    report.one_warehouse(rows)
    tags = report.question_tags(args.schemas, {row["question"] for row in rows})
    title = args.title or f"Eval report: {d.name}"
    table24 = report.table_24(NOT_EXPRESSIBLE, PARITY)
    harness = load_harness_config(common.DEFAULT_CONFIG / "harness.yaml")
    go, failed = report.go_rules(load_plan(args.plan), d, harness)
    tail = [*report.table_15(d, rows, tags), *report.table_18(d, rows)]
    prices = context.price_tables(common.DEFAULT_CONFIG)
    tail += [*report.table_25(d, rows, prices)]
    tail += report.b3_families(d, rows, prices, tags)
    tail += [*go, ""]
    text = report.build_report(rows, tags, table24, title=title) + "\n".join(tail)
    (out := args.out or d / "report.md").write_text(text, encoding="utf-8")
    print(f"wrote {out}")
    sys.stderr.write("".join(f"{line}\n" for line in failed))
    return common.EXIT_FAILED if failed else common.EXIT_OK


def cmd_holdout_audit(args: argparse.Namespace) -> int:
    """Check the holdout runs of a batch. Writes nothing."""
    d, holdout, late = args.results_dir, args.holdout_key, args.before_report
    inputs = AuditInputs(d, tuple(args.questions), args.key, holdout, late)
    audited = holdout_audit(inputs, lambda _records: scoring_files.keys(args))
    print(audited.format())
    return common.EXIT_OK if audited.passed else common.EXIT_FAILED


def build_parser() -> argparse.ArgumentParser:  # noqa: PLR0915
    parser = argparse.ArgumentParser("pharma-score", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def batch(p: argparse.ArgumentParser, *, key: bool = True) -> None:
        p.add_argument("--results-dir", type=Path, required=True)
        many = f"question file, repeatable; default {common.DEFAULT_QUESTIONS}"
        p.add_argument("--questions", type=Path, action="append", help=many)
        if key:
            p.add_argument("--key", type=Path, default=common.DEFAULT_GOLDEN)
            p.add_argument("--holdout-key", type=Path, help="holdout answer key")

    def schema_folder(p: argparse.ArgumentParser) -> None:
        p.add_argument("--results-dir", type=Path, required=True)
        files = "folder with one <qid>.yaml question file per question"
        p.add_argument("--schemas", type=Path, required=True, help=files)
        sha = "run manifest; the folder holding --schemas must match its holdout_sha256"
        p.add_argument("--manifest", type=Path, required=True, help=sha)

    what = "blind extractor over the final answers; calls the model on the route "
    what += "harness.yaml llm.route names"
    p = sub.add_parser("extract", help=what)
    schema_folder(p)
    cap = "the most runs this run may extract. When more runs need it, it extracts "
    cap += "none and stops before the first call"
    p.add_argument("--max-calls", type=int, required=True, help=cap)
    p.add_argument("--config-dir", type=Path, default=common.DEFAULT_CONFIG)
    draw = f"plan file: extract {scores.SAMPLE} drawn runs per phase, section and arm "
    p.add_argument("--sample", type=Path, help=draw + f"into {scores.SAMPLE_FILE}")
    p.add_argument("--plan", type=Path, required=True, help="the plan the runs ran")
    p.set_defaults(func=cmd_extract)

    what = f"write {scores.CHECK_SHEET}, the sampled answers with no arm, for a blind "
    p = sub.add_parser("check-sheet", help=f"{what}reader to fill {scores.CHECK_FILE}")
    schema_folder(p)
    p.set_defaults(func=cmd_check_sheet)

    csv_help = "exported system.query.history with statement_text, executed_by, "
    csv_help += "start_time and execution_status columns"
    p = sub.add_parser("audit", help="governance audit over the run transcripts")
    batch(p, key=False)
    p.add_argument("--query-history-csv", type=Path, help=csv_help)
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("scores", help="merge everything into scores.csv")
    schema_folder(p)
    p.add_argument("--query-history-csv", type=Path, help=csv_help)
    p.set_defaults(func=cmd_scores)

    p = sub.add_parser("report", help="B2 report tables from scores.csv and the tags")
    schema_folder(p)
    p.add_argument("--plan", type=Path, required=True, help="the plan the runs ran")
    p.add_argument("--out", type=Path)
    p.add_argument("--title")
    p.set_defaults(func=cmd_report)

    what = "check that holdout content stays out of the eval agents' inputs (system "
    what += "prompt, question, tool names) and out of scores.csv and report.md"
    p = sub.add_parser("holdout-audit", help=what)
    batch(p)
    late = "allow a missing report.md; an existing one is still scanned"
    p.add_argument("--before-report", action="store_true", help=late)
    p.set_defaults(func=cmd_holdout_audit)
    return parser


def main(argv: list[str] | None = None) -> int:
    common.load_settings("pharma-score")
    args = build_parser().parse_args(argv)
    if getattr(args, "questions", None) is None and "questions" in vars(args):
        args.questions = [common.DEFAULT_QUESTIONS]
    try:
        if "manifest" in vars(args):
            _check_schemas(args.manifest, args.schemas.resolve().parent)
        return int(args.func(args))
    except (ConfigError, EnvFileError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return common.EXIT_CONFIG
    except LLMRequestError as exc:
        print(f"model request refused: {exc}", file=sys.stderr)
        return common.EXIT_CONFIG
    except LLMError as exc:
        # The llm.route service or network failed after the retries; rerun to resume.
        print(f"model call failed with an infra error: {exc}", file=sys.stderr)
        return common.EXIT_INFRA


if __name__ == "__main__":
    sys.exit(main())
