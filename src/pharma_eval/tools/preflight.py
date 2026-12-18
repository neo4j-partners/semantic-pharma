"""Preflight checks for data access by native benchmark tools."""

from collections.abc import Iterable
from pathlib import Path

from pharma_eval.warehouse import governance
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import SqlBackend
from pharma_semantic.shared.tool_contract import Platform


def check_databricks_governance(
    backend: SqlBackend, principals: Iterable[Principal], deployed_sql: Path
) -> None:
    """Verify deployed governance for every supplied principal before inference.

    Call during setup for every Databricks arm, including Genie-only runs.
    A role may have limited information_schema visibility, so governance evidence
    is evaluated over the union of the supplied principals' metadata.
    """
    if backend.platform is not Platform.DATABRICKS:
        raise ConfigError("Governance preflight requires a Databricks SQL backend")
    principals = tuple(principals)
    if not principals:
        raise ConfigError(
            "Databricks governance preflight requires at least one principal"
        )
    expected = governance.load_deployed_governance(deployed_sql)
    governance.check_governance(backend, principals, expected)
