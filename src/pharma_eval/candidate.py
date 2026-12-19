"""Databricks run setup and an offline W demo with synthetic data and replies."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import subprocess  # noqa: TID251 - the code revision reads git's own output
import sys
import uuid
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
from pydantic import (
    BaseModel,
    ConfigDict,
    NonNegativeFloat,
    SecretStr,
    ValidationError,
    field_validator,
)
from snowflake.connector import errors as snowflake_errors

from pharma_eval.arms import ArmInputs, compose_arm
from pharma_eval.gateway import (
    GatewayRoute,
    bind_gateway_model,
    gateway_http_client,
    load_gateway_route,
)
from pharma_eval.graph import CandidateAgent, build_agent
from pharma_eval.prompts import user_message
from pharma_eval.tool_context import Arm, AttemptContext, terminal_stop, validate_arm
from pharma_eval.tools.preflight import check_databricks_governance
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    ACCEPTED_GRANTS,
    ACCEPTED_ROLES,
    METADATA_TIMEOUT_S,
    SHARED_WAREHOUSE,
    WAREHOUSE_PATH,
    EndpointPermissionRow,
    HierarchyGrants,
    OneAttemptClock,
    OneSubmission,
    ReaderGrants,
    ReaderIdentities,
    ReaderScope,
    SessionBackend,
    TableScope,
    WarehousePermissionRow,
    check_endpoint_permissions,
    check_hierarchy_grants,
    check_reader_grants,
    check_reader_warehouses,
    check_warehouse_permissions,
    databricks_demo_backend,
    pin_session_role,
    read_bench_warehouse_permissions,
    read_endpoint_permissions,
    read_hierarchy_grants,
    read_reader_grants,
    read_reader_identities,
    read_reader_warehouses,
    reader_scope_record,
    snowflake_demo_backend,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeCredentials,
    SnowflakeEndpoint,
    load_principals,
)
from pharma_eval.warehouse.sql import (
    DbApiConnection,
    QueryResult,
    SessionRenewalStop,
    SqlBackend,
    snowflake_connect,
)
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.shared.tool_contract import BASE_TOOLS, Platform
from pharma_settings import REPO_DIR
from pharma_settings.databricks_profiles import ProfileError, config_file, read_profile
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role, expected_run_roles

if TYPE_CHECKING:
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.config import Config
    from databricks.sdk.service.dashboards import GenieAPI

    from pharma_eval.evaluation.audit import AttemptAudit
    from pharma_eval.evaluation.databricks_history import DatabricksHistoryRow
    from pharma_eval.live_q1 import (
        CodeRevision,
        DemoBackend,
        LiveLeg,
        LiveModel,
        LiveRecord,
    )
    from pharma_eval.q1_slice import SliceManifest
    from pharma_eval.tool_context import AttemptResult
    from pharma_eval.warehouse.demo import ReaderScopeRecord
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


# Every Snowflake persona holds this reader. The live leg never runs as it.
SHARED_READER_ROLE = "PHARMA_DATA_READER"


class _LiveModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class DatabricksTarget(_LiveModel):
    """The demo warehouse and the four-table reader on Databricks.

    operator_profile names the Databricks CLI profile that reads the
    workspace-wide lists the reader checks need. Its host must be this host.
    """

    host: str
    warehouse_id: str
    catalog: str
    reader_application_id: str
    operator_profile: str

    @field_validator("warehouse_id")
    @classmethod
    def _not_shared(cls, value: str) -> str:
        if value == SHARED_WAREHOUSE:
            raise ValueError("the demo never runs on the shared warehouse")
        return value


class SnowflakeTarget(_LiveModel):
    """The Snowflake endpoint. run_role is the physical role the leg runs as.

    It has no default. The shared data reader is refused: the leg runs as its
    own four-table reader.
    """

    account: str
    warehouse: str
    database: str
    run_role: str

    @field_validator("run_role")
    @classmethod
    def _not_shared_reader(cls, value: str) -> str:
        if value.upper() == SHARED_READER_ROLE:
            raise ValueError(f"the demo never runs as {SHARED_READER_ROLE}")
        return value


class LivePrices(_LiveModel):
    """List prices in USD per million tokens, for the cost estimate."""

    input_usd_per_m: NonNegativeFloat
    output_usd_per_m: NonNegativeFloat


class LiveConfig(_LiveModel):
    """The live Q1 config: IDs and paths only, never secrets.

    Credentials come from the Databricks CLI profile and the env keys that the
    principals file names. Relative paths are read from the repository root.
    Every key is required except the two platform blocks. prices may be null
    in the file, but a live run refuses unpriced work.
    """

    comparison_id: str
    gateway_route: Path
    gateway_profile: str
    principals: Path
    slice_root: Path
    tables_contract: Path
    snowflake_catalog: Path
    questions: Path
    prices: LivePrices | None
    databricks: DatabricksTarget | None = None
    snowflake: SnowflakeTarget | None = None

    def path(self, value: Path) -> Path:
        return value if value.is_absolute() else REPO_DIR / value


def load_live_config(path: Path) -> LiveConfig:
    """Read the live config. A missing, unreadable or invalid file raises."""
    try:
        return LiveConfig.model_validate_json(path.read_bytes())
    except OSError as exc:
        raise ConfigError(f"Cannot read the live config {path}: {exc}") from exc
    except ValidationError as exc:
        raise ConfigError(f"Invalid live config {path}: {exc}") from exc


def cli_auth(route: GatewayRoute, profile: str, *, path: Path | None = None) -> Config:
    """Sign in to the Gateway workspace through the named Databricks CLI profile.

    The profile is read first, so a missing profile or one for another
    workspace fails before the SDK runs the CLI.
    """
    from databricks.sdk.config import Config  # noqa: PLC0415

    host = f"https://{route.workspace_host}"
    try:
        found = read_profile(path or config_file(), profile)
    except ProfileError as exc:
        raise ConfigError(f"Databricks profile {profile}: {exc}") from exc
    if (found.host or "").rstrip("/") != host:
        raise ConfigError(
            f"Databricks profile {profile} is for another workspace than the "
            "Gateway route"
        )
    return Config(host=host, profile=profile, auth_type="databricks-cli")


def code_revision(root: Path = REPO_DIR) -> CodeRevision:
    """The checked-out commit, whether the tree is clean, and the lock's hash."""
    from pharma_eval.live_q1 import CodeRevision  # noqa: PLC0415

    def git(*args: str) -> str:
        run = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if run.returncode:
            raise ConfigError(f"git {args[0]}: {run.stderr.strip()}")
        return run.stdout

    commit = git("rev-parse", "HEAD").strip()
    clean = not git("status", "--porcelain").strip()
    lock = hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest()
    return CodeRevision(commit=commit, clean=clean, lock_sha256=lock)


def verified_slice(
    root: Path, contract: Path, snowflake: Path
) -> tuple[SliceManifest, date]:
    """The frozen slice's record and last week, after q1_slice.verify accepts it."""
    from pharma_eval.q1_slice import verify  # noqa: PLC0415

    verified = verify(root, contract=contract, snowflake=snowflake)
    return verified.manifest, verified.latest_week()


@dataclass(frozen=True)
class DatabricksClients:
    """The reader's own client and the operator's, both with no retries."""

    reader: WorkspaceClient
    operator: WorkspaceClient


def databricks_clients(
    config: LiveConfig, *, path: Path | None = None
) -> DatabricksClients:
    """Sign in as the MARKET_ACCESS reader and as the operator's CLI profile.

    The operator profile is read first, so a missing profile or one for
    another workspace fails before any SDK call. Each client tries a call
    once.
    """
    from databricks.sdk import WorkspaceClient  # noqa: PLC0415
    from databricks.sdk.config import Config  # noqa: PLC0415

    from pharma_eval.live_q1 import ROLE  # noqa: PLC0415

    if (dbx := config.databricks) is None:
        raise ConfigError("The live config has no databricks block")
    url = f"https://{dbx.host}"
    profiles = path or config_file()
    try:
        found = read_profile(profiles, dbx.operator_profile)
    except ProfileError as exc:
        raise ConfigError(f"Databricks profile {dbx.operator_profile}: {exc}") from exc
    if (found.host or "").rstrip("/") != url:
        raise ConfigError(
            f"Databricks profile {dbx.operator_profile} is for another workspace "
            "than the demo warehouse"
        )
    principal = load_principals(config.path(config.principals))[ROLE]
    if (credentials := principal.databricks) is None:
        raise ConfigError(f"principal {principal.name} has no Databricks credentials")
    reader = credentials.sdk_config(url, clock=OneAttemptClock())
    operator = Config(
        host=url,
        profile=dbx.operator_profile,
        config_file=str(profiles),
        auth_type="databricks-cli",
        clock=OneAttemptClock(),
    )
    return DatabricksClients(
        reader=WorkspaceClient(config=reader), operator=WorkspaceClient(config=operator)
    )


@dataclass(frozen=True, kw_only=True)
class DatabricksReads:
    """The SLICE.4 reads on Databricks. Tests replace each with a fake."""

    clients: Callable[[LiveConfig], DatabricksClients] = databricks_clients
    identities: Callable[[WorkspaceClient, uuid.UUID], ReaderIdentities] = (
        read_reader_identities
    )
    grants: Callable[
        [WorkspaceClient, WorkspaceClient, ReaderScope, ReaderIdentities],
        ReaderGrants,
    ] = read_reader_grants
    endpoints: Callable[
        [WorkspaceClient, WorkspaceClient], list[EndpointPermissionRow]
    ] = read_endpoint_permissions
    warehouses: Callable[[WorkspaceClient, WorkspaceClient], list[str]] = (
        read_reader_warehouses
    )
    warehouse_acl: Callable[[WorkspaceClient, str], list[WarehousePermissionRow]] = (
        read_bench_warehouse_permissions
    )


READER_LOGIN_TIMEOUT_S = 30
"""The sign-in limit on the SLICE.4 Snowflake reader connection."""


def snowflake_reader_connect(
    credentials: SnowflakeCredentials, endpoint: SnowflakeEndpoint
) -> DbApiConnection:
    """The reader's own key-pair sign-in for the SLICE.4 read.

    A 390112 renewal request stops the session rather than resend a statement.
    """
    return snowflake_connect(
        credentials,
        endpoint,
        METADATA_TIMEOUT_S,
        stop_on_renewal=True,
        login_timeout=READER_LOGIN_TIMEOUT_S,
    )


class HierarchyRead(Protocol):
    """read_hierarchy_grants's shape."""

    def __call__(
        self, conn: DbApiConnection, *, scope: ReaderScope, reader: str
    ) -> HierarchyGrants: ...


@dataclass(frozen=True, kw_only=True)
class SnowflakeReads:
    """The SLICE.4 read on Snowflake. Tests replace each with a fake."""

    connect: Callable[[SnowflakeCredentials, SnowflakeEndpoint], DbApiConnection] = (
        snowflake_reader_connect
    )
    pin: Callable[[DbApiConnection, str], None] = pin_session_role
    hierarchy: HierarchyRead = read_hierarchy_grants


def reader_scope_checks(
    config: LiveConfig,
    platform: Platform,
    *,
    reads: DatabricksReads | None = None,
    snowflake_reads: SnowflakeReads | None = None,
) -> ReaderScopeRecord:
    """Run the SLICE.4 reader checks and give their record, or stop the leg.

    On Databricks: the reader's identities, its Unity Catalog grants, its
    serving endpoint levels, the warehouses it lists and the bench warehouse's
    access list, in that order. Each check raises before the next read. A
    read throttled with HTTP 429 stops as throttling, since no read is retried.
    On Snowflake: every grant that reaches the run role, read on the reader's
    own connection and checked with the shipped accepted rows.
    """
    if platform is Platform.SNOWFLAKE:
        return _snowflake_reader_scope(config, snowflake_reads or SnowflakeReads())
    if (dbx := config.databricks) is None:
        raise ConfigError("The live config has no databricks block")
    try:
        app_id = uuid.UUID(dbx.reader_application_id)
    except ValueError as exc:
        raise ConfigError(
            f"the reader application id {dbx.reader_application_id!r} is not a UUID"
        ) from exc
    try:
        return _databricks_reader_scope(config, app_id, reads or DatabricksReads())
    except Exception as exc:
        if _throttled(exc):
            raise InfraError(
                "a SLICE.4 Databricks read was throttled (HTTP 429) and is not "
                "retried; this is throttling, not a reader scope failure"
            ) from exc
        raise


def _throttled(exc: BaseException) -> bool:
    """A Databricks HTTP 429 anywhere in the exception's cause chain."""
    from databricks.sdk.errors import TooManyRequests  # noqa: PLC0415

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, TooManyRequests):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


def _databricks_reader_scope(
    config: LiveConfig, app_id: uuid.UUID, reads: DatabricksReads
) -> ReaderScopeRecord:
    if (dbx := config.databricks) is None:
        raise ConfigError("The live config has no databricks block")
    clients = reads.clients(config)
    identities = reads.identities(clients.reader, app_id)
    scope = ReaderScope.databricks(dbx.catalog)
    grants = reads.grants(clients.reader, clients.operator, scope, identities)
    accepted = check_reader_grants(scope, list(grants.rows))
    endpoints = check_endpoint_permissions(
        reads.endpoints(clients.reader, clients.operator)
    )
    warehouses = check_reader_warehouses(
        reads.warehouses(clients.reader, clients.operator), dbx.warehouse_id
    )
    check_warehouse_permissions(
        reads.warehouse_acl(clients.operator, dbx.warehouse_id),
        identities,
        dbx.warehouse_id,
    )
    return reader_scope_record(
        Platform.DATABRICKS,
        accepted,
        endpoints,
        warehouses=warehouses,
        unity_catalog=grants.read,
    )


def _snowflake_reader_scope(
    config: LiveConfig, reads: SnowflakeReads
) -> ReaderScopeRecord:
    """Ruling (a): connect as the run reader, pin, read, close, then check.

    The connection is the check's own, opened before the run signs in, and it
    is closed before the check runs, whatever the pin or the read raise.
    """
    if (target := config.snowflake) is None:
        raise ConfigError("The live config has no snowflake block")
    persona = Role.MARKET_ACCESS
    if target.run_role not in expected_run_roles(persona):
        allowed = ", ".join(sorted(expected_run_roles(persona)))
        raise ConfigError(
            f"the run role {target.run_role!r} is not one of {persona.value}'s: "
            f"{allowed}"
        )
    principal = load_principals(config.path(config.principals))[persona]
    if (credentials := principal.snowflake) is None:
        raise ConfigError(f"principal {principal.name} has no Snowflake credentials")
    if credentials.role != target.run_role:
        raise ConfigError(
            f"the {persona.value} principal signs in as {credentials.role}, "
            f"not the run role {target.run_role}"
        )
    endpoint = SnowflakeEndpoint(target.account, target.warehouse, target.database)
    try:
        names = SnowflakeNames(DEFAULT_NAMES, target.database.upper())
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    scope = ReaderScope.snowflake(endpoint, names)
    # Built here, raised after the except block, so the driver's error, whose
    # text can name the account, is in neither the cause nor the context.
    failed: InfraError | None = None
    try:
        conn = reads.connect(credentials, endpoint)
    except (snowflake_errors.Error, SessionRenewalStop) as exc:
        errno = getattr(exc, "errno", None)
        failed = InfraError(
            "the SLICE.4 Snowflake reader sign-in failed: "
            f"{type(exc).__name__} errno {errno}"
        )
    if failed is not None:
        raise failed
    try:
        reads.pin(conn, target.run_role)
        read = reads.hierarchy(conn, scope=scope, reader=target.run_role)
    finally:
        conn.close()
    record = check_hierarchy_grants(scope, read, ACCEPTED_GRANTS, ACCEPTED_ROLES)
    return reader_scope_record(
        Platform.SNOWFLAKE,
        record.accepted_grants,
        None,
        warehouses=None,
        unity_catalog=None,
        hierarchy=record,
    )


@dataclass(frozen=True, kw_only=True)
class LiveServices:
    """The live services --live opens. Tests replace each with a fake."""

    databricks: DatabricksBackendFactory = databricks_demo_backend
    snowflake: SnowflakeBackendFactory = snowflake_demo_backend
    gateway_auth: Callable[[GatewayRoute, str], Config] = cli_auth
    http_client: Callable[[float], httpx.Client] = gateway_http_client
    code: Callable[[], CodeRevision] = code_revision
    load_slice: Callable[[Path, Path, Path], tuple[SliceManifest, date]] = (
        verified_slice
    )
    reader_scope: Callable[[LiveConfig, Platform], ReaderScopeRecord] = (
        reader_scope_checks
    )
    """Runs the SLICE.4 reader checks before sign-in and gives their record."""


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


# Never inherit a remote tracker or exporter.
_TRACKING_PREFIXES = ("MLFLOW_", "LANGCHAIN_", "LANGSMITH_", "OTEL_", "OPENAI_")
# The offline demo also drops credentials. The live leg reads them from here.
_CREDENTIAL_PREFIXES = ("PHARMA_", "DATABRICKS_")


def _isolate(root: Path, prefixes: tuple[str, ...]) -> None:
    """Drop inherited settings and point MLflow at the store's tracking.db."""
    for key in tuple(os.environ):
        if key.startswith(prefixes):
            del os.environ[key]
    os.environ.update(
        MLFLOW_DISABLE_TELEMETRY="true",
        MLFLOW_ENABLE_OTLP_EXPORTER="false",
        MLFLOW_ENABLE_ASYNC_TRACE_LOGGING="false",
        MLFLOW_TRACKING_URI=f"sqlite:///{root}/tracking.db",
        LANGCHAIN_OPENAI_TCP_KEEPALIVE="0",
        LANGSMITH_TRACING="false",
    )


def _live_leg(
    config: LiveConfig, platform: Platform, services: LiveServices
) -> Callable[[LiveModel, CodeRevision, ReaderScopeRecord], LiveLeg]:
    """Read and check every local input of one leg, before any sign-in.

    Gives a binder that completes the leg once the model is bound. Only the
    chosen platform's session factory is used.
    """
    from pharma_eval import live_q1  # noqa: PLC0415
    from pharma_eval.questions import load_questions  # noqa: PLC0415
    from pharma_eval.snowflake_catalog import Catalog  # noqa: PLC0415

    principal = load_principals(config.path(config.principals))[live_q1.ROLE]
    question = load_questions(config.path(config.questions)).by_id(live_q1.CASE_ID)
    if question.role is not live_q1.ROLE:
        raise ConfigError(f"{live_q1.CASE_ID} is not a {live_q1.ROLE} question")
    contract = Catalog.model_validate_json(
        config.path(config.tables_contract).read_bytes()
    )
    slice_manifest, latest_week = services.load_slice(
        config.path(config.slice_root),
        config.path(config.tables_contract),
        config.path(config.snowflake_catalog),
    )
    opener: SessionOpener
    if platform is Platform.DATABRICKS:
        if (dbx := config.databricks) is None:
            raise ConfigError("The live config has no databricks block")
        database = dbx.catalog
        opener = databricks_opener(
            host=dbx.host,
            http_path=WAREHOUSE_PATH.format(dbx.warehouse_id),
            warehouse_id=dbx.warehouse_id,
            catalog=dbx.catalog,
            reader_application_id=dbx.reader_application_id,
            factory=services.databricks,
        )
    else:
        if (sf := config.snowflake) is None:
            raise ConfigError("The live config has no snowflake block")
        database = sf.database
        opener = snowflake_opener(
            SnowflakeEndpoint(sf.account, sf.warehouse, sf.database),
            run_role=sf.run_role,
            factory=services.snowflake,
        )

    def bind(
        model: LiveModel, code: CodeRevision, reader_scope: ReaderScopeRecord
    ) -> LiveLeg:
        return live_q1.LiveLeg(
            platform=platform,
            database=database,
            principal=principal,
            open_backend=opener,
            slice_manifest=slice_manifest,
            latest_week=latest_week,
            contract=contract,
            question=question.question,
            model=model,
            code=code,
            comparison_id=config.comparison_id,
            reader_scope=reader_scope,
        )

    return bind


def _run_live(
    root: Path, config: LiveConfig, platform: Platform, services: LiveServices
) -> LiveRecord:
    """Run one leg into the store. One platform, one attempt, no retries."""
    from pharma_eval import live_q1  # noqa: PLC0415

    prices = config.prices
    if prices is None:
        raise ConfigError("The live config has no prices. Unpriced work is skipped.")
    route = load_gateway_route(config.path(config.gateway_route))
    bind = _live_leg(config, platform, services)
    code = services.code()
    if not code.clean:
        raise ConfigError(
            "The working tree has changes. A live run needs a clean revision."
        )
    attempt_id = f"{config.comparison_id}-{platform.value}"
    if live_q1.record_path(root, platform, attempt_id).exists():
        raise FileExistsError(f"The {platform.value} leg already has a record")
    reader_scope = services.reader_scope(config, platform)
    root.mkdir(mode=0o700, exist_ok=True)
    with (root / "candidate.lock").open("a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        auth = services.gateway_auth(route, config.gateway_profile)
        with services.http_client(route.timeout_s) as client:
            model = live_q1.LiveModel(
                chat=bind_gateway_model(
                    route.settings(), auth=auth, http_client=client
                ),
                settings=route.settings(),
                digest=route.digest(),
                served_revision=route.served_revision,
                prices=live_q1.TokenPrices(
                    prices.input_usd_per_m, prices.output_usd_per_m
                ),
            )
            return live_q1.run_leg(
                bind(model, code, reader_scope),
                store=root,
                run_id=attempt_id,
                attempt_id=attempt_id,
            )


def _live_main(
    parser: argparse.ArgumentParser, args: argparse.Namespace, services: LiveServices
) -> int:
    """The --live path: refuse before the store exists, then run one leg."""
    if args.live_config is None or args.section is not None:
        parser.error("--live needs --live-config and takes no --section")
    platform = Platform(args.live)
    try:
        config = load_live_config(args.live_config)
    except ConfigError as exc:
        parser.error(str(exc))
    if getattr(config, platform.value) is None:
        parser.error(f"The live config has no {platform.value} block")
    root = args.output_dir.resolve()
    _isolate(root, _TRACKING_PREFIXES)
    with redirect_stdout(sys.stderr):
        try:
            record = _run_live(root, config, platform, services)
        except BlockingIOError:
            parser.error("The store is busy. Wait for the other leg to finish.")
        except (OSError, ValueError, KeyError) as exc:
            parser.error(f"Live leg refused ({type(exc).__name__}): {exc}")
        except InfraError as exc:
            parser.error(f"Live leg stopped ({type(exc).__name__}): {exc}")
    from pharma_eval.live_q1 import record_path  # noqa: PLC0415

    result = {
        "platform": record.platform,
        "status": record.status,
        "record": str(record_path(root, platform, record.attempt_id)),
        "trace_id": record.trace_id,
    }
    sys.stdout.write(json.dumps(result) + "\n")
    return 0 if record.status == "answered" else 1


def main(
    argv: list[str] | None = None, *, live_services: LiveServices | None = None
) -> int:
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
    parser.add_argument(
        "--live-config",
        type=Path,
        help="The live Q1 JSON config. See eval/config/q1-live.example.json.",
    )
    args = parser.parse_args(argv)
    if args.live is not None:
        return _live_main(parser, args, live_services or LiveServices())
    if args.live_config is not None:
        parser.error("--live-config needs --live")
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
    # Dedicated offline CLI process with no credentials.
    _isolate(root, _TRACKING_PREFIXES + _CREDENTIAL_PREFIXES)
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
