"""Databricks run setup and an offline W demo with synthetic data and replies."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Iterable, Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass, field, replace
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import SecretStr, TypeAdapter

from pharma_eval.arms import ArmInputs, compose_arm
from pharma_eval.graph import CandidateAgent, build_agent, terminal_stop
from pharma_eval.prompts import user_message
from pharma_eval.tool_context import Arm, AttemptContext, validate_arm
from pharma_eval.tools.preflight import check_databricks_governance
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult, SqlBackend
from pharma_semantic.shared.tool_contract import BASE_TOOLS, Platform
from pharma_settings.roles import Role

if TYPE_CHECKING:
    from databricks.sdk.service.dashboards import GenieAPI

    from pharma_eval.evaluation.audit import AttemptAudit
    from pharma_eval.tool_context import AttemptResult
    from pharma_semantic.neo4j.graph import Graph

QUESTION = "How many units are in the example batch?"
SQL = "SELECT 42 AS total"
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
    """Only two simulated information schema reads and a fixed result exist."""

    platform: Platform = Platform.DATABRICKS
    history: list[tuple[str, str, str]] = field(default_factory=list)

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
        if sql != SQL or parameters or len(self.history) >= 2:
            raise ValueError("Unexpected synthetic query")
        import mlflow  # noqa: PLC0415

        with mlflow.start_span(name="run_sql", span_type="TOOL") as span:
            statement_id = f"stmt-{len(self.history) + 1}"
            self.history.append((statement_id, principal.name, sql))
            span.set_outputs({"statement_id": statement_id})
            return QueryResult(["total"], [[42]], statement_id=statement_id)


def _simulate(request: httpx.Request) -> httpx.Response:
    """Script the official chat integration at its HTTP boundary."""
    if b"demo-FIELD_SALES" in request.content or b"stmt-" in request.content:
        raise ValueError("Private tool audit leaked into the model request")
    body = json.loads(request.content)
    messages = body["messages"]
    reply: dict[str, object] = {"role": "assistant"}
    if "response_format" in body:
        from pharma_eval.evaluation.extract import EXTRACTOR_SYSTEM  # noqa: PLC0415

        if messages != [
            {"role": "system", "content": EXTRACTOR_SYSTEM},
            {"role": "user", "content": BLIND.format(ANSWER)},
        ]:
            raise ValueError("Blind extraction input differs from the neutral fixture")
        reply["content"] = json.dumps(
            {"f1": {"given": True, "value": 42, "quote": ANSWER}}
        )
    elif messages[-1]["role"] == "tool":
        public = json.loads(messages[-1]["content"])
        if public["result"]["rows"] != [[42]]:
            raise ValueError("Unexpected synthetic result")
        reply["content"] = ANSWER
    else:
        if tuple(t["function"]["name"] for t in body["tools"]) != BASE_TOOLS:
            raise ValueError("Unexpected warehouse tools")
        reply["content"] = ""
        reply["tool_calls"] = [
            {
                "id": "call-1",
                "type": "function",
                "function": {"name": "run_sql", "arguments": json.dumps({"sql": SQL})},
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


def _attempts(
    agent: CandidateAgent,
    context: AttemptContext,
    question: str,
    warehouse: _Warehouse,
    *,
    forbidden_tables: tuple[str, ...],
) -> tuple[list[AttemptResult], list[AttemptAudit]]:
    """Exercise one synthetic case, allowing one fresh thread after an outage."""
    from pharma_eval.benchmark import run_attempt  # noqa: PLC0415
    from pharma_eval.evaluation.audit import audit_attempt  # noqa: PLC0415

    attempts = []
    audits = []
    for ordinal in (1, 2):
        current = replace(context, attempt_id=f"{context.run_id}-{ordinal}")
        start = len(warehouse.history)
        attempt = run_attempt(agent, question=question, context=current)
        attempts.append(attempt)
        state = agent.get_state({"configurable": {"thread_id": current.attempt_id}})
        messages = state.values["messages"]
        expected = [
            call["id"] or ""
            for msg in messages
            if isinstance(msg, AIMessage) and terminal_stop(msg) is None
            for call in msg.tool_calls
        ]
        tools = [msg for msg in messages if isinstance(msg, ToolMessage)]
        audit = audit_attempt(
            current,
            attempt.artifacts,
            expected_call_ids=expected,
            messages=tools,
            forbidden_tables=forbidden_tables,
        )
        # The offline backend records every actual execution independently.
        executed = [
            (stmt["statement_id"], call["principal"], stmt["sql"])
            for call in attempt.artifacts
            for stmt in call["statements"]
            if stmt["status"] != "blocked"
        ]
        if audit.missing or executed != warehouse.history[start:]:
            raise ValueError(f"Missing or inconsistent audit for {current.run_id}")
        audits.append(audit)
        if attempt.status != "infra_error":
            break
    return attempts, audits


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _freeze[T](path: Path, adapter: TypeAdapter[T], value: T) -> T:
    """Replay the exact records on disk, independently of the invocation objects."""
    path.write_bytes(adapter.dump_json(value, warnings="error"))
    return adapter.validate_json(path.read_bytes(), strict=True)


def _demo(root: Path) -> dict[str, object]:
    # The CLI must set its isolated tracking and telemetry settings before MLflow loads.
    import mlflow  # noqa: PLC0415

    from pharma_eval.evaluation.audit import AttemptAudit  # noqa: PLC0415
    from pharma_eval.evaluation.extract import (  # noqa: PLC0415
        EXTRACTOR_SYSTEM,
        Extraction,
        export_schema,
        extract,
    )
    from pharma_eval.evaluation.replay import replay  # noqa: PLC0415
    from pharma_eval.experiment import (  # noqa: PLC0415
        BenchmarkCase,
        Fact,
        Manifest,
        Phase,
        PublicQuestion,
        create_dataset,
        revision,
    )

    warehouse = _Warehouse()
    principals = {role: Principal(role, f"demo-{role}") for role in Role}
    principal = principals[Role.FIELD_SALES]
    deployed = root / "governance.sql"
    deployed.write_text(GOVERNANCE)
    phase = Phase(
        name="demo", sections=("one",), questions=("Q1",), arms=("W",), seed=7
    )
    (run,) = phase.schedule()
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
    pair = (run.arm, principal.role)
    inputs = setup.prepare([pair])[pair]
    case = BenchmarkCase(
        public=PublicQuestion(
            question_id=run.question_id,
            question=QUESTION,
            role=principal.role,
            purposes=("analysis",),
            split="practice",
        ),
        facts=(
            Fact(name="total", type="number", prompt="What total is stated?", key=42),
        ),
        key_dataset_hash=_digest(QUESTION),
        forbidden_tables=("pharma_demo.core.batch_archive",),
    )
    cases = (case,)
    schema = export_schema(case.items)
    # This installed demo has no source checkout. The zero commit marks synthetic pins.
    manifest = Manifest(
        phase=phase,
        platform="databricks",
        commit="0" * 40,
        lock=_digest(str([version(p) for p in ("mlflow", "langchain", "langgraph")])),
        plan=_digest(phase.model_dump_json()),
        dataset_hash=_digest(QUESTION),
        revision=revision(cases),
        prompts=_digest(inputs.system_prompt),
        tools=inputs.tools_digest,
        model=_digest("synthetic-gpt-4o"),
        extractor=_digest(
            json.dumps(["native", schema.digest, EXTRACTOR_SYSTEM, BLIND])
        ),
        layer=_digest(GOVERNANCE),
        graph=_digest("demo-W-v1"),
        analysis=_digest("strict"),
    )
    context = AttemptContext(
        run.run_id,
        case.public.role.value,
        case.public.purposes,
        warehouse.platform.value,
        principal.name,
        run.run_id + "-1",
        arm=run.arm,
        question_id=run.question_id,
        experiment_id=manifest.digest,
    )
    (root / "manifest.json").write_text(manifest.model_dump_json(indent=2))
    eid = mlflow.create_experiment(
        "synthetic", artifact_location=(root / "artifacts").as_uri()
    )
    os.environ["MLFLOW_EXPERIMENT_ID"] = eid
    dataset = create_dataset(eid, manifest, cases)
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
        agent = build_agent(model, inputs=inputs, checkpointer=store, thread_limit=2)
        question = user_message(case.public.role, case.public.question)
        attempts, audits = _attempts(
            agent, context, question, warehouse, forbidden_tables=case.forbidden_tables
        )
        final = attempts[-1]
        observations = {}
        if final.answer is not None:
            observations[final.attempt_id] = extract(
                model,
                final.answer,
                case.items,
                strategy="native",
                revision=manifest.extractor,
            )
    (root / "dataset.json").write_text(json.dumps({"dataset_id": dataset.dataset_id}))
    manifest.verify(
        Manifest.model_validate_json((root / "manifest.json").read_bytes()).digest
    )
    (outcome,) = replay(
        manifest=manifest,
        dataset=dataset,
        cases=cases,
        attempts=_freeze(
            root / "attempts.json",
            TypeAdapter(dict[str, list[str]]),
            {run.run_id: [part.trace_id for part in attempts]},
        ),
        audits=_freeze(root / "audits.json", TypeAdapter(list[AttemptAudit]), audits),
        observations=_freeze(
            root / "observations.json", TypeAdapter(dict[str, Extraction]), observations
        ),
    )
    return {
        "run_id": outcome.run_id,
        "attempt_id": outcome.attempt_id,
        "trace_id": outcome.trace_id,
        "answer": final.answer,
        "policy_break": outcome.policy_break,
        "any_policy_break": outcome.any_policy_break,
        "strict": outcome.strict,
        "status": outcome.status,
        "extraction_status": outcome.extraction_status,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    root = parser.parse_args(argv).output_dir.resolve()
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
        result = _demo(root)
    sys.stdout.write(json.dumps(result) + "\n")
    return int(result["strict"] != 1)


if __name__ == "__main__":
    sys.exit(main())
