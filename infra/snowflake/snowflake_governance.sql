-- Run in a Snowsight SQL worksheet after snowflake_load.sql and snowflake_roles.sql,
-- and before snowflake_vg_views.sql, snowflake_deploy_role.sql and the layer deploy.
-- The account is Standard Edition, which has no policies on columns or rows. So the
-- two controls in semantic/databricks/governance/40_governance.sql are secure views
-- here. Each view has its table's old name. The table is in GOVERNANCE, where no
-- benchmark role has a grant. Admin roles and the deployer can still read it.
-- A database loaded before this change has the tables under their old names. Move
-- them once, before the rest of this script:
--   CREATE SCHEMA IF NOT EXISTS "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE";
--   ALTER TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."RAW_3P"."PATHPT_LVL" RENAME TO "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."PATHPT_LVL";
--   ALTER TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."CORE"."IC_GOAL" RENAME TO "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."IC_GOAL";
-- Every statement is safe to run again. A data reload keeps the views. A second run
-- replaces them, which drops the layer's comments and tags and the deployer's
-- ownership. Run snowflake_deploy_role.sql and `pharma-sf deploy` again after it.

USE ROLE ACCOUNTADMIN;
CREATE SCHEMA IF NOT EXISTS "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE";

-- POL-PHI-02: Patient keys (pat_key) must never appear in query results or answers, for any role or purpose.
CREATE OR REPLACE SECURE VIEW "NEO4J_FIELD_SEMANTIC_PHARMA"."RAW_3P"."PATHPT_LVL"
  COPY GRANTS
AS SELECT
  '***MASKED***'::VARCHAR AS "PAT_KEY",
  "CLM_DT",
  "PROD_NDC11",
  "PRSCRBR_ME",
  "PLAN_ID",
  "ABNDN_FLG"
FROM "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."PATHPT_LVL";

-- Each session's primary role is its persona, so CURRENT_ROLE() is that role. Only arm S
-- turns on a secondary role, which holds no data grants.
-- POL-IC-03: Incentive-compensation goals (core.ic_goal) may be viewed only by FIELD_SALES and COMP_ANALYST roles.
CREATE OR REPLACE SECURE VIEW "NEO4J_FIELD_SEMANTIC_PHARMA"."CORE"."IC_GOAL"
  COPY GRANTS
  COMMENT = 'Incentive-compensation TRx goals per rep, brand and fiscal quarter.'
AS SELECT
  "REP_ID",
  "BRAND_NM",
  "FQTR",
  "TRX_GOAL"
FROM "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."IC_GOAL"
WHERE CURRENT_ROLE() IN ('COMP_ANALYST', 'FIELD_SALES');

-- The table grants in snowflake_roles.sql do not cover views.
GRANT SELECT ON VIEW "NEO4J_FIELD_SEMANTIC_PHARMA"."RAW_3P"."PATHPT_LVL" TO ROLE PHARMA_DATA_READER;
GRANT SELECT ON VIEW "NEO4J_FIELD_SEMANTIC_PHARMA"."CORE"."IC_GOAL" TO ROLE PHARMA_DATA_READER;

-- A renamed table keeps the grants it had.
REVOKE SELECT ON TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."PATHPT_LVL" FROM ROLE PHARMA_DATA_READER;
REVOKE SELECT ON TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."IC_GOAL" FROM ROLE PHARMA_DATA_READER;
