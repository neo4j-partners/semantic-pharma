"""``pharma-infra neo4j aura``: the two Aura instances, with neo4j-cli.

Every action but ``record-ids`` acts on both instances in parallel: the scored
instance ``semantic-pharma`` and the dev instance ``semantic-pharma-dev``.
``--only`` picks one. A failure in one instance never stops the other. The run
reports each outcome at the end and exits nonzero when either failed.

Open 6 decides the tier. The default is a vector-optimized Professional
instance at 4GB. Free is still available with AURA_TIER=free.

Credentials never enter the repo. ``create`` writes the login to the root
``.env`` (mode 600), then stores it as a neo4j-cli dbms credential in neo4j-cli's
own config. The initial password goes only to those two places, never to a log
or a command line.
"""

from __future__ import annotations

import os
import re
import secrets
import shlex
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from pharma_infra.core.cli import CommandGroup
from pharma_infra.core.context import Completed, Context, InfraConfigError, InfraError
from pharma_infra.neo4j import aura_ids, aura_replies
from pharma_infra.neo4j.aura_instances import BOTH, AuraInstance, select
from pharma_settings import FILE_MODE, EnvFileError, read_env_file, update_env
from pharma_settings.neo4j_instance import Neo4jInstance

ACTIONS = ("create", "show", "pause", "stop", "resume", "smoke", "delete", "record-ids")
ALIASES = {"stop": "pause"}
ENV_NOTE = "Written by pharma-infra neo4j aura create"
LIST_PLACEHOLDER = '{"data":[]}'
CREATE_PLACEHOLDER = (
    '{"data":{"id":"<instance-id>","connection_url":"<neo4j+s://...>",'
    '"username":"neo4j","password":"<secret>"}}'
)
GET_PLACEHOLDER = (
    '{"data":{"id":"<instance-id>","connection_url":"<neo4j+s://...>",'
    '"vector_optimized":true}}'
)
SMOKE_PLACEHOLDER = '{"rows":[{"ok":1}]}'
CREDENTIALS_PLACEHOLDER = "[]"
# Scope flags and their settings. Only create requires them. The other actions
# pass each one when it is set, else neo4j-cli uses its aura workspace default.
SCOPE_FLAGS = (
    ("--organization-id", "AURA_ORGANIZATION_ID"),
    ("--project-id", "AURA_PROJECT_ID"),
    ("--credential", "AURA_CLIENT_CREDENTIAL"),
)
# The .env names create writes, and the create output field that holds each.
# Every Aura instance answers on its id in this pattern. `instance get` does not
# print the URI for a running instance.
URI_PATTERN = "neo4j+s://{id}.databases.neo4j.io"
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
Every action but record-ids acts on both instances in parallel: the scored
instance (default name semantic-pharma, settings AURA_INSTANCE_ID and NEO4J_*)
and the dev instance (default name semantic-pharma-dev, settings
TWO_AURA_INSTANCE_ID and TWO_NEO4J_*). --only scored or --only dev picks one. A
failure in one instance never stops the other. The run prints each outcome at the
end and exits 1 when either failed. pause, resume and delete ask once for both.

actions:
  create  Create each instance and write its login to .env: AURA_INSTANCE_ID,
          NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD, with the TWO_ prefix for
          dev (mode 600). It then stores each login as the neo4j-cli dbms
          credential that smoke uses, named by AURA_DBMS_CREDENTIAL and
          TWO_AURA_DBMS_CREDENTIAL, one instance at a time. A stored credential
          with that name is replaced. When .env already holds NEO4J_* values,
          for example for the local Docker database, create names them and asks
          before it replaces them. When an instance with the same name exists,
          create writes its id, and NEO4J_URI from neo4j-cli aura instance get
          when .env has none. Its password cannot be read back, so create
          stores the dbms credential from .env only when .env holds the
          password and its URI is this instance's. Run create again to repair a
          lost credential. create stops for an instance when two instances have
          the name, and when its id setting is set but the named instance is
          missing or has another id, so it never makes a second instance beside
          the recorded one. When neo4j-cli fails after printing output, or the
          output lacks a field, create saves the output to
          .aura-create-<UTC time>.json next to .env (mode 600) and stops that
          instance. After it succeeds on every instance it records the db ids.
  show    Print each instance's status and connection URL.
  pause   Pause each instance. stop is the same action.
  resume  Resume each instance, then record the db ids.
  smoke   Run RETURN 1 against each instance with its stored dbms credential.
  delete  Delete each instance. Empties its id in .env, and its NEO4J_* values
          only when its URI still points at this instance. Local Docker
          settings stay. An instance neo4j-cli reports as not found, by its id,
          counts as deleted.
  record-ids  Read db.info() on each instance and write the database ids to
          aura-2.dbid (dev) and aura-1.dbid (scored) under SCRATCH, mode 600.
          It prints no id. It removes both files and exits 1 when a read fails or
          both instances reach the same database. SCRATCH defaults to the
          folder beside the main checkout. With --only it writes that
          instance's file only, and refuses when the other instance reaches
          the same database.

Needs: AURA_ORGANIZATION_ID AURA_PROJECT_ID (create; show, pause, resume and
       delete pass them when set, else neo4j-cli uses its aura workspace
       default)
       AURA_TIER (free or professional, default professional)
       AURA_INSTANCE_NAME (default semantic-pharma) and TWO_AURA_INSTANCE_NAME
       (default semantic-pharma-dev)
       AURA_CLOUD_PROVIDER (default azure), AURA_REGION and AURA_MEMORY
       (default 4GB), professional only. A professional instance is created
       vector-optimized, and create stops if it is not.
       AURA_CLIENT_CREDENTIAL (optional name of a stored neo4j-cli aura-client
       credential)
       AURA_INSTANCE_ID and TWO_AURA_INSTANCE_ID (show, pause, resume, delete;
       written by create)
       AURA_DBMS_CREDENTIAL (default semantic-pharma-aura) and
       TWO_AURA_DBMS_CREDENTIAL (default semantic-pharma-dev-aura), the neo4j-cli
       dbms credential names
Cost: Free is $0 and pauses when idle. Professional is roughly $65 per GB per
month while running for each instance (about $260 a month at the default
4GB). Check current Aura pricing for paused instances.
"""

# One lock for the settings file and for stdout, so two instances working in
# parallel never write .env at the same moment or interleave a printed line.
_LOCK = threading.Lock()
# Held while one instance changes neo4j-cli's dbms credentials.
_CREDENTIAL_LOCK = threading.Lock()


@dataclass(frozen=True)
class Outcome:
    """What one instance did. ``error`` is None on success."""

    instance: AuraInstance
    error: InfraError | None = None


def _say(line: str) -> None:
    with _LOCK:
        sys.stdout.write(line + "\n")


def _file_values(ctx: Context) -> dict[str, str]:
    """The names and values in the settings file. Never printed."""
    with _LOCK:
        return read_env_file(ctx.env_file) if ctx.env_file.is_file() else {}


def _save(ctx: Context, values: Mapping[str, str]) -> None:
    with _LOCK:
        ctx.save_env(values, ENV_NOTE)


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


def _recovery(path: Path, instance: AuraInstance) -> str:
    """How to recover the login from a saved create output."""
    return (
        "The instance may exist now. Its login, with the password if neo4j-cli "
        f"printed one, is in {path} (mode 600). Copy "
        f"{', '.join(instance.neo4j_keys[:-1])} and {instance.neo4j_keys[-1]} "
        "from that file into .env, run "
        "pharma-infra neo4j aura create again to save the instance id, then "
        "delete the file"
    )


def _get_info(
    ctx: Context, scope: list[str], instance_id: str
) -> aura_replies.InstanceInfo:
    """``instance get`` for one instance, as a typed reply."""
    command = ["neo4j-cli", "aura", "instance", "get", instance_id, *scope,
               "--format", "json"]  # fmt: skip
    return aura_replies.parse_info(ctx.capture(GET_PLACEHOLDER, command))


def _reuse(
    ctx: Context, scope: list[str], inst: AuraInstance, instance_id: str
) -> None:
    """Write the id and, when .env has none, the URI of an existing instance.
    Then store the dbms credential from .env, when .env holds a password and
    its URI points at this instance.

    The id is saved first, so a failed ``instance get`` cannot lose it.
    """
    uri_key = inst.key("NEO4J_URI")
    _save(ctx, {inst.id_key: instance_id})
    _say(f"{inst.id_key}={instance_id}")
    try:
        info = _get_info(ctx, scope, instance_id)
    except InfraError:
        ctx.warn(
            f"Saved {inst.id_key}, but could not read the connection URL of "
            f"{instance_id}. {uri_key} is unchanged."
        )
        raise
    if ctx.get("AURA_TIER") != "free" and info.vector_optimized is not True:
        ctx.warn(
            f"Aura instance {instance_id} is not vector-optimized. Create a new "
            "instance, or enable the vector-optimized configuration in the console."
        )
    uri = info.connection_url
    if not uri:
        # A running instance's reply has no connection_url. Every Aura URI is
        # the id in this pattern, so build it from the id.
        uri = URI_PATTERN.format(id=info.id)
        ctx.warn(
            f"neo4j-cli aura instance get printed no connection_url. "
            f"Built {uri_key} from the instance id."
        )
    stored_uri = _file_values(ctx).get(uri_key, "")
    if not stored_uri:
        _save(ctx, {uri_key: uri})
        _say(f"{uri_key}={uri}")
    elif stored_uri != uri:
        ctx.warn(
            f"{uri_key} in {ctx.env_file} is not this instance's connection URL. "
            "Keeping it."
        )
    login = _login(inst, _file_values(ctx))
    if login["NEO4J_PASSWORD"] and _points_at(login["NEO4J_URI"], instance_id):
        login["NEO4J_USERNAME"] = login["NEO4J_USERNAME"] or "neo4j"
        _store_credential(ctx, inst, login)
        return
    ctx.log(
        f"{inst.label}: dbms credential "
        f"{ctx.get(inst.key('AURA_DBMS_CREDENTIAL'))} is not stored, because "
        f".env has no {inst.key('NEO4J_PASSWORD')} for {instance_id}. Aura shows "
        "the password only once, at create. Set it from where it was saved "
        "then: the .env create wrote, or a .aura-create-*.json file next to it. "
        "Then run create again."
    )


def instance_by_name(ctx: Context, scope: list[str], inst: AuraInstance) -> str | None:
    """The id of the one instance called ``inst``'s name that has an id, or None
    when there is none.

    A reply that is not a list of instances raises InfraError, and so do two
    instances with the name. When the id setting is set, an instance with the
    name and another id raises, and so does no instance with the name, so
    create never makes a second instance beside the recorded one.
    """
    out = ctx.capture(
        LIST_PLACEHOLDER,
        ["neo4j-cli", "aura", "instance", "list", *scope, "--format", "json"],
    )
    items = aura_replies.parse_instances(out)
    name_key = inst.key("AURA_INSTANCE_NAME")
    name = ctx.get(name_key)
    ids = [item.id for item in items if item.name == name and item.id]
    if len(ids) > 1:
        raise InfraError(
            f"{len(ids)} Aura instances are named {name}: {', '.join(ids)}. Delete "
            f"one or set {name_key}, then run create again"
        )
    found = ids[0] if ids else None
    recorded = ctx.get(inst.id_key)
    if recorded and found is None:
        raise InfraError(
            f"{inst.id_key} is {recorded}, but no Aura instance named {name} is "
            "listed. create makes no second instance. Check the recorded one with "
            f"pharma-infra neo4j aura show, or empty {inst.id_key}, then run "
            "create again"
        )
    if recorded and found != recorded:
        raise InfraError(
            f"The Aura instance named {name} has id {found}, but {inst.id_key} "
            f"is {recorded}. Correct {inst.id_key} or {name_key}, then "
            "run create again"
        )
    return found


def _login(inst: AuraInstance, values: Mapping[str, str]) -> dict[str, str]:
    """The unprefixed NEO4J_* login of ``inst`` from ``values``."""
    return {
        key: values.get(inst.key(key), "")
        for key in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")
    }


def _make(ctx: Context, scope: list[str], inst: AuraInstance, size: list[str]) -> None:
    """Create the instance. The confirms were asked before this runs."""
    name, tier = ctx.get(inst.key("AURA_INSTANCE_NAME")), ctx.get("AURA_TIER")
    fields = {inst.key(key): field for key, field in CREATE_FIELDS.items()}
    # The JSON output holds the initial password. It goes only into .env, or
    # into a mode 600 file when .env cannot take it. execute() logs the
    # command, never the output.
    done = ctx.execute(
        ["neo4j-cli", "aura", "instance", "create", *scope, "--rw", "--wait",
         "--format", "json", "--name", name, "--type", tier,
         "--no-credential-storage", *size],
    )  # fmt: skip
    if ctx.dry_run:
        done = Completed(0, CREATE_PLACEHOLDER)
    if done.stderr:
        with _LOCK:
            sys.stderr.write(done.stderr)
    out = done.stdout
    if done.returncode != 0:
        error = f"neo4j-cli failed with exit code {done.returncode}"
        if out.strip():
            raise InfraError(f"{error}. {_recovery(_save_output(ctx, out), inst)}")
        raise InfraError(error)
    created = aura_replies.parse_created(out)
    read: dict[str, str | None] = {}
    if created is not None:
        read = {
            "id": created.id,
            "connection_url": created.connection_url,
            "password": created.password,
        }
    values = {key: read.get(field) or "" for key, field in fields.items()}
    if created is None or not all(values.values()):
        # Keep the only copy of the password. The error names the file and the
        # missing fields, never the output.
        missing = [fields[key] for key, value in values.items() if not value]
        problem = (
            "did not print an instance as JSON"
            if created is None
            else "printed no " + ", ".join(missing)
        )
        raise InfraError(
            f"neo4j-cli aura instance create {problem}. "
            + _recovery(_save_output(ctx, out), inst)
        )
    values[inst.key("NEO4J_USERNAME")] = created.username or "neo4j"
    _save(ctx, values)
    for key in (inst.id_key, inst.key("NEO4J_URI"), inst.key("NEO4J_USERNAME")):
        _say(f"{key}={values[key]}")
    _store_credential(ctx, inst, _login(inst, values))
    if tier != "free":
        _check_vector(ctx, scope, values[inst.id_key])


def _credentials(ctx: Context) -> dict[str, str]:
    """The stored dbms credentials, name to URI. Never their passwords."""
    out = ctx.capture(
        CREDENTIALS_PLACEHOLDER,
        ["neo4j-cli", "credential", "dbms", "list", "--format", "json"],
    )
    return {c.name: c.uri or "" for c in aura_replies.parse_credentials(out)}


def _store_credential(
    ctx: Context, inst: AuraInstance, login: Mapping[str, str]
) -> None:
    """Store ``login`` as the dbms credential ``smoke`` uses, in place of any
    credential with that name.

    ``login`` holds NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD. neo4j-cli
    reads them from a mode 600 file, so the password is never on a command
    line. One instance at a time: neo4j-cli rewrites one config file, and two
    saves at the same moment lose one.
    """
    name = ctx.get(inst.key("AURA_DBMS_CREDENTIAL"))
    uri = login["NEO4J_URI"]
    with _CREDENTIAL_LOCK:
        if name in _credentials(ctx):
            # neo4j-cli saves a taken name as <name>-1, so remove it first.
            _run_credential(ctx, ["neo4j-cli", "credential", "dbms", "remove",
                                  name, "--rw", "--yes", "--force"])  # fmt: skip
        with tempfile.TemporaryDirectory() as scratch:
            login_file = Path(scratch) / "login.env"
            if not ctx.dry_run:
                update_env(login, login_file)
            _run_credential(ctx, ["neo4j-cli", "credential", "dbms", "add",
                                  "--name", name, "--env", str(login_file),
                                  "--rw"])  # fmt: skip
        if not ctx.dry_run and _credentials(ctx).get(name) != uri:
            raise InfraError(
                f"neo4j-cli did not store dbms credential {name} for {uri}. "
                "Check neo4j-cli credential dbms list, then run "
                "pharma-infra neo4j aura create again"
            )
    verb = "[dry-run] Would store" if ctx.dry_run else "Stored"
    ctx.log(f"{inst.label}: {verb} dbms credential {name} for {uri}.")


def _run_credential(ctx: Context, args: list[str]) -> None:
    """Run one ``neo4j-cli credential dbms`` change. Its output is not printed."""
    done = ctx.execute(args)
    if done.stderr:
        with _LOCK:
            sys.stderr.write(done.stderr)
    if done.returncode != 0:
        raise InfraError(
            f"neo4j-cli credential dbms {args[3]} failed with exit code "
            f"{done.returncode}. .env keeps the login. Run pharma-infra neo4j "
            "aura create again to store the credential"
        )


def _check_vector(ctx: Context, scope: list[str], instance_id: str) -> None:
    """Stop unless the new instance reports the vector-optimized configuration.

    Runs after the login is saved, so a failed check never loses the password.
    """
    info = _get_info(ctx, scope, instance_id)
    if info.vector_optimized is not True:
        raise InfraError(
            f"Aura instance {instance_id} was created but is not vector-optimized. "
            "Its login is saved in .env. Enable the vector-optimized configuration "
            "in the Aura console, or delete it and create it again"
        )
    ctx.log(f"Aura instance {instance_id} is vector-optimized.")


def _parallel(
    instances: Sequence[AuraInstance], work: Callable[[AuraInstance], None]
) -> list[Outcome]:
    """Run ``work`` on each instance at the same time. An InfraError in one is
    that instance's outcome and never reaches the other."""

    def attempt(inst: AuraInstance) -> Outcome:
        try:
            work(inst)
        except InfraError as err:
            return Outcome(inst, err)
        except (OSError, EnvFileError) as err:
            reason = getattr(err, "strerror", None) or str(err)
            return Outcome(inst, InfraError(f"{type(err).__name__}: {reason}"))
        return Outcome(inst)

    if not instances:
        return []
    with ThreadPoolExecutor(max_workers=len(instances)) as pool:
        return list(pool.map(attempt, instances))


def _report(ctx: Context, action: str, outcomes: Sequence[Outcome]) -> None:
    """Print each instance's outcome, then raise when any failed.

    A run on one instance raises that instance's own error. A run on both raises
    one error that names each failed instance and its reason.
    """
    failed = [o for o in outcomes if o.error is not None]
    if len(outcomes) > 1:
        for o in outcomes:
            ctx.log(f"{o.instance.label}: {'failed' if o.error else 'ok'}")
    if not failed:
        return
    if len(outcomes) == 1 and failed[0].error is not None:
        raise failed[0].error
    reasons = "; ".join(f"{o.instance.label}: {o.error}" for o in failed)
    raise InfraError(f"aura {action} failed. {reasons}")


def _require_distinct(ctx: Context) -> None:
    """Refuse when the two instances share a name or a recorded id.

    It checks both instances, also when an action names one with ``--only``,
    because a dev instance that is the scored one would let a dev build or delete
    reach the scored graph.
    """
    names = [ctx.get(i.key("AURA_INSTANCE_NAME")) for i in BOTH]
    if len(set(names)) != len(names):
        raise InfraConfigError(
            f"Both instances are named {names[0]}. Set AURA_INSTANCE_NAME and "
            "TWO_AURA_INSTANCE_NAME to two different names"
        )
    ids = [ctx.get(i.id_key) for i in BOTH]
    if all(ids) and len(set(ids)) != len(ids):
        raise InfraConfigError(
            f"Both instances have the id {ids[0]}. Correct AURA_INSTANCE_ID and "
            "TWO_AURA_INSTANCE_ID before any action"
        )


def _create(ctx: Context, scope: list[str], instances: Sequence[AuraInstance]) -> int:
    """Find each instance first, ask once, then create or reuse them in parallel."""
    _require_distinct(ctx)
    found: dict[AuraInstance, str | None] = {}
    outcomes: dict[AuraInstance, Outcome] = {}
    for inst in instances:
        try:
            found[inst] = instance_by_name(ctx, scope, inst)
        except InfraError as err:
            outcomes[inst] = Outcome(inst, err)
    new = [i for i, instance_id in found.items() if instance_id is None]
    size: list[str] = []
    if new:
        size = _create_confirms(ctx, new)

    def work(inst: AuraInstance) -> None:
        instance_id = found[inst]
        if instance_id is None:
            _make(ctx, scope, inst, size)
            return
        ctx.log(
            f"{inst.label}: Aura instance {ctx.get(inst.key('AURA_INSTANCE_NAME'))} "
            f"already exists with id {instance_id}."
        )
        _reuse(ctx, scope, inst, instance_id)

    done = {o.instance: o for o in _parallel(list(found), work)}
    ordered = [outcomes.get(i) or done[i] for i in instances]
    _report(ctx, "create", ordered)
    return _record_ids(ctx, instances)


def _create_confirms(ctx: Context, new: Sequence[AuraInstance]) -> list[str]:
    """Ask about the settings create replaces, then once about the cost.

    Returns the size arguments of the create call.
    """
    tier = ctx.get("AURA_TIER")
    size: list[str] = []
    if tier == "free":
        cost = "Aura Free costs nothing but pauses when idle."
    else:
        ctx.require_env("AURA_REGION")
        memory = ctx.get("AURA_MEMORY")
        size = [
            "--cloud-provider", ctx.get("AURA_CLOUD_PROVIDER"),
            "--region", ctx.get("AURA_REGION"),
            "--memory", memory,
            "--vector-optimized",
        ]  # fmt: skip
        cost = (
            f"Aura {tier} at {memory}, vector-optimized, bills roughly $65 per GB "
            "per month while running, for each instance."
            if len(new) > 1
            else f"Aura {tier} at {memory}, vector-optimized, bills roughly $65 per "
            "GB per month while running."
        )
    stored_values = _file_values(ctx)
    for inst in new:
        stored = [key for key in inst.neo4j_keys if stored_values.get(key)]
        if stored:
            # Ask before the create. Its output holds the only copy of the password.
            ctx.confirm(
                f"{ctx.env_file} already holds {', '.join(stored)}, which may point "
                "at the local Docker database. create replaces them with the Aura "
                "login."
            )
    names = " and ".join(ctx.get(i.key("AURA_INSTANCE_NAME")) for i in new)
    noun = "instances" if len(new) > 1 else "instance"
    ctx.confirm(f"Create Aura {tier} {noun} {names}? {cost}")
    return size


def _record_ids(ctx: Context, instances: Sequence[AuraInstance]) -> int:
    """Record the db ids of ``instances``. A run that failed never reaches here."""
    return aura_ids.record_ids(ctx, instances)


def _cli(ctx: Context, inst: AuraInstance, args: Sequence[str]) -> None:
    """Run one neo4j-cli command and print its output under the instance label."""
    done = ctx.execute(args)
    text = (done.stdout + done.stderr).strip()
    if text:
        _say(f"[{inst.label}] " + text.replace("\n", f"\n[{inst.label}] "))
    if done.returncode != 0:
        raise InfraError(f"neo4j-cli failed with exit code {done.returncode}")


def _delete(
    ctx: Context, scope: list[str], inst: AuraInstance, instance_id: str
) -> None:
    # Captured, so a not-found reply can count as already deleted.
    done = ctx.execute(["neo4j-cli", "aura", "instance", "delete", instance_id,
                        *scope, "--rw", "--yes", "--force"])  # fmt: skip
    text = (done.stdout + done.stderr).strip()
    if done.returncode == 0:
        with _LOCK:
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
    if stored.get(inst.id_key) == instance_id:
        cleared[inst.id_key] = ""
    if _points_at(stored.get(inst.key("NEO4J_URI"), ""), instance_id):
        cleared.update(dict.fromkeys((k for k in inst.neo4j_keys if k in stored), ""))
    else:
        ctx.log(
            f"{inst.key('NEO4J_URI')} in {ctx.env_file} does not point at "
            f"{instance_id}. Keeping the {inst.key('NEO4J_*')} settings."
        )
    if cleared:
        _save(ctx, cleared)
    _remove_id_file(ctx, inst)


def _remove_id_file(ctx: Context, inst: AuraInstance) -> None:
    """Remove the recorded db id of a deleted instance. The instance is already
    gone, so a scratch folder that cannot be found is logged and not raised."""
    try:
        path = aura_ids.scratch_dir(ctx.env) / inst.dbid_file
    except InfraError as err:
        ctx.log(f"{inst.label}: no id file removed: {err}")
        return
    if ctx.dry_run:
        ctx.log(f"[dry-run] Would remove {path}")
        return
    path.unlink(missing_ok=True)


def _without_neo4j(env: Mapping[str, str]) -> dict[str, str]:
    """``env`` without any ``NEO4J_*`` or ``TWO_NEO4J_*`` name. Everything else,
    such as PATH, stays."""
    return {name: value for name, value in env.items()
            if not name.removeprefix("TWO_").startswith("NEO4J_")}  # fmt: skip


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
        with _LOCK:
            sys.stderr.write(done.stderr)
    if done.returncode != 0:
        raise InfraError(f"neo4j-cli failed with exit code {done.returncode}")
    return done.stdout


def _smoke(ctx: Context, instances: Sequence[AuraInstance]) -> int:
    """Query each instance at the same time. A failed query is a FAIL line."""
    passed: dict[AuraInstance, bool] = {}

    def work(inst: AuraInstance) -> None:
        credential = ctx.get(inst.key("AURA_DBMS_CREDENTIAL"))
        try:
            out = _query_credential(ctx, credential, "RETURN 1 AS ok")
        except InfraError:
            passed[inst] = False
            with _LOCK:
                ctx.result(
                    "FAIL",
                    f"{inst.label}: Aura query failed. A Free instance may be "
                    "paused. Run: pharma-infra neo4j aura resume",
                )
            return
        passed[inst] = True
        with _LOCK:
            ctx.log(out.strip())
            ctx.result(
                "PASS",
                f"{inst.label}: Aura instance answers RETURN 1 with credential "
                f"{credential}",
            )

    with ctx.session_log("neo4j_smoke_aura"):
        _parallel(instances, work)
    return 0 if all(passed.get(i) for i in instances) else 1


def _recorded(
    ctx: Context, instances: Sequence[AuraInstance]
) -> tuple[dict[AuraInstance, str], list[Outcome]]:
    """The recorded id of each instance, and a failed outcome for each with none."""
    ids: dict[AuraInstance, str] = {}
    failed: list[Outcome] = []
    for inst in instances:
        try:
            ctx.require_env(inst.id_key)
        except InfraError as err:
            failed.append(Outcome(inst, err))
        else:
            ids[inst] = ctx.get(inst.id_key)
    return ids, failed


def _listed(ids: Mapping[AuraInstance, str]) -> str:
    """The instances and their ids, as one phrase for a prompt."""
    return " and ".join(f"{i} ({inst.label})" for inst, i in ids.items())


def _confirm(ctx: Context, action: str, ids: Mapping[AuraInstance, str]) -> None:
    """One prompt for every instance the action will change."""
    many = len(ids) > 1
    noun = "instances" if many else "instance"
    named = _listed(ids) if many else next(iter(ids.values()))
    match action:
        case "pause":
            ctx.confirm(f"Pause Aura {noun} {named}?")
        case "resume":
            ctx.confirm(
                f"Resume Aura {noun} {named}? "
                "A Professional instance bills at the full rate again."
            )
        case "delete":
            data = "all their data" if many else "all its data"
            ctx.confirm(f"Delete Aura {noun} {named} and {data}?")


def _lifecycle(
    ctx: Context, action: str, scope: list[str], instances: Sequence[AuraInstance]
) -> int:
    """show, pause, resume and delete: one confirm, then both in parallel."""
    _require_distinct(ctx)
    ids, outcomes = _recorded(ctx, instances)
    if ids and action != "show":
        _confirm(ctx, action, ids)
    base = ["neo4j-cli", "aura", "instance"]

    def work(inst: AuraInstance) -> None:
        instance_id = ids[inst]
        match action:
            case "show":
                _cli(ctx, inst, [*base, "get", instance_id, *scope,
                                 "--format", "json"])  # fmt: skip
            case "pause":
                _cli(ctx, inst, [*base, "pause", instance_id, *scope, "--rw"])
            case "resume":
                _cli(ctx, inst, [*base, "resume", instance_id, *scope, "--wait",
                                 "--rw"])  # fmt: skip
            case _:
                _delete(ctx, scope, inst, instance_id)

    done = {o.instance: o for o in _parallel(list(ids), work)}
    failed = {o.instance: o for o in outcomes}
    ordered = [failed.get(i) or done[i] for i in instances]
    _report(ctx, action, ordered)
    return _record_ids(ctx, instances) if action == "resume" else 0


def run(ctx: Context, action: str, only: Neo4jInstance | None = None) -> int:
    """Create, show, pause, resume, smoke-test, delete or record the ids of the
    Aura instances. Both instances unless ``only`` names one.

    Free is $0 and pauses when idle. Professional is roughly $65 per GB per month
    while running, and is created vector-optimized.
    """
    action = ALIASES.get(action, action)
    instances = select(only)
    if action == "record-ids":
        return aura_ids.record_ids(ctx, instances)
    ctx.require_cmd("neo4j-cli")
    if action == "create":
        ctx.require_env("AURA_ORGANIZATION_ID", "AURA_PROJECT_ID")
    ctx.default_env("AURA_TIER", "professional")
    ctx.default_env("AURA_CLOUD_PROVIDER", "azure")
    ctx.default_env("AURA_MEMORY", "4GB")
    for inst in BOTH:
        ctx.default_env(inst.key("AURA_INSTANCE_NAME"), inst.default_name)
        ctx.default_env(inst.key("AURA_DBMS_CREDENTIAL"), inst.default_credential)
    # Scope flags go after the subcommand, where neo4j-cli lists them. A flag
    # is passed only when its setting is set, never with an empty value.
    scope = [part for flag, name in SCOPE_FLAGS if ctx.get(name)
             for part in (flag, ctx.get(name))]  # fmt: skip
    match action:
        case "create":
            return _create(ctx, scope, instances)
        case "smoke":
            return _smoke(ctx, instances)
        case "show" | "pause" | "resume" | "delete":
            return _lifecycle(ctx, action, scope, instances)
        case _:
            raise InfraError(f"unknown aura action {action}")


def register(group: CommandGroup) -> None:
    parser = group.command(
        "aura",
        "manage the two Aura instances",
        EPILOG,
        lambda args, ctx: run(ctx, args.action, _only(args.only)),
    )
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument(
        "--only",
        choices=[i.value for i in Neo4jInstance],
        help="act on one instance, scored or dev; the default is both",
    )


def _only(value: str | None) -> Neo4jInstance | None:
    return Neo4jInstance(value) if value else None
