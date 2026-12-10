"""``pharma-infra databricks grants`` with fake SDK clients."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from databricks.sdk.errors import NotFound, PermissionDenied
from databricks.sdk.service.iam import PermissionLevel
from databricks.sdk.service.sql import StatementState, WarehousePermissionLevel

from pharma_infra import cli
from pharma_infra.core.context import InfraError
from pharma_infra.core.roles import role_names
from pharma_infra.databricks import grants
from pharma_semantic.databricks import common, tools
from pharma_semantic.databricks.compile import compile_all
from pharma_semantic.databricks.context import load_context
from pharma_semantic.shared.knowledge import DEFAULT_KNOWLEDGE_DIR

ROLES = ["FIELD_SALES", "COMP_ANALYST", "MARKET_ACCESS", "SUPPLY_PLANNER"]
ENV = {"DATABRICKS_WAREHOUSE_ID": "wh-1"}
BENCH = {
    **ENV,
    "PHARMA_DBX_DATA_CATALOG": "bench_data",
    "PHARMA_DBX_SEMANTIC_CATALOG": "bench_layer",
    "PHARMA_DBX_FOREIGN_CATALOG": "bench_foreign",
    "PHARMA_DBX_FIELD_SALES_GROUP": "bench-sales",
    "PHARMA_GENIE_SPACE_ID": "bench-genie",
}
RENAMED = {**ENV, "PHARMA_DBX_SEMANTIC_CATALOG": "benchmark_layer"}
# (env, semantic_only)
MODES = [(ENV, False), (ENV, True), (BENCH, False), (BENCH, True)]
REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "pharma_semantic_shared" / "fixtures"
READER = re.compile(r"CREATE (?:OR REPLACE )?(FUNCTION|VIEW) ([\w.]+)")
LAYER = "pharma_semantic.ref.dc_service_regions"
SPACE_TABLES = [
    "pharma_demo.core.account",
    "pharma_semantic.metrics.sales",
    LAYER,
    "supply_demo.dbo.bom",
]


def _space(tables: list[str]) -> str:
    return json.dumps({"data_sources": {"tables": [{"identifier": t} for t in tables]}})


@dataclass
class FakeDatabricks:
    """UC objects that exist, SHOW GRANTS rows, and every statement and change."""

    existing: set[str] = field(default_factory=set)
    grant_rows: list[list[str]] = field(default_factory=list)
    statements: list[str] = field(default_factory=list)
    acl: list[Any] = field(default_factory=list)
    space_acl: list[tuple[str, str, Any]] = field(default_factory=list)

    def _get(self, name: str) -> object:
        if name not in self.existing:
            raise NotFound(f"{name} does not exist")
        return object()

    def _execute(self, **kwargs: Any) -> Any:
        statement = kwargs["statement"]
        self.statements.append(statement)
        rows = self.grant_rows if statement.startswith("SHOW GRANTS") else []
        return SimpleNamespace(
            statement_id="st-1",
            status=SimpleNamespace(state=StatementState.SUCCEEDED, error=None),
            result=SimpleNamespace(data_array=rows),
            manifest=SimpleNamespace(total_chunk_count=1),
        )

    def _update_permissions(self, warehouse_id: str, **kwargs: Any) -> None:
        assert warehouse_id == "wh-1"
        self.acl.extend(kwargs["access_control_list"])

    def _update_object_permissions(
        self, object_type: str, object_id: str, **kwargs: Any
    ) -> None:
        for entry in kwargs["access_control_list"]:
            self.space_acl.append((object_type, object_id, entry))

    def client(self) -> Any:
        return SimpleNamespace(
            config=SimpleNamespace(host="https://adb-1.azuredatabricks.net"),
            permissions=SimpleNamespace(update=self._update_object_permissions),
            catalogs=SimpleNamespace(get=self._get),
            tables=SimpleNamespace(get=self._get),
            statement_execution=SimpleNamespace(execute_statement=self._execute),
            warehouses=SimpleNamespace(update_permissions=self._update_permissions),
        )

    def grants_to(self, role: str) -> list[str]:
        return [s for s in self.statements if s.endswith(f"`{role}`")]


@pytest.fixture
def dbx() -> FakeDatabricks:
    return FakeDatabricks()


@pytest.fixture
def space_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Stand-ins for the compiled and the committed serialized_space.json."""
    compiled = tmp_path / "data" / "serialized_space.json"
    committed = tmp_path / "semantic" / "serialized_space.json"
    committed.parent.mkdir()
    committed.write_text(_space(SPACE_TABLES))
    monkeypatch.setattr(grants, "GENIE_SPACE_FILES", (compiled, committed))
    return compiled, committed


@pytest.mark.parametrize(("env", "semantic_only"), MODES)
def test_grants_every_role(make_ctx, dbx, space_files, env, semantic_only) -> None:  # type: ignore[no-untyped-def]
    """Each role group gets its grants in the configured catalogs, plus SHOW GRANTS.
    semantic_only [r4-dbx-only rules 3, 8; seq M3] keeps the semantic catalog's."""
    yes = not semantic_only  # semantic_only never prompts.
    ctx = make_ctx(env, workspace=dbx.client(), assume_yes=yes, interactive=yes)
    layer, foreign = ctx.resources.semantic_catalog, ctx.resources.foreign_catalog
    dbx.existing = {foreign, *map(ctx.resources.physical, SPACE_TABLES)}
    assert grants.run(ctx, semantic_only=semantic_only) == 0
    want = [
        f"USE CATALOG, USE SCHEMA, SELECT ON CATALOG {ctx.resources.data_catalog}",
        f"USE CATALOG, BROWSE ON CATALOG {layer}",
        f"USE SCHEMA, SELECT ON SCHEMA {layer}.metrics",
        f"USE SCHEMA, EXECUTE ON SCHEMA {layer}.tools",
        f"USE SCHEMA ON SCHEMA {layer}.ref",
        f"SELECT ON TABLE {layer}.ref.dc_service_regions",
        f"USE CATALOG, USE SCHEMA, SELECT ON CATALOG {foreign}",
    ]
    want = want[1:6] if semantic_only else want
    groups = ctx.resources.role_groups
    for group in groups:
        assert dbx.grants_to(group) == [f"GRANT {w} TO `{group}`" for w in want]
    assert len(dbx.statements) == len(want) * len(groups) + (not semantic_only)
    use = [(g, WarehousePermissionLevel.CAN_USE) for g in groups if not semantic_only]
    assert [(a.group_name, a.permission_level) for a in dbx.acl] == use
    run = [] if semantic_only or env is ENV else [("bench-genie", g) for g in groups]
    assert [(i, a.group_name) for _, i, a in dbx.space_acl] == run


@pytest.mark.parametrize(
    ("env", "tables"), [(RENAMED, SPACE_TABLES), (ENV, ["benchmark_layer.ref.t"])]
)
def test_grants_reject_a_compiled_space_from_another_target(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, env, tables
) -> None:
    compiled, _ = space_files
    compiled.parent.mkdir()
    compiled.write_text(_space(tables))
    with pytest.raises(InfraError, match="references unexpected catalogs"):
        grants.run(make_ctx(env, workspace=dbx.client()))
    assert dbx.statements == dbx.acl == []


def test_grants_skip_what_does_not_exist_yet(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, capsys
) -> None:
    grants.run(make_ctx(ENV, workspace=dbx.client()))
    assert not any("supply_demo" in s or LAYER in s for s in dbx.statements)
    err = capsys.readouterr().err
    assert "Catalog supply_demo not found yet" in err
    assert f"Table {LAYER} not found yet" in err


def test_grants_prefer_the_compiled_space(make_ctx, dbx, space_files, capsys) -> None:  # type: ignore[no-untyped-def]
    compiled, _ = space_files
    compiled.parent.mkdir()
    compiled.write_text(_space(["pharma_semantic.ref.compiled_only"]))
    dbx.existing = {"pharma_semantic.ref.compiled_only", LAYER}
    grants.run(make_ctx(ENV, workspace=dbx.client()))
    tables = {s.split()[4] for s in dbx.statements if " ON TABLE " in s}
    assert tables == {"pharma_semantic.ref.compiled_only"}
    assert f"Genie table list: {compiled}" in capsys.readouterr().err


def test_grants_fail_without_a_space_file(make_ctx, dbx, space_files) -> None:  # type: ignore[no-untyped-def]
    space_files[1].unlink()
    with pytest.raises(InfraError, match="Cannot read the Genie table list"):
        grants.run(make_ctx(ENV, workspace=dbx.client()))
    assert dbx.statements == []


@pytest.mark.parametrize("text", ["{not json", '{"data_sources": {}}', "[]"])
def test_grants_fail_on_a_bad_space_file(make_ctx, dbx, space_files, text) -> None:  # type: ignore[no-untyped-def]
    compiled, _ = space_files
    compiled.parent.mkdir()
    compiled.write_text(text)
    with pytest.raises(
        InfraError, match=f"Cannot read the Genie table list from {compiled}"
    ):
        grants.run(make_ctx(ENV, workspace=dbx.client()))
    assert dbx.statements == []


LEGACY_ROWS = [
    ["FIELD_SALES", "USE CATALOG", "CATALOG", "pharma_semantic"],
    ["FIELD_SALES", "SELECT", "CATALOG", "pharma_semantic"],
    ["FIELD_SALES", "EXECUTE", "CATALOG", "pharma_semantic"],
    ["FIELD_SALES", "USE SCHEMA", "CATALOG", "pharma_semantic"],
    ["`COMP_ANALYST`", "SELECT", "CATALOG", "pharma_semantic"],
    ["MARKET_ACCESS", "SELECT", "SCHEMA", "pharma_semantic.metrics"],
    ["someone@example.com", "SELECT", "CATALOG", "pharma_semantic"],
]


def test_legacy_grants_are_listed_not_revoked(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, capsys
) -> None:
    dbx.grant_rows = LEGACY_ROWS
    grants.run(make_ctx(ENV, workspace=dbx.client()))
    assert not any(s.startswith("REVOKE") for s in dbx.statements)
    assert "SHOW GRANTS ON CATALOG pharma_semantic" in dbx.statements
    err = capsys.readouterr().err
    assert (
        "WARN: Legacy grant: USE SCHEMA, SELECT, EXECUTE ON CATALOG pharma_semantic "
        "TO `FIELD_SALES`" in err
    )
    assert "SELECT ON CATALOG pharma_semantic TO `COMP_ANALYST`" in err
    assert "--revoke-legacy" in err


def test_revoke_legacy_revokes_exactly_those(make_ctx, dbx, space_files) -> None:  # type: ignore[no-untyped-def]
    dbx.grant_rows = LEGACY_ROWS
    grants.run(make_ctx(ENV, workspace=dbx.client()), revoke_legacy=True)
    assert [s for s in dbx.statements if s.startswith("REVOKE")] == [
        "REVOKE USE SCHEMA, SELECT, EXECUTE ON CATALOG pharma_semantic "
        "FROM `FIELD_SALES`",
        "REVOKE SELECT ON CATALOG pharma_semantic FROM `COMP_ANALYST`",
    ]


def test_no_legacy_grants(make_ctx, dbx, space_files, capsys) -> None:  # type: ignore[no-untyped-def]
    dbx.grant_rows = [["FIELD_SALES", "BROWSE", "CATALOG", "pharma_semantic"]]
    grants.run(make_ctx(ENV, workspace=dbx.client()), revoke_legacy=True)
    assert not any(s.startswith("REVOKE") for s in dbx.statements)
    assert "No legacy grants on catalog pharma_semantic." in capsys.readouterr().err


def test_legacy_grants_read_either_spelling() -> None:
    rows = [["SUPPLY_PLANNER", "use_schema", "catalog", "pharma_semantic"]]
    assert grants.legacy_grants(rows) == {"SUPPLY_PLANNER": ["USE SCHEMA"]}


def test_grants_need_the_warehouse_id(make_ctx, dbx, space_files) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InfraError, match="DATABRICKS_WAREHOUSE_ID"):
        grants.run(make_ctx(workspace=dbx.client()))


def test_grants_stop_when_the_user_says_no(make_ctx, dbx, space_files, asker) -> None:  # type: ignore[no-untyped-def]
    asker.answer = "no"
    env = {**ENV, "PHARMA_GENIE_SPACE_ID": SPACE_ID}
    with pytest.raises(InfraError, match="Stopped by user"):
        grants.run(make_ctx(env, workspace=dbx.client(), assume_yes=False))
    assert dbx.statements == []
    assert "starts the warehouse" in asker.prompts[0]
    assert f"CAN_RUN on Genie space {SPACE_ID}" in asker.prompts[0]


@pytest.mark.parametrize("revoke", [False, True])
def test_dry_run_calls_nothing(make_ctx, space_files, capsys, revoke) -> None:  # type: ignore[no-untyped-def]
    # No workspace client: any API call would fail on None.
    assert grants.run(make_ctx(ENV, dry_run=True), revoke_legacy=revoke) == 0
    err = capsys.readouterr().err
    assert (
        "GRANT USE CATALOG, BROWSE ON CATALOG pharma_semantic TO `FIELD_SALES`" in err
    )
    assert "SHOW GRANTS ON CATALOG pharma_semantic" in err
    assert f"Would {'revoke' if revoke else 'list'} the legacy grants" in err
    assert "+ update permissions on warehouse wh-1: CAN_USE for FIELD_SALES" in err
    assert "not found yet" not in err
    assert "Catalog supply_demo: existence not checked in a dry run" in err
    assert f"Table {LAYER}: existence not checked in a dry run" in err
    for role in ROLES:
        assert f"GRANT SELECT ON TABLE {LAYER} TO `{role}`" in err
        assert (
            f"GRANT USE CATALOG, USE SCHEMA, SELECT ON CATALOG supply_demo TO `{role}`"
            in err
        )


def test_cli_options() -> None:
    parser = cli.build_parser()
    assert parser.parse_args(["databricks", "grants"]).revoke_legacy is False
    args = parser.parse_args(["databricks", "grants", "--revoke-legacy", "--dry-run"])
    assert (args.revoke_legacy, args.dry_run) == (True, True)
    with pytest.raises(SystemExit):
        parser.parse_args(["databricks", "grants", "extra"])


# ------------------------------------------------------------ Genie space

SPACE_ID = "space-1"


def _role_env() -> dict[str, str]:
    """ENV plus the space id and every role's client id and secret."""
    env = {**ENV, "PHARMA_GENIE_SPACE_ID": SPACE_ID}
    for names in role_names():
        env[names.dbx_client_id_key] = f"id-{names.role.value}"
        env[names.dbx_client_secret_key] = "secret"
    return env


@dataclass
class RoleClients:
    """Fake role clients. ``denied`` holds the client ids that get a 403."""

    denied: set[str] = field(default_factory=set)
    reads: list[tuple[str, str]] = field(default_factory=list)

    def make(self, host: str, client_id: str, client_secret: str) -> Any:
        def get_space(space_id: str) -> object:
            self.reads.append((client_id, space_id))
            if client_id in self.denied:
                raise PermissionDenied(
                    f"Unable to get space [{space_id}]. Caused by User {client_id} "
                    "does not have read permission"
                )
            return object()

        return SimpleNamespace(genie=SimpleNamespace(get_space=get_space))


@pytest.mark.parametrize(
    ("title", "parent", "mismatch"),
    [("Main", "/Shared/pilot", "title"), ("Pilot", "/Shared/main", "parent path")],
)
def test_grants_reject_a_stale_genie_id(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, title, parent, mismatch
) -> None:
    client = dbx.client()
    client.genie = SimpleNamespace(
        get_space=lambda _: SimpleNamespace(title=title, parent_path=parent)
    )
    env = {
        **_role_env(),
        "PHARMA_GENIE_SPACE_TITLE": "Pilot",
        "GENIE_PARENT_PATH": "/Shared/pilot",
    }
    with pytest.raises(InfraError, match=mismatch):
        grants.run(make_ctx(env, workspace=client), make_role_client=RoleClients().make)
    assert dbx.statements == dbx.acl == dbx.space_acl == []


def test_grants_reject_a_stale_named_warehouse_id(make_ctx, dbx, space_files) -> None:  # type: ignore[no-untyped-def]
    client = dbx.client()
    client.warehouses.get = lambda _: SimpleNamespace(name="main", state=None)
    env = {**ENV, "DATABRICKS_WAREHOUSE_NAME": "pilot"}
    with pytest.raises(InfraError, match=r"DATABRICKS_WAREHOUSE_NAME.*pilot"):
        grants.run(make_ctx(env, workspace=client))
    assert dbx.statements == dbx.acl == dbx.space_acl == []


def test_grants_can_run_on_the_genie_space(make_ctx, dbx, space_files, capsys) -> None:  # type: ignore[no-untyped-def]
    roles = RoleClients()
    client = dbx.client()
    client.genie = SimpleNamespace(
        get_space=lambda _: SimpleNamespace(
            title="Pilot", parent_path="/Workspace/Shared/pilot"
        )
    )
    client.warehouses.get = lambda _: SimpleNamespace(name="pilot", state=None)
    env = {
        **_role_env(),
        "GENIE_PARENT_PATH": "/Shared/pilot",
        "PHARMA_GENIE_SPACE_TITLE": "Pilot",
        "DATABRICKS_WAREHOUSE_NAME": "pilot",
    }
    ctx = make_ctx(env, workspace=client)
    assert grants.run(ctx, make_role_client=roles.make) == 0
    assert [(t, i, a.group_name, a.permission_level) for t, i, a in dbx.space_acl] == [
        ("genie", SPACE_ID, role, PermissionLevel.CAN_RUN) for role in ROLES
    ]
    assert sorted(roles.reads) == sorted((f"id-{r}", SPACE_ID) for r in ROLES)
    out = capsys.readouterr().out
    for role in ROLES:
        assert f"RESULT PASS: {role} can open Genie space {SPACE_ID}" in out


def test_a_role_that_cannot_open_the_space_fails(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, capsys
) -> None:
    roles = RoleClients(denied={"id-SUPPLY_PLANNER"})
    ctx = make_ctx(_role_env(), workspace=dbx.client())
    assert grants.run(ctx, make_role_client=roles.make) == 1
    out = capsys.readouterr().out
    assert f"RESULT FAIL: SUPPLY_PLANNER cannot open Genie space {SPACE_ID}" in out
    assert "does not have read permission" in out
    # The other roles are still checked.
    assert len(roles.reads) == len(ROLES)
    assert f"RESULT PASS: FIELD_SALES can open Genie space {SPACE_ID}" in out


def test_a_role_that_cannot_sign_in_fails(make_ctx, dbx, space_files, capsys) -> None:  # type: ignore[no-untyped-def]
    def no_sign_in(host: str, client_id: str, client_secret: str) -> Any:
        raise ValueError(
            "default auth: oauth-m2m: invalid client. "
            "Config: host=https://h, client_id=abc. Env: DATABRICKS_HOST"
        )

    ctx = make_ctx(_role_env(), workspace=dbx.client())
    assert grants.run(ctx, make_role_client=no_sign_in) == 1
    out = capsys.readouterr().out
    assert "invalid client\n" in out
    assert "Config:" not in out
    assert "client_id=abc" not in out


def test_a_network_error_fails_that_role_and_checks_the_rest(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, capsys
) -> None:
    first = role_names()[0]
    reads: list[str] = []

    def make(host: str, client_id: str, client_secret: str) -> Any:
        def get_space(space_id: str) -> object:
            reads.append(client_id)
            if len(reads) == 1:
                raise ConnectionError("Connection reset by peer")
            return object()

        return SimpleNamespace(genie=SimpleNamespace(get_space=get_space))

    ctx = make_ctx(_role_env(), workspace=dbx.client())
    assert grants.run(ctx, make_role_client=make) == 1
    out = capsys.readouterr().out
    assert f"RESULT FAIL: {first.role.value} cannot open Genie space" in out
    assert "Connection reset by peer" in out
    assert len(reads) == len(ROLES)
    assert out.count("RESULT PASS") == len(ROLES) - 1


def test_a_role_without_credentials_is_skipped(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, capsys
) -> None:
    env = _role_env()
    names = role_names()[0]
    del env[names.dbx_client_secret_key]
    roles = RoleClients()
    ctx = make_ctx(env, workspace=dbx.client())
    assert grants.run(ctx, make_role_client=roles.make) == 0
    out = capsys.readouterr().out
    assert f"RESULT WARN: {names.role.value}: " in out
    assert "Skipping its Genie space check" in out
    assert len(roles.reads) == len(ROLES) - 1


def test_no_space_id_skips_the_genie_steps(make_ctx, dbx, space_files, capsys) -> None:  # type: ignore[no-untyped-def]
    roles = RoleClients()
    assert (
        grants.run(make_ctx(ENV, workspace=dbx.client()), make_role_client=roles.make)
        == 0
    )
    assert dbx.space_acl == []
    assert roles.reads == []
    assert "PHARMA_GENIE_SPACE_ID is not set" in capsys.readouterr().err


def test_dry_run_names_the_genie_steps(make_ctx, space_files, capsys) -> None:  # type: ignore[no-untyped-def]
    def never(host: str, client_id: str, client_secret: str) -> Any:
        raise AssertionError("a dry run signs in as no role")

    env = {**ENV, "PHARMA_GENIE_SPACE_ID": SPACE_ID}
    assert grants.run(make_ctx(env, dry_run=True), make_role_client=never) == 0
    err = capsys.readouterr().err
    assert "+ update permissions on the genie space: CAN_RUN for FIELD_SALES" in err
    assert f"+ genie get-space {SPACE_ID} as " in err


def test_every_object_d_reads_through_is_covered_by_a_schema_grant(  # type: ignore[no-untyped-def]
    make_ctx, dbx, space_files, tmp_path
) -> None:
    """Rule 3: each function or view of D's compiled layer, and each function D
    calls, reads its tables with owner rights under an EXECUTE or SELECT grant."""
    ctx = make_ctx(ENV, workspace=dbx.client())
    kb = load_context(FIXTURES / "manifest.json", DEFAULT_KNOWLEDGE_DIR, FIXTURES)
    compile_all(kb, tmp_path, REPO / "eval/questions/dev.yaml", resources=ctx.resources)
    steps = json.loads((tmp_path / "deploy_plan.json").read_text())["steps"]
    readers = {m.groups() for s in steps if (m := READER.match(s.get("sql", "")))}
    grants.run(ctx, semantic_only=True)
    on_schema = [s.partition(" ON SCHEMA ") for s in dbx.grants_to("FIELD_SALES")]
    need = {"FUNCTION": "EXECUTE", "VIEW": "SELECT"}
    assert len(readers) > 10
    for kind, name in sorted(readers):
        schema = f"{name.rpartition('.')[0]} TO `FIELD_SALES`"
        assert [need[kind] in p for p, _, s in on_schema if s == schema] == [True]
    called = {tool.fq_function for tool in tools.MIRRORED}
    called |= {common.CONTEXT_STORE_FUNCTION, common.JOIN_PATHS_FUNCTION}
    assert called <= {name for kind, name in readers if kind == "FUNCTION"}
