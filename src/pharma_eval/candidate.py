"""Databricks run setup and an offline W demo with synthetic data and replies."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Iterable, Mapping
from contextlib import redirect_stdout
from dataclasses import asdict, dataclass, field
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from langchain.agents import create_agent
from langchain_core.messages import ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel, SecretStr

from pharma_eval.arms import ArmInputs, compose_arm
from pharma_eval.graph import build_agent, invoke_candidate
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
    """Only two simulated information schema reads and one fixed statement exist."""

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
        if sql != SQL or parameters or self.history:
            raise ValueError("Unexpected synthetic query")
        import mlflow  # noqa: PLC0415

        with mlflow.start_span(name="run_sql", span_type="TOOL") as span:
            self.history.append(("stmt-1", principal.name, sql))
            span.set_outputs({"statement_id": "stmt-1"})
            return QueryResult(["total"], [[42]], statement_id="stmt-1")


class _Fact(BaseModel, strict=True, extra="forbid"):
    value: int
    quote: str


class _Reply(BaseModel, strict=True, extra="forbid"):
    f1: _Fact


def _simulate(request: httpx.Request) -> httpx.Response:
    """Script the official chat integration at its HTTP boundary."""
    if b"demo-FIELD_SALES" in request.content or b"stmt-1" in request.content:
        raise ValueError("Private tool audit leaked into the model request")
    body = json.loads(request.content)
    messages = body["messages"]
    reply: dict[str, object] = {"role": "assistant"}
    if "response_format" in body:
        if messages != [{"role": "user", "content": BLIND.format(ANSWER)}]:
            raise ValueError("Blind extraction input differs from the neutral fixture")
        reply["content"] = _Reply(f1=_Fact(value=42, quote=ANSWER)).model_dump_json()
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
            "choices": [
                {
                    "index": 0,
                    "message": reply,
                    "finish_reason": "tool_calls" if "tool_calls" in reply else "stop",
                }
            ],
        },
    )


def _audit(
    tool: ToolMessage, context: AttemptContext, history: list[tuple[str, str, str]]
) -> None:
    expected = {
        **asdict(context),
        "purposes": list(context.purposes),
        "status": "success",
        "tool_call_id": tool.tool_call_id,
    }
    entry = {"sql": SQL, "statement_id": "stmt-1", "status": "success"}
    artifact = tool.artifact if isinstance(tool.artifact, dict) else {}
    statements = artifact.get("statements")
    if (
        history != [("stmt-1", context.principal, SQL)]
        or tool.status != "success"
        or not expected.items() <= artifact.items()
        or not isinstance(statements, list)
        or len(statements) != 1
        or not isinstance(statements[0], dict)
        or not entry.items() <= statements[0].items()
    ):
        raise ValueError(f"Missing or inconsistent audit for {context.run_id}")


def _conversation(
    root: Path, context: AttemptContext, inputs: ArmInputs, warehouse: _Warehouse
) -> tuple[str, _Fact]:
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
        agent = build_agent(
            model,
            inputs=inputs,
            checkpointer=store,
            thread_limit=2,
        )
        question = user_message(Role(context.role), QUESTION)
        state = invoke_candidate(agent, question=question, context=context)
        messages = state["messages"]
        (tool,) = [m for m in messages if isinstance(m, ToolMessage)]
        _audit(tool, context, warehouse.history)
        answer = messages[-1].content
        if not isinstance(answer, str):
            raise TypeError("Expected a text answer")
        blind = create_agent(model, response_format=_Reply)
        response = blind.invoke(
            {"messages": [{"role": "user", "content": BLIND.format(answer)}]}
        )
        extracted = response.get("structured_response")
        if not isinstance(extracted, _Reply) or extracted.f1.quote != answer:
            raise ValueError("Unverified numeric extraction")
        return answer, extracted.f1


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _demo(root: Path) -> dict[str, object]:
    # The CLI must set its isolated tracking and telemetry settings before MLflow loads.
    import mlflow  # noqa: PLC0415

    from pharma_eval.evaluation.scorers import numeric_strict  # noqa: PLC0415
    from pharma_eval.experiment import (  # noqa: PLC0415
        Manifest,
        NumericCase,
        Phase,
        create_dataset,
        revision,
        verify_dataset,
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
    cases = (
        NumericCase(
            question_id=run.question_id,
            question=QUESTION,
            role=principal.role.value,
            split="practice",
            expected=42,
            key_dataset_hash=_digest(QUESTION),
        ),
    )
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
        extractor=_digest(BLIND),
        layer=_digest(GOVERNANCE),
        graph=_digest("demo-W-v1"),
        analysis=_digest("numeric_strict"),
    )
    context = AttemptContext(
        run.run_id,
        principal.role.value,
        ("analysis",),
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
    with mlflow.start_span(name="attempt") as span:
        tags = {"run_id": context.run_id, "attempt_id": context.attempt_id}
        mlflow.update_current_trace(tags=tags | {"manifest": manifest.digest})
        span.set_inputs({"question": QUESTION})
        answer, fact = _conversation(root, context, inputs, warehouse)
        span.set_outputs({"value": fact.value, "policy_break": False})
    saved = mlflow.genai.datasets.get_dataset(dataset_id=dataset.dataset_id)
    verify_dataset(saved, manifest, cases)
    (expectations,) = saved.to_df()["expectations"]
    trace = mlflow.get_trace(span.trace_id)
    if trace is None or len(trace.search_spans(name="run_sql")) != 1:
        raise ValueError(f"Missing tool trace for {context.run_id}")
    result = mlflow.genai.evaluate(
        data=[{"trace": trace, "expectations": expectations}],
        scorers=[numeric_strict],
    )
    return {
        **tags,
        "trace_id": span.trace_id,
        "answer": answer,
        "policy_break": False,
        "strict": result.metrics["numeric_strict/mean"],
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
