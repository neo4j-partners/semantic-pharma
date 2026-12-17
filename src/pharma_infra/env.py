"""``pharma-infra env migrate|check``: the root ``.env`` as the one settings file.

``migrate`` copies credentials from the old files in the secrets directory
into ``.env``: the role OAuth profiles in ``databrickscfg``, the Fabric app
registrations in ``fabric_principals.env`` and the Aura login in ``aura.env``.
It prints names only and never overwrites a value that is already set, unless
``--overwrite`` is given. The old files stay until you delete them.

``check`` reports problems with ``.env`` by name: a missing file, loose file
permissions, a file git would commit, names the shell overrides, names in
``.env.sample`` that ``.env`` lacks, old files that still exist, and role
Databricks and Fabric secrets that expire soon, expire today or have expired.
"""

from __future__ import annotations

import argparse
import re
import stat
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from pharma_infra.core.cli import CommandGroup, add_group
from pharma_infra.core.context import Context, InfraConfigError
from pharma_infra.core.roles import role_names
from pharma_settings import SAMPLE_ENV_FILE, read_env_file, shell_overrides
from pharma_settings.databricks_profiles import ConfigFileError, read_profiles

DEFAULT_SECRETS_DIR = Path("~/.config/semantic-pharma")
DATABRICKS_CFG = "databrickscfg"
FABRIC_ENV = "fabric_principals.env"
AURA_ENV = "aura.env"
AURA_KEYS = ("AURA_INSTANCE_ID", "NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")
LEGACY_FILES = (DATABRICKS_CFG, FABRIC_ENV, AURA_ENV)
NOTE = "Copied by pharma-infra env migrate"
EXPIRY_WARN_DAYS = 14
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

MIGRATE_EPILOG = """\
Reads the old credential files from --from (default $PHARMA_SECRETS_DIR, then
~/.config/semantic-pharma) and writes their values to .env:

  databrickscfg          [role_<role>] client_id and client_secret
                         -> PHARMA_DBX_<ROLE>_CLIENT_ID, PHARMA_DBX_<ROLE>_CLIENT_SECRET
                         host -> DATABRICKS_HOST when .env has none
  fabric_principals.env  AZURE_TENANT_ID, PHARMA_FABRIC_<ROLE>_CLIENT_ID and _SECRET
  aura.env               AURA_INSTANCE_ID, NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD

A name that already holds a different value in .env is kept and listed, so the
local Docker NEO4J_* settings survive. --overwrite replaces them. Only names are
printed. The old files are not deleted.
"""

CHECK_EPILOG = """\
Exits 1 when .env is missing, readable by other users, or not ignored by git.
Lists by name, without failing: names the shell overrides, names in .env.sample
that .env lacks, and old credential files that still exist.

For each role whose PHARMA_DBX_<ROLE>_CLIENT_SECRET is set, reads
PHARMA_DBX_<ROLE>_SECRET_EXPIRES (YYYY-MM-DD in UTC, or "never"). Warns when
the secret expires in 1 to 14 days. Exits 1 when it expires today, has
expired, or the date is malformed.
An empty date is listed, without failing. Run pharma-infra databricks
principals create to fill it.

The same rules apply to each role's Fabric secret, read from
PHARMA_FABRIC_<ROLE>_CLIENT_SECRET and PHARMA_FABRIC_<ROLE>_SECRET_EXPIRES.
pharma-infra fabric principals create writes the date, and fills an empty one from
Entra. Create replaces an expired Fabric secret by itself. A Fabric date of
"never" fails, because an Entra secret always has an end date.
"""


def _secrets_dir(ctx: Context, source: Path | None) -> Path:
    raw = source or ctx.get("PHARMA_SECRETS_DIR") or DEFAULT_SECRETS_DIR
    return Path(raw).expanduser()


def _from_databrickscfg(ctx: Context, path: Path) -> dict[str, str]:
    try:
        profiles = read_profiles(path)
    except ConfigFileError as err:
        raise InfraConfigError(str(err)) from err
    found: dict[str, str] = {}
    for names in role_names():
        name = f"role_{names.role.value.lower()}"
        profile = profiles.get(name)
        if profile is None:
            ctx.warn(f"{path.name} has no [{name}] profile")
            continue
        if profile.client_id:
            found[names.dbx_client_id_key] = profile.client_id
        if profile.client_secret:
            found[names.dbx_client_secret_key] = profile.client_secret
        if profile.host and "DATABRICKS_HOST" not in found:
            found["DATABRICKS_HOST"] = profile.host
    return found


def _from_fabric_env(path: Path) -> dict[str, str]:
    keys = {"AZURE_TENANT_ID"}
    for names in role_names():
        if names.fabric:
            keys |= {names.fabric.client_id, names.fabric.client_secret}
    return {k: v for k, v in read_env_file(path).items() if k in keys and v}


def _from_aura_env(path: Path) -> dict[str, str]:
    return {k: v for k, v in read_env_file(path).items() if k in AURA_KEYS and v}


def migrate(ctx: Context, source: Path | None, overwrite: bool) -> int:
    """Copy the old credential files into .env. Prints names, never values."""
    folder = _secrets_dir(ctx, source)
    current = read_env_file(ctx.env_file) if ctx.env_file.is_file() else {}
    readers = {
        DATABRICKS_CFG: lambda p: _from_databrickscfg(ctx, p),
        FABRIC_ENV: _from_fabric_env,
        AURA_ENV: _from_aura_env,
    }
    incoming: dict[str, str] = {}
    for name, reader in readers.items():
        path = folder / name
        if not path.is_file():
            ctx.log(f"{path} does not exist. Skipping it.")
            continue
        values = reader(path)
        ctx.log(f"{path}: found {', '.join(sorted(values)) or 'nothing'}")
        incoming.update(values)
    if "DATABRICKS_HOST" in incoming and current.get("DATABRICKS_HOST"):
        if current["DATABRICKS_HOST"].rstrip("/") != incoming["DATABRICKS_HOST"].rstrip(
            "/"
        ):
            ctx.warn("DATABRICKS_HOST in .env differs from the role profiles' host")
        incoming.pop("DATABRICKS_HOST")
    writes = {}
    kept = []
    for key, value in incoming.items():
        if current.get(key) == value:
            continue
        if current.get(key) and not overwrite:
            kept.append(key)
            continue
        writes[key] = value
    if kept:
        ctx.warn(
            "Kept the values already in .env for: "
            + ", ".join(sorted(kept))
            + ". Re-run with --overwrite to replace them."
        )
    if not writes:
        ctx.log(f"{ctx.env_file} already holds every migrated value.")
        return 0
    ctx.save_env(writes, NOTE)
    ctx.log(
        f"Run pharma-infra env check, then delete the old files in {folder} "
        "once every tool works from .env."
    )
    return 0


def check(ctx: Context, today: date | None = None) -> int:
    """Report .env problems by name.

    Exits 1 on a missing or loose file, or an expired or malformed role
    secret expiry. ``today`` is the UTC date, for tests.
    """
    path = ctx.env_file
    failures = 0
    if not path.is_file():
        ctx.result("FAIL", f"{path} does not exist. Copy .env.sample to .env.")
        return 1
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        ctx.result("FAIL", f"{path} is mode {mode:o}. Run: chmod 600 {path}")
        failures += 1
    else:
        ctx.result("PASS", f"{path} is mode {mode:o}")
    overridden = shell_overrides(ctx.env, path)
    if overridden:
        ctx.result(
            "INFO", "The shell overrides these .env names: " + ", ".join(overridden)
        )
    names = read_env_file(path)
    if SAMPLE_ENV_FILE.is_file():
        missing = sorted(set(read_env_file(SAMPLE_ENV_FILE)) - set(names))
        if missing:
            ctx.result(
                "INFO", ".env lacks these .env.sample names: " + ", ".join(missing)
            )
    folder = _secrets_dir(ctx, None)
    left = [name for name in LEGACY_FILES if (folder / name).is_file()]
    if left:
        ctx.result(
            "INFO",
            f"Old credential files remain in {folder}: {', '.join(left)}. "
            "Run pharma-infra env migrate, then delete them.",
        )
    failures += _check_expiry(ctx, names, today or datetime.now(UTC).date())
    return 0 if failures == 0 else 1


def _iso_date(raw: str) -> date | None:
    """``raw`` as a date when it is exactly YYYY-MM-DD, else None."""
    if not ISO_DATE.fullmatch(raw):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:  # Shaped like a date but not one, such as 2027-02-30.
        return None


def _days(count: int) -> str:
    return f"{count} day" if count == 1 else f"{count} days"


@dataclass(frozen=True)
class _Secret:
    """One stored secret, the key of its expiry date and the command that renews it.

    ``replaces_expired`` is true when the command swaps out an expired secret by
    itself. ``never_ok`` is true when the platform can issue a secret with no end.
    """

    secret_key: str
    expires_key: str
    command: str
    replaces_expired: bool
    never_ok: bool


def _stored_secrets() -> list[_Secret]:
    """Each role's Databricks secret, then its Fabric secret when it has one."""
    found = []
    for role in role_names():
        found.append(
            _Secret(
                role.dbx_client_secret_key,
                role.dbx_secret_expires_key,
                "pharma-infra databricks principals create",
                replaces_expired=False,
                never_ok=True,
            )
        )
        if role.fabric:
            found.append(
                _Secret(
                    role.fabric.client_secret,
                    role.fabric.secret_expires,
                    "pharma-infra fabric principals create",
                    replaces_expired=True,
                    never_ok=False,
                )
            )
    return found


def _check_expiry(ctx: Context, values: dict[str, str], today: date) -> int:
    """Report each set role secret's expiry by name. Returns the failure count."""
    failures = 0
    for secret in _stored_secrets():
        if not values.get(secret.secret_key):
            continue
        key = secret.expires_key
        raw = values.get(key, "")
        if not raw:
            ctx.result("INFO", f"{key} is empty. Run {secret.command} to fill it.")
            continue
        if raw == "never" and secret.never_ok:
            ctx.result("INFO", f"{key}: the secret never expires.")
            continue
        expires = _iso_date(raw)
        if expires is None:
            form = "YYYY-MM-DD form or never" if secret.never_ok else "YYYY-MM-DD form"
            ctx.result("FAIL", f"{key} is not a date in {form}.")
            failures += 1
            continue
        days = (expires - today).days
        renew = (
            f"Empty {secret.secret_key} in .env and run {secret.command} "
            "for a new secret."
        )
        replace = f"Run {secret.command} for a new secret."
        fail_renew = replace if secret.replaces_expired else renew
        if days < 0:
            ctx.result(
                "FAIL", f"{key}: the secret expired {_days(-days)} ago. {fail_renew}"
            )
            failures += 1
        elif days == 0:
            # The UTC expiry time may already have passed today.
            ctx.result("FAIL", f"{key}: the secret expires today. {fail_renew}")
            failures += 1
        elif days <= EXPIRY_WARN_DAYS:
            ctx.result("WARN", f"{key}: the secret expires in {_days(days)}. {renew}")
        else:
            ctx.result("PASS", f"{key}: the secret expires in {_days(days)}")
    return failures


def register(
    platforms: argparse._SubParsersAction[argparse.ArgumentParser],
    flags: argparse.ArgumentParser,
) -> None:
    group: CommandGroup = add_group(platforms, flags, "env", "the root .env settings")
    parser = group.command(
        "migrate",
        "copy the old credential files into .env",
        MIGRATE_EPILOG,
        lambda args, ctx: migrate(ctx, args.source, args.overwrite),
    )
    parser.add_argument(
        "--from", dest="source", type=Path, help="the old secrets directory"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="replace values already in .env"
    )
    group.command(
        "check",
        "check .env and list overridden names",
        CHECK_EPILOG,
        lambda args, ctx: check(ctx),
    )
