"""Harness, arm and principal configuration from eval/config/*.yaml."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any

from pharma_eval.agent.config_common import ConfigError as ConfigError
from pharma_eval.agent.config_common import _load_yaml
from pharma_eval.agent.config_common import normalize_host as normalize_host
from pharma_eval.agent.config_common import require_env as require_env
from pharma_eval.agent.principals import DATABRICKS_AUTH_TYPE as DATABRICKS_AUTH_TYPE
from pharma_eval.agent.principals import DatabricksCredentials as DatabricksCredentials
from pharma_eval.agent.principals import Principal as Principal
from pharma_eval.agent.principals import (
    SnowflakeCredentials as SnowflakeCredentials,
)
from pharma_eval.agent.principals import SnowflakeSignIn as SnowflakeSignIn
from pharma_eval.agent.principals import _env_values, _unset
from pharma_eval.agent.principals import load_principals as load_principals
from pharma_eval.agent.principals import (
    load_snowflake_auditor as load_snowflake_auditor,
)
from pharma_eval.agent.principals import (
    missing_credentials_error as missing_credentials_error,
)
from pharma_eval.agent.principals import (
    resolve_application_ids as resolve_application_ids,
)
from pharma_eval.records import Arm, Role


class Service(StrEnum):
    """A service a run connects to. Each one signs in with its own keys."""

    DATABRICKS_SQL = "Databricks SQL warehouse"
    GENIE = "Genie"
    NEO4J = "Neo4j"
    AI_GATEWAY = "Databricks AI Gateway"
    SNOWFLAKE = "Snowflake"


class WarehouseSource(StrEnum):
    """The warehouse where the agent's SQL runs for a whole run."""

    DATABRICKS = "databricks"
    SNOWFLAKE = "snowflake"


WAREHOUSE_SOURCE_ENV = "WAREHOUSE_SOURCE"


def read_warehouse_source(env: Mapping[str, str] | None = None) -> WarehouseSource:
    """WAREHOUSE_SOURCE as a WarehouseSource. Unset or empty gives databricks.

    Any other value than the allowed ones is a ConfigError naming the variable
    and the allowed values, never matched loosely.
    """
    env = os.environ if env is None else env
    if not (value := env.get(WAREHOUSE_SOURCE_ENV)):
        return WarehouseSource.DATABRICKS
    try:
        return WarehouseSource(value)
    except ValueError:
        allowed = " or ".join(s.value for s in WarehouseSource)
        raise ConfigError(
            f"{WAREHOUSE_SOURCE_ENV} must be {allowed}, got {value!r}"
        ) from None


NEO4J_KEYS = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")
"""The variables pharma_semantic.neo4j.config.Neo4jSettings.from_env requires."""

EnvRequirement = tuple[str, ...]
"""Environment variable names of which at least one must be set. Most hold one."""


LONG_PROMPT_TOKENS = 100_000
"""A call whose prompt is longer is priced on the long_context card, if any."""


@dataclass(frozen=True)
class Prices:
    """USD per million tokens."""

    input: float = 4.0
    output: float = 20.0
    cache_read: float = 0.20
    cache_write: float = 5.0
    long_context: Prices | None = None

    def for_prompt(self, tokens: int) -> Prices:
        """The card for a call whose prompt holds this many input tokens."""
        if self.long_context is not None and tokens > LONG_PROMPT_TOKENS:
            return self.long_context
        return self


class LLMRoute(StrEnum):
    """Where the model calls go: the Databricks AI Gateway or the Anthropic API."""

    GATEWAY = "gateway"
    ANTHROPIC = "anthropic"


@dataclass(frozen=True)
class LLMSettings:
    """Where the model calls go. endpoint is the model name the Databricks AI
    Gateway serves. The anthropic route sends harness.yaml model instead, which the
    results record on both routes."""

    endpoint: str = "system.ai.claude-opus-5-5"
    route: LLMRoute = LLMRoute.GATEWAY


def _llm_settings(data: Mapping[str, Any]) -> LLMSettings:
    settings = dict(data)
    try:
        route = LLMRoute(settings.pop("route", LLMRoute.GATEWAY))
    except ValueError as exc:
        raise ConfigError(f"llm.route must be gateway or anthropic: {exc}") from exc
    return LLMSettings(route=route, **settings)


@dataclass(frozen=True)
class GenieSettings:
    timeout_s: float = 180.0
    poll_initial_s: float = 1.0
    poll_max_s: float = 10.0
    poll_backoff: float = 2.0


WAREHOUSE_HTTP_PATH = "/sql/1.0/warehouses/{}"


@dataclass(frozen=True)
class DatabricksEndpoint:
    """The workspace host and SQL warehouse path, normalized once."""

    host: str
    http_path: str

    @property
    def url(self) -> str:
        return f"https://{self.host}"


# The env names a Snowflake run's account, warehouse and database are read from.
SNOWFLAKE_ENDPOINT_ENV = (
    "SNOWFLAKE_ACCOUNT",
    "SNOWFLAKE_WAREHOUSE",
    "SNOWFLAKE_DATABASE",
)


@dataclass(frozen=True)
class SnowflakeEndpoint:
    """The account identifier, virtual warehouse and database a run queries."""

    account: str
    warehouse: str
    database: str


DEPLOYED_GOVERNANCE_SQL = "data/semantic/databricks/sql/40_governance.sql"
SNOWFLAKE_PLAN_DIR = "runs-local/snowflake-layer"  # git-ignored

# The env names harness.yaml's databricks block may override.
DATABRICKS_ENV_DEFAULTS = MappingProxyType(
    {
        "host_env": "DATABRICKS_HOST",
        "http_path_env": "DATABRICKS_HTTP_PATH",
        "warehouse_id_env": "DATABRICKS_WAREHOUSE_ID",
        "genie_space_id_env": "PHARMA_GENIE_SPACE_ID",
    }
)
# The operator's profile in ~/.databrickscfg. The model calls sign in to the AI
# Gateway with it.
DATABRICKS_PROFILE_ENV = "DATABRICKS_CONFIG_PROFILE"


@dataclass(frozen=True)
class HarnessConfig:
    """Settings shared by every arm."""

    model: str = "claude-opus-5-5"
    effort: str = "high"
    max_turns: int = 25
    max_tokens: int = 16000
    thinking_display: str = "summarized"
    llm: LLMSettings = field(default_factory=LLMSettings)
    prices: Prices = field(default_factory=Prices)
    # How many times the prices a call is billed. The prices are list prices. The
    # spend caps count cost_usd times this, so they count the bill.
    billed_multiplier: float = 1.0
    databricks: dict[str, str] = field(default_factory=dict)
    table_catalog: str = "contracts/tables.json"
    describe_sample_rows: int = 3
    # The deployed compile's governance, which the arm D guard checks.
    governance_sql: str = DEPLOYED_GOVERNANCE_SQL
    # The plan directory pharma-sf deploy ran, whose snapshot.json arm S checks.
    snowflake_plan_dir: str = SNOWFLAKE_PLAN_DIR
    genie: GenieSettings = field(default_factory=GenieSettings)
    # Extra attempts for a run that ends with an infra error. See runner.
    infra_retries: int = 2

    def databricks_env(self, key: str) -> str:
        """The env name in harness.yaml's databricks block, or its default."""
        return str(self.databricks.get(key, DATABRICKS_ENV_DEFAULTS[key]))

    def endpoint_env(self, service: Service) -> tuple[EnvRequirement, ...]:
        """The env names a service's endpoint is read from, without credentials.

        Neo4j reads its URI with its credentials, so it has none here.
        """
        name = self.databricks_env
        host = (name("host_env"),)
        match service:
            case Service.DATABRICKS_SQL:
                return host, (name("http_path_env"), name("warehouse_id_env"))
            case Service.GENIE:
                return host, (name("genie_space_id_env"),)
            case Service.NEO4J:
                return ()
            case Service.AI_GATEWAY:
                return (host,)
            case Service.SNOWFLAKE:
                return tuple((key,) for key in SNOWFLAKE_ENDPOINT_ENV)

    def databricks_host(self, env: Mapping[str, str] | None = None) -> str:
        """The bare workspace host from host_env, which may be a host or a URL."""
        env = os.environ if env is None else env
        host_env = self.databricks_env("host_env")
        if not (host := env.get(host_env)):
            raise ConfigError(f"environment variable {host_env} is not set")
        return normalize_host(host)

    def databricks_endpoint(
        self, env: Mapping[str, str] | None = None
    ) -> DatabricksEndpoint:
        """The host comes from host_env and may be a bare host or a URL.

        The HTTP path comes from http_path_env. When that is unset, it is built from
        warehouse_id_env as /sql/1.0/warehouses/<id>.
        """
        env = os.environ if env is None else env
        host = self.databricks_host(env)
        path_env = self.databricks_env("http_path_env")
        id_env = self.databricks_env("warehouse_id_env")
        if not (http_path := env.get(path_env)):
            if not (warehouse_id := env.get(id_env)):
                raise ConfigError(f"set {path_env} or {id_env}")
            http_path = WAREHOUSE_HTTP_PATH.format(warehouse_id.strip())
        return DatabricksEndpoint(host=host, http_path=http_path)

    def snowflake_endpoint(
        self, env: Mapping[str, str] | None = None
    ) -> SnowflakeEndpoint:
        """The endpoint from the SNOWFLAKE_* names, or one error naming every
        unset one."""
        account, warehouse, database = _env_values(SNOWFLAKE_ENDPOINT_ENV, env)
        return SnowflakeEndpoint(account, warehouse, database)


def _retries(value: Any) -> int:
    retries = int(value)
    if retries < 0:
        raise ConfigError(f"infra_retries must be 0 or more, got {retries}")
    return retries


def _billed_multiplier(value: Any) -> float:
    try:
        multiplier = float(value)
    except (TypeError, ValueError):
        raise ConfigError(
            f"billed_multiplier must be a number, got {value!r}"
        ) from None
    if not 0 < multiplier < float("inf"):
        raise ConfigError(f"billed_multiplier must be above 0, got {value!r}")
    return multiplier


def load_harness_config(path: Path) -> HarnessConfig:
    data = _load_yaml(path)
    prices = dict(data.get("prices", {}))
    long = prices.pop("long_context", None)
    return HarnessConfig(
        model=str(data.get("model", "claude-opus-5-5")),
        effort=str(data.get("effort", "high")),
        max_turns=int(data.get("max_turns", 25)),
        max_tokens=int(data.get("max_tokens", 16000)),
        thinking_display=str(data.get("thinking_display", "summarized")),
        llm=_llm_settings(data.get("llm", {})),
        prices=Prices(**prices, long_context=None if long is None else Prices(**long)),
        billed_multiplier=_billed_multiplier(data.get("billed_multiplier", 1.0)),
        databricks=dict(data.get("databricks", {})),
        table_catalog=str(data.get("table_catalog", "contracts/tables.json")),
        describe_sample_rows=int(data.get("describe_sample_rows", 3)),
        governance_sql=str(data.get("governance_sql", DEPLOYED_GOVERNANCE_SQL)),
        snowflake_plan_dir=str(data.get("snowflake_plan_dir", SNOWFLAKE_PLAN_DIR)),
        genie=GenieSettings(**data.get("genie", {})),
        infra_retries=_retries(data.get("infra_retries", 2)),
    )


@dataclass(frozen=True)
class ArmToolConfig:
    name: str
    impl: str
    mirrors: str | None = None


@dataclass(frozen=True)
class ArmConfig:
    arm: Arm
    prompt: str
    tools: tuple[ArmToolConfig, ...] = ()
    base_tools: bool = True
    """Whether the arm gets list_tables, describe_table and run_sql. G does not."""
    platforms: frozenset[WarehouseSource] = frozenset({WarehouseSource.DATABRICKS})
    """The warehouses the arm runs on. arms.yaml must set it for every arm."""


_ARM_KEYS = frozenset({"prompt", "tools", "base_tools", "platforms"})
_TOOL_KEYS = frozenset({"name", "impl", "mirrors"})
_GENIE_PROMPT = "genie"
"""The prompt of the arm with no base tools, G (contract M3)."""


def _platforms(key: str, path: Path, value: Any) -> frozenset[WarehouseSource]:
    allowed = ", ".join(s.value for s in WarehouseSource)
    if not isinstance(value, list) or not value:
        why = f"platforms must be a list of {allowed}"
        raise ConfigError(f"arm {key} in {path}: {why}, got {value!r}")
    try:
        return frozenset(WarehouseSource(v) for v in value)
    except ValueError:
        bad = next(v for v in value if v not in list(WarehouseSource))
        why = f"unknown platform {bad!r}, expected {allowed}"
        raise ConfigError(f"arm {key} in {path}: {why}") from None


def load_arms_config(path: Path) -> dict[Arm, ArmConfig]:
    data = _load_yaml(path)
    arms: dict[Arm, ArmConfig] = {}
    for key, entry in data.get("arms", {}).items():
        try:
            arm = Arm(key)
        except ValueError as exc:
            raise ConfigError(f"unknown arm {key!r} in {path}") from exc
        tool_entries = entry.get("tools") or ()
        for keys, known in [
            (entry, _ARM_KEYS),
            *((t, _TOOL_KEYS) for t in tool_entries),
        ]:
            if extra := sorted(set(keys) - known):
                raise ConfigError(f"arm {key} in {path}: unknown key {extra[0]!r}")
        tools = tuple(
            ArmToolConfig(str(t["name"]), str(t["impl"]), t.get("mirrors"))
            for t in tool_entries
        )
        base_tools = entry.get("base_tools", True)
        if not isinstance(base_tools, bool):
            raise ConfigError(f"arm {key} in {path}: base_tools must be true or false")
        prompt = str(entry["prompt"])
        if (prompt == _GENIE_PROMPT) == base_tools:
            raise ConfigError(
                f"arm {key} in {path}: prompt genie and base_tools false go together"
            )
        if "platforms" not in entry:
            raise ConfigError(f"arm {key} in {path}: platforms is required")
        platforms = _platforms(key, path, entry["platforms"])
        arms[arm] = ArmConfig(arm, prompt, tools, base_tools, platforms)
    return arms


def refuse_unsupported_arms(
    arms_cfg: Mapping[Arm, ArmConfig], arms: Iterable[Arm], source: WarehouseSource
) -> None:
    """Stop when an asked arm does not list the run's warehouse in arms.yaml."""
    if refused := [a.value for a in arms if source not in arms_cfg[a].platforms]:
        why = f"arms.yaml lists no {source} platform for them"
        raise ConfigError(f"arm {', '.join(refused)} cannot run on {source}: {why}")


Needs = Mapping[Service, frozenset[Role]]
"""Each service a run connects to, with the roles whose principals it signs in as.
Neo4j signs in with NEO4J_* and the AI Gateway with DATABRICKS_CONFIG_PROFILE,
whatever the role."""

TOOL_IMPL_SERVICES: Mapping[str, frozenset[Service]] = MappingProxyType(
    {
        "stub": frozenset(),
        # pharma_eval.agent.genie: SdkGenieClient signs in as the run's principal.
        "genie": frozenset({Service.GENIE}),
        # The uc_ tools run SQL on the Databricks backend; see configure_arm_d.
        "py:pharma_semantic.databricks.tools:tool_handler": frozenset(
            {Service.DATABRICKS_SQL}
        ),
        "py:pharma_eval.agent.arm_adapters:neo_tool": frozenset({Service.NEO4J}),
        # The sf_ tools run SQL on the Snowflake backend; run_needs renames the
        # service on a Snowflake run.
        "py:pharma_eval.agent.sf_tools:tool_handler": frozenset(
            {Service.DATABRICKS_SQL}
        ),
    }
)
"""The services each tool impl in arms.yaml connects to. An impl missing here
stops the run, so a new impl cannot skip the credential check."""


def arm_services(arm: ArmConfig) -> frozenset[Service]:
    """The services an arm's tools connect to: its base tools, if it has them,
    which run on the Databricks SQL warehouse, and its own tools."""
    services = {Service.DATABRICKS_SQL} if arm.base_tools else set()
    for tool in arm.tools:
        try:
            services |= TOOL_IMPL_SERVICES[tool.impl]
        except KeyError as exc:
            raise ConfigError(
                f"arm {arm.arm} tool {tool.name}: impl {tool.impl!r} has no entry "
                "in TOOL_IMPL_SERVICES, so its credentials cannot be checked"
            ) from exc
    return frozenset(services)


def needed_env(
    needs: Needs, principals: Mapping[Role, Principal], harness: HarnessConfig
) -> list[EnvRequirement]:
    """The env names the needed services connect with, in a stable order: each
    service's endpoint, then its sign-in keys.

    A needed role whose principal has no block for the service's warehouse is a
    ConfigError. Snowflake signs in with each role's snowflake block, the
    Databricks services with its databricks block. The auditor's names are not
    asked for. The AI Gateway signs in as the operator's Databricks profile.
    """
    required: list[EnvRequirement] = []
    no_block: list[str] = []
    for service in Service:
        if service not in needs:
            continue
        required += harness.endpoint_env(service)
        if service is Service.NEO4J:
            required += [(key,) for key in NEO4J_KEYS]
            continue
        if service is Service.AI_GATEWAY:
            required.append((DATABRICKS_PROFILE_ENV,))
            continue
        for role in (r for r in Role if r in needs[service]):
            principal = principals[role]
            creds: DatabricksCredentials | SnowflakeCredentials | None = (
                principal.snowflake
                if service is Service.SNOWFLAKE
                else principal.databricks
            )
            if creds is None:
                no_block.append(f"{principal.name} for the {service}")
            else:
                required += [(key,) for key in creds.keys]
    if no_block:
        raise ConfigError(
            f"principals.yaml gives no credentials to {', '.join(no_block)}"
        )
    return list(dict.fromkeys(required))


def require_environment(
    needs: Needs,
    principals: Mapping[Role, Principal],
    harness: HarnessConfig,
    env: Mapping[str, str] | None = None,
) -> None:
    """Raise one ConfigError that names every unset variable the needed services
    connect with, endpoints and credentials alike. It never holds a value.

    Services the run does not connect to are not checked. A requirement that any
    of several names meets is listed as "A or B".
    """
    env = os.environ if env is None else env
    missing = [
        " or ".join(names)
        for names in needed_env(needs, principals, harness)
        if len(_unset(names, env)) == len(names)
    ]
    if missing:
        raise missing_credentials_error(missing, label="environment variables")
