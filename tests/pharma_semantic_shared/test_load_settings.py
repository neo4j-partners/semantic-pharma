"""Every pharma-* main this package owns loads the root .env first."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from pharma_semantic.databricks import cli as dbx_cli
from pharma_semantic.neo4j import cli as neo_cli
from pharma_semantic.shared import cli as knowledge_cli
from pharma_semantic.shared.cli_common import EXIT_CONFIG, load_settings
from pharma_settings import ENV_FILE_VAR

MAINS: dict[str, Callable[[list[str]], int]] = {
    "pharma-knowledge": knowledge_cli.main,
    "pharma-dbx": dbx_cli.main,
    "pharma-neo": neo_cli.main,
}


def test_load_settings_fills_unset_names_and_keeps_the_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("PHARMA_TEST_FROM_FILE=file\nPHARMA_TEST_SHELL=file\n")
    monkeypatch.setenv(ENV_FILE_VAR, str(env_file))
    monkeypatch.setenv("PHARMA_TEST_SHELL", "shell")
    # setenv then delenv makes monkeypatch remove the name again after the test.
    monkeypatch.setenv("PHARMA_TEST_FROM_FILE", "")
    monkeypatch.delenv("PHARMA_TEST_FROM_FILE")
    load_settings("pharma-test")
    assert os.environ["PHARMA_TEST_FROM_FILE"] == "file"
    assert os.environ["PHARMA_TEST_SHELL"] == "shell"


@pytest.mark.parametrize("prog", sorted(MAINS))
def test_main_loads_settings_before_parsing_arguments(
    prog: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # --help would exit 0. A missing settings file exits first, with EXIT_CONFIG.
    monkeypatch.setenv(ENV_FILE_VAR, str(tmp_path / "absent.env"))
    with pytest.raises(SystemExit) as exc:
        MAINS[prog](["--help"])
    assert exc.value.code == EXIT_CONFIG
    err = capsys.readouterr().err
    assert err.startswith(f"{prog}: ")
    assert ENV_FILE_VAR in err
