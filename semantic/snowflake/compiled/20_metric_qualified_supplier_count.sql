-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.QUALIFIED_SUPPLIER_COUNT_ROWS COMMENT = 'Number of qualified suppliers for a material; 1 = single-source risk. Ratified by Supply Planning. Group by material. A count of 1 means single-source.'
AS
SELECT
  sm.supplier_id, sm.material_id, sm.qualified_flg, sm.primary_flg,
  s.supplier_nm, s.country, s.tier,
  m.material_desc, m.material_typ
FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL AS sm
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER AS s ON sm.supplier_id = s.supplier_id
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON sm.material_id = m.material_id;

CREATE OR REPLACE SEMANTIC VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.QUALIFIED_SUPPLIER_COUNT
TABLES (metric_rows AS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.QUALIFIED_SUPPLIER_COUNT_ROWS)
DIMENSIONS (
  metric_rows.material_id AS material_id WITH SYNONYMS = ('Material ID') COMMENT = 'Material ID',
  metric_rows.material AS material_desc WITH SYNONYMS = ('Material') COMMENT = 'Material',
  metric_rows.material_type AS material_typ WITH SYNONYMS = ('Material type') COMMENT = 'Material type',
  metric_rows.supplier_id AS supplier_id WITH SYNONYMS = ('Supplier ID') COMMENT = 'Supplier ID',
  metric_rows.supplier AS supplier_nm WITH SYNONYMS = ('Supplier') COMMENT = 'Supplier',
  metric_rows.supplier_country AS country WITH SYNONYMS = ('Supplier country') COMMENT = 'Supplier country',
  metric_rows.supplier_tier AS tier WITH SYNONYMS = ('Supplier tier') COMMENT = 'Supplier tier',
  metric_rows.primary_flag AS primary_flg WITH SYNONYMS = ('Primary supplier flag') COMMENT = 'Primary supplier flag'
)
METRICS (
  metric_rows.qualified_supplier_count AS SUM(CASE WHEN QUALIFIED_FLG = 'Y' THEN 1 ELSE 0 END) WITH SYNONYMS = ('Qualified supplier count', 'qualified sources', 'number of qualified suppliers') COMMENT = 'Number of qualified suppliers for a material; 1 = single-source risk. Ratified by Supply Planning. Group by material. A count of 1 means single-source.'
)
COMMENT = 'Number of qualified suppliers for a material; 1 = single-source risk. Ratified by Supply Planning. Group by material. A count of 1 means single-source.';
