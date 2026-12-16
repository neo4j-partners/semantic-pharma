-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CALL_PLAN_ADHERENCE_ROWS COMMENT = 'Actual calls / planned calls in the quarter, per rep. Ratified by Field Operations. Group by rep and fiscal quarter.'
AS
SELECT u.rep_id, u.fqtr, u.prscrbr_me, u.plan_calls, u.call_id,
  r.rep_nm, r.team, r.terr_id, r.district_id
FROM (
  SELECT rep_id, fqtr, prscrbr_me, plan_calls, NULL AS call_id
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN
  UNION ALL
  SELECT rep_id, CONCAT(YEAR(call_dt), 'Q', QUARTER(call_dt)) AS fqtr, prscrbr_me, NULL AS plan_calls,
    call_id
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT
) AS u
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.REP_ROSTER AS r ON u.rep_id = r.rep_id;

CREATE OR REPLACE SEMANTIC VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CALL_PLAN_ADHERENCE
TABLES (metric_rows AS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CALL_PLAN_ADHERENCE_ROWS)
DIMENSIONS (
  metric_rows.rep_id AS rep_id WITH SYNONYMS = ('Rep ID') COMMENT = 'Rep ID',
  metric_rows.rep_name AS rep_nm WITH SYNONYMS = ('Rep', 'sales rep') COMMENT = 'Rep',
  metric_rows.team AS team WITH SYNONYMS = ('Team') COMMENT = 'Team',
  metric_rows.territory AS terr_id WITH SYNONYMS = ('Territory') COMMENT = 'Territory',
  metric_rows.district AS district_id WITH SYNONYMS = ('District') COMMENT = 'District',
  metric_rows.fiscal_quarter AS fqtr WITH SYNONYMS = ('Fiscal quarter', 'quarter') COMMENT = 'Fiscal quarter'
)
METRICS (
  metric_rows.call_plan_adherence AS COUNT(CALL_ID) / NULLIF(SUM(PLAN_CALLS), 0) WITH SYNONYMS = ('Call plan adherence', 'plan adherence', 'call attainment', 'reach vs plan') COMMENT = 'Actual calls / planned calls in the quarter, per rep. Ratified by Field Operations. Group by rep and fiscal quarter.'
)
COMMENT = 'Actual calls / planned calls in the quarter, per rep. Ratified by Field Operations. Group by rep and fiscal quarter.';
