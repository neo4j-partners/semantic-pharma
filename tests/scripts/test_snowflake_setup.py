"""Behavior of scripts/snowflake_setup.py with a fake shell. Nothing is run.

The JSON answers are recorded from snow 3.36.0 against the live account.

Acceptance rules:
- A dry run runs nothing and writes nothing.
- No SQL file that names another user's database is run.
- A PHARMA_BENCH that the script did not make is never changed.
- Every data file is there before anything changes.
- The confirmation names every account-wide object the scripts make.
- Nothing changes until the operator confirms.
- A key file is never overwritten, and a set .env value is never changed.
- prepare stops before the deploy. deploy needs the compiled plan.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pharma_infra.core.context import Completed, Context, InfraConfigError, InfraError
from pharma_load.content_hash import table_content_hash
from pharma_settings import ENV_FILE_VAR, read_env_file

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "snowflake_setup.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("snowflake_setup", _SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


setup = _load_script()

PUBLIC_BODY = base64.b64encode(b"a public key").decode()
PUBLIC_PEM = f"-----BEGIN PUBLIC KEY-----\n{PUBLIC_BODY}\n-----END PUBLIC KEY-----\n"


OTHER_DB = "NEO4J_FIELD_SEMANTIC_PHARMA"
TABLES = (
    ("databricks", "pharma_demo.core", "product", "databricks/core"),
    ("databricks", "pharma_demo.ref", "chnl", "databricks/ref"),
    ("fabric", "supply_demo.dbo", "MATERIAL", "fabric/dbo"),
)


def _database(comment: str | None, name: str = "PHARMA_BENCH") -> dict[str, str | None]:
    return {"name": name, "owner": "ACCOUNTADMIN", "comment": comment}


def _write_data(root: Path) -> None:
    tables = []
    for platform, namespace, name, folder in TABLES:
        (root / folder).mkdir(parents=True, exist_ok=True)
        data = pa.table({"id": ["a"]})
        pq.write_table(data, root / folder / f"{name}.parquet")
        tables.append(
            {
                "platform": platform,
                "namespace": namespace,
                "name": name,
                "path": f"{folder}/{name}.parquet",
                "row_count": 1,
                "content_hash": table_content_hash([("id", "STRING")], data),
                "columns": [{"name": "id", "type": "STRING"}],
            }
        )
    manifest = {
        "seed": 42,
        "as_of": "2026-09-30",
        "manifest_hash": "0" * 64,
        "tables": tables,
    }
    (root / "manifest.json").write_text(json.dumps(manifest))


@dataclass
class FakeShell:
    views: list[dict[str, str]] = field(default_factory=list)
    databases: list[dict[str, str | None]] = field(default_factory=list)
    role: str = "ACCOUNTADMIN"
    failing: str = ""  # a command whose text holds this exits 1
    commands: list[list[str]] = field(default_factory=list)
    snow_saw: set[str] = field(default_factory=set)

    def __call__(
        self, args: Sequence[str], env: Mapping[str, str], *, capture: bool
    ) -> Completed:
        command = list(args)
        self.commands.append(command)
        if "pharma_eval.sf.cli catalog" in " ".join(command):
            Path(command[-1]).write_text("{}")
        if command[0] == "snow":
            self.snow_saw |= env.keys()
        if self.failing and self.failing in " ".join(command):
            return Completed(1, stdout="the error text")
        if command[:2] == ["openssl", "genpkey"]:
            Path(command[-1]).write_text("private key")
        if not capture:
            return Completed(0)
        if command[0] == "openssl":
            return Completed(0, PUBLIC_PEM)
        if command[:3] == ["snow", "connection", "test"]:
            answer = {"Status": "OK", "Account": "ORG-ACCT", "Role": self.role}
            return Completed(0, json.dumps(answer))
        if "SHOW DATABASES" in command[-1]:
            return Completed(0, json.dumps(self.databases))
        if "SHOW SEMANTIC VIEWS" in command[-1]:
            return Completed(0, json.dumps(self.views))
        raise AssertionError(f"no answer for {command}")

    @property
    def text(self) -> str:
        return "\n".join(" ".join(command) for command in self.commands)


@dataclass
class Case:
    """A fake shell and a run of the script rooted in a temporary folder."""

    root: Path
    shell: FakeShell = field(default_factory=FakeShell)
    dry_run: bool = False
    assume_yes: bool = True

    @property
    def env_file(self) -> Path:
        return self.root / ".env"

    @property
    def key_dir(self) -> Path:
        return self.root / "keys"

    @property
    def catalog(self) -> Path:
        return self.root / "catalog.json"

    @property
    def plan_dir(self) -> Path:
        return self.root / "layer"

    @property
    def manifest(self) -> Path:
        return self.root / "data" / "manifest.json"

    @property
    def sql_dir(self) -> Path:
        return self.root / "sql"

    @property
    def pin(self) -> Path:
        return self.root / "tables.json"

    @property
    def bin_dir(self) -> Path:
        return self.root / "bin"

    def context(self) -> Context:
        env = {ENV_FILE_VAR: str(self.env_file), "PATH": str(self.bin_dir)}
        if self.env_file.is_file():
            env |= read_env_file(self.env_file)
        return Context(
            dry_run=self.dry_run,
            assume_yes=self.assume_yes,
            env=env,
            shell=self.shell,
            interactive=lambda: False,
        )

    def run(self) -> object:
        return self.setup_with(self.context())

    def setup_with(self, ctx: Context, key_dir: Path | None = None) -> object:
        return setup.Setup(
            ctx,
            key_dir or self.key_dir,
            self.catalog,
            self.plan_dir,
            self.manifest,
            self.sql_dir,
            self.pin,
        )

    def prepare(self) -> None:
        setup.prepare(self.run())

    def deploy(self) -> None:
        setup.deploy(self.run())


def _write_pin(path: Path, manifest_hash: str) -> None:
    """The one field of contracts/tables.json the setup reads, as it is written."""
    path.write_text(json.dumps({"contract": "tables", "manifest_hash": manifest_hash}))


@pytest.fixture
def case(tmp_path: Path) -> Case:
    case = Case(tmp_path)
    _write_data(case.manifest.parent)
    _write_pin(case.pin, "0" * 64)
    # The script looks for these programs on PATH. FakeShell runs neither.
    case.bin_dir.mkdir()
    for program in ("snow", "openssl"):
        (case.bin_dir / program).touch(mode=0o755)
    case.sql_dir.mkdir()
    for name in (*(load.script for load in setup.LOADS), *setup.SCRIPTS):
        (case.sql_dir / name).write_text("SELECT 1;")
    return case


def test_prepare_runs_the_steps_in_order(case: Case) -> None:
    case.prepare()

    text = case.shell.text
    data = case.manifest.parent
    order = [
        "snow connection test",
        "SHOW DATABASES LIKE 'PHARMA_BENCH'",
        "CREATE WAREHOUSE IF NOT EXISTS PHARMA_BENCH_WH",
        "CREATE DATABASE IF NOT EXISTS PHARMA_BENCH",
        "CREATE STAGE IF NOT EXISTS PHARMA_BENCH.STAGING.LOAD ",
        f"stage copy {data}/databricks/core/*.parquet @PHARMA_BENCH.STAGING.LOAD ",
        f"stage copy {data}/databricks/ref/*.parquet @PHARMA_BENCH.STAGING.LOAD ",
        "snowflake_load.sql",
        "CREATE STAGE IF NOT EXISTS PHARMA_BENCH.STAGING.SUPPLY_LOAD ",
        f"stage copy {data}/fabric/dbo/*.parquet @PHARMA_BENCH.STAGING.SUPPLY_LOAD ",
        "snowflake_supply_load.sql",
        "snowflake_roles.sql",
        "snowflake_governance.sql",
        "snowflake_deploy_role.sql",
        "ALTER USER PHARMA_DEPLOYER_SVC SET RSA_PUBLIC_KEY",
        "pharma_eval.fingerprints",
        "pharma_eval.sf.cli preflight",
        "pharma_eval.sf.cli catalog",
        "pharma_eval.sf.cli compile",
    ]
    positions = [text.index(part) for part in order]
    assert positions == sorted(positions)
    assert "pharma_eval.sf.cli deploy" not in text
    assert "--plan-dir" not in text
    assert "RENAME" not in text
    assert OTHER_DB not in text
    assert f"--out {case.plan_dir}" in text
    for user in ("PHARMA_BENCH_SVC", "PHARMA_AUDITOR_SVC"):
        assert f"ALTER USER {user} SET RSA_PUBLIC_KEY = '{PUBLIC_BODY}'" in text


def test_the_load_runs_on_the_benchmark_warehouse(case: Case) -> None:
    """The connection's default warehouse belongs to another application."""
    case.prepare()

    loads = [c for c in case.shell.commands if c[-1].endswith("_load.sql")]
    assert len(loads) == 2
    assert all("--warehouse PHARMA_BENCH_WH" in " ".join(c) for c in loads)


def test_a_second_run_loads_again_and_repeats_every_later_step(case: Case) -> None:
    """A load replaces the tables, so their grants and owner are set again."""
    case.prepare()
    case.shell.databases = [_database(setup.DATABASE_COMMENT)]
    case.shell.commands.clear()
    case.prepare()

    text = case.shell.text
    for script in ("snowflake_load.sql", "snowflake_supply_load.sql", *setup.SCRIPTS):
        assert script in text


@pytest.mark.parametrize("comment", [None, "", "someone else's work"])
def test_a_database_the_script_did_not_make_stops(
    case: Case, comment: str | None
) -> None:
    case.shell.databases = [_database(comment)]

    with pytest.raises(InfraError, match="PHARMA_BENCH"):
        case.prepare()

    assert len(case.shell.commands) == 2  # the connection check and the lookup
    assert not case.env_file.exists()


def test_a_database_the_script_made_is_used_again(case: Case) -> None:
    # LIKE treats _ as a wildcard, so another name can come back too.
    case.shell.databases = [
        _database(setup.DATABASE_COMMENT),
        _database(None, name="PHARMAXBENCH"),
    ]
    case.prepare()

    assert "snowflake_deploy_role.sql" in case.shell.text


def test_data_of_another_version_than_the_pin_stops_before_any_change(
    case: Case,
) -> None:
    """The data files agree with their manifest, but the manifest is not the
    version contracts/tables.json pins, so nothing is uploaded."""
    _write_pin(case.pin, "1" * 64)

    with pytest.raises(InfraConfigError, match="pins another manifest_hash"):
        case.prepare()

    assert case.shell.commands == []


@pytest.mark.parametrize("text", [None, "not json", '{"tables": []}'])
def test_an_unreadable_pin_stops_before_any_change(
    case: Case, text: str | None
) -> None:
    """``text`` is the pin file's content. None means there is no pin file."""
    case.pin.unlink()
    if text is not None:
        case.pin.write_text(text)

    with pytest.raises(InfraConfigError, match=r"tables\.json cannot be read"):
        case.prepare()

    assert case.shell.commands == []


def test_a_pin_of_another_version_exits_two_with_no_command(
    case: Case, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup, "MANIFEST", case.manifest)
    monkeypatch.setattr(setup, "PIN", case.pin)
    _write_pin(case.pin, "1" * 64)

    code = setup.main(
        ["prepare", "--yes", "--key-dir", str(case.key_dir)],
        make_context=lambda **_: case.context(),
    )

    assert code == 2
    assert "pins another manifest_hash" in capsys.readouterr().err
    assert case.shell.commands == []


def test_a_script_that_names_the_other_database_stops(case: Case) -> None:
    (case.sql_dir / "snowflake_roles.sql").write_text(
        f"GRANT USAGE ON DATABASE {OTHER_DB.lower()} TO ROLE X;"
    )

    with pytest.raises(InfraConfigError, match=r"snowflake_roles\.sql"):
        case.prepare()

    assert case.shell.commands == []


@pytest.mark.parametrize("name", ["deploy_plan.json", "00_schema.sql"])
def test_a_plan_that_names_the_other_database_stops(case: Case, name: str) -> None:
    case.plan_dir.mkdir()
    (case.plan_dir / "deploy_plan.json").write_text("{}")
    (case.plan_dir / name).write_text(f"CREATE SCHEMA {OTHER_DB}.X")

    with pytest.raises(InfraConfigError, match=name):
        case.deploy()

    assert case.shell.commands == []


def test_a_missing_data_file_stops_before_any_change(case: Case) -> None:
    (case.manifest.parent / "fabric" / "dbo" / "MATERIAL.parquet").unlink()

    with pytest.raises(InfraConfigError, match=r"MATERIAL\.parquet"):
        case.prepare()

    assert case.shell.commands == []


def test_an_edited_data_file_stops_before_any_change(case: Case) -> None:
    path = case.manifest.parent / "fabric" / "dbo" / "MATERIAL.parquet"
    pq.write_table(pa.table({"id": ["edited"]}), path)

    with pytest.raises(InfraConfigError, match=r"MATERIAL: content hash"):
        case.prepare()

    assert case.shell.commands == []


def test_a_manifest_without_a_content_hash_stops_before_any_change(
    case: Case,
) -> None:
    document = json.loads(case.manifest.read_text())
    del document["tables"][0]["content_hash"]
    case.manifest.write_text(json.dumps(document))

    with pytest.raises(InfraConfigError, match="the manifest has no content hash"):
        case.prepare()

    assert case.shell.commands == []


def test_the_confirmation_names_every_account_object(case: Case) -> None:
    case.assume_yes = False
    # Only the scripts setup runs. ops_setup.sql is a separate runbook step.
    names = (*setup.SCRIPTS, *(load.script for load in setup.LOADS))
    scripts = "".join((setup.SQL_DIR / name).read_text() for name in names)
    made = re.findall(r"CREATE (?:ROLE|USER|WAREHOUSE) IF NOT EXISTS (\w+)", scripts)

    with pytest.raises(InfraError) as error:
        case.prepare()

    assert len(set(made)) == 12  # 8 roles, 3 users and 1 warehouse
    assert [name for name in made if name not in str(error.value)] == []


def test_the_warehouse_is_made_as_the_role_script_makes_it() -> None:
    script = (setup.SQL_DIR / "snowflake_roles.sql").read_text()

    assert f"{setup.CREATE_WAREHOUSE};" in " ".join(script.split())


def test_every_snow_sql_call_turns_templating_off(case: Case) -> None:
    case.prepare()

    calls = [c for c in case.shell.commands if c[:2] == ["snow", "sql"]]
    assert calls
    assert all(c[2:4] == ["--enable-templating", "NONE"] for c in calls)


def test_a_connection_without_accountadmin_stops(case: Case) -> None:
    case.shell.role = "PUBLIC"

    with pytest.raises(InfraError, match="ACCOUNTADMIN"):
        case.prepare()

    assert len(case.shell.commands) == 1


def test_an_unconfirmed_prepare_changes_nothing(case: Case) -> None:
    case.assume_yes = False

    with pytest.raises(InfraError, match="--yes"):
        case.prepare()

    assert len(case.shell.commands) == 2  # two reads
    assert not case.env_file.exists()


def test_an_answer_of_the_wrong_shape_stops(case: Case) -> None:
    case.shell.databases = [{"database": "PHARMA_BENCH"}]

    with pytest.raises(InfraError, match="unexpected answer"):
        case.prepare()


def test_a_failed_read_shows_the_error_text(case: Case) -> None:
    case.shell.failing = "SHOW DATABASES"

    with pytest.raises(InfraError, match="the error text"):
        case.prepare()


def test_keys_are_made_once(case: Case) -> None:
    case.key_dir.mkdir()
    (case.key_dir / "bench.p8").write_text("kept")
    case.prepare()

    made = [c[-1] for c in case.shell.commands if c[:2] == ["openssl", "genpkey"]]
    assert [Path(path).stem for path in made] == ["auditor", "deployer"]
    assert (case.key_dir / "bench.p8").read_text() == "kept"
    assert (case.key_dir / "auditor.p8").stat().st_mode & 0o777 == 0o600


def test_the_settings_file_gets_every_name(case: Case) -> None:
    case.env_file.write_text("OTHER=1\nSNOWFLAKE_ACCOUNT=   # account\n")
    case.prepare()

    values = read_env_file(case.env_file)
    bench = str(case.key_dir / "bench.p8")
    assert values["OTHER"] == "1"
    assert values["SNOWFLAKE_ACCOUNT"] == "ORG-ACCT"
    assert values["SNOWFLAKE_WAREHOUSE"] == "PHARMA_BENCH_WH"
    assert values["SNOWFLAKE_DATABASE"] == "PHARMA_BENCH"
    assert values["PHARMA_SF_MARKET_ACCESS_USER"] == "PHARMA_BENCH_SVC"
    assert values["PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH"] == bench
    assert values["PHARMA_SF_AUDITOR_USER"] == "PHARMA_AUDITOR_SVC"
    assert values["PHARMA_SF_DEPLOYER_USER"] == "PHARMA_DEPLOYER_SVC"
    assert "WAREHOUSE_SOURCE" not in values


def test_snow_never_sees_the_harness_settings(case: Case) -> None:
    """snow would let them override the operator's connection."""
    case.prepare()
    case.shell.databases = [_database(setup.DATABASE_COMMENT)]
    case.prepare()  # .env now holds the settings

    assert not {n for n in case.shell.snow_saw if n.startswith("SNOWFLAKE_")}


def test_the_keys_stay_outside_the_snow_config_folder() -> None:
    assert ".snowflake" not in setup.KEY_DIR.parts


def test_a_setting_with_another_value_stops(case: Case) -> None:
    case.env_file.write_text("SNOWFLAKE_DATABASE=SOMETHING_ELSE\n")

    with pytest.raises(InfraConfigError, match="SNOWFLAKE_DATABASE") as error:
        case.prepare()

    assert len(case.shell.commands) == 2  # two reads
    assert "SOMETHING_ELSE" not in str(error.value)
    assert case.env_file.read_text() == "SNOWFLAKE_DATABASE=SOMETHING_ELSE\n"


def test_a_shell_value_does_not_hide_another_one_in_the_file(case: Case) -> None:
    case.env_file.write_text("SNOWFLAKE_DATABASE=SOMETHING_ELSE\n")
    ctx = case.context()
    ctx.env["SNOWFLAKE_DATABASE"] = "PHARMA_BENCH"
    run = case.setup_with(ctx)

    with pytest.raises(InfraConfigError, match="SNOWFLAKE_DATABASE"):
        setup.prepare(run)


def test_another_key_folder_stops_before_any_key_changes(case: Case) -> None:
    case.prepare()
    case.shell.commands.clear()
    run = case.setup_with(case.context(), case.root / "new")

    with pytest.raises(InfraConfigError, match="--key-dir"):
        setup.prepare(run)

    assert len(case.shell.commands) == 2


def test_a_run_that_failed_midway_can_run_again(case: Case) -> None:
    case.shell.failing = "snowflake_governance.sql"
    with pytest.raises(InfraError):
        case.prepare()
    assert "snowflake_deploy_role.sql" not in case.shell.text

    case.shell.failing = ""
    case.shell.databases = [_database(setup.DATABASE_COMMENT)]
    case.prepare()

    assert "snowflake_deploy_role.sql" in case.shell.text


def test_a_rerun_drops_the_old_layer_snapshot(case: Case) -> None:
    """The views are replaced, so the snapshot no longer describes the layer."""
    case.plan_dir.mkdir()
    (case.plan_dir / "snapshot.json").write_text("{}")
    case.shell.failing = "snowflake_governance.sql"

    with pytest.raises(InfraError):
        case.prepare()

    assert not (case.plan_dir / "snapshot.json").exists()


def test_a_failed_freeze_leaves_no_catalog(case: Case) -> None:
    case.shell.failing = "sf.cli catalog"

    with pytest.raises(InfraError):
        case.prepare()

    assert not case.catalog.exists()


def test_a_freeze_is_kept_under_its_name(case: Case) -> None:
    case.prepare()

    assert case.catalog.read_text() == "{}"
    assert list(case.root.glob("*.part")) == []


def test_a_frozen_catalog_is_kept(case: Case) -> None:
    case.catalog.write_text("{}")
    case.prepare()

    assert "pharma_eval.sf.cli catalog" not in case.shell.text


def test_no_catalog_is_frozen_after_a_deploy(case: Case) -> None:
    case.shell.views = [{"name": "PAID_RATE"}]

    with pytest.raises(InfraError, match="already deployed"):
        case.prepare()

    assert "pharma_eval.sf.cli catalog" not in case.shell.text


def test_deploy_needs_the_compiled_plan(case: Case) -> None:
    with pytest.raises(InfraConfigError, match="prepare"):
        case.deploy()

    assert case.shell.commands == []


def test_deploy_then_checks_the_layer(case: Case) -> None:
    case.plan_dir.mkdir()
    (case.plan_dir / "deploy_plan.json").write_text("{}")
    case.deploy()

    text = case.shell.text
    deploy = text.index(f"pharma_eval.sf.cli deploy --plan-dir {case.plan_dir}")
    check = text.index(f"pharma_eval.sf.cli preflight --plan-dir {case.plan_dir}")
    assert deploy < check


def test_a_failed_deploy_says_to_run_it_again(case: Case) -> None:
    case.plan_dir.mkdir()
    (case.plan_dir / "deploy_plan.json").write_text("{}")
    case.shell.failing = "sf.cli deploy"

    with pytest.raises(InfraError, match="Run deploy again"):
        case.deploy()

    assert "pharma_eval.sf.cli preflight" not in case.shell.text


@pytest.mark.parametrize("stage", ["prepare", "deploy"])
def test_a_dry_run_runs_and_writes_nothing(
    case: Case,
    stage: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case.dry_run = True
    case.assume_yes = False
    monkeypatch.setattr(setup, "MANIFEST", case.manifest)
    monkeypatch.setattr(setup, "PIN", case.pin)

    code = setup.main(
        [stage, "--dry-run", "--key-dir", str(case.key_dir)],
        make_context=lambda **_: case.context(),
    )

    assert code == 0
    assert case.shell.commands == []
    assert not case.env_file.exists()
    assert not case.key_dir.exists()
    printed = capsys.readouterr().err
    assert "pharma_eval" in printed
    assert OTHER_DB not in printed


def test_a_failing_program_stops_with_exit_one(
    case: Case, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup, "MANIFEST", case.manifest)
    monkeypatch.setattr(setup, "PIN", case.pin)
    case.shell.failing = "snow connection test"

    code = setup.main(
        ["prepare", "--yes", "--key-dir", str(case.key_dir)],
        make_context=lambda **_: case.context(),
    )

    assert code == 1
    assert "exit code 1" in capsys.readouterr().err
