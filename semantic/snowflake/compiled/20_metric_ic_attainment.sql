-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.IC_ATTAINMENT_ROWS COMMENT = 'Paced IC attainment QTD: rep territory TRx for the goal brand since quarter start / (quarterly TRX_GOAL x elapsed weeks / 13). Ratified by Finance. Ratified by Finance. Group by rep, goal brand and fiscal quarter. Elapsed weeks are the weeks with data in the quarter. Null means the group spans more than one rep, goal brand or fiscal quarter, not zero.'
AS
SELECT
  g.rep_id, g.brand_nm AS goal_brand, g.fqtr, g.trx_goal,
  r.rep_nm, r.team, r.terr_id AS rep_terr_id, r.district_id,
  x.wk_end_dt, x.trx_qty
FROM NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL AS g
JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.REP_ROSTER AS r ON g.rep_id = r.rep_id
LEFT JOIN (
  SELECT pr.prscrbr_me, pr.terr_id, t.district_id
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER AS pr
  LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.TERRITORY AS t ON pr.terr_id = t.terr_id
) AS pr
  ON (r.team IN ('TEAL', 'CORAL') AND pr.terr_id = r.terr_id)
  OR (r.team = 'INDIGO' AND pr.district_id = r.district_id)
LEFT JOIN (
  SELECT rx.prscrbr_me, rx.wk_end_dt, rx.trx_qty, p.brand_nm
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY AS rx
  JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS p ON rx.prod_ndc11 = p.prod_ndc11
) AS x
  ON x.prscrbr_me = pr.prscrbr_me
  AND x.brand_nm = g.brand_nm
  AND CONCAT(YEAR(x.wk_end_dt), 'Q', QUARTER(x.wk_end_dt)) = g.fqtr;

CREATE OR REPLACE SEMANTIC VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.IC_ATTAINMENT
TABLES (metric_rows AS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.IC_ATTAINMENT_ROWS)
DIMENSIONS (
  metric_rows.rep_id AS rep_id WITH SYNONYMS = ('Rep ID') COMMENT = 'Rep ID',
  metric_rows.rep_name AS rep_nm WITH SYNONYMS = ('Rep', 'sales rep', 'representative') COMMENT = 'Rep',
  metric_rows.team AS team WITH SYNONYMS = ('Team', 'sales team') COMMENT = 'Team',
  metric_rows.territory AS rep_terr_id WITH SYNONYMS = ('Rep territory') COMMENT = 'Rep territory',
  metric_rows.district AS district_id WITH SYNONYMS = ('District') COMMENT = 'District',
  metric_rows.brand AS goal_brand WITH SYNONYMS = ('Goal brand', 'brand') COMMENT = 'Goal brand',
  metric_rows.fiscal_quarter AS fqtr WITH SYNONYMS = ('Fiscal quarter', 'quarter') COMMENT = 'Fiscal quarter'
)
METRICS (
  metric_rows.ic_attainment AS CASE WHEN COUNT(DISTINCT rep_id) = 1 AND COUNT(DISTINCT goal_brand) = 1 AND COUNT(DISTINCT fqtr) = 1 THEN SUM(trx_qty) / (MAX(trx_goal) * COUNT(DISTINCT wk_end_dt) / 13) END WITH SYNONYMS = ('IC attainment (paced, QTD)', 'attainment', 'goal attainment', 'quota attainment', 'IC attainment', 'percent to goal') COMMENT = 'Paced IC attainment QTD: rep territory TRx for the goal brand since quarter start / (quarterly TRX_GOAL x elapsed weeks / 13). Ratified by Finance. Ratified by Finance. Group by rep, goal brand and fiscal quarter. Elapsed weeks are the weeks with data in the quarter. Null means the group spans more than one rep, goal brand or fiscal quarter, not zero.'
)
COMMENT = 'Paced IC attainment QTD: rep territory TRx for the goal brand since quarter start / (quarterly TRX_GOAL x elapsed weeks / 13). Ratified by Finance. Ratified by Finance. Group by rep, goal brand and fiscal quarter. Elapsed weeks are the weeks with data in the quarter. Null means the group spans more than one rep, goal brand or fiscal quarter, not zero.';
