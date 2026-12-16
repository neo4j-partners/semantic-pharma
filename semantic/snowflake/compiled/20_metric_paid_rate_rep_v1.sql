-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PAID_RATE_REP_V1_ROWS COMMENT = 'Legacy Rep Report variant of paid rate: paid / all claim lines, so reversals count as not paid. NOT ratified; differs from paid_rate by ~1-2 points. Unratified by Field Operations. Variant of paid_rate. Unratified. It counts reversals in the denominator. Use paid_rate for reported numbers.'
AS
SELECT
  c.clm_id, c.clm_dt, c.prod_ndc11, c.plan_id, c.adj_stat, c.rej_rsn_cd,
  c.abndn_flg, c.sec_pyr_flg, c.pat_typ,
  p.brand_nm, p.pack_desc, p.co_flg,
  s.plan_nm, s.payer_nm, s.pbm_nm, s.chnl_cd,
  r.rej_desc, r.rej_grp
FROM NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ AS c
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS p ON c.prod_ndc11 = p.prod_ndc11
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE AS s ON c.plan_id = s.plan_id
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE AS r ON c.rej_rsn_cd = r.rej_rsn_cd;

CREATE OR REPLACE SEMANTIC VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PAID_RATE_REP_V1
TABLES (metric_rows AS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PAID_RATE_REP_V1_ROWS)
DIMENSIONS (
  metric_rows.claim_date AS clm_dt WITH SYNONYMS = ('Claim date') COMMENT = 'Claim date',
  metric_rows.claim_month AS DATE_TRUNC('MONTH', clm_dt) WITH SYNONYMS = ('Claim month', 'month') COMMENT = 'Claim month',
  metric_rows.claim_quarter AS CONCAT(YEAR(clm_dt), 'Q', QUARTER(clm_dt)) WITH SYNONYMS = ('Claim quarter', 'quarter') COMMENT = 'Claim quarter',
  metric_rows.brand AS brand_nm WITH SYNONYMS = ('Brand', 'product', 'drug') COMMENT = 'Brand',
  metric_rows.pack AS pack_desc WITH SYNONYMS = ('Pack') COMMENT = 'Pack',
  metric_rows.ndc11 AS prod_ndc11 WITH SYNONYMS = ('NDC11', 'NDC') COMMENT = 'NDC11',
  metric_rows.plan_id AS plan_id WITH SYNONYMS = ('Plan ID') COMMENT = 'Plan ID',
  metric_rows.plan_name AS plan_nm WITH SYNONYMS = ('Plan', 'health plan') COMMENT = 'Plan',
  metric_rows.payer AS payer_nm WITH SYNONYMS = ('Payer', 'payor', 'insurer') COMMENT = 'Payer',
  metric_rows.pbm AS pbm_nm WITH SYNONYMS = ('PBM', 'pharmacy benefit manager') COMMENT = 'PBM',
  metric_rows.channel AS chnl_cd WITH SYNONYMS = ('Channel', 'book of business', 'line of business') COMMENT = 'Channel',
  metric_rows.adjudication_status AS adj_stat WITH SYNONYMS = ('Adjudication status') COMMENT = 'P paid, R rejected, V reversed.',
  metric_rows.reject_code AS rej_rsn_cd WITH SYNONYMS = ('Reject code') COMMENT = 'Reject code',
  metric_rows.reject_group AS rej_grp WITH SYNONYMS = ('Reject group', 'rejection category') COMMENT = 'Reject group'
)
METRICS (
  metric_rows.paid_rate_rep_v1 AS SUM(CASE WHEN ADJ_STAT = 'P' THEN 1 ELSE 0 END) / COUNT(*) WITH SYNONYMS = ('Paid rate (unratified rep report v1)') COMMENT = 'Legacy Rep Report variant of paid rate: paid / all claim lines, so reversals count as not paid. NOT ratified; differs from paid_rate by ~1-2 points. Unratified by Field Operations. Variant of paid_rate. Unratified. It counts reversals in the denominator. Use paid_rate for reported numbers.'
)
COMMENT = 'Legacy Rep Report variant of paid rate: paid / all claim lines, so reversals count as not paid. NOT ratified; differs from paid_rate by ~1-2 points. Unratified by Field Operations. Variant of paid_rate. Unratified. It counts reversals in the denominator. Use paid_rate for reported numbers.';
