"""The operator's Snowflake setup in two stages [snowflake.md steps 0.5 to 9.1].

    uv run scripts/snowflake_setup.py prepare
    uv run scripts/snowflake_setup.py deploy

``prepare`` needs the generated files under data/, of the version that
contracts/tables.json pins, and a ``snow`` connection with ACCOUNTADMIN. It
creates the database PHARMA_BENCH, uploads the files and loads them, runs the
roles, governance and deploy role scripts, makes one key pair per service user,
fills .env, checks access with the preflight, freezes the native catalog and
compiles the layer. It stops there so that the deploy plan can be
reviewed. ``deploy`` runs the reviewed plan and the preflight with the layer
checks.

It never names NEO4J_FIELD_SEMANTIC_PHARMA, which is another user's database, and
it stops if a script or a plan does. It also stops if PHARMA_BENCH exists and it
did not make it. The roles, users and warehouse are account-wide.

``--dry-run`` prints each command and changes nothing. ``--yes`` skips the
confirmation. Both stages are safe to run again. ``prepare`` loads every table
again, so run ``deploy`` again after it. It also sets each user's public key from
the key files in ``--key-dir``, so run it where those files are.

It does not run the arm S tools or compare golden answers.
UNTESTED against Snowflake.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import contextlib
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from pharma_eval.agent.principals import (
    SnowflakeCredentials,
    load_deployer_principal,
    load_principals,
    load_snowflake_auditor,
)
from pharma_eval.agent.sf_plan import (
    LAYER_SCHEMA,
    PLAN_FILE,
    SNAPSHOT_FILE,
)
from pharma_eval.sf.catalog import NATIVE_CATALOG
from pharma_eval.warehouse_names import COMMITTED_DATABASE, TABLES_CONTRACT
from pharma_infra.core.context import REPO_DIR, Context, InfraConfigError, InfraError
from pharma_load.content_hash import file_problem
from pharma_load.manifest import ManifestError, load_manifest
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import EnvFileError, read_env_file

# The user's own database. The one the committed files name belongs to another
# user, so nothing this script runs may name it.
DATABASE = "PHARMA_BENCH"
# Marks the database as made by this script.
DATABASE_COMMENT = "Made by scripts/snowflake_setup.py"
WAREHOUSE = "PHARMA_BENCH_WH"
# The load needs it before snowflake_roles.sql runs, so it is made here too.
CREATE_WAREHOUSE = (
    f"CREATE WAREHOUSE IF NOT EXISTS {WAREHOUSE} WITH WAREHOUSE_SIZE = XSMALL "
    "AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE"
)
ACCOUNT_ROLES = (
    "FIELD_SALES",
    "COMP_ANALYST",
    "MARKET_ACCESS",
    "SUPPLY_PLANNER",
    "PHARMA_DATA_READER",
    "PHARMA_LAYER_READER",
    "PHARMA_AUDITOR",
    "PHARMA_DEPLOYER",
)
MANIFEST = REPO_DIR / "data" / "manifest.json"
PIN = TABLES_CONTRACT
ADMIN_ROLE = "ACCOUNTADMIN"
# Not under ~/.snowflake: once that folder exists, snow reads its config there.
KEY_DIR = Path.home() / ".pharma" / "snowflake-keys"
PLAN_DIR = REPO_DIR / "runs-local" / "snowflake-layer"
PRINCIPALS = REPO_DIR / "eval" / "config" / "principals.yaml"
SQL_DIR = REPO_DIR / "infra" / "snowflake"
SCRIPTS = (
    "snowflake_roles.sql",
    "snowflake_governance.sql",
    "snowflake_deploy_role.sql",
)
SNOW_SQL = ("snow", "sql", "--enable-templating", "NONE")
# snow lets these override the connection, so it never sees the ones in .env.
HARNESS_ONLY = ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_DATABASE")
SF_CLI = (sys.executable, "-m", "pharma_eval.sf.cli")
PREFLIGHT = (sys.executable, "-m", "pharma_eval.agent.cli", "snowflake-preflight")


@dataclass(frozen=True)
class ServiceUser:
    name: str
    key_file: str


@dataclass(frozen=True)
class Load:
    """A load script, the stage it copies from and the files that go there."""

    script: str
    stage: str
    platform: Platform


LOADS = (
    Load("snowflake_load.sql", "LOAD", Platform.DATABRICKS),
    Load("snowflake_supply_load.sql", "SUPPLY_LOAD", Platform.FABRIC),
)


BENCH = ServiceUser("PHARMA_BENCH_SVC", "bench.p8")
AUDITOR = ServiceUser("PHARMA_AUDITOR_SVC", "auditor.p8")
DEPLOYER = ServiceUser("PHARMA_DEPLOYER_SVC", "deployer.p8")


@dataclass(frozen=True)
class Setup:
    ctx: Context
    key_dir: Path
    catalog: Path = NATIVE_CATALOG
    plan_dir: Path = PLAN_DIR
    manifest: Path = MANIFEST
    sql_dir: Path = SQL_DIR
    pin: Path = PIN


class _Pin(BaseModel):
    """The field of contracts/tables.json that names the data version."""

    manifest_hash: str


class _Connection(BaseModel):
    """What ``snow connection test`` reports."""

    status: str = Field(alias="Status")
    account: str = Field(alias="Account")
    role: str = Field(alias="Role")


class _Database(BaseModel):
    name: str
    comment: str | None = None


class _View(BaseModel):
    name: str


_CONNECTION = TypeAdapter(_Connection)
_DATABASES = TypeAdapter(list[_Database])
_VIEWS = TypeAdapter(list[_View])


def _snow(ctx: Context) -> Context:
    """The context that starts snow."""
    env = {n: v for n, v in ctx.env.items() if n not in HARNESS_ONLY}
    return replace(ctx, env=env)


def _read(ctx: Context, args: Sequence[str], placeholder: str) -> str:
    """A command's output. ``snow`` puts its error text on stdout, so a failure
    carries both streams. A dry run returns the placeholder."""
    done = ctx.execute(args)
    if ctx.dry_run:
        return placeholder
    if done.returncode != 0:
        text = f"{done.stdout}{done.stderr}".strip()
        raise InfraError(f"{args[0]} failed with exit code {done.returncode}: {text}")
    return done.stdout


def _parse[T](adapter: TypeAdapter[T], text: str) -> T:
    try:
        return adapter.validate_json(text)
    except ValidationError as exc:
        raise InfraError(f"unexpected answer from snow: {exc}") from exc


def _query(ctx: Context, sql: str, placeholder: str) -> str:
    args = (*SNOW_SQL, "--format", "json", "-q", sql)
    return _read(_snow(ctx), args, placeholder)


def _statement(ctx: Context, sql: str) -> None:
    _snow(ctx).run((*SNOW_SQL, "-q", sql))


def check_connection(ctx: Context) -> str:
    """The account of the ``snow`` connection, which must use ACCOUNTADMIN."""
    placeholder = f'{{"Status": "OK", "Account": "<account>", "Role": "{ADMIN_ROLE}"}}'
    answer = _read(
        _snow(ctx), ("snow", "connection", "test", "--format", "json"), placeholder
    )
    connection = _parse(_CONNECTION, answer)
    if connection.status != "OK" or connection.role != ADMIN_ROLE:
        raise InfraError(
            f"the snow connection must work with role {ADMIN_ROLE}. It reports "
            f"status {connection.status} and role {connection.role}."
        )
    return connection.account


def check_names(paths: Sequence[Path]) -> None:
    """Stop before anything runs if a file names the other user's database."""
    named = [
        path.name
        for path in paths
        if COMMITTED_DATABASE in path.read_text(encoding="utf-8").upper()
    ]
    if named:
        raise InfraConfigError(
            f"{', '.join(named)}: names {COMMITTED_DATABASE}, which is another "
            "user's database"
        )


def data_folders(manifest_path: Path) -> dict[Platform, list[Path]]:
    """The folders that hold each platform's files. Every file is checked before
    anything changes, since a copy of a missing file loads no rows and a copy of
    an edited file loads rows the manifest does not describe."""
    try:
        manifest = load_manifest(manifest_path)
    except ManifestError as exc:
        raise InfraConfigError(f"{exc}. Generate the data first.") from exc
    missing = [table.rel_path for table in manifest.tables if not table.path.is_file()]
    if missing:
        raise InfraConfigError(
            f"{manifest.root} lacks {', '.join(missing)}. Generate the data first."
        )
    problems = [
        problem
        for table in manifest.tables
        if (
            problem := file_problem(
                table.qualified_name,
                table.path,
                table.content_hash,
                [(column.name, str(column.type)) for column in table.columns],
            )
        )
    ]
    if problems:
        raise InfraConfigError(
            "the data files do not match the manifest:\n" + "\n".join(problems)
        )
    return {
        load.platform: sorted(
            {table.path.parent for table in manifest.for_platform(load.platform)}
        )
        for load in LOADS
    }


def check_pin(manifest_path: Path, pin_path: Path) -> None:
    """Stop unless the manifest is the data version the committed pin names, so
    data generated with another seed or code is never uploaded."""
    try:
        manifest = load_manifest(manifest_path)
    except ManifestError as exc:
        raise InfraConfigError(f"{exc}. Generate the data first.") from exc
    try:
        pin = _Pin.model_validate_json(pin_path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise InfraConfigError(f"{pin_path} cannot be read") from exc
    if pin.manifest_hash != manifest.manifest_hash:
        raise InfraConfigError(
            f"{pin_path} pins another manifest_hash than {manifest_path}. "
            "Generate the data the pin names first."
        )


def check_database(ctx: Context) -> None:
    """Stop if the database exists and this script did not make it."""
    answer = _query(ctx, f"SHOW DATABASES LIKE '{DATABASE}'", "[]")
    for found in _parse(_DATABASES, answer):
        # LIKE treats _ as a wildcard, so other names can come back.
        if found.name == DATABASE and found.comment != DATABASE_COMMENT:
            raise InfraError(
                f"the database {DATABASE} exists and this script did not make it, "
                "so nothing is changed. Ask its owner."
            )


def _run_script(setup: Setup, name: str) -> None:
    # Named, so no script runs on the connection's default warehouse.
    args = (*SNOW_SQL, "--warehouse", WAREHOUSE, "-f", str(setup.sql_dir / name))
    _snow(setup.ctx).run(args)


def load_data(setup: Setup, folders: dict[Platform, list[Path]]) -> None:
    """Make the database, upload the files and replace every table with them."""
    ctx = setup.ctx
    _statement(ctx, CREATE_WAREHOUSE)
    _statement(
        ctx,
        f"CREATE DATABASE IF NOT EXISTS {DATABASE} COMMENT = '{DATABASE_COMMENT}'",
    )
    _statement(ctx, f"CREATE SCHEMA IF NOT EXISTS {DATABASE}.STAGING")
    for load in LOADS:
        stage = f"{DATABASE}.STAGING.{load.stage}"
        _statement(
            ctx, f"CREATE STAGE IF NOT EXISTS {stage} FILE_FORMAT = (TYPE = PARQUET)"
        )
        for folder in folders[load.platform]:
            files = f"{folder}/*.parquet"
            args = ("snow", "stage", "copy", files, f"@{stage}", "--overwrite")
            _snow(ctx).run(args)
        _run_script(setup, load.script)


def ensure_key(ctx: Context, path: Path) -> None:
    """An unencrypted PKCS#8 key at ``path``, which the harness reads with no
    passphrase. A key that is already there is kept."""
    if path.exists():
        return
    part = path.with_suffix(".part")
    if not ctx.dry_run:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    ctx.run(
        (
            "openssl",
            "genpkey",
            "-algorithm",
            "RSA",
            "-pkeyopt",
            "rsa_keygen_bits:2048",
            "-out",
            str(part),
        )
    )
    if not ctx.dry_run:
        part.chmod(0o600)
        part.replace(path)


def public_key(ctx: Context, path: Path) -> str:
    """The public key body Snowflake takes: the PEM without its marker lines."""
    pem = _read(ctx, ("openssl", "pkey", "-in", str(path), "-pubout"), "cHVibGlj")
    body = "".join(
        line.strip() for line in pem.splitlines() if not line.startswith("-----")
    )
    try:
        base64.b64decode(body, validate=True)
    except binascii.Error as exc:
        raise InfraError(f"openssl gave no public key for {path}") from exc
    if not body:
        raise InfraError(f"openssl gave no public key for {path}")
    return body


def _sign_ins() -> list[tuple[SnowflakeCredentials, ServiceUser]]:
    """Each Snowflake sign-in in principals.yaml, and the service user it uses."""
    deployer = load_deployer_principal(PRINCIPALS).snowflake
    benchmark = [(p.snowflake, BENCH) for p in load_principals(PRINCIPALS).values()]
    sign_ins = [
        *benchmark,
        (load_snowflake_auditor(PRINCIPALS), AUDITOR),
        (deployer, DEPLOYER),
    ]
    found = [(credentials, user) for credentials, user in sign_ins if credentials]
    if len(found) != len(sign_ins):
        raise InfraConfigError(f"{PRINCIPALS} lacks a snowflake block")
    return found


def settings(account: str, key_dir: Path) -> dict[str, str]:
    """Every Snowflake name the harness reads, and its value."""
    values = {
        "SNOWFLAKE_ACCOUNT": account,
        "SNOWFLAKE_WAREHOUSE": WAREHOUSE,
        "SNOWFLAKE_DATABASE": DATABASE,
    }
    for credentials, user in _sign_ins():
        values[credentials.user_key] = user.name
        values[credentials.private_key_path_key] = str(key_dir / user.key_file)
    return values


def check_settings(ctx: Context, values: dict[str, str]) -> None:
    """Stop if .env or the shell sets a name to another value. A new key folder
    stops here too, before it can replace the keys that .env names."""
    if ctx.dry_run:
        return
    in_file = read_env_file(ctx.env_file) if ctx.env_file.is_file() else {}
    other = sorted(
        name
        for name, value in values.items()
        if {ctx.get(name), in_file.get(name, "")} - {"", value}
    )
    if other:
        raise InfraConfigError(
            f"{', '.join(other)}: already set to another value in {ctx.env_file} or "
            "the shell. For a key path, pass the --key-dir used before. Otherwise "
            "empty or remove each one, then run prepare again."
        )


def freeze_catalog(setup: Setup) -> None:
    """Freeze the native catalog once, before any deploy writes its comments."""
    ctx = setup.ctx
    if setup.catalog.exists():
        ctx.log(f"Kept the frozen catalog {setup.catalog}")
        return
    show = f"SHOW SEMANTIC VIEWS IN SCHEMA {DATABASE}.{LAYER_SCHEMA}"
    if _parse(_VIEWS, _query(ctx, show, "[]")):
        raise InfraError(
            f"the layer is already deployed, so a new freeze would read its comments. "
            f"Restore {setup.catalog} from git or a copy, then run prepare again."
        )
    # A file under the final name is kept by later runs, so it must be whole.
    part = setup.catalog.with_suffix(".part")
    ctx.run((*SF_CLI, "catalog", "--out", str(part)))
    if not ctx.dry_run:
        part.replace(setup.catalog)


def prepare(setup: Setup) -> None:
    ctx = setup.ctx
    ctx.require_cmd("snow", "openssl")
    scripts = (*(load.script for load in LOADS), *SCRIPTS)
    check_names([setup.sql_dir / name for name in scripts])
    folders = data_folders(setup.manifest)
    check_pin(setup.manifest, setup.pin)
    account = check_connection(ctx)
    check_database(ctx)
    values = settings(account, setup.key_dir)
    check_settings(ctx, values)
    users = ", ".join(user.name for user in (BENCH, AUDITOR, DEPLOYER))
    ctx.confirm(
        f"On {account}: create the database {DATABASE} if it is not there and "
        "replace its tables with the files under data/. Create or change these "
        f"account-wide objects: the warehouse {WAREHOUSE}, the roles "
        f"{', '.join(ACCOUNT_ROLES)} and the users {users}. Give PHARMA_DEPLOYER the "
        f"data tables, replace the users' public keys and write {ctx.env_file}."
    )
    if not ctx.dry_run:  # the tables are about to change under the deployed layer
        (setup.plan_dir / SNAPSHOT_FILE).unlink(missing_ok=True)
    load_data(setup, folders)
    for script in SCRIPTS:
        _run_script(setup, script)
    for user in (BENCH, AUDITOR, DEPLOYER):
        key = setup.key_dir / user.key_file
        ensure_key(ctx, key)
        body = public_key(ctx, key)
        _statement(ctx, f"ALTER USER {user.name} SET RSA_PUBLIC_KEY = '{body}'")
    ctx.save_env(values, note="Snowflake, set by scripts/snowflake_setup.py")
    ctx.run((sys.executable, "-m", "pharma_eval.fingerprints"))
    # Without a plan directory the preflight leaves the layer out. It signs in as
    # every role and the auditor, and checks the data and the secure views.
    ctx.run(PREFLIGHT)
    freeze_catalog(setup)
    out = str(setup.plan_dir)
    ctx.run((*SF_CLI, "compile", "--catalog", str(setup.catalog), "--out", out))
    ctx.log(
        f"\nReady. Review {setup.plan_dir / PLAN_FILE} and the SQL beside it, then "
        "run:\n  uv run scripts/snowflake_setup.py deploy"
    )


def deploy(setup: Setup) -> None:
    ctx = setup.ctx
    plan = setup.plan_dir / PLAN_FILE
    if not ctx.dry_run and not plan.is_file():
        raise InfraConfigError(f"{plan} is missing. Run prepare first.")
    check_names(sorted(p for p in setup.plan_dir.glob("**/*") if p.is_file()))
    ctx.confirm(f"Deploy the reviewed plan {plan} to Snowflake.")
    plan_dir = ("--plan-dir", str(setup.plan_dir))
    try:
        ctx.run((*SF_CLI, "deploy", *plan_dir))
    except InfraError as exc:
        raise InfraError(
            f"{exc}. The layer can be left half built. Run deploy again before "
            "anything else."
        ) from exc
    ctx.run((*PREFLIGHT, *plan_dir))
    ctx.log(
        "\nThe layer is deployed and checked. Keep and commit "
        f"{setup.catalog}. Steps 9.2 to 9.4 of snowflake.md are next."
    )


STAGES: dict[str, Callable[[Setup], None]] = {"prepare": prepare, "deploy": deploy}


def main(
    argv: Sequence[str] | None = None,
    make_context: Callable[..., Context] = Context.create,
) -> int:
    parser = argparse.ArgumentParser(
        prog="snowflake_setup.py", description="Set up and check Snowflake."
    )
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--dry-run", action="store_true", help="print, change nothing")
    parser.add_argument("--yes", action="store_true", help="do not ask to confirm")
    parser.add_argument("--key-dir", type=Path, default=KEY_DIR)
    args = parser.parse_args(argv)
    try:
        ctx = make_context(dry_run=args.dry_run, assume_yes=args.yes)
        # The commands name eval/config and data/ from the repository root.
        with contextlib.chdir(REPO_DIR):
            key_dir = args.key_dir.expanduser().resolve()
            STAGES[args.stage](Setup(ctx, key_dir, manifest=MANIFEST, pin=PIN))
    except (InfraConfigError, EnvFileError) as exc:
        print(f"config error: {exc}", file=sys.stderr)  # noqa: T201
        return 2
    except InfraError as exc:
        print(f"error: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
