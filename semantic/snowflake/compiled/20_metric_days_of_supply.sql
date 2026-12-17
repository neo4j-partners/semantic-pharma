-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.DAYS_OF_SUPPLY_ROWS COMMENT = 'Latest on-hand units / average daily units shipped from that DC over the last 28 days. Ratified by Supply Planning. Group by DC and material. Null means the group spans more than one DC or material, not zero. On hand is the latest snapshot. Demand is wholesaler shipments in the 28 days to 2026-09-30.'
AS
SELECT u.dc_id, u.material_id, u.on_hand_units, u.safety_stock_units, u.units,
  d.dc_nm, d.region, m.material_desc, m.material_typ
FROM (
  SELECT i.dc_id, i.material_id, i.on_hand_units, i.safety_stock_units,
    NULL AS units
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV AS i
  WHERE i.snapshot_dt = (SELECT MAX(snapshot_dt) FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV)
  UNION ALL
  SELECT s.dc_id, s.material_id, NULL, NULL, s.units
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP AS s
  WHERE s.ship_dt > DATEADD(day, -28, DATE'2026-09-30') AND s.ship_dt <= DATE'2026-09-30'
) AS u
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC AS d ON u.dc_id = d.dc_id
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON u.material_id = m.material_id;

CREATE OR REPLACE SEMANTIC VIEW NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.DAYS_OF_SUPPLY
TABLES (metric_rows AS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.DAYS_OF_SUPPLY_ROWS)
DIMENSIONS (
  metric_rows.dc_id AS dc_id WITH SYNONYMS = ('DC ID', 'distribution center') COMMENT = 'DC ID',
  metric_rows.dc_name AS dc_nm WITH SYNONYMS = ('Distribution center') COMMENT = 'Distribution center',
  metric_rows.region AS region WITH SYNONYMS = ('Region') COMMENT = 'Region',
  metric_rows.material_id AS material_id WITH SYNONYMS = ('Material ID', 'SKU') COMMENT = 'Material ID',
  metric_rows.material AS material_desc WITH SYNONYMS = ('Material') COMMENT = 'Material',
  metric_rows.material_type AS material_typ WITH SYNONYMS = ('Material type') COMMENT = 'Material type'
)
METRICS (
  metric_rows.days_of_supply AS CASE WHEN COUNT(DISTINCT dc_id) = 1 AND COUNT(DISTINCT material_id) = 1 THEN MAX(on_hand_units) / (SUM(units) / 28.0) END WITH SYNONYMS = ('Days of supply', 'DOS', 'days on hand', 'inventory cover', 'weeks of supply') COMMENT = 'Latest on-hand units / average daily units shipped from that DC over the last 28 days. Ratified by Supply Planning. Group by DC and material. Null means the group spans more than one DC or material, not zero. On hand is the latest snapshot. Demand is wholesaler shipments in the 28 days to 2026-09-30.'
)
COMMENT = 'Latest on-hand units / average daily units shipped from that DC over the last 28 days. Ratified by Supply Planning. Group by DC and material. Null means the group spans more than one DC or material, not zero. On hand is the latest snapshot. Demand is wholesaler shipments in the 28 days to 2026-09-30.';
