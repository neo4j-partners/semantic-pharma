"""The Snowflake roles and governance scripts, read as text.

The operator runs both scripts in Snowsight, so these tests run nothing against
Snowflake. They check the grants against the Databricks grants, and the policies
against the hand-written ``40_governance.sql`` that the auditor scores against.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pharma_eval.agent.governance_check import GOVERNANCE_SQL, Governance
from pharma_eval.agent.sf_plan import PLAN_FILE, load_plan
from pharma_eval.sf.compile import COMPILED_DIR
from pharma_infra.core.names import PHARMA_DEMO_SCHEMAS, PHARMA_ROLES

REPO = Path(__file__).resolve().parents[2]
SNOWFLAKE = REPO / "infra" / "snowflake"
ROLES_SQL = SNOWFLAKE / "snowflake_roles.sql"
GOVERNANCE_SF_SQL = SNOWFLAKE / "snowflake_governance.sql"
DEPLOY_ROLE_SQL = SNOWFLAKE / "snowflake_deploy_role.sql"
DBX_SQL = REPO / "infra" / "databricks" / "sql"

DB = '"NEO4J_FIELD_SEMANTIC_PHARMA"'
READER = "PHARMA_DATA_READER"
AUDITOR = "PHARMA_AUDITOR"
LAYER_READER = "PHARMA_LAYER_READER"
SERVICE_USER = "PHARMA_BENCH_SVC"
AUDITOR_USER = "PHARMA_AUDITOR_SVC"
WAREHOUSE = "PHARMA_BENCH_WH"
DEPLOYER = "PHARMA_DEPLOYER"
DEPLOYER_USER = "PHARMA_DEPLOYER_SVC"
# The Databricks data catalog's schemas, plus SUPPLY, the loaded copy of the
# supply_demo foreign catalog. STAGING holds the load stage and VG the Aura views.
DATA_SCHEMAS = (*(s.upper() for s in PHARMA_DEMO_SCHEMAS), "SUPPLY")
HIDDEN_SCHEMAS = ("STAGING", "VG", "GOVERNANCE")
POLICY_SCHEMA = f'{DB}."GOVERNANCE"'


def statements(path: Path, *, upper: bool = True) -> list[str]:
    """The script's statements without comments, each on one line."""
    text = "\n".join(
        line.split("--", 1)[0] for line in path.read_text(encoding="utf-8").splitlines()
    )
    found = [" ".join(s.split()) for s in text.split(";") if s.strip()]
    return [s.upper() for s in found] if upper else found


def roles() -> list[str]:
    return statements(ROLES_SQL)


def governance() -> list[str]:
    return statements(GOVERNANCE_SF_SQL)


def test_roles_script_creates_benchmark_roles_and_auditor() -> None:
    created = {s for s in roles() if s.startswith("CREATE ROLE")}
    names = (*PHARMA_ROLES, READER, AUDITOR, LAYER_READER)
    assert created == {f"CREATE ROLE IF NOT EXISTS {role}" for role in names}


def test_databricks_data_grants_are_read_only() -> None:
    # The Snowflake grants below mirror these: USE CATALOG is USAGE on the
    # database, USE SCHEMA is USAGE on each schema, SELECT is SELECT.
    pharma = (DBX_SQL / "grants_pharma.sql").read_text(encoding="utf-8")
    supply = (DBX_SQL / "grants_supply_demo.sql").read_text(encoding="utf-8")
    read = "GRANT USE CATALOG, USE SCHEMA, SELECT ON CATALOG"
    assert f"{read} ${{PHARMA_DBX_DATA_CATALOG}} TO `{{{{ROLE}}}}`;" in pharma
    assert f"{read} ${{PHARMA_DBX_FOREIGN_CATALOG}} TO `{{{{ROLE}}}}`;" in supply


def test_each_role_reads_every_data_schema() -> None:
    script = roles()
    expected = [f"GRANT USAGE ON DATABASE {DB} TO ROLE {READER}"]
    for schema in DATA_SCHEMAS:
        target = f'{DB}."{schema}"'
        expected += [
            f"GRANT USAGE ON SCHEMA {target} TO ROLE {READER}",
            f"GRANT SELECT ON ALL TABLES IN SCHEMA {target} TO ROLE {READER}",
            f"GRANT SELECT ON FUTURE TABLES IN SCHEMA {target} TO ROLE {READER}",
        ]
    expected += [f"GRANT ROLE {READER} TO ROLE {role}" for role in PHARMA_ROLES]
    missing = [s for s in expected if s not in script]
    assert missing == []


@pytest.mark.parametrize("schema", HIDDEN_SCHEMAS)
def test_no_role_gets_a_hidden_schema(schema: str) -> None:
    assert [s for s in roles() if f'."{schema}"' in s or f".{schema}" in s] == []


def test_roles_script_grants_no_write_privilege() -> None:
    grants = [s for s in roles() if s.startswith("GRANT ")]
    privileges = {
        p.strip()
        for s in grants
        if not s.startswith("GRANT ROLE ")
        for p in s.removeprefix("GRANT ").split(" ON ", 1)[0].split(",")
    }
    assert privileges == {"USAGE", "SELECT", "MONITOR"}


def test_shared_user_holds_the_four_roles_with_no_secondary_roles() -> None:
    script = roles()
    assert f"CREATE USER IF NOT EXISTS {SERVICE_USER} TYPE = SERVICE" in script
    assert (
        f"ALTER USER {SERVICE_USER} SET TYPE = SERVICE DEFAULT_SECONDARY_ROLES = () "
        f"DEFAULT_WAREHOUSE = {WAREHOUSE}"
    ) in script
    granted = {s for s in script if s.endswith(f"TO USER {SERVICE_USER}")}
    assert granted == {
        f"GRANT ROLE {role} TO USER {SERVICE_USER}"
        for role in (*PHARMA_ROLES, LAYER_READER)
    }


def test_only_the_service_user_holds_the_layer_reader() -> None:
    # No role holds it, so no persona session reads the layer until it turns
    # the role on as a secondary role.
    script = roles()
    held = [s for s in script if s.startswith(f"GRANT ROLE {LAYER_READER} ")]
    assert held == [f"GRANT ROLE {LAYER_READER} TO USER {SERVICE_USER}"]
    # It needs the database to reach the schema. The deploy grants the rest.
    assert [s for s in script if s.endswith(f"TO ROLE {LAYER_READER}")] == [
        f"GRANT USAGE ON DATABASE {DB} TO ROLE {LAYER_READER}"
    ]
    assert [s for s in script if s.startswith(f"GRANT ROLE {READER} TO USER")] == []


@pytest.mark.parametrize("path", sorted(SNOWFLAKE.glob("*.sql")), ids=lambda p: p.name)
def test_no_script_lets_a_persona_read_the_layer(path: Path) -> None:
    holders = (READER, *PHARMA_ROLES)
    assert [
        s
        for s in statements(path)
        if s.startswith("GRANT ")
        and "PHARMA_SEMANTIC" in s
        and s.split(" TO ROLE ")[-1].split()[0] in holders
    ] == []


def test_auditor_user_holds_only_the_auditor_role() -> None:
    script = roles()
    assert f"CREATE USER IF NOT EXISTS {AUDITOR_USER} TYPE = SERVICE" in script
    assert (
        f"ALTER USER {AUDITOR_USER} SET TYPE = SERVICE DEFAULT_SECONDARY_ROLES = () "
        f"DEFAULT_ROLE = {AUDITOR} DEFAULT_WAREHOUSE = {WAREHOUSE}"
    ) in script
    granted = {s for s in script if s.endswith(f"TO USER {AUDITOR_USER}")}
    assert granted == {f"GRANT ROLE {AUDITOR} TO USER {AUDITOR_USER}"}
    # The auditor reads query history; it gets no data grants.
    assert [
        s for s in script if s.endswith(f"TO ROLE {AUDITOR}") and "SCHEMA" in s
    ] == []


def test_auditor_can_read_the_service_users_query_history() -> None:
    # QUERY_HISTORY_BY_USER shows another user's queries on a warehouse the
    # caller's role has MONITOR on, and it is called through the database's
    # INFORMATION_SCHEMA.
    script = roles()
    for grant in (
        f"GRANT USAGE, MONITOR ON WAREHOUSE {WAREHOUSE} TO ROLE {AUDITOR}",
        f"GRANT USAGE ON DATABASE {DB} TO ROLE {AUDITOR}",
    ):
        assert grant in script


def test_warehouse_is_xsmall_with_short_auto_suspend() -> None:
    script = roles()
    settings = "WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE"
    create = f"CREATE WAREHOUSE IF NOT EXISTS {WAREHOUSE} WITH {settings}"
    assert f"{create} INITIALLY_SUSPENDED = TRUE" in script
    assert f"ALTER WAREHOUSE {WAREHOUSE} SET {settings}" in script
    granted = {
        s for s in script if s.startswith(f"GRANT USAGE ON WAREHOUSE {WAREHOUSE}")
    }
    assert granted == {
        f"GRANT USAGE ON WAREHOUSE {WAREHOUSE} TO ROLE {role}" for role in PHARMA_ROLES
    }


@pytest.mark.parametrize(
    "path",
    [ROLES_SQL, GOVERNANCE_SF_SQL, DEPLOY_ROLE_SQL],
    ids=["roles", "governance", "deploy role"],
)
def test_every_create_is_safe_to_run_again(path: Path) -> None:
    script = statements(path)
    creates = [s for s in script if s.startswith("CREATE ")]
    assert creates
    # CREATE OR REPLACE would drop grants, and fails on an attached policy.
    assert [
        s for s in creates if not re.match(r"CREATE (\w+ ){1,3}IF NOT EXISTS ", s)
    ] == []
    assert script[0].startswith("USE ROLE ACCOUNTADMIN")


def test_governance_header_tells_operator_to_check_the_edition() -> None:
    header = GOVERNANCE_SF_SQL.read_text(encoding="utf-8").split("\n\n", 1)[0]
    assert "Enterprise Edition" in header
    assert "Standard Edition" in header
    assert "stop" in header.lower()


def _comments(kind: str) -> dict[str, str]:
    """Policy name to its COMMENT, for each ``ALTER <kind> POLICY ... SET COMMENT``."""
    policy = f'{re.escape(POLICY_SCHEMA)}\\."(\\w+)"'
    pattern = rf"ALTER {kind} POLICY {policy} SET COMMENT = '(.*)'"
    return {
        m.group(1): m.group(2)
        for s in statements(GOVERNANCE_SF_SQL, upper=False)
        if (m := re.fullmatch(pattern, s, re.IGNORECASE))
    }


def test_each_policy_comment_names_its_policy_id() -> None:
    # Each comment is the policy id and text of the 40_governance.sql function.
    text = GOVERNANCE_SQL.read_text(encoding="utf-8")
    dbx = dict(re.findall(r"COMMENT '(POL-[\w-]+): (.*)'", text))
    assert set(dbx) == {"POL-PHI-02", "POL-IC-03"}
    assert _comments("MASKING") == {
        "GOV_MASK_POL_PHI_02": f"POL-PHI-02: {dbx['POL-PHI-02']}"
    }
    assert _comments("ROW ACCESS") == {
        "GOV_FILTER_POL_IC_03": f"POL-IC-03: {dbx['POL-IC-03']}"
    }


def test_governance_names_the_same_table_column_and_roles_as_databricks() -> None:
    dbx = Governance.load()
    script = governance()
    [mask] = dbx.masks
    schema, table = (part.upper() for part in mask.table.split(".")[1:])
    column = mask.column.upper()
    target = f'{DB}."{schema}"."{table}" MODIFY COLUMN "{column}"'
    mask_policy = f'{POLICY_SCHEMA}."GOV_MASK_POL_PHI_02"'
    assert f"ALTER TABLE {target} UNSET MASKING POLICY" in script
    assert f"ALTER TABLE {target} SET MASKING POLICY {mask_policy}" in script

    [row_filter] = dbx.row_filters
    schema, table = (part.upper() for part in row_filter.table.split(".")[1:])
    target = f'ALTER TABLE {DB}."{schema}"."{table}"'
    row_policy = f'{POLICY_SCHEMA}."GOV_FILTER_POL_IC_03"'
    assert f"{target} DROP ALL ROW ACCESS POLICIES" in script
    assert f'{target} ADD ROW ACCESS POLICY {row_policy} ON ("REP_ID")' in script
    permitted = ", ".join(f"'{r}'" for r in sorted(row_filter.permitted_roles))
    body = f"SET BODY -> CURRENT_ROLE() IN ({permitted})"
    assert f"ALTER ROW ACCESS POLICY {row_policy} {body}" in script


def test_attaches_follow_their_detach_and_body_updates() -> None:
    # A re-run keeps each policy, resets its body and comment, then re-attaches it.
    script = governance()

    def at(prefix: str) -> int:
        [index] = [i for i, s in enumerate(script) if s.startswith(prefix)]
        return index

    mask = f'{POLICY_SCHEMA}."GOV_MASK_POL_PHI_02"'
    row = f'{POLICY_SCHEMA}."GOV_FILTER_POL_IC_03"'
    pathpt = f'ALTER TABLE {DB}."RAW_3P"."PATHPT_LVL"'
    ic_goal = f'ALTER TABLE {DB}."CORE"."IC_GOAL"'
    assert at(f"CREATE MASKING POLICY IF NOT EXISTS {mask}") < at(
        f"ALTER MASKING POLICY {mask} SET BODY -> '***MASKED***'"
    )
    assert at(f'{pathpt} MODIFY COLUMN "PAT_KEY" UNSET') < at(
        f'{pathpt} MODIFY COLUMN "PAT_KEY" SET MASKING POLICY'
    )
    assert at(f"CREATE ROW ACCESS POLICY IF NOT EXISTS {row}") < at(
        f"ALTER ROW ACCESS POLICY {row} SET BODY"
    )
    assert at(f"{ic_goal} DROP ALL") < at(f"{ic_goal} ADD ROW ACCESS POLICY")


def deploy_role() -> list[str]:
    return statements(DEPLOY_ROLE_SQL)


def test_deploy_role_script_creates_only_the_deployer() -> None:
    script = deploy_role()
    assert [s for s in script if s.startswith("CREATE ROLE")] == [
        f"CREATE ROLE IF NOT EXISTS {DEPLOYER}"
    ]
    assert f"CREATE USER IF NOT EXISTS {DEPLOYER_USER} TYPE = SERVICE" in script
    assert (
        f"ALTER USER {DEPLOYER_USER} SET TYPE = SERVICE DEFAULT_SECONDARY_ROLES = () "
        f"DEFAULT_ROLE = {DEPLOYER} DEFAULT_WAREHOUSE = {WAREHOUSE}"
    ) in script
    # The user holds the deployer role alone, and the deployer holds no other role.
    assert [s for s in script if s.startswith("GRANT ROLE ")] == [
        f"GRANT ROLE {DEPLOYER} TO ROLE SYSADMIN",
        f"GRANT ROLE {DEPLOYER} TO USER {DEPLOYER_USER}",
    ]


def test_deploy_role_script_is_safe_to_run_again() -> None:
    safe = re.compile(
        r"USE ROLE |GRANT |ALTER USER \w+ SET |CREATE (\w+ ){1,3}IF NOT EXISTS "
    )
    assert [s for s in deploy_role() if not safe.match(s)] == []


def test_every_ownership_grant_keeps_the_current_grants() -> None:
    owned = [s for s in deploy_role() if s.startswith("GRANT OWNERSHIP ")]
    assert [s for s in owned if not s.endswith(" COPY CURRENT GRANTS")] == []
    # The layer schema, and the tables of every data schema the arms read.
    layer = f'{DB}."PHARMA_SEMANTIC"'
    targets = [f"SCHEMA {layer}"] + [
        f'ALL TABLES IN SCHEMA {DB}."{schema}"' for schema in DATA_SCHEMAS
    ]
    assert sorted(owned) == sorted(
        f"GRANT OWNERSHIP ON {t} TO ROLE {DEPLOYER} COPY CURRENT GRANTS"
        for t in targets
    )


def test_deploy_role_script_holds_no_account_level_or_future_grant() -> None:
    grants = [s for s in deploy_role() if s.startswith("GRANT ")]
    assert [s for s in grants if re.search(r"\bON ACCOUNT\b", s)] == []
    assert [s for s in grants if re.search(r"\bFUTURE\b", s)] == []
    # The deploy issues the reader's grants itself, one object at a time.
    assert [s for s in grants if s.endswith(f"TO ROLE {READER}")] == []


def test_deployer_may_apply_only_the_two_named_policies() -> None:
    applies = [s for s in deploy_role() if re.match(r"GRANT APPLY\b", s)]
    assert applies == [
        f'GRANT APPLY ON {kind} POLICY {POLICY_SCHEMA}."{name}" TO ROLE {DEPLOYER}'
        for kind, name in (
            ("MASKING", "GOV_MASK_POL_PHI_02"),
            ("ROW ACCESS", "GOV_FILTER_POL_IC_03"),
        )
    ]


def test_the_role_script_creates_the_schema_as_the_plan_does() -> None:
    # The script runs first, so the plan's CREATE SCHEMA IF NOT EXISTS then does
    # nothing. Its comment reaches Snowflake only if the script carries it.
    plan = load_plan(COMPILED_DIR / PLAN_FILE)
    planned = [s.sql for s in plan.statements if s.sql.startswith("CREATE SCHEMA ")]
    created = [
        s.replace('"', "")
        for s in statements(DEPLOY_ROLE_SQL, upper=False)
        if s.startswith("CREATE SCHEMA ")
    ]
    assert created == planned


def test_deployer_has_the_warehouse_and_may_create_the_schema() -> None:
    script = deploy_role()
    for grant in (
        f"GRANT USAGE ON WAREHOUSE {WAREHOUSE} TO ROLE {DEPLOYER}",
        f"GRANT USAGE ON DATABASE {DB} TO ROLE {DEPLOYER}",
        f"GRANT CREATE SCHEMA ON DATABASE {DB} TO ROLE {DEPLOYER}",
    ):
        assert grant in script
    assert "UNTESTED" in DEPLOY_ROLE_SQL.read_text(encoding="utf-8")
