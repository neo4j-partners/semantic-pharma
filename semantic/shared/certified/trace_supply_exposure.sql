-- Walks current BOM edges from a supplier's materials up to the finished goods,
-- valid on 2026-09-30, up to 10 levels. Each row has a row_type:
-- starting_material, finished_good, single_source_downstream or expired_edge.
WITH RECURSIVE
  src AS (
    SELECT sm.supplier_id, sm.material_id, sm.qualified_flg
    FROM supply_demo.dbo.supplier_material AS sm
  ),
  qual AS (
    SELECT src.material_id,
      COUNT(DISTINCT CASE WHEN src.qualified_flg = 'Y' THEN src.supplier_id END)
        AS n_qualified
    FROM src
    GROUP BY src.material_id
  ),
  start AS (
    SELECT src.material_id AS start_material, src.material_id AS material,
      src.qualified_flg
    FROM src
    WHERE src.supplier_id = :supplier_id
      AND (:material_id IS NULL OR src.material_id = :material_id)
  ),
  alt AS (
    SELECT o.material_id,
      TO_JSON(ARRAY_SORT(COLLECT_LIST(
        NAMED_STRUCT('supplier', o.supplier_id, 'qualified', o.qualified_flg)
      ))) AS alternates
    FROM src AS o
    WHERE o.supplier_id <> :supplier_id
    GROUP BY o.material_id
  ),
  walk (start_material, material, depth, path) AS (
    SELECT s.start_material, s.material, 0 AS depth, ARRAY(s.material) AS path
    FROM start AS s
    UNION ALL
    SELECT w.start_material, b.parent_material_id AS material, w.depth + 1 AS depth,
      CONCAT(w.path, ARRAY(b.parent_material_id)) AS path
    FROM walk AS w
    JOIN supply_demo.dbo.material AS wm ON wm.material_id = w.material
    JOIN supply_demo.dbo.bom AS b ON b.child_material_id = w.material
    WHERE wm.material_typ <> 'FG'
      AND b.eff_from <= DATE'2026-09-30'
      AND COALESCE(b.eff_to, DATE'9999-12-31') >= DATE'2026-09-30'
      AND NOT ARRAY_CONTAINS(w.path, b.parent_material_id)
      AND w.depth < 10
  ),
  fg AS (
    SELECT w.material AS finished_good, MIN(w.depth) AS depth,
      MIN_BY(w.path, STRUCT(w.depth, w.path)) AS example_path
    FROM walk AS w
    JOIN supply_demo.dbo.material AS m ON m.material_id = w.material
    WHERE m.material_typ = 'FG'
    GROUP BY w.material
  ),
  fg_detail AS (
    SELECT f.finished_good, f.depth, f.example_path,
      f.example_path[0] AS via_material,
      m.material_desc AS product, x.ndc AS ndc_dashed,
      REPLACE(x.ndc, '-', '') AS ndc11, p.brand_nm AS brand,
      p.prod_ndc11 IS NOT NULL AS in_commercial_db
    FROM fg AS f
    JOIN supply_demo.dbo.material AS m ON m.material_id = f.finished_good
    LEFT JOIN supply_demo.dbo.material_ndc_xref AS x ON x.material_id = f.finished_good
    LEFT JOIN pharma_demo.core.product AS p ON p.prod_ndc11 = REPLACE(x.ndc, '-', '')
  ),
  downstream AS (
    SELECT DISTINCT w.material, m.material_desc AS name
    FROM walk AS w
    JOIN supply_demo.dbo.material AS m ON m.material_id = w.material
    JOIN qual AS q ON q.material_id = w.material
    WHERE m.material_typ <> 'FG' AND q.n_qualified <= 1
  ),
  expired AS (
    SELECT DISTINCT b.parent_material_id AS former_parent,
      b.child_material_id AS material, CAST(b.eff_to AS DATE) AS ended
    FROM walk AS w
    JOIN supply_demo.dbo.bom AS b ON b.child_material_id = w.material
    WHERE b.eff_to < DATE'2026-09-30'
  )
SELECT * FROM (
  SELECT 'starting_material' AS row_type, :supplier_id AS supplier,
    :material_id AS material_filter, st.material AS material,
    m.material_desc AS name, st.qualified_flg AS qualified,
    COALESCE(q.n_qualified, 0) <= 1 AS single_source,
    COALESCE(a.alternates, '[]') AS alternates,
    CAST(NULL AS STRING) AS finished_good, CAST(NULL AS STRING) AS product,
    CAST(NULL AS STRING) AS brand, CAST(NULL AS STRING) AS ndc_dashed,
    CAST(NULL AS STRING) AS ndc11, CAST(NULL AS BOOLEAN) AS in_commercial_db,
    CAST(NULL AS STRING) AS via_material, CAST(NULL AS INT) AS depth,
    CAST(NULL AS ARRAY<STRING>) AS example_path,
    CAST(NULL AS STRING) AS former_parent, CAST(NULL AS DATE) AS ended
  FROM start AS st
  LEFT JOIN supply_demo.dbo.material AS m ON m.material_id = st.material
  LEFT JOIN qual AS q ON q.material_id = st.material
  LEFT JOIN alt AS a ON a.material_id = st.material
  UNION ALL
  SELECT 'finished_good', :supplier_id, :material_id, NULL, NULL, NULL, NULL, NULL,
    f.finished_good, f.product, f.brand, f.ndc_dashed, f.ndc11, f.in_commercial_db,
    f.via_material, f.depth, f.example_path, NULL, NULL
  FROM fg_detail AS f
  UNION ALL
  SELECT 'single_source_downstream', :supplier_id, :material_id, d.material, d.name,
    NULL, TRUE, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM downstream AS d
  UNION ALL
  SELECT 'expired_edge', :supplier_id, :material_id, e.material, NULL, NULL, NULL,
    NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, e.former_parent,
    e.ended
  FROM expired AS e
)
ORDER BY row_type, material, finished_good, brand, former_parent, ndc11,
  ndc_dashed, ended, qualified
