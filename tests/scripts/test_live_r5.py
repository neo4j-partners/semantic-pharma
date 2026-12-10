"""FB-05: the one R5 command, with fake steps, a fake dev-pass subprocess and a
fake guard. No test imports the four R5 modules or makes a live call."""

import importlib
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pharma_eval.agent.config import DATABRICKS_ENV_DEFAULTS
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID

ROOT = Path(__file__).resolve().parents[2]
WAREHOUSE_ENV = DATABRICKS_ENV_DEFAULTS["warehouse_id_env"]
HASH = "bf8299f8" + "0" * 56
SUPPLIER = "FAKE-SUPPLIER-17"
ROW_VALUE = "Made-up row value 4242"
SQL = "SELECT secret_column FROM fake.table"
RUN_LINE = "b3-smoke_W_FAKE01_r1: turns=3 tools=2 cost=$0.0100 ok"


@pytest.fixture
def r5(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(ROOT / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "r5", raising=False)
    return importlib.import_module("r5")


@dataclass(frozen=True)
class FakeSummary:
    lines: tuple[str, ...]
    ok: bool


CLEAN = FakeSummary(
    ("W run_sql calls=2 errors=0", "W runs=1 failed=0", "no tool errors"), True
)
ERRORED = FakeSummary(
    ("W run_sql calls=2 errors=1", "W runs=1 failed=0", "tool errors: W run_sql"),
    False,
)


def _steps(r5: ModuleType, dev_pass: Callable[[], Sequence[Any]]) -> Any:  # noqa: ANN401
    probe = r5.Check("probes", "short-name W", True, "refused, no rows")
    equal = r5.Check("equality", "P5 trace FIELD_SALES", True, "same rows")
    p1 = r5.Check("p1-p7", "P1 FIELD_SALES", True, "same values")
    return r5.R5Steps(lambda: [probe], lambda: [equal], lambda: [p1], dev_pass)


def _fake_run(
    monkeypatch: pytest.MonkeyPatch, r5: ModuleType, outcome: int | None
) -> list[dict[str, Any]]:
    """Fake the dev-pass subprocess: an exit code, or None for a timeout."""
    seen: list[dict[str, Any]] = []

    # Through the script's subprocess module, the one the dev pass calls.
    def run(argv: list[str], **kwargs: Any) -> Any:  # noqa: ANN401
        seen.append({"argv": argv, **kwargs})
        if outcome is None:
            raise r5.subprocess.TimeoutExpired(argv, kwargs["timeout"])
        out = f"{RUN_LINE}\n{SQL}\n".encode()
        return r5.subprocess.CompletedProcess(argv, outcome, out, ROW_VALUE.encode())

    monkeypatch.setattr(r5.subprocess, "run", run)
    return seen


@dataclass(frozen=True)
class Case:
    """The probe's outcome, the dev pass's exit code (None for a timeout) and
    summary, then the exit code, the last line and a FAIL line it must print."""

    probe_ok: bool
    exit_code: int | None
    summary: FakeSummary
    code: int
    last: str
    fail_line: str | None


@pytest.mark.parametrize(
    "case",
    [
        Case(True, 0, CLEAN, 0, "R5 pass", None),
        Case(False, 0, CLEAN, 1, "R5 FAIL: 1 checks", "probes short-name W"),
        Case(True, 0, ERRORED, 1, "R5 FAIL: 2 checks", "dev-pass W run_sql calls=2"),
        Case(True, 4, CLEAN, 1, "R5 FAIL: 1 checks", "dev-pass run FAIL: cap stop"),
        Case(True, 3, CLEAN, 1, "R5 FAIL: 1 checks", "dev-pass run FAIL: infra stop"),
        Case(True, 1, CLEAN, 1, "R5 FAIL: 1 checks", "dev-pass run FAIL: exit 1"),
        Case(True, None, CLEAN, 1, "R5 FAIL: 1 checks", "dev-pass run FAIL: timed out"),
    ],
)
def test_run_r5_runs_the_steps_in_order_and_counts_failed_checks(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: Case,
) -> None:
    seen = _fake_run(monkeypatch, r5, case.exit_code)
    read: list[Path] = []

    def summarize(path: Path) -> FakeSummary:
        read.append(path)
        return case.summary

    probe = r5.Check("probes", "short-name W", case.probe_ok, "rows")
    steps = _steps(r5, lambda: r5.dev_pass(summarize))
    steps = r5.R5Steps(lambda: [probe], steps.equality, steps.p1_p7, steps.dev_pass)
    assert r5.run_r5(steps) == case.code
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines[:4]] == [
        "probes",
        "equality",
        "p1-p7",
        "dev-pass",
    ]
    assert lines[-1] == case.last
    failing = [line for line in lines[:-1] if " FAIL" in line]
    assert bool(failing) == (case.fail_line is not None), lines
    assert not failing or failing[0].startswith(case.fail_line or ""), lines
    [call] = seen
    assert call["argv"][-6:] == r5.DEV_PASS[-6:]
    assert call["argv"][-2:] == ["--plan", "eval/plans/b3-smoke.yaml"]
    assert (call["stdin"], call["timeout"]) == (r5.subprocess.DEVNULL, 3600)
    assert read == ([r5.SMOKE_RUNS] if case.exit_code == 0 else [])


def test_the_printed_lines_hold_no_value_sql_or_hash(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _fake_run(monkeypatch, r5, 0)

    def raises() -> list[Any]:
        raise ValueError(f"{SQL} returned {ROW_VALUE} for {SUPPLIER}, hash {HASH}")

    steps = _steps(r5, lambda: r5.dev_pass(lambda _: CLEAN))
    steps = r5.R5Steps(raises, steps.equality, steps.p1_p7, steps.dev_pass)
    assert r5.run_r5(steps) == 1
    out = capsys.readouterr().out
    assert "probes step FAIL: raised ValueError" in out
    for secret in (SQL, ROW_VALUE, SUPPLIER, HASH, HASH[:8], "FAKE01", "secret"):
        assert secret not in out, out


@pytest.fixture
def driver(
    r5: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, Path]:
    """Every file setup reads, valid, under tmp_path, with the guard passing."""
    files = {
        "env": tmp_path / "fake.env",
        "CALLS": tmp_path / "r5-calls.yaml",
        "VALUES": tmp_path / "r5-values.yaml",
        "EXPECTED": tmp_path / "r5-expected.yaml",
        "SMOKE_MANIFEST": tmp_path / "smoke-manifest.json",
        "SMOKE_PLAN": tmp_path / "b3-smoke.yaml",
    }
    files["env"].write_text("# fake settings\n", encoding="utf-8")
    files["CALLS"].write_text("calls: []\n", encoding="utf-8")
    files["VALUES"].write_text(
        f"manifest_hash: '{'1' * 64}'\nfilters: {{}}\n"
        f"certified:\n  P5:\n    supplier_id: {SUPPLIER}\n",
        encoding="utf-8",
    )
    files["EXPECTED"].write_text(
        f"genie_space_sha256: '{HASH}'\nshort_name_principal: FIELD_SALES\n",
        encoding="utf-8",
    )
    files["SMOKE_MANIFEST"].write_text("{}\n", encoding="utf-8")
    plan = r5.SMOKE_PLAN.read_text(encoding="utf-8")
    files["SMOKE_PLAN"].write_text(plan, encoding="utf-8")
    for name, path in files.items():
        if name != "env":
            monkeypatch.setattr(r5, name, path)
    monkeypatch.setattr(r5, "ROOT", tmp_path)
    monkeypatch.setenv("PHARMA_ENV_FILE", str(files["env"]))
    monkeypatch.setenv(WAREHOUSE_ENV, "fake-warehouse-id")
    monkeypatch.setattr(r5.guard, "failures", list)
    return files


def _delete(name: str) -> Callable[[dict[str, Path], pytest.MonkeyPatch], None]:
    return lambda files, _: files[name].unlink()


def _replace(name: str, old: str, new: str) -> Callable[..., None]:
    def edit(files: dict[str, Path], _: pytest.MonkeyPatch) -> None:
        path = files[name]
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), "utf-8")

    return edit


def _guard_fails(files: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    fails = ["the B1 done marker does not exist"]
    monkeypatch.setattr(sys.modules["r5"].guard, "failures", lambda: fails)


def _shared(files: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WAREHOUSE_ENV, SHARED_WAREHOUSE_ID)


def _recorder(live: list[Any]) -> Callable[[Any], int]:
    """A fake _live that records the setup it gets instead of building clients."""

    def record(given: Any) -> int:  # noqa: ANN401
        live.append(given)
        return 0

    return record


Change = Callable[[dict[str, Path], pytest.MonkeyPatch], None]


@pytest.mark.parametrize(
    "case",
    [
        (_delete("env"), "r5 refused: the env file does not exist"),
        (
            _guard_fails,
            "live script refused: the B1 done marker does not exist",
        ),
        (_shared, f"r5 refused: {WAREHOUSE_ENV} is the shared warehouse"),
        (_delete("CALLS"), "r5 refused: r5-calls.yaml does not exist"),
        (_delete("VALUES"), "r5 refused: r5-values.yaml does not exist"),
        (_delete("EXPECTED"), "r5 refused: r5-expected.yaml does not exist"),
        (_delete("SMOKE_MANIFEST"), "r5 refused: smoke-manifest.json does not exist"),
        (
            _replace("VALUES", "supplier_id", "material_id"),
            "r5 refused: r5-values.yaml has no P5 supplier_id",
        ),
        (
            _replace("EXPECTED", "FIELD_SALES", f"FIELD_SALES\nextra: '{HASH}'"),
            "r5 refused: r5-expected.yaml is invalid: ValidationError",
        ),
        (
            _replace("EXPECTED", HASH, HASH[:63]),
            "r5 refused: r5-expected.yaml is invalid: ValidationError",
        ),
        (
            _replace("SMOKE_PLAN", "cap_usd: 5", "cap_usd: 16"),
            "r5 refused: the smoke plan's cap is over the $15 R5 cap",
        ),
    ],
)
def test_a_setup_refusal_prints_one_line_and_exits_2_before_any_client(
    r5: ModuleType,
    driver: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: tuple[Change, str],
) -> None:
    change, line = case
    live: list[object] = []
    monkeypatch.setattr(r5, "_live", _recorder(live))
    change(driver, monkeypatch)
    with pytest.raises(SystemExit) as exit_info:
        r5.main()
    out = capsys.readouterr().out
    assert (exit_info.value.code, out.splitlines(), live) == (2, [line], [])
    for secret in (HASH, HASH[:8], SUPPLIER, "fake-warehouse-id"):
        assert secret not in out, out


def test_setup_passes_the_driver_values_on_to_the_live_steps(
    r5: ModuleType,
    driver: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    live: list[Any] = []
    monkeypatch.setattr(r5, "_live", _recorder(live))
    with pytest.raises(SystemExit) as exit_info:
        r5.main()
    assert (exit_info.value.code, capsys.readouterr().out) == (0, "")
    [given] = live
    assert given.values.certified["P5"]["supplier_id"] == SUPPLIER
    assert given.expected.genie_space_sha256 == HASH
    assert given.expected.short_name_principal.value == "FIELD_SALES"
