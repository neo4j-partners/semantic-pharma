"""Session keys must isolate aliased principals without exposing credentials."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from pharma_eval.warehouse.principals import (
    DatabricksCredentials,
    Principal,
    SnowflakeCredentials,
)
from pharma_eval.warehouse.sql import DbApiBackend
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

PRIVATE = "synthetic-private-marker"
BASE = Principal(
    Role.FIELD_SALES,
    "same-display",
    databricks=DatabricksCredentials("client", PRIVATE),
    snowflake=SnowflakeCredentials(
        user="user", private_key_path=PRIVATE, role="FIELD_SALES"
    ),
    application_id=PRIVATE,
)


@pytest.mark.parametrize(
    "platform,other",
    [
        (
            Platform.SNOWFLAKE,
            replace(
                BASE,
                snowflake=SnowflakeCredentials(
                    user="user", private_key_path="another", role="FIELD_SALES"
                ),
            ),
        ),
        (
            Platform.DATABRICKS,
            replace(BASE, databricks=DatabricksCredentials("client", "another")),
        ),
        (Platform.DATABRICKS, replace(BASE, application_id="another")),
    ],
)
def test_connection_identity_and_targeted_eviction(
    platform: Platform, other: Principal
) -> None:
    first, second, retry = Mock(), Mock(), Mock()
    connect = Mock(side_effect=[first, second, retry])
    backend = DbApiBackend(platform, connect, ())
    try:
        assert backend._connection(BASE, 60) is first
        assert backend._connection(other, 60) is second
        assert backend._connection(replace(BASE), 60) is first
        backend._drop(BASE)
        first.close.assert_called_once_with()
        second.close.assert_not_called()
        assert backend._connection(other, 60) is second
        assert backend._connection(BASE, 60) is retry
        assert connect.call_count == 3
    finally:
        backend.close()
    second.close.assert_called_once_with()
    retry.close.assert_called_once_with()


def test_pool_diagnostics_omit_identity_material(
    caplog: pytest.LogCaptureFixture,
) -> None:
    conn = Mock(name=PRIVATE)
    conn.close.side_effect = OSError(f"socket closed. Config: token={PRIVATE}")
    backend = DbApiBackend(
        Platform.SNOWFLAKE, Mock(name=PRIVATE, return_value=conn), ()
    )
    backend._connection(BASE, 60)
    assert PRIVATE not in repr(backend)
    assert PRIVATE not in repr(backend._key(BASE))
    backend.close()
    assert "same-display" in caplog.text
    assert PRIVATE not in caplog.text
