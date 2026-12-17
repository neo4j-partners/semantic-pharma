-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.TRX_SHARE_BY_MARKET_ROWS COMMENT = 'Brand TRx share within its therapeutic market: brand TRx / TRx of all packs in the brand\'s market definition (BIZ.MKT_DEF_DRIVER). Ratified by Commercial Analytics. Never divide by all products. Ratified by Commercial Analytics. Every prescription row repeats once per brand in its market, so always group or filter by brand. Null means the group holds more than one brand, not zero.'
AS
WITH brand_market AS (
  SELECT DISTINCT d.mkt_def, p.brand_nm AS share_brand
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER AS d
  JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS p ON d.prod_ndc11 = p.prod_ndc11
)
SELECT
  x.wk_end_dt, x.prod_ndc11, x.plan_id, x.chnl_cd, x.prscrbr_me, x.trx_qty,
  x.nrx_qty, p.brand_nm, d.mkt_def, bm.share_brand, pr.terr_id
FROM NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY AS x
JOIN NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER AS d
  ON x.prod_ndc11 = d.prod_ndc11
  AND x.wk_end_dt BETWEEN d.eff_from AND COALESCE(d.eff_to, DATE'9999-12-31')
JOIN brand_market AS bm ON d.mkt_def = bm.mkt_def
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS p ON x.prod_ndc11 = p.prod_ndc11
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER AS pr ON x.prscrbr_me = pr.prscrbr_me;

CREATE OR REPLACE SEMANTIC VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.TRX_SHARE_BY_MARKET
TABLES (metric_rows AS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.TRX_SHARE_BY_MARKET_ROWS)
DIMENSIONS (
  metric_rows.brand AS share_brand WITH SYNONYMS = ('Brand', 'share brand', 'product') COMMENT = 'The brand whose share is measured. Always group or filter by brand.',
  metric_rows.market AS mkt_def WITH SYNONYMS = ('Market', 'market definition', 'category') COMMENT = 'Market',
  metric_rows.week_end_date AS wk_end_dt WITH SYNONYMS = ('Week ending', 'week') COMMENT = 'Week ending',
  metric_rows.month AS DATE_TRUNC('MONTH', wk_end_dt) WITH SYNONYMS = ('Month') COMMENT = 'Month',
  metric_rows.quarter AS CONCAT(YEAR(wk_end_dt), 'Q', QUARTER(wk_end_dt)) WITH SYNONYMS = ('Quarter') COMMENT = 'Quarter',
  metric_rows.channel AS chnl_cd WITH SYNONYMS = ('Channel') COMMENT = 'Channel',
  metric_rows.plan_id AS plan_id WITH SYNONYMS = ('Plan ID') COMMENT = 'Plan ID',
  metric_rows.territory AS terr_id WITH SYNONYMS = ('Territory', 'terr') COMMENT = 'Territory'
)
METRICS (
  metric_rows.trx_share_by_market AS CASE WHEN COUNT(DISTINCT share_brand) = 1 THEN SUM(CASE WHEN brand_nm = share_brand THEN trx_qty ELSE 0 END) / NULLIF(SUM(trx_qty), 0) END WITH SYNONYMS = ('TRx share of market', 'market share', 'share', 'TRx share', 'share of market') COMMENT = 'Brand TRx share within its therapeutic market: brand TRx / TRx of all packs in the brand\'s market definition (BIZ.MKT_DEF_DRIVER). Ratified by Commercial Analytics. Never divide by all products. Ratified by Commercial Analytics. Every prescription row repeats once per brand in its market, so always group or filter by brand. Null means the group holds more than one brand, not zero.'
)
COMMENT = 'Brand TRx share within its therapeutic market: brand TRx / TRx of all packs in the brand\'s market definition (BIZ.MKT_DEF_DRIVER). Ratified by Commercial Analytics. Never divide by all products. Ratified by Commercial Analytics. Every prescription row repeats once per brand in its market, so always group or filter by brand. Null means the group holds more than one brand, not zero.';
