"""Databricks Gateway profile authentication and SDK transport."""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Generator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx2

from pharma_eval.agent.config import DATABRICKS_PROFILE_ENV, HarnessConfig
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import is_infra_failure
from pharma_settings.databricks_profiles import (
    DatabricksProfile,
    ProfileError,
    config_file,
    read_profile,
)

AI_GATEWAY_PATH = "/ai-gateway/anthropic"

# The SDK needs an API key of its own to build a request. DatabricksTokenAuth
# replaces it with the Databricks token on every attempt. Passing it also stops the
# SDK from reading ANTHROPIC_API_KEY or an Anthropic credentials file.
UNUSED_API_KEY = "unused"

# Headers the Anthropic SDK adds to every request when it builds a client. A
# coding-agent shell can set it, and the runs must not carry its headers.
SDK_HEADERS_ENV = "ANTHROPIC_CUSTOM_HEADERS"

# The gateway signs in with the operator's `databricks auth login` profile only.
# Naming the auth type stops the SDK from taking DATABRICKS_TOKEN,
# DATABRICKS_CLIENT_ID and DATABRICKS_CLIENT_SECRET, or DATABRICKS_AUTH_TYPE, from
# the shell ahead of the profile.
GATEWAY_AUTH_TYPE = "databricks-cli"
# The CLI the SDK runs for a token. The env var wins over the profile's
# databricks_cli_path, and the CLI on PATH is the fallback.
DATABRICKS_CLI_PATH_ENV = "DATABRICKS_CLI_PATH"
DATABRICKS_CLI = "databricks"
# Go's text when a host name does not resolve: a wrong host, or no DNS at all.
UNKNOWN_HOST = "no such host"

_log = logging.getLogger("pharma_eval.agent.llm")


class GatewayAuthError(Exception):
    """Getting a Databricks token for a gateway request failed."""


class DatabricksTokenAuth(httpx2.Auth):
    """Signs each HTTP attempt with a fresh token from a Databricks SDK config.

    The SDK config caches the token and refreshes it before it expires, so a long
    batch never sends an expired token. A sign-in failure raises GatewayAuthError.
    The Anthropic SDK wraps it in APIConnectionError and retries it like a network
    error. AnthropicMessagesClient then reads the cause to tell a lost network from
    a bad profile.
    """

    def __init__(self, config: Any, profile: str) -> None:
        self._config = config
        self.profile = profile

    def token_headers(self) -> dict[str, str]:
        try:
            return dict(self._config.authenticate())
        except (ValueError, OSError, RuntimeError) as exc:
            # DatabricksError and the requests errors are OSErrors. The SDK raises
            # ValueError for a profile it cannot use.
            raise GatewayAuthError(
                f"Databricks sign-in with profile {self.profile} failed: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

    def auth_flow(
        self, request: httpx2.Request
    ) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers.update(self.token_headers())
        yield request


def _bare_host(host: str) -> str:
    """A host name without scheme, port, path, query or trailing dot, in lower case."""
    text = host.strip()
    if "://" not in text:
        text = f"https://{text}"
    return (urlsplit(text).hostname or "").rstrip(".")


def _read_profile(profile: str) -> DatabricksProfile:
    """The operator's profile from the Databricks config file. Raises ConfigError
    when the file or the profile cannot be read."""
    try:
        return read_profile(config_file(), profile)
    except ProfileError as exc:
        fix = (
            f"Run `databricks auth login --profile {profile}`"
            if exc.login_fixes
            else "Fix the file"
        )
        raise ConfigError(
            f"Databricks profile {profile} cannot be used: {exc}. {fix}, then start "
            "again."
        ) from exc


def _cli_missing(settings: DatabricksProfile) -> bool:
    """True when the CLI the SDK would run for a token is not there."""
    cli = (
        os.environ.get(DATABRICKS_CLI_PATH_ENV)
        or settings.databricks_cli_path
        or DATABRICKS_CLI
    )
    return shutil.which(cli) is None


@contextmanager
def env_hidden(name: str) -> Iterator[None]:
    """Unset one environment variable for the block, then restore it."""
    saved = os.environ.pop(name, None)
    try:
        yield
    finally:
        if saved is not None:
            os.environ[name] = saved


@dataclass(frozen=True)
class Gateway:
    """The Databricks AI Gateway for Anthropic models in one workspace."""

    host: str
    profile: str

    @classmethod
    def from_env(
        cls, harness: HarnessConfig, env: Mapping[str, str] | None = None
    ) -> Gateway:
        """The workspace host from harness.yaml's host_env and the operator's
        profile from DATABRICKS_CONFIG_PROFILE. Raises ConfigError for an unset
        one."""
        env = os.environ if env is None else env
        if not (profile := env.get(DATABRICKS_PROFILE_ENV)):
            raise ConfigError(
                f"environment variable {DATABRICKS_PROFILE_ENV} is not set. The model "
                "calls go through the Databricks AI Gateway as that profile."
            )
        return cls(host=harness.databricks_host(env), profile=profile)

    @property
    def base_url(self) -> str:
        return f"https://{self.host}{AI_GATEWAY_PATH}"

    def auth(self) -> DatabricksTokenAuth:
        """Token auth for the operator's profile and nothing else. Raises
        ConfigError when the profile cannot sign in.

        The SDK gets the first token while it builds the config, so a lost network
        fails here too. The message says so, since the profile may be fine. A
        missing Databricks CLI and a host that does not resolve get messages of
        their own. A missing config file or profile fails before the CLI runs. A
        profile for another workspace host only logs a warning. A CLI
        of 0.207.1 or newer gets its token by --profile, for the profile's host,
        which the gateway on this host is likely to refuse with a 401. An older CLI
        gets it by --host, for this host, which needs a login for this host.
        """
        from databricks.sdk.core import Config

        settings = _read_profile(self.profile)
        self._warn_other_host(settings)
        try:
            config = Config(
                host=f"https://{self.host}",
                profile=self.profile,
                auth_type=GATEWAY_AUTH_TYPE,
            )
        except ValueError as exc:
            text = str(exc).lower()
            # The auth type is pinned to the CLI, so a missing CLI is the cause
            # whatever the SDK's text says. It words this differently for a
            # missing databricks_cli_path and a CLI missing from PATH.
            if _cli_missing(settings):
                raise ConfigError(
                    f"Databricks profile {self.profile} signs in through the "
                    "Databricks CLI, and the CLI was not found. Install it, or "
                    f"set {DATABRICKS_CLI_PATH_ENV} or databricks_cli_path in the "
                    "profile, then run `databricks auth login --profile "
                    f"{self.profile}` and start again."
                ) from exc
            if UNKNOWN_HOST in text:
                raise ConfigError(
                    f"Databricks profile {self.profile} could not get a token, "
                    f"because a host name does not resolve: {exc}. "
                    f"{self._hosts_to_check(settings)}"
                ) from exc
            if is_infra_failure(exc):
                raise ConfigError(
                    f"Databricks profile {self.profile} could not get a token, and "
                    f"the error looks like a network failure: {exc}. Check the "
                    "connection to the workspace, then start again."
                ) from exc
            raise ConfigError(
                f"Databricks profile {self.profile} cannot be used: {exc}. It must "
                f"be a `databricks auth login` profile. Run `databricks auth login "
                f"--profile {self.profile}`, then start again."
            ) from exc
        return DatabricksTokenAuth(config, self.profile)

    def _other_host(self, settings: DatabricksProfile) -> str | None:
        """The profile's host when it differs from the gateway's, else None."""
        profile_host = _bare_host(settings.host or "")
        if profile_host and profile_host != _bare_host(self.host):
            return profile_host
        return None

    def _hosts_to_check(self, settings: DatabricksProfile) -> str:
        """Which host names to check. A new CLI looks up the profile's host, and an
        older one looks up the gateway's."""
        gateway_host = _bare_host(self.host)
        other = self._other_host(settings)
        then = "check the network, then start again."
        if other is None:
            return f"Check the host name {gateway_host}. If it is right, {then}"
        return (
            f"Check the profile's host {other} and the gateway host "
            f"{gateway_host}. If both are right, {then}"
        )

    def _warn_other_host(self, settings: DatabricksProfile) -> None:
        if (other := self._other_host(settings)) is not None:
            _log.warning(
                "Databricks profile %s is for %s, but the gateway is on %s. A "
                "Databricks CLI of 0.207.1 or newer gets its token for the "
                "profile's host, which the gateway is likely to refuse with a "
                "401. An older CLI asks for a token for %s, which needs a "
                "login for that host. Point %s at a profile for %s.",
                self.profile,
                other,
                self.host,
                self.host,
                DATABRICKS_PROFILE_ENV,
                self.host,
            )

    def check_sign_in(self, auth: DatabricksTokenAuth) -> None:
        """Get one token before any model call, and drop it.

        A profile that cannot sign in raises ConfigError, so the batch stops before
        it starts. A network failure is only logged. The runs meet it as an
        LLMError and are tried again.
        """
        try:
            auth.token_headers()
        except GatewayAuthError as exc:
            if is_infra_failure(exc.__cause__ or exc):
                _log.warning("the Databricks sign-in check failed: %s", exc)
                return
            raise ConfigError(
                f"{exc}. Run `databricks auth login --profile {self.profile}`, "
                "then start again."
            ) from exc

    def sdk_client(
        self,
        auth: httpx2.Auth,
        *,
        max_retries: int = 5,
        transport: httpx2.BaseTransport | None = None,
    ) -> Any:
        """An anthropic.Anthropic client that sends every request to the gateway.

        The SDK reads ANTHROPIC_CUSTOM_HEADERS only while it builds the client, so
        hiding it for that step keeps its headers off every request.
        """
        import anthropic

        http_kwargs: dict[str, Any] = {"auth": auth}
        if transport is not None:
            http_kwargs["transport"] = transport
        with env_hidden(SDK_HEADERS_ENV):
            return anthropic.Anthropic(
                api_key=UNUSED_API_KEY,
                base_url=self.base_url,
                http_client=anthropic.DefaultHttpxClient(**http_kwargs),
                max_retries=max_retries,
            )
