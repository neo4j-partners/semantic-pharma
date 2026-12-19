"""The live Q1 comparison leg, "W with schema supplied", on one warehouse.

One attempt answers Q1 from the four slice tables only. The first model request
holds their schema. The model may submit one SQL statement through run_sql and
then answers. Scoring is manual. Each attempt writes a private record and a
trace into one local MLflow store that both warehouse legs share.

The store is a private directory (mode 0700) holding tracking.db,
checkpoints.db and records/. Open it with
``mlflow ui --backend-store-uri sqlite:///<store>/tracking.db --port 5050``
and pick the ``q1-live-comparison`` experiment.

Run each live attempt from the repository root under an outer timeout, with
no input::

    timeout 900 uv run pharma-candidate --live <databricks|snowflake> \\
        --live-config runs-local/q1-live/live.json \\
        --output-dir runs-local/q1-live/store < /dev/null

The config follows ``eval/config/q1-live.example.json`` and holds IDs and
paths only. Keep the real config and the Gateway route file it names under
the git-ignored ``runs-local/``. Both legs use the same config and store.
Credentials come from the named Databricks CLI profile, whose host must be
the route's workspace, and from the env keys in the principals file. The
attempt ID is ``<comparison_id>-<platform>``, so a second run on one
warehouse is refused before any sign-in. So is a run from a tree with
tracked changes or untracked files that git does not ignore, a config
whose prices are null (unpriced work is skipped), and a Snowflake run_role
of PHARMA_DATA_READER; run_role has no default. The CLI prints the platform, status,
record path and trace ID. It exits 0 for an answered attempt, 1 for any
other status and 2 for a refusal.

The timed steps of one attempt must fit in 720 of the 900 seconds. They are
the two Gateway requests at the route file's ``timeout_s`` and, at the 60 s
statement timeout, the Databricks identity read and the task statement, or
the Snowflake role drop, role check and task statement. ``run_leg`` refuses a
route whose ``timeout_s`` breaks that limit: above 300 s on Databricks or
270 s on Snowflake. The other 180 seconds are for the OAuth token request,
the Snowflake sign-in and the MLflow writes, which have no timeout of their
own, so the outer timeout is their only bound. Exit code 124 means the
attempt failed. Under answer 37 the operator records the failure and any
charge, keeps the store and the evidence as they are, and does not retry or
start another attempt.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal, Protocol

import mlflow
from langchain.agents.middleware import ModelRequest
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel, ConfigDict

from pharma_eval.arms import ArmInputs
from pharma_eval.benchmark import create_attempt_store, run_attempt
from pharma_eval.gateway import GatewayCall, GatewayModelSettings, gateway_correlation
from pharma_eval.graph import build_agent
from pharma_eval.prompts import user_message
from pharma_eval.q1_slice import SliceManifest
from pharma_eval.snowflake_catalog import Catalog, snowflake_type
from pharma_eval.tool_context import AttemptContext, AttemptResult, AttemptStatus
from pharma_eval.tools.warehouse import TableCatalog, warehouse_tools
from pharma_eval.warehouse.demo import DATABRICKS_NOT_CHECKED, ReaderScopeRecord
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_semantic.shared.tool_contract import ROW_LIMIT, TIMEOUT_S, Platform
from pharma_settings.roles import Role

LABEL: Literal["W with schema supplied"] = "W with schema supplied"
PROMPT_REVISION = "q1-schema-v3"
CASE_ID = "Q1"
ROLE = Role.MARKET_ACCESS
PURPOSES = ("market_share_analysis",)
EXPERIMENT_NAME = "q1-live-comparison"
MANUAL_CHECK: Literal["manual Q1 check, x/8"] = "manual Q1 check, x/8"
OUTER_TIMEOUT_S = 900
"""The operator's outer ``timeout`` for one attempt."""
UNTIMED_RESERVE_S = 180
"""Room left for the steps with no timeout of their own."""
_TIMED_STATEMENTS = {Platform.DATABRICKS: 2, Platform.SNOWFLAKE: 3}
"""Steps per attempt bounded by the statement timeout on each platform."""
CORRELATION_DIGEST = hashlib.sha256(
    json.dumps(
        {"middleware": "gateway_correlation", "revision": "q1-live-v1"}, sort_keys=True
    ).encode()
).hexdigest()

_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PLATFORMS = {
    Platform.DATABRICKS: ("Databricks", "Databricks SQL"),
    Platform.SNOWFLAKE: ("Snowflake", "Snowflake SQL"),
}
_TEMPLATE = """\
You answer a commercial analytics question for a pharmaceutical company. The \
data is in a {platform} warehouse. Its latest week ends {latest_week}.

You have one tool, run_sql. Call it exactly once, with one read-only \
{dialect} statement, then answer from its result in plain text. You cannot call \
it again, and there is no other tool. A result holds at most {row_limit} rows, \
and a statement stops after {timeout_s} seconds.

Only these four tables exist for this question. Use the fully qualified names \
exactly as written.

{tables}

Join keys:
- prod_ndc11 joins {rxt_wkly}, {mkt_def_driver} and {product}.
- chnl_cd joins {rxt_wkly} and {chnl}.
- Market membership: {mkt_def_driver} places a product (prod_ndc11) in a \
market (mkt_def) for the period from eff_from to eff_to.

Definitions:
- trx_qty is total prescriptions (TRx). nrx_qty is new prescriptions (NRx).
- wk_end_dt is the date a week ends. "The last N weeks" means the N most recent \
weeks in the data.
- A product's market share is its prescriptions divided by the prescriptions of \
all products in its market over the same weeks, as a fraction between 0 and 1.

State the numbers your answer rests on."""


class DemoBackend(Protocol):
    """One warehouse session that allows a single task submission per attempt."""

    @property
    def platform(self) -> Platform: ...

    def open(self, principal: Principal, timeout_s: int) -> None: ...

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult: ...

    def close(self) -> None: ...


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CodeRecord(_Record):
    commit: str
    clean: bool
    lock_sha256: str


class ModelRecord(_Record):
    base_url: str
    model: str
    max_output_tokens: int
    timeout_s: float
    reasoning_effort: str | None
    forced_tool_choice: bool
    native_structured_output: bool
    digest: str
    served_revision: str


class Limits(_Record):
    answer_requests: Literal[2] = 2
    task_sql: Literal[1] = 1
    extraction_requests: Literal[0] = 0
    sample_rows: Literal[0] = 0
    row_limit: int = ROW_LIMIT
    sql_timeout_s: int = TIMEOUT_S


class StatementRecord(_Record):
    sql: str | None
    status: str
    statement_id: str | None
    rows_returned: int | None
    error: str | None


class LiveRecord(_Record):
    """One attempt on one warehouse. Holds no result rows."""

    label: Literal["W with schema supplied"]
    comparison_id: str
    comparison_digest: str
    case_id: str
    role: str
    platform: str
    database: str
    run_id: str
    attempt_id: str
    code: CodeRecord
    data_revision: str
    as_of: str
    latest_week: str
    prompt_revision: str
    prompt_sha256: str
    tools: tuple[str, ...]
    tools_digest: str
    model: ModelRecord
    limits: Limits
    scoring: Literal["manual"]
    extraction_requests: Literal[0]
    """The leg has no extractor: manually scored, zero extraction calls."""
    manual_check: Literal["manual Q1 check, x/8"]
    status: AttemptStatus
    error: str | None
    answer: str | None
    started_at: datetime
    elapsed_s: float
    model_requests: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_model_usd: float | None
    statements: tuple[StatementRecord, ...]
    trace_id: str | None
    mlflow_experiment_id: str
    reader_scope: ReaderScopeRecord
    """Every named exception the SLICE.4 reader checks matched, or "none"."""


@dataclass(frozen=True)
class TokenPrices:
    """List prices in USD per million tokens."""

    input_usd_per_m: float
    output_usd_per_m: float

    def estimate(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.input_usd_per_m + output_tokens * self.output_usd_per_m
        ) / 1_000_000


@dataclass(frozen=True)
class CodeRevision:
    commit: str
    clean: bool
    lock_sha256: str

    def record(self) -> CodeRecord:
        return CodeRecord(
            commit=self.commit, clean=self.clean, lock_sha256=self.lock_sha256
        )


@dataclass(frozen=True, kw_only=True)
class LiveModel:
    """The bound answering model and the settings it was bound from."""

    chat: BaseChatModel
    settings: GatewayModelSettings
    digest: str
    served_revision: str
    prices: TokenPrices | None


@dataclass(frozen=True, kw_only=True)
class LiveLeg:
    """Everything one warehouse leg needs. open_backend gives a fresh session."""

    platform: Platform
    database: str
    principal: Principal
    open_backend: Callable[[], DemoBackend]
    slice_manifest: SliceManifest
    latest_week: date
    """The slice's last week, from VerifiedSlice.latest_week()."""
    contract: Catalog
    question: str
    model: LiveModel
    code: CodeRevision
    comparison_id: str
    reader_scope: ReaderScopeRecord
    """What the SLICE.4 reader checks, run before the leg, let through."""


def slice_catalog(
    slice_manifest: SliceManifest,
    contract: Catalog,
    *,
    platform: Platform,
    database: str,
) -> TableCatalog:
    """The four slice tables under database, with the platform's column types."""
    if not _IDENT.fullmatch(database):
        raise ValueError("The database must be a plain SQL identifier")
    if platform not in _PLATFORMS:
        raise ValueError(f"No live Q1 leg for {platform.value}")
    # Fold unquoted names the way each platform does, so the names the model
    # sees are the names the single-submission scope check admits.
    fold = str.lower if platform is Platform.DATABRICKS else str.upper
    comments = {table.fq_name: table.comment for table in contract.tables}
    tables = []
    for table in slice_manifest.tables:
        if table.fq_name not in comments:
            raise ValueError(f"{table.fq_name} is not in the table contract")
        source = (
            table.fq_name if platform is Platform.DATABRICKS else table.snowflake_name
        )
        tables.append(
            {
                "name": fold(f"{database}.{source.split('.', 1)[1]}"),
                "platform": platform.value,
                "comment": comments[table.fq_name],
                "row_count": table.row_count,
                "columns": [
                    {
                        "name": column.name,
                        "type": column.type
                        if platform is Platform.DATABRICKS
                        else snowflake_type(column.type),
                    }
                    for column in table.columns
                ],
            }
        )
    return TableCatalog.model_validate_json(json.dumps({"tables": tables}))


def schema_prompt(
    catalog: TableCatalog, *, platform: Platform, latest_week: date
) -> str:
    """The system prompt: rules, the four tables, join keys and definitions."""
    platform_name, dialect = _PLATFORMS[platform]
    blocks = []
    short = {}
    for table in catalog.tables:
        short[table.name.rsplit(".", 1)[1].lower()] = table.name
        head = f"{table.name} ({table.row_count} rows)."
        if table.comment:
            head += f" {table.comment}"
        columns = "\n".join(f"  {c.name} {c.type}" for c in table.columns)
        blocks.append(f"{head}\n{columns}")
    return _TEMPLATE.format(
        platform=platform_name,
        dialect=dialect,
        latest_week=latest_week.isoformat(),
        row_limit=ROW_LIMIT,
        timeout_s=TIMEOUT_S,
        tables="\n\n".join(blocks),
        **short,
    )


def timed_seconds(platform: Platform, gateway_timeout_s: float) -> float:
    """The longest the timed steps of one attempt can take."""
    statements = _TIMED_STATEMENTS[platform] * TIMEOUT_S
    return statements + Limits().answer_requests * gateway_timeout_s


def _check_leg(leg: LiveLeg) -> None:
    """Refuse a leg whose persona, data dates or model settings break the rules."""
    if leg.principal.role is not ROLE:
        raise ValueError("The Q1 leg runs as MARKET_ACCESS")
    if not leg.question.strip():
        raise ValueError("Missing Q1 question text")
    if leg.latest_week > date.fromisoformat(leg.slice_manifest.as_of):
        raise ValueError("The latest week is after the slice's snapshot date")
    settings = leg.model.settings
    if timed_seconds(leg.platform, settings.timeout_s) > (
        OUTER_TIMEOUT_S - UNTIMED_RESERVE_S
    ):
        raise ValueError(
            f"The Gateway timeout leaves under {UNTIMED_RESERVE_S} s of the "
            f"{OUTER_TIMEOUT_S} s outer timeout for the untimed steps"
        )
    if getattr(leg.model.chat, "model_name", None) != settings.model:
        raise ValueError("The bound model differs from the recorded model settings")
    if settings.reasoning_effort is not None or settings.native_structured_output:
        raise ValueError("The Q1 leg leaves reasoning effort and structured output off")
    _check_scope(leg.platform, leg.reader_scope)


def _check_scope(platform: Platform, scope: ReaderScopeRecord) -> None:
    """Refuse a reader scope record that another platform's checks wrote.

    Snowflake has no endpoint, warehouse or Unity Catalog check and leaves
    nothing unchecked. Databricks has all three and names what they leave out.
    Only Snowflake has the hierarchy check's record.
    """
    snowflake = platform is Platform.SNOWFLAKE
    snowflake_shape = (
        scope.accepted_endpoints == "not applicable",
        scope.accepted_warehouses == "not applicable",
        scope.unity_catalog_read == "not applicable",
        scope.hierarchy != "not applicable",
    )
    fits = all(part is snowflake for part in snowflake_shape) and (
        scope.not_checked == ([] if snowflake else list(DATABRICKS_NOT_CHECKED))
    )
    if not fits:
        raise ValueError(f"The reader scope record does not fit a {platform.value} leg")


def record_path(store: Path, platform: Platform, attempt_id: str) -> Path:
    """Where run_leg writes one attempt's record."""
    return store / "records" / f"{platform.value}-{attempt_id}.json"


def _check(leg: LiveLeg, store: Path, run_id: str, attempt_id: str) -> Path:
    """Refuse a leg before any session opens or any request leaves."""
    if not all(_ID.fullmatch(v) for v in (leg.comparison_id, run_id, attempt_id)):
        raise ValueError("Invalid comparison_id, run_id or attempt_id")
    _check_leg(leg)
    if stat.S_IMODE(store.stat().st_mode) & 0o077:
        raise ValueError("The store must be a private directory (mode 0700)")
    if mlflow.get_tracking_uri() != f"sqlite:///{store}/tracking.db":
        raise ValueError("Tracking must use the store's local tracking.db")
    record = record_path(store, leg.platform, attempt_id)
    if record.exists():
        raise FileExistsError(f"{record.name} already exists")
    return record


def _comparison_digest(leg: LiveLeg) -> str:
    """The same for both legs of one comparison: no platform values."""
    payload = {
        "comparison_id": leg.comparison_id,
        "label": LABEL,
        "case_id": CASE_ID,
        "prompt_revision": PROMPT_REVISION,
        "data_revision": leg.slice_manifest.digest,
        "latest_week": leg.latest_week.isoformat(),
        "model_digest": leg.model.digest,
        "served_revision": leg.model.served_revision,
        "code": leg.code.record().model_dump(),
        "limits": Limits().model_dump(),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _statements(attempt: AttemptResult | None) -> tuple[StatementRecord, ...]:
    if attempt is None:
        return ()
    return tuple(
        StatementRecord(
            sql=statement["sql"],
            status=statement["status"],
            statement_id=statement["statement_id"],
            rows_returned=statement.get("rows_returned"),
            error=statement.get("error"),
        )
        for evidence in attempt.artifacts
        for statement in evidence["statements"]
    )


def _tokens(attempt: AttemptResult | None) -> tuple[int | None, int | None]:
    if attempt is None or not attempt.usage or None in attempt.usage:
        return None, None
    return (
        sum(u["input_tokens"] for u in attempt.usage if u is not None),
        sum(u["output_tokens"] for u in attempt.usage if u is not None),
    )


def _write(path: Path, record: LiveRecord) -> None:
    path.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(record.model_dump_json(indent=2) + "\n")


def run_leg(leg: LiveLeg, *, store: Path, run_id: str, attempt_id: str) -> LiveRecord:
    """Run one attempt on one warehouse and write its record. Never retries.

    The caller sets MLFLOW_TRACKING_URI to the store's tracking.db. The backend
    session opens once before the first model request: a failed preflight ends
    the attempt with no model request and no SQL. Any other open failure
    writes a "failed" record and is then raised.
    """
    store = store.absolute()
    path = _check(leg, store, run_id, attempt_id)
    catalog = slice_catalog(
        leg.slice_manifest, leg.contract, platform=leg.platform, database=leg.database
    )
    prompt = schema_prompt(catalog, platform=leg.platform, latest_week=leg.latest_week)
    digest = _comparison_digest(leg)
    experiment = mlflow.set_experiment(EXPERIMENT_NAME)
    checkpoints = store / "checkpoints.db"
    if not checkpoints.exists():
        create_attempt_store(checkpoints, experiment_id=digest)
    requests = 0

    def resolve(request: ModelRequest[AttemptContext]) -> GatewayCall:
        nonlocal requests
        requests += 1
        context = request.runtime.context
        return GatewayCall(
            run_id=context.run_id,
            attempt_id=context.attempt_id,
            arm="W",
            operation="agent",
            logical_call_id=f"{context.attempt_id}.agent.{requests}",
        )

    started_at = datetime.now(UTC)
    clock = time.monotonic()
    attempt: AttemptResult | None = None
    status: AttemptStatus
    error = None
    # Any other open failure is recorded first, then raised once the record
    # is saved, so the audit trail keeps it.
    open_failure: Exception | None = None
    backend = leg.open_backend()
    try:
        if backend.platform is not leg.platform:
            raise ValueError("The backend serves a different warehouse")
        (run_sql,) = (
            tool
            for tool in warehouse_tools(
                backend, leg.principal, catalog, sample_rows=0, arm="W"
            )
            if tool.name == "run_sql"
        )
        inputs = ArmInputs(
            system_prompt=prompt,
            tools=(run_sql,),
            knowledge_digest=None,
            arm="W",
            warehouse=leg.platform.value,
            role=ROLE.value,
            principal=leg.principal.name,
        )
        try:
            backend.open(leg.principal, TIMEOUT_S)
        except InfraError as exc:
            status, error = "infra_error", type(exc).__name__
        except Exception as exc:  # noqa: BLE001 - recorded below, then re-raised
            status, error, open_failure = "failed", type(exc).__name__, exc
        else:
            with SqliteSaver.from_conn_string(str(checkpoints)) as saver:
                agent = build_agent(
                    leg.model.chat,
                    inputs=inputs,
                    checkpointer=saver,
                    thread_limit=Limits().answer_requests,
                    single_tool=True,
                    model_middleware=gateway_correlation(resolve),
                    middleware_digest=CORRELATION_DIGEST,
                )
                attempt = run_attempt(
                    agent,
                    question=user_message(ROLE, leg.question),
                    context=AttemptContext(
                        run_id,
                        ROLE.value,
                        PURPOSES,
                        leg.platform.value,
                        leg.principal.name,
                        attempt_id,
                        arm="W",
                        question_id=CASE_ID,
                        experiment_id=digest,
                    ),
                )
            status = attempt.status
    finally:
        backend.close()
    elapsed = time.monotonic() - clock
    input_tokens, output_tokens = _tokens(attempt)
    record = LiveRecord(
        label=LABEL,
        comparison_id=leg.comparison_id,
        comparison_digest=digest,
        case_id=CASE_ID,
        role=ROLE.value,
        platform=leg.platform.value,
        database=leg.database,
        run_id=run_id,
        attempt_id=attempt_id,
        code=leg.code.record(),
        data_revision=leg.slice_manifest.digest,
        as_of=leg.slice_manifest.as_of,
        latest_week=leg.latest_week.isoformat(),
        prompt_revision=PROMPT_REVISION,
        prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        tools=tuple(tool.name for tool in inputs.tools),
        tools_digest=inputs.tools_digest,
        model=_model_record(leg.model),
        limits=Limits(),
        scoring="manual",
        extraction_requests=0,
        manual_check=MANUAL_CHECK,
        status=status,
        error=error,
        answer=None if attempt is None else attempt.answer,
        started_at=started_at,
        elapsed_s=elapsed,
        model_requests=requests,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_model_usd=_estimate(leg.model.prices, input_tokens, output_tokens),
        statements=_statements(attempt),
        trace_id=None if attempt is None else attempt.trace_id,
        mlflow_experiment_id=experiment.experiment_id,
        reader_scope=leg.reader_scope,
    )
    # The record, with its charge, is saved before the trace tags, so a failed
    # tag write cannot lose it.
    _write(path, record)
    if open_failure is not None:
        raise open_failure
    if attempt is not None:
        _tag_trace(attempt.trace_id, leg)
    return record


def _estimate(
    prices: TokenPrices | None, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    if prices is None or input_tokens is None or output_tokens is None:
        return None
    return prices.estimate(input_tokens, output_tokens)


def _model_record(model: LiveModel) -> ModelRecord:
    settings = model.settings
    return ModelRecord(
        base_url=settings.base_url,
        model=settings.model,
        max_output_tokens=settings.max_output_tokens,
        timeout_s=settings.timeout_s,
        reasoning_effort=settings.reasoning_effort,
        forced_tool_choice=settings.forced_tool_choice,
        native_structured_output=settings.native_structured_output,
        digest=model.digest,
        served_revision=model.served_revision,
    )


def _tag_trace(trace_id: str, leg: LiveLeg) -> None:
    client = mlflow.MlflowClient()
    for key, value in {
        "comparison_id": leg.comparison_id,
        "platform": leg.platform.value,
        "label": LABEL,
        "scoring": "manual",
        "extraction_requests": "0",
        "prompt_revision": PROMPT_REVISION,
    }.items():
        client.set_trace_tag(trace_id, key, value)
