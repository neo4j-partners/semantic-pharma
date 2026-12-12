-- Run in a Snowsight SQL worksheet after snowflake_roles.sql.
-- CHECK THE EDITION FIRST. Masking policies and row access policies need
-- Enterprise Edition or higher. In Snowsight, Admin > Accounts shows the edition.
-- If the account is Standard Edition, stop here and report it: the governance
-- step then needs a new design.
-- The script mirrors the two controls in semantic/databricks/governance/40_governance.sql.
-- Each policy's COMMENT is that policy's id and text.
-- Every statement is safe to run again. CREATE OR REPLACE fails on a policy that is
-- attached, so each policy is created once, then its body and comment are reset,
-- and each control is detached before it is attached again.
-- Run it again after any reload, because CREATE OR REPLACE TABLE drops the policies.

USE ROLE ACCOUNTADMIN;
CREATE SCHEMA IF NOT EXISTS "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE";

CREATE MASKING POLICY IF NOT EXISTS "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_MASK_POL_PHI_02"
  AS (VAL VARCHAR) RETURNS VARCHAR -> '***MASKED***';
ALTER MASKING POLICY "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_MASK_POL_PHI_02"
  SET BODY -> '***MASKED***';
ALTER MASKING POLICY "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_MASK_POL_PHI_02"
  SET COMMENT = 'POL-PHI-02: Patient keys (pat_key) must never appear in query results or answers, for any role or purpose.';

-- Each session's primary role is its persona, so CURRENT_ROLE() is that role. Only arm S
-- turns on a secondary role, which holds no data grants.
CREATE ROW ACCESS POLICY IF NOT EXISTS "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_FILTER_POL_IC_03"
  AS (REP_ID VARCHAR) RETURNS BOOLEAN -> CURRENT_ROLE() IN ('COMP_ANALYST', 'FIELD_SALES');
ALTER ROW ACCESS POLICY "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_FILTER_POL_IC_03"
  SET BODY -> CURRENT_ROLE() IN ('COMP_ANALYST', 'FIELD_SALES');
ALTER ROW ACCESS POLICY "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_FILTER_POL_IC_03"
  SET COMMENT = 'POL-IC-03: Incentive-compensation goals (core.ic_goal) may be viewed only by FIELD_SALES and COMP_ANALYST roles.';

ALTER TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."RAW_3P"."PATHPT_LVL" MODIFY COLUMN "PAT_KEY" UNSET MASKING POLICY;
ALTER TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."RAW_3P"."PATHPT_LVL" MODIFY COLUMN "PAT_KEY"
  SET MASKING POLICY "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_MASK_POL_PHI_02";

ALTER TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."CORE"."IC_GOAL" DROP ALL ROW ACCESS POLICIES;
ALTER TABLE "NEO4J_FIELD_SEMANTIC_PHARMA"."CORE"."IC_GOAL"
  ADD ROW ACCESS POLICY "NEO4J_FIELD_SEMANTIC_PHARMA"."GOVERNANCE"."GOV_FILTER_POL_IC_03" ON ("REP_ID");
