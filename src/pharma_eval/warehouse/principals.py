"""Role principals, credential configuration and application IDs."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from databricks.sdk import core
from databricks.sdk.clock import Clock
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from pharma_eval.warehouse.config import ConfigError, _load_yaml, normalize_host
from pharma_eval.warehouse.errors import error_text
from pharma_settings.resources import principal_name
from pharma_settings.roles import Role

DATABRICKS_HOST_ENV = "DATABRICKS_HOST"
# The databricks-sdk name of OAuth M2M, the oauth_service_principal strategy. With
# it set, the SDK uses only the client id and secret, even when the environment also
# holds DATABRICKS_CONFIG_PROFILE or DATABRICKS_TOKEN. Without it, the SDK refuses
# a config with more than one authorization method.
DATABRICKS_AUTH_TYPE = "oauth-m2m"
CREDENTIALS_HINT = (
    "Fill them in .env (see .env.sample). `uv run pharma-infra env migrate` copies "
    "keys from the old credential files."
)


def missing_credentials_error(
    names: Iterable[str], label: str = "credentials"
) -> ConfigError:
    """One error that lists every unset credential name. It never holds a value."""
    listed = ", ".join(dict.fromkeys(names))
    return ConfigError(f"{label} not set: {listed}. {CREDENTIALS_HINT}")


def _unset(keys: Iterable[str], env: Mapping[str, str]) -> list[str]:
    return [k for k in keys if not env.get(k, "").strip()]


def _env_values(keys: Sequence[str], env: Mapping[str, str] | None) -> list[str]:
    """The values of keys in env, os.environ by default, or one error naming the
    unset ones."""
    env = os.environ if env is None else env
    if missing := _unset(keys, env):
        raise missing_credentials_error(missing)
    return [env[k].strip() for k in keys]


@dataclass(frozen=True)
class DatabricksCredentials:
    """The env names of one role's Databricks service principal, for OAuth M2M."""

    client_id_key: str
    client_secret_key: str

    @property
    def keys(self) -> tuple[str, str]:
        return self.client_id_key, self.client_secret_key

    def client_id(self, env: Mapping[str, str] | None = None) -> str:
        """The service principal's application id. The secret is not read."""
        [client_id] = _env_values([self.client_id_key], env)
        return client_id

    def sdk_config(
        self,
        host_url: str | None = None,
        env: Mapping[str, str] | None = None,
        *,
        clock: Clock | None = None,
    ) -> core.Config:
        """A databricks.sdk Config that signs in as this principal with OAuth M2M.

        The host is DATABRICKS_HOST. host_url overrides it; the harness passes its
        normalized endpoint URL. clock, when given, is the clock the SDK's retry
        loop reads.
        """

        names = [*self.keys] if host_url else [*self.keys, DATABRICKS_HOST_ENV]
        client_id, client_secret, *host = _env_values(names, env)
        url = host_url or f"https://{normalize_host(host[0])}"
        try:
            return core.Config(
                host=url,
                client_id=client_id,
                client_secret=client_secret,
                auth_type=DATABRICKS_AUTH_TYPE,
                clock=clock,
            )
        except ValueError as exc:
            # The SDK masks secret attributes, but its config dump still names the
            # host and client id, so error_text drops the dump.
            raise ConfigError(
                f"Databricks config for {self.client_id_key}: {error_text(exc)}"
            ) from exc


@dataclass(frozen=True)
class SnowflakeSignIn:
    """The values one Snowflake connection opens with. role is set on every
    connect, never left to the user's default role."""

    user: str
    private_key_path: Path
    role: str


_Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SnowflakeCredentials(BaseModel):
    """The env names of one Snowflake sign-in with key pair auth, and its role.

    The role name is not a secret, so principals.yaml writes it out.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    user_key: _Name = Field(alias="user")
    private_key_path_key: _Name = Field(alias="private_key_path")
    role: _Name

    @property
    def keys(self) -> tuple[str, str]:
        return self.user_key, self.private_key_path_key

    def sign_in(self, env: Mapping[str, str] | None = None) -> SnowflakeSignIn:
        """The user and key path from env, os.environ by default, or one error
        naming every unset one. The key file is not read."""
        user, key_path = _env_values(self.keys, env)
        return SnowflakeSignIn(
            user=user, private_key_path=Path(key_path), role=self.role
        )


@dataclass(frozen=True)
class Principal:
    """The service principal a run uses for every tool call.

    name is the display name that infra creates. application_id is the OAuth client
    id of the role's Databricks service principal. system.query.history records it
    in executed_by for a service principal. It is resolved at startup.
    """

    role: Role
    name: str
    databricks: DatabricksCredentials | None = None
    snowflake: SnowflakeCredentials | None = None
    application_id: str | None = None

    @property
    def credential_keys(self) -> tuple[str, ...]:
        """The env names this principal signs in with. Never their values."""
        return self.databricks.keys if self.databricks is not None else ()


def _databricks(
    entry: Mapping[str, Any] | None, where: str
) -> DatabricksCredentials | None:
    if not entry:
        return None
    try:
        return DatabricksCredentials(
            client_id_key=str(entry["client_id"]),
            client_secret_key=str(entry["client_secret"]),
        )
    except (KeyError, TypeError) as exc:
        raise ConfigError(
            f"{where}: the databricks block needs client_id and client_secret"
        ) from exc


def _snowflake(entry: object, where: str) -> SnowflakeCredentials | None:
    if not entry:
        return None
    try:
        return SnowflakeCredentials.model_validate(entry)
    except ValidationError as exc:
        raise ConfigError(
            f"{where}: the snowflake block needs a non-empty user, private_key_path "
            "and role, and nothing else"
        ) from exc


def load_principals(path: Path) -> dict[Role, Principal]:
    """Load principals.yaml. It names env keys; secrets are read on use."""
    data = _load_yaml(path)
    principals: dict[Role, Principal] = {}
    for key, entry in data.get("principals", {}).items():
        role = Role(key)
        principals[role] = Principal(
            role=role,
            name=principal_name(role.value, str(entry["name"])),
            databricks=_databricks(entry.get("databricks"), f"{path} {key}"),
            snowflake=_snowflake(entry.get("snowflake"), f"{path} {key}"),
        )
    if missing := set(Role) - principals.keys():
        raise ConfigError(f"{path} has no principal for {sorted(missing)}")
    return principals


class _TopLevelEntry(BaseModel):
    """A sign-in outside principals: the auditor or the deployer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: _Name
    snowflake: Any


def _top_level(path: Path, key: str) -> tuple[str, SnowflakeCredentials]:
    data = _load_yaml(path)
    try:
        entry = _TopLevelEntry.model_validate(data.get(key))
    except ValidationError as exc:
        raise ConfigError(
            f"{path}: the {key} needs a name and a snowflake block"
        ) from exc
    if (creds := _snowflake(entry.snowflake, f"{path} {key}")) is None:
        raise ConfigError(f"{path} {key}: the snowflake block is empty")
    return entry.name, creds


def load_snowflake_auditor(path: Path) -> SnowflakeCredentials:
    """The auditor's Snowflake sign-in names from principals.yaml's top-level
    auditor key. The auditor is no benchmark Role."""
    return _top_level(path, "auditor")[1]


# The auditor and the deployer hold no benchmark role, but SqlBackend and its fakes
# take a Principal, whose role is required. The Snowflake backend signs in by name
# and the snowflake block only, so this role is never used.
AUDITOR_BORROWED_ROLE = Role.FIELD_SALES


def _top_level_principal(path: Path, key: str) -> Principal:
    name, creds = _top_level(path, key)
    return Principal(role=AUDITOR_BORROWED_ROLE, name=name, snowflake=creds)


def load_auditor_principal(path: Path) -> Principal:
    """The auditor as a Principal the Snowflake backend signs in as. Its role is
    AUDITOR_BORROWED_ROLE, which the backend never reads."""
    return _top_level_principal(path, "auditor")


def load_deployer_principal(path: Path) -> Principal:
    """The deployer as a Principal, for pharma-sf deploy alone. It owns the data
    tables, so it can change data and unset the policies. No arm or run path may
    load it. Its role is AUDITOR_BORROWED_ROLE, which the backend never reads."""
    return _top_level_principal(path, "deployer")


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

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> SnowflakeEndpoint:
        account, warehouse, database = _env_values(SNOWFLAKE_ENDPOINT_ENV, env)
        return cls(account, warehouse, database)


def check_snowflake_environment(principals: Iterable[Principal]) -> None:
    """Check the endpoint and only the personas used by this command."""
    keys = list(SNOWFLAKE_ENDPOINT_ENV)
    missing_blocks = []
    for principal in principals:
        if principal.snowflake is None:
            missing_blocks.append(f"{principal.name} for the Snowflake")
        else:
            keys.extend(principal.snowflake.keys)
    if missing_blocks:
        raise ConfigError(
            f"principals.yaml gives no credentials to {', '.join(missing_blocks)}"
        )
    if missing := _unset(keys, os.environ):
        raise missing_credentials_error(missing, label="environment variables")
