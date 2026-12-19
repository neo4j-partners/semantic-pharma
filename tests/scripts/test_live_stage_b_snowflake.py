"""scripts/live/stage_b_snowflake.py on fakes: flags, refusals, sign-in options,
the report, the log line and the exit codes. No live call."""

import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pharma_eval.q1_slice import SliceError
from pharma_eval.warehouse import stage_b_snowflake as stage_b

REPO = Path(__file__).resolve().parents[2]
LEDGER_ID = "33f5524d-2e11-4c7e-af27-5a176a8c73ec"
ACCOUNT_URL = "https://acct.snowflakecomputing.com"


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "stage_b_snowflake", raising=False)
    module = importlib.import_module("stage_b_snowflake")
    monkeypatch.setattr(module.guard, "failures", list)
    monkeypatch.setattr(module, "_stop_on_renewal", lambda conn: None)
    monkeypatch.setattr(module, "verify", lambda root: f"verified:{root.name}")
    return module


class Opener:
    """Records each connect's keyword arguments."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> str:  # noqa: ANN401
        self.calls.append(kwargs)
        return "conn"


def _passed(step: str) -> stage_b.StepReport:
    report = stage_b.StepReport(step)  # type: ignore[arg-type]
    report.verdict = "pass"
    report.reserved_micros = 1_080_000
    report.settled_micros = 1_080_000
    report.settle_label = stage_b.SETTLE_LABEL
    report.identities.append(stage_b.Identity("operator", "OPS", "PHARMA_DEPLOYER"))
    report.window = stage_b.Window("t0", "t1", 312.4, 1440, True, 3)
    return report


def _args(tmp_path: Path, step: str, *extra: str) -> list[str]:
    return [
        "--step",
        step,
        "--connection",
        "pharma",
        "--out",
        str(tmp_path / f"{step}.json"),
        "--log",
        str(tmp_path / f"{step}.log"),
        *extra,
    ]


def _ledger_args(tmp_path: Path) -> list[str]:
    return [
        "--ledger",
        str(tmp_path / "ledger.sqlite"),
        "--ledger-id",
        LEDGER_ID,
        "--slice",
        str(tmp_path / "slice"),
    ]


def _run(
    script: ModuleType, argv: list[str], opener: Callable[..., Any] | None = None
) -> int:
    clock = stage_b.Clock(lambda: None, lambda: 0.0, lambda s: None)  # type: ignore[arg-type,return-value]
    return int(script.main(argv, open_=opener or Opener(), clock=clock))


def _log(tmp_path: Path, step: str) -> str:
    return (tmp_path / f"{step}.log").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("step", "missing"),
    [
        ("a", "--ledger, --ledger-id, --slice"),
        ("b", "--grant-role, --public-key"),
        ("c", "--ledger, --ledger-id, --slice, --reader-key"),
    ],
)
def test_missing_flags_stop_before_anything(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    missing: str,
) -> None:
    for name in ("run_step_a", "run_step_b", "run_step_c"):
        monkeypatch.setattr(stage_b, name, pytest.fail)
    opener = Opener()
    assert _run(script, _args(tmp_path, step), opener) == 3
    report = json.loads((tmp_path / f"{step}.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "stop"
    assert report["reason"] == f"nothing sent: step {step} needs {missing}"
    assert opener.calls == []
    assert f"step={step} verdict=stop exit=3 reserved=0" in _log(tmp_path, step)


def test_guard_refusal_stops_with_3_not_1(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(script.guard, "failures", lambda: ["scripts/live/ changed"])
    monkeypatch.setattr(stage_b, "run_step_a", pytest.fail)
    assert _run(script, _args(tmp_path, "a", *_ledger_args(tmp_path))) == 3
    report = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert report["reason"] == "nothing sent: scripts/live/ changed"


def test_existing_report_is_never_overwritten(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.json").write_text("first run\n", encoding="utf-8")
    monkeypatch.setattr(stage_b, "run_step_a", pytest.fail)
    assert _run(script, _args(tmp_path, "a", *_ledger_args(tmp_path))) == 3
    assert (tmp_path / "a.json").read_text(encoding="utf-8") == "first run\n"
    assert "stop:" in _log(tmp_path, "a")


def test_step_a_signs_in_as_the_named_role_with_bounded_timeouts(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def run_step_a(**kwargs: Any) -> stage_b.StepReport:  # noqa: ANN401
        seen.update(kwargs)
        kwargs["connect"](stage_b.STEP_A_ROLE, stage_b.WAREHOUSE)
        return _passed("a")

    monkeypatch.setattr(stage_b, "run_step_a", run_step_a)
    opener = Opener()
    assert _run(script, _args(tmp_path, "a", *_ledger_args(tmp_path)), opener) == 0
    assert seen["frozen"] == "verified:slice"
    assert str(seen["ledger"].ledger_id) == LEDGER_ID
    assert seen["ledger"].path.is_absolute()
    assert opener.calls == [
        {
            "connection_name": "pharma",
            "role": "PHARMA_DEPLOYER",
            "warehouse": "PHARMA_BENCH_WH",
            "login_timeout": 30,
            "session_parameters": {"STATEMENT_TIMEOUT_IN_SECONDS": 60},
            "client_session_keep_alive": False,
        }
    ]
    report = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "pass"
    assert report["identities"] == [
        {"label": "operator", "user": "OPS", "role": "PHARMA_DEPLOYER"}
    ]
    line = _log(tmp_path, "a")
    assert line.count("\n") == 1
    for part in (
        "step=a verdict=pass exit=0 reserved=1080000 settled=1080000",
        "label=bound, not metered window=312/1440s suspend_confirmed=True",
        "identities=operator=OPS/PHARMA_DEPLOYER",
    ):
        assert part in line


@pytest.mark.parametrize(("verdict", "code"), [("fail", 1), ("fault", 2)])
def test_exit_code_follows_the_report(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    verdict: str,
    code: int,
) -> None:
    report = _passed("a")
    report.verdict = verdict  # type: ignore[assignment]
    monkeypatch.setattr(stage_b, "run_step_a", lambda **_: report)
    assert _run(script, _args(tmp_path, "a", *_ledger_args(tmp_path))) == code


def test_unexpected_error_exits_2_with_the_class_name_only(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(**_: Any) -> stage_b.StepReport:  # noqa: ANN401
        raise RuntimeError(ACCOUNT_URL)

    monkeypatch.setattr(stage_b, "run_step_a", boom)
    assert _run(script, _args(tmp_path, "a", *_ledger_args(tmp_path))) == 2
    line = _log(tmp_path, "a")
    assert "verdict=fault exit=2 unexpected RuntimeError" in line
    assert "left open on purpose" in line
    assert ACCOUNT_URL not in line
    assert not (tmp_path / "a.json").exists()


def test_a_bad_slice_stops_before_any_sign_in(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def bad(root: Path) -> None:
        raise SliceError(["the slice manifest does not match"])

    monkeypatch.setattr(script, "verify", bad)
    monkeypatch.setattr(stage_b, "run_step_a", pytest.fail)
    opener = Opener()
    assert _run(script, _args(tmp_path, "a", *_ledger_args(tmp_path)), opener) == 3
    assert opener.calls == []


def _reader_key(tmp_path: Path, mode: int) -> Path:
    key = tmp_path / "reader.p8"
    key.write_text("not a real key\n", encoding="ascii")
    key.chmod(mode)
    return key


def test_step_c_reader_signs_in_by_key_pair_as_the_reader(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _reader_key(tmp_path, 0o600)

    def run_step_c(**kwargs: Any) -> stage_b.StepReport:  # noqa: ANN401
        kwargs["connect_reader"]()
        return _passed("c")

    monkeypatch.setattr(stage_b, "run_step_c", run_step_c)
    opener = Opener()
    argv = _args(tmp_path, "c", *_ledger_args(tmp_path), "--reader-key", str(key))
    assert _run(script, argv, opener) == 0
    assert opener.calls == [
        {
            "connection_name": "pharma",
            "user": "PHARMA_Q1_SVC",
            "authenticator": "SNOWFLAKE_JWT",
            "private_key_file": str(key),
            "role": "PHARMA_Q1_MARKET_ACCESS",
            "warehouse": "PHARMA_BENCH_WH",
            "login_timeout": 30,
            "session_parameters": {"STATEMENT_TIMEOUT_IN_SECONDS": 60},
            "client_session_keep_alive": False,
        }
    ]


def test_step_c_refuses_an_open_reader_key(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _reader_key(tmp_path, 0o644)
    monkeypatch.setattr(stage_b, "run_step_c", pytest.fail)
    opener = Opener()
    argv = _args(tmp_path, "c", *_ledger_args(tmp_path), "--reader-key", str(key))
    assert _run(script, argv, opener) == 3
    report = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    assert (
        report["reason"]
        == "nothing sent: the reader's private key has mode 644, not 600"
    )
    assert opener.calls == []


def test_step_b_refuses_a_file_that_is_not_a_public_key(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pem = tmp_path / "reader.pub"
    pem.write_text("-----BEGIN PRIVATE KEY-----\nAA==\n-----END PRIVATE KEY-----\n")
    monkeypatch.setattr(stage_b, "run_step_b", pytest.fail)
    argv = _args(
        tmp_path, "b", "--grant-role", "SECURITYADMIN", "--public-key", str(pem)
    )
    assert _run(script, argv) == 3
    report = json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))
    assert (
        report["reason"]
        == "nothing sent: reader.pub is not a PEM BEGIN PUBLIC KEY file"
    )


def test_step_b_takes_only_the_ruled_grant_roles(
    script: ModuleType, tmp_path: Path
) -> None:
    with pytest.raises(SystemExit) as stopped:
        script.parse(_args(tmp_path, "b", "--grant-role", "SYSADMIN"))
    assert stopped.value.code == 3
