"""Live-readiness check: one line per live setup item the batch config lists.

Usage: uv run python scripts/live/ready.py

It takes no argument. After guard.require_ready() it reads the batch config's
ready list, gathers what each item needs and prints one line per item, as
``<item>: ok`` or ``<item>: gap: <state>; fix: <fix>``. It checks every item,
prints no secret value, and exits 1 when any line is a gap, else 0.

- host: DATABRICKS_CONFIG_PROFILE names a profile with a workspace host, and
  the SDK's current-user call answers.
- settings: PHARMA_ENV_FILE names a file that exists, has mode 0600 and parses.
- role_keys: the env file sets each role's Databricks key names from
  principals.yaml. Only their presence is checked.
- grants: each role group holds SELECT or ALL_PRIVILEGES on each layer table
  the Genie space lists, by the SDK's effective grants.
- governance: the deployed 40_governance.sql holds every mask and row filter of
  the hand-written one.

Its first live run waits for "After B3". No B3 session runs it.
"""

import contextlib
import os
import stat
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import guard  # type: ignore[import-not-found]

# The repository root, for scripts.questions.
sys.path.append(str(guard.ROOT))

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.catalog import Privilege
from scripts.questions.batch_config import BatchConfig, load

from pharma_eval.agent.governance_check import COMPILE, Governance
from pharma_infra.core.databricks import workspace_client
from pharma_infra.core.roles import role_names
from pharma_infra.databricks.grants import (
    GENIE_SPACE_FILES,
    genie_tables,
    layer_tables,
)
from pharma_settings import (
    ENV_FILE_VAR,
    FILE_MODE,
    SAMPLE_ENV_FILE,
    EnvFileError,
    read_env_file,
)
from pharma_settings.databricks_profiles import ProfileError, config_file, read_profile
from pharma_settings.resources import ResourceNames

BATCH_FILE = guard.ROOT / "eval" / "config" / "batches" / "b3.yaml"
DEPLOYED_GOVERNANCE = (
    guard.ROOT / "data" / "semantic" / "databricks" / "sql" / "40_governance.sql"
)
PROFILE_VAR = "DATABRICKS_CONFIG_PROFILE"
READS = (Privilege.SELECT, Privilege.ALL_PRIVILEGES)


@dataclass(frozen=True)
class Facts:
    """What gather saw: names, flags, counts and states, never a secret value."""

    env_file: str | None
    env_mode: int | None
    """None when the file does not exist."""
    env_parses: bool
    profile: str | None
    host_found: bool
    signed_in: bool
    unset_keys: tuple[str, ...]
    grant_tables: int | None
    """The layer tables checked, or None when host is a gap."""
    unread: tuple[str, ...]
    """Each "<group> on <table>" with no read."""
    governance_missing: tuple[str, ...] | None
    """None when the deployed file does not exist."""


@dataclass(frozen=True)
class Line:
    item: str
    gap: str | None = None
    fix: str = ""

    def __str__(self) -> str:
        if self.gap is None:
            return f"{self.item}: ok"
        return f"{self.item}: gap: {self.gap}; fix: {self.fix}"


def _unread(
    client: WorkspaceClient, resources: ResourceNames, groups: list[str]
) -> tuple[int, tuple[str, ...]]:
    space_file, tables = genie_tables()
    if space_file == GENIE_SPACE_FILES[1]:
        tables = [resources.physical(table) for table in tables]
    layer = layer_tables(tables, resources.semantic_catalog)
    unread: list[str] = []
    for table in layer:
        try:
            found = client.grants.get_effective("table", table).privilege_assignments
        except DatabricksError:
            found = None  # Every group counts as unread. The error text stays out.
        readers = {
            a.principal
            for a in found or ()
            if any(p.privilege in READS for p in a.privileges or ())
        }
        unread += [f"{g} on {table}" for g in groups if g not in readers]
    return len(layer), tuple(unread)


def _governance_missing(resources: ResourceNames) -> tuple[str, ...] | None:
    if not DEPLOYED_GOVERNANCE.is_file():
        return None
    text = resources.logical(DEPLOYED_GOVERNANCE.read_text(encoding="utf-8"))
    deployed, written = Governance.parse(text, resources), Governance.load()
    missing = [
        f"mask {m.table}.{m.column}" for m in written.masks if m not in deployed.masks
    ]
    missing += [
        f"row filter {f.table}"
        for f in written.row_filters
        if f not in deployed.row_filters
    ]
    return tuple(missing)


def gather(config: BatchConfig) -> Facts:
    """Read the live settings and ask Databricks what each item needs."""
    named = os.environ.get(ENV_FILE_VAR)
    path = Path(named).expanduser() if named else None
    mode: int | None = None
    values: dict[str, str] | None = None
    if path is not None and path.is_file():
        mode = stat.S_IMODE(path.stat().st_mode)
        with contextlib.suppress(EnvFileError):  # Facts records it as no parse.
            values = read_env_file(path)
    env = {**(values or {}), **os.environ}
    profile = env.get(PROFILE_VAR) or None
    host_found = signed_in = False
    if profile is not None:
        with contextlib.suppress(ProfileError):  # Facts records it as no host.
            host_found = read_profile(config_file(env), profile).host is not None
    resources = ResourceNames.from_env(env)
    roles = role_names(env=env)
    grant_tables: int | None = None
    unread: tuple[str, ...] = ()
    if host_found:
        try:
            client = workspace_client(env)
            client.current_user.me()
        except (DatabricksError, ValueError):
            signed_in = False  # The SDK's error text can name credentials.
        else:
            signed_in = True
            groups = [resources.group(r.role.value) for r in roles]
            grant_tables, unread = _unread(client, resources, groups)
    keys = [(r.dbx_client_id_key, r.dbx_client_secret_key) for r in roles]
    return Facts(
        env_file=str(path) if path else None,
        env_mode=mode,
        env_parses=values is not None,
        profile=profile,
        host_found=host_found,
        signed_in=signed_in,
        unset_keys=tuple(k for pair in keys for k in pair if not (values or {}).get(k)),
        grant_tables=grant_tables,
        unread=unread,
        governance_missing=_governance_missing(resources),
    )


def _host(f: Facts) -> Line:
    login = f"run `databricks auth login --profile {f.profile}`"
    if f.profile is None:
        return Line("host", f"{PROFILE_VAR} is not set", "set it in the env file")
    if not f.host_found:
        return Line("host", f"profile {f.profile} has no workspace host", login)
    if not f.signed_in:
        return Line("host", f"the current-user call failed for {f.profile}", login)
    return Line("host")


def _settings(f: Facts) -> Line:
    if f.env_file is None:
        return Line("settings", f"{ENV_FILE_VAR} is not set", "export it")
    if f.env_mode is None:
        fix = f"copy {SAMPLE_ENV_FILE}"
        return Line("settings", f"{f.env_file} does not exist", fix)
    if f.env_mode != FILE_MODE:
        fix = f"chmod 600 {f.env_file}"
        return Line("settings", f"{f.env_file} has mode {oct(f.env_mode)}", fix)
    if not f.env_parses:
        fix = "run `uv run pharma-infra env check`"
        return Line("settings", f"{f.env_file} does not parse", fix)
    return Line("settings")


def _role_keys(f: Facts) -> Line:
    if f.unset_keys:
        fix = "run `uv run pharma-infra databricks principals create`"
        return Line("role_keys", "unset: " + ", ".join(f.unset_keys), fix)
    return Line("role_keys")


def _grants(f: Facts) -> Line:
    if f.grant_tables is None:
        return Line("grants", "not checked, as host is a gap", "fix host first")
    if f.unread:
        fix = "run `uv run pharma-infra databricks grants`"
        return Line("grants", "no read: " + ", ".join(f.unread), fix)
    return Line("grants")


def _governance(f: Facts) -> Line:
    if f.governance_missing is None:
        return Line("governance", f"{DEPLOYED_GOVERNANCE} does not exist", COMPILE)
    if f.governance_missing:
        missing = "missing: " + ", ".join(f.governance_missing)
        return Line("governance", missing, COMPILE)
    return Line("governance")


CHECKS: dict[str, Callable[[Facts], Line]] = {
    "host": _host,
    "settings": _settings,
    "role_keys": _role_keys,
    "grants": _grants,
    "governance": _governance,
}


def report(config: BatchConfig, facts: Facts) -> list[Line]:
    """One line per item in the config's ready list, in its order."""
    return [CHECKS[item](facts) for item in config.ready]


def main() -> None:
    guard.require_ready()
    lines = report(config := load(BATCH_FILE), gather(config))
    for line in lines:
        print(line)
    sys.exit(1 if any(line.gap is not None for line in lines) else 0)


if __name__ == "__main__":
    main()
