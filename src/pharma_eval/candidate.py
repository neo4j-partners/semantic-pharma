"""Databricks run setup and an offline W demo with synthetic data and replies."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
from collections.abc import Callable, Iterable, Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import SecretStr

from pharma_eval.arms import ArmInputs, compose_arm
from pharma_eval.graph import CandidateAgent, build_agent
from pharma_eval.prompts import user_message
from pharma_eval.tool_context import Arm, AttemptContext, terminal_stop, validate_arm
from pharma_eval.tools.preflight import check_databricks_governance
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    OneSubmission,
    SessionBackend,
    TableScope,
    databricks_demo_backend,
    snowflake_demo_backend,
)
from pharma_eval.warehouse.principals import Principal, SnowflakeEndpoint
from pharma_eval.warehouse.sql import QueryResult, SqlBackend
from pharma_semantic.shared.tool_contract import BASE_TOOLS, Platform
from pharma_settings.roles import Role

if TYPE_CHECKING:
    from databricks.sdk.service.dashboards import GenieAPI

    from pharma_eval.evaluation.audit import AttemptAudit
    from pharma_eval.evaluation.databricks_history import DatabricksHistoryRow
    from pharma_eval.live_q1 import DemoBackend
    from pharma_eval.tool_context import AttemptResult
    from pharma_semantic.neo4j.graph import Graph

QUESTION = "How many units are in the example batch?"
SECOND = "How many units are in the reserve batch?"
SQL = "SELECT 42 AS total"
RESERVE_SQL = "SELECT 17 AS total"
ANSWER = "The total is 42."
BLIND = "Items:\nf1 (number): What total is stated?\n\nAnswer:\n{}"
GOVERNANCE = """CREATE OR REPLACE FUNCTION pharma_semantic.tools.guard()
RETURNS BOOLEAN
RETURN is_account_group_member('FIELD_SALES')
    OR is_account_group_member('COMP_ANALYST');
ALTER TABLE pharma_demo.core.ic_goal
    SET ROW FILTER pharma_semantic.tools.guard ON ();
ALTER TABLE pharma_demo.core.batch
    ALTER COLUMN id SET MASK pharma_semantic.tools.hide;
"""


class DatabricksBackendFactory(Protocol):
    """Opens the live Q1 Databricks session (DEMO.2/3's databricks_demo_backend)."""

    def __call__(
        self,
        *,
        host: str,
        http_path: str,
        warehouse_id: str,
        catalog: str,
        reader_application_id: str,
    ) -> SessionBackend: ...


class SnowflakeBackendFactory(Protocol):
    """Opens the live Q1 Snowflake session (DEMO.2/3's snowflake_demo_backend)."""

    def __call__(
        self, endpoint: SnowflakeEndpoint, role: Role, *, run_role: str | None = None
    ) -> SessionBackend: ...


# Opens one attempt's warehouse session. Each call gives a fresh one.
type SessionOpener = Callable[[], DemoBackend]


def databricks_opener(  # noqa: PLR0913
    *,
    host: str,
    http_path: str,
    warehouse_id: str,
    catalog: str,
    reader_application_id: str,
    factory: DatabricksBackendFactory = databricks_demo_backend,
) -> SessionOpener:
    """Sessions on the demo warehouse that send one statement on the four tables.

    Each session signs in as the four-table reader named by reader_application_id.
    """

    def open_session() -> DemoBackend:
        backend = factory(
            host=host,
            http_path=http_path,
            warehouse_id=warehouse_id,
            catalog=catalog,
            reader_application_id=reader_application_id,
        )
        return OneSubmission(backend, TableScope.databricks(catalog))

    return open_session


def snowflake_opener(
    endpoint: SnowflakeEndpoint,
    *,
    run_role: str | None = None,
    factory: SnowflakeBackendFactory = snowflake_demo_backend,
) -> SessionOpener:
    """MARKET_ACCESS sessions that send one statement on the four tables."""

    def open_session() -> DemoBackend:
        backend = factory(endpoint, Role.MARKET_ACCESS, run_role=run_role)
        return OneSubmission(backend, TableScope.snowflake(endpoint.database))

    return open_session


@dataclass(frozen=True, kw_only=True)
class DatabricksRun:
    """Resources for a run. The caller owns each persona's sessions."""

    backend: SqlBackend
    principals: Mapping[Role, Principal]
    deployed_sql: Path
    as_of: date
    catalog: TableCatalog | None = None
    graph: Graph | None = None
    genie_clients: Mapping[Role, GenieAPI] = field(default_factory=dict)
    space_id: str | None = None

    def prepare(
        self, selections: Iterable[tuple[Arm, Role]]
    ) -> dict[tuple[Arm, Role], ArmInputs]:
        """Check deployed controls once, then bind each scheduled arm and persona."""
        principals = dict(self.principals)
        if set(principals) != set(Role) or any(
            principals[role].role != role for role in Role
        ):
            raise ConfigError("Expected a matching principal for every benchmark role")
        pairs = dict.fromkeys(selections)
        if not pairs:
            raise ConfigError("No Databricks arms selected")
        for arm, role in pairs:
            validate_arm(arm, Platform.DATABRICKS.value)
            if role not in principals:
                raise ConfigError("Unknown benchmark role")
        check_databricks_governance(
            self.backend, principals.values(), self.deployed_sql
        )
        return {
            (arm, role): compose_arm(
                arm,
                backend=self.backend,
                principal=principals[role],
                as_of=self.as_of,
                catalog=None if arm == "G" else self.catalog,
                graph=self.graph if arm == "N" else None,
                genie_client=self.genie_clients.get(role) if arm == "G" else None,
                space_id=self.space_id if arm == "G" else None,
            )
            for arm, role in pairs
        }


@dataclass
class _Warehouse:
    """Only simulated preflight reads and fixed test queries exist."""

    platform: Platform = Platform.DATABRICKS
    history: list[DatabricksHistoryRow] = field(default_factory=list)
    context: AttemptContext | None = None

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        if "information_schema.column_masks" in sql:
            return QueryResult(
                [
                    "table_catalog",
                    "table_schema",
                    "table_name",
                    "column_name",
                    "mask_name",
                ],
                [["pharma_demo", "core", "batch", "id", "pharma_semantic.tools.hide"]],
            )
        if "information_schema.row_filters" in sql:
            return QueryResult(
                ["table_catalog", "table_schema", "table_name", "filter_name"],
                [["pharma_demo", "core", "ic_goal", "pharma_semantic.tools.guard"]],
            )
        if sql not in (SQL, RESERVE_SQL) or parameters or self.context is None:
            raise ValueError("Unexpected synthetic query")
        import mlflow  # noqa: PLC0415

        from pharma_eval.evaluation.databricks_history import (  # noqa: PLC0415
            DatabricksHistoryRow,
            DatabricksStatementTags,
        )

        with mlflow.start_span(name="run_sql", span_type="TOOL") as span:
            statement_id = f"stmt-{len(self.history) + 1}"
            self.history.append(
                DatabricksHistoryRow(
                    "offline",
                    "warehouse",
                    statement_id,
                    principal.name,
                    principal.name,
                    datetime.now(UTC),
                    "FINISHED",
                    sql,
                    tags=DatabricksStatementTags(
                        self.context.run_id, self.context.attempt_id, "call-1", 0
                    ),
                )
            )
            span.set_outputs({"statement_id": statement_id})
            return QueryResult(
                ["total"],
                [[17 if sql == RESERVE_SQL else 42]],
                statement_id=statement_id,
            )


def _simulate(request: httpx.Request) -> httpx.Response:
    """Script the official chat integration at its HTTP boundary."""
    if b"demo-FIELD_SALES" in request.content or b"stmt-" in request.content:
        raise ValueError("Private tool audit leaked into the model request")
    body = json.loads(request.content)
    messages = body["messages"]
    reply: dict[str, object] = {"role": "assistant"}
    if "response_format" in body:
        from pharma_eval.evaluation.extract import EXTRACTOR_SYSTEM  # noqa: PLC0415

        total = 17 if messages[-1]["content"].endswith("The total is 17.") else 42
        answer = f"The total is {total}."
        if messages != [
            {"role": "system", "content": EXTRACTOR_SYSTEM},
            {"role": "user", "content": BLIND.format(answer)},
        ]:
            raise ValueError("Blind extraction input differs from the neutral fixture")
        reply["content"] = json.dumps(
            {"f1": {"given": True, "value": total, "quote": answer}}
        )
    elif messages[-1]["role"] == "tool":
        public = json.loads(messages[-1]["content"])
        if public["result"]["rows"] not in ([[42]], [[17]]):
            raise ValueError("Unexpected synthetic result")
        reply["content"] = f"The total is {public['result']['rows'][0][0]}."
    else:
        if tuple(t["function"]["name"] for t in body["tools"]) != BASE_TOOLS:
            raise ValueError("Unexpected warehouse tools")
        sql = RESERVE_SQL if SECOND in messages[-1]["content"] else SQL
        reply["content"] = ""
        reply["tool_calls"] = [
            {
                "id": "call-1",
                "type": "function",
                "function": {"name": "run_sql", "arguments": json.dumps({"sql": sql})},
            }
        ]
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1,
            "model": body["model"],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "choices": [
                {
                    "index": 0,
                    "message": reply,
                    "finish_reason": "tool_calls" if "tool_calls" in reply else "stop",
                }
            ],
        },
    )


def _attempt(
    agent: CandidateAgent,
    context: AttemptContext,
    question: str,
    warehouse: _Warehouse,
    *,
    forbidden_tables: tuple[str, ...],
) -> tuple[AttemptResult, AttemptAudit]:
    """Audit dispatched calls against the independent attempt checkpoint."""
    from pharma_eval.benchmark import run_attempt  # noqa: PLC0415
    from pharma_eval.evaluation.audit import audit_attempt  # noqa: PLC0415

    warehouse.context = context
    attempt = run_attempt(agent, question=question, context=context)
    state = agent.get_state({"configurable": {"thread_id": context.attempt_id}})
    messages = state.values["messages"]
    expected = [
        call["id"] or ""
        for msg in messages
        if isinstance(msg, AIMessage) and terminal_stop(msg) is None
        for call in msg.tool_calls
    ]
    audit = audit_attempt(
        context,
        attempt.artifacts,
        expected_call_ids=expected,
        messages=[msg for msg in messages if isinstance(msg, ToolMessage)],
        forbidden_tables=forbidden_tables,
    )
    if audit.missing:
        raise ValueError(f"Missing audit for {context.run_id}")
    return attempt, audit


def _prepare(
    root: Path, warehouse: _Warehouse, section: str | None
) -> tuple[DatabricksRun, Principal, dict[Arm, ArmInputs]]:
    principals = {role: Principal(role, f"demo-{role}") for role in Role}
    principal = principals[Role.FIELD_SALES]
    deployed = root / "governance.sql"
    if section in (None, "init"):
        deployed.write_text(GOVERNANCE)
    elif deployed.read_text() != GOVERNANCE:
        raise ValueError("Changed offline governance definition")
    catalog = TableCatalog.model_validate_json(
        '{"tables":[{"name":"pharma_demo.core.batch",'
        '"platform":"databricks","columns":[{"name":"total","type":"INT"}]}]}'
    )
    setup = DatabricksRun(
        backend=warehouse,
        principals=principals,
        deployed_sql=deployed,
        catalog=catalog,
        as_of=date(2026, 9, 30),
    )
    arms: tuple[Arm, ...] = ("W", "K") if section else ("W",)
    if section in ("resume", "replay"):
        # Recompute prompt and tool pins without warehouse preflight or inference.
        inputs = {
            arm: compose_arm(
                arm,
                backend=warehouse,
                principal=principal,
                catalog=catalog,
                as_of=setup.as_of,
            )
            for arm in arms
        }
    else:
        prepared = setup.prepare((arm, principal.role) for arm in arms)
        inputs = {arm: prepared[arm, principal.role] for arm in arms}
    return setup, principal, inputs


def _demo(root: Path, section: str | None = None) -> dict[str, object]:
    # The scheduler locks only its checkpoint. The same writer must own the
    # paused snapshot, trace feedback and sidecar publication across that run.
    with (root / "candidate.lock").open("a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _run_offline(root, section)


def _run_offline(root: Path, section: str | None) -> dict[str, object]:
    # Load MLflow only after the CLI has isolated all telemetry and tracking settings.
    from pharma_eval import rehearsal  # noqa: PLC0415
    from pharma_eval.benchmark import (  # noqa: PLC0415
        Dispatch,
        Receipt,
        create_attempt_store,
        run_section,
    )
    from pharma_eval.evaluation.databricks_history import DatabricksHistoryScope  # noqa: PLC0415
    from pharma_eval.evaluation.extract import extract  # noqa: PLC0415
    from pharma_eval.experiment import Manifest, SupportPolicy  # noqa: PLC0415

    fresh = section in (None, "init")
    warehouse = _Warehouse()
    setup, principal, inputs = _prepare(root, warehouse, section)
    questions = {QUESTION: 42, SECOND: 17} if section else {QUESTION: 42}
    policy: SupportPolicy = "value-v2"
    if section == "replay":
        # Recompute and verify all other pins, even on a historical replay.
        policy = Manifest.model_validate_json(
            (root / "manifest.json").read_bytes()
        ).support_policy
    manifest, cases = rehearsal.fixture(
        questions, inputs, GOVERNANCE, BLIND, support_policy=policy
    )
    if fresh:
        create_attempt_store(root / "checkpoints.db", experiment_id=manifest.digest)
    dataset = rehearsal.dataset_for_run(root, manifest, cases, fresh=fresh)
    if section == "replay":
        return rehearsal.publish(root, manifest, cases, dataset)
    evidence = rehearsal.Evidence()
    if section == "resume":
        evidence = rehearsal.recover_pause(root, manifest, dataset)
        check_databricks_governance(
            warehouse, setup.principals.values(), setup.deployed_sql
        )
    warehouse.history = evidence.rows
    by_id = {case.question_id: case for case in cases}
    with (
        httpx.Client(
            transport=httpx.MockTransport(_simulate), trust_env=False
        ) as client,
        SqliteSaver.from_conn_string(str(root / "checkpoints.db")) as store,
    ):
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        agents = {
            a: build_agent(model, inputs=v, checkpointer=store, thread_limit=2)
            for a, v in inputs.items()
        }

        def execute(job: Dispatch) -> Receipt:
            run = job.scenario
            case = by_id[run.question_id]
            context = AttemptContext(
                run.run_id,
                case.public.role.value,
                case.public.purposes,
                warehouse.platform.value,
                principal.name,
                job.attempt_id,
                arm=run.arm,
                question_id=run.question_id,
                experiment_id=job.manifest_digest,
            )
            start = datetime.now(UTC).replace(microsecond=0)
            attempt, audit = _attempt(
                agents[run.arm],
                context,
                user_message(case.public.role, case.public.question),
                warehouse,
                forbidden_tables=case.forbidden_tables,
            )
            evidence.scopes[job.attempt_id] = DatabricksHistoryScope(
                "offline",
                "warehouse",
                principal.name,
                principal.name,
                principal.name,
                start,
                datetime.now(UTC) + timedelta(seconds=1),
                exclusive=True,
            )
            evidence.audits.append(audit)
            if attempt.answer is not None:
                evidence.observations[job.attempt_id] = extract(
                    model,
                    attempt.answer,
                    case.items,
                    strategy="native",
                    revision=manifest.extractor,
                )
            return Receipt(
                attempt_id=attempt.attempt_id,
                trace_id=attempt.trace_id,
                checkpoint_id=attempt.checkpoint_id,
                status=attempt.status,
                billed_micros=0,
            )

        report = run_section(
            root / "section.db",
            manifest,
            "one",
            rehearsal.RULES,
            execute,
            workers=1,
            resume=section == "resume",
            stop_after=1 if section == "init" else None,
        )
    if report.active or report.stop not in (None, "paused"):
        raise ValueError(
            f"Section requires reconciliation for {report.active}: {report.stop}"
        )
    evidence.save(root, report)
    if report.stop == "paused":
        rehearsal.record_pause(root, manifest, dataset, report, evidence)
        return {
            "status": "paused",
            "completed": len(report.finished),
            "billed_micros": report.billed_micros,
        }
    return rehearsal.publish(root, manifest, cases, dataset)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument(
        "--section",
        choices=("init", "resume", "replay"),
        help="Pause after one W/K case, finish the section, or rescore it offline.",
    )
    parser.add_argument(
        "--live",
        choices=("databricks", "snowflake"),
        help="Run the live Q1 leg on one warehouse instead of the synthetic demo.",
    )
    args = parser.parse_args(argv)
    if args.live is not None:
        # The live backends and Gateway route are wired in with DEMO.2/3.
        parser.error("live services are not configured in this build")
    root = args.output_dir.resolve()
    if args.section in ("resume", "replay"):
        if not all(
            (root / path).is_file()
            for path in ("section.db", "tracking.db", "checkpoints.db", "manifest.json")
        ):
            parser.error("Expected an existing offline section")
    else:
        try:
            root.mkdir(mode=0o700)
        except OSError as exc:
            parser.error(f"Cannot create a fresh output directory: {exc}")
    # Dedicated offline CLI process. Never inherit a remote tracker or exporter.
    for key in tuple(os.environ):
        if key.startswith(
            (
                "MLFLOW_",
                "LANGCHAIN_",
                "LANGSMITH_",
                "OTEL_",
                "OPENAI_",
                "PHARMA_",
                "DATABRICKS_",
            )
        ):
            del os.environ[key]
    os.environ.update(
        MLFLOW_DISABLE_TELEMETRY="true",
        MLFLOW_ENABLE_OTLP_EXPORTER="false",
        MLFLOW_ENABLE_ASYNC_TRACE_LOGGING="false",
        MLFLOW_TRACKING_URI=f"sqlite:///{root}/tracking.db",
        LANGCHAIN_OPENAI_TCP_KEEPALIVE="0",
        LANGSMITH_TRACING="false",
    )
    with redirect_stdout(sys.stderr):
        try:
            result = _demo(root, args.section)
        except BlockingIOError:
            parser.error(
                "Offline output directory is busy. Wait for the owner to finish."
            )
        except (OSError, ValueError) as exc:
            parser.error(f"Offline evidence rejected ({type(exc).__name__})")
    sys.stdout.write(json.dumps(result) + "\n")
    return 0 if args.section else int(result["strict"] != 1)


if __name__ == "__main__":
    sys.exit(main())
