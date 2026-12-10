-- Returns one row per stage on the shortest current BOM path from the material
-- to the finished good, valid on 2026-09-30, up to 10 levels. Each row has the
-- step, the material, its name and its material type.
WITH RECURSIVE
  walk (material, depth, path) AS (
    SELECT :material_id AS material, 0 AS depth, ARRAY(:material_id) AS path
    UNION ALL
    SELECT b.parent_material_id AS material, w.depth + 1 AS depth,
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
  best AS (
    SELECT MIN_BY(w.path, STRUCT(w.depth, w.path)) AS path
    FROM walk AS w
    WHERE w.material = :finished_good
    HAVING COUNT(*) > 0
  ),
  stages AS (
    SELECT POSEXPLODE(best.path) AS (step, material) FROM best
  )
SELECT CAST(s.step AS INT) AS step, s.material, m.material_desc AS name,
  m.material_typ AS type
FROM stages AS s
LEFT JOIN supply_demo.dbo.material AS m ON m.material_id = s.material
ORDER BY step
