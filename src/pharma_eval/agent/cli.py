"""pharma-eval: the agent harness checks, and the run setup pharma-bench uses.

pharma-eval dry-run --results-dir /tmp/dry
pharma-eval gateway-check [--dry-run]
pharma-eval snowflake-preflight

dry-run runs one dev question on every arm with fakes. open_runner, the run setup of
pharma-bench run, requires only the settings and credentials the arms and questions
use (run_needs), and stops before any backend connects when the inputs differ from
the manifest. The model calls go through the Databricks AI Gateway, or to the
Anthropic API when harness.yaml llm.route is anthropic. run_main exits 2 on a config
error, a bad WAREHOUSE_SOURCE or a refused request, and 3 when a model call fails
for an infra reason.
gateway-check sends one message on that route, or prints the gateway one redacted.
snowflake-preflight checks the Snowflake roles, data, policies and catalog live.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import replace
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from pharma_eval.agent.arm_adapters import (
    configure_arm_d,
    configure_arm_s,
    neo4j_settings,
    neo_configured,
    neo_graph,
    neo_warehouse,
    refuse_instance_selector,
)
from pharma_eval.agent.arm_tools import ArmDeps, build_registry
from pharma_eval.agent.base_tools import BaseTools, TableCatalog
from pharma_eval.agent.cli_check import cmd_gateway_check, model_client
from pharma_eval.agent.cli_options import _build_parser
from pharma_eval.agent.config import (
    ArmConfig,
    HarnessConfig,
    Needs,
    Service,
    WarehouseSource,
    arm_services,
    load_arms_config,
    read_warehouse_source,
    refuse_unsupported_arms,
    require_env,
    require_environment,
    resolve_application_ids,
)
from pharma_eval.agent.config import load_harness_config as load_harness_config
from pharma_eval.agent.fakes import (
    DryRunGraph,
    DryRunLLM,
    FakeClock,
    FakeGenieClient,
    FakeSqlBackend,
    dry_run_catalog,
)
from pharma_eval.agent.genie import GenieAdapter, SdkGenieClient
from pharma_eval.agent.llm import LLMError, LLMRequestError
from pharma_eval.agent.manifest import check_manifest
from pharma_eval.agent.plan import Plan, RunSpec
from pharma_eval.agent.registry import ToolHandler, ToolRegistry
from pharma_eval.agent.runner import Runner
from pharma_eval.agent.sql_backends import databricks_backend
from pharma_eval.questions import (
    Question,
    QuestionSet,
    QuestionSetError,
    load_questions,
)
from pharma_eval.records import (
    CONTEXT_TOO_LONG,
    DATABRICKS_LAYER_ARMS,
    NEO4J_ARMS,
    SNOWFLAKE_LAYER_ARMS,
    Arm,
    RunRecord,
    read_runs,
)
from pharma_eval.sf.plan import deployed_snapshot
from pharma_eval.sf.preflight import cmd_snowflake_preflight
from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG
from pharma_eval.tools.preflight import check_databricks_governance
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import load_principals
from pharma_eval.warehouse.sql import SqlBackend, closing_backends, snowflake_backend
from pharma_eval.warehouse.sql_guard import semantic_fence
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.databricks.snapshot import DEPLOY_RECORD, DeployRecord
from pharma_semantic.neo4j.graph import Graph
from pharma_semantic.neo4j.snapshot import export as export_graph
from pharma_semantic.neo4j.tool_warehouse import Warehouse
from pharma_semantic.shared.cli_common import (
    DEFAULT_CONFIG,
    EXIT_CONFIG,
    EXIT_INFRA,
    EXIT_OK,
    load_settings,
)
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import EnvFileError
from pharma_settings.roles import Role

CONTRACT_CATALOG = Path("contracts/tables.json")


def table_catalog_path(
    harness: HarnessConfig, warehouse_source: WarehouseSource
) -> Path:
    """The table catalog the base tools read [snowflake.md step 3.3].

    A Snowflake run reads the Snowflake catalog when the harness names
    contracts/tables.json. Any other value is used as written.
    """
    path = Path(harness.table_catalog)
    if warehouse_source is WarehouseSource.SNOWFLAKE and path == CONTRACT_CATALOG:
        return SNOWFLAKE_CATALOG
    return path


def _registries(
    arms_cfg: dict[Arm, ArmConfig],
    arms: list[Arm],
    base: BaseTools,
    genie_handler: ToolHandler | None,
    semantic: SqlBackend | None = None,
) -> dict[Arm, ToolRegistry]:
    """One registry per arm, all on the same base tools and frozen comments.

    The arms policies.yaml fences get a run_sql that refuses the semantic layer,
    with the fence for the base backend's platform. semantic is arm S's backend,
    whose sessions can read the Snowflake layer. No other arm runs on it.
    """
    fence = semantic_fence(platform=base.backend.platform)
    plain = ArmDeps(base, genie_handler)
    fenced = ArmDeps(replace(base, fence=fence), genie_handler)
    deps = {a: fenced if a in fence.arms else plain for a in arms}
    if semantic is not None:
        layered = ArmDeps(replace(base, backend=semantic), genie_handler)
        deps |= {a: layered for a in arms if a in SNOWFLAKE_LAYER_ARMS}
    return {arm: build_registry(arms_cfg[arm], deps[arm]) for arm in arms}


class _LayerSnapshot(BaseModel, frozen=True, extra="ignore"):
    layer_snapshot: str = Field(pattern="^sha256:")


def _read_layer[M: BaseModel](path: Path, model: type[M], what: str) -> M:
    """The file as a model. The error names the file, never its content."""
    try:
        return model.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        why = exc.strerror if isinstance(exc, OSError) else exc.errors()[0]["msg"]
        raise ConfigError(f"cannot read {what} from {path}: {why}") from exc


def read_layer_snapshot(arms: list[Arm], governance_sql: Path) -> str:
    """Arm D's snapshot.json, in the layer whose sql/ holds governance_sql. The
    last live deploy of the whole plan must have recorded the same layer in
    deployed.json beside it."""
    if DATABRICKS_LAYER_ARMS.isdisjoint(arms):
        return "none"
    layer = governance_sql.parent.parent
    path = layer / "snapshot.json"
    compiled = _read_layer(path, _LayerSnapshot, "layer_snapshot").layer_snapshot
    record = layer / DEPLOY_RECORD
    if not record.is_file():
        raise ConfigError(
            f"No deploy has recorded a layer in {record}. Deploy the whole compiled "
            "layer with pharma-dbx deploy before arm D runs."
        )
    deployed = _read_layer(record, DeployRecord, "the deploy record").layer_snapshot
    if deployed != compiled:
        raise ConfigError(
            f"The deployed layer is {deployed} ({record}), not the compiled "
            f"{compiled} ({path}). Deploy this layer before arm D runs."
        )
    return compiled


def _load_question_file(path: Path, *, holdout: bool) -> QuestionSet:
    try:
        return load_questions(path, holdout=holdout)
    except QuestionSetError as exc:
        raise ConfigError(str(exc)) from exc


def load_question_sets(
    paths: list[Path], holdout_paths: list[Path]
) -> list[QuestionSet]:
    """The eval and holdout files. Each file's holdout flag must match its option."""
    sets = [_load_question_file(p, holdout=False) for p in paths]
    return sets + [_load_question_file(p, holdout=True) for p in holdout_paths]


def merge_question_sets(sets: list[QuestionSet]) -> tuple[str, list[Question]]:
    """Every question from the sets, for one interleaved batch."""
    as_ofs = {s.as_of for s in sets}
    if len(as_ofs) != 1:
        raise ConfigError(f"question files disagree on as_of: {sorted(as_ofs)}")
    questions = [q for s in sets for q in s.questions]
    counts = Counter(q.id for q in questions)
    if duplicates := sorted(i for i, n in counts.items() if n > 1):
        raise ConfigError(f"question ids appear in more than one file: {duplicates}")
    return as_ofs.pop(), questions


def run_needs(
    arms_cfg: Mapping[Arm, ArmConfig],
    arms: Iterable[Arm],
    roles: Iterable[Role],
    warehouse_source: WarehouseSource = WarehouseSource.DATABRICKS,
) -> Needs:
    """Every service the run setup connects to, with the roles it signs in as.

    Each arm runs every question, so its tools sign in as every question's role.
    The setup also connects at start-up: the governance guard reads Unity Catalog as
    every principal on every Databricks run, and arm N reads its catalog from Neo4j.
    The setup requires the AI Gateway settings on either llm.route. The gateway
    signs in as no role.
    On a Snowflake run the base tools sign in to Snowflake instead of the
    Databricks SQL warehouse.
    """
    question_roles = frozenset(roles)
    needs = defaultdict(frozenset[Role], {Service.AI_GATEWAY: frozenset[Role]()})
    for arm in arms:
        for service in arm_services(arms_cfg[arm]):
            needs[service] |= question_roles
        if arm in NEO4J_ARMS:
            needs[Service.NEO4J] |= question_roles
        if (
            arm in DATABRICKS_LAYER_ARMS
            or warehouse_source is WarehouseSource.DATABRICKS
        ):
            needs[Service.DATABRICKS_SQL] |= frozenset(Role)
    if warehouse_source is WarehouseSource.SNOWFLAKE and (
        sql_roles := needs.pop(Service.DATABRICKS_SQL, None)
    ):
        needs[Service.SNOWFLAKE] = sql_roles
    return dict(needs)


def genie_space_id(harness: HarnessConfig, warehouse_source: WarehouseSource) -> str:
    """The Genie space id the manifest records. A Snowflake run has no Genie
    space, so it records ""."""
    if warehouse_source is WarehouseSource.SNOWFLAKE:
        return ""
    return require_env(harness.databricks_env("genie_space_id_env"))


def print_record(record: RunRecord) -> None:
    end = CONTEXT_TOO_LONG if record.context_too_long else "ok"
    head = f"{record.run_id}: turns={record.model_turns} tools={record.tool_calls}"
    print(f"{head} cost=${record.cost_usd:.4f} {record.infra_error or end}", flush=True)


def _wire_neo(
    stack: ExitStack,
    arms: list[Arm],
    as_of: str,
    backend: SqlBackend,
    graph: Callable[[date | None, Warehouse], AbstractContextManager[Graph]],
) -> Graph | None:
    """Arm N's graph, with a warehouse on the run's SQL backend, for the live run
    and the dry run alike [dry-run-n rule 1, arms-wire rule 12]. It returns the
    graph, or None when the run has no arm N."""
    if NEO4J_ARMS.isdisjoint(arms):
        return None
    as_of_date = date.fromisoformat(as_of) if as_of else None
    return stack.enter_context(graph(as_of_date, neo_warehouse(backend)))


@contextmanager
def open_runner(
    plan: Plan,
    arms: list[Arm],
    questions: list[Question],
    as_of: str,
    warehouse_source: WarehouseSource = WarehouseSource.DATABRICKS,
) -> Iterator[Runner]:
    """The checks, then a Runner on the results root with its backends open.

    warehouse_source is the value run_main read once. It picks the arms that may
    run, the manifest it must match and the stamp on every record.
    """
    harness = load_harness_config(plan.harness)
    arms_cfg = load_arms_config(DEFAULT_CONFIG / "arms.yaml")
    refuse_unsupported_arms(arms_cfg, arms, warehouse_source)
    principals = load_principals(DEFAULT_CONFIG / "principals.yaml")
    catalog_path = table_catalog_path(harness, warehouse_source)
    if not catalog_path.exists():
        why = "run `pharma-knowledge contracts` to derive it from the C1 manifest"
        raise ConfigError(f"{catalog_path} does not exist; {why}")
    # The checks where each service is built stay as a backstop.
    needs = run_needs(arms_cfg, arms, (q.role for q in questions), warehouse_source)
    require_environment(needs, principals, harness)
    space = genie_space_id(harness, warehouse_source)
    manifest_hash = check_manifest(
        plan.manifest,
        harness,
        space,
        plan.holdout_dir,
        Path.cwd(),
        as_of=as_of,
        warehouse_source=warehouse_source,
    )
    dbx_roles = needs.get(Service.DATABRICKS_SQL, frozenset())
    dbx_roles |= needs.get(Service.GENIE, frozenset())
    principals = resolve_application_ids(principals, roles=dbx_roles)
    # One backend per run. It opens one connection per role on first use.
    dbx: SqlBackend
    if warehouse_source is WarehouseSource.SNOWFLAKE:
        dbx = snowflake_backend(harness.snowflake_endpoint())
    else:
        dbx = databricks_backend(harness.databricks_endpoint())
    # Everything after the backend opens runs inside the stack, so a failed check
    # or Databricks sign-in still closes the SQL connections.
    with ExitStack() as stack:
        stack.enter_context(closing_backends({dbx.platform: dbx}))
        genie_handler = None
        if Service.GENIE in needs:
            genie_url = f"https://{harness.databricks_host()}"
            genie_handler = GenieAdapter(
                space_id=space,
                client_for=lambda p: SdkGenieClient.for_principal(genie_url, p),
                settings=harness.genie,
            ).handler
        governance = Path(harness.governance_sql)
        if warehouse_source is WarehouseSource.DATABRICKS:
            # A table reload drops masks and row filters for every arm, so the
            # guard does not depend on which arms the run has.
            check_databricks_governance(dbx, principals.values(), governance)
        llm = model_client(harness, max_tokens=harness.max_tokens)
        if not DATABRICKS_LAYER_ARMS.isdisjoint(arms):
            configure_arm_d(dbx)
        layer_snapshot = read_layer_snapshot(arms, governance)
        semantic: SqlBackend | None = None
        if not SNOWFLAKE_LAYER_ARMS.isdisjoint(arms):
            names = SnowflakeNames.from_env()
            plan_dir = Path(harness.snowflake_plan_dir)
            layer_snapshot = deployed_snapshot(plan_dir, names.database)
            # Arm S alone runs on sessions that can read the layer.
            semantic = snowflake_backend(
                harness.snowflake_endpoint(), layer_reader=True
            )
            stack.enter_context(closing_backends({semantic.platform: semantic}))
            configure_arm_s(semantic, names)
        catalog = TableCatalog.load(catalog_path)
        base = BaseTools(catalog, dbx, harness.describe_sample_rows)
        live_graph = _wire_neo(
            stack, arms, as_of, dbx, lambda d, w: neo_graph(neo4j_settings(), d, w)
        )
        graph_snapshot = (
            "none"
            if live_graph is None
            else f"sha256:{export_graph(live_graph).sha256}"
        )
        yield Runner(
            results_dir=Path("eval/results"),
            harness=harness,
            arm_prompts={a: arms_cfg[a].prompt for a in arms},
            registries=_registries(arms_cfg, arms, base, genie_handler, semantic),
            principals=principals,
            llm=llm,
            as_of=as_of,
            manifest_hash=manifest_hash,
            layer_snapshot=layer_snapshot,
            graph_snapshot=graph_snapshot,
            warehouse_source=warehouse_source,
        )


def cmd_dry_run(args: argparse.Namespace) -> int:
    """Every arm on one dev question with fake clients. Validates the C4 output."""
    harness = load_harness_config(args.harness or args.config_dir / "harness.yaml")
    arms_cfg = load_arms_config(args.config_dir / "arms.yaml")
    principals = load_principals(args.config_dir / "principals.yaml")
    qset = _load_question_file(args.questions, holdout=False)
    arms = [Arm(a) for a in args.arms]
    clock = FakeClock()
    adapter = GenieAdapter(
        space_id="dry-run",
        client_for=lambda p: FakeGenieClient(polls_until_done=2),
        settings=harness.genie,
        sleep=clock.sleep,
        clock=clock,
    )
    fake_sql = FakeSqlBackend(platform=Platform.DATABRICKS)
    base = BaseTools(dry_run_catalog(), fake_sql, harness.describe_sample_rows)
    runner = Runner(
        results_dir=args.results_dir,
        harness=harness,
        arm_prompts={a: arms_cfg[a].prompt for a in arms},
        registries=_registries(arms_cfg, arms, base, adapter.handler),
        principals=principals,
        llm=DryRunLLM(),
        as_of=qset.as_of,
        arms_config=args.config_dir / "arms.yaml",
        manifest_hash="dry-run",
    )
    schedule = [RunSpec("dryrun", arm, qset.by_id(args.question_id), 1) for arm in arms]
    with ExitStack() as stack:
        graph = DryRunGraph()
        _wire_neo(
            stack, arms, qset.as_of, fake_sql, lambda d, w: neo_configured(graph, d, w)
        )
        runner.run_all(schedule, on_record=print_record)
    records = read_runs(runner.runs_path)
    by_arm = Counter(r.arm.value for r in records)
    print(f"validated {len(records)} C4 records in {runner.runs_path}: {dict(by_arm)}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    return _build_parser(cmd_dry_run, cmd_gateway_check, cmd_snowflake_preflight)


def main(argv: list[str] | None = None) -> int:
    return run_main("pharma-eval", build_parser(), argv)


def run_main(prog: str, parser: argparse.ArgumentParser, argv: list[str] | None) -> int:
    """Run argv's command, with one exit code and stderr line per failure kind."""
    load_settings(prog)
    try:
        refuse_instance_selector()
        # Read once here; each command finds it as args.warehouse_source.
        parser.set_defaults(warehouse_source=read_warehouse_source())
    except ConfigError as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, EnvFileError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except LLMRequestError as exc:
        print(f"model request refused: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except LLMError as exc:
        # The gateway or the network failed after the client's own retries. A
        # restart picks up where this one stopped.
        print(f"model call failed with an infra error: {exc}", file=sys.stderr)
        return EXIT_INFRA


if __name__ == "__main__":
    sys.exit(main())
