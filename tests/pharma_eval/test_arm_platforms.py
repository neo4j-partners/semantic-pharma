"""SF-002 steps 1.3 and 1.4: the platforms each arm lists, and the run-start filter."""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_eval import bench
from pharma_eval.agent import cli
from pharma_eval.agent.config import (
    WarehouseSource,
    load_arms_config,
    refuse_unsupported_arms,
)
from pharma_eval.records import Arm
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.principals import Principal
from pharma_semantic.shared.cli_common import EXIT_CONFIG
from pharma_settings.roles import Role

from ._harness_fakes import PHASE, _plan
from ._harness_fakes import no_credentials as no_credentials
from ._harness_fakes import prepared_harness as prepared_harness

BOTH = frozenset(WarehouseSource)
DATABRICKS_ONLY = frozenset({WarehouseSource.DATABRICKS})
SNOWFLAKE_ONLY = frozenset({WarehouseSource.SNOWFLAKE})
W_YAML = "arms:\n  W:\n    prompt: warehouse\n    platforms: [databricks]\n"


def test_the_arms_file_pins_each_arms_platforms(root: Path) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    platforms = {arm: config.platforms for arm, config in arms.items()}
    assert platforms == {
        Arm.WAREHOUSE: BOTH,
        Arm.KNOWLEDGE: BOTH,
        Arm.NEO4J: DATABRICKS_ONLY,
        Arm.DATABRICKS: DATABRICKS_ONLY,
        Arm.GENIE: DATABRICKS_ONLY,
        Arm.SNOWFLAKE: SNOWFLAKE_ONLY,
    }


@pytest.mark.parametrize(
    ("platforms", "error"),
    [
        (None, "arm W in .*: platforms is required"),
        ("[databricks, fabric]", "unknown platform 'fabric', expected databricks"),
        ("[]", "platforms must be a list of databricks, snowflake, got \\[\\]"),
        ("snowflake", "platforms must be a list of .*, got 'snowflake'"),
    ],
)
def test_a_missing_or_unknown_platform_fails_the_load(
    tmp_path: Path, platforms: str | None, error: str
) -> None:
    path = tmp_path / "arms.yaml"
    line = "    platforms: [databricks]\n"
    new = "" if platforms is None else f"    platforms: {platforms}\n"
    path.write_text(W_YAML.replace(line, new), encoding="utf-8")
    with pytest.raises(ConfigError, match=error):
        load_arms_config(path)


def test_a_databricks_run_keeps_every_arm(root: Path) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    dbx = [a for a in Arm if a is not Arm.SNOWFLAKE]
    refuse_unsupported_arms(arms, dbx, WarehouseSource.DATABRICKS)
    refuse_unsupported_arms(
        arms,
        [Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.SNOWFLAKE],
        WarehouseSource.SNOWFLAKE,
    )
    with pytest.raises(ConfigError, match=r"^arm S cannot run on databricks"):
        refuse_unsupported_arms(arms, list(Arm), WarehouseSource.DATABRICKS)


def test_the_filter_names_every_refused_arm(root: Path) -> None:
    arms = load_arms_config(root / "eval/config/arms.yaml")
    with pytest.raises(ConfigError, match=r"^arm D, N, G cannot run on snowflake"):
        refuse_unsupported_arms(arms, list(Arm), WarehouseSource.SNOWFLAKE)


@pytest.mark.parametrize("arm", ["N", "D", "G"])
def test_a_snowflake_run_refuses_n_d_and_g_with_exit_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    no_credentials: dict[Role, Principal],
    arm: str,
) -> None:
    """The run stops before any backend, sign-in or model call."""
    monkeypatch.setenv("WAREHOUSE_SOURCE", "snowflake")
    monkeypatch.delattr(cli, "databricks_backend")
    monkeypatch.delattr(cli, "model_client")
    plan = _plan(tmp_path, phases=[PHASE | {"arms": ["W", arm]}])
    assert bench.main(["run", "--plan", str(plan)]) == EXIT_CONFIG
    last = capsys.readouterr().err.splitlines()[-1]
    assert last.startswith(f"config error: arm {arm} cannot run on snowflake")
