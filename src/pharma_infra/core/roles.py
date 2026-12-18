"""The four roles and their principal names, read from eval/config/principals.yaml.

Only names come from that file: the service principal display name and the
``.env`` key names that hold each role's Databricks and Fabric credentials.
Secrets live in the root ``.env``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from pharma_infra.core.context import REPO_DIR, InfraConfigError
from pharma_settings.resources import principal_name
from pharma_settings.roles import Role

PRINCIPALS_YAML = REPO_DIR / "eval" / "config" / "principals.yaml"


@dataclass(frozen=True)
class FabricKeys:
    """The ``.env`` names of one role's Entra app credentials for Fabric."""

    tenant_id: str
    client_id: str
    client_secret: str
    secret_expires: str


@dataclass(frozen=True)
class RoleNames:
    """One role: its principal name and the ``.env`` names of its credentials."""

    role: Role
    name: str
    fabric: FabricKeys | None
    dbx_client_id_key: str
    dbx_client_secret_key: str
    dbx_secret_expires_key: str

    @property
    def slug(self) -> str:
        """FIELD_SALES -> field-sales."""
        return self.role.value.lower().replace("_", "-")


def _fabric(role: Role, entry: Any) -> FabricKeys | None:
    """The block's key names.

    ``secret_expires`` defaults to PHARMA_FABRIC_<ROLE>_SECRET_EXPIRES.
    """
    if not entry:
        return None
    try:
        return FabricKeys(
            tenant_id=str(entry["tenant_id"]),
            client_id=str(entry["client_id"]),
            client_secret=str(entry["client_secret"]),
            secret_expires=str(
                entry.get("secret_expires")
                or f"PHARMA_FABRIC_{role.value}_SECRET_EXPIRES"
            ),
        )
    except (KeyError, TypeError) as err:
        raise InfraConfigError(f"{PRINCIPALS_YAML}: bad fabric block: {err}") from err


def _databricks(role: Role, entry: Any) -> tuple[str, str, str]:
    """The block's key names, or the defaults.

    The defaults are PHARMA_DBX_<ROLE>_CLIENT_ID, _CLIENT_SECRET and _SECRET_EXPIRES.
    """
    block = entry if isinstance(entry, dict) else {}
    prefix = f"PHARMA_DBX_{role.value}"
    return (
        str(block.get("client_id") or f"{prefix}_CLIENT_ID"),
        str(block.get("client_secret") or f"{prefix}_CLIENT_SECRET"),
        str(block.get("secret_expires") or f"{prefix}_SECRET_EXPIRES"),
    )


def role_names(
    path: Path = PRINCIPALS_YAML, *, env: Mapping[str, str] = os.environ
) -> list[RoleNames]:
    """Every role in principals.yaml, in the file's order."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = data.get("principals") if isinstance(data, dict) else None
    if not isinstance(entries, dict) or not entries:
        raise InfraConfigError(f"{path} has no principals mapping")
    found = []
    for key, entry in entries.items():
        try:
            role = Role(key)
        except ValueError as err:
            raise InfraConfigError(f"{path}: unknown role {key}") from err
        if not isinstance(entry, dict) or not entry.get("name"):
            raise InfraConfigError(f"{path}: {key} needs a name")
        client_id_key, client_secret_key, expires_key = _databricks(
            role, entry.get("databricks")
        )
        found.append(
            RoleNames(
                role,
                principal_name(role.value, str(entry["name"]), env),
                _fabric(role, entry.get("fabric")),
                client_id_key,
                client_secret_key,
                expires_key,
            )
        )
    return found
