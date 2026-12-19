"""scripts/live/stage_b_azure.py stops before any SDK call or ledger write. No
live call: each case stops on its flags, target, ledger or secret file."""

import importlib
import json
import sys
import uuid
from pathlib import Path
from types import ModuleType

import pytest

from pharma_eval import budget
from pharma_eval.budget import Ledger
from pharma_eval.warehouse import stage_b_azure as sb

REPO = Path(__file__).resolve().parents[2]
BENCH = "581c0f2b3ff0030c"
HOST = "adb-1.2.azuredatabricks.net"


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "stage_b_azure", raising=False)
    return importlib.import_module("stage_b_azure")


@pytest.fixture(autouse=True)
def no_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any SDK client or profile read fails the test."""

    def refuse(*_: object, **__: object) -> None:
        pytest.fail("an SDK client or profile was opened")

    monkeypatch.setattr(sb, "operator_config", refuse)
    monkeypatch.setattr(sb, "reader_connect", refuse)


def _main(
    script: ModuleType, capsys: pytest.CaptureFixture[str], *argv: object
) -> tuple[int, str]:
    code = script.main([str(a) for a in argv])
    return code, capsys.readouterr().out


def _base(step: str, tmp_path: Path, warehouse: str = BENCH) -> list[object]:
    return [step, "--host", HOST, "--warehouse-id", warehouse, "--slice", tmp_path]


def _ledger_flags(ledger: Ledger) -> list[object]:
    return [
        "--operator-profile",
        "op",
        "--ledger",
        ledger.path,
        "--ledger-id",
        ledger.ledger_id,
    ]


def test_the_shared_warehouse_stops_every_step(
    script: ModuleType, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    for step in ("reuse", "reader", "access"):
        code, out = _main(script, capsys, *_base(step, tmp_path, "1ad956697a680c71"))
        assert code == 2
        assert f"stageB-azure {step} stopped: ConfigError" in out


def test_a_paid_step_needs_the_ledger_flags(
    script: ModuleType, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, out = _main(script, capsys, *_base("reuse", tmp_path))
    assert code == 2
    assert "reuse needs --operator-profile, --ledger, --ledger-id" in out


def test_a_missing_ledger_is_never_created(
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(budget, "open_services", lambda _: frozenset(), raising=False)
    missing = Ledger(tmp_path / "ledger.sqlite", uuid.uuid4())
    code, out = _main(
        script, capsys, *_base("reuse", tmp_path), *_ledger_flags(missing)
    )
    assert code == 2
    assert "no ledger at" in out
    assert not missing.path.exists()


def test_without_the_open_charge_read_a_paid_step_stops(
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(budget, "open_services", raising=False)
    ledger = budget.initialize(tmp_path / "ledger.sqlite")
    code, out = _main(script, capsys, *_base("reuse", tmp_path), *_ledger_flags(ledger))
    assert code == 2
    assert "budget.open_services is not in this tree" in out


def test_access_reads_the_reader_id_before_the_ledger(
    script: ModuleType, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    secret = tmp_path / "reader.env"
    secret.write_text(f'{sb.CLIENT_ID_KEY}="not-a-uuid"\n')
    ledger = Ledger(tmp_path / "absent.sqlite", uuid.uuid4())
    code, out = _main(
        script,
        capsys,
        *_base("access", tmp_path),
        *_ledger_flags(ledger),
        "--secret-file",
        secret,
    )
    assert code == 2
    assert "is not a UUID" in out


def test_the_reader_secret_file_cannot_sit_in_the_repository(
    script: ModuleType, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, out = _main(
        script,
        capsys,
        *_base("reader", tmp_path),
        "--operator-profile",
        "op",
        "--secret-file",
        REPO / "runs-local" / "reader.env",
        "--secret-lifetime-s",
        3600,
    )
    assert code == 2
    assert "inside the repository" in out


def test_the_summary_drops_the_client_id(script: ModuleType) -> None:
    result = sb.ReaderResult(
        display_name=sb.READER_NAME,
        application_id="0b6e5a8e-3c55-4c0e-9a77-2f1f3b0a1c11",
        secret_file=Path("/x/reader.env"),
        secret_expires="2027-01-31T00:00:00Z",  # noqa: S106 a date, not a secret
        grants=(),
        warehouse_use_exact=True,
    )
    summary = script._summary(script.Step.READER, True, result)
    text = json.dumps(summary, default=str)
    assert "0b6e5a8e" not in text
    assert summary["result"]["display_name"] == sb.READER_NAME
