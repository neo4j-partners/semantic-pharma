"""The --live entry point on simulated services: config, wiring and refusals."""

import hashlib
import json
import os
import stat
import subprocess  # noqa: TID251 - fakes the git output code_revision reads
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import httpx
import mlflow
import pytest
from tests.pharma_eval.replacement.gateway.test_gateway import auth
from tests.pharma_eval.replacement.test_live_q1 import (
    ANSWER,
    LATEST_WEEK,
    SCOPES,
    SETTINGS,
    SLICE,
    FakeBackend,
    FakeGateway,
    text,
    tool_call,
)

from pharma_eval import candidate, live_q1
from pharma_eval.gateway import GatewayRoute
from pharma_eval.q1_slice import SliceManifest
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.demo import (
    SHARED_WAREHOUSE,
    EndpointScopeError,
    GrantScopeError,
    ReaderScopeRecord,
    WarehouseScopeError,
)
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import SnowflakeEndpoint
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import REPO_DIR
from pharma_settings.roles import Role

EXAMPLE = REPO_DIR / "eval" / "config" / "q1-live.example.json"
CODE = live_q1.CodeRevision(commit="0" * 40, clean=True, lock_sha256="1" * 64)
READER_APP = "11111111-2222-3333-4444-555555555555"
WAREHOUSE = "0123456789abcdef"
ROUTE = {
    "workspace_host": "workspace.invalid",
    "model": SETTINGS.model,
    "served_revision": "served-1",
    "max_output_tokens": 4096,
    "timeout_s": 120.0,
}


def write_config(tmp_path: Path, **changes: object) -> Path:
    """A live config on real repo files, with the route and slice in tmp_path."""
    route = tmp_path / "route.json"
    route.write_text(json.dumps(ROUTE))
    config: dict[str, object] = {
        "comparison_id": "cmp-1",
        "gateway_route": str(route),
        "gateway_profile": "synthetic",
        "principals": "eval/config/principals.yaml",
        "slice_root": str(tmp_path / "slice"),
        "tables_contract": "contracts/tables.json",
        "snowflake_catalog": "eval/config/tables.snowflake.json",
        "questions": "eval/questions/questions.yaml",
        "prices": {"input_usd_per_m": 4.0, "output_usd_per_m": 20.0},
        "databricks": {
            "host": "adb-1.azuredatabricks.invalid",
            "warehouse_id": WAREHOUSE,
            "catalog": "demo_q1",
            "reader_application_id": READER_APP,
            "operator_profile": "operator",
        },
        "snowflake": {
            "account": "acct",
            "warehouse": "wh",
            "database": "DEMO_Q1",
            "run_role": "PHARMA_Q1_MARKET_ACCESS",
        },
    }
    config.update(changes)
    path = tmp_path / "live.json"
    path.write_text(json.dumps(config))
    return path


@dataclass
class Fakes:
    """Every live service the CLI would open, simulated. Records each call."""

    replies: list[dict[str, object] | Exception]
    log: list[str] = field(default_factory=list)
    calls: list[tuple[object, ...]] = field(default_factory=list)
    env: list[dict[str, str]] = field(default_factory=list)
    code: live_q1.CodeRevision = CODE
    scope_error: Exception | None = None
    gateway: FakeGateway = field(init=False)

    def __post_init__(self) -> None:
        self.gateway = FakeGateway(self.replies, self.log)

    def databricks(
        self,
        *,
        host: str,
        http_path: str,
        warehouse_id: str,
        catalog: str,
        reader_application_id: str,
    ) -> FakeBackend:
        self.calls.append(
            (host, http_path, warehouse_id, catalog, reader_application_id)
        )
        self.env.append(dict(os.environ))
        return FakeBackend(Platform.DATABRICKS, self.log)

    def snowflake(
        self, endpoint: SnowflakeEndpoint, role: Role, *, run_role: str | None = None
    ) -> FakeBackend:
        self.calls.append((endpoint, role, run_role))
        self.env.append(dict(os.environ))
        return FakeBackend(Platform.SNOWFLAKE, self.log)

    def gateway_auth(self, route: GatewayRoute, profile: str) -> Mock:
        self.calls.append((route.workspace_host, profile))
        return auth()

    def http_client(self, timeout_s: float) -> httpx.Client:
        self.calls.append((timeout_s,))
        return httpx.Client(
            transport=httpx.MockTransport(self.gateway), trust_env=False
        )

    def load_slice(
        self, root: Path, contract: Path, snowflake: Path
    ) -> tuple[SliceManifest, date]:
        self.calls.append((root.name, contract.name, snowflake.name))
        return SLICE, LATEST_WEEK

    def reader_scope(
        self, config: candidate.LiveConfig, platform: Platform
    ) -> ReaderScopeRecord:
        self.calls.append(("reader_scope", config.comparison_id, platform))
        if self.scope_error is not None:
            raise self.scope_error
        return SCOPES[platform]

    def services(self, *, default_scope: bool = False) -> candidate.LiveServices:
        services = candidate.LiveServices(
            databricks=self.databricks,
            snowflake=self.snowflake,
            gateway_auth=self.gateway_auth,
            http_client=self.http_client,
            code=lambda: self.code,
            load_slice=self.load_slice,
        )
        if default_scope:
            return services
        return replace(services, reader_scope=self.reader_scope)


def answered() -> Fakes:
    return Fakes([tool_call("run_sql"), text(ANSWER)])


@pytest.fixture(autouse=True)
def isolated() -> Iterator[None]:
    """Restore the environment and MLflow state that main changes."""
    reset: Callable[[], None] = mlflow.tracing.reset
    reset()
    with patch.dict(os.environ):
        try:
            yield
        finally:
            reset()


def run(tmp_path: Path, config: Path, platform: str, fakes: Fakes, *extra: str) -> int:
    return candidate.main(
        [
            "--live",
            platform,
            "--live-config",
            str(config),
            "--output-dir",
            str(tmp_path / "store"),
            *extra,
        ],
        live_services=fakes.services(),
    )


def refused(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    fakes: Fakes | None = None,
) -> str:
    """Run main, expect exit 2 and no store, and return stderr."""
    fakes = fakes or answered()
    with pytest.raises(SystemExit) as exit_info:
        candidate.main(argv, live_services=fakes.services())
    assert exit_info.value.code == 2
    assert fakes.log == []
    assert not (tmp_path / "store").exists()
    return capsys.readouterr().err


def record_at(store: Path, platform: Platform) -> live_q1.LiveRecord:
    path = store / "records" / f"{platform.value}-cmp-1-{platform.value}.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    return live_q1.LiveRecord.model_validate_json(path.read_bytes())


@pytest.mark.parametrize("platform", [Platform.DATABRICKS, Platform.SNOWFLAKE])
def test_live_cli_runs_one_leg_on_the_chosen_warehouse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], platform: Platform
) -> None:
    fakes = answered()
    code = run(tmp_path, write_config(tmp_path), platform.value, fakes)
    assert code == 0
    assert fakes.log == ["open", "model", "execute", "model", "close"]
    store = tmp_path / "store"
    assert stat.S_IMODE(store.stat().st_mode) == 0o700
    record = record_at(store, platform)
    assert record.platform == platform.value
    assert record.status == "answered"
    assert record.answer == ANSWER
    assert record.run_id == record.attempt_id == f"cmp-1-{platform.value}"
    assert record.code == CODE.record()
    assert record.data_revision == SLICE.digest
    assert record.latest_week == LATEST_WEEK.isoformat()
    assert record.model.model == SETTINGS.model
    assert record.model.served_revision == "served-1"
    assert record.estimated_model_usd == pytest.approx(
        (2000 * 4.0 + 200 * 20.0) / 1_000_000
    )
    assert record.extraction_requests == 0
    assert record.reader_scope == SCOPES[platform]
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "platform": platform.value,
        "status": "answered",
        "record": str(
            store / "records" / f"{platform.value}-cmp-1-{platform.value}.json"
        ),
        "trace_id": record.trace_id,
    }
    expected = {
        Platform.DATABRICKS: (
            "adb-1.azuredatabricks.invalid",
            f"/sql/1.0/warehouses/{WAREHOUSE}",
            WAREHOUSE,
            "demo_q1",
            READER_APP,
        ),
        Platform.SNOWFLAKE: (
            SnowflakeEndpoint("acct", "wh", "DEMO_Q1"),
            Role.MARKET_ACCESS,
            "PHARMA_Q1_MARKET_ACCESS",
        ),
    }
    assert fakes.calls == [
        ("slice", "tables.json", "tables.snowflake.json"),
        ("reader_scope", "cmp-1", platform),
        ("workspace.invalid", "synthetic"),
        (120.0,),
        expected[platform],
    ]


def test_live_cli_never_opens_the_other_warehouse(tmp_path: Path) -> None:
    fakes = answered()
    run(tmp_path, write_config(tmp_path, databricks=None), "snowflake", fakes)
    assert fakes.calls[-1] == (
        SnowflakeEndpoint("acct", "wh", "DEMO_Q1"),
        Role.MARKET_ACCESS,
        "PHARMA_Q1_MARKET_ACCESS",
    )
    assert fakes.log == ["open", "model", "execute", "model", "close"]


def test_live_cli_keeps_tracking_local_and_credentials_readable(
    tmp_path: Path,
) -> None:
    os.environ.update(
        MLFLOW_TRACKING_URI="https://tracking.invalid",
        OTEL_EXPORTER_OTLP_ENDPOINT="https://otel.invalid",
        LANGSMITH_API_KEY="synthetic",
        OPENAI_BASE_URL="https://openai.invalid",
        PHARMA_SF_MARKET_ACCESS_USER="synthetic",
        DATABRICKS_CONFIG_FILE="/synthetic/databrickscfg",
    )
    fakes = answered()
    assert run(tmp_path, write_config(tmp_path), "databricks", fakes) == 0
    [env] = fakes.env
    store = tmp_path / "store"
    assert env["MLFLOW_TRACKING_URI"] == f"sqlite:///{store}/tracking.db"
    assert "OTEL_EXPORTER_OTLP_ENDPOINT" not in env
    assert "LANGSMITH_API_KEY" not in env
    assert "OPENAI_BASE_URL" not in env
    assert env["PHARMA_SF_MARKET_ACCESS_USER"] == "synthetic"
    assert env["DATABRICKS_CONFIG_FILE"] == "/synthetic/databrickscfg"


def test_both_legs_share_one_store(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    assert run(tmp_path, config, "databricks", answered()) == 0
    assert run(tmp_path, config, "snowflake", answered()) == 0
    store = tmp_path / "store"
    legs = [record_at(store, p) for p in (Platform.DATABRICKS, Platform.SNOWFLAKE)]
    assert legs[0].comparison_digest == legs[1].comparison_digest
    assert legs[0].mlflow_experiment_id == legs[1].mlflow_experiment_id


def test_a_second_run_on_one_warehouse_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No retry: the leg's record already exists, so nothing opens or sends."""
    config = write_config(tmp_path)
    assert run(tmp_path, config, "databricks", answered()) == 0
    capsys.readouterr()
    again = answered()
    with pytest.raises(SystemExit) as exit_info:
        run(tmp_path, config, "databricks", again)
    assert exit_info.value.code == 2
    assert again.log == []
    assert "already has a record" in capsys.readouterr().err


def test_a_rerun_is_refused_before_the_reader_checks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The cheap local refusal comes first: no reader reads for a rerun."""
    config = write_config(tmp_path)
    assert run(tmp_path, config, "databricks", answered()) == 0
    capsys.readouterr()
    again = answered()
    with pytest.raises(SystemExit) as exit_info:
        run(tmp_path, config, "databricks", again)
    assert exit_info.value.code == 2
    assert "already has a record" in capsys.readouterr().err
    assert again.calls == [("slice", "tables.json", "tables.snowflake.json")]


def test_a_failed_leg_exits_one_and_keeps_its_record(tmp_path: Path) -> None:
    fakes = Fakes([tool_call("run_sql"), httpx.ConnectError("lost")])
    assert run(tmp_path, write_config(tmp_path), "databricks", fakes) == 1
    record = record_at(tmp_path / "store", Platform.DATABRICKS)
    assert record.status == "infra_error"
    assert record.answer is None


def test_the_shared_warehouse_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_config(
        tmp_path,
        databricks={
            "host": "adb-1.azuredatabricks.invalid",
            "warehouse_id": SHARED_WAREHOUSE,
            "catalog": "demo_q1",
            "reader_application_id": READER_APP,
            "operator_profile": "operator",
        },
    )
    with pytest.raises(ConfigError, match="shared warehouse"):
        candidate.load_live_config(config)
    err = refused(
        tmp_path,
        capsys,
        [
            "--live",
            "databricks",
            "--live-config",
            str(config),
            "--output-dir",
            str(tmp_path / "store"),
        ],
    )
    assert "shared warehouse" in err


def test_the_shared_warehouse_is_refused_for_snowflake_runs_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The whole file is checked, not only the chosen platform's block."""
    config = write_config(
        tmp_path,
        databricks={
            "host": "adb-1.azuredatabricks.invalid",
            "warehouse_id": SHARED_WAREHOUSE,
            "catalog": "demo_q1",
            "reader_application_id": READER_APP,
            "operator_profile": "operator",
        },
    )
    refused(
        tmp_path,
        capsys,
        [
            "--live",
            "snowflake",
            "--live-config",
            str(config),
            "--output-dir",
            str(tmp_path / "store"),
        ],
    )


def test_an_unknown_key_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_config(tmp_path, client_id="synthetic")
    with pytest.raises(ConfigError, match="client_id"):
        candidate.load_live_config(config)
    refused(
        tmp_path,
        capsys,
        [
            "--live",
            "databricks",
            "--live-config",
            str(config),
            "--output-dir",
            str(tmp_path / "store"),
        ],
    )


def test_an_unknown_key_in_a_platform_block_is_refused(tmp_path: Path) -> None:
    config = write_config(
        tmp_path,
        snowflake={
            "account": "acct",
            "warehouse": "wh",
            "database": "DEMO_Q1",
            "run_role": "PHARMA_Q1_MARKET_ACCESS",
            "private_key": "synthetic",
        },
    )
    with pytest.raises(ConfigError, match="private_key"):
        candidate.load_live_config(config)


@pytest.mark.parametrize("key", ["comparison_id", "gateway_route", "prices"])
def test_a_missing_key_is_refused_not_defaulted(tmp_path: Path, key: str) -> None:
    config = write_config(tmp_path)
    data = json.loads(config.read_text())
    del data[key]
    config.write_text(json.dumps(data))
    with pytest.raises(ConfigError, match=key):
        candidate.load_live_config(config)


@pytest.mark.parametrize("content", [None, "{not json", "[]"])
def test_a_missing_or_unreadable_config_raises(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str | None
) -> None:
    config = tmp_path / "live.json"
    if content is not None:
        config.write_text(content)
    with pytest.raises(ConfigError):
        candidate.load_live_config(config)
    refused(
        tmp_path,
        capsys,
        [
            "--live",
            "databricks",
            "--live-config",
            str(config),
            "--output-dir",
            str(tmp_path / "store"),
        ],
    )


@pytest.mark.parametrize("platform", ["databricks", "snowflake"])
def test_the_chosen_platform_needs_its_block(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], platform: str
) -> None:
    config = write_config(tmp_path, **{platform: None})
    err = refused(
        tmp_path,
        capsys,
        [
            "--live",
            platform,
            "--live-config",
            str(config),
            "--output-dir",
            str(tmp_path / "store"),
        ],
    )
    assert f"no {platform} block" in err


def test_a_missing_route_file_opens_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_config(tmp_path, gateway_route=str(tmp_path / "absent.json"))
    fakes = answered()
    refused(
        tmp_path,
        capsys,
        [
            "--live",
            "databricks",
            "--live-config",
            str(config),
            "--output-dir",
            str(tmp_path / "store"),
        ],
        fakes,
    )
    assert fakes.calls == []


@pytest.mark.parametrize(
    "argv",
    [
        ["--live", "databricks"],
        ["--live-config", "live.json"],
        ["--live", "databricks", "--live-config", "live.json", "--section", "init"],
        ["--live", "fabric", "--live-config", "live.json"],
    ],
)
def test_live_flags_go_together(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    refused(tmp_path, capsys, [*argv, "--output-dir", str(tmp_path / "store")])


def test_the_example_config_parses_and_holds_no_secrets() -> None:
    config = candidate.load_live_config(EXAMPLE)
    assert config.databricks is not None
    assert config.snowflake is not None
    raw = EXAMPLE.read_text()
    assert SHARED_WAREHOUSE not in raw
    keys = (
        set(json.loads(raw))
        | set(json.loads(raw)["databricks"])
        | set(json.loads(raw)["snowflake"])
    )
    assert not {k for k in keys if any(s in k for s in ("secret", "token", "key"))}


def test_relative_paths_are_read_from_the_repo_root() -> None:
    config = candidate.load_live_config(EXAMPLE)
    assert config.path(config.principals) == REPO_DIR / "eval/config/principals.yaml"
    absolute = Path("/synthetic/route.json")
    assert config.path(absolute) == absolute


def test_cli_auth_refuses_a_profile_for_another_workspace(tmp_path: Path) -> None:
    cfg = tmp_path / "databrickscfg"
    cfg.write_text("[synthetic]\nhost = https://other.invalid\n")
    route = GatewayRoute.model_validate(ROUTE)
    with (
        patch("databricks.sdk.config.Config") as sdk_config,
        pytest.raises(ConfigError, match="other workspace"),
    ):
        candidate.cli_auth(route, "synthetic", path=cfg)
    sdk_config.assert_not_called()


def test_cli_auth_refuses_a_missing_profile(tmp_path: Path) -> None:
    cfg = tmp_path / "databrickscfg"
    cfg.write_text("[other]\nhost = https://workspace.invalid\n")
    route = GatewayRoute.model_validate(ROUTE)
    with (
        patch("databricks.sdk.config.Config") as sdk_config,
        pytest.raises(ConfigError, match="synthetic"),
    ):
        candidate.cli_auth(route, "synthetic", path=cfg)
    sdk_config.assert_not_called()


def test_cli_auth_signs_in_through_the_named_cli_profile(tmp_path: Path) -> None:
    cfg = tmp_path / "databrickscfg"
    cfg.write_text("[synthetic]\nhost = https://workspace.invalid/\n")
    route = GatewayRoute.model_validate(ROUTE)
    with patch("databricks.sdk.config.Config") as sdk_config:
        result: Any = candidate.cli_auth(route, "synthetic", path=cfg)
    sdk_config.assert_called_once_with(
        host="https://workspace.invalid",
        profile="synthetic",
        auth_type="databricks-cli",
    )
    assert result is sdk_config.return_value


def fake_git(status: str) -> Callable[..., subprocess.CompletedProcess[str]]:
    """git's output for rev-parse and status, without a repository."""
    out = {"rev-parse": "a" * 40 + "\n", "status": status}

    def fake(args: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        assert args in (["git", "rev-parse", "HEAD"], ["git", "status", "--porcelain"])
        return subprocess.CompletedProcess(args, 0, stdout=out[args[1]], stderr="")

    return fake


@pytest.mark.parametrize(
    ("status", "clean"),
    [("", True), (" M src/pharma_eval/candidate.py\n", False), ("?? new.txt\n", False)],
)
def test_code_revision_reads_commit_tree_and_lock(
    tmp_path: Path, status: str, *, clean: bool
) -> None:
    """Tracked changes and untracked files that are not ignored make it dirty.

    status runs without --ignored, so git-ignored paths such as runs-local/
    never appear in its output.
    """
    (tmp_path / "uv.lock").write_text("lock\n")
    with patch("pharma_eval.candidate.subprocess.run", fake_git(status)):
        revision = candidate.code_revision(tmp_path)
    assert revision.commit == "a" * 40
    assert revision.clean is clean
    assert revision.lock_sha256 == hashlib.sha256(b"lock\n").hexdigest()


def test_code_revision_outside_a_repository_raises(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("lock\n")
    with pytest.raises(ConfigError, match="git"):
        candidate.code_revision(tmp_path)


def live_argv(tmp_path: Path, config: Path, platform: str = "databricks") -> list[str]:
    return [
        "--live",
        platform,
        "--live-config",
        str(config),
        "--output-dir",
        str(tmp_path / "store"),
    ]


@pytest.mark.parametrize("platform", ["databricks", "snowflake"])
def test_a_dirty_tree_is_refused_before_sign_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], platform: str
) -> None:
    fakes = answered()
    fakes.code = live_q1.CodeRevision(
        commit="0" * 40, clean=False, lock_sha256="1" * 64
    )
    config = write_config(tmp_path)
    err = refused(tmp_path, capsys, live_argv(tmp_path, config, platform), fakes)
    assert "clean revision" in err
    assert ("workspace.invalid", "synthetic") not in fakes.calls


@pytest.mark.parametrize("role", ["PHARMA_DATA_READER", "pharma_data_reader"])
def test_the_shared_reader_is_refused_as_run_role(tmp_path: Path, role: str) -> None:
    config = write_config(
        tmp_path,
        snowflake={
            "account": "acct",
            "warehouse": "wh",
            "database": "DEMO_Q1",
            "run_role": role,
        },
    )
    with pytest.raises(ConfigError, match="PHARMA_DATA_READER"):
        candidate.load_live_config(config)


@pytest.mark.parametrize("missing", [True, False])
def test_run_role_has_no_default(tmp_path: Path, *, missing: bool) -> None:
    """A missing or null run_role is refused, never filled in."""
    block: dict[str, object] = {"account": "acct", "warehouse": "wh"}
    block["database"] = "DEMO_Q1"
    if not missing:
        block["run_role"] = None
    config = write_config(tmp_path, snowflake=block)
    with pytest.raises(ConfigError, match="run_role"):
        candidate.load_live_config(config)


@pytest.mark.parametrize("platform", ["databricks", "snowflake"])
def test_unpriced_work_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], platform: str
) -> None:
    fakes = answered()
    config = write_config(tmp_path, prices=None)
    err = refused(tmp_path, capsys, live_argv(tmp_path, config, platform), fakes)
    assert "no prices" in err
    assert fakes.calls == []


def test_the_default_reader_scope_refuses_snowflake_before_any_sign_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The default reader_scope fails closed before any backend or sign-in.

    The committed principals file signs MARKET_ACCESS in as MARKET_ACCESS,
    not the run role, so the reader check refuses before it connects.
    """
    fakes = answered()
    config = write_config(tmp_path)
    with pytest.raises(SystemExit) as exit_info:
        candidate.main(
            live_argv(tmp_path, config, "snowflake"),
            live_services=fakes.services(default_scope=True),
        )
    assert exit_info.value.code == 2
    assert "signs in as MARKET_ACCESS, not the run role" in capsys.readouterr().err
    assert fakes.log == []
    assert fakes.calls == [("slice", "tables.json", "tables.snowflake.json")]
    assert not (tmp_path / "store").exists()


def test_the_default_reader_scope_is_the_reader_checks() -> None:
    assert candidate.LiveServices().reader_scope is candidate.reader_scope_checks


@pytest.mark.parametrize(
    "error",
    [
        GrantScopeError("the reader may only read the four tables, but x holds y"),
        EndpointScopeError("the reader may not query endpoints, but it holds z"),
        WarehouseScopeError("the reader may only use the bench warehouse, but w"),
    ],
    ids=lambda error: type(error).__name__,
)
def test_a_reader_scope_stop_ends_the_leg_before_sign_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], error: InfraError
) -> None:
    fakes = replace(answered(), scope_error=error)
    err = refused(tmp_path, capsys, live_argv(tmp_path, write_config(tmp_path)), fakes)
    assert f"Live leg stopped ({type(error).__name__}): {error}" in err
    assert fakes.calls[-1] == ("reader_scope", "cmp-1", Platform.DATABRICKS)
