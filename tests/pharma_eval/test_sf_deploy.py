"""pharma-sf deploy: run the compiled Snowflake layer [snowflake.md step 7.2].

The plan is the committed compiled one, copied to a temporary directory. The
backend is a fake, so nothing here connects to Snowflake.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from pharma_eval.agent import sf_plan
from pharma_eval.agent.config import load_principals
from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.agent.infra import InfraError
from pharma_eval.agent.principals import load_deployer_principal
from pharma_eval.agent.sf_plan import PLAN_FILE, DeployPlan, Snapshot, load_plan
from pharma_eval.agent.sql_backends import QueryResult, SqlExecutionError
from pharma_eval.sf import cli
from pharma_eval.sf.compile import COMPILED_DIR
from pharma_eval.warehouse_names import COMMITTED_DATABASE
from pharma_semantic.databricks.snapshot import sha256
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings import REPO_DIR

CONFIG = REPO_DIR / "eval" / "config"
DB = COMMITTED_DATABASE
DEPLOYER_KEYS = ("PHARMA_SF_DEPLOYER_USER", "PHARMA_SF_DEPLOYER_PRIVATE_KEY_PATH")
DEPLOYER = "pharma-sf-deployer"
ENV = {
    "SNOWFLAKE_ACCOUNT": "acct",
    "SNOWFLAKE_WAREHOUSE": "PHARMA_BENCH_WH",
    "SNOWFLAKE_DATABASE": DB,
    DEPLOYER_KEYS[0]: "deployer",
    DEPLOYER_KEYS[1]: "/keys/deployer.p8",
}
PATHPT = f'ALTER TABLE "{DB}"."RAW_3P"."PATHPT_LVL" MODIFY COLUMN "PAT_KEY"'
IC_GOAL = f'ALTER TABLE "{DB}"."CORE"."IC_GOAL"'
GOVERNANCE_SCHEMA = f'"{DB}"."GOVERNANCE"'
ATTACHES = [
    f"{PATHPT} UNSET MASKING POLICY",
    f'{PATHPT} SET MASKING POLICY {GOVERNANCE_SCHEMA}."GOV_MASK_POL_PHI_02"',
    f"{IC_GOAL} DROP ALL ROW ACCESS POLICIES",
    f'{IC_GOAL} ADD ROW ACCESS POLICY {GOVERNANCE_SCHEMA}."GOV_FILTER_POL_IC_03" '
    'ON ("REP_ID")',
]


@pytest.fixture
def plan_dir(tmp_path: Path) -> Path:
    shutil.copy(COMPILED_DIR / PLAN_FILE, tmp_path / PLAN_FILE)
    return tmp_path


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeSqlBackend:
    fake = FakeSqlBackend(Platform.SNOWFLAKE)
    monkeypatch.setattr(cli, "snowflake_backend", lambda endpoint: fake)
    return fake


def _run(plan_dir: Path) -> int:
    argv = ["--config-dir", str(CONFIG), "deploy", "--plan-dir", str(plan_dir)]
    return cli.main(argv)


def _sent(backend: FakeSqlBackend) -> list[str]:
    return [sql for _, sql in backend.calls]


def test_each_phase_runs_in_order_with_the_attaches_before_the_grants(
    plan_dir: Path, backend: FakeSqlBackend
) -> None:
    assert _run(plan_dir) == 0
    plan = load_plan(plan_dir / PLAN_FILE)
    build, metadata, grants = (
        [s.sql for s in plan.statements if s.phase == phase]
        for phase in ("build", "metadata", "governance")
    )
    assert build and metadata and grants
    assert _sent(backend) == [*build, *metadata, *ATTACHES, *grants]
    assert {name for name, _ in backend.calls} == {DEPLOYER}


def test_a_second_run_sends_the_same_statements_and_writes_the_same_bytes(
    plan_dir: Path, backend: FakeSqlBackend
) -> None:
    snapshot = plan_dir / "snapshot.json"
    assert _run(plan_dir) == 0
    first, sent = snapshot.read_bytes(), _sent(backend)
    assert _run(plan_dir) == 0
    assert snapshot.read_bytes() == first
    assert _sent(backend) == sent + sent


def test_the_snapshot_holds_a_hash_per_part_and_one_over_them(
    plan_dir: Path, backend: FakeSqlBackend
) -> None:
    assert _run(plan_dir) == 0
    found = json.loads((plan_dir / "snapshot.json").read_text("utf-8"))
    assert set(found) == {"parts", "layer_snapshot"}
    assert set(found["parts"]) == {
        "schema",
        "reference_tables",
        "views",
        "functions",
        "comments",
        "tags",
        "grants",
        "policies",
    }
    assert found["layer_snapshot"] == f"sha256:{sha256(found['parts'])}"


# What a re-run of each statement does: it replaces, keeps what exists, or writes
# the same value again.
RERUN_SAFE = re.compile(
    r"CREATE OR REPLACE (TABLE|VIEW|SEMANTIC VIEW|FUNCTION) "
    r"|CREATE (SCHEMA|TAG) IF NOT EXISTS "
    r"|COMMENT ON (TABLE|COLUMN) "
    r"|GRANT "
    r"|REVOKE "
    r"|ALTER TABLE \S+( ALTER COLUMN \S+)? SET TAG "
)


def test_every_statement_sent_is_safe_to_run_again(
    plan_dir: Path, backend: FakeSqlBackend
) -> None:
    assert _run(plan_dir) == 0
    sent = _sent(backend)
    empty: set[str] = set()  # tables replaced and not yet filled
    for sql in sent:
        if sql.startswith("INSERT INTO "):
            table = sql.split()[2]
            assert table in empty, table
            empty.remove(table)
        elif sql not in ATTACHES:
            assert RERUN_SAFE.match(sql), sql[:80]
            if found := re.match(r"CREATE OR REPLACE TABLE (\S+)", sql):
                empty.add(found[1])
    # Each attach that would fail a second time follows its detach.
    for detach, attach in (ATTACHES[:2], ATTACHES[2:]):
        assert sent.index(detach) < sent.index(attach)


def _fail_on(backend: FakeSqlBackend, text: str, error: Exception) -> None:
    def respond(sql: str) -> QueryResult:
        if text in sql:
            raise error
        return QueryResult(columns=["status"], rows=[["ok"]])

    backend.responder = respond


@pytest.mark.parametrize(
    ("fails", "named"),
    [
        (f"VIEW {DB}.PHARMA_SEMANTIC.PAID_RATE_ROWS ", r"build \S*PAID_RATE_ROWS"),
        (f"COMMENT ON TABLE {DB}.CORE.ACCOUNT ", r"metadata \S*CORE\.ACCOUNT"),
        (f"{IC_GOAL} ADD", r"governance \S*CORE\.IC_GOAL"),
    ],
)
def test_a_failed_statement_stops_the_deploy_and_leaves_no_hash(
    plan_dir: Path,
    backend: FakeSqlBackend,
    capsys: pytest.CaptureFixture[str],
    fails: str,
    named: str,
) -> None:
    (plan_dir / "snapshot.json").write_text("an older deploy", encoding="utf-8")
    _fail_on(backend, fails, SqlExecutionError("no privilege"))
    assert _run(plan_dir) == 1
    assert fails in _sent(backend)[-1]
    message = capsys.readouterr().err
    assert re.search(rf"{named}\S* failed: no privilege", message)
    assert not (plan_dir / "snapshot.json").exists()


def test_an_infra_failure_leaves_no_hash(
    plan_dir: Path, backend: FakeSqlBackend
) -> None:
    (plan_dir / "snapshot.json").write_text("an older deploy", encoding="utf-8")
    _fail_on(backend, "COMMENT ON ", InfraError("connection lost"))
    assert _run(plan_dir) == 3
    assert not (plan_dir / "snapshot.json").exists()


@pytest.fixture
def connections(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Every backend the command builds. A refused deploy builds none."""
    built: list[object] = []
    monkeypatch.setattr(cli, "snowflake_backend", built.append)
    return built


def _remove_plan(plan_dir: Path) -> None:
    (plan_dir / PLAN_FILE).unlink()


def _cut_plan(plan_dir: Path) -> None:
    (plan_dir / PLAN_FILE).write_text('{"database": "X"', encoding="utf-8")


def _edit_plan(plan_dir: Path, change: Callable[[DeployPlan], DeployPlan]) -> None:
    plan = change(load_plan(plan_dir / PLAN_FILE))
    (plan_dir / PLAN_FILE).write_text(plan.model_dump_json(), encoding="utf-8")


def _unknown_statement(plan: DeployPlan) -> DeployPlan:
    first = plan.statements[0].model_copy(update={"sql": "DROP TABLE CORE.ACCOUNT"})
    return plan.model_copy(update={"statements": (first, *plan.statements[1:])})


def _no_grants(plan: DeployPlan) -> DeployPlan:
    grants = ("GRANT ", "REVOKE ")
    kept = tuple(s for s in plan.statements if not s.sql.startswith(grants))
    return plan.model_copy(update={"statements": kept})


@pytest.mark.parametrize(
    ("break_plan", "message"),
    [
        (_remove_plan, "cannot read the plan"),
        (_cut_plan, "cannot read the plan"),
        (lambda d: _edit_plan(d, _unknown_statement), "unknown kind"),
        (lambda d: _edit_plan(d, _no_grants), "no statements for .*grants"),
    ],
    ids=["missing", "malformed", "unknown statement", "no grants"],
)
def test_a_bad_plan_exits_2_before_any_connection(
    plan_dir: Path,
    connections: list[object],
    capsys: pytest.CaptureFixture[str],
    break_plan: Callable[[Path], None],
    message: str,
) -> None:
    break_plan(plan_dir)
    assert _run(plan_dir) == 2
    assert re.search(message, capsys.readouterr().err)
    assert connections == []


def test_a_plan_for_another_database_exits_2_before_any_connection(
    plan_dir: Path,
    connections: list[object],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (plan_dir / "snapshot.json").write_text("kept", encoding="utf-8")
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "OTHER_DB")
    assert _run(plan_dir) == 2
    assert "OTHER_DB" in capsys.readouterr().err
    assert connections == []
    assert (plan_dir / "snapshot.json").read_text("utf-8") == "kept"


@pytest.mark.parametrize("unset", [*DEPLOYER_KEYS, "SNOWFLAKE_DATABASE"])
def test_an_unset_name_exits_2_before_any_connection(
    plan_dir: Path,
    connections: list[object],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    unset: str,
) -> None:
    monkeypatch.delenv(unset)
    assert _run(plan_dir) == 2
    assert unset in capsys.readouterr().err
    assert connections == []


def test_the_plan_dir_has_no_default() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["deploy"])
    assert exc.value.code == 2


def _plan() -> DeployPlan:
    return load_plan(COMPILED_DIR / PLAN_FILE)


def _changed(prefix: str) -> DeployPlan:
    """The plan with its first statement of this kind altered."""
    plan = _plan()
    at = next(i for i, s in enumerate(plan.statements) if s.sql.startswith(prefix))
    statements = list(plan.statements)
    statements[at] = statements[at].model_copy(
        update={"sql": statements[at].sql + " /* changed */"}
    )
    return plan.model_copy(update={"statements": tuple(statements)})


def _differs(before: Snapshot, after: Snapshot) -> set[str]:
    assert before.layer_snapshot != after.layer_snapshot
    return {p for p in before.parts if before.parts[p] != after.parts[p]}


@pytest.mark.parametrize(
    ("prefix", "part"),
    [
        ("CREATE SCHEMA ", "schema"),
        ("CREATE OR REPLACE TABLE ", "reference_tables"),
        ("INSERT INTO ", "reference_tables"),
        ("CREATE OR REPLACE VIEW ", "views"),
        ("CREATE OR REPLACE SEMANTIC VIEW ", "views"),
        ("CREATE OR REPLACE FUNCTION ", "functions"),
        ("COMMENT ON ", "comments"),
        ("CREATE TAG ", "tags"),
        ("ALTER TABLE ", "tags"),
        ("GRANT ", "grants"),
        ("REVOKE ", "grants"),
    ],
)
def test_the_snapshot_changes_with_each_statement(prefix: str, part: str) -> None:
    before = sf_plan.layer_snapshot(_plan())
    assert _differs(before, sf_plan.layer_snapshot(_changed(prefix))) == {part}


def test_the_snapshot_changes_with_a_policy_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = sf_plan.layer_snapshot(_plan())
    edited = tmp_path / "governance.sql"
    text = sf_plan.GOVERNANCE_SCRIPT.read_text("utf-8")
    edited.write_text(text.replace("***MASKED***", "***HIDDEN***"), encoding="utf-8")
    monkeypatch.setattr(sf_plan, "GOVERNANCE_SCRIPT", edited)
    assert _differs(before, sf_plan.layer_snapshot(_plan())) == {"policies"}


def test_the_snapshot_changes_with_an_attach_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = sf_plan.layer_snapshot(_plan())
    real = sf_plan.attach_statements
    monkeypatch.setattr(sf_plan, "attach_statements", lambda db: real(db)[:-1])
    assert _differs(before, sf_plan.layer_snapshot(_plan())) == {"policies"}


def test_the_attach_statements_are_those_of_the_governance_script() -> None:
    text = "\n".join(
        line.split("--", 1)[0]
        for line in sf_plan.GOVERNANCE_SCRIPT.read_text("utf-8").splitlines()
    )
    in_script = [
        " ".join(s.split())
        for s in text.split(";")
        if s.split()[:2] == ["ALTER", "TABLE"]
    ]
    built = sf_plan.attach_statements(DB)
    assert [s.sql for s in built] == in_script == ATTACHES
    assert {s.phase for s in built} == {"governance"}


def test_the_attach_statements_name_the_plans_database() -> None:
    assert all('"OTHER_DB".' in s.sql for s in sf_plan.attach_statements("OTHER_DB"))
    assert all(DB not in s.sql for s in sf_plan.attach_statements("OTHER_DB"))


def test_no_benchmark_role_signs_in_as_the_deployer() -> None:
    deployer = load_deployer_principal(CONFIG / "principals.yaml")
    assert deployer.snowflake is not None
    for principal in load_principals(CONFIG / "principals.yaml").values():
        assert principal.name != deployer.name
        assert principal.snowflake is not None
        assert not set(principal.snowflake.keys) & set(DEPLOYER_KEYS)
        assert principal.snowflake.role != deployer.snowflake.role


def test_only_pharma_sf_can_get_the_deployer() -> None:
    """An owner can change data and unset the policies, so no arm or run path
    may load the deployer."""
    referring = {
        path.relative_to(REPO_DIR).as_posix()
        for root in ("src", "scripts", "infra")
        for path in (REPO_DIR / root).rglob("*.py")
        if re.search(
            r"load_deployer_principal|PHARMA_SF_DEPLOYER|[\"']deployer[\"']",
            path.read_text(encoding="utf-8"),
        )
    }
    loader = "src/pharma_eval/agent/principals.py"
    assert loader in referring
    # Arm code may live under pharma_eval/sf too, so name the one caller.
    assert referring - {loader} == {"src/pharma_eval/sf/cli.py"}
