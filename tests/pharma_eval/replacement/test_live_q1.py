"""The live Q1 leg on simulated services: one warehouse, four tables, one query."""

import json
import stat
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import mlflow
import pytest
from mlflow.exceptions import MlflowException
from tests.pharma_eval.replacement.gateway.test_gateway import auth

from pharma_eval import candidate, live_q1
from pharma_eval.gateway import GatewayModelSettings, bind_gateway_model
from pharma_eval.prompts import user_message
from pharma_eval.q1_slice import SLICE_TABLES, SliceColumn, SliceManifest, SliceTable
from pharma_eval.snowflake_catalog import Catalog
from pharma_eval.tools.warehouse import warehouse_tools
from pharma_eval.warehouse.demo import (
    DATABRICKS_NOT_CHECKED,
    AcceptedEndpointRow,
    AcceptedGrantRow,
    HierarchyRecord,
    ReaderGroup,
    ReaderScopeRecord,
    UnityCatalogRead,
    reader_scope_record,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import Principal, SnowflakeEndpoint
from pharma_eval.warehouse.sql import QueryResult, SqlExecutionError
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import REPO_DIR
from pharma_settings.roles import Role

QUESTION = (
    "What is Lacrivia's market share by payer channel over the last 13 weeks, "
    "and how is it trending?"
)
SETTINGS = GatewayModelSettings(
    base_url="https://workspace.invalid/ai-gateway/mlflow/v1",
    model="system.ai.claude-opus-5-5",
    max_output_tokens=4096,
    timeout_s=120.0,
)
PRICES = live_q1.TokenPrices(input_usd_per_m=4.0, output_usd_per_m=20.0)
CODE = live_q1.CodeRevision(commit="0" * 40, clean=True, lock_sha256="1" * 64)
DATABASES = {Platform.DATABRICKS: "demo_q1", Platform.SNOWFLAKE: "DEMO_Q1"}
SQL = "SELECT 1 AS share"
ANSWER = "Commercial 0.40 up."
# The last wk_end_dt in the seed-42 slice; q1_slice derives it from the data.
LATEST_WEEK = date(2026, 9, 25)
# Values only the grader holds. None may reach the model.
ANSWER_KEY = ("Medicare Part D (down)", "within ±1.0 pt", "trend direction")


def _contract(name: str) -> Catalog:
    return Catalog.model_validate_json((REPO_DIR / name).read_bytes())


CONTRACT = _contract("contracts/tables.json")


def _slice() -> SliceManifest:
    snowflake = _contract("eval/config/tables.snowflake.json")
    tables = []
    for fq_name in SLICE_TABLES:
        entry = next(t for t in CONTRACT.tables if t.fq_name == fq_name)
        twin = next(t for t in snowflake.tables if t.path == entry.path)
        tables.append(
            SliceTable(
                fq_name=entry.fq_name,
                snowflake_name=twin.fq_name,
                path=entry.path,
                row_count=entry.row_count,
                content_hash=entry.content_hash,
                columns=tuple(
                    SliceColumn(name=c.name, type=c.type) for c in entry.columns
                ),
            )
        )
    return SliceManifest(
        slice="Q1-four-tables",
        version=1,
        parent_manifest_hash=CONTRACT.manifest_hash,
        as_of=CONTRACT.as_of,
        seed=CONTRACT.seed,
        tables=tuple(tables),
    )


SLICE = _slice()

# How a Databricks grant read ran, for the record.
UC_READ = UnityCatalogRead(
    listed_as="00000000-0000-4000-8000-000000000001",
    grants_read_as="7001",
    groups=[ReaderGroup(name="pharma-readers", membership="direct")],
    principals=["00000000-0000-4000-8000-000000000001", "pharma-readers"],
    securables=11,
    calls=52,
)

# The Snowflake hierarchy check's record when no named exception matched.
HIERARCHY = HierarchyRecord(accepted_roles=[], accepted_grants=[], held_no_grants=[])

# What the SLICE.4 reader checks hand the leg when no named exception matched.
SCOPES = {
    Platform.DATABRICKS: reader_scope_record(
        Platform.DATABRICKS, [], [], warehouses=[], unity_catalog=UC_READ
    ),
    Platform.SNOWFLAKE: reader_scope_record(
        Platform.SNOWFLAKE,
        [],
        None,
        warehouses=None,
        unity_catalog=None,
        hierarchy=HIERARCHY,
    ),
}


@dataclass
class FakeBackend:
    """Stands in for one OneSubmission-wrapped session. Records every step."""

    platform: Platform
    log: list[str]
    fail: Exception | None = None
    fail_open: Exception | None = None
    executed: list[str] = field(default_factory=list)
    session_role: str | None = None

    def open(self, principal: Principal, timeout_s: int) -> None:
        self.log.append("open")
        if self.fail_open is not None:
            raise self.fail_open

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        self.log.append("execute")
        self.executed.append(sql)
        if self.fail is not None:
            raise self.fail
        return QueryResult(["share"], [[1]], statement_id="stmt-1")

    def close(self) -> None:
        self.log.append("close")


def tool_call(*names: str, sql: str = SQL) -> dict[str, object]:
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": f"call-{i}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps({"sql": sql})},
            }
            for i, name in enumerate(names, 1)
        ],
    }


def text(content: str) -> dict[str, object]:
    return {"role": "assistant", "content": content}


@dataclass
class FakeGateway:
    """Scripted chat completions at the HTTP boundary. Records each request."""

    replies: list[dict[str, object] | Exception]
    log: list[str]
    bodies: list[dict[str, Any]] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.log.append("model")
        self.bodies.append(json.loads(request.content))
        self.headers.append(
            request.headers.get("Databricks-Ai-Gateway-Request-Tags", "")
        )
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "created": 0,
                "model": SETTINGS.model,
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 100,
                    "total_tokens": 1100,
                },
                "choices": [
                    {
                        "index": 0,
                        "message": reply,
                        "finish_reason": "tool_calls"
                        if "tool_calls" in reply
                        else "stop",
                    }
                ],
            },
        )


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    yield from private_store(tmp_path, monkeypatch)


def private_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A 0700 store with MLflow tracking pointed at its own tracking.db."""
    root = tmp_path / "store"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MLFLOW_EXPERIMENT_ID", raising=False)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{root}/tracking.db")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    try:
        yield root
    finally:
        reset()


@dataclass
class Leg:
    backend: FakeBackend
    gateway: FakeGateway
    log: list[str]

    def run(
        self,
        store: Path,
        attempt_id: str = "attempt-1",
        *,
        settings: GatewayModelSettings = SETTINGS,
        prices: live_q1.TokenPrices | None = PRICES,
        edit: Callable[[live_q1.LiveLeg], live_q1.LiveLeg] | None = None,
    ) -> live_q1.LiveRecord:
        with httpx.Client(
            transport=httpx.MockTransport(self.gateway), trust_env=False
        ) as client:
            chat = bind_gateway_model(SETTINGS, auth=auth(), http_client=client)
            leg = live_q1.LiveLeg(
                platform=self.backend.platform,
                database=DATABASES[self.backend.platform],
                principal=Principal(Role.MARKET_ACCESS, "demo-market-access"),
                open_backend=lambda: self.backend,
                slice_manifest=SLICE,
                latest_week=LATEST_WEEK,
                contract=CONTRACT,
                question=QUESTION,
                model=live_q1.LiveModel(
                    chat=chat,
                    settings=settings,
                    digest="2" * 64,
                    served_revision="served-1",
                    prices=prices,
                ),
                code=CODE,
                comparison_id="cmp-1",
                reader_scope=SCOPES[self.backend.platform],
            )
            if edit is not None:
                leg = edit(leg)
            return live_q1.run_leg(
                leg, store=store, run_id=f"run-{attempt_id}", attempt_id=attempt_id
            )


def make_leg(
    platform: Platform,
    replies: list[dict[str, object] | Exception],
    *,
    fail: Exception | None = None,
    fail_open: Exception | None = None,
) -> Leg:
    log: list[str] = []
    return Leg(
        FakeBackend(platform, log, fail=fail, fail_open=fail_open),
        FakeGateway(list(replies), log),
        log,
    )


def saved(store: Path, record: live_q1.LiveRecord) -> live_q1.LiveRecord:
    path = store / "records" / f"{record.platform}-{record.attempt_id}.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    return live_q1.LiveRecord.model_validate_json(path.read_bytes())


@pytest.mark.parametrize("platform", list(DATABASES))
def test_prompt_holds_only_the_four_tables(platform: Platform) -> None:
    catalog = live_q1.slice_catalog(
        SLICE, CONTRACT, platform=platform, database=DATABASES[platform]
    )
    prompt = live_q1.schema_prompt(catalog, platform=platform, latest_week=LATEST_WEEK)
    database = DATABASES[platform]
    names = {
        Platform.DATABRICKS: [f"{database}.{t.split('.', 1)[1]}" for t in SLICE_TABLES],
        Platform.SNOWFLAKE: [
            f"{database}.{t.snowflake_name.split('.', 1)[1]}" for t in SLICE.tables
        ],
    }[platform]
    assert [t.name for t in catalog.tables] == names
    for name in names:
        assert name in prompt
    for table in SLICE.tables:
        for column in table.columns:
            assert column.name in prompt
    assert ("TEXT" in prompt) is (platform is Platform.SNOWFLAKE)
    assert ("STRING" in prompt) is (platform is Platform.DATABRICKS)
    assert "Channel code lookup." in prompt
    # The prompt states the last week in the data, not the snapshot date.
    assert "latest week ends 2026-09-25" in prompt
    assert SLICE.as_of not in prompt
    assert {Platform.DATABRICKS: "Databricks SQL", Platform.SNOWFLAKE: "Snowflake SQL"}[
        platform
    ] in prompt
    other = {t.name for t in CONTRACT.tables} - {
        t.fq_name.rsplit(".", 1)[1] for t in SLICE.tables
    }
    assert other
    assert not any(f".{name}\n" in prompt or f".{name} " in prompt for name in other)
    for hint in (*ANSWER_KEY, "pharma_demo", "SELECT", "Lacrivia"):
        assert hint not in prompt


def test_prompt_relationships_and_definitions_match_on_both_platforms() -> None:
    """Market membership is stated, the same way, with no answer-key rules."""
    sections = []
    for platform, database in DATABASES.items():
        catalog = live_q1.slice_catalog(
            SLICE, CONTRACT, platform=platform, database=database
        )
        prompt = live_q1.schema_prompt(
            catalog, platform=platform, latest_week=LATEST_WEEK
        )
        section = prompt[prompt.index("Join keys:") :]
        for table in catalog.tables:
            section = section.replace(table.name, table.name.rsplit(".", 1)[1].lower())
        sections.append(section)
        assert "Market membership: mkt_def_driver places a product (prod_ndc11)" in (
            section
        )
        assert "market (mkt_def)" in section
        assert "eff_from" in section
        assert "eff_to" in section
        for rule in ("0.01", "first 4", "last 4", "trend", "2026-06"):
            assert rule not in prompt.lower()
    assert sections[0] == sections[1]


@pytest.mark.parametrize(
    ("platform", "database"),
    [
        (Platform.DATABRICKS, "Demo_Q1"),
        (Platform.SNOWFLAKE, "demo_q1"),
    ],
)
def test_prompt_names_are_three_part_and_folded(
    platform: Platform, database: str
) -> None:
    """Names TableScope reads as in scope: database.schema.table, folded."""
    catalog = live_q1.slice_catalog(
        SLICE, CONTRACT, platform=platform, database=database
    )
    fold = str.lower if platform is Platform.DATABRICKS else str.upper
    mapped = [
        t.fq_name if platform is Platform.DATABRICKS else t.snowflake_name
        for t in SLICE.tables
    ]
    expected = [fold(f"{database}.{name.split('.', 1)[1]}") for name in mapped]
    assert [t.name for t in catalog.tables] == expected
    for name in expected:
        parts = name.split(".")
        assert len(parts) == 3
        assert all(part.isidentifier() and part == fold(part) for part in parts)
    prompt = live_q1.schema_prompt(catalog, platform=platform, latest_week=LATEST_WEEK)
    assert all(name in prompt for name in expected)


def test_catalog_refuses_a_bad_database_name() -> None:
    with pytest.raises(ValueError, match="identifier"):
        live_q1.slice_catalog(
            SLICE, CONTRACT, platform=Platform.DATABRICKS, database="demo; DROP"
        )


@pytest.mark.parametrize("platform", list(DATABASES))
def test_answered_leg_records_one_query_and_two_requests(
    store: Path, platform: Platform
) -> None:
    leg = make_leg(platform, [tool_call("run_sql"), text(ANSWER)])
    with patch.object(live_q1, "warehouse_tools", wraps=warehouse_tools) as tools:
        leg.run(store)
    assert tools.call_args.kwargs["sample_rows"] == 0
    assert leg.log == ["open", "model", "execute", "model", "close"]
    assert leg.backend.executed == [SQL]
    first, second = leg.gateway.bodies
    assert [t["function"]["name"] for t in first["tools"]] == ["run_sql"]
    system, user = first["messages"]
    assert system["content"] == record_prompt(platform)
    assert user["content"] == user_message(Role.MARKET_ACCESS, QUESTION)
    sent = json.dumps(leg.gateway.bodies)
    assert not any(hint in sent for hint in ANSWER_KEY)
    assert second["messages"][-1]["role"] == "tool"
    tags = [json.loads(h) for h in leg.gateway.headers]
    assert [t["logical_call_id"] for t in tags] == [
        "attempt-1.agent.1",
        "attempt-1.agent.2",
    ]
    assert {t["operation"] for t in tags} == {"agent"}


@pytest.mark.parametrize("platform", list(DATABASES))
def test_answered_leg_saves_every_field(store: Path, platform: Platform) -> None:
    record = make_leg(platform, [tool_call("run_sql"), text(ANSWER)]).run(store)
    assert record == saved(store, record)
    assert record.label == "W with schema supplied"
    assert record.platform == platform.value
    assert record.database == DATABASES[platform]
    assert record.status == "answered"
    assert record.answer == ANSWER
    assert record.scoring == "manual"
    assert record.manual_check == "manual Q1 check, x/8"
    assert record.case_id == "Q1"
    assert record.role == "MARKET_ACCESS"
    assert record.tools == ("run_sql",)
    assert record.code == CODE.record()
    assert record.data_revision == SLICE.digest
    assert record.as_of == SLICE.as_of
    assert record.latest_week == "2026-09-25"
    assert record.prompt_revision == live_q1.PROMPT_REVISION
    assert len(record.prompt_sha256) == 64
    assert record.model.model == SETTINGS.model
    assert record.model.reasoning_effort is None
    assert record.model.native_structured_output is False
    assert record.model.digest == "2" * 64
    assert record.model.served_revision == "served-1"
    assert record.limits == live_q1.Limits()
    assert record.limits.answer_requests == 2
    assert record.limits.task_sql == 1
    assert record.limits.extraction_requests == 0
    assert record.limits.sample_rows == 0
    assert record.extraction_requests == 0
    assert record.model_requests == 2
    assert (record.input_tokens, record.output_tokens) == (2000, 200)
    assert record.estimated_model_usd == pytest.approx(2000 * 4e-6 + 200 * 20e-6)
    (statement,) = record.statements
    assert statement.sql == SQL
    assert statement.status == "success"
    assert statement.statement_id == "stmt-1"
    assert statement.rows_returned == 1
    assert record.elapsed_s >= 0


@pytest.mark.parametrize("platform", list(DATABASES))
def test_answered_leg_tags_its_trace(store: Path, platform: Platform) -> None:
    record = make_leg(platform, [tool_call("run_sql"), text(ANSWER)]).run(store)
    trace = mlflow.get_trace(record.trace_id or "")
    assert trace is not None
    assert trace.info.tags["comparison_id"] == "cmp-1"
    assert trace.info.tags["platform"] == platform.value
    assert trace.info.tags["scoring"] == "manual"
    assert trace.info.tags["extraction_requests"] == "0"
    assert trace.info.tags["label"] == "W with schema supplied"
    assert trace.info.experiment_id == record.mlflow_experiment_id
    experiment = mlflow.get_experiment(record.mlflow_experiment_id)
    assert experiment is not None
    assert experiment.name == live_q1.EXPERIMENT_NAME


def record_prompt(platform: Platform) -> str:
    catalog = live_q1.slice_catalog(
        SLICE, CONTRACT, platform=platform, database=DATABASES[platform]
    )
    return live_q1.schema_prompt(catalog, platform=platform, latest_week=LATEST_WEEK)


def test_both_legs_share_one_store(store: Path) -> None:
    first = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    second = make_leg(Platform.SNOWFLAKE, [tool_call("run_sql"), text(ANSWER)])
    one = first.run(store, attempt_id="attempt-dbx")
    two = second.run(store, attempt_id="attempt-sf")
    assert one.comparison_id == two.comparison_id == "cmp-1"
    assert one.comparison_digest == two.comparison_digest
    assert one.attempt_id != two.attempt_id
    assert one.mlflow_experiment_id == two.mlflow_experiment_id
    assert one.prompt_revision == two.prompt_revision
    assert one.prompt_sha256 != two.prompt_sha256
    assert sorted(p.name for p in (store / "records").iterdir()) == [
        "databricks-attempt-dbx.json",
        "snowflake-attempt-sf.json",
    ]


def test_legs_with_different_latest_weeks_are_refused_at_claim(store: Path) -> None:
    """Both prompts must state the same latest week (answer 36)."""
    first = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    one = first.run(store, attempt_id="attempt-dbx")
    second = make_leg(Platform.SNOWFLAKE, [tool_call("run_sql"), text(ANSWER)])
    earlier = date(2026, 9, 18)
    with pytest.raises(ValueError, match="manifest"):
        second.run(
            store,
            attempt_id="attempt-sf",
            edit=lambda leg: replace(leg, latest_week=earlier),
        )
    assert second.gateway.bodies == []
    assert second.backend.executed == []
    assert sorted(p.name for p in (store / "records").iterdir()) == [
        f"databricks-{one.attempt_id}.json"
    ]


READER_APP = "11111111-2222-3333-4444-555555555555"


def test_backend_factories_match_the_declared_interfaces(store: Path) -> None:
    """Each leg opens its session through a factory shaped like DEMO.2/3's."""
    calls: list[tuple[object, ...]] = []
    legs = {p: make_leg(p, [tool_call("run_sql"), text(ANSWER)]) for p in DATABASES}

    def databricks(
        *,
        host: str,
        http_path: str,
        warehouse_id: str,
        catalog: str,
        reader_application_id: str,
    ) -> FakeBackend:
        calls.append((host, http_path, warehouse_id, catalog, reader_application_id))
        return legs[Platform.DATABRICKS].backend

    def snowflake(
        endpoint: SnowflakeEndpoint, role: Role, *, run_role: str | None = None
    ) -> FakeBackend:
        calls.append((endpoint, role, run_role))
        return legs[Platform.SNOWFLAKE].backend

    open_databricks: candidate.DatabricksBackendFactory = databricks
    open_snowflake: candidate.SnowflakeBackendFactory = snowflake
    endpoint = SnowflakeEndpoint("acct", "wh", "DEMO_Q1")

    def databricks_session() -> live_q1.DemoBackend:
        return open_databricks(
            host="h",
            http_path="/sql/1.0/warehouses/w",
            warehouse_id="w",
            catalog="demo_q1",
            reader_application_id=READER_APP,
        )

    def snowflake_session() -> live_q1.DemoBackend:
        return open_snowflake(
            endpoint, Role.MARKET_ACCESS, run_role="PHARMA_Q1_MARKET_ACCESS"
        )

    openers = {
        Platform.DATABRICKS: databricks_session,
        Platform.SNOWFLAKE: snowflake_session,
    }
    for platform, leg in legs.items():
        record = leg.run(
            store,
            f"attempt-{platform.value}",
            edit=partial(replace, open_backend=openers[platform]),
        )
        assert record.status == "answered"
        assert leg.log == ["open", "model", "execute", "model", "close"]
    assert calls == [
        ("h", "/sql/1.0/warehouses/w", "w", "demo_q1", READER_APP),
        (endpoint, Role.MARKET_ACCESS, "PHARMA_Q1_MARKET_ACCESS"),
    ]


def test_a_reused_attempt_id_is_refused(store: Path) -> None:
    make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)]).run(store)
    again = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(FileExistsError):
        again.run(store)
    assert again.backend.executed == []
    assert again.gateway.bodies == []


@pytest.mark.parametrize("platform", list(DATABASES))
def test_a_failed_query_is_not_retried(store: Path, platform: Platform) -> None:
    leg = make_leg(
        platform,
        [tool_call("run_sql"), tool_call("run_sql")],
        fail=SqlExecutionError("syntax error"),
    )
    record = leg.run(store)
    assert leg.backend.executed == [SQL]
    assert record.model_requests == 2
    assert record.status == "failed"
    assert record.answer is None
    (statement,) = record.statements
    assert statement.status == "failed"
    assert statement.error == "SqlExecutionError"
    assert leg.log[-1] == "close"


def test_an_answer_after_a_failed_query_is_kept(store: Path) -> None:
    leg = make_leg(
        Platform.SNOWFLAKE,
        [tool_call("run_sql"), text("The query failed.")],
        fail=SqlExecutionError("syntax error"),
    )
    record = leg.run(store)
    assert record.status == "answered"
    assert record.answer == "The query failed."
    assert [s.status for s in record.statements] == ["failed"]


@pytest.mark.parametrize(
    "invalid", ["DELETE FROM demo_q1.cmrcl.chnl", "SELECT 1; SELECT 2"]
)
def test_invalid_sql_then_a_second_request_sends_nothing(
    store: Path, invalid: str
) -> None:
    """The guard's refusal uses the one call: the follow-up run_sql never runs."""
    leg = make_leg(
        Platform.DATABRICKS, [tool_call("run_sql", sql=invalid), tool_call("run_sql")]
    )
    record = leg.run(store)
    assert leg.backend.executed == []
    assert leg.log == ["open", "model", "model", "close"]
    assert record.model_requests == 2
    assert record.status == "failed"
    assert record.answer is None
    (statement,) = record.statements
    assert (statement.sql, statement.status) == (invalid, "blocked")
    assert statement.statement_id is None


def test_two_tool_calls_in_one_turn_send_nothing(store: Path) -> None:
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql", "run_sql")])
    record = leg.run(store)
    assert leg.backend.executed == []
    assert record.status == "failed"
    assert record.model_requests == 1
    assert record.statements == ()


def test_a_discovery_tool_never_reaches_the_warehouse(store: Path) -> None:
    leg = make_leg(
        Platform.DATABRICKS, [tool_call("list_tables"), tool_call("describe_table")]
    )
    record = leg.run(store)
    assert leg.backend.executed == []
    assert record.status == "failed"
    assert record.model_requests == 2


def test_a_lost_query_reply_ends_the_attempt(store: Path) -> None:
    leg = make_leg(
        Platform.SNOWFLAKE,
        [tool_call("run_sql"), text(ANSWER)],
        fail=InfraError("connection reset"),
    )
    record = leg.run(store)
    assert record.status == "infra_error"
    assert leg.backend.executed == [SQL]
    assert record.model_requests == 1
    assert [s.status for s in record.statements] == ["failed"]


def test_a_lost_model_reply_is_not_resent(store: Path) -> None:
    leg = make_leg(Platform.DATABRICKS, [httpx.ConnectError("reset"), text(ANSWER)])
    record = leg.run(store)
    assert record.status == "infra_error"
    assert record.model_requests == 1
    assert len(leg.gateway.bodies) == 1
    assert leg.backend.executed == []
    assert (record.input_tokens, record.estimated_model_usd) == (None, None)


def test_a_failed_preflight_sends_nothing(store: Path) -> None:
    leg = make_leg(
        Platform.SNOWFLAKE,
        [tool_call("run_sql"), text(ANSWER)],
        fail_open=InfraError("secondary roles active"),
    )
    record = leg.run(store)
    assert leg.log == ["open", "close"]
    assert record.status == "infra_error"
    assert record.model_requests == 0
    assert record.trace_id is None
    assert record == saved(store, record)


@pytest.mark.parametrize("platform", list(DATABASES))
def test_another_open_failure_writes_a_record_then_raises(
    store: Path, platform: Platform
) -> None:
    """A classified connect failure is kept in the audit trail, not swallowed."""
    leg = make_leg(
        platform,
        [tool_call("run_sql"), text(ANSWER)],
        fail_open=SqlExecutionError("connect refused"),
    )
    with pytest.raises(SqlExecutionError, match="connect refused"):
        leg.run(store)
    assert leg.log == ["open", "close"]
    assert leg.gateway.bodies == []
    (path,) = (store / "records").iterdir()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    record = live_q1.LiveRecord.model_validate_json(path.read_bytes())
    assert record.platform == platform.value
    assert record.status == "failed"
    assert record.error == "SqlExecutionError"
    assert record.model_requests == 0
    assert record.statements == ()
    assert record.trace_id is None


def saved_json(store: Path, record: live_q1.LiveRecord) -> dict[str, Any]:
    path = store / "records" / f"{record.platform}-{record.attempt_id}.json"
    data: dict[str, Any] = json.loads(path.read_bytes())
    return data


@pytest.mark.parametrize("platform", list(DATABASES))
def test_matched_exception_rows_appear_in_the_saved_record(
    store: Path, platform: Platform
) -> None:
    """Every row a named exception passed is in the record, with its answer."""
    grant = AcceptedGrantRow(
        grantee="account users",
        privilege="USE_CATALOG",
        on_type="CATALOG",
        on_name="partner_demo_workspace_v2",
        answer="Q12 (a)",
    )
    endpoint = AcceptedEndpointRow(
        endpoint="databricks-claude-opus-5-5", level="CAN_QUERY", answer="Q13 (a2)"
    )
    databricks = platform is Platform.DATABRICKS
    scope = reader_scope_record(
        platform,
        [grant],
        [endpoint] if databricks else None,
        warehouses=[] if databricks else None,
        unity_catalog=UC_READ if databricks else None,
        hierarchy=None if databricks else HIERARCHY,
    )
    record = make_leg(platform, [tool_call("run_sql"), text(ANSWER)]).run(
        store, edit=partial(replace, reader_scope=scope)
    )
    assert record.status == "answered"
    assert saved(store, record).reader_scope == scope
    written = saved_json(store, record)["reader_scope"]
    assert written["accepted_grants"] == [
        {
            "grantee": "account users",
            "privilege": "USE_CATALOG",
            "on_type": "CATALOG",
            "on_name": "partner_demo_workspace_v2",
            "answer": "Q12 (a)",
            "inherited_from": None,
        }
    ]
    if platform is Platform.DATABRICKS:
        assert written["accepted_endpoints"] == [
            {
                "endpoint": "databricks-claude-opus-5-5",
                "level": "CAN_QUERY",
                "answer": "Q13 (a2)",
            }
        ]
        assert written["not_checked"] == list(DATABRICKS_NOT_CHECKED)
    else:
        assert written["accepted_endpoints"] == "not applicable"
        assert written["not_checked"] == []


@pytest.mark.parametrize("platform", list(DATABASES))
def test_no_matched_exception_reads_none_in_the_saved_record(
    store: Path, platform: Platform
) -> None:
    record = make_leg(platform, [tool_call("run_sql"), text(ANSWER)]).run(store)
    assert saved(store, record).reader_scope == SCOPES[platform]
    written = saved_json(store, record)["reader_scope"]
    assert written["accepted_grants"] == "none"
    if platform is Platform.DATABRICKS:
        assert written["accepted_endpoints"] == "none"
        assert written["not_checked"] == list(DATABRICKS_NOT_CHECKED)
    else:
        assert written["accepted_endpoints"] == "not applicable"
        assert written["not_checked"] == []


@pytest.mark.parametrize(
    ("platform", "scope"),
    [
        (Platform.DATABRICKS, SCOPES[Platform.SNOWFLAKE]),
        (Platform.SNOWFLAKE, SCOPES[Platform.DATABRICKS]),
        (
            Platform.DATABRICKS,
            SCOPES[Platform.DATABRICKS].model_copy(update={"not_checked": []}),
        ),
        (
            Platform.SNOWFLAKE,
            SCOPES[Platform.SNOWFLAKE].model_copy(
                update={"not_checked": list(DATABRICKS_NOT_CHECKED)}
            ),
        ),
        (
            Platform.DATABRICKS,
            SCOPES[Platform.DATABRICKS].model_copy(
                update={"accepted_warehouses": "not applicable"}
            ),
        ),
        (
            Platform.DATABRICKS,
            SCOPES[Platform.DATABRICKS].model_copy(
                update={"unity_catalog_read": "not applicable"}
            ),
        ),
        (
            Platform.SNOWFLAKE,
            SCOPES[Platform.SNOWFLAKE].model_copy(
                update={"accepted_warehouses": "none"}
            ),
        ),
        (
            Platform.SNOWFLAKE,
            SCOPES[Platform.SNOWFLAKE].model_copy(
                update={"unity_catalog_read": UC_READ}
            ),
        ),
        (
            Platform.DATABRICKS,
            SCOPES[Platform.DATABRICKS].model_copy(update={"hierarchy": HIERARCHY}),
        ),
        (
            Platform.SNOWFLAKE,
            SCOPES[Platform.SNOWFLAKE].model_copy(
                update={"hierarchy": "not applicable"}
            ),
        ),
    ],
)
def test_a_scope_record_that_does_not_fit_the_platform_is_refused(
    store: Path, platform: Platform, scope: ReaderScopeRecord
) -> None:
    leg = make_leg(platform, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(ValueError, match="reader scope"):
        leg.run(store, edit=partial(replace, reader_scope=scope))
    assert leg.log == []
    assert not (store / "records").exists()


def test_every_reader_scope_field_has_a_platform_rule() -> None:
    """A new ReaderScopeRecord field fails here until _check_scope covers it.

    accepted_grants fits both platforms. accepted_endpoints,
    accepted_warehouses, unity_catalog_read, not_checked and hierarchy have
    the platform rules in _check_scope, tested by the refusal cases above. Add the new
    field's rule and a refusal case, then its name here.
    """
    assert set(ReaderScopeRecord.model_fields) == {
        "accepted_grants",
        "accepted_endpoints",
        "accepted_warehouses",
        "unity_catalog_read",
        "not_checked",
        "hierarchy",
    }


def test_unknown_prices_give_no_estimate(store: Path) -> None:
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    record = leg.run(store, prices=None)
    assert record.input_tokens == 2000
    assert record.estimated_model_usd is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda leg: replace(leg, principal=Principal(Role.FIELD_SALES, "x")),
            "MARKET_ACCESS",
        ),
        (lambda leg: replace(leg, database="not valid"), "identifier"),
        (lambda leg: replace(leg, comparison_id="has space"), "comparison"),
        (lambda leg: replace(leg, latest_week=date(2026, 10, 2)), "latest week"),
    ],
)
def test_a_mismatched_leg_is_refused_before_any_send(
    store: Path,
    change: Callable[[live_q1.LiveLeg], live_q1.LiveLeg],
    message: str,
) -> None:
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(ValueError, match=message):
        leg.run(store, edit=change)
    assert leg.log == []


@pytest.mark.parametrize(
    ("platform", "longest"),
    [(Platform.DATABRICKS, 300.0), (Platform.SNOWFLAKE, 270.0)],
)
def test_the_gateway_timeout_must_fit_the_outer_timeout(
    store: Path, platform: Platform, longest: float
) -> None:
    """Timed steps at their limits leave the unbounded steps 180 of 900 s."""
    assert live_q1.timed_seconds(platform, longest) == 720
    refused = make_leg(platform, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(ValueError, match="900 s"):
        refused.run(store, settings=replace(SETTINGS, timeout_s=longest + 0.5))
    assert refused.log == []
    leg = make_leg(platform, [tool_call("run_sql"), text(ANSWER)])
    record = leg.run(store, "attempt-2", settings=replace(SETTINGS, timeout_s=longest))
    assert record.status == "answered"
    assert record.model.timeout_s == longest


def test_a_failed_trace_tag_keeps_the_saved_record(
    store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object) -> None:
        raise MlflowException("tag write failed")

    monkeypatch.setattr(mlflow.MlflowClient, "set_trace_tag", refuse)
    leg = make_leg(Platform.SNOWFLAKE, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(MlflowException, match="tag write failed"):
        leg.run(store)
    path = store / "records" / "snowflake-attempt-1.json"
    record = live_q1.LiveRecord.model_validate_json(path.read_bytes())
    assert record.status == "answered"
    assert record.model_requests == 2
    assert record.estimated_model_usd == pytest.approx(2000 * 4e-6 + 200 * 20e-6)
    assert record.trace_id is not None


def test_a_different_model_name_is_refused(store: Path) -> None:
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(ValueError, match="model"):
        leg.run(store, settings=replace(SETTINGS, model="system.ai.other"))
    assert leg.log == []


def test_a_shared_tracking_server_is_refused(
    store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "databricks")
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(ValueError, match="local"):
        leg.run(store)
    assert leg.log == []


def test_an_open_store_is_refused(store: Path) -> None:
    store.chmod(0o755)
    leg = make_leg(Platform.DATABRICKS, [tool_call("run_sql"), text(ANSWER)])
    with pytest.raises(ValueError, match="private"):
        leg.run(store)
    assert leg.log == []


def test_cli_live_takes_one_warehouse(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exit_info:
        candidate.main(["--live", "fabric", "--output-dir", str(tmp_path / "x")])
    assert exit_info.value.code == 2
