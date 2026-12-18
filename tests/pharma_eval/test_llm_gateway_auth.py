"""Gateway settings and Databricks profile authentication."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import requests
from databricks.sdk import config as sdk_config

from pharma_eval.agent.config import HarnessConfig
from pharma_eval.agent.llm import DatabricksTokenAuth, Gateway, _bare_host
from pharma_eval.warehouse.config import ConfigError

from ._gateway_fakes import CLI_OFFLINE, ENDPOINT, HOST, PROFILE, FakeConfig, _harness


def test_gateway_from_env(root: Path) -> None:
    env = {"DATABRICKS_HOST": f"https://{HOST}/", "DATABRICKS_CONFIG_PROFILE": PROFILE}
    gateway = Gateway.from_env(_harness(root), env)
    assert gateway == Gateway(host=HOST, profile=PROFILE)
    assert gateway.base_url == f"https://{HOST}/ai-gateway/anthropic"
    with pytest.raises(ConfigError, match="DATABRICKS_CONFIG_PROFILE"):
        Gateway.from_env(_harness(root), {"DATABRICKS_HOST": HOST})


def test_harness_names_the_gateway_endpoint(root: Path) -> None:
    harness = _harness(root)
    assert harness.llm.endpoint == ENDPOINT
    assert harness.model == "claude-opus-5-5"
    assert HarnessConfig().llm.endpoint == ENDPOINT


def test_sign_in_check_stops_a_profile_that_cannot_sign_in() -> None:
    gateway = Gateway(host=HOST, profile=PROFILE)
    auth = DatabricksTokenAuth(FakeConfig(ValueError("token expired")), PROFILE)
    with pytest.raises(ConfigError) as exc:
        gateway.check_sign_in(auth)
    assert f"databricks auth login --profile {PROFILE}" in str(exc.value)


def test_sign_in_check_logs_a_lost_network(caplog: pytest.LogCaptureFixture) -> None:
    gateway = Gateway(host=HOST, profile=PROFILE)
    auth = DatabricksTokenAuth(
        FakeConfig(requests.ConnectionError("reset by peer")), PROFILE
    )
    with caplog.at_level(logging.WARNING, logger="pharma_eval.agent.llm"):
        gateway.check_sign_in(auth)
    assert "reset by peer" in caplog.text


def test_sign_in_check_logs_a_cli_offline(caplog: pytest.LogCaptureFixture) -> None:
    gateway = Gateway(host=HOST, profile=PROFILE)
    auth = DatabricksTokenAuth(FakeConfig(CLI_OFFLINE), PROFILE)
    with caplog.at_level(logging.WARNING, logger="pharma_eval.agent.llm"):
        gateway.check_sign_in(auth)
    assert "no such host" in caplog.text


def test_sign_in_check_passes_and_keeps_no_token() -> None:
    config = FakeConfig()
    gateway = Gateway(host=HOST, profile=PROFILE)
    gateway.check_sign_in(DatabricksTokenAuth(config, PROFILE))
    assert config.calls == 1


# A stand-in for the Databricks CLI. It answers `version --output json` with the
# contents of <cli>.version, writes the arguments of a token call to <cli>.args, and
# answers the token call as <cli>.mode says.
FAKE_CLI = """#!/bin/sh
case "$*" in
  version*) cat "$0.version"; exit 0 ;;
esac
echo "$*" > "$0.args"
case "$(cat "$0.mode")" in
  ok) echo '{"access_token": "cli-token", "token_type": "Bearer",
             "expiry": "2099-01-01T00:00:00Z"}' ;;
  unknown-host)
    echo "Error: dial tcp: lookup adb-1.azuredatabricks.net: no such host" >&2
    exit 1 ;;
  offline)
    echo "Error: dial tcp 20.1.2.3:443: connect: network is unreachable" >&2
    exit 1 ;;
  *) echo "Error: refresh token is invalid" >&2; exit 1 ;;
esac
"""
CLI_VERSION = '{"Major": 0, "Minor": 270, "Patch": 0}'


def _cli_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    *,
    version: str = CLI_VERSION,
    profile_host: str = HOST,
) -> Path:
    """A databrickscfg with one `databricks auth login` profile backed by
    FAKE_CLI, and a shell that also holds three other ways to sign in. Returns
    the fake CLI's path.

    The SDK's host metadata probe is stubbed to fail, so nothing reaches the
    network. The SDK treats that probe as best effort and goes on from the profile.
    """

    def no_metadata(host: str, **kwargs: object) -> object:
        raise ValueError(f"no host metadata for {host} in tests")

    monkeypatch.setattr(sdk_config, "get_host_metadata", no_metadata)
    cli = tmp_path / "databricks"
    cli.write_text(FAKE_CLI)
    cli.chmod(0o755)
    (tmp_path / "databricks.mode").write_text(mode)
    (tmp_path / "databricks.version").write_text(version)
    cfg = tmp_path / "databrickscfg"
    cfg.write_text(
        f"[{PROFILE}]\nhost = https://{profile_host}\nauth_type = databricks-cli\n"
        f"databricks_cli_path = {cli}\n"
    )
    monkeypatch.setenv("DATABRICKS_CONFIG_FILE", str(cfg))
    monkeypatch.setenv("DATABRICKS_TOKEN", "dapi-stray-shell-token")
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "stray-client")
    monkeypatch.setenv("DATABRICKS_CLIENT_SECRET", "stray-secret")
    monkeypatch.setenv("DATABRICKS_AUTH_TYPE", "oauth-m2m")
    return cli


def test_the_gateway_signs_in_only_with_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = _cli_profile(tmp_path, monkeypatch, "ok")
    auth = Gateway(host=HOST, profile=PROFILE).auth()
    assert auth.token_headers() == {"Authorization": "Bearer cli-token"}
    assert Path(f"{cli}.args").read_text().split() == [
        "auth",
        "token",
        "--profile",
        PROFILE,
    ]


def test_an_old_cli_gets_its_token_by_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = _cli_profile(tmp_path, monkeypatch, "ok", version="Databricks CLI v0.200.0")
    auth = Gateway(host=HOST, profile=PROFILE).auth()
    assert auth.token_headers() == {"Authorization": "Bearer cli-token"}
    assert Path(f"{cli}.args").read_text().split() == [
        "auth",
        "token",
        "--host",
        f"https://{HOST}",
    ]


def test_a_gateway_profile_that_is_logged_out_says_how_to_log_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cli_profile(tmp_path, monkeypatch, "logged-out")
    with pytest.raises(ConfigError) as exc:
        Gateway(host=HOST, profile=PROFILE).auth()
    assert f"databricks auth login --profile {PROFILE}" in str(exc.value)
    assert "network" not in str(exc.value)


def test_a_gateway_profile_without_network_says_it_may_be_the_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cli_profile(tmp_path, monkeypatch, "offline")
    with pytest.raises(ConfigError, match="looks like a network failure"):
        Gateway(host=HOST, profile=PROFILE).auth()


def test_a_gateway_profile_whose_host_does_not_resolve_says_to_check_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cli_profile(tmp_path, monkeypatch, "unknown-host")
    with pytest.raises(ConfigError) as exc:
        Gateway(host=HOST, profile=PROFILE).auth()
    message = str(exc.value)
    assert "a host name does not resolve" in message
    assert f"Check the host name {HOST}. If it is right" in message


def test_an_unknown_host_names_both_hosts_when_they_differ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "adb-2.azuredatabricks.net"
    _cli_profile(tmp_path, monkeypatch, "unknown-host", profile_host=other)
    with pytest.raises(ConfigError) as exc:
        Gateway(host=HOST, profile=PROFILE).auth()
    assert (
        f"Check the profile's host {other} and the gateway host {HOST}. If both "
        "are right" in str(exc.value)
    )


def test_a_percent_sign_in_the_profile_is_plain_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cli_profile(tmp_path, monkeypatch, "ok")
    cfg = tmp_path / "databrickscfg"
    cfg.write_text(cfg.read_text() + "note = 100% ok\n")
    Gateway(host=HOST, profile=PROFILE).auth()


def test_a_missing_profile_says_how_to_log_in_before_running_the_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = _cli_profile(tmp_path, monkeypatch, "ok")
    (tmp_path / "databrickscfg").write_text("[someone_else]\nhost = https://x\n")
    with pytest.raises(ConfigError) as exc:
        Gateway(host=HOST, profile=PROFILE).auth()
    assert f"has no [{PROFILE}] profile" in str(exc.value)
    assert f"databricks auth login --profile {PROFILE}" in str(exc.value)
    assert not Path(f"{cli}.args").exists()


def test_a_missing_config_file_says_how_to_log_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = _cli_profile(tmp_path, monkeypatch, "ok")
    monkeypatch.setenv("DATABRICKS_CONFIG_FILE", str(tmp_path / "no-such-cfg"))
    with pytest.raises(ConfigError, match="cannot read") as exc:
        Gateway(host=HOST, profile=PROFILE).auth()
    assert f"databricks auth login --profile {PROFILE}" in str(exc.value)
    assert not Path(f"{cli}.args").exists()


def test_a_malformed_config_file_is_a_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cli_profile(tmp_path, monkeypatch, "ok")
    (tmp_path / "databrickscfg").write_text("host = https://no-section\n")
    with pytest.raises(ConfigError, match="cannot parse") as exc:
        Gateway(host=HOST, profile=PROFILE).auth()
    assert "Fix the file" in str(exc.value)
    assert "auth login" not in str(exc.value)


def test_a_missing_databricks_cli_says_to_install_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = _cli_profile(tmp_path, monkeypatch, "ok")
    cli.unlink()
    with pytest.raises(ConfigError, match="the CLI was not found"):
        Gateway(host=HOST, profile=PROFILE).auth()


def test_the_cli_path_env_var_wins_over_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = _cli_profile(tmp_path, monkeypatch, "ok")
    monkeypatch.setenv("DATABRICKS_CLI_PATH", str(tmp_path / "no-such-cli"))
    with pytest.raises(ConfigError, match="the CLI was not found") as exc:
        Gateway(host=HOST, profile=PROFILE).auth()
    assert "DATABRICKS_CLI_PATH" in str(exc.value)
    moved = tmp_path / "env-bin"
    moved.mkdir()
    for name in ("databricks", "databricks.mode", "databricks.version"):
        (tmp_path / name).rename(moved / name)
    assert not cli.exists()
    monkeypatch.setenv("DATABRICKS_CLI_PATH", str(moved / "databricks"))
    Gateway(host=HOST, profile=PROFILE).auth()


def test_a_missing_cli_on_path_says_to_install_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cli_profile(tmp_path, monkeypatch, "ok")
    cfg = tmp_path / "databrickscfg"
    cfg.write_text(f"[{PROFILE}]\nhost = https://{HOST}\nauth_type = databricks-cli\n")
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(ConfigError, match="the CLI was not found"):
        Gateway(host=HOST, profile=PROFILE).auth()


def test_a_profile_for_another_host_logs_a_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    other = "adb-2.azuredatabricks.net"
    _cli_profile(tmp_path, monkeypatch, "ok", profile_host=other)
    with caplog.at_level(logging.WARNING, logger="pharma_eval.agent.llm"):
        Gateway(host=HOST, profile=PROFILE).auth()
    assert f"is for {other}, but the gateway is on {HOST}" in caplog.text
    assert f"An older CLI asks for a token for {HOST}" in caplog.text


def test_a_profile_for_the_same_host_logs_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _cli_profile(tmp_path, monkeypatch, "ok", profile_host=f"{HOST.upper()}/")
    with caplog.at_level(logging.WARNING, logger="pharma_eval.agent.llm"):
        Gateway(host=HOST, profile=PROFILE).auth()
    assert "but the gateway is on" not in caplog.text


@pytest.mark.parametrize(
    ("written", "bare"),
    [
        (f"https://{HOST}", HOST),
        (f"{HOST.upper()}.", HOST),
        (f"https://{HOST}:443/", HOST),
        (f"{HOST}:443", HOST),
        (f"{HOST}?o=1", HOST),
        (f"https://{HOST}/?o=1#x", HOST),
    ],
)
def test_bare_host_drops_scheme_port_path_and_query(written: str, bare: str) -> None:
    assert _bare_host(written) == bare
