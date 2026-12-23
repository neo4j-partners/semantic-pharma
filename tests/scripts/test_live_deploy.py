"""Behavior of the deploy and its live key check, with fakes and no live call."""

import importlib.util
import json
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml

from pharma_infra.core.context import Context, InfraError
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_infra.fabric.workspace import DEFAULT_LAKEHOUSE
from pharma_load.engines import EngineError
from pharma_semantic.databricks.deploy import select_steps
from pharma_settings.resources import DEFAULT_NAMES

_LIVE = Path(__file__).resolve().parents[2] / "scripts" / "live"
_ENV = {
    "DATABRICKS_WAREHOUSE_ID": "wh-bench",
    "PHARMA_GENIE_SPACE_ID": "space-1",
    "PHARMA_DBX_DATA_CATALOG": "pharma_b2",
    "PHARMA_DBX_FOREIGN_CATALOG": "supply_b2",
}
KEY = 98765
FACT: dict[str, object] = {"name": "total", "type": "value", "tolerance": {"abs": 0.5}}
FACT |= {"weight": "main", "key_source": "sql", "prompt": "Quote the sum."}
FACT |= {"key": KEY, "sql": "sql/CQ01.ref.sql"}
SPEC = FACT | {"name": "rule", "key_source": "spec", "sql": "sql/CQ01.ref-2.sql"}
ROUTE: dict[str, object] = {"tables_of_record": {}, "decoy_tables": []}
ROUTE |= {"crossing_keys": []}
QUESTION: dict[str, object] = {"id": "CQ01", "set": "dev", "skill": "C1"}
QUESTION |= {"difficulty": "easy"}
QUESTION |= {"platforms": ["databricks", "fabric"], "hop_count": 0, "role": "r"}
QUESTION |= {"w_answerable": True, "w_answerable_note": "n", "tool_shaped": None}
QUESTION |= {"author": "Claude", "purpose": [], "question": "Which hidden sum?"}
QUESTION |= {"reading": "r", "route_key": ROUTE | {"hop_count": 0}}
QUESTION |= {"answer_schema": [FACT], "forbidden_tables": [], "key_status": "final"}
QUESTION |= {"current_output": {}, "duckdb_seconds": {}, "misreadings": []}
QUESTION |= {"trap_notes": []}
BOTH = "SELECT SUM(units) FROM pharma_demo.core.sales CROSS JOIN supply_demo.dbo.stock"
FABRIC = "SELECT SUM(units) FROM supply_demo.dbo.stock"


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.setattr(sys, "path", [str(_LIVE), *sys.path])
    spec = importlib.util.spec_from_file_location(
        "deploy_layers", _LIVE / "deploy_layers.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError("deploy_layers")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "OUT_DIR", tmp_path / "live-keycheck")
    monkeypatch.setattr(module, "SEALED", tmp_path / "sealed")
    return module


def _space(warehouse_id: str) -> SimpleNamespace:
    space = SimpleNamespace(warehouse_id=warehouse_id)
    return SimpleNamespace(genie=SimpleNamespace(get_space=lambda space_id: space))


DONE = ["guard", "settings", "sign in"]
PASS = [0, 0, 0, 0]
SELECTIONS = [
    ["--only", "build"],
    ["--only", "metadata"],
    ["--section", "domains"],
    ["--section", "genie"],
]


ONLY = ["--key-check-only"]
BENCH = ("wh-bench", "wh-bench")
# A deploy checks the data version after the guard. The key check writes nothing,
# so --key-check-only skips that check.
CHECKED = ["guard", "data", "settings", "sign in"]


def _check(calls: list[str], step: str, refused: str) -> Callable[[], None]:
    """A guard check that records ``step`` and refuses when ``refused`` names it."""

    def run() -> None:
        calls.append(step)
        if refused == step:
            sys.exit("live script refused")

    return run


@pytest.mark.parametrize(
    ("main_argv", "refused", "warehouses", "deploy_codes", "steps"),
    [
        ([], "guard", BENCH, PASS, ["guard"]),
        ([], "data", BENCH, PASS, ["guard", "data"]),
        ([], "", (SHARED_WAREHOUSE_ID, "wh-bench"), PASS, CHECKED[:3]),
        ([], "", ("wh-bench", SHARED_WAREHOUSE_ID), PASS, CHECKED),
        ([], "", BENCH, [2], [*CHECKED, "deploy"]),
        ([], "", BENCH, [0, 0, 2], [*CHECKED, *["deploy"] * 3]),
        ([], "", BENCH, PASS, [*CHECKED, *["deploy"] * 4, "key check"]),
        (ONLY, "guard", BENCH, PASS, ["guard"]),
        (ONLY, "data", BENCH, PASS, [*DONE, "key check"]),
        (ONLY, "", (SHARED_WAREHOUSE_ID, "wh-bench"), PASS, ["guard", "settings"]),
        (ONLY, "", ("wh-bench", SHARED_WAREHOUSE_ID), PASS, DONE),
        (ONLY, "", BENCH, PASS, [*DONE, "key check"]),
        (["--deploy-only"], "", BENCH, PASS, []),
    ],
)
def test_guard_refusals_and_a_failed_deploy_stop_before_the_key_check(  # noqa: PLR0913, PLR0917
    monkeypatch: pytest.MonkeyPatch,
    script: ModuleType,
    main_argv: list[str],
    refused: str,
    warehouses: tuple[str, str],
    deploy_codes: list[int],
    steps: list[str],
) -> None:
    """``main_argv`` is the argv main gets. ``refused`` names the guard check that
    refuses, if any. ``warehouses`` is the configured warehouse and the Genie
    space's warehouse. ``deploy_codes`` holds each deploy call's exit code, in
    order."""
    calls: list[str] = []
    argv: list[list[str]] = []

    def sign_in(env: object) -> SimpleNamespace:
        calls.append("sign in")
        return _space(warehouses[1])

    def create(**kw: object) -> Context:
        calls.append("settings")
        env = _ENV | {"DATABRICKS_WAREHOUSE_ID": warehouses[0]}
        return Context(env=env, make_workspace=sign_in)

    def deploy(args: list[str]) -> int:
        calls.append("deploy")
        argv.append(args)
        return deploy_codes[len(argv) - 1]

    def key_check(ctx: Context) -> int:
        calls.append("key check")
        return 0

    monkeypatch.setattr(script.guard, "require_ready", _check(calls, "guard", refused))
    monkeypatch.setattr(script.guard, "require_data", _check(calls, "data", refused))
    monkeypatch.setattr(script.Context, "create", create)
    monkeypatch.setattr(script, "check_deploy_owners", lambda ctx, calls: None)
    monkeypatch.setattr(script.cli, "main", deploy)
    monkeypatch.setattr(script, "key_check", key_check)
    with pytest.raises(SystemExit) as stop:
        script.main(main_argv)
    assert calls == steps
    assert (stop.value.code == 0) is ("key check" in steps)
    if not steps:
        assert stop.value.code == 2, "argparse exits 2 on a usage error"
    if argv and deploy_codes[-1]:
        assert stop.value.code == f"deploy failed with exit code {deploy_codes[-1]}"
    assert [args[-2:] for args in argv] == SELECTIONS[: len(argv)]
    for args in argv:
        root = script.guard.ROOT
        assert args[0] == "deploy"
        options = dict(zip(args[1:-2:2], args[2:-2:2], strict=True))
        assert options["--manifest"] == str(root / "data" / "manifest.json")
        assert options["--data"] == str(root / "data")
        assert sorted(options) == [
            "--data",
            "--dev-questions",
            "--knowledge",
            "--manifest",
        ]
        assert all(Path(p).is_relative_to(root) for p in options.values())
        assert all(Path(p).is_absolute() for p in options.values())


def _seal(script: ModuleType, half: str, question: dict[str, object], ref: str) -> None:
    """Write one sealed question and its reference query under the SEALED half."""
    folder = script.SEALED / half
    (folder / "questions").mkdir(parents=True)
    (folder / "questions" / "CQ01.yaml").write_text(yaml.safe_dump(question))
    (folder / "sql").mkdir()
    (folder / "sql" / "CQ01.ref.sql").write_text(ref)


def test_key_check_sets_the_default_lakehouse_when_unset(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType
) -> None:
    seen: list[str] = []

    @contextmanager
    def connect(env: dict[str, str]) -> Iterator[object]:
        seen.append(env["FABRIC_LAKEHOUSE_NAME"])
        yield object()

    _seal(script, "question-author/author", QUESTION, BOTH)
    monkeypatch.setattr(script, "databricks_sql", connect)
    monkeypatch.setattr(script, "fabric_sql", connect)
    monkeypatch.setattr(script, "run_fact", lambda *args: True)
    assert script.key_check(Context(env=dict(_ENV))) == 0
    assert seen == [DEFAULT_LAKEHOUSE, DEFAULT_LAKEHOUSE]


def test_no_deploy_call_runs_the_knowledge_pages(script: ModuleType) -> None:
    """Each call's filters, applied to a plan with one step per section."""
    sections = [("build", "schemas"), ("metadata", "tag_policies")]
    sections += [("knowledge", s) for s in ("domains", "pages", "genie")]
    plan = {"steps": [{"phase": p, "section": s} for p, s in sections]}
    ran = []
    for args in script.deploy_argv():
        assert "pages" not in args
        parsed = script.cli._parser().parse_args(args)
        selected = select_steps(plan, only=parsed.only, section=parsed.section)
        ran += [step["section"] for _, step in selected]
    assert ran == ["schemas", "tag_policies", "domains", "genie"]


class FakeEngine:
    """Returns rows, raises an error, or takes 31 s on a shared fake clock."""

    def __init__(self, clock: list[float], rows: object) -> None:
        self.clock, self.rows, self.seen = clock, rows, list[str]()

    def query(self, sql: str) -> object:
        self.seen.append(sql)
        self.clock[0] += 31 if self.rows == "slow" else 1
        if isinstance(self.rows, Exception):
            raise self.rows
        return [(KEY,)] if self.rows == "slow" else self.rows


A = "question-author/author"
G = "codex/gpt-fallback"
DBX = "SELECT SUM(units) FROM pharma_b2.core.sales CROSS JOIN supply_b2.dbo.stock"
ONE: tuple[list[str], list[str]] = ([DBX], [])
WRITE = {"ref": "DELETE FROM pharma_demo.core.sales WHERE units > 0"}
INTO = {"ref": "SELECT SUM(units) INTO t FROM pharma_demo.core.sales"}
TRUE = FACT | {"type": "boolean", "tolerance": "exact", "key": True}
FABRIC_BOOL = {"platforms": ["fabric"], "answer_schema": [TRUE]}


@pytest.mark.parametrize(
    ("half", "changes", "rows", "line", "sql"),
    [
        (A, {}, [(KEY + 0.4,)], "CQ01 pass, skipped 0", ONE),
        (A, {}, [(KEY + 0.6,)], "CQ01 fail, skipped 0", ONE),
        (A, {}, [(KEY, 1)], "CQ01 fail, skipped 0", ONE),
        (A, {}, EngineError("no table"), "CQ01 fail, skipped 0", ONE),
        (A, {}, "slow", "CQ01 slow, skipped 0", ONE),
        (A, {"answer_schema": [FACT, SPEC]}, [(KEY,)], "CQ01 pass, skipped 1", ONE),
        (A, WRITE, [(KEY,)], "CQ01 fail, skipped 0", ([], [])),
        (A, INTO, [(KEY,)], "CQ01 fail, skipped 0", ([], [])),
        (
            G,
            {"platforms": ["fabric"]},
            [(KEY,)],
            "CQ01 pass, skipped 0",
            (
                ["SELECT SUM(units) FROM supply_b2.dbo.stock"],
                ["SELECT SUM(units) FROM dbo.stock"],
            ),
        ),
        (
            G,
            FABRIC_BOOL,
            {"databricks": [(True,)], "fabric": [(1,)]},
            "CQ01 pass, skipped 0",
            (
                ["SELECT SUM(units) FROM supply_b2.dbo.stock"],
                ["SELECT SUM(units) FROM dbo.stock"],
            ),
        ),
    ],
)
def test_key_check_prints_one_status_per_question_and_no_content(  # noqa: PLR0913, PLR0917
    monkeypatch: pytest.MonkeyPatch,
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    half: str,
    changes: dict[str, object],
    rows: object,
    line: str,
    sql: tuple[list[str], list[str]],
) -> None:
    question = QUESTION | {k: v for k, v in changes.items() if k != "ref"}
    _seal(
        script, half, question, str(changes.get("ref", FABRIC if half == G else BOTH))
    )
    clock = [0.0]
    engines = {
        p: FakeEngine(clock, rows[p] if isinstance(rows, dict) else rows)
        for p in ("databricks", "fabric")
    }

    def opener(name: str) -> object:
        @contextmanager
        def connect(env: object) -> Iterator[FakeEngine]:
            assert env == _ENV | {"FABRIC_LAKEHOUSE_NAME": DEFAULT_LAKEHOUSE}
            yield engines[name]

        return connect

    monkeypatch.setattr(script, "monotonic", lambda: clock[0])
    monkeypatch.setattr(script, "databricks_sql", opener("databricks"))
    monkeypatch.setattr(script, "fabric_sql", opener("fabric"))
    code = script.key_check(Context(env=dict(_ENV)))
    out = capsys.readouterr().out.splitlines()
    assert out[:-1] == [line]
    assert code == (1 if " fail" in line else 0)
    assert (engines["databricks"].seen, engines["fabric"].seen) == sql
    results = Path(out[-1])
    assert results.parent == script.OUT_DIR
    platforms = {q["id"]: sorted(q["seconds"]) for q in json.loads(results.read_text())}
    ran = [p for p, seen in zip(("databricks", "fabric"), sql, strict=True) if seen]
    assert platforms == {"CQ01": ran}
    (log,) = script.OUT_DIR.glob("*.log")
    text = "\n".join([*out, log.read_text(), results.read_text()])
    for secret in (
        str(KEY),
        "SELECT",
        "DELETE",
        "units",
        "hidden",
        "Quote",
        "no table",
    ):
        assert secret not in text


def _no_connection(monkeypatch: pytest.MonkeyPatch, script: ModuleType) -> list[str]:
    """Engines that record a connection, so a test can see when none was made."""
    opened: list[str] = []

    @contextmanager
    def connect(env: object) -> Iterator[FakeEngine]:
        opened.append("connect")
        yield FakeEngine([0.0], [(KEY,)])

    monkeypatch.setattr(script, "databricks_sql", connect)
    monkeypatch.setattr(script, "fabric_sql", connect)
    return opened


def test_key_check_fails_when_the_sealed_folder_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
) -> None:
    opened = _no_connection(monkeypatch, script)
    assert not script.SEALED.exists()
    assert script.key_check(Context(env=dict(_ENV))) == 1
    assert "no sealed question folder" in capsys.readouterr().out
    assert opened == []


@pytest.mark.parametrize("changes", [None, {"dropped": True}])
def test_key_check_fails_when_it_checks_no_question(
    monkeypatch: pytest.MonkeyPatch,
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    changes: dict[str, object] | None,
) -> None:
    """An empty folder, or one whose questions are all dropped, checks nothing."""
    _no_connection(monkeypatch, script)
    if changes is None:
        (script.SEALED / "question-author" / "author" / "questions").mkdir(parents=True)
    else:
        _seal(script, "question-author/author", QUESTION | changes, BOTH)
    assert script.key_check(Context(env=dict(_ENV))) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "no question was checked"
    (log,) = script.OUT_DIR.glob("*.log")
    assert "no question was checked" in log.read_text()


BENCH_ENV = _ENV | {"PHARMA_DBX_SEMANTIC_CATALOG": "pharma_semantic_b2"}
# The live env file names no catalog, so the bench catalogs are the defaults.
LIVE_ENV = {k: v for k, v in _ENV.items() if "CATALOG" not in k}
READY = ["guard", "data"]
LINES = ["checks passed", "owners: ok", "deploy build: ok"]
DEPLOYED = [*READY, "settings", *["deploy"] * 3]
DONE = [*LINES, "deploy metadata: ok", "deploy domains: ok"]


class DbxOnly:
    """Fakes for one case. The deploy and grants log SQL and ids like the real calls."""

    def __init__(self, case: str) -> None:
        self.case = case
        self.calls: list[str] = []
        self.argv: list[list[str]] = []
        env = LIVE_ENV if case == "default catalogs" else BENCH_ENV
        shared = {"DATABRICKS_WAREHOUSE_ID": SHARED_WAREHOUSE_ID}
        self.env = env | (shared if case == "shared warehouse" else {})

    def data(self) -> None:
        self.calls.append("data")
        if self.case == "data differs":
            sys.exit("live script refused: data/x.parquet does not match")

    def sign_in(self, env: object) -> SimpleNamespace:
        self.calls.append("sign in")
        return _space("wh-bench")

    def create(self, **kw: object) -> Context:
        self.calls.append("settings")
        return Context(env=dict(self.env), make_workspace=self.sign_in)

    def deploy(self, args: list[str]) -> int:
        self.calls.append("deploy")
        self.argv.append(args)
        sys.stdout.write("deploy host=adb-1 space-1\n")
        sys.stderr.write("step 1 [schemas] CREATE SCHEMA x\n")
        return 2 if self.case == "deploy fails" and len(self.argv) == 2 else 0

    def grant(self, ctx: Context, *, semantic_only: bool) -> int:
        self.calls.append("grants" if semantic_only else "all grants")
        assert self.case != "default catalogs" or ctx.resources == DEFAULT_NAMES
        sys.stderr.write("+ SQL on warehouse wh-bench: GRANT SELECT\n")
        if self.case == "grants fail":
            raise InfraError("GRANT SELECT failed")
        return 0


EXPECTED = {  # Each case's calls and printed lines.
    "pass": ([*DEPLOYED, "grants"], [*DONE, "grants: ok"]),
    "flag clash": ([], []),
    "data differs": (READY, []),
    "no env file": (READY, []),
    "other env file": (READY, []),
    "default catalogs": ([*DEPLOYED, "grants"], [*DONE, "grants: ok"]),
    "shared warehouse": ([*READY, "settings"], []),
    "deploy fails": (DEPLOYED[:-1], [*LINES, "deploy metadata: exit 2"]),
    "grants fail": ([*DEPLOYED, "grants"], [*DONE, "grants: failed"]),
}


@pytest.mark.parametrize("case", EXPECTED)
def test_databricks_only_deploys_three_sections_then_grants(
    monkeypatch: pytest.MonkeyPatch,
    script: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: str,
) -> None:
    """r4-dbx-only rules 1, 2, 4, 7 and 9: the flag clash exits 2, a refusal comes
    before any call, then build, metadata and domains with the no-argument paths
    and the grants. No Genie or key check, one line per step, no tracked file.
    The default catalog names deploy, as the live env file names no catalog."""
    steps, lines = EXPECTED[case]
    monkeypatch.setattr(script.guard, "LIVE_ENV_FILE", tmp_path / "live.env")
    monkeypatch.delenv("PHARMA_ENV_FILE", raising=False)
    if case != "no env file":
        named = tmp_path / ("other.env" if "other" in case else "live.env")
        monkeypatch.setenv("PHARMA_ENV_FILE", str(named))
    fake = DbxOnly(case)
    calls = fake.calls
    monkeypatch.setattr(script.guard, "require_ready", lambda: calls.append("guard"))
    monkeypatch.setattr(script.guard, "require_data", fake.data)
    monkeypatch.setattr(script.Context, "create", fake.create)
    monkeypatch.setattr(script, "check_deploy_owners", lambda ctx, calls: None)
    monkeypatch.setattr(script.cli, "main", fake.deploy)
    monkeypatch.setattr(script.grants, "run", fake.grant)
    monkeypatch.setattr(script, "key_check", lambda ctx: calls.append("key check"))
    before = script.guard.git("status", "--porcelain")
    clash = ["--key-check-only"] if case == "flag clash" else []
    passes = case in ("pass", "default catalogs")
    with nullcontext() if passes else pytest.raises(SystemExit) as stop:
        script.main(["--databricks-only", *clash])
    out = capsys.readouterr()
    if stop:
        assert stop.value.code not in (0, None)
        assert (stop.value.code == 2) == bool(clash)
    assert calls == steps
    assert fake.argv == script.deploy_argv()[: len(fake.argv)]
    assert [args[-2:] for args in fake.argv] == SELECTIONS[: len(fake.argv)]
    assert out.out.splitlines() == lines
    for secret in ("CREATE", "GRANT", "space-1", "host="):
        assert secret not in out.out + out.err + str(stop and stop.value.code)
    assert script.guard.git("status", "--porcelain") == before
