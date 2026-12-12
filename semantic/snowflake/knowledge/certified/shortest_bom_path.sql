-- Returns one row per stage on the shortest current BOM path from the material
-- to the finished good, valid on 2026-09-30, up to 10 levels. Each row has the
-- step, the material, its name and its material type.
WITH RECURSIVE
  walk (material, depth, path) AS (
    SELECT :material_id AS material, 0 AS depth, ARRAY_CONSTRUCT(:material_id) AS path
    UNION ALL
    SELECT b.parent_material_id AS material, w.depth + 1 AS depth,
      ARRAY_APPEND(w.path, b.parent_material_id) AS path
    FROM walk AS w
    JOIN ${SNOWFLAKE_DATABASE}.SUPPLY.MATERIAL AS wm ON wm.material_id = w.material
    JOIN ${SNOWFLAKE_DATABASE}.SUPPLY.BOM AS b ON b.child_material_id = w.material
    WHERE wm.material_typ <> 'FG'
      AND b.eff_from <= DATE'2026-09-30'
      AND COALESCE(b.eff_to, DATE'9999-12-31') >= DATE'2026-09-30'
      AND NOT ARRAY_CONTAINS(b.parent_material_id::VARIANT, w.path)
      AND w.depth < 10
  ),
  best AS (
    SELECT w.path
    FROM walk AS w
    WHERE w.material = :finished_good
    QUALIFY ROW_NUMBER() OVER (ORDER BY w.depth, ARRAY_TO_STRING(w.path, ' ')) = 1
  ),
  stages AS (
    SELECT f.index AS step, f.value::STRING AS material
    FROM best, LATERAL FLATTEN(INPUT => best.path) AS f
  )
SELECT CAST(s.step AS INT) AS step, s.material, m.material_desc AS name,
  m.material_typ AS type
FROM stages AS s
LEFT JOIN ${SNOWFLAKE_DATABASE}.SUPPLY.MATERIAL AS m ON m.material_id = s.material
ORDER BY step
