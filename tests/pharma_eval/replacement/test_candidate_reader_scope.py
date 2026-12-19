"""The SLICE.4 reader checks that --live runs before sign-in, on fake reads."""

import dataclasses
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from databricks.sdk.errors import TooManyRequests
from tests.pharma_eval.replacement.test_candidate_live import (
    READER_APP,
    WAREHOUSE,
    write_config,
)
from tests.pharma_eval.replacement.test_live_q1 import UC_READ

from pharma_eval import candidate
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    SHARED_WAREHOUSE,
    EndpointPermissionRow,
    EndpointScopeError,
    GrantRow,
    GrantScopeError,
    OneAttemptClock,
    ReaderGrants,
    ReaderGroup,
    ReaderIdentities,
    ReaderScope,
    ReaderScopeRecord,
    WarehousePermissionRow,
    WarehouseScopeError,
    reader_scope_record,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import DatabricksCredentials
from pharma_semantic.shared.tool_contract import Platform

IDENTITIES = ReaderIdentities(
    app_id=READER_APP,
    groups=[ReaderGroup(name="pharma-readers", membership="direct")],
)
IN_SCOPE = GrantRow(
    grantee=READER_APP,
    privilege="USE_CATALOG",
    on_type="CATALOG",
    on_name="demo_q1",
)
VIEW_ONLY = EndpointPermissionRow(
    endpoint="answering", level="CAN_VIEW", system_endpoint=False
)
CAN_USE = WarehousePermissionRow(principal=READER_APP, level="CAN_USE", inherited=False)


@dataclass
class FakeReads:
    """The five Databricks reads, simulated. Records each call and its clients."""

    grant_rows: tuple[GrantRow, ...] = (IN_SCOPE,)
    endpoint_rows: list[EndpointPermissionRow] = field(
        default_factory=lambda: [VIEW_ONLY]
    )
    warehouse_ids: list[str] = field(default_factory=lambda: [WAREHOUSE])
    acl: list[WarehousePermissionRow] = field(default_factory=lambda: [CAN_USE])
    log: list[tuple[object, ...]] = field(default_factory=list)
    reader: object = field(default_factory=object)
    operator: object = field(default_factory=object)

    def clients(self, config: candidate.LiveConfig) -> candidate.DatabricksClients:
        self.log.append(("clients", config.comparison_id))
        return candidate.DatabricksClients(
            reader=self.reader,  # type: ignore[arg-type]
            operator=self.operator,  # type: ignore[arg-type]
        )

    def identities(self, reader: object, app_id: uuid.UUID) -> ReaderIdentities:
        self.log.append(("identities", self.who(reader), app_id))
        return IDENTITIES

    def grants(
        self,
        reader: object,
        operator: object,
        scope: ReaderScope,
        identities: ReaderIdentities,
    ) -> ReaderGrants:
        self.log.append(
            ("grants", self.who(reader), self.who(operator), scope, identities)
        )
        return ReaderGrants(rows=self.grant_rows, read=UC_READ)

    def endpoints(
        self, reader: object, operator: object
    ) -> list[EndpointPermissionRow]:
        self.log.append(("endpoints", self.who(reader), self.who(operator)))
        return self.endpoint_rows

    def warehouses(self, reader: object, operator: object) -> list[str]:
        self.log.append(("warehouses", self.who(reader), self.who(operator)))
        return self.warehouse_ids

    def warehouse_acl(
        self, operator: object, bench: str
    ) -> list[WarehousePermissionRow]:
        self.log.append(("warehouse_acl", self.who(operator), bench))
        return self.acl

    def who(self, client: object) -> str:
        return {id(self.reader): "reader", id(self.operator): "operator"}[id(client)]

    def reads(self) -> candidate.DatabricksReads:
        return candidate.DatabricksReads(
            clients=self.clients,
            identities=self.identities,
            grants=self.grants,
            endpoints=self.endpoints,
            warehouses=self.warehouses,
            warehouse_acl=self.warehouse_acl,
        )


def checks(
    tmp_path: Path, fake: FakeReads, platform: Platform = Platform.DATABRICKS
) -> ReaderScopeRecord:
    config = candidate.load_live_config(write_config(tmp_path))
    return candidate.reader_scope_checks(config, platform, reads=fake.reads())


def test_the_reads_run_in_order_each_on_its_own_client(tmp_path: Path) -> None:
    fake = FakeReads()
    checks(tmp_path, fake)
    assert fake.log == [
        ("clients", "cmp-1"),
        ("identities", "reader", uuid.UUID(READER_APP)),
        (
            "grants",
            "reader",
            "operator",
            ReaderScope.databricks("demo_q1"),
            IDENTITIES,
        ),
        ("endpoints", "reader", "operator"),
        ("warehouses", "reader", "operator"),
        ("warehouse_acl", "operator", WAREHOUSE),
    ]


def test_a_clean_reach_gives_the_databricks_record(tmp_path: Path) -> None:
    record = checks(tmp_path, FakeReads())
    assert record == reader_scope_record(
        Platform.DATABRICKS, [], [], warehouses=[], unity_catalog=UC_READ
    )
    assert record.unity_catalog_read == UC_READ
    assert record.not_checked


def test_a_grant_out_of_scope_stops_before_the_endpoint_read(tmp_path: Path) -> None:
    wide = GrantRow(
        grantee=READER_APP, privilege="SELECT", on_type="TABLE", on_name="other_cat.s.t"
    )
    fake = FakeReads(grant_rows=(IN_SCOPE, wide))
    with pytest.raises(GrantScopeError, match="other_cat"):
        checks(tmp_path, fake)
    assert [step[0] for step in fake.log] == ["clients", "identities", "grants"]


def test_a_queryable_endpoint_stops_before_the_warehouse_reads(
    tmp_path: Path,
) -> None:
    query = EndpointPermissionRow(
        endpoint="answering", level="CAN_QUERY", system_endpoint=False
    )
    fake = FakeReads(endpoint_rows=[VIEW_ONLY, query])
    with pytest.raises(EndpointScopeError, match="CAN_QUERY"):
        checks(tmp_path, fake)
    assert fake.log[-1][0] == "endpoints"


def test_another_listed_warehouse_stops_before_the_acl_read(tmp_path: Path) -> None:
    fake = FakeReads(warehouse_ids=[WAREHOUSE, SHARED_WAREHOUSE])
    with pytest.raises(WarehouseScopeError, match="shared warehouse"):
        checks(tmp_path, fake)
    assert fake.log[-1][0] == "warehouses"


def test_more_than_can_use_on_the_bench_stops(tmp_path: Path) -> None:
    manage = WarehousePermissionRow(
        principal="pharma-readers", level="CAN_MANAGE", inherited=False
    )
    with pytest.raises(WarehouseScopeError, match="CAN_MANAGE"):
        checks(tmp_path, FakeReads(acl=[CAN_USE, manage]))


def test_snowflake_is_refused_until_its_grant_read_is_built(tmp_path: Path) -> None:
    fake = FakeReads()
    with pytest.raises(ConfigError, match="Snowflake reader grant read is not built"):
        checks(tmp_path, fake, Platform.SNOWFLAKE)
    assert fake.log == []


def test_a_reader_id_that_is_not_a_uuid_is_refused_before_any_read(
    tmp_path: Path,
) -> None:
    config = candidate.load_live_config(write_config(tmp_path))
    assert config.databricks is not None
    bad = config.model_copy(
        update={
            "databricks": config.databricks.model_copy(
                update={"reader_application_id": "not-a-uuid"}
            )
        }
    )
    fake = FakeReads()
    with pytest.raises(ConfigError, match="not a UUID"):
        candidate.reader_scope_checks(bad, Platform.DATABRICKS, reads=fake.reads())
    assert fake.log == []


def profile_file(tmp_path: Path, host: str) -> Path:
    cfg = tmp_path / "databrickscfg"
    cfg.write_text(f"[operator]\nhost = {host}\n")
    return cfg


def test_an_operator_profile_for_another_workspace_is_refused_before_the_sdk(
    tmp_path: Path,
) -> None:
    config = candidate.load_live_config(write_config(tmp_path))
    cfg = profile_file(tmp_path, "https://other.invalid")
    with (
        patch("databricks.sdk.WorkspaceClient") as client,
        patch("databricks.sdk.config.Config") as sdk_config,
        patch.object(DatabricksCredentials, "sdk_config") as reader_config,
        pytest.raises(ConfigError, match="another workspace"),
    ):
        candidate.databricks_clients(config, path=cfg)
    client.assert_not_called()
    sdk_config.assert_not_called()
    reader_config.assert_not_called()


def test_a_missing_operator_profile_is_a_config_error(tmp_path: Path) -> None:
    config = candidate.load_live_config(write_config(tmp_path))
    cfg = tmp_path / "databrickscfg"
    cfg.write_text("[someone-else]\nhost = https://adb-1.azuredatabricks.invalid\n")
    with (
        patch("databricks.sdk.WorkspaceClient") as client,
        pytest.raises(ConfigError, match="Databricks profile operator"),
    ):
        candidate.databricks_clients(config, path=cfg)
    client.assert_not_called()


def test_the_clients_sign_in_once_as_the_reader_and_the_operator(
    tmp_path: Path,
) -> None:
    config = candidate.load_live_config(write_config(tmp_path))
    cfg = profile_file(tmp_path, "https://adb-1.azuredatabricks.invalid/")
    reader_cfg, operator_cfg = Mock(name="reader"), Mock(name="operator")
    with (
        patch("databricks.sdk.WorkspaceClient", side_effect=lambda config: config),
        patch("databricks.sdk.config.Config", return_value=operator_cfg) as sdk_config,
        patch.object(
            DatabricksCredentials, "sdk_config", return_value=reader_cfg
        ) as reader_config,
    ):
        clients = candidate.databricks_clients(config, path=cfg)
    assert clients == candidate.DatabricksClients(
        reader=reader_cfg, operator=operator_cfg
    )
    ((url,), reader_kwargs) = reader_config.call_args
    assert url == "https://adb-1.azuredatabricks.invalid"
    assert isinstance(reader_kwargs["clock"], OneAttemptClock)
    operator_kwargs = dict(sdk_config.call_args.kwargs)
    assert isinstance(operator_kwargs.pop("clock"), OneAttemptClock)
    assert operator_kwargs == {
        "host": "https://adb-1.azuredatabricks.invalid",
        "profile": "operator",
        "config_file": str(cfg),
        "auth_type": "databricks-cli",
    }


@dataclass
class ThrottledReads(FakeReads):
    """The grant read fails as demo.py does on a 429: InfraError from the SDK error."""

    def grants(
        self,
        reader: object,
        operator: object,
        scope: ReaderScope,
        identities: ReaderIdentities,
    ) -> ReaderGrants:
        self.log.append(("grants",))
        error = InfraError("could not read reader grants")
        error.__cause__ = TooManyRequests(
            "slow down", error_code="REQUEST_LIMIT_EXCEEDED"
        )
        raise error


def test_a_throttled_read_stops_as_throttling_not_as_a_scope_failure(
    tmp_path: Path,
) -> None:
    fake = ThrottledReads()
    with pytest.raises(InfraError, match="throttled \\(HTTP 429\\)") as info:
        checks(tmp_path, fake)
    assert "not a reader scope failure" in str(info.value)
    assert isinstance(info.value.__cause__, InfraError)
    assert [entry[0] for entry in fake.log] == ["clients", "identities", "grants"]


def test_a_read_error_that_is_not_a_429_is_raised_unchanged(tmp_path: Path) -> None:
    fake = FakeReads()
    error = InfraError("could not read reader grants")

    def grants(*_: object) -> ReaderGrants:
        raise error

    reads = dataclasses.replace(fake.reads(), grants=grants)
    config = candidate.load_live_config(write_config(tmp_path))
    with pytest.raises(InfraError) as info:
        candidate.reader_scope_checks(config, Platform.DATABRICKS, reads=reads)
    assert info.value is error
