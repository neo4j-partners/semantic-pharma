"""Databricks SQL warehouse construction for the agent harness."""

from __future__ import annotations

from typing import Any

from pharma_eval.agent.config import DatabricksEndpoint
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import (
    DbApiBackend,
    DbApiConnection,
)
from pharma_semantic.shared.manifest import DATABRICKS_PREFIX
from pharma_semantic.shared.tool_contract import Platform


def databricks_backend(endpoint: DatabricksEndpoint) -> DbApiBackend:
    """Databricks SQL warehouse via databricks-sql-connector and OAuth M2M.

    Each principal signs in with its role's client id and secret from the environment.
    """
    from databricks import sql as dbsql
    from databricks.sdk.core import oauth_service_principal
    from databricks.sdk.errors import DatabricksError

    def connect(principal: Principal, timeout_s: int) -> DbApiConnection:
        if (profile := principal.databricks) is None:
            raise ConfigError(
                f"principal {principal.name} has no Databricks credentials"
            )
        config = profile.sdk_config(endpoint.url)

        def credentials_provider() -> Any:
            return oauth_service_principal(config)

        conn: DbApiConnection = dbsql.connect(
            server_hostname=endpoint.host,
            http_path=endpoint.http_path,
            credentials_provider=credentials_provider,
            # Pin the default catalog, so a two-part name such as metrics.x never
            # resolves into pharma_semantic, whatever the workspace default is.
            catalog=DATABRICKS_PREFIX,
            session_configuration={"STATEMENT_TIMEOUT": str(timeout_s)},
        )
        return conn

    return DbApiBackend(
        platform=Platform.DATABRICKS,
        connect=connect,
        driver_errors=(dbsql.exc.Error,),
        connect_errors=(ConfigError, DatabricksError),
        connection_errors=(dbsql.exc.InterfaceError, dbsql.exc.OperationalError),
    )
