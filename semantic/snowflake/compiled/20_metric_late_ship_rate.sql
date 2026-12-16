-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.LATE_SHIP_RATE_ROWS COMMENT = 'Closed POs shipped after the promised date / closed POs. Ratified by Supply Planning. Ratified by Supply Planning.'
AS
SELECT * FROM (
SELECT
  po.po_id, po.supplier_id, po.material_id, po.order_dt, po.promised_ship_dt,
  po.actual_ship_dt, po.qty, po.status,
  s.supplier_nm, s.country, s.tier, m.material_desc, m.material_typ
FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD AS po
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER AS s ON po.supplier_id = s.supplier_id
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON po.material_id = m.material_id
) AS s
WHERE STATUS = 'CLOSED';

CREATE OR REPLACE SEMANTIC VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.LATE_SHIP_RATE
TABLES (metric_rows AS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.LATE_SHIP_RATE_ROWS)
DIMENSIONS (
  metric_rows.supplier_id AS supplier_id WITH SYNONYMS = ('Supplier ID') COMMENT = 'Supplier ID',
  metric_rows.supplier AS supplier_nm WITH SYNONYMS = ('Supplier', 'vendor') COMMENT = 'Supplier',
  metric_rows.supplier_country AS country WITH SYNONYMS = ('Supplier country') COMMENT = 'Supplier country',
  metric_rows.supplier_tier AS tier WITH SYNONYMS = ('Supplier tier') COMMENT = 'Supplier tier',
  metric_rows.material_id AS material_id WITH SYNONYMS = ('Material ID') COMMENT = 'Material ID',
  metric_rows.material AS material_desc WITH SYNONYMS = ('Material') COMMENT = 'Material',
  metric_rows.material_type AS material_typ WITH SYNONYMS = ('Material type') COMMENT = 'Material type',
  metric_rows.order_month AS DATE_TRUNC('MONTH', order_dt) WITH SYNONYMS = ('Order month') COMMENT = 'Order month',
  metric_rows.promised_ship_date AS promised_ship_dt WITH SYNONYMS = ('Promised ship date') COMMENT = 'Promised ship date'
)
METRICS (
  metric_rows.late_ship_rate AS AVG(CASE WHEN ACTUAL_SHIP_DT > PROMISED_SHIP_DT THEN 1.0 ELSE 0 END) WITH SYNONYMS = ('Late ship rate', 'late shipment rate', 'supplier lateness', 'OTD miss rate') COMMENT = 'Closed POs shipped after the promised date / closed POs. Ratified by Supply Planning. Ratified by Supply Planning.'
)
COMMENT = 'Closed POs shipped after the promised date / closed POs. Ratified by Supply Planning. Ratified by Supply Planning.';
