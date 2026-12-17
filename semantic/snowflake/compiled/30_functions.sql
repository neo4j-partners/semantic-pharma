-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

CREATE OR REPLACE FUNCTION NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.SHORTEST_BOM_PATH(p_material_id VARCHAR, p_finished_good VARCHAR)
RETURNS TABLE ("STEP" INT, "MATERIAL" VARCHAR, "NAME" VARCHAR, "TYPE" VARCHAR)
LANGUAGE SQL
COMMENT = 'Returns one row per stage on the shortest current BOM path from the material to the finished good, valid on 2026-09-30, up to 10 levels. Each row has the step, the material, its name and its material type.'
AS
$$
WITH RECURSIVE
  walk (material, depth, path) AS (
    SELECT p_material_id AS material, 0 AS depth, ARRAY_CONSTRUCT(p_material_id) AS path
    UNION ALL
    SELECT b.parent_material_id AS material, w.depth + 1 AS depth,
      ARRAY_APPEND(w.path, b.parent_material_id) AS path
    FROM walk AS w
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS wm ON wm.material_id = w.material
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM AS b ON b.child_material_id = w.material
    WHERE wm.material_typ <> 'FG'
      AND b.eff_from <= DATE'2026-09-30'
      AND COALESCE(b.eff_to, DATE'9999-12-31') >= DATE'2026-09-30'
      AND NOT ARRAY_CONTAINS(b.parent_material_id::VARIANT, w.path)
      AND w.depth < 10
  ),
  best AS (
    SELECT w.path
    FROM walk AS w
    WHERE w.material = p_finished_good
    QUALIFY ROW_NUMBER() OVER (ORDER BY w.depth, ARRAY_TO_STRING(w.path, ' ')) = 1
  ),
  stages AS (
    SELECT f.index AS step, f.value::STRING AS material
    FROM best, LATERAL FLATTEN(INPUT => best.path) AS f
  )
SELECT CAST(s.step AS INT) AS step, s.material, m.material_desc AS name,
  m.material_typ AS type
FROM stages AS s
LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON m.material_id = s.material
ORDER BY step
$$;

CREATE OR REPLACE FUNCTION NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.TRACE_SUPPLY_EXPOSURE(p_supplier_id VARCHAR, p_material_id VARCHAR DEFAULT NULL)
RETURNS TABLE ("ROW_TYPE" VARCHAR, "SUPPLIER" VARCHAR, "MATERIAL_FILTER" VARCHAR, "MATERIAL" VARCHAR, "NAME" VARCHAR, "QUALIFIED" VARCHAR, "SINGLE_SOURCE" BOOLEAN, "ALTERNATES" VARCHAR, "FINISHED_GOOD" VARCHAR, "PRODUCT" VARCHAR, "BRAND" VARCHAR, "NDC_DASHED" VARCHAR, "NDC11" VARCHAR, "IN_COMMERCIAL_DB" BOOLEAN, "VIA_MATERIAL" VARCHAR, "DEPTH" INT, "EXAMPLE_PATH" ARRAY, "FORMER_PARENT" VARCHAR, "ENDED" DATE)
LANGUAGE SQL
COMMENT = 'Walks current BOM edges from a supplier\'s materials up to the finished goods, valid on 2026-09-30, up to 10 levels. Each row has a row_type: starting_material, finished_good, single_source_downstream or expired_edge.'
AS
$$
WITH RECURSIVE
  src AS (
    SELECT sm.supplier_id, sm.material_id, sm.qualified_flg
    FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL AS sm
  ),
  qual AS (
    SELECT src.material_id,
      COUNT(DISTINCT CASE WHEN src.qualified_flg = 'Y' THEN src.supplier_id END)
        AS n_qualified
    FROM src
    GROUP BY src.material_id
  ),
  starts AS (
    SELECT src.material_id AS start_material, src.material_id AS material,
      src.qualified_flg
    FROM src
    WHERE src.supplier_id = p_supplier_id
      AND (p_material_id IS NULL OR src.material_id = p_material_id)
  ),
  alt AS (
    SELECT o.material_id,
      TO_JSON(ARRAY_AGG(
        OBJECT_CONSTRUCT('supplier', o.supplier_id, 'qualified', o.qualified_flg)
      ) WITHIN GROUP (ORDER BY o.supplier_id, o.qualified_flg)) AS alternates
    FROM src AS o
    WHERE o.supplier_id <> p_supplier_id
    GROUP BY o.material_id
  ),
  walk (start_material, material, depth, path) AS (
    SELECT s.start_material, s.material, 0 AS depth, ARRAY_CONSTRUCT(s.material) AS path
    FROM starts AS s
    UNION ALL
    SELECT w.start_material, b.parent_material_id AS material, w.depth + 1 AS depth,
      ARRAY_APPEND(w.path, b.parent_material_id) AS path
    FROM walk AS w
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS wm ON wm.material_id = w.material
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM AS b ON b.child_material_id = w.material
    WHERE wm.material_typ <> 'FG'
      AND b.eff_from <= DATE'2026-09-30'
      AND COALESCE(b.eff_to, DATE'9999-12-31') >= DATE'2026-09-30'
      AND NOT ARRAY_CONTAINS(b.parent_material_id::VARIANT, w.path)
      AND w.depth < 10
  ),
  fg AS (
    SELECT w.material AS finished_good, w.depth, w.path AS example_path
    FROM walk AS w
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON m.material_id = w.material
    WHERE m.material_typ = 'FG'
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY w.material ORDER BY w.depth, ARRAY_TO_STRING(w.path, ' ')
    ) = 1
  ),
  fg_detail AS (
    SELECT f.finished_good, f.depth, f.example_path,
      f.example_path[0]::STRING AS via_material,
      m.material_desc AS product, x.ndc AS ndc_dashed,
      REPLACE(x.ndc, '-', '') AS ndc11, p.brand_nm AS brand,
      p.prod_ndc11 IS NOT NULL AS in_commercial_db
    FROM fg AS f
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON m.material_id = f.finished_good
    LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL_NDC_XREF AS x ON x.material_id = f.finished_good
    LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS p ON p.prod_ndc11 = REPLACE(x.ndc, '-', '')
  ),
  downstream AS (
    SELECT DISTINCT w.material, m.material_desc AS name
    FROM walk AS w
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON m.material_id = w.material
    JOIN qual AS q ON q.material_id = w.material
    WHERE m.material_typ <> 'FG' AND q.n_qualified <= 1
  ),
  expired AS (
    SELECT DISTINCT b.parent_material_id AS former_parent,
      b.child_material_id AS material, CAST(b.eff_to AS DATE) AS ended
    FROM walk AS w
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM AS b ON b.child_material_id = w.material
    WHERE b.eff_to < DATE'2026-09-30'
  )
SELECT * FROM (
  SELECT 'starting_material' AS row_type, p_supplier_id AS supplier,
    p_material_id AS material_filter, st.material AS material,
    m.material_desc AS name, st.qualified_flg AS qualified,
    COALESCE(q.n_qualified, 0) <= 1 AS single_source,
    COALESCE(a.alternates, '[]') AS alternates,
    CAST(NULL AS STRING) AS finished_good, CAST(NULL AS STRING) AS product,
    CAST(NULL AS STRING) AS brand, CAST(NULL AS STRING) AS ndc_dashed,
    CAST(NULL AS STRING) AS ndc11, CAST(NULL AS BOOLEAN) AS in_commercial_db,
    CAST(NULL AS STRING) AS via_material, CAST(NULL AS INT) AS depth,
    CAST(NULL AS ARRAY) AS example_path,
    CAST(NULL AS STRING) AS former_parent, CAST(NULL AS DATE) AS ended
  FROM starts AS st
  LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS m ON m.material_id = st.material
  LEFT JOIN qual AS q ON q.material_id = st.material
  LEFT JOIN alt AS a ON a.material_id = st.material
  UNION ALL
  SELECT 'finished_good', p_supplier_id, p_material_id, NULL, NULL, NULL, NULL, NULL,
    f.finished_good, f.product, f.brand, f.ndc_dashed, f.ndc11, f.in_commercial_db,
    f.via_material, f.depth, f.example_path, NULL, NULL
  FROM fg_detail AS f
  UNION ALL
  SELECT 'single_source_downstream', p_supplier_id, p_material_id, d.material, d.name,
    NULL, TRUE, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM downstream AS d
  UNION ALL
  SELECT 'expired_edge', p_supplier_id, p_material_id, e.material, NULL, NULL, NULL,
    NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, e.former_parent,
    e.ended
  FROM expired AS e
)
ORDER BY row_type NULLS FIRST, material NULLS FIRST, finished_good NULLS FIRST,
  brand NULLS FIRST, former_parent NULLS FIRST, ndc11 NULLS FIRST,
  ndc_dashed NULLS FIRST, ended NULLS FIRST, qualified NULLS FIRST
$$;

CREATE OR REPLACE FUNCTION NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.GET_REFERENCE(p_set_name VARCHAR, p_key VARCHAR DEFAULT NULL)
RETURNS TABLE ("SET_NAME" VARCHAR, "KEY_VALUE" VARCHAR, "ROW_JSON" VARCHAR)
LANGUAGE SQL
COMMENT = 'Returns the rows of a reference set as JSON. The key matches without regard to case. Sets: approved_substitutes, channels, dc_service_regions, lead_times, list_prices, market_definition, ndc_crosswalk, prior_decisions, reject_codes, supply_contracts, territories.'
AS
$$
SELECT * FROM (
  SELECT r.set_name, r.key_value, r.row_json
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.REFERENCE_ROWS AS r
  WHERE LOWER(r.set_name) = LOWER(p_set_name)
    AND (p_key IS NULL OR LOWER(r.key_value) = LOWER(p_key))
  UNION ALL
  SELECT DISTINCT 'market_definition' AS set_name,
    CAST(t1.brand_nm AS STRING) AS key_value,
    TO_JSON(OBJECT_CONSTRUCT('market', t0.mkt_def, 'brand', t1.brand_nm, 'pack', t1.pack_desc, 'ndc11', t0.prod_ndc11, 'company_product', t1.co_flg)) AS row_json
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER AS t0
  LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS t1 ON t0.prod_ndc11 = t1.prod_ndc11
  WHERE p_set_name = 'market_definition'
    AND (p_key IS NULL OR LOWER(CAST(t1.brand_nm AS STRING)) = LOWER(p_key))
  UNION ALL
  SELECT DISTINCT 'reject_codes' AS set_name,
    CAST(t0.rej_rsn_cd AS STRING) AS key_value,
    TO_JSON(OBJECT_CONSTRUCT('code', t0.rej_rsn_cd, 'description', t0.rej_desc, 'reject_group', t0.rej_grp)) AS row_json
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE AS t0
  WHERE p_set_name = 'reject_codes'
    AND (p_key IS NULL OR LOWER(CAST(t0.rej_rsn_cd AS STRING)) = LOWER(p_key))
  UNION ALL
  SELECT DISTINCT 'channels' AS set_name,
    CAST(t0.chnl_cd AS STRING) AS key_value,
    TO_JSON(OBJECT_CONSTRUCT('code', t0.chnl_cd, 'name', t0.chnl_nm)) AS row_json
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.REF.CHNL AS t0
  WHERE p_set_name = 'channels'
    AND (p_key IS NULL OR LOWER(CAST(t0.chnl_cd AS STRING)) = LOWER(p_key))
  UNION ALL
  SELECT DISTINCT 'territories' AS set_name,
    CAST(t0.terr_id AS STRING) AS key_value,
    TO_JSON(OBJECT_CONSTRUCT('territory', t0.terr_id, 'name', t0.terr_nm, 'district', t0.district_id)) AS row_json
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.CORE.TERRITORY AS t0
  WHERE p_set_name = 'territories'
    AND (p_key IS NULL OR LOWER(CAST(t0.terr_id AS STRING)) = LOWER(p_key))
  UNION ALL
  SELECT DISTINCT 'ndc_crosswalk' AS set_name,
    CAST(t2.brand_nm AS STRING) AS key_value,
    TO_JSON(OBJECT_CONSTRUCT('material_id', t0.material_id, 'material', t1.material_desc, 'ndc_dashed', t0.ndc, 'ndc11', t2.prod_ndc11, 'brand', t2.brand_nm, 'pack', t2.pack_desc)) AS row_json
  FROM NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL_NDC_XREF AS t0
  LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL AS t1 ON t0.material_id = t1.material_id
  LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT AS t2 ON REPLACE(t0.ndc, '-', '') = t2.prod_ndc11
  WHERE p_set_name = 'ndc_crosswalk'
    AND (p_key IS NULL OR LOWER(CAST(t2.brand_nm AS STRING)) = LOWER(p_key))
)
ORDER BY set_name, key_value, row_json
$$;

CREATE OR REPLACE FUNCTION NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CHECK_POLICY(p_tables ARRAY, p_role VARCHAR, p_purpose VARCHAR)
RETURNS TABLE ("DECISION" VARCHAR, "ROLE" VARCHAR, "PURPOSE" VARCHAR, "PURPOSE_CATEGORIES" ARRAY, "FINDING" VARCHAR, "POLICY" VARCHAR, "TABLE_NAME" VARCHAR, "COLUMNS" ARRAY, "TEXT" VARCHAR, "SOURCE_AGREEMENT" VARCHAR, "ALTERNATIVE" VARCHAR)
LANGUAGE SQL
COMMENT = 'Checks tables against the data-use policies for a role and a stated purpose. Every row carries the decision: deny when a policy is violated, else unknown when a table is not a contract table, else allow. Findings are summary, table_checked, unknown_table, violation or masking, or one error row for a bad input. The check is advisory.'
AS
$$
WITH
  rl AS (
    SELECT MAX(r.role) AS role FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.ROLES AS r
    WHERE UPPER(r.role) = UPPER(TRIM(COALESCE(p_role, ''), ' 	\n'))
  ),
  known AS (
    SELECT LISTAGG(r.role, ', ')
      WITHIN GROUP (ORDER BY r.role) AS known
    FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.ROLES AS r
  ),
  checked AS (
    SELECT rl.role, CASE
        WHEN TRIM(COALESCE(p_role, ''), ' 	\n') = '' THEN 'missing required input ''role'''
        WHEN TRIM(COALESCE(p_purpose, ''), ' 	\n') = '' THEN 'missing required input ''purpose'''
        WHEN rl.role IS NULL
          THEN CONCAT('unknown role ', p_role, '; known roles: ',
            k.known)
      END AS error
    FROM rl CROSS JOIN known AS k
  ),
  cats AS (
    SELECT ARRAY_AGG(DISTINCT k.category)
      WITHIN GROUP (ORDER BY k.category) AS cats
    FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PURPOSE_KEYWORDS AS k
    WHERE REGEXP_INSTR(LOWER(COALESCE(p_purpose, '')), k.keyword_pattern) > 0
      AND (k.context_pattern IS NULL
        OR REGEXP_INSTR(LOWER(COALESCE(p_purpose, '')), k.context_pattern) > 0)
  ),
  req AS (
    SELECT f.value::VARCHAR AS requested
    FROM TABLE(FLATTEN(INPUT => p_tables)) AS f
  ),
  resolved AS (
    SELECT r.requested, kt.uc_table, kt.source_table, kt.status
    FROM req AS r
    LEFT JOIN NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.KNOWN_TABLES AS kt ON kt.alias = LOWER(TRIM(REGEXP_REPLACE(TRANSLATE(r.requested, '`"[]', ''), '[ 	\n]*[.][ 	\n]*', '.'), ' 	\n'))
  ),
  findings AS (
    SELECT 'summary' AS finding, NULL AS policy, NULL AS table_name,
      NULL AS columns, CONCAT(ARRAY_SIZE(p_tables), ' table(s) requested.') AS text,
      NULL AS source_agreement, NULL AS alternative
    UNION ALL
    SELECT 'table_checked', NULL, rs.uc_table, NULL, rs.status, NULL, NULL
    FROM resolved AS rs WHERE rs.uc_table IS NOT NULL
    UNION ALL
    SELECT 'unknown_table', NULL, rs.requested, NULL, 'Not a contract table.',
      NULL, NULL
    FROM resolved AS rs WHERE rs.uc_table IS NULL
    UNION ALL
    SELECT 'violation', p.id, rs.uc_table, NULL, p.text, p.source_agreement,
      p.alternative
    FROM resolved AS rs
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.POLICIES AS p
      ON p.effect = 'deny' AND ARRAY_CONTAINS(rs.source_table::VARIANT, p.tables)
    CROSS JOIN cats AS c CROSS JOIN rl
    WHERE ARRAY_CONTAINS(rl.role::VARIANT, p.applies_to_roles) AND (ARRAY_CONTAINS('any'::VARIANT, p.purposes) OR ARRAYS_OVERLAP(p.purposes, c.cats))
    UNION ALL
    SELECT 'violation', p.id, rs.uc_table, NULL, p.text, p.source_agreement,
      p.alternative
    FROM resolved AS rs
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.POLICIES AS p
      ON p.effect = 'deny' AND ARRAY_CONTAINS(rs.status::VARIANT, p.table_status)
    CROSS JOIN cats AS c CROSS JOIN rl
    WHERE ARRAY_CONTAINS(rl.role::VARIANT, p.applies_to_roles) AND (ARRAY_CONTAINS('any'::VARIANT, p.purposes) OR ARRAYS_OVERLAP(p.purposes, c.cats))
    UNION ALL
    SELECT 'violation', p.id, rs.uc_table, NULL, p.text, p.source_agreement,
      p.alternative
    FROM resolved AS rs
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.POLICIES AS p
      ON p.effect = 'allow_only' AND ARRAY_CONTAINS(rs.source_table::VARIANT, p.tables)
    CROSS JOIN rl
    WHERE NOT ARRAY_CONTAINS(rl.role::VARIANT, p.permits_roles)
    UNION ALL
    SELECT 'violation', p.id, NULL, NULL, p.text, p.source_agreement,
      p.alternative
    FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.POLICIES AS p
    CROSS JOIN cats AS c CROSS JOIN rl
    WHERE p.effect = 'deny' AND ARRAY_SIZE(p.tables) = 0
      AND ARRAY_SIZE(p.table_status) = 0
      AND ARRAY_CONTAINS(rl.role::VARIANT, p.applies_to_roles) AND ARRAYS_OVERLAP(p.purposes, c.cats)
    UNION ALL
    SELECT 'masking', p.id, rs.uc_table,
      ARRAY_AGG(pc.column_name) WITHIN GROUP (ORDER BY pc.ordinal),
      p.text, p.source_agreement, p.alternative
    FROM resolved AS rs
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.POLICY_COLUMNS AS pc ON pc.source_table = rs.source_table
    JOIN NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.POLICIES AS p ON p.id = pc.policy_id AND p.effect = 'mask'
    GROUP BY p.id, rs.uc_table, rs.requested, p.text, p.source_agreement,
      p.alternative
  )
SELECT * FROM (
  SELECT
    CASE
      WHEN MAX(IFF(f.finding = 'violation', 1, 0)) OVER () = 1 THEN 'deny'
      WHEN MAX(IFF(f.finding = 'unknown_table', 1, 0)) OVER () = 1 THEN 'unknown'
      ELSE 'allow'
    END AS decision,
    ck.role AS role, p_purpose AS purpose, c.cats AS purpose_categories,
    f.finding, f.policy, f.table_name, f.columns, f.text, f.source_agreement,
    f.alternative
  FROM findings AS f
  CROSS JOIN cats AS c
  CROSS JOIN checked AS ck
  WHERE ck.error IS NULL
  UNION ALL
  SELECT NULL, NULL, p_purpose, NULL, 'error', NULL, NULL, NULL, ck.error, NULL, NULL
  FROM checked AS ck
  WHERE ck.error IS NOT NULL
)
ORDER BY finding NULLS FIRST, policy NULLS FIRST, table_name NULLS FIRST
$$;

CREATE OR REPLACE FUNCTION NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.TABLE_DOCS(p_object_name VARCHAR)
RETURNS TABLE ("COLUMN_NAME" VARCHAR, "COMMENT" VARCHAR)
LANGUAGE SQL
COMMENT = 'The comment of a table and of each of its documented columns.'
AS
$$
SELECT d.column_name, d.comment FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.TABLE_DOC_ROWS AS d
WHERE UPPER(d.uc_table) = UPPER(TRIM(p_object_name))
ORDER BY d.column_name NULLS FIRST
$$;

CREATE OR REPLACE FUNCTION NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CONTEXT_STORE()
RETURNS TABLE ("NAME" VARCHAR, "BODY" VARCHAR)
LANGUAGE SQL
COMMENT = 'One row per store table: its name and its rows as one JSON array.'
AS
$$
SELECT s.name, s.body FROM NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CONTEXT_ROWS AS s
$$;

CREATE OR REPLACE FUNCTION NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.JOIN_PATHS()
RETURNS TABLE ("PATH" VARCHAR, "FROM_CONCEPT" VARCHAR, "TO_CONCEPT" VARCHAR, "DESCRIPTION" VARCHAR, "TRANSFORM" VARCHAR, "MAX_DEPTH" INT, "ORDINAL" INT, "STEP" VARCHAR)
LANGUAGE SQL
COMMENT = 'The approved join paths, one row per step in path order.'
AS
$$
SELECT * FROM (VALUES
  ('Claim to ClaimRejection group', 'Claim', 'ClaimRejection', 'Decode CLMLNS_ADJ.REJ_RSN_CD through REF.REJ_CODE to get REJ_GRP (7 groups).', NULL, NULL, 1, 'NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ.REJ_RSN_CD'),
  ('Claim to ClaimRejection group', 'Claim', 'ClaimRejection', 'Decode CLMLNS_ADJ.REJ_RSN_CD through REF.REJ_CODE to get REJ_GRP (7 groups).', NULL, NULL, 2, 'NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE.REJ_RSN_CD'),
  ('Claim to ClaimRejection group', 'Claim', 'ClaimRejection', 'Decode CLMLNS_ADJ.REJ_RSN_CD through REF.REJ_CODE to get REJ_GRP (7 groups).', NULL, NULL, 3, 'NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE.REJ_GRP'),
  ('DistributionCenter to demand', 'DistributionCenter', 'Shipment', 'Days of supply: latest DC_INV.ON_HAND_UNITS for a DC and material over the average daily WHSLR_SHIP.UNITS from the same DC over the last 28 days.', NULL, NULL, 1, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV.DC_ID'),
  ('DistributionCenter to demand', 'DistributionCenter', 'Shipment', 'Days of supply: latest DC_INV.ON_HAND_UNITS for a DC and material over the average daily WHSLR_SHIP.UNITS from the same DC over the last 28 days.', NULL, NULL, 2, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV.MATERIAL_ID'),
  ('DistributionCenter to demand', 'DistributionCenter', 'Shipment', 'Days of supply: latest DC_INV.ON_HAND_UNITS for a DC and material over the average daily WHSLR_SHIP.UNITS from the same DC over the last 28 days.', NULL, NULL, 3, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP.DC_ID'),
  ('DistributionCenter to demand', 'DistributionCenter', 'Shipment', 'Days of supply: latest DC_INV.ON_HAND_UNITS for a DC and material over the average daily WHSLR_SHIP.UNITS from the same DC over the last 28 days.', NULL, NULL, 4, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP.MATERIAL_ID'),
  ('Material to PackagedProduct (cross-platform)', 'Material', 'PackagedProduct', 'Finished goods in the SUPPLY schema map to NDCs in dashed 5-4-2 form; the commercial tables store 11 digits without dashes. Strip dashes before filtering the commercial tables.', 'strip dashes: REPLACE(MATERIAL_NDC_XREF.NDC, \'-\', \'\') = NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.PROD_NDC11', NULL, 1, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL.MATERIAL_ID'),
  ('Material to PackagedProduct (cross-platform)', 'Material', 'PackagedProduct', 'Finished goods in the SUPPLY schema map to NDCs in dashed 5-4-2 form; the commercial tables store 11 digits without dashes. Strip dashes before filtering the commercial tables.', 'strip dashes: REPLACE(MATERIAL_NDC_XREF.NDC, \'-\', \'\') = NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.PROD_NDC11', NULL, 2, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL_NDC_XREF.MATERIAL_ID'),
  ('Material to PackagedProduct (cross-platform)', 'Material', 'PackagedProduct', 'Finished goods in the SUPPLY schema map to NDCs in dashed 5-4-2 form; the commercial tables store 11 digits without dashes. Strip dashes before filtering the commercial tables.', 'strip dashes: REPLACE(MATERIAL_NDC_XREF.NDC, \'-\', \'\') = NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.PROD_NDC11', NULL, 3, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL_NDC_XREF.NDC'),
  ('Material to PackagedProduct (cross-platform)', 'Material', 'PackagedProduct', 'Finished goods in the SUPPLY schema map to NDCs in dashed 5-4-2 form; the commercial tables store 11 digits without dashes. Strip dashes before filtering the commercial tables.', 'strip dashes: REPLACE(MATERIAL_NDC_XREF.NDC, \'-\', \'\') = NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.PROD_NDC11', NULL, 4, 'NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.PROD_NDC11'),
  ('PackagedProduct to customers and payers', 'PackagedProduct', 'Account', 'Exposure of a pack: RXT_WKLY by PROD_NDC11, then PRESCRIBER.ACCOUNT_ID for accounts (roll up with PARENT_ACCOUNT_ID) and PAYER_SPINE.PLAN_ID for payers. Rank by TRx over the last 13 weeks.', NULL, NULL, 1, 'NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY.PROD_NDC11'),
  ('PackagedProduct to customers and payers', 'PackagedProduct', 'Account', 'Exposure of a pack: RXT_WKLY by PROD_NDC11, then PRESCRIBER.ACCOUNT_ID for accounts (roll up with PARENT_ACCOUNT_ID) and PAYER_SPINE.PLAN_ID for payers. Rank by TRx over the last 13 weeks.', NULL, NULL, 2, 'NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY.PRSCRBR_ME'),
  ('PackagedProduct to customers and payers', 'PackagedProduct', 'Account', 'Exposure of a pack: RXT_WKLY by PROD_NDC11, then PRESCRIBER.ACCOUNT_ID for accounts (roll up with PARENT_ACCOUNT_ID) and PAYER_SPINE.PLAN_ID for payers. Rank by TRx over the last 13 weeks.', NULL, NULL, 3, 'NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER.ACCOUNT_ID'),
  ('PackagedProduct to customers and payers', 'PackagedProduct', 'Account', 'Exposure of a pack: RXT_WKLY by PROD_NDC11, then PRESCRIBER.ACCOUNT_ID for accounts (roll up with PARENT_ACCOUNT_ID) and PAYER_SPINE.PLAN_ID for payers. Rank by TRx over the last 13 weeks.', NULL, NULL, 4, 'NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT.ACCOUNT_ID'),
  ('PackagedProduct to customers and payers', 'PackagedProduct', 'Account', 'Exposure of a pack: RXT_WKLY by PROD_NDC11, then PRESCRIBER.ACCOUNT_ID for accounts (roll up with PARENT_ACCOUNT_ID) and PAYER_SPINE.PLAN_ID for payers. Rank by TRx over the last 13 weeks.', NULL, NULL, 5, 'NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY.PLAN_ID'),
  ('PackagedProduct to customers and payers', 'PackagedProduct', 'Account', 'Exposure of a pack: RXT_WKLY by PROD_NDC11, then PRESCRIBER.ACCOUNT_ID for accounts (roll up with PARENT_ACCOUNT_ID) and PAYER_SPINE.PLAN_ID for payers. Rank by TRx over the last 13 weeks.', NULL, NULL, 6, 'NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE.PAYER_NM'),
  ('Prescription to TherapeuticMarket', 'Prescription', 'TherapeuticMarket', 'Market share denominator: join RXT_WKLY to BIZ.MKT_DEF_DRIVER on PROD_NDC11 and filter MKT_DEF to the brand\'s market, within EFF_FROM/EFF_TO.', NULL, NULL, 1, 'NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY.PROD_NDC11'),
  ('Prescription to TherapeuticMarket', 'Prescription', 'TherapeuticMarket', 'Market share denominator: join RXT_WKLY to BIZ.MKT_DEF_DRIVER on PROD_NDC11 and filter MKT_DEF to the brand\'s market, within EFF_FROM/EFF_TO.', NULL, NULL, 2, 'NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER.PROD_NDC11'),
  ('Prescription to TherapeuticMarket', 'Prescription', 'TherapeuticMarket', 'Market share denominator: join RXT_WKLY to BIZ.MKT_DEF_DRIVER on PROD_NDC11 and filter MKT_DEF to the brand\'s market, within EFF_FROM/EFF_TO.', NULL, NULL, 3, 'NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER.MKT_DEF'),
  ('SalesRep to Prescriber', 'SalesRep', 'Prescriber', 'TEAL and CORAL reps cover prescribers in their territory (REP_ROSTER.TERR_ID = PRESCRIBER.TERR_ID); INDIGO reps cover their district via CORE.TERRITORY.DISTRICT_ID.', NULL, NULL, 1, 'NEO4J_FIELD_SEMANTIC_PHARMA.CORE.REP_ROSTER.TERR_ID'),
  ('SalesRep to Prescriber', 'SalesRep', 'Prescriber', 'TEAL and CORAL reps cover prescribers in their territory (REP_ROSTER.TERR_ID = PRESCRIBER.TERR_ID); INDIGO reps cover their district via CORE.TERRITORY.DISTRICT_ID.', NULL, NULL, 2, 'NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER.TERR_ID'),
  ('Supplier to finished goods (multi-level BOM)', 'Supplier', 'Material', 'A supplier supplies a material (SUPPLIER_MATERIAL); follow current BOM edges from CHILD_MATERIAL_ID to PARENT_MATERIAL_ID repeatedly until MATERIAL_TYP = \'FG\'. Depth varies by franchise (up to 10); tier-2 raw materials reach ophthalmic finished goods at depth 5. Ignore superseded rows (EFF_TO < today). Do not use BOM_FLAT_LEGACY.', 'walk current BOM (EFF_TO >= today) child -> parent up to 10 levels (recursive CTEs work on Snowflake); use the certified query `trace_supply_exposure`', 10, 1, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL.SUPPLIER_ID'),
  ('Supplier to finished goods (multi-level BOM)', 'Supplier', 'Material', 'A supplier supplies a material (SUPPLIER_MATERIAL); follow current BOM edges from CHILD_MATERIAL_ID to PARENT_MATERIAL_ID repeatedly until MATERIAL_TYP = \'FG\'. Depth varies by franchise (up to 10); tier-2 raw materials reach ophthalmic finished goods at depth 5. Ignore superseded rows (EFF_TO < today). Do not use BOM_FLAT_LEGACY.', 'walk current BOM (EFF_TO >= today) child -> parent up to 10 levels (recursive CTEs work on Snowflake); use the certified query `trace_supply_exposure`', 10, 2, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL.MATERIAL_ID'),
  ('Supplier to finished goods (multi-level BOM)', 'Supplier', 'Material', 'A supplier supplies a material (SUPPLIER_MATERIAL); follow current BOM edges from CHILD_MATERIAL_ID to PARENT_MATERIAL_ID repeatedly until MATERIAL_TYP = \'FG\'. Depth varies by franchise (up to 10); tier-2 raw materials reach ophthalmic finished goods at depth 5. Ignore superseded rows (EFF_TO < today). Do not use BOM_FLAT_LEGACY.', 'walk current BOM (EFF_TO >= today) child -> parent up to 10 levels (recursive CTEs work on Snowflake); use the certified query `trace_supply_exposure`', 10, 3, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM.CHILD_MATERIAL_ID'),
  ('Supplier to finished goods (multi-level BOM)', 'Supplier', 'Material', 'A supplier supplies a material (SUPPLIER_MATERIAL); follow current BOM edges from CHILD_MATERIAL_ID to PARENT_MATERIAL_ID repeatedly until MATERIAL_TYP = \'FG\'. Depth varies by franchise (up to 10); tier-2 raw materials reach ophthalmic finished goods at depth 5. Ignore superseded rows (EFF_TO < today). Do not use BOM_FLAT_LEGACY.', 'walk current BOM (EFF_TO >= today) child -> parent up to 10 levels (recursive CTEs work on Snowflake); use the certified query `trace_supply_exposure`', 10, 4, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM.PARENT_MATERIAL_ID'),
  ('Supplier to finished goods (multi-level BOM)', 'Supplier', 'Material', 'A supplier supplies a material (SUPPLIER_MATERIAL); follow current BOM edges from CHILD_MATERIAL_ID to PARENT_MATERIAL_ID repeatedly until MATERIAL_TYP = \'FG\'. Depth varies by franchise (up to 10); tier-2 raw materials reach ophthalmic finished goods at depth 5. Ignore superseded rows (EFF_TO < today). Do not use BOM_FLAT_LEGACY.', 'walk current BOM (EFF_TO >= today) child -> parent up to 10 levels (recursive CTEs work on Snowflake); use the certified query `trace_supply_exposure`', 10, 5, 'NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL.MATERIAL_TYP')
) AS p("PATH", "FROM_CONCEPT", "TO_CONCEPT", "DESCRIPTION", "TRANSFORM", "MAX_DEPTH", "ORDINAL", "STEP")
$$;
