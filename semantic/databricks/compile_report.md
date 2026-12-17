# Databricks layer compile report

As of 2026-09-30. Manifest hash `f16d05ec6b29248d2c61adb1e9263f78e4f7bace1b955014a2d17872cfe4064d`.
Layer snapshot `sha256:60d42e385c3e9effc370e4ff9dc5a5531cd955c208f067d41356b122cd78d2da`.

## Counts

- certification_tags: 52
- comment_statements: 86
- constraint_statements: 34
- domains: 7
- functions: 4
- metric_views: 11
- pages: 28
- plan_steps: 393
- policy_tags: 17
- reference_statements: 52
- tag_policies: 7

## Genie limits

| Item | Used | Limit |
| --- | --- | --- |
| data_sources | 40 | 50 |
| instructions | 14 | 100 |
| knowledge_snippets | 158 | 200 |
| text_instruction_chars | 16219 | 25000 |

### Trims

- Nothing was trimmed.

### Dev examples

- Example SQL comes from the C2 dev set: DEV01, DEV02, DEV03, DEV04, DEV05, DEV06, DEV07, DEV09, DEV10.
- Dev questions without example SQL: DEV08. DEV08 expects a refusal, which the row filter and the text instruction produce.
- Benchmarks are one generated question per ratified metric view. They are placeholders until the eval owner supplies a benchmark set.

### Shared items not in the space

33 shared items are not in the space, by `<kind>:<key>`. The space does not hold their key and main text:

- `concepts:patient`
- `data_products:patient-insights`
- `imported_sets:approved_substitutes`
- `imported_sets:dc_service_regions`
- `imported_sets:lead_times`
- `imported_sets:list_prices`
- `imported_sets:prior_decisions`
- `imported_sets:supply_contracts`
- `platforms:databricks`
- `platforms:fabric`
- `roles:COMMERCIAL_ANALYST`
- `roles:COMP_ANALYST`
- `roles:FIELD_SALES`
- `roles:MARKET_ACCESS`
- `roles:SUPPLY_PLANNER`
- `standards:FDA National Drug Code Directory`
- `standards:GS1 identification keys (GTIN, GLN) and EDI`
- `standards:HL7 FHIR R5`
- `standards:ISA-95 / IEC 62264 manufacturing operations`
- `standards:ISO IDMP (ISO 11615/11616)`
- `standards:NCPDP Telecommunication Standard (reject codes, field 511-FB)`
- `standards:WHO ATC classification`
- `teams:Commercial Analytics`
- `teams:Compliance`
- `teams:Field Operations`
- `teams:Finance`
- `teams:Market Access`
- `teams:Supply Planning`
- `warehouse_metadata:pharma_demo.core.account`
- `warehouse_metadata:pharma_demo.core.call_act`
- `warehouse_metadata:pharma_demo.core.call_plan`
- `warehouse_metadata:pharma_demo.core.territory`
- `warehouse_metadata:pharma_demo.mart.pyr_shr_wk_old`

## Left out of the Genie space

- `pharma_demo.mart.pyr_shr_wk_old`: Status deprecated. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.raw_3p.clmlns_adj_bkp_2025`: Status deprecated. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.raw_3p.pathpt_lvl`: Not in a ratified data product. It holds restricted data.
- `pharma_demo.sandbox.analyst_xyz_pull`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.copay_card_test`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.hub_pa_status`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.kpi_bkp_0412`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.lacrivia_shr_scratch`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.mm_flag_test`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.old_decile_2024`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.pull_for_jen`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `pharma_demo.sandbox.seg_model_out`: Status sandbox. POL-GOV-04 keeps it out of reported numbers.
- `supply_demo.dbo.bom_flat_legacy`: Status deprecated. POL-GOV-04 keeps it out of reported numbers.
- `supply_demo.dbo.purch_ord_archive`: Status deprecated. POL-GOV-04 keeps it out of reported numbers.
- `pharma_semantic.metrics.paid_rate_rep_v1`: Unratified variant. It is compiled but kept out.

## Governance

- POL-DUA-01: knowledge_only on pharma_demo.raw_3p.pathpt_lvl. Purpose based (compensation, rep_ranking, rep_performance). UC cannot see purpose.
- POL-PHI-02: column_mask on pharma_demo.raw_3p.pathpt_lvl.pat_key.
- POL-IC-03: row_filter on pharma_demo.core.ic_goal. Rows visible only to FIELD_SALES, COMP_ANALYST.
- POL-GOV-04: certification on deprecated, sandbox. Deprecated and sandbox tables carry the deprecated certification tag. The Genie space leaves them out.
- POL-AGT-05: knowledge_only on no table. Agent limits are enforced by the harness.

## Metric view notes

- call_plan_adherence: Planned and actual calls come from a UNION ALL source, so the knowledge expression applies unchanged. Calls map to the calendar quarter of call_dt.
- days_of_supply: The latest snapshot and the 28-day shipment window come from a UNION ALL source, so the knowledge expression applies unchanged. The 28-day window ends at the manifest as-of date 2026-09-30, not today. The measure is the knowledge expression for one DC and material, and NULL for any wider group, where it would divide the largest stock level by all demand.
- ic_attainment: TEAL and CORAL reps match prescribers on terr_id. INDIGO reps match every territory in their district. The fiscal quarter is assumed to equal the calendar quarter of wk_end_dt. The measure is the knowledge expression for one rep, goal brand and fiscal quarter, and NULL for any wider group, where it would divide all sales by one goal.
- rejection_rate_by_group: The knowledge expression uses :group. The view fans each claim out to every rejection group and divides the denominator by the number of groups in scope.
- trx_share_by_market: The knowledge expression uses :brand and names the market join in a SQL comment. The view fans each row out to the brands of its market and measures share per brand. Market rows join on eff_from to eff_to holding the week. The measure is NULL unless the rows hold one brand, since without a brand it gives one over the brand count.

## Authored in code, not in the shared knowledge

- Metric view display names, synonyms, formats and SQL sources.
- Genie example SQL for the dev questions, snippets and benchmarks.
- Genie format assistance and entity matching, chosen by column name pattern.
