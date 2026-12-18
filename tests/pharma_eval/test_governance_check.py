from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from pharma_eval.agent.config import DEPLOYED_GOVERNANCE_SQL, load_harness_config
from pharma_eval.agent.fakes import FakeSqlBackend
from pharma_eval.tools.preflight import check_databricks_governance
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.governance import (
    GOVERNANCE_SQL,
    REDEPLOY,
    ColumnMask,
    Governance,
    check_governance,
    filters_sql,
    load_deployed_governance,
    masks_sql,
)
from pharma_eval.warehouse.principals import Principal
from pharma_eval.warehouse.sql import QueryResult
from pharma_semantic.databricks import cli as dbx_cli
from pharma_semantic.databricks import deploy
from pharma_semantic.databricks.compile import build_plan
from pharma_semantic.databricks.context import load_context
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.resources import ResourceNames
from pharma_settings.roles import Role

PRINCIPALS = [
    Principal(Role.FIELD_SALES, "pharma-sp-field-sales"),
    Principal(Role.MARKET_ACCESS, "pharma-sp-market-access"),
]
# The rows a live Azure Databricks workspace returned in November 2026, in the
# column order the check selects.
MASK_ROW = [
    "pharma_demo",
    "raw_3p",
    "pathpt_lvl",
    "pat_key",
    "pharma_semantic.tools.gov_mask_pol_phi_02",
]
FILTER_ROW = [
    "pharma_demo",
    "core",
    "ic_goal",
    "pharma_semantic.tools.gov_filter_pol_ic_03",
]
# The columns DESCRIBE TABLE showed for the live information_schema views.
LIVE_COLUMNS = {
    "column_masks": [
        "table_catalog",
        "table_schema",
        "table_name",
        "column_name",
        "mask_name",
        "using_columns",
    ],
    "row_filters": [
        "table_catalog",
        "table_schema",
        "table_name",
        "filter_name",
        "target_columns",
    ],
}


def test_parse_reads_the_repository_source() -> None:
    governance = Governance.load()
    assert governance.masks == (
        ColumnMask(
            "pharma_demo.raw_3p.pathpt_lvl",
            "pat_key",
            "pharma_semantic.tools.gov_mask_pol_phi_02",
        ),
    )
    (row_filter,) = governance.row_filters
    assert row_filter.table == "pharma_demo.core.ic_goal"
    assert row_filter.permitted_roles == {"FIELD_SALES", "COMP_ANALYST"}
    assert governance.row_filter_exclusions() == {
        "ic_goal": frozenset({"MARKET_ACCESS", "SUPPLY_PLANNER"})
    }


def test_parse_takes_roles_from_the_filter_body() -> None:
    text = """
    CREATE OR REPLACE FUNCTION c.s.only_planners()
    RETURN is_account_group_member('SUPPLY_PLANNER');
    ALTER TABLE c.core.plan SET ROW FILTER c.s.only_planners ON ();
    """
    (row_filter,) = Governance.parse(text).row_filters
    assert row_filter.excluded_roles == {"FIELD_SALES", "COMP_ANALYST", "MARKET_ACCESS"}


def _backend(masks: list[list[str]], filters: list[list[str]]) -> FakeSqlBackend:
    def respond(sql: str) -> QueryResult:
        rows = masks if "column_masks" in sql else filters
        return QueryResult(columns=["c"] * 5, rows=rows)

    return FakeSqlBackend(platform=Platform.DATABRICKS, responder=respond)


def test_check_passes_when_everything_is_in_place() -> None:
    backend = _backend([MASK_ROW], [FILTER_ROW])
    check_governance(backend, PRINCIPALS, Governance.load())
    assert "pharma_demo.information_schema.column_masks" in backend.calls[0][1]
    assert "pharma_demo.information_schema.row_filters" in backend.calls[1][1]


def test_databricks_preflight_reads_deployed_policy_as_every_principal(
    tmp_path: Path,
) -> None:
    deployed = tmp_path / "40_governance.sql"
    deployed.write_bytes(GOVERNANCE_SQL.read_bytes())
    backend = _backend([MASK_ROW], [FILTER_ROW])

    check_databricks_governance(backend, iter(PRINCIPALS), deployed)

    assert [call[0] for call in backend.calls] == [
        principal.name for principal in PRINCIPALS for _ in range(2)
    ]


def test_databricks_preflight_rejects_the_wrong_backend(tmp_path: Path) -> None:
    backend = FakeSqlBackend(platform=Platform.SNOWFLAKE)
    with pytest.raises(ConfigError, match="requires a Databricks SQL backend"):
        check_databricks_governance(backend, PRINCIPALS, tmp_path / "unused.sql")
    assert not backend.calls


def test_databricks_preflight_rejects_an_empty_principal_set(tmp_path: Path) -> None:
    backend = _backend([], [])
    with pytest.raises(ConfigError, match="requires at least one principal"):
        check_databricks_governance(backend, [], tmp_path / "unused.sql")
    assert not backend.calls


def test_check_takes_the_union_over_principals() -> None:
    seen: list[str] = []

    class PerPrincipal(FakeSqlBackend):
        def execute(
            self,
            sql: str,
            principal: Principal,
            max_rows: int,
            timeout_s: int,
            *,
            parameters: Mapping[str, object] | None = None,
        ) -> QueryResult:
            seen.append(principal.name)
            self.parameters.append(parameters)
            if principal.role is Role.FIELD_SALES:
                return QueryResult(["c"], [FILTER_ROW] if "row_filters" in sql else [])
            return QueryResult(["c"], [MASK_ROW] if "column_masks" in sql else [])

    check_governance(PerPrincipal(Platform.DATABRICKS), PRINCIPALS, Governance.load())
    assert set(seen) == {p.name for p in PRINCIPALS}


@pytest.mark.parametrize(
    ("masks", "filters", "missing"),
    [
        ([], [FILTER_ROW], "mask pharma_semantic.tools.gov_mask_pol_phi_02"),
        ([MASK_ROW], [], "row filter pharma_semantic.tools.gov_filter_pol_ic_03"),
    ],
)
def test_check_refuses_after_a_reload(
    masks: list[list[str]], filters: list[list[str]], missing: str
) -> None:
    with pytest.raises(ConfigError) as info:
        check_governance(_backend(masks, filters), PRINCIPALS, Governance.load())
    assert missing in str(info.value)
    assert REDEPLOY in str(info.value)


def test_redeploy_hint_is_a_complete_live_metadata_deploy(root: Path) -> None:
    command = re.fullmatch(r"run `(.+)`", REDEPLOY)
    assert command is not None
    argv = shlex.split(re.sub(r"<[^>]+>", "x", command.group(1)))
    assert argv[:2] == ["pharma-dbx", "deploy"]
    args = dbx_cli._parser().parse_args(argv[1:])
    assert (args.plan, args.manifest) == (None, Path("data/manifest.json"))
    assert args.data == Path("data")
    assert (args.profile, args.only, args.dry_run) == ("x", "metadata", False)
    # The hint builds the plan in memory. Build it from the fixture inputs.
    fixtures = root / "tests/pharma_semantic_shared/fixtures"
    ctx = load_context(fixtures / "manifest.json", args.knowledge, fixtures)
    plan = build_plan(ctx, root / args.dev_questions)
    for governance in deploy.GOVERNANCE_CHOICES:
        steps = deploy.select_steps(plan, governance=governance, only=args.only)
        deploy.check_live(steps, deploy.parse_vars(args.var))


def test_check_maps_a_platform_error() -> None:
    backend = FakeSqlBackend(platform=Platform.DATABRICKS, fail_with="no warehouse")
    with pytest.raises(ConfigError, match="could not read Unity Catalog governance"):
        check_governance(backend, PRINCIPALS, Governance.load())


@pytest.mark.parametrize(
    ("view", "sql_for"), [("column_masks", masks_sql), ("row_filters", filters_sql)]
)
def test_queries_name_only_live_columns(
    view: str, sql_for: Callable[[Governance], tuple[str, ...]]
) -> None:
    (sql,) = sql_for(Governance.load())
    selected = sql.split("SELECT ", 1)[1].split(" FROM ", 1)[0]
    names = [name.strip() for name in selected.split(",")]
    filtered = re.findall(r"concat\((\w+), '\.', (\w+)\)", sql)
    assert set(names) <= set(LIVE_COLUMNS[view])
    assert filtered and set(filtered[0]) <= set(LIVE_COLUMNS[view])


def test_harness_names_the_deployed_compile(root: Path) -> None:
    harness = load_harness_config(root / "eval/config/harness.yaml")
    assert harness.governance_sql == DEPLOYED_GOVERNANCE_SQL
    assert Path(harness.governance_sql).parts[0] == "data"
    assert Path(harness.governance_sql).name == GOVERNANCE_SQL.name


def test_deployed_governance_is_read_from_the_given_path(tmp_path: Path) -> None:
    deployed = tmp_path / "40_governance.sql"
    deployed.write_text(GOVERNANCE_SQL.read_text(encoding="utf-8"), encoding="utf-8")
    assert load_deployed_governance(deployed) == Governance.load()


def test_a_missing_deployed_compile_is_an_error_not_the_fixture(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "data" / "40_governance.sql"
    with pytest.raises(ConfigError) as info:
        load_deployed_governance(missing)
    message = str(info.value)
    assert str(missing) in message
    assert "pharma-dbx compile" in message
    assert "governance_sql" in message


def test_deployed_row_filters_must_match_what_the_auditor_scores(
    tmp_path: Path,
) -> None:
    text = GOVERNANCE_SQL.read_text(encoding="utf-8")
    deployed = tmp_path / "40_governance.sql"
    changed = text.replace("'COMP_ANALYST'", "'MARKET_ACCESS'")
    assert changed != text
    deployed.write_text(changed, encoding="utf-8")
    with pytest.raises(ConfigError, match="auditor scores against"):
        load_deployed_governance(deployed)


TWO_CATALOGS = Governance(
    masks=(
        ColumnMask("cat_a.s1.t1", "c1", "fn.tools.m1"),
        ColumnMask("cat_b.s2.t2", "c2", "fn.tools.m2"),
        ColumnMask("cat_a.s3.t3", "c3", "fn.tools.m3"),
    ),
    row_filters=(),
)


def test_each_catalog_gets_its_own_information_schema_query() -> None:
    first, second = masks_sql(TWO_CATALOGS)
    assert "FROM cat_a.information_schema.column_masks" in first
    assert "'s1.t1', 's3.t3'" in first
    assert "cat_b" not in first
    assert "FROM cat_b.information_schema.column_masks" in second
    assert "'s2.t2'" in second
    assert "cat_a" not in second
    assert filters_sql(TWO_CATALOGS) == ()


def test_check_reads_masks_in_every_catalog() -> None:
    def respond(sql: str) -> QueryResult:
        if "cat_b.information_schema" in sql:
            return QueryResult(["c"] * 5, [["cat_b", "s2", "t2", "c2", "fn.tools.m2"]])
        return QueryResult(
            ["c"] * 5,
            [
                ["cat_a", "s1", "t1", "c1", "fn.tools.m1"],
                ["cat_a", "s3", "t3", "c3", "fn.tools.m3"],
            ],
        )

    backend = FakeSqlBackend(platform=Platform.DATABRICKS, responder=respond)
    check_governance(backend, PRINCIPALS[:1], TWO_CATALOGS)
    assert len(backend.calls) == 2

    def only_first(sql: str) -> QueryResult:
        return respond(sql) if "cat_a." in sql else QueryResult(["c"] * 5, [])

    backend = FakeSqlBackend(platform=Platform.DATABRICKS, responder=only_first)
    with pytest.raises(ConfigError, match=r"mask fn\.tools\.m2 on cat_b\.s2\.t2"):
        check_governance(backend, PRINCIPALS[:1], TWO_CATALOGS)


def test_deployed_governance_requires_the_active_catalogs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = {
        "PHARMA_DBX_DATA_CATALOG": "review_data",
        "PHARMA_DBX_SEMANTIC_CATALOG": "review_layer",
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    path = tmp_path / "40_governance.sql"
    default_sql = GOVERNANCE_SQL.read_text()
    path.write_text(default_sql)
    with pytest.raises(ConfigError, match="catalogs"):
        load_deployed_governance(path)

    path.write_text(ResourceNames.from_env(settings).physical(default_sql))
    governance = load_deployed_governance(path)
    assert governance.masks[0].table.startswith("review_data.")
    assert governance.masks[0].function.startswith("review_layer.")
