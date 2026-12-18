"""CLI responses and environment for the offline Aura tests."""

from __future__ import annotations

import json
import stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from pharma_infra.core.context import Completed, Context
from pharma_infra.neo4j import aura, aura_ids
from pharma_settings import read_env_file
from pharma_settings.neo4j_instance import Neo4jInstance

from .conftest import FakeShell

PASSWORD = "initial-pw-7f3a9c"
INSTANCE = "a1b2c3d4"
AURA_URI = f"neo4j+s://{INSTANCE}.databases.neo4j.io"
LOCAL = {
    "NEO4J_URI": "bolt://127.0.0.1:47687",
    "NEO4J_USERNAME": "neo4j",
    "NEO4J_PASSWORD": "local-pw",
}
SCOPE = ["--organization-id", "org", "--project-id", "proj"]
LIST = ("neo4j-cli", "aura", "instance", "list")
CREATE = ("neo4j-cli", "aura", "instance", "create")
DELETE = ("neo4j-cli", "aura", "instance", "delete")
GET = ("neo4j-cli", "aura", "instance", "get")

# The reply of `neo4j-cli aura instance get <id> --format json` for a running
# professional instance, as an operator recorded it on 2026-12-17, with the id
# replaced. The reply has no connection_url.
RECORDED_GET = {
    "data": {
        "cloud_provider": "aws",
        "default_database_id": "0a1b2c3d",
        "graph_analytics": "serverless",
        "id": "0a1b2c3d",
        "memory": "4GB",
        "multi_database": False,
        "name": "aws-context",
        "region": "us-west-2",
        "status": "running",
        "storage": "8GB",
        "type": "professional",
        "vector_optimized": True,
    }
}


CRED_LIST = ("neo4j-cli", "credential", "dbms", "list")
CRED_ADD = ("neo4j-cli", "credential", "dbms", "add")
CRED_REMOVE = ("neo4j-cli", "credential", "dbms", "remove")


def _ok(payload: object) -> Completed:
    return Completed(0, json.dumps(payload) + "\n")


@dataclass
class CredentialStore:
    """neo4j-cli's dbms credentials: list, add from an ``--env`` file, remove.

    ``added`` keeps each add's name, the values of its env file and that
    file's mode, read while the file still exists. ``most_at_once`` is the
    largest number of adds that ran at the same time.
    """

    saved: dict[str, dict[str, str]] = field(default_factory=dict)
    added: list[tuple[str, dict[str, str], int]] = field(default_factory=list)
    most_at_once: int = 0
    _running: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def install(self, shell: FakeShell) -> None:
        shell.responses[CRED_LIST] = self.listing
        shell.responses[CRED_ADD] = self.add
        shell.responses[CRED_REMOVE] = self.remove

    def listing(self, command: list[str]) -> Completed:
        return _ok([
            {"name": name, "uri": v.get("NEO4J_URI", ""),
             "username": v.get("NEO4J_USERNAME", ""),
             "password": v.get("NEO4J_PASSWORD", ""), "database_name": "neo4j"}
            for name, v in self.saved.items()
        ])  # fmt: skip

    def add(self, command: list[str]) -> Completed:
        with self._lock:
            self._running += 1
            self.most_at_once = max(self.most_at_once, self._running)
        time.sleep(0.05)
        path = Path(_after(command, "--env"))
        values = read_env_file(path)
        with self._lock:
            self._running -= 1
            name = _after(command, "--name")
            self.added.append((name, values, stat.S_IMODE(path.stat().st_mode)))
            self.saved[name] = values
        return Completed(0, f"Added dbms credential {name}\n")

    def remove(self, command: list[str]) -> Completed:
        with self._lock:
            self.saved.pop(command[4])
        return Completed(0)


@pytest.fixture(autouse=True)
def credentials(shell: FakeShell) -> CredentialStore:
    """An empty neo4j-cli dbms credential store on the fake shell."""
    store = CredentialStore()
    store.install(shell)
    return store


def _created(wrapped: bool = True) -> Completed:
    body = {
        "id": INSTANCE,
        "connection_url": AURA_URI,
        "username": "neo4j",
        "password": PASSWORD,
    }
    return _ok({"data": body} if wrapped else body)


@pytest.fixture
def env(make_ctx, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """Stub neo4j-cli on PATH and the Aura scope settings."""
    stub = tmp_path / "bin" / "neo4j-cli"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    return {
        "AURA_ORGANIZATION_ID": "org",
        "AURA_PROJECT_ID": "proj",
        "AURA_TIER": "free",
    }


@pytest.fixture
def cloud(shell):  # type: ignore[no-untyped-def]
    """No instance yet. create returns the new login."""
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = _created()
    shell.responses[GET] = _ok(
        {"data": {"id": INSTANCE, "connection_url": AURA_URI, "vector_optimized": True}}
    )
    return shell


def _calls(shell, *prefix: str) -> list[list[str]]:  # type: ignore[no-untyped-def]
    return [c for c in shell.calls if tuple(c[: len(prefix)]) == prefix]


def _after(command: list[str], flag: str) -> str:
    return command[command.index(flag) + 1]


def run_scored(ctx: Context, action: str) -> int:
    """The single-instance behavior: act on the scored instance only."""
    return aura.run(ctx, action, Neo4jInstance.SCORED)


@pytest.fixture(autouse=True)
def no_db_id_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """create and resume record db ids, which needs a live database. These
    tests cover the neo4j-cli calls only."""
    monkeypatch.setattr(aura_ids, "record_ids", lambda ctx, instances: 0)
