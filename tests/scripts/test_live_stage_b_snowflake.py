"""scripts/live/stage_b_snowflake.py on fakes: flags, env, refusals, sign-in
options, the report, the log line and the exit codes, and step h's fixture
file. No live call."""

from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from tests.pharma_eval.replacement.demo import test_stage_b_snowflake as sbs

from pharma_eval.q1_slice import SliceError
from pharma_eval.warehouse import stage_b_snowflake as stage_b
from pharma_eval.warehouse.demo import ACCOUNT_PLACEHOLDER, HIERARCHY_COLUMNS

REPO = Path(__file__).resolve().parents[2]
LEDGER_ID = "33f5524d-2e11-4c7e-af27-5a176a8c73ec"
ACCOUNT_URL = "https://acct.snowflakecomputing.com"
READER_USER_KEY = "PHARMA_SF_MARKET_ACCESS_USER"
READER_KEY_PATH_KEY = "PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH"


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "stage_b_snowflake", raising=False)
    module = importlib.import_module("stage_b_snowflake")
    monkeypatch.setattr(module.guard, "failures", list)
    monkeypatch.setattr(module, "verify", lambda root: f"verified:{root.name}")
    monkeypatch.setenv("SNOWFLAKE_ACCOUNT", "<account_locator>")
    monkeypatch.setenv("SNOWFLAKE_WAREHOUSE", "PHARMA_BENCH_WH")
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "PHARMA_BENCH")
    return module


class Conn:
    """A connection whose cursor records what it runs."""

    def __init__(self) -> None:
        self.executed: list[str] = []

    def cursor(self) -> Conn:
        return self

    def execute(self, sql: str) -> None:
        self.executed.append(sql)

    def close(self) -> None:
        pass


class Opener:
    """Records each connect's keyword arguments and the statements it ran."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.conns: list[Conn] = []

    def __call__(self, **kwargs: Any) -> Conn:  # noqa: ANN401
        self.calls.append(kwargs)
        self.conns.append(Conn())
        return self.conns[-1]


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
        ("b", "--public-key"),
        ("c", "--ledger, --ledger-id, --slice"),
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
            "external_browser_timeout": 30,
            "session_parameters": {"STATEMENT_TIMEOUT_IN_SECONDS": 60},
            "client_session_keep_alive": False,
        }
    ]
    assert opener.conns[0].executed == []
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


def _reader_env(
    monkeypatch: pytest.MonkeyPatch, key: Path, user: str = "PHARMA_Q1_SVC"
) -> None:
    monkeypatch.setenv(READER_USER_KEY, user)
    monkeypatch.setenv(READER_KEY_PATH_KEY, str(key))


def test_step_c_reader_signs_in_through_the_shared_path_as_the_reader(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _reader_key(tmp_path, 0o600)
    _reader_env(monkeypatch, key)
    seen: list[tuple[Any, ...]] = []

    def reader_connect(credentials: Any, endpoint: Any) -> str:  # noqa: ANN401
        seen.append((credentials, endpoint))
        return "reader"

    def run_step_c(**kwargs: Any) -> stage_b.StepReport:  # noqa: ANN401
        assert kwargs["connect_reader"]() == "reader"
        return _passed("c")

    monkeypatch.setattr(stage_b, "reader_connect", reader_connect)
    monkeypatch.setattr(stage_b, "run_step_c", run_step_c)
    opener = Opener()
    assert _run(script, _args(tmp_path, "c", *_ledger_args(tmp_path)), opener) == 0
    [(credentials, endpoint)] = seen
    assert credentials.keys == (READER_USER_KEY, READER_KEY_PATH_KEY)
    assert credentials.role == "PHARMA_Q1_MARKET_ACCESS"
    assert (endpoint.warehouse, endpoint.database) == (
        "PHARMA_BENCH_WH",
        "PHARMA_BENCH",
    )
    assert opener.calls == []


@pytest.mark.parametrize(
    ("mode", "user", "said"),
    [
        (0o644, "PHARMA_Q1_SVC", "the reader's private key has mode 644, not 600"),
        (0o600, "SOMEONE_ELSE", "the reader env user is not PHARMA_Q1_SVC"),
    ],
)
def test_step_c_refuses_an_open_key_or_another_user_before_sign_in(  # noqa: PLR0913, PLR0917 - three fixtures, three cases
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: int,
    user: str,
    said: str,
) -> None:
    _reader_env(monkeypatch, _reader_key(tmp_path, mode), user)
    monkeypatch.setattr(stage_b, "run_step_c", pytest.fail)
    monkeypatch.setattr(stage_b, "reader_connect", pytest.fail)
    opener = Opener()
    assert _run(script, _args(tmp_path, "c", *_ledger_args(tmp_path)), opener) == 3
    report = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    assert report["reason"] == f"nothing sent: {said}"
    assert "SOMEONE_ELSE" not in report["reason"]
    assert opener.calls == []


def test_step_c_stops_when_the_reader_env_is_unset(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(READER_USER_KEY, raising=False)
    monkeypatch.delenv(READER_KEY_PATH_KEY, raising=False)
    monkeypatch.setattr(stage_b, "run_step_c", pytest.fail)
    assert _run(script, _args(tmp_path, "c", *_ledger_args(tmp_path))) == 3
    report = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    assert READER_USER_KEY in report["reason"]


@pytest.mark.parametrize(
    ("name", "value"),
    [("SNOWFLAKE_WAREHOUSE", "OTHER_WH"), ("SNOWFLAKE_DATABASE", "OTHER_DB")],
)
@pytest.mark.parametrize("step", ["a", "b", "c"])
def test_every_step_stops_unless_the_env_names_the_planned_warehouse_and_database(  # noqa: PLR0913, PLR0917 - three fixtures, three cases
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
    step: str,
) -> None:
    monkeypatch.setenv(name, value)
    for run_name in ("run_step_a", "run_step_b", "run_step_c"):
        monkeypatch.setattr(stage_b, run_name, pytest.fail)
    extra = ["--public-key", "x.pub"] if step == "b" else _ledger_args(tmp_path)
    opener = Opener()
    assert _run(script, _args(tmp_path, step, *extra), opener) == 3
    report = json.loads((tmp_path / f"{step}.json").read_text(encoding="utf-8"))
    assert f"{name} must be" in report["reason"]
    assert opener.calls == []


def test_step_b_refuses_a_file_that_is_not_a_public_key(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pem = tmp_path / "reader.pub"
    pem.write_text("-----BEGIN PRIVATE KEY-----\nAA==\n-----END PRIVATE KEY-----\n")
    monkeypatch.setattr(stage_b, "run_step_b", pytest.fail)
    argv = _args(tmp_path, "b", "--public-key", str(pem))
    assert _run(script, argv) == 3
    report = json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))
    assert (
        report["reason"]
        == "nothing sent: reader.pub is not a PEM BEGIN PUBLIC KEY file"
    )


@pytest.mark.parametrize("flag", ["--grant-role", "--reader-key"])
def test_the_removed_flags_are_usage_errors(
    script: ModuleType, tmp_path: Path, flag: str
) -> None:
    with pytest.raises(SystemExit) as stopped:
        script.parse(_args(tmp_path, "b", flag, "X"))
    assert stopped.value.code == 3


def test_step_b_operator_sessions_name_no_warehouse(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pem = tmp_path / "reader.pub"
    pem.write_text("unused\n")
    monkeypatch.setattr(stage_b.PublicKey, "read", lambda path: "key")

    def run_step_b(**kwargs: Any) -> stage_b.StepReport:  # noqa: ANN401
        assert kwargs["public_key"] == "key"
        kwargs["connect"]("USERADMIN", None)
        report = _passed("b")
        report.reserved_micros = report.settled_micros = 0
        return report

    monkeypatch.setattr(stage_b, "run_step_b", run_step_b)
    opener = Opener()
    assert _run(script, _args(tmp_path, "b", "--public-key", str(pem)), opener) == 0
    assert [(c["role"], c["warehouse"]) for c in opener.calls] == [("USERADMIN", None)]
    assert opener.conns[0].executed == []


def test_a_missing_out_folder_stops_before_anything(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_b, "run_step_a", pytest.fail)
    argv = _args(tmp_path, "a", *_ledger_args(tmp_path))
    argv[argv.index("--out") + 1] = str(tmp_path / "missing" / "a.json")
    opener = Opener()
    assert _run(script, argv, opener) == 3
    assert opener.calls == []
    assert not (tmp_path / "a.log").exists()


def test_a_record_that_cannot_be_written_after_the_step_is_a_fault(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def run_step_a(**_: Any) -> stage_b.StepReport:  # noqa: ANN401
        (tmp_path / "a.json").mkdir()
        return _passed("a")

    monkeypatch.setattr(stage_b, "run_step_a", run_step_a)
    assert _run(script, _args(tmp_path, "a", *_ledger_args(tmp_path))) == 2
    said = capsys.readouterr().err
    assert "fault: the step ended pass (exit 0) but its record could not be" in said
    assert "reconcile from the ledger" in said


# --- step h: the Q10 (c) hierarchy recording read ------------------------------


def _h_args(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "--step",
        "h",
        "--out",
        str(tmp_path / "h.json"),
        "--log",
        str(tmp_path / "h.log"),
        *extra,
    ]


def _fixture(tmp_path: Path) -> Path:
    return tmp_path / "hierarchy.json"


@pytest.mark.parametrize(
    ("step", "extra", "missing"),
    [
        ("h", (), "--fixture"),
        (
            "a",
            ("--ledger", "l", "--ledger-id", LEDGER_ID, "--slice", "s"),
            "--connection",
        ),
        ("b", ("--public-key", "x.pub"), "--connection"),
        (
            "c",
            ("--ledger", "l", "--ledger-id", LEDGER_ID, "--slice", "s"),
            "--connection",
        ),
    ],
)
def test_step_h_needs_a_fixture_and_the_operator_steps_a_connection(  # noqa: PLR0913, PLR0917 - three fixtures, three cases
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    extra: tuple[str, ...],
    missing: str,
) -> None:
    for name in ("run_step_a", "run_step_b", "run_step_c", "run_step_h"):
        monkeypatch.setattr(stage_b, name, pytest.fail)
    argv = [
        "--step",
        step,
        "--out",
        str(tmp_path / f"{step}.json"),
        "--log",
        str(tmp_path / f"{step}.log"),
        *extra,
    ]
    opener = Opener()
    assert _run(script, argv, opener) == 3
    report = json.loads((tmp_path / f"{step}.json").read_text(encoding="utf-8"))
    assert report["reason"] == f"nothing sent: step {step} needs {missing}"
    assert opener.calls == []


def test_an_existing_fixture_is_never_overwritten(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fixture(tmp_path).write_text("first read\n", encoding="utf-8")
    monkeypatch.setattr(stage_b, "run_step_h", pytest.fail)
    argv = _h_args(tmp_path, "--fixture", str(_fixture(tmp_path)))
    assert _run(script, argv) == 3
    assert _fixture(tmp_path).read_text(encoding="utf-8") == "first read\n"
    assert not (tmp_path / "h.json").exists()
    assert "stop:" in _log(tmp_path, "h")


def test_a_missing_fixture_folder_stops_before_anything(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_b, "run_step_h", pytest.fail)
    argv = _h_args(tmp_path, "--fixture", str(tmp_path / "missing" / "h.json"))
    assert _run(script, argv) == 3
    assert not (tmp_path / "h.log").exists()


@pytest.fixture
def reader_account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> sbs.FakeAccount:
    """A fake account the reader signs in to through the shared path."""
    account = sbs.FakeAccount(sbs.FakeClock(), {})
    _reader_env(monkeypatch, _reader_key(tmp_path, 0o600))
    monkeypatch.setattr(
        stage_b,
        "reader_connect",
        lambda credentials, endpoint: account.connect_reader(),
    )
    return account


def _no_account_values(*paths: Path) -> None:
    for path in paths:
        text = path.read_text(encoding="utf-8").casefold()
        for hidden in (sbs.LOCATOR, sbs.ACCOUNT_NAME, "snowflakecomputing"):
            assert hidden.casefold() not in text, path.name


def test_step_h_writes_the_six_column_fixture_and_its_verdict_with_no_account(
    script: ModuleType, tmp_path: Path, reader_account: sbs.FakeAccount
) -> None:
    """ACCEPTED_ROLES ships empty, so the first read exits 3 on the role rows
    and still writes every row, placeholdered, with the verdict beside them."""
    fixture = _fixture(tmp_path)
    opener = Opener()
    assert _run(script, _h_args(tmp_path, "--fixture", str(fixture)), opener) == 3
    assert opener.calls == []
    written = json.loads(fixture.read_text(encoding="utf-8"))
    assert set(written) == {"source", "rows", "databases", "verdict", "reason"}
    assert len(written["rows"]) == 272
    assert len(written["databases"]) == 8
    assert {tuple(row) for row in written["rows"]} == {HIERARCHY_COLUMNS}
    assert {r["name"] for r in written["rows"] if r["granted_on"] == "ACCOUNT"} == {
        ACCOUNT_PLACEHOLDER
    }
    report = json.loads((tmp_path / "h.json").read_text(encoding="utf-8"))
    assert (written["verdict"], written["reason"]) == ("stop", report["reason"])
    assert (report["reserved_micros"], report["settled_micros"]) == (0, None)
    line = _log(tmp_path, "h")
    assert "step=h verdict=stop exit=3 reserved=0 settled=None" in line
    assert f"fixture={fixture}" in line
    _no_account_values(fixture, tmp_path / "h.json", tmp_path / "h.log")


def test_step_h_passes_once_the_role_rows_are_accepted(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reader_account: sbs.FakeAccount,
) -> None:
    sbs._accept_all_roles(monkeypatch)
    fixture = _fixture(tmp_path)
    assert _run(script, _h_args(tmp_path, "--fixture", str(fixture))) == 0
    written = json.loads(fixture.read_text(encoding="utf-8"))
    assert (written["verdict"], written["reason"]) == ("pass", None)
    _no_account_values(fixture, tmp_path / "h.json", tmp_path / "h.log")


def test_step_h_writes_no_fixture_when_a_field_names_the_account(
    script: ModuleType, tmp_path: Path, reader_account: sbs.FakeAccount
) -> None:
    reader_account.hierarchy.append(
        sbs._grant("PUBLIC", "IMPORTED PRIVILEGES", "DATABASE", f"share_{sbs.LOCATOR}")
    )
    fixture = _fixture(tmp_path)
    assert _run(script, _h_args(tmp_path, "--fixture", str(fixture))) == 3
    assert not fixture.exists()
    assert "fixture=none" in _log(tmp_path, "h")
    _no_account_values(tmp_path / "h.json", tmp_path / "h.log")


def test_a_fixture_that_cannot_be_written_after_the_read_is_a_fault(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reader_account: sbs.FakeAccount,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixture = _fixture(tmp_path)
    real = stage_b.run_step_h

    def run_step_h(**kwargs: Any) -> stage_b.StepH:  # noqa: ANN401
        step = real(**kwargs)
        fixture.mkdir()
        return step

    monkeypatch.setattr(stage_b, "run_step_h", run_step_h)
    assert _run(script, _h_args(tmp_path, "--fixture", str(fixture))) == 2
    said = capsys.readouterr().err
    assert "fault: the step ended stop (exit 3) but its record could not be" in said
    assert not (tmp_path / "h.json").exists()
