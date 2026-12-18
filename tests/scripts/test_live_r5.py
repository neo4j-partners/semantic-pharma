"""FB-05: the one R5 command, with fake steps, a fake dev-pass subprocess and a
fake guard. No test runs the four R5 modules' checks or makes a live call;
test_live_r5_wiring.py runs them on fakes."""

import importlib
import json
import logging
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from databricks.sdk.service.dashboards import GenieSpace

from pharma_eval.agent import fakes
from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries
from pharma_eval.agent.config import DATABRICKS_ENV_DEFAULTS, load_arms_config
from pharma_eval.agent.registry import ToolRegistry, ToolSpec
from pharma_eval.records import Arm
from pharma_eval.warehouse.principals import Principal
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_semantic.shared.tool_contract import Platform, ToolResult
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]
WAREHOUSE_ENV = DATABRICKS_ENV_DEFAULTS["warehouse_id_env"]
PATH_ENV = DATABRICKS_ENV_DEFAULTS["http_path_env"]
HTTP_PATH = "/sql/1.0/warehouses/fake-path-value"
HASH = "d428dfd1" + "0" * 56
SUPPLIER = "FAKE-SUPPLIER-17"
ROW_VALUE = "Made-up row value 4242"
SQL = "SELECT secret_column FROM fake.table"
RUN_LINE = "b3-smoke_W_XQ01_r1: turns=3 tools=2 cost=$0.0100 ok"
W, G = Arm.WAREHOUSE, Arm.GENIE


@pytest.fixture
def r5(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(ROOT / "scripts" / "live"))
    monkeypatch.delitem(sys.modules, "r5", raising=False)
    module = importlib.import_module("r5")
    # The dev pass writes its log here, in a folder it must create.
    monkeypatch.setattr(module, "DEV_PASS_LOG", tmp_path / "b3" / "r5-dev-pass.log")
    monkeypatch.setattr(module, "READBACK", tmp_path / "r5-genie-readback.json")
    # main() quiets the driver's logger, so the level goes back after each test.
    driver_logger = logging.getLogger(module.DRIVER_LOGGER)
    level = driver_logger.level
    yield module
    driver_logger.setLevel(level)


@dataclass(frozen=True)
class FakeSummary:
    calls: Mapping[tuple[Arm, str], int]
    errors: Mapping[tuple[Arm, str], int] = field(default_factory=dict)
    finished: Mapping[Arm, int] = field(default_factory=lambda: {W: 1, G: 1})
    failed: Mapping[Arm, int] = field(default_factory=dict)


PLANNED = {W: 1, G: 1}
TOOLS = {W: ("list_tables", "run_sql"), G: ("genie_ask",)}
CALLS = {(W, "list_tables"): 1, (W, "run_sql"): 2, (G, "genie_ask"): 1}
CLEAN = FakeSummary(CALLS)
ERRORED = FakeSummary(CALLS, {(W, "run_sql"): 1})


def _dev_pass(
    r5: ModuleType,
    summary: FakeSummary,
    direct: Sequence[tuple[Arm, str, bool]] = (),
) -> Callable[[], Sequence[Any]]:
    log = r5.CallLog(list(direct))
    return lambda: r5.dev_pass(lambda _: summary, PLANNED, TOOLS, log)


def _steps(r5: ModuleType, dev_pass: Callable[[], Sequence[Any]]) -> Any:  # noqa: ANN401
    probe = r5.Check("probes", "short-name W", True, "refused, no rows")
    equal = r5.Check("equality", "P5 trace FIELD_SALES", True, "same rows")
    p1 = r5.Check("p1-p7", "P1 FIELD_SALES", True, "same values")
    return r5.R5Steps(
        lambda: [probe], lambda: [equal], lambda: [p1], lambda: [], dev_pass
    )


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
        kwargs["stdout"].write(f"{RUN_LINE}\n{SQL}\n{ROW_VALUE}\n".encode())
        return r5.subprocess.CompletedProcess(argv, outcome)

    monkeypatch.setattr(r5.subprocess, "run", run)
    return seen


@dataclass(frozen=True)
class Case:
    """The probe's outcome, the dev pass's exit code (None for a timeout) and
    summary, then the exit code, the last line and the first FAIL or REVIEW line
    it must print."""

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
        Case(False, 0, CLEAN, 1, "R5 FAIL: 2 checks", "probes short-name W"),
        Case(
            True,
            0,
            ERRORED,
            0,
            "R5 pass, 1 lines to review",
            "dev-pass W run_sql errors=1 REVIEW",
        ),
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
    log = r5.CallLog()
    steps = _steps(r5, lambda: r5.dev_pass(summarize, PLANNED, TOOLS, log))
    steps = r5.R5Steps(
        lambda: [probe], steps.equality, steps.p1_p7, steps.coverage, steps.dev_pass
    )
    assert r5.run_r5(steps) == case.code
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines[:4]] == [
        "probes",
        "equality",
        "p1-p7",
        "dev-pass",
    ]
    assert lines[-1] == case.last
    marked = [line for line in lines[:-1] if " FAIL" in line or "REVIEW" in line]
    assert bool(marked) == (case.fail_line is not None), lines
    assert not marked or marked[0].startswith(case.fail_line or ""), lines
    if not case.probe_ok:
        assert (seen, read) == ([], [])
        return
    [call] = seen
    assert call["argv"][-6:] == r5.DEV_PASS[-6:]
    assert call["argv"][-2:] == ["--plan", "eval/plans/b3-smoke.yaml"]
    assert (call["stdin"], call["timeout"]) == (r5.subprocess.DEVNULL, 3600)
    assert read == ([r5.SMOKE_RUNS] if case.exit_code == 0 else [])


COUNTED = {
    "clean": (CLEAN, (), []),
    "uncovered tool": (
        FakeSummary({**CALLS, (W, "list_tables"): 1}, {(W, "list_tables"): 1}),
        [(W, "list_tables", False)],
        ["dev-pass coverage W list_tables FAIL: no error-free call"],
    ),
    "covered only by a direct call": (
        FakeSummary({(W, "run_sql"): 2, (G, "genie_ask"): 1}),
        [(W, "list_tables", True)],
        [],
    ),
    "covered only by the dev pass": (CLEAN, [(W, "run_sql", False)], []),
    "fewer finished than planned": (
        FakeSummary(CALLS, finished={W: 0, G: 1}),
        (),
        ["dev-pass runs W FAIL: 0 finished of 1 planned"],
    ),
    "an arm with no record": (
        FakeSummary(CALLS, finished={W: 1}),
        (),
        ["dev-pass runs G FAIL: 0 finished of 1 planned"],
    ),
    "a failed run": (
        FakeSummary(CALLS, failed={W: 1, G: 0}),
        (),
        ["dev-pass failed W FAIL: 1 failed runs"],
    ),
}


@pytest.mark.parametrize("case", COUNTED)
def test_dev_pass_fails_uncovered_tools_short_arms_and_failed_runs(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: str,
) -> None:
    summary, direct, fails = COUNTED[case]
    _fake_run(monkeypatch, r5, 0)
    assert r5.run_r5(_steps(r5, _dev_pass(r5, summary, direct))) == int(bool(fails))
    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines[:-1] if " FAIL" in line] == fails
    runs = [line for line in lines if line.startswith("dev-pass runs ")]
    assert len(runs) == len(PLANNED), lines
    assert lines[-1] == (f"R5 FAIL: {len(fails)} checks" if fails else "R5 pass")


def test_error_calls_print_review_lines_and_still_pass(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _fake_run(monkeypatch, r5, 0)
    calls = {**CALLS, (G, "genie_ask"): 2}
    errors = {(W, "run_sql"): 1, (W, "list_tables"): 0, (G, "genie_ask"): 1}
    assert r5.run_r5(_steps(r5, _dev_pass(r5, FakeSummary(calls, errors)))) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if "REVIEW" in line] == [
        "dev-pass W run_sql errors=1 REVIEW",
        "dev-pass G genie_ask errors=1 REVIEW",
    ]
    assert lines[-1] == "R5 pass, 2 lines to review"


def _raises() -> list[Any]:
    raise RuntimeError("fake outage")


@pytest.mark.parametrize("earlier", ["failed check", "raised step"])
def test_an_earlier_failure_skips_the_dev_pass(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    earlier: str,
) -> None:
    seen = _fake_run(monkeypatch, r5, 0)
    steps = _steps(r5, _dev_pass(r5, CLEAN))
    failed = [r5.Check("equality", "P5 trace FIELD_SALES", False, "rows differ")]
    equality = _raises if earlier == "raised step" else lambda: failed
    steps = r5.R5Steps(
        steps.probes, equality, steps.p1_p7, steps.coverage, steps.dev_pass
    )
    assert r5.run_r5(steps) == 1
    lines = capsys.readouterr().out.splitlines()
    dev = [line for line in lines if line.startswith("dev-pass")]
    assert dev == ["dev-pass run FAIL: skipped, earlier checks failed"]
    assert (lines[-1], seen) == ("R5 FAIL: 2 checks", [])
    assert not r5.DEV_PASS_LOG.exists()


def test_the_dev_pass_output_lands_in_the_log_and_not_on_stdout(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = _fake_run(monkeypatch, r5, 0)
    assert r5.run_r5(_steps(r5, _dev_pass(r5, CLEAN))) == 0
    out = capsys.readouterr()
    logged = r5.DEV_PASS_LOG.read_text(encoding="utf-8")
    assert all(text in logged for text in (RUN_LINE, SQL, ROW_VALUE))
    assert not any(text in out.out + out.err for text in (RUN_LINE, SQL, ROW_VALUE))
    assert seen[0]["stderr"] == r5.subprocess.STDOUT


def test_the_printed_lines_hold_no_value_sql_or_hash(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _fake_run(monkeypatch, r5, 0)

    def raises() -> list[Any]:
        raise ValueError(f"{SQL} returned {ROW_VALUE} for {SUPPLIER}, hash {HASH}")

    steps = _steps(r5, _dev_pass(r5, CLEAN))
    steps = r5.R5Steps(
        raises, steps.equality, steps.p1_p7, steps.coverage, steps.dev_pass
    )
    assert r5.run_r5(steps) == 1
    out = capsys.readouterr().out
    assert "probes step FAIL: raised ValueError" in out
    for secret in (SQL, ROW_VALUE, SUPPLIER, HASH, HASH[:8], "XQ01", "secret"):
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
        "SPEND": tmp_path / "r5-spend.yaml",
        "SMOKE_PLAN": tmp_path / "b3-smoke.yaml",
        "SMOKE_RESULTS": tmp_path / "eval/results/b3-smoke",
        "DEV_PASS_LOG": tmp_path / "runs-local/b3/r5-dev-pass.log",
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
    files["SPEND"].write_text(SPEND, encoding="utf-8")
    plan = r5.SMOKE_PLAN.read_text(encoding="utf-8")
    files["SMOKE_PLAN"].write_text(plan, encoding="utf-8")
    monkeypatch.delenv(PATH_ENV, raising=False)
    for name, path in files.items():
        if name != "env":
            monkeypatch.setattr(r5, name, path)
    monkeypatch.setattr(r5, "ROOT", tmp_path)
    monkeypatch.setenv("PHARMA_ENV_FILE", str(files["env"]))
    monkeypatch.setenv(WAREHOUSE_ENV, "fake-warehouse-id")
    monkeypatch.setattr(r5.guard, "failures", list)
    return files


SPEND = "- {step: R4 fresh genie, usd: 2.5}\n- {step: R5 attempt 1, usd: 7}\n"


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


def _http_path(files: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(PATH_ENV, HTTP_PATH)


def _create(name: str) -> Callable[[dict[str, Path], pytest.MonkeyPatch], None]:
    def make(files: dict[str, Path], _: pytest.MonkeyPatch) -> None:
        files[name].parent.mkdir(parents=True)
        if name == "SMOKE_RESULTS":
            files[name].mkdir()
        else:
            files[name].write_text(RUN_LINE, encoding="utf-8")

    return make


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
        (
            _http_path,
            f"r5 refused: {PATH_ENV} is set; unset it, the path comes from "
            f"{WAREHOUSE_ENV}",
        ),
        (_delete("CALLS"), "r5 refused: r5-calls.yaml does not exist"),
        (_delete("VALUES"), "r5 refused: r5-values.yaml does not exist"),
        (_delete("EXPECTED"), "r5 refused: r5-expected.yaml does not exist"),
        (_delete("SMOKE_MANIFEST"), "r5 refused: smoke-manifest.json does not exist"),
        (
            _create("SMOKE_RESULTS"),
            "r5 refused: eval/results/b3-smoke exists; move it aside under runs-local",
        ),
        (
            _create("DEV_PASS_LOG"),
            "r5 refused: runs-local/b3/r5-dev-pass.log exists; "
            "move it aside under runs-local",
        ),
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
        (
            _replace("CALLS", "calls: []", "calls: [{id: x}]"),
            "r5 refused: r5-calls.yaml is invalid: TypeError",
        ),
        (
            _delete("SPEND"),
            "r5 refused: r5-spend.yaml is missing or invalid: FileNotFoundError",
        ),
        *(
            (
                _replace("SPEND", SPEND, bad),
                "r5 refused: r5-spend.yaml is missing or invalid: ValidationError",
            )
            for bad in (
                "{step: R4 fresh genie, usd: 2.5}\n",
                "- {step: '', usd: 2.5}\n",
                "- {step: R4 fresh genie, usd: -0.5}\n",
                "- {step: R4 fresh genie, usd: '2.5'}\n",
                "- {step: R4 fresh genie, usd: 2.5, note: x}\n",
                "- {usd: 2.5}\n",
            )
        ),
        (
            _replace("SPEND", "usd: 7", "usd: 7.51"),
            "r5 refused: the spend so far plus the smoke plan's cap is over the "
            "$15 cap",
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
    for secret in (HASH, HASH[:8], SUPPLIER, "fake-warehouse-id", HTTP_PATH):
        assert secret not in out, out
    for ledger in ("R4 fresh genie", "2.5", "7.51", "10.01", "15.01"):
        assert ledger not in out, out


def test_the_dev_pass_never_resumes(r5: ModuleType) -> None:
    assert not any(arg.startswith("--resume") for arg in r5.DEV_PASS)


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
    assert given.calls == ()
    assert given.values.certified["P5"]["supplier_id"] == SUPPLIER
    assert given.expected.genie_space_sha256 == HASH
    assert given.expected.short_name_principal.value == "FIELD_SALES"


def test_arm_tools_match_the_registries_built_from_the_same_config(
    r5: ModuleType,
) -> None:
    config = load_arms_config(ROOT / "eval/config/arms.yaml")
    base = BaseTools(fakes.dry_run_catalog(), fakes.FakeSqlBackend(Platform.DATABRICKS))
    arms = [Arm.WAREHOUSE, Arm.KNOWLEDGE, Arm.DATABRICKS, Arm.NEO4J]
    tools = r5.arm_tools(config)
    for arm, registry in _registries(config, arms, base, None).items():
        assert list(tools[arm]) == registry.names(), arm
    assert set(tools) == set(Arm) - {Arm.SNOWFLAKE}  # R5 is a B3 check
    assert tools[Arm.GENIE] == ("genie_ask",)
    assert "run_sql" in tools[Arm.WAREHOUSE]


OK_SQL = "SELECT 2"
RECORDED = {
    "only the control succeeds": (
        ["SELECT 1", SQL],
        [(Arm.NEO4J, "list_tables", True), (Arm.NEO4J, "run_sql", False)],
        ["coverage N run_sql"],
    ),
    "a real statement succeeds": (
        ["SELECT 1", SQL, OK_SQL],
        [
            (Arm.NEO4J, "list_tables", True),
            (Arm.NEO4J, "run_sql", False),
            (Arm.NEO4J, "run_sql", True),
        ],
        [],
    ),
}


@pytest.mark.parametrize(
    ("sql", "logged", "uncovered"), RECORDED.values(), ids=RECORDED
)
def test_each_executor_records_whether_its_call_had_an_error_but_the_control(
    r5: ModuleType,
    sql: list[str],
    logged: list[tuple[Arm, str, bool]],
    uncovered: list[str],
) -> None:
    def run_sql(tool_input: dict[str, Any], _c: object) -> ToolResult:
        ok = tool_input["sql"] in ("SELECT 1", OK_SQL)
        return ToolResult(
            result={"rows": [{"v": 1}]} if ok else None,
            error=None if ok else "fake error",
        )

    registry = ToolRegistry()
    list_tables = lambda _i, _c: ToolResult(result=[])  # noqa: E731
    registry.register(ToolSpec("list_tables", "fake", {"type": "object"}, list_tables))
    registry.register(ToolSpec("run_sql", "fake", {"type": "object"}, run_sql))
    principals = {Role.FIELD_SALES: Principal(role=Role.FIELD_SALES, name="sp-fake")}
    log = r5.CallLog()
    run = r5._recorded(Arm.NEO4J, r5._dispatch(registry, principals), log, "SELECT 1")
    run("list_tables", {}, Role.FIELD_SALES)
    results = [run("run_sql", {"sql": q}, Role.FIELD_SALES) for q in sql]
    assert results[0].error is None
    assert log.calls == logged
    tools = {Arm.NEO4J: ("list_tables", "run_sql")}
    checks = r5._counted(FakeSummary({}, finished={}), {}, tools, log)
    assert [c.name for c in checks if not c.ok] == uncovered


CLIENT_ERRORS = {
    "an unset variable": (None, "ConfigError"),
    "a connection error": ("databricks_backend", "ConnectionError"),
    "a Neo4j wiring error": ("_wire_neo", "ConnectionError"),
}


@pytest.mark.parametrize(("target", "error"), CLIENT_ERRORS.values(), ids=CLIENT_ERRORS)
def test_a_client_build_error_prints_its_type_only_and_exits_2(
    r5: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    target: str | None,
    error: str,
) -> None:
    host = "https://fake-host.invalid/sql/1.0/warehouses/fake-path-value"

    def fails(*_args: object) -> None:
        raise ConnectionError(f"cannot reach {host}")

    monkeypatch.setattr(r5, "resolve_application_ids", dict)
    monkeypatch.setenv("DATABRICKS_HOST", "https://fake-host.invalid")
    monkeypatch.setenv(WAREHOUSE_ENV, "fake-warehouse-id")
    monkeypatch.delenv(PATH_ENV, raising=False)
    monkeypatch.setattr(
        r5,
        "databricks_backend",
        lambda _endpoint: fakes.FakeSqlBackend(Platform.DATABRICKS),
    )
    if target is None:
        monkeypatch.delenv(r5.SPACE_ENV, raising=False)
    else:
        monkeypatch.setenv(r5.SPACE_ENV, "fake-space-id")
        monkeypatch.setattr(r5, target, fails)
    with pytest.raises(SystemExit) as exit_info:
        r5._live(None)
    out = capsys.readouterr()
    line = f"r5 refused: client setup failed: {error}"
    assert (exit_info.value.code, out.out.splitlines(), out.err) == (2, [line], "")
    assert "fake-host" not in out.out


QUESTIONS = """\
as_of: "2026-09-30"
questions:
""" + "".join(
    f"""\
  - id: {qid}
    category: made-up
    role: FIELD_SALES
    question: "Made-up question {qid}"
    check: "Gives one count"
"""
    for qid in ("XQ01", "XQ02", "XQ03")
)


def test_planned_counts_count_each_arm_of_planned_runs(
    r5: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "questions.yaml").write_text(QUESTIONS, encoding="utf-8")
    (tmp_path / "holdout").mkdir()
    plan = tmp_path / "plan.yaml"
    plan.write_text(
        f"manifest: {tmp_path / 'manifest.json'}\n"
        f"questions: [{tmp_path / 'questions.yaml'}]\n"
        f"holdout_dir: {tmp_path / 'holdout'}\n"
        "holdout_questions: []\n"
        "phases:\n"
        "  - {name: a, sections: [s1, s2], questions: [XQ01, XQ02], arms: [W, G],"
        " seed: 1, workers: 1, cap_usd: 1}\n"
        "  - {name: b, sections: [s1], questions: [XQ03], arms: [W],"
        " seed: 1, workers: 1, cap_usd: 1}\n",
        encoding="utf-8",
    )
    assert r5.planned_counts(plan) == {Arm.WAREHOUSE: 5, Arm.GENIE: 4}


def _never(*_args: object) -> ToolResult:
    raise AssertionError("no call expected")


def _live_steps(
    r5: ModuleType,
    driver: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    replaced: dict[str, object],
) -> Any:  # noqa: ANN401 - the module loads at run time
    """The live steps on the driver files, with fake clients and the named
    step modules replaced."""
    live: list[Any] = []
    monkeypatch.setattr(r5, "_live", _recorder(live))
    with pytest.raises(SystemExit):
        r5.main()
    [given] = live
    mods = r5._modules()
    monkeypatch.setattr(r5, "_modules", lambda: mods | replaced)
    space = GenieSpace("01f1fake0space0id", "fake", serialized_space="{}")
    clients = r5.Clients(
        dict.fromkeys(Arm, _never),
        _never,
        lambda: space,
        [Role.FIELD_SALES],
        DEFAULT_NAMES,
    )
    return r5.steps(given, clients)


def test_the_genie_read_back_is_kept_as_canonical_json(
    r5: ModuleType, driver: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def run_probes(*args: Any) -> tuple[()]:  # noqa: ANN401
        args[3]()
        return ()

    baseline = r5._modules()["r5_probes"].genie_baseline
    probes = SimpleNamespace(
        POSITIVE_CONTROL="SELECT 1", genie_baseline=baseline, run_probes=run_probes
    )
    steps = _live_steps(r5, driver, monkeypatch, {"r5_probes": probes})
    assert steps.probes() == []
    kept = r5.READBACK.read_text(encoding="utf-8")
    assert kept.endswith("\n")
    assert json.loads(kept)["title"] == "fake"
    space = GenieSpace("01f1fake0space0id", "fake", serialized_space="{}")
    assert kept == baseline.canonical(space) + "\n"


@pytest.mark.parametrize(
    ("raised", "check"),
    [
        ("coverage", ("coverage", "no P3 call filters on a computed dimension")),
        (TypeError(f"{SQL} gave {ROW_VALUE}"), ("error", "TypeError")),
        (ValueError(f"{SUPPLIER} not found"), ("error", "ValueError")),
    ],
    ids=["coverage", "type error", "value error"],
)
def test_only_the_coverage_error_is_labelled_coverage(
    r5: ModuleType,
    driver: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    raised: object,
    check: tuple[str, str],
) -> None:
    mods = r5._modules()
    error = (
        mods["r5_equality"].CoverageError("no P3 call filters on a computed dimension")
        if raised == "coverage"
        else raised
    )

    def run_equality(*_args: object) -> tuple[()]:
        raise error  # type: ignore[misc]

    equality = SimpleNamespace(
        CoverageError=mods["r5_equality"].CoverageError, run_equality=run_equality
    )
    steps = _live_steps(r5, driver, monkeypatch, {"r5_equality": equality})
    assert steps.equality() == [r5.Check("equality", check[0], False, check[1])]


def test_a_driver_log_record_does_not_reach_the_output(
    r5: ModuleType,
    driver: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(r5, "_live", _recorder([]))
    with pytest.raises(SystemExit):
        r5.main()
    host = "fake-host.databases.neo4j.io"
    logging.getLogger("neo4j.io").warning("[#0000]  _: <CONNECTION> %s", host)
    logging.getLogger("neo4j.pool").error("read timeout on %s", host)
    out = capsys.readouterr()
    assert host not in out.out + out.err
    assert not [r for r in caplog.records if r.name.startswith("neo4j")]
