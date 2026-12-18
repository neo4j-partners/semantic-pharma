"""Behavior of scripts/snowflake_tool_check.py, step 9.2. Nothing is run.

The metering answer is recorded from snow 3.36.0 against the live account.

Acceptance rules:
- The generated calls cover all eight arm S tools for all four roles.
- Every input passes its tool's schema, and the handlers accept it.
- Each call is recorded with its rows or its error, as soon as it returns.
- A reference set that returns a key is also read by that key.
- "rows" means the answer holds something, not only that the SQL returned rows.
- IC_ATTAINMENT is empty for the roles the secure view hides goals from, which
  is "filtered". A value for one of them is a "leak".
- A call with no rows, an error or a leak makes the exit code 1.
- A call that cannot reach Snowflake is recorded and the run goes on. After three
  in a row, the role's other calls are skipped.
- An unexpected exception is recorded with its call, then raised.
- credits reports what the warehouse used in the hours of the newest run, and
  says which of those hours have no figure.
- credits --dry-run runs nothing.
- credits says when a figure is not final: Snowflake can add to an hour for up
  to 6 hours after it ends.
- run and credits print their progress and write the same lines to a log in the
  run's folder, run.log and credits.log, including why they stopped.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Protocol

import jsonschema
import pytest

from pharma_eval.agent import sf_tools
from pharma_eval.agent.registry import ToolContext
from pharma_eval.warehouse.errors import InfraError as RunError
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_infra.core.context import Completed, Context
from pharma_semantic.shared.metric_specs import load_metric_specs
from pharma_semantic.shared.tool_contract import (
    REFERENCE_SETS,
    TOOL_PAIRS,
    Platform,
    ToolMeta,
    ToolResult,
)
from pharma_settings.roles import Role

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "scripts" / "snowflake_tool_check.py"
METERING = _ROOT / "tests/fixtures/snowflake/metering/pharma_bench_wh.json"
AS_OF = "2026-09-30"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("snowflake_tool_check", _SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check = _load_script()


def _values() -> object:
    specs = load_metric_specs(AS_OF).values()
    return check.R5Values(
        manifest_hash="0" * 64,
        filters={
            s.name: {d.name: "2026-01-01" for d in s.dimensions}
            for s in specs
            if s.status == "ratified" and s.dimensions
        },
        certified={
            "P5": {"supplier_id": "S-1", "material_id": "M-1"},
            "P6": {"material_id": "M-1", "finished_good": "M-2"},
        },
    )


class _Call(Protocol):
    id: str
    tool: str
    role: Role
    input: dict[str, Any]


def _calls() -> list[_Call]:
    calls: list[_Call] = check.build_calls(_values(), "PHARMA_BENCH", AS_OF)
    return calls


def test_the_calls_cover_every_tool_for_every_role() -> None:
    calls = _calls()
    assert {(c.tool, c.role) for c in calls} == {
        (name, role) for name in sf_tools.TOOL_NAMES for role in Role
    }
    sets = {c.input["set_name"] for c in calls if c.tool == "sf_get_reference"}
    assert sets == set(REFERENCE_SETS)
    assert len({(c.id, c.role) for c in calls}) == len(calls)


def test_every_input_passes_its_tool_schema() -> None:
    schemas = {f"sf_{p.n_tool}": p.n.input_schema for p in TOOL_PAIRS.values()}
    for call in _calls():
        jsonschema.validate(call.input, schemas[call.tool])


class _Executor:
    """Answers any statement with one row."""

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        return QueryResult(["NAME"], [["x"]], False)


def test_the_handlers_accept_the_metric_and_describe_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "PHARMA_BENCH")
    tools = sf_tools.SnowflakeTools(_Executor(), SnowflakeNames.from_env())
    for call in _calls():
        if call.tool not in {"sf_query_metric", "sf_describe_object"}:
            continue
        principal = Principal(call.role, "p")
        ctx = ToolContext("tool-check", call.id, call.role, principal)
        answer = tools.call(call.tool, call.input, ctx)
        assert answer.error is None, (call.id, answer.error)
        if call.tool == "sf_describe_object":
            assert answer.result["found"], call.id


def _answer(
    rows: int, error: str | None = None, result: dict[str, object] | None = None
) -> ToolResult:
    meta = ToolMeta(platform=Platform.SNOWFLAKE)
    meta.rows_returned = rows
    return ToolResult(result=result, meta=meta, error=error)


def test_each_call_is_recorded_and_a_key_is_read_back(tmp_path: Path) -> None:
    calls = [
        check.Call(
            "P7 lead_times",
            "sf_get_reference",
            Role.FIELD_SALES,
            {"set_name": "lead_times"},
        ),
        check.Call("P3 m", "sf_query_metric", Role.FIELD_SALES, {"metric": "m"}),
        check.Call("P4 a b", "sf_join_path", Role.FIELD_SALES, {"from": "a"}),
    ]
    seen: list[dict[str, Any]] = []

    def invoke(call: _Call) -> ToolResult:
        seen.append(call.input)
        if call.tool == "sf_get_reference":
            return _answer(1, result={"rows": [{"key_value": "K-1"}]})
        if call.tool == "sf_query_metric":
            return _answer(0, result={"rows": []})
        return _answer(0, error="002143: unknown function")

    out = tmp_path / "calls.jsonl"
    outcomes = check.run_calls(calls, invoke, out)

    assert seen[1] == {"set_name": "lead_times", "key": "K-1"}
    assert [o.status for o in outcomes] == ["rows", "rows", "no_rows", "error"]
    recorded = [json.loads(line) for line in out.read_text().splitlines()]
    assert [r["rows"] for r in recorded] == [1, 1, 0, 0]
    assert recorded[-1]["error"] == "002143: unknown function"
    assert check.exit_code(outcomes) == 1
    assert check.exit_code(outcomes[:2]) == 0


@pytest.mark.parametrize(
    ("tool", "full", "empty"),
    [
        ("sf_get_context", {"concepts": ["c"]}, {"concepts": []}),
        ("sf_describe_object", {"found": True}, {"found": False}),
        (
            "sf_query_metric",
            {"metric": "m", "rows": [{"m": 0.0}]},
            {"metric": "m", "rows": [{"m": None}]},
        ),
        ("sf_join_path", {"paths": ["p"]}, {"paths": []}),
        ("sf_check_policy", {"decision": "deny"}, {"decision": "unknown"}),
        ("sf_shortest_bom_path", {"rows": [{}]}, {"rows": []}),
    ],
)
def test_an_empty_answer_is_not_rows(
    tmp_path: Path, tool: str, full: dict[str, object], empty: dict[str, object]
) -> None:
    call = check.Call("c", tool, Role.FIELD_SALES, {"metric": "m"})
    answers = iter([_answer(1, result=full), _answer(1, result=empty)])

    outcomes = check.run_calls(
        [call, call], lambda _: next(answers), tmp_path / "calls.jsonl"
    )

    assert [o.status for o in outcomes] == ["rows", "no_rows"]


@pytest.mark.parametrize(
    ("role", "value", "status", "code"),
    [
        (Role.MARKET_ACCESS, None, "filtered", 0),
        (Role.SUPPLY_PLANNER, None, "filtered", 0),
        (Role.MARKET_ACCESS, 0.5, "leak", 1),
        (Role.COMP_ANALYST, None, "no_rows", 1),
        (Role.FIELD_SALES, 0.5, "rows", 0),
    ],
)
def test_goal_rows_are_expected_only_for_the_goal_roles(
    tmp_path: Path, role: Role, value: float | None, status: str, code: int
) -> None:
    call = check.Call("P3 ic", "sf_query_metric", role, {"metric": "ic_attainment"})
    result: dict[str, object] = {
        "metric": "ic_attainment",
        "rows": [{"ic_attainment": value}],
    }

    outcomes = check.run_calls(
        [call], lambda _: _answer(1, result=result), tmp_path / "calls.jsonl"
    )

    assert [o.status for o in outcomes] == [status]
    assert check.exit_code(outcomes) == code


def _paths(role: Role, count: int) -> list[object]:
    return [
        check.Call(f"P4 {n}", "sf_join_path", role, {"from": str(n)})
        for n in range(count)
    ]


def test_a_role_that_cannot_reach_snowflake_does_not_end_the_run(
    tmp_path: Path,
) -> None:
    calls = _paths(Role.FIELD_SALES, 2) + _paths(Role.COMP_ANALYST, 5)
    calls += _paths(Role.MARKET_ACCESS, 1)

    def invoke(call: _Call) -> ToolResult:
        if call.role is Role.COMP_ANALYST or call.id == "P4 1":
            raise RunError("connection lost")
        return _answer(1, result={"paths": ["p"]})

    out = tmp_path / "calls.jsonl"
    outcomes = check.run_calls(calls, invoke, out)

    assert [(o.call.role, o.status) for o in outcomes] == [
        ("FIELD_SALES", "rows"),
        ("FIELD_SALES", "error"),
        ("COMP_ANALYST", "error"),
        ("COMP_ANALYST", "error"),
        ("COMP_ANALYST", "error"),
        ("MARKET_ACCESS", "rows"),
    ]
    assert outcomes[1].error == "connection lost"
    assert len(out.read_text().splitlines()) == 6
    assert check.exit_code(outcomes) == 1


def test_an_unexpected_failure_is_recorded_then_raised(tmp_path: Path) -> None:
    def invoke(call: _Call) -> ToolResult:
        raise ValueError("bad body")

    out = tmp_path / "calls.jsonl"
    with pytest.raises(ValueError, match="bad body"):
        check.run_calls(_paths(Role.FIELD_SALES, 2), invoke, out)

    [recorded] = [json.loads(line) for line in out.read_text().splitlines()]
    assert recorded["call"]["id"] == "P4 0"
    assert recorded["error"] == "ValueError: bad body"


class _Shell:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.commands: list[list[str]] = []
        self.saw: set[str] = set()

    def __call__(
        self, args: Sequence[str], env: Mapping[str, str], *, capture: bool
    ) -> Completed:
        self.commands.append(list(args))
        self.saw |= env.keys()
        return Completed(0, self.answer)


@pytest.fixture(autouse=True)
def _long_after(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each check is made after Snowflake has posted the run's hours."""
    monkeypatch.setattr(check, "_now", lambda: datetime(2026, 12, 18, tzinfo=UTC))


def _credits(tmp_path: Path, shell: _Shell, *flags: str) -> int:
    def make_context(*, dry_run: bool, assume_yes: bool) -> Context:
        env = {"SNOWFLAKE_WAREHOUSE": "OTHER", "PATH": "/bin"}
        return Context(dry_run=dry_run, assume_yes=assume_yes, env=env, shell=shell)

    argv = ["credits", "--out", str(tmp_path), *flags]
    return int(check.main(argv, make_context=make_context))


def _window(folder: Path, started: datetime, finished: datetime | None = None) -> None:
    folder.mkdir(parents=True)
    window = check.Window(
        warehouse="PHARMA_BENCH_WH",
        started_at=started,
        finished_at=finished or started,
    )
    (folder / "window.json").write_text(window.model_dump_json())


def test_credits_reads_the_hours_of_the_newest_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _window(tmp_path / "20261216T150000Z", datetime(2026, 12, 16, 15, tzinfo=UTC))
    _window(tmp_path / "20261216T161000Z", datetime(2026, 12, 16, 16, 10, tzinfo=UTC))
    shell = _Shell(METERING.read_text())

    assert _credits(tmp_path, shell) == 0

    said = capsys.readouterr().out
    assert "0.2547" in said
    assert "Done. This is the final figure." in said
    [command] = shell.commands
    assert "2026-12-16T16:10:00+00:00" in command[-1]
    assert "PHARMA_BENCH_WH" in command[-1]
    assert "SNOWFLAKE_WAREHOUSE" not in shell.saw


def test_credits_says_when_nothing_is_posted_yet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _window(tmp_path / "20261216T161000Z", datetime(2026, 12, 16, 16, 10, tzinfo=UTC))

    assert _credits(tmp_path, _Shell("[]")) == 1
    assert "not posted" in capsys.readouterr().out


def test_credits_says_which_hours_have_no_figure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _window(
        tmp_path / "20261216T165500Z",
        datetime(2026, 12, 16, 16, 55, tzinfo=UTC),
        datetime(2026, 12, 16, 17, 5, tzinfo=UTC),
    )

    assert _credits(tmp_path, _Shell(METERING.read_text())) == 1
    said = capsys.readouterr().out
    assert "0.2547" in said
    assert "2026-12-16 17:00 UTC: not posted or no usage" in said


def test_a_credits_dry_run_runs_nothing(tmp_path: Path) -> None:
    _window(tmp_path / "20261216T161000Z", datetime(2026, 12, 16, 16, 10, tzinfo=UTC))
    shell = _Shell("[]")

    assert _credits(tmp_path, shell, "--dry-run") == 0
    assert shell.commands == []


def test_progress_is_numbered_and_goes_to_the_console_and_the_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def invoke(call: _Call) -> ToolResult:
        if call.id == "P4 1":
            return _answer(0, error="002003: no such\nobject")
        return _answer(1, result={"paths": ["p"]})

    log = tmp_path / "run.log"
    with check._logging_to(log):
        check.run_calls(_paths(Role.FIELD_SALES, 2), invoke, tmp_path / "calls.jsonl")

    for said in (capsys.readouterr().out, log.read_text()):
        assert "FIELD_SALES: 2 calls" in said
        assert "[1/2] rows" in said
        assert "[2/2] error" in said
        assert "002003: no such object" in said


def test_a_figure_read_too_soon_is_not_final(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        check, "_now", lambda: datetime(2026, 12, 16, 17, 12, tzinfo=UTC)
    )
    _window(tmp_path / "20261216T161000Z", datetime(2026, 12, 16, 16, 10, tzinfo=UTC))

    assert _credits(tmp_path, _Shell(METERING.read_text())) == 1
    said = capsys.readouterr().out
    assert "2026-12-16 16:00 UTC  0.2547 credits" in said
    assert "Done, but not final" in said
    assert "2026-12-16 23:00 UTC" in said


def _credits_log(folder: Path) -> str:
    return (folder / "credits.log").read_text()


def test_credits_logs_each_check_in_the_run_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "20261216T161000Z"
    _window(folder, datetime(2026, 12, 16, 16, 10, tzinfo=UTC))

    _credits(tmp_path, _Shell(METERING.read_text()))
    _credits(tmp_path, _Shell(METERING.read_text()))

    logged = _credits_log(folder)
    assert logged.count("Asking Snowflake") == 2
    assert logged.count("0.2547 credits for PHARMA_BENCH_WH") == 2
    assert "Asking Snowflake" in capsys.readouterr().out


def test_a_failed_credits_check_says_why_in_the_log(tmp_path: Path) -> None:
    folder = tmp_path / "20261216T161000Z"
    _window(folder, datetime(2026, 12, 16, 16, 10, tzinfo=UTC))

    assert _credits(tmp_path, _Shell("not json")) == 1
    assert "Stopped: InfraError: unexpected answer" in _credits_log(folder)


def _make_context(*, dry_run: bool, assume_yes: bool) -> Context:
    return Context(dry_run=dry_run, assume_yes=assume_yes, env={})


def _run(tmp_path: Path) -> int:
    argv = ["run", "--out", str(tmp_path)]
    return int(check.main(argv, make_context=_make_context))


def test_a_run_that_stops_early_says_why_in_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stop() -> object:
        raise check.InfraConfigError("not the seed 42 data set")

    monkeypatch.setattr(check, "_values", stop)

    assert _run(tmp_path) == 2
    [log] = tmp_path.glob("*/run.log")
    assert "Stopped: InfraConfigError: not the seed 42" in log.read_text()


class _Backend:
    platform = Platform.SNOWFLAKE

    def close(self) -> None:
        pass


def test_a_run_writes_its_calls_window_and_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nothing here signs in: the settings, the sessions and the tools are fakes.
    endpoint = SimpleNamespace(warehouse="PHARMA_BENCH_WH")
    fakes = {
        "_values": lambda: (_values(), AS_OF),
        "load_harness_config": lambda _: SimpleNamespace(
            snowflake_endpoint=lambda: endpoint
        ),
        "load_principals": lambda _: {r: Principal(r, "p") for r in Role},
        "require_environment": lambda *_: None,
        "snowflake_backend": lambda *_, **__: _Backend(),
        "configure_arm_s": lambda *_: None,
        "tool_handler": lambda _: lambda *_: _answer(0, error="002003: no"),
    }
    for name, fake in fakes.items():
        monkeypatch.setattr(check, name, fake)
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "PHARMA_BENCH")

    assert _run(tmp_path) == 1

    [folder] = tmp_path.iterdir()
    calls = (folder / "calls.jsonl").read_text().splitlines()
    assert len(calls) == len(_calls())
    assert "PHARMA_BENCH_WH" in (folder / "window.json").read_text()
    logged = (folder / "run.log").read_text()
    assert f"[{len(calls)}/{len(calls)}] error" in logged
    assert f"{len(calls)} error" in logged
    assert "Finished" in logged
