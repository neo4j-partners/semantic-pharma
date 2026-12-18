"""Resolve application IDs for the current run."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace

from pharma_eval.warehouse.principals import (
    Principal,
)
from pharma_settings.roles import Role


def resolve_application_ids(
    principals: Mapping[Role, Principal],
    env: Mapping[str, str] | None = None,
    roles: Collection[Role] | None = None,
) -> dict[Role, Principal]:
    """Fill application_id from each role's Databricks client id, offline.

    Only the given roles are resolved, every role by default. The others keep
    application_id None.
    """
    return {
        role: (
            replace(p, application_id=p.databricks.client_id(env))
            if p.databricks is not None and (roles is None or role in roles)
            else p
        )
        for role, p in principals.items()
    }
