"""Keep every test away from the real ``.env``, live clients and Azure tokens.

``pharma_settings.load_env`` reads ``$PHARMA_ENV_FILE`` first, so pointing it at
an empty file stops a console script's ``main`` from loading real settings or
secrets into ``os.environ`` during a test.

``_no_live_clients`` refuses every AI Gateway client build and stops
every httpx2 socket transport, so a test that forgets a fake fails loudly and
sends nothing. A test that needs a client patches its own over the guard.

A test may still build a ``DefaultAzureCredential``, because code such as
``azure_auth`` only constructs one. Asking the sync or the aio class for a
token raises at once, so no test reaches ``az login``, a managed identity or
the network. Patching the class reaches every module that imported the name.
A test that patches the credential itself still wins, because its monkeypatch
runs after this one.

Every test also starts without any ``AZURE_*``, ``DATABRICKS_*``, ``ARM_*``,
``FAB_*``, ``MSI_*`` or ``IDENTITY_*`` variable from the shell. The last three
carry a ``fab`` CLI sign-in or a managed identity endpoint and secret.
``AZURE_CONFIG_DIR`` names an empty directory and ``DATABRICKS_CONFIG_FILE`` an
empty file, so neither ``az`` nor the Databricks SDK or CLI finds the real
sign-in. Child processes inherit this environment. A variable a test sets
itself through monkeypatch still wins.

Not covered: a child process can still read files under ``HOME``. That
includes ``fab``'s own files in ``~/.config/fab/``, a fixed path no variable
moves.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NoReturn

import azure.identity
import azure.identity.aio
import httpx2
import pytest

from pharma_eval.agent.llm import AnthropicMessagesClient
from pharma_settings import ENV_FILE_VAR
from pharma_settings.databricks_profiles import DATABRICKS_CONFIG_FILE_ENV

# Variables that can carry a cloud sign-in or point a tool at one.
CLOUD_ENV_PREFIXES = ("AZURE_", "DATABRICKS_", "ARM_", "FAB_", "MSI_", "IDENTITY_")
AZURE_CONFIG_DIR_ENV = "AZURE_CONFIG_DIR"

REAL_CREDENTIAL = (
    "a test asked a real DefaultAzureCredential for a token; inject a credential "
    "through AzureAuth or patch DefaultAzureCredential"
)


class RealCredentialError(AssertionError):
    """A test asked a real ``DefaultAzureCredential`` for a token."""


def _refuse(*args: object, **kwargs: object) -> None:
    raise RealCredentialError(REAL_CREDENTIAL)


async def _refuse_async(*args: object, **kwargs: object) -> None:
    raise RealCredentialError(REAL_CREDENTIAL)


LIVE_GATEWAY = "live Gateway in tests"
LIVE_HTTP = "live HTTP in tests"


class LiveClientInTests(BaseException):
    """A live client used in a test. It is a BaseException, so the anthropic
    SDK's retry loop, which catches Exception, cannot turn it into a
    connection error and an infra exit."""


def _no_gateway(*_args: object, **_kwargs: object) -> NoReturn:
    raise LiveClientInTests(LIVE_GATEWAY)


def _no_http(_self: httpx2.HTTPTransport, _request: httpx2.Request) -> NoReturn:
    raise LiveClientInTests(LIVE_HTTP)


async def _no_async_http(
    _self: httpx2.AsyncHTTPTransport, _request: httpx2.Request
) -> NoReturn:
    raise LiveClientInTests(LIVE_HTTP)


@pytest.fixture(autouse=True)
def _empty_env_file(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Path(tmp_path_factory.getbasetemp()) / "empty.env"
    path.touch()
    monkeypatch.setenv(ENV_FILE_VAR, str(path))


@pytest.fixture(autouse=True)
def _no_live_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(AnthropicMessagesClient, "for_gateway", _no_gateway)
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", _no_http)
    monkeypatch.setattr(
        httpx2.AsyncHTTPTransport, "handle_async_request", _no_async_http
    )


@pytest.fixture(autouse=True)
def _no_real_azure_token(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("get_token", "get_token_info"):
        monkeypatch.setattr(azure.identity.DefaultAzureCredential, name, _refuse)
        monkeypatch.setattr(
            azure.identity.aio.DefaultAzureCredential, name, _refuse_async
        )


@pytest.fixture(autouse=True)
def _no_cloud_env(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in [n for n in os.environ if n.startswith(CLOUD_ENV_PREFIXES)]:
        monkeypatch.delenv(name)
    # A fresh directory per test, because az writes into its config directory.
    root = tmp_path_factory.mktemp("cloud-env")
    azure_config = root / "azure-config"
    azure_config.mkdir()
    databricks_config = root / "databrickscfg"
    databricks_config.touch()
    monkeypatch.setenv(AZURE_CONFIG_DIR_ENV, str(azure_config))
    monkeypatch.setenv(DATABRICKS_CONFIG_FILE_ENV, str(databricks_config))
