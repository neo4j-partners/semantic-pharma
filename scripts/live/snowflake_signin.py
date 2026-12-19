"""Add a neutral Snowflake sign-in entry and read its user's direct roles [Q14].

Ryan asked on 2026-12-19 for a script that snow runs. Two subcommands:

``alias`` copies the one existing ``[connections.<name>]`` entry in the
Snowflake config.toml to ``[connections.pharma_stage_b]``, leaving out role,
warehouse, database and schema. The existing entry stays byte for byte. The
entry goes into config.toml, not connections.toml, because the connector
replaces config.toml's whole connections section when connections.toml
exists, which would hide the existing entry. The old file is kept as a backup
next to it. Nothing is sent to Snowflake.

``roles`` signs in through ``pharma_stage_b`` with no role and no warehouse,
reads CURRENT_USER and SHOW GRANTS TO USER, and says whether PHARMA_DEPLOYER,
USERADMIN and SECURITYADMIN are each granted directly. Both reads are metadata
only and resume no warehouse, so the step costs $0.

No output or log line names the account, the source entry's name or any
credential value.

    uv run python scripts/live/snowflake_signin.py alias < /dev/null
    timeout 120 uv run python scripts/live/snowflake_signin.py roles \
        --log runs-local/demo-round/snow/signin-roles.log < /dev/null

Exit codes: 0 done (alias) or all three roles held (roles), 1 a role is
missing, 3 stopped with nothing changed or nothing read.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import snowflake.connector
from pydantic import (
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    TypeAdapter,
    ValidationError,
)
from snowflake.connector.constants import CONFIG_FILE, CONNECTIONS_FILE

ALIAS = "pharma_stage_b"
DROPPED_KEYS = frozenset({"role", "warehouse", "database", "schema"})
WANTED_ROLES = ("PHARMA_DEPLOYER", "USERADMIN", "SECURITYADMIN")
BACKUP_SUFFIX = ".bak-pharma-stage-b"
LOGIN_TIMEOUT_S = 30
BROWSER_TIMEOUT_S = 90
"""Below the outer `timeout 120`, so an unanswered browser sign-in exits 3."""
STATEMENT_TIMEOUT_S = 60
BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
SAFE_USER = re.compile(r"[A-Za-z0-9_$.@+-]+")

Scalar = StrictStr | StrictInt | StrictBool | StrictFloat
ENTRY = TypeAdapter(dict[str, Scalar])
"""A connection entry: flat keys with scalar values only."""


class SignInStop(Exception):  # noqa: N818 - a stop, not a failure to handle
    """A refusal before anything changed or was read. Its text is safe to print."""


# --- alias -----------------------------------------------------------------


def _toml_value(value: str | int | bool | float) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SignInStop("the source entry holds a non-finite number")
        return repr(value)
    return json.dumps(value)


def _toml_key(key: str) -> str:
    return key if BARE_KEY.fullmatch(key) else json.dumps(key)


def alias_block(entry: dict[str, str | int | bool | float]) -> str:
    """The new table's text: the source keys minus the dropped ones, in order."""
    lines = [f"[connections.{ALIAS}]"]
    lines += [
        f"{_toml_key(key)} = {_toml_value(value)}"
        for key, value in entry.items()
        if key.lower() not in DROPPED_KEYS
    ]
    return "\n".join(lines) + "\n"


def _parse(text: str, what: str) -> dict[str, object]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise SignInStop(f"{what} is not valid TOML: {error}") from error


def _entries(document: dict[str, object]) -> dict[str, object]:
    connections = document.get("connections")
    if not isinstance(connections, dict):
        raise SignInStop("config.toml has no [connections] table")
    return connections


@dataclass(frozen=True)
class AliasResult:
    changed: bool
    kept_keys: int
    dropped_keys: int


def add_alias(config: Path, connections_file: Path) -> AliasResult:
    """Append the alias table to config, or confirm an equal one is there."""
    if connections_file.exists():
        raise SignInStop(
            "connections.toml exists, so the connector ignores config.toml's "
            "entries; nothing changed"
        )
    if not config.is_file():
        raise SignInStop("no Snowflake config.toml found; nothing changed")
    old_text = config.read_text()
    old = _parse(old_text, "config.toml")
    entries = _entries(old)
    sources = {name: value for name, value in entries.items() if name != ALIAS}
    if len(sources) != 1:
        raise SignInStop(
            f"config.toml has {len(sources)} connection entries besides "
            f"{ALIAS}; expected exactly 1; nothing changed"
        )
    (source,) = sources.values()
    try:
        entry = ENTRY.validate_python(source)
    except ValidationError as error:
        raise SignInStop(
            "the source entry holds a nested or non-scalar value; nothing changed"
        ) from error
    wanted = {k: v for k, v in entry.items() if k.lower() not in DROPPED_KEYS}
    kept, dropped = len(wanted), len(entry) - len(wanted)
    if ALIAS in entries:
        if entries[ALIAS] == wanted:
            return AliasResult(changed=False, kept_keys=kept, dropped_keys=dropped)
        raise SignInStop(f"{ALIAS} exists with other values; nothing changed")

    new_text = old_text + ("" if old_text.endswith("\n") else "\n")
    new_text += "\n" + alias_block(entry)
    new = _parse(new_text, "the new config.toml")
    expected = {**old, "connections": {**entries, ALIAS: wanted}}
    if new != expected:
        raise SignInStop("the new config.toml did not read back as planned")

    mode = config.stat().st_mode & 0o600
    backup = config.with_name(config.name + BACKUP_SUFFIX)
    if backup.exists():
        raise SignInStop(f"backup {backup.name} already exists; nothing changed")
    _write_private(backup, old_text, mode)
    _write_private(config, new_text, mode)
    return AliasResult(changed=True, kept_keys=kept, dropped_keys=dropped)


def _write_private(path: Path, text: str, mode: int) -> None:
    """Write through a temp file in the same folder, readable by the owner only."""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        os.fchmod(handle, mode or 0o600)
        with os.fdopen(handle, "w") as out:
            out.write(text)
        Path(temp).replace(path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


# --- roles -----------------------------------------------------------------


class Cursor(Protocol):
    @property
    def description(self) -> Sequence[Sequence[object]] | None: ...

    @property
    def execute(self) -> Callable[..., object]: ...

    def fetchall(self) -> list[Any]: ...


class Connection(Protocol):
    def cursor(self) -> Cursor: ...

    def close(self) -> None: ...


Opener = Callable[..., Connection]


@dataclass(frozen=True)
class RolesResult:
    user: str
    held: tuple[str, ...]
    missing: tuple[str, ...]
    other_count: int


def _column(cursor: Cursor, name: str) -> int:
    columns = [str(column[0]).lower() for column in cursor.description or ()]
    if name not in columns:
        raise SignInStop(f"SHOW GRANTS TO USER returned no {name} column")
    return columns.index(name)


def read_roles(open_: Opener) -> RolesResult:
    """Sign in as the alias and read the user's directly granted roles."""
    try:
        connection = open_(
            connection_name=ALIAS,
            warehouse=None,
            login_timeout=LOGIN_TIMEOUT_S,
            external_browser_timeout=BROWSER_TIMEOUT_S,
            session_parameters={"STATEMENT_TIMEOUT_IN_SECONDS": STATEMENT_TIMEOUT_S},
            client_session_keep_alive=False,
        )
    except snowflake.connector.Error as error:
        raise SignInStop(f"sign-in refused: {_safe(error)}") from error
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT CURRENT_USER()")
        (row,) = cursor.fetchall()
        user = str(row[0])
        if not SAFE_USER.fullmatch(user):
            raise SignInStop("CURRENT_USER holds characters this check will not quote")
        cursor.execute(f'SHOW GRANTS TO USER "{user}"')
        role_at = _column(cursor, "role")
        roles = {str(grant[role_at]).upper() for grant in cursor.fetchall()}
    except snowflake.connector.Error as error:
        raise SignInStop(f"read refused: {_safe(error)}") from error
    finally:
        connection.close()
    held = tuple(role for role in WANTED_ROLES if role in roles)
    missing = tuple(role for role in WANTED_ROLES if role not in roles)
    return RolesResult(user, held, missing, len(roles - set(WANTED_ROLES)))


def _safe(error: snowflake.connector.Error) -> str:
    """Error class, errno and SQL state only: Snowflake messages can name the host."""
    return (
        f"{type(error).__name__} errno={error.errno} sqlstate={error.sqlstate or '-'}"
    )


def _commit() -> str:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--short=8", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return done.stdout.strip()


def roles_line(result: RolesResult | None, stop: str | None) -> str:
    now = datetime.now(UTC).isoformat()
    head = f"{now} snowflake-signin roles commit={_commit()} connection={ALIAS}"
    if result is None:
        return f"{head} outcome=stop reason={json.dumps(stop)} charge=$0"
    outcome = "ok" if not result.missing else "missing"
    return (
        f"{head} user={result.user} outcome={outcome} "
        f"held={','.join(result.held) or 'none'} "
        f"missing={','.join(result.missing) or 'none'} "
        f"other_roles={result.other_count} charge=$0 metadata, no warehouse"
    )


# --- CLI -------------------------------------------------------------------


def main(
    argv: Sequence[str] | None = None,
    *,
    config: Path = CONFIG_FILE,
    connections_file: Path = CONNECTIONS_FILE,
    open_: Opener = snowflake.connector.connect,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("alias", help="add the pharma_stage_b entry to config.toml")
    roles = sub.add_parser("roles", help="read the alias user's direct roles, $0")
    roles.add_argument("--log", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "alias":
        try:
            done = add_alias(config, connections_file)
        except SignInStop as stop:
            print(f"stop: {stop}")
            return 3
        state = "added" if done.changed else "already present, unchanged"
        print(
            f"{ALIAS}: {state}; {done.kept_keys} keys copied, "
            f"{done.dropped_keys} of role/warehouse/database/schema left out"
        )
        if done.changed:
            print(f"backup: {config.name}{BACKUP_SUFFIX} next to config.toml")
        return 0

    result: RolesResult | None = None
    reason: str | None = None
    try:
        result = read_roles(open_)
    except SignInStop as stop:
        reason = str(stop)
    line = roles_line(result, reason)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open("a") as log:
        log.write(line + "\n")
    print(line)
    if result is None:
        return 3
    return 0 if not result.missing else 1


if __name__ == "__main__":
    sys.exit(main())
