"""``pharma-infra neo4j aura``: the Aura instance, with neo4j-cli.

Open 6 decides the tier. The recommendation is Free for development and the
smallest Professional instance for the pilot and full runs.

Credentials never enter the repo. neo4j-cli stores them as a dbms credential in
its own config, and ``create`` writes the login to the root ``.env`` (mode 600).
The initial password goes only to that file, never to a log.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import sys
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pharma_infra.core.cli import CommandGroup
from pharma_infra.core.context import Completed, Context, InfraError
from pharma_settings import FILE_MODE, read_env_file

ACTIONS = ("create", "show", "pause", "resume", "smoke", "delete")
ENV_NOTE = "Written by pharma-infra neo4j aura create"
NEO4J_KEYS = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")
LIST_PLACEHOLDER = '{"data":[]}'
CREATE_PLACEHOLDER = (
    '{"data":{"id":"<instance-id>","connection_url":"<neo4j+s://...>",'
    '"username":"neo4j","password":"<secret>"}}'
)
GET_PLACEHOLDER = '{"data":{"id":"<instance-id>","connection_url":"<neo4j+s://...>"}}'
SMOKE_PLACEHOLDER = '{"rows":[{"ok":1}]}'
# Scope flags and their settings. Only create requires them. The other actions
# pass each one when it is set, else neo4j-cli uses its aura workspace default.
SCOPE_FLAGS = (
    ("--organization-id", "AURA_ORGANIZATION_ID"),
    ("--project-id", "AURA_PROJECT_ID"),
    ("--credential", "AURA_CLIENT_CREDENTIAL"),
)
# The .env names create writes, and the create output field that holds each.
CREATE_FIELDS = {
    "AURA_INSTANCE_ID": "id",
    "NEO4J_URI": "connection_url",
    "NEO4J_PASSWORD": "password",
}
# neo4j-cli exits 3 when a resource is not found, and says so in its output.
# delete also checks that the output names the instance, not the project.
NOT_FOUND_EXIT = 3
NOT_FOUND = re.compile(r"\bnot found\b", re.IGNORECASE)

EPILOG = """\
actions:
  create  Create the instance and write its login to .env: AURA_INSTANCE_ID,
          NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD (mode 600). neo4j-cli also
          stores the login as the dbms credential AURA_DBMS_CREDENTIAL. When .env
          already holds NEO4J_* values, for example for the local Docker database,
          create names them and asks before it replaces them. When an instance
          with the same name exists, create writes its id, and NEO4J_URI from
          neo4j-cli aura instance get when .env has none. Its password cannot
          be read back. create stops when two instances have the name, and
          when AURA_INSTANCE_ID is set but the named instance is missing or
          has another id, so it never makes a second instance beside the
          recorded one. When neo4j-cli fails after printing output, or the
          output lacks a field, create saves the output to
          .aura-create-<UTC time>.json next to .env (mode 600) and stops.
  show    Print the instance status and connection URL.
  pause   Pause the instance.
  resume  Resume the instance.
  smoke   Run RETURN 1 against the instance with the stored dbms credential.
  delete  Delete the instance. Empties AURA_INSTANCE_ID in .env, and the NEO4J_*
          values only when NEO4J_URI still points at this instance. Local Docker
          settings stay. An instance neo4j-cli reports as not found, by its id,
          counts as deleted.

Needs: AURA_ORGANIZATION_ID AURA_PROJECT_ID (create; show, pause, resume and
       delete pass them when set, else neo4j-cli uses its aura workspace
       default)
       AURA_TIER (free or professional, default free)
       AURA_INSTANCE_NAME (default semantic-pharma)
       AURA_CLOUD_PROVIDER (default azure), AURA_REGION and AURA_MEMORY
       (default 1GB), professional only
       AURA_CLIENT_CREDENTIAL (optional name of a stored neo4j-cli aura-client
       credential)
       AURA_INSTANCE_ID (show, pause, resume, delete; written by create)
       AURA_DBMS_CREDENTIAL (default semantic-pharma-aura, the neo4j-cli dbms
       credential name)
Cost: Free is $0 and pauses when idle. Professional is roughly $65 per GB per
month while running. Check current Aura pricing for paused instances.
"""


def _parse(text: str, error: str) -> Any:
    """The JSON in ``text``. ``error`` never quotes the text, which may be secret."""
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise InfraError(f"{error} ({err.msg})") from None


def _data(payload: Any) -> Any:
    """``.data // .``: the ``data`` member when it is set, else the whole reply."""
    if isinstance(payload, dict) and payload.get("data") not in (None, False):
        return payload["data"]
    return payload


def _field(payload: Any, name: str) -> str:
    """``.data.name // .name``, or empty when neither is set."""
    if not isinstance(payload, dict):
        return ""
    for source in (payload.get("data"), payload):
        if isinstance(source, dict) and source.get(name) not in (None, False, ""):
            return str(source[name])
    return ""


def _file_values(ctx: Context) -> dict[str, str]:
    """The names and values in the settings file. Never printed."""
    return read_env_file(ctx.env_file) if ctx.env_file.is_file() else {}


def _points_at(uri: str, instance_id: str) -> bool:
    """True when ``uri`` is the Aura address of ``instance_id``."""
    host = urlparse(uri).hostname or ""
    return bool(instance_id) and host.split(".")[0] == instance_id.lower()


def _save_output(ctx: Context, text: str) -> Path:
    """Save ``text`` next to the settings file (mode 600). Never printed.

    A name taken in the same second gets a random suffix. Any other failure
    raises an InfraError that gives the reason, never the text.
    """
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = ctx.env_file.parent / f".aura-create-{stamp}.json"
    if ctx.dry_run:
        ctx.log(f"[dry-run] Would save the create output to {path} (mode 600)")
        return path
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, flags, FILE_MODE)
        except FileExistsError:
            path = path.with_name(f".aura-create-{stamp}-{secrets.token_hex(4)}.json")
            fd = os.open(path, flags, FILE_MODE)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as err:
        raise InfraError(
            f"Could not save the neo4j-cli aura instance create output to {path} "
            f"({err.strerror or type(err).__name__}). The instance may exist now, "
            "and its password is lost. Check it in the Aura console and reset its "
            "password there"
        ) from err
    return path


def _recovery(path: Path) -> str:
    """How to recover the login from a saved create output."""
    return (
        "The instance may exist now. Its login, with the password if neo4j-cli "
        f"printed one, is in {path} (mode 600). Copy NEO4J_URI, NEO4J_USERNAME "
        "and NEO4J_PASSWORD from that file into .env, run pharma-infra neo4j aura "
        "create again to save the instance id, then delete the file"
    )


def _reuse(ctx: Context, scope: list[str], instance_id: str) -> int:
    """Write the id and, when .env has none, the URI of an existing instance.

    The id is saved first, so a failed ``instance get`` cannot lose it.
    """
    ctx.save_env({"AURA_INSTANCE_ID": instance_id}, ENV_NOTE)
    print(f"AURA_INSTANCE_ID={instance_id}")
    ctx.log(
        "Aura shows the password only once, at create. Set NEO4J_PASSWORD from "
        "where it was saved then: the .env create wrote, or a "
        ".aura-create-*.json file next to it."
    )
    try:
        out = ctx.capture(
            GET_PLACEHOLDER,
            ["neo4j-cli", "aura", "instance", "get", instance_id, *scope,
             "--format", "json"],
        )  # fmt: skip
        info = _parse(out, "neo4j-cli aura instance get did not print JSON")
    except InfraError:
        ctx.warn(
            f"Saved AURA_INSTANCE_ID, but could not read the connection URL of "
            f"{instance_id}. NEO4J_URI is unchanged."
        )
        raise
    uri = _field(info, "connection_url")
    stored_uri = _file_values(ctx).get("NEO4J_URI", "")
    if not uri:
        ctx.warn("neo4j-cli aura instance get printed no connection_url.")
    elif not stored_uri:
        ctx.save_env({"NEO4J_URI": uri}, ENV_NOTE)
        print(f"NEO4J_URI={uri}")
    elif stored_uri != uri:
        ctx.warn(
            f"NEO4J_URI in {ctx.env_file} is not this instance's connection URL. "
            "Keeping it."
        )
    return 0


def instance_by_name(ctx: Context, scope: list[str]) -> str | None:
    """The id of the one instance called AURA_INSTANCE_NAME that has an id, or
    None when there is none.

    A reply that is not a list of instances raises InfraError, and so do two
    instances with the name. When AURA_INSTANCE_ID is set, an instance with the
    name and another id raises, and so does no instance with the name, so
    create never makes a second instance beside the recorded one.
    """
    out = ctx.capture(
        LIST_PLACEHOLDER,
        ["neo4j-cli", "aura", "instance", "list", *scope, "--format", "json"],
    )
    items = _data(_parse(out, "neo4j-cli aura instance list did not print JSON"))
    if isinstance(items, dict):
        items = list(items.values())
    if not isinstance(items, list):
        raise InfraError(
            "neo4j-cli aura instance list did not print a list of instances"
        )
    name = ctx.get("AURA_INSTANCE_NAME")
    ids = [
        _field(item, "id")
        for item in items
        if isinstance(item, dict) and item.get("name") == name and _field(item, "id")
    ]
    if len(ids) > 1:
        raise InfraError(
            f"{len(ids)} Aura instances are named {name}: {', '.join(ids)}. Delete "
            "one or set AURA_INSTANCE_NAME, then run create again"
        )
    found = ids[0] if ids else None
    recorded = ctx.get("AURA_INSTANCE_ID")
    if recorded and found is None:
        raise InfraError(
            f"AURA_INSTANCE_ID is {recorded}, but no Aura instance named {name} is "
            "listed. create makes no second instance. Check the recorded one with "
            "pharma-infra neo4j aura show, or empty AURA_INSTANCE_ID, then run "
            "create again"
        )
    if recorded and found != recorded:
        raise InfraError(
            f"The Aura instance named {name} has id {found}, but AURA_INSTANCE_ID "
            f"is {recorded}. Correct AURA_INSTANCE_ID or AURA_INSTANCE_NAME, then "
            "run create again"
        )
    return found


def _create(ctx: Context, scope: list[str]) -> int:
    name, tier = ctx.get("AURA_INSTANCE_NAME"), ctx.get("AURA_TIER")
    instance_id = instance_by_name(ctx, scope)
    if instance_id is not None:
        ctx.log(f"Aura instance {name} already exists with id {instance_id}.")
        return _reuse(ctx, scope, instance_id)
    size_args: list[str] = []
    if tier == "free":
        cost = "Aura Free costs nothing but pauses when idle."
    else:
        ctx.require_env("AURA_REGION")
        memory = ctx.get("AURA_MEMORY")
        size_args = [
            "--cloud-provider", ctx.get("AURA_CLOUD_PROVIDER"),
            "--region", ctx.get("AURA_REGION"),
            "--memory", memory,
        ]  # fmt: skip
        cost = (
            f"Aura {tier} at {memory} bills roughly $65 per GB per month while running."
        )
    stored = [key for key in NEO4J_KEYS if _file_values(ctx).get(key)]
    if stored:
        # Ask before the create. Its output holds the only copy of the password.
        ctx.confirm(
            f"{ctx.env_file} already holds {', '.join(stored)}, which may point at "
            "the local Docker database. create replaces them with the Aura login."
        )
    ctx.confirm(f"Create Aura {tier} instance {name}? {cost}")
    # The JSON output holds the initial password. It goes only into .env, or
    # into a mode 600 file when .env cannot take it. execute() logs the
    # command, never the output.
    done = ctx.execute(
        ["neo4j-cli", "aura", "instance", "create", *scope, "--rw", "--wait",
         "--format", "json", "--name", name, "--type", tier,
         "--credential-name", ctx.get("AURA_DBMS_CREDENTIAL"), *size_args],
    )  # fmt: skip
    if ctx.dry_run:
        done = Completed(0, CREATE_PLACEHOLDER)
    if done.stderr:
        sys.stderr.write(done.stderr)
    out = done.stdout
    if done.returncode != 0:
        error = f"neo4j-cli failed with exit code {done.returncode}"
        if out.strip():
            raise InfraError(f"{error}. {_recovery(_save_output(ctx, out))}")
        raise InfraError(error)
    try:
        created = json.loads(out)
    except json.JSONDecodeError:
        created = None
    values = {key: _field(created, field) for key, field in CREATE_FIELDS.items()}
    if not all(values.values()):
        # Keep the only copy of the password. The error names the file and the
        # missing fields, never the output.
        missing = [CREATE_FIELDS[key] for key, value in values.items() if not value]
        problem = (
            "did not print JSON"
            if created is None
            else "printed no " + ", ".join(missing)
        )
        raise InfraError(
            f"neo4j-cli aura instance create {problem}. "
            + _recovery(_save_output(ctx, out))
        )
    values["NEO4J_USERNAME"] = _field(created, "username") or "neo4j"
    ctx.save_env(values, ENV_NOTE)
    for key in ("AURA_INSTANCE_ID", "NEO4J_URI", "NEO4J_USERNAME"):
        print(f"{key}={values[key]}")
    return 0


def _delete(ctx: Context, scope: list[str]) -> int:
    instance_id = ctx.get("AURA_INSTANCE_ID")
    ctx.confirm(f"Delete Aura instance {instance_id} and all its data?")
    # Captured, so a not-found reply can count as already deleted.
    done = ctx.execute(["neo4j-cli", "aura", "instance", "delete", instance_id,
                        *scope, "--rw", "--yes", "--force"])  # fmt: skip
    text = (done.stdout + done.stderr).strip()
    if done.returncode == 0:
        sys.stdout.write(done.stdout)
        sys.stderr.write(done.stderr)
    elif (
        done.returncode == NOT_FOUND_EXIT
        and NOT_FOUND.search(text)
        and instance_id.lower() in text.lower()
    ):
        ctx.log(text)
        ctx.log(f"Aura instance {instance_id} is not found. It is already deleted.")
    else:
        raise InfraError(
            f"neo4j-cli failed with exit code {done.returncode}: {text or 'no output'}"
        )
    stored = _file_values(ctx)
    cleared: dict[str, str] = {}
    if stored.get("AURA_INSTANCE_ID") == instance_id:
        cleared["AURA_INSTANCE_ID"] = ""
    if _points_at(stored.get("NEO4J_URI", ""), instance_id):
        cleared.update(dict.fromkeys((k for k in NEO4J_KEYS if k in stored), ""))
    else:
        ctx.log(
            f"NEO4J_URI in {ctx.env_file} does not point at {instance_id}. "
            "Keeping the NEO4J_* settings."
        )
    if cleared:
        ctx.save_env(cleared, ENV_NOTE)
    return 0


def _without_neo4j(env: Mapping[str, str]) -> dict[str, str]:
    """``env`` without any ``NEO4J_*`` name. Everything else, such as PATH, stays."""
    return {name: value for name, value in env.items()
            if not name.startswith("NEO4J_")}  # fmt: skip


def _query_credential(ctx: Context, credential: str, cypher: str) -> str:
    """Run ``cypher`` on the dbms credential ``credential`` and return stdout.

    neo4j-cli takes flags first, then shell ``NEO4J_*`` values, then a .env it
    finds by walking up from the cwd, and only then ``--credential``. The
    precedence is the one the neo4j-cli skill v1.19.0 states at SKILL.md:57.
    So the child gets no ``NEO4J_*`` name, and an empty ``--env`` file, which
    stops the walk-up. A dry run returns the placeholder.
    """
    with tempfile.TemporaryDirectory() as scratch:
        empty_env = Path(scratch) / "empty.env"
        empty_env.touch(mode=0o600)
        args = ["neo4j-cli", "query", cypher, "--credential", credential,
                "--env", str(empty_env), "--format", "json"]  # fmt: skip
        ctx.log(f"+ {shlex.join(args)}")
        if ctx.dry_run:
            return SMOKE_PLACEHOLDER
        done = ctx.shell(args, _without_neo4j(ctx.env), capture=True)
    if done.stderr:
        sys.stderr.write(done.stderr)
    if done.returncode != 0:
        raise InfraError(f"neo4j-cli failed with exit code {done.returncode}")
    return done.stdout


def _smoke(ctx: Context) -> int:
    credential = ctx.get("AURA_DBMS_CREDENTIAL")
    with ctx.session_log("neo4j_smoke_aura"):
        try:
            out = _query_credential(ctx, credential, "RETURN 1 AS ok")
        except InfraError:
            ctx.result(
                "FAIL",
                "Aura query failed. A Free instance may be paused. "
                "Run: pharma-infra neo4j aura resume",
            )
            return 1
        ctx.log(out.strip())
        ctx.result(
            "PASS", f"Aura instance answers RETURN 1 with credential {credential}"
        )
    return 0


def run(ctx: Context, action: str) -> int:
    """Create, show, pause, resume, smoke-test or delete the Aura instance.

    Free is $0 and pauses when idle. Professional is roughly $65 per GB per month
    while running.
    """
    ctx.require_cmd("neo4j-cli")
    if action == "create":
        ctx.require_env("AURA_ORGANIZATION_ID", "AURA_PROJECT_ID")
    ctx.default_env("AURA_TIER", "free")
    ctx.default_env("AURA_INSTANCE_NAME", "semantic-pharma")
    ctx.default_env("AURA_CLOUD_PROVIDER", "azure")
    ctx.default_env("AURA_MEMORY", "1GB")
    ctx.default_env("AURA_DBMS_CREDENTIAL", "semantic-pharma-aura")
    # Scope flags go after the subcommand, where neo4j-cli lists them. A flag
    # is passed only when its setting is set, never with an empty value.
    scope = [part for flag, name in SCOPE_FLAGS if ctx.get(name)
             for part in (flag, ctx.get(name))]  # fmt: skip
    instance = ["neo4j-cli", "aura", "instance"]
    match action:
        case "create":
            return _create(ctx, scope)
        case "show":
            ctx.require_env("AURA_INSTANCE_ID")
            ctx.run([*instance, "get", ctx.get("AURA_INSTANCE_ID"), *scope,
                     "--format", "json"])  # fmt: skip
        case "pause":
            ctx.require_env("AURA_INSTANCE_ID")
            ctx.run([*instance, "pause", ctx.get("AURA_INSTANCE_ID"), *scope, "--rw"])
        case "resume":
            ctx.require_env("AURA_INSTANCE_ID")
            instance_id = ctx.get("AURA_INSTANCE_ID")
            ctx.confirm(
                f"Resume Aura instance {instance_id}? "
                "A Professional instance bills at the full rate again."
            )
            ctx.run([*instance, "resume", instance_id, *scope, "--wait", "--rw"])
        case "smoke":
            return _smoke(ctx)
        case "delete":
            ctx.require_env("AURA_INSTANCE_ID")
            return _delete(ctx, scope)
        case _:
            raise InfraError(f"unknown aura action {action}")
    return 0


def register(group: CommandGroup) -> None:
    parser = group.command(
        "aura",
        "manage the Aura instance",
        EPILOG,
        lambda args, ctx: run(ctx, args.action),
    )
    parser.add_argument("action", choices=ACTIONS)
