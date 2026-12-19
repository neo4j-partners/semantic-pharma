"""scripts/live/stage_b_azure.py stops before any SDK call or ledger write. No
live call: each case stops on its flags, target, ledger or secret file."""

import importlib
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest
from databricks import sql as dbsql
from databricks.sdk.errors import PermissionDenied, TooManyRequests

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
    missing = Ledger(tmp_path / "ledger.sqlite", uuid.uuid4())
    code, out = _main(
        script, capsys, *_base("reuse", tmp_path), *_ledger_flags(missing)
    )
    assert code == 2
    assert "no ledger at" in out
    assert not missing.path.exists()


def test_a_paid_step_reads_open_charges_with_the_budget_function(
    script: ModuleType, tmp_path: Path
) -> None:
    ledger = budget.initialize(tmp_path / "ledger.sqlite")
    args = script._parser().parse_args(
        [str(a) for a in (*_base("reuse", tmp_path), *_ledger_flags(ledger))]
    )
    funds = script._round_budget(args)
    assert funds.ledger == ledger
    assert funds.open_services is budget.open_services


def _raising(exc: Exception) -> object:
    def run(_: object) -> dict[str, object]:
        raise exc

    return run


@pytest.mark.parametrize(
    ("exc", "logged"),
    [
        (
            dbsql.exc.ServerOperationError("[TABLE_OR_VIEW_NOT_FOUND] row 42 of x"),
            "ServerOperationError [TABLE_OR_VIEW_NOT_FOUND]",
        ),
        (
            dbsql.exc.OperationalError("row 42 of x"),
            "OperationalError [no error class]",
        ),
        (
            PermissionDenied("row 42 of x", error_code="PERMISSION_DENIED"),
            "PermissionDenied [PERMISSION_DENIED]",
        ),
        (
            TooManyRequests("row 42 of x", error_code="REQUEST_LIMIT_EXCEEDED"),
            "TooManyRequests [REQUEST_LIMIT_EXCEEDED]",
        ),
    ],
)
def test_a_databricks_error_stops_with_only_its_class_logged(  # noqa: PLR0913, PLR0917 - fixtures and two cases
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exc: Exception,
    logged: str,
) -> None:
    monkeypatch.setattr(script, "_run", _raising(exc))
    code = script.main([str(a) for a in _base("reuse", tmp_path)])
    out, err = capsys.readouterr()
    assert code == 2
    assert f"stageB-azure reuse stopped: {logged}" in out
    assert "row 42" not in out + err


def test_an_unexpected_error_exits_2_with_its_class_and_frames_only(
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = "MARKER-row-42-select-secret"
    monkeypatch.setattr(script, "_run", _raising(RuntimeError(marker)))
    code = script.main([str(a) for a in _base("reuse", tmp_path)])
    out, err = capsys.readouterr()
    assert code == 2
    assert (
        "stageB-azure reuse stopped on an unexpected RuntimeError; a reservation, "
        "if made, is left open on purpose; read the log"
    ) in out
    assert "Traceback (most recent call last):" in err
    assert 'File "' in err
    assert err.rstrip().endswith("RuntimeError")
    assert marker not in out
    assert marker not in err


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
    )
    assert code == 2
    assert "inside the repository" in out


def test_the_summary_drops_the_client_id(script: ModuleType) -> None:
    result = sb.ReaderResult(
        display_name=sb.READER_NAME,
        application_id="0b6e5a8e-3c55-4c0e-9a77-2f1f3b0a1c11",
        secret_file=Path("/x/reader.env"),
        secret_expires_utc=datetime(2027, 1, 31, tzinfo=UTC),
        groups=("account users", "users"),
        grants=(),
        acl_before=(),
        acl_after=(),
    )
    summary = script._summary(script.Step.READER, True, result)
    text = json.dumps(summary, default=str)
    assert "0b6e5a8e" not in text
    assert summary["result"]["display_name"] == sb.READER_NAME
