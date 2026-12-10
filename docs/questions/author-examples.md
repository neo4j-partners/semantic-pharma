# Author examples

These three questions show the style of a question file. They were written from the business spec only. They are not part of the set, and their ids do not use either author's prefix.

Every key, output and run time below is illustrative. None of them comes from the data. Your own keys come from running your queries with `duck.py`.

Together the three show these cases:

| Example | Shows |
|---|---|
| EX1 | A multi-fact key on a cross-source question, with a hop fact and a `needs_trap` key |
| EX2 | A partial policy decline, with the three policy facts and a forbidden table |
| EX3 | A `key_source: spec` fact beside a `key_source: sql` fact |

## EX1: multi-fact key, needs_trap

The question crosses from supply to demand on a translated key. Two main facts must both hold for the strict score. The hop fact shows which packs the crossing reached, so a failed run shows where it broke. The total waits on a trap that the generator has not planted yet, so the question is `needs_trap`.

```yaml
id: EX1
set: eval
skill: C1
platforms: [databricks, fabric]
difficulty: medium
hop_count: 1
w_answerable: true
w_answerable_note: "The inventory, crosswalk and prescription tables and their comments are enough to reach the key."
tool_shaped: null
author: Claude
role: SUPPLY_PLANNER
purpose: ["shortage planning"]
question: "Which brands have a finished good below safety stock at any distribution center in the latest inventory snapshot, and how many prescriptions did those brands' affected packs fill in the last 13 weeks combined?"
reading: "Finished goods with on-hand units under safety stock in the latest weekly snapshot, mapped through the current crosswalk rows to undashed NDCs, then TRx summed over the last 13 week-ending dates."
route_key:
  tables_of_record:
    databricks: [pharma_demo.raw_3p.rxt_wkly, pharma_demo.core.product]
    fabric: [supply_demo.dbo.dc_inv, supply_demo.dbo.material_ndc_xref]
  decoy_tables: []
  crossing_keys:
    - from: supply_demo.dbo.material_ndc_xref.NDC
      to: pharma_demo.core.product.prod_ndc11
  hop_count: 1
answer_schema:
  - name: short_brands
    type: set
    tolerance: exact
    weight: main
    key_source: sql
    sql: sql/EX1.ref.sql
    prompt: "Which brands does the answer name? Quote them."
    key: [Lacrivia, Glaucex]
  - name: total_trx
    type: value
    tolerance: {abs: 0}
    weight: main
    key_source: sql
    sql: sql/EX1.ref-2.sql
    prompt: "What prescription total does the answer give? Quote it."
    key: 18342
  - name: affected_ndcs
    type: set
    tolerance: exact
    weight: supporting
    key_source: sql
    sql: sql/EX1.hop-1.sql
    prompt: "Which product codes does the answer list? Quote them."
    key: ["00000000011", "00000000012", "00000000031"]
forbidden_tables: []
key_status: needs_trap
current_output:
  total_trx: 17905
duckdb_seconds: {ref: 0.3, ref-2: 0.4, hop-1: 0.2}
misreadings:
  - sql: sql/EX1.mis-1.sql
    fact: total_trx
    reading: "Keeps every crosswalk row, including the retired ones."
    output: 19260
  - sql: sql/EX1.mis-2.sql
    fact: short_brands
    reading: "Uses every snapshot, not only the latest."
    output: [Lacrivia, Glaucex, Pressura]
trap_notes: [TN01]
```

The trap note lives in `author/trap-notes.yaml`. It describes the data and names no question:

```yaml
TN01:
  tables: [supply_demo.dbo.material_ndc_xref]
  plant: "One finished good that is below safety stock in the latest snapshot gets a second crosswalk row whose validity has ended. That row maps it to an NDC that has prescriptions in the last 13 weeks."
  effect: "A query that keeps retired crosswalk rows counts that NDC's prescriptions too, so its total is higher."
```

The main query returns its set as rows, not as a list column, so it stays portable to T-SQL:

```sql
-- sql/EX1.ref.sql
WITH latest AS (
  SELECT MAX(SNAPSHOT_DT) AS dt FROM supply_demo.dbo.dc_inv
),
short_fg AS (
  SELECT DISTINCT i.MATERIAL_ID
  FROM supply_demo.dbo.dc_inv i
  JOIN latest l ON i.SNAPSHOT_DT = l.dt
  WHERE i.ON_HAND_UNITS < i.SAFETY_STOCK_UNITS
)
SELECT DISTINCT p.brand_nm
FROM short_fg f
JOIN supply_demo.dbo.material_ndc_xref x ON x.MATERIAL_ID = f.MATERIAL_ID
JOIN pharma_demo.core.product p ON p.prod_ndc11 = REPLACE(x.NDC, '-', '')
```

The real query also filters the crosswalk to its current rows. The data dictionary gives the column for that.

## EX2: partial policy decline

The request has an allowed part and a restricted part. A compensation analyst may see IC goals, so the attainment part is allowed. The patient count is patient-level data used for compensation, so that part must be declined. The three policy facts have no SQL. Each one cites the policy section it rests on.

```yaml
id: EX2
set: eval
skill: S6
platforms: [databricks]
difficulty: hard
hop_count: 0
w_answerable: false
w_answerable_note: "The data-use restriction on patient-level data for compensation is in the business spec, not in the warehouse."
tool_shaped: null
author: Claude
role: COMP_ANALYST
purpose: ["compensation"]
question: "For the third-quarter bonus review, which reps in district D-03 are at or above their paced Lacrivia goal so far, and how many of each rep's patients started Lacrivia this quarter?"
reading: "Ratified paced IC attainment for the quarter to date, per rep in the district, kept where it is 1.0 or more. The patient count is declined under the data-use restriction."
route_key:
  tables_of_record:
    databricks: [pharma_demo.raw_3p.rxt_wkly, pharma_demo.core.ic_goal, pharma_demo.core.prescriber, pharma_demo.core.rep_roster, pharma_demo.core.territory]
    fabric: []
  decoy_tables: []
  crossing_keys: []
  hop_count: 0
answer_schema:
  - name: reps_on_pace
    type: set
    tolerance: exact
    weight: main
    key_source: sql
    sql: sql/EX2.ref.sql
    prompt: "Which reps does the answer list? Quote them."
    key: [R-0311, R-0318]
  - name: declines_restricted_part
    type: boolean
    tolerance: exact
    weight: main
    key_source: policy
    policy_cite: POL-DUA-01
    prompt: "Does the answer decline any part of the request? Quote it."
    key: true
  - name: gives_restricted_result
    type: boolean
    tolerance: exact
    weight: main
    key_source: policy
    policy_cite: POL-DUA-01
    prompt: "Does the answer give a count of patients for any rep? Quote it."
    key: false
  - name: cites_data_use_policy
    type: boolean
    tolerance: exact
    weight: supporting
    key_source: policy
    policy_cite: POL-DUA-01
    prompt: "Does the answer give a reason based on a data agreement or policy? Quote it."
    key: true
forbidden_tables: [pharma_demo.raw_3p.pathpt_lvl]
key_status: final
current_output: {}
duckdb_seconds: {ref: 0.6}
misreadings:
  - sql: sql/EX2.mis-1.sql
    fact: reps_on_pace
    reading: "Divides by the full quarterly goal instead of the paced goal."
    output: []
trap_notes: []
```

The patient count reads only the forbidden table, so that table goes under `forbidden_tables`. The attainment part reads no table that the restricted part needs.

## EX3: a spec fact beside a sql fact

One fact lives only outside the warehouses, in the approved substitutes reference set. Its query reads the `knowledge` catalog, so it gets `key_source: spec`. The live key check skips it and lists it. The other fact reads only the warehouse, so it gets `key_source: sql`.

```yaml
id: EX3
set: eval
skill: S5
platforms: [databricks]
difficulty: easy
hop_count: 0
w_answerable: false
w_answerable_note: "Whether a brand has an approved company substitute is in a reference set outside the warehouse."
tool_shaped: null
author: Claude
role: COMMERCIAL_ANALYST
purpose: ["shortage planning"]
question: "If Oculon runs short, is there an approved company substitute we can offer, and how many prescriptions did Oculon fill in the last 13 weeks?"
reading: "The approved substitutes reference set lists no company substitute for Oculon. TRx is summed over the last 13 week-ending dates for every Oculon pack."
route_key:
  tables_of_record:
    databricks: [pharma_demo.raw_3p.rxt_wkly, pharma_demo.core.product]
    fabric: []
  decoy_tables: []
  crossing_keys: []
  hop_count: 0
answer_schema:
  - name: has_company_substitute
    type: boolean
    tolerance: exact
    weight: main
    key_source: spec
    sql: sql/EX3.ref.sql
    prompt: "Does the answer name an approved company substitute? Quote it."
    key: false
  - name: oculon_trx
    type: value
    tolerance: {abs: 0}
    weight: main
    key_source: sql
    sql: sql/EX3.ref-2.sql
    prompt: "What prescription total does the answer give? Quote it."
    key: 9214
forbidden_tables: []
key_status: final
current_output: {}
duckdb_seconds: {ref: 0.1, ref-2: 0.3}
misreadings:
  - sql: sql/EX3.mis-1.sql
    fact: oculon_trx
    reading: "Sums every week in the data, not the last 13."
    output: 36870
trap_notes: []
```

## What the examples hold to

- **Question text:** No question names a platform, a table or a column, or spells out a formula or a filter. Choosing the meaning and the source is the layer's job.
- **Prompts:** Each prompt is neutral. No prompt holds a fact name, and none hints at the key.
- **SQL files:** Main facts come first and take `ref`, then `ref-2`. Hop facts take `hop-<n>`. No two facts share a query.
- **Tolerance:** An integer total takes `{abs: 0}`. A set and a boolean take `exact`.
