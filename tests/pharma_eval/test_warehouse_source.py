"""WAREHOUSE_SOURCE picks the warehouse a run reads from [snowflake.md step 1.1].

A missing or empty value gives databricks. Any other value than databricks or
snowflake is a ConfigError, and the CLI exits 2 with a message that names the
variable and the allowed values.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_eval.agent import cli as eval_cli
from pharma_eval.agent.config import (
    WAREHOUSE_SOURCE_ENV,
    WarehouseSource,
    read_warehouse_source,
)
from pharma_eval.warehouse.config import ConfigError
from pharma_semantic.shared.cli_common import EXIT_CONFIG
from pharma_settings import ENV_FILE_VAR


def test_the_values_are_databricks_and_snowflake() -> None:
    assert [s.value for s in WarehouseSource] == ["databricks", "snowflake"]


@pytest.mark.parametrize("env", [{}, {WAREHOUSE_SOURCE_ENV: ""}])
def test_a_missing_value_gives_databricks(env: dict[str, str]) -> None:
    assert read_warehouse_source(env) is WarehouseSource.DATABRICKS


@pytest.mark.parametrize("value", ["databricks", "snowflake"])
def test_each_allowed_value_reads_as_itself(value: str) -> None:
    source = read_warehouse_source({WAREHOUSE_SOURCE_ENV: value})
    assert source is WarehouseSource(value)


@pytest.mark.parametrize("value", ["fabric", "Snowflake", " snowflake", "sf"])
def test_a_bad_value_raises_a_config_error(value: str) -> None:
    with pytest.raises(ConfigError) as caught:
        read_warehouse_source({WAREHOUSE_SOURCE_ENV: value})
    message = str(caught.value)
    assert WAREHOUSE_SOURCE_ENV in message
    assert "databricks" in message and "snowflake" in message


def test_the_cli_exits_2_on_a_bad_value_before_any_command_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = tmp_path / "settings.env"
    settings.write_text("")
    monkeypatch.setenv(ENV_FILE_VAR, str(settings))
    monkeypatch.setenv(WAREHOUSE_SOURCE_ENV, "oracle")

    def no_run(*args: object, **kwargs: object) -> None:
        raise AssertionError("dry-run started with a bad warehouse source")

    monkeypatch.setattr(eval_cli, "DryRunLLM", no_run)
    rc = eval_cli.main(["dry-run", "--results-dir", str(tmp_path / "out")])
    assert rc == EXIT_CONFIG == 2
    err = capsys.readouterr().err
    assert WAREHOUSE_SOURCE_ENV in err
    assert "databricks" in err and "snowflake" in err
    assert not (tmp_path / "out").exists()
