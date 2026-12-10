# Data dictionary

This file is generated from the data manifest. Do not edit it.

## Databricks

### `pharma_demo.biz.mkt_def_driver`

Market definition business-driver file (loaded from spreadsheet). Rows: 12.

| Column | Type | Comment |
|---|---|---|
| prod_ndc11 | STRING |  |
| mkt_def | STRING |  |
| eff_from | DATE |  |
| eff_to | DATE |  |
| src_file | STRING |  |

### `pharma_demo.core.product`

Rows: 12.

| Column | Type | Comment |
|---|---|---|
| prod_ndc11 | STRING |  |
| brand_nm | STRING |  |
| pack_desc | STRING |  |
| molecule | STRING |  |
| co_flg | STRING |  |

### `pharma_demo.core.account`

Accounts: IDN > hospital > clinic hierarchy via PARENT_ACCOUNT_ID. Rows: 188.

| Column | Type | Comment |
|---|---|---|
| account_id | STRING |  |
| account_nm | STRING |  |
| parent_account_id | STRING |  |
| acct_typ | STRING |  |
| state | STRING |  |
| zip3 | STRING |  |

### `pharma_demo.core.prescriber`

Prescriber master with decile, affiliated account and territory. Rows: 400.

| Column | Type | Comment |
|---|---|---|
| prscrbr_me | STRING |  |
| npi | STRING |  |
| prscrbr_nm | STRING |  |
| spclty | STRING |  |
| decile | INT |  |
| account_id | STRING |  |
| terr_id | STRING |  |

### `pharma_demo.core.territory`

Rows: 24.

| Column | Type | Comment |
|---|---|---|
| terr_id | STRING |  |
| terr_nm | STRING |  |
| district_id | STRING |  |

### `pharma_demo.core.rep_roster`

Rows: 54.

| Column | Type | Comment |
|---|---|---|
| rep_id | STRING |  |
| rep_nm | STRING |  |
| terr_id | STRING |  |
| district_id | STRING |  |
| team | STRING |  |

### `pharma_demo.core.call_act`

Rep call activity from CRM. Rows: 5409.

| Column | Type | Comment |
|---|---|---|
| call_id | STRING |  |
| rep_id | STRING |  |
| prscrbr_me | STRING |  |
| call_dt | DATE |  |
| call_typ | STRING |  |

### `pharma_demo.core.call_plan`

Quarterly call plan (target lists) per rep and prescriber. Rows: 688.

| Column | Type | Comment |
|---|---|---|
| rep_id | STRING |  |
| prscrbr_me | STRING |  |
| fqtr | STRING |  |
| plan_calls | INT |  |
| target_typ | STRING |  |

### `pharma_demo.core.ic_goal`

Incentive-compensation TRx goals per rep, brand and fiscal quarter. Rows: 54.

| Column | Type | Comment |
|---|---|---|
| rep_id | STRING |  |
| brand_nm | STRING |  |
| fqtr | STRING |  |
| trx_goal | INT |  |

### `pharma_demo.core.payer_spine`

Plan -> payer -> PBM -> channel spine. One row per plan. Rows: 53.

| Column | Type | Comment |
|---|---|---|
| plan_id | STRING |  |
| plan_nm | STRING |  |
| payer_id | STRING |  |
| payer_nm | STRING |  |
| pbm_nm | STRING |  |
| chnl_cd | STRING |  |

### `pharma_demo.mart.pyr_shr_wk`

Rows: 3120.

| Column | Type | Comment |
|---|---|---|
| wk_end_dt | DATE |  |
| chnl_cd | STRING |  |
| mkt_def | STRING |  |
| brand_nm | STRING |  |
| brand_trx | INT |  |
| mkt_trx | INT |  |
| shr_pct | DOUBLE |  |

### `pharma_demo.mart.pyr_shr_wk_old`

Rows: 3120.

| Column | Type | Comment |
|---|---|---|
| wk_end_dt | DATE |  |
| chnl_cd | STRING |  |
| brand_nm | STRING |  |
| brnd_trx | INT |  |
| tot_trx | INT |  |
| share | DOUBLE |  |
| last_refresh | DATE |  |

### `pharma_demo.raw_3p.rxt_wkly`

Rows: 259059.

| Column | Type | Comment |
|---|---|---|
| wk_end_dt | DATE |  |
| prscrbr_me | STRING |  |
| prod_ndc11 | STRING |  |
| plan_id | STRING |  |
| chnl_cd | STRING |  |
| trx_qty | INT |  |
| nrx_qty | INT |  |

### `pharma_demo.raw_3p.clmlns_adj`

Rows: 322726.

| Column | Type | Comment |
|---|---|---|
| clm_id | STRING |  |
| clm_dt | DATE |  |
| prod_ndc11 | STRING |  |
| plan_id | STRING |  |
| adj_stat | STRING |  |
| rej_rsn_cd | STRING |  |
| subst_ndc11 | STRING |  |
| oop_amt | DOUBLE |  |
| buydn_amt | DOUBLE |  |
| sec_pyr_flg | STRING |  |
| pat_typ | STRING |  |
| abndn_flg | STRING |  |

### `pharma_demo.raw_3p.clmlns_adj_bkp_2025`

Rows: 77858.

| Column | Type | Comment |
|---|---|---|
| clm_id | STRING |  |
| clm_dt | DATE |  |
| prod_ndc11 | STRING |  |
| plan_id | STRING |  |
| adj_stat | STRING |  |
| rej_rsn_cd | STRING |  |
| subst_ndc11 | STRING |  |
| oop_amt | DOUBLE |  |
| buydn_amt | DOUBLE |  |
| sec_pyr_flg | STRING |  |
| pat_typ | STRING |  |
| abndn_flg | STRING |  |

### `pharma_demo.raw_3p.pathpt_lvl`

Rows: 128961.

| Column | Type | Comment |
|---|---|---|
| pat_key | STRING |  |
| clm_dt | DATE |  |
| prod_ndc11 | STRING |  |
| prscrbr_me | STRING |  |
| plan_id | STRING |  |
| abndn_flg | STRING |  |

### `pharma_demo.raw_3p.fmly_map`

Rows: 636.

| Column | Type | Comment |
|---|---|---|
| plan_id | STRING |  |
| prod_ndc11 | STRING |  |
| cvg_tier | STRING |  |
| pa_req_flg | STRING |  |
| step_req_flg | STRING |  |
| covered_lives | BIGINT |  |

### `pharma_demo.ref.rej_code`

Rows: 16.

| Column | Type | Comment |
|---|---|---|
| rej_rsn_cd | STRING |  |
| rej_desc | STRING |  |
| rej_grp | STRING |  |

### `pharma_demo.ref.chnl`

Rows: 6.

| Column | Type | Comment |
|---|---|---|
| chnl_cd | STRING |  |
| chnl_nm | STRING |  |

### `pharma_demo.ref.cvg_tier`

Rows: 5.

| Column | Type | Comment |
|---|---|---|
| cvg_tier | STRING |  |
| cvg_tier_desc | STRING |  |

### `pharma_demo.sandbox.old_decile_2024`

Rows: 470.

| Column | Type | Comment |
|---|---|---|
| id | BIGINT |  |
| val1 | DOUBLE |  |
| val2 | BIGINT |  |
| note | STRING |  |

### `pharma_demo.sandbox.kpi_bkp_0412`

Rows: 120.

| Column | Type | Comment |
|---|---|---|
| id | BIGINT |  |
| val1 | DOUBLE |  |
| val2 | BIGINT |  |
| note | STRING |  |

### `pharma_demo.sandbox.pull_for_jen`

Rows: 310.

| Column | Type | Comment |
|---|---|---|
| id | BIGINT |  |
| val1 | DOUBLE |  |
| val2 | BIGINT |  |
| note | STRING |  |

### `pharma_demo.sandbox.mm_flag_test`

Rows: 90.

| Column | Type | Comment |
|---|---|---|
| id | BIGINT |  |
| val1 | DOUBLE |  |
| val2 | BIGINT |  |
| note | STRING |  |

### `pharma_demo.sandbox.seg_model_out`

Rows: 400.

| Column | Type | Comment |
|---|---|---|
| id | BIGINT |  |
| val1 | DOUBLE |  |
| val2 | BIGINT |  |
| note | STRING |  |

### `pharma_demo.sandbox.hub_pa_status`

Rows: 800.

| Column | Type | Comment |
|---|---|---|
| case_id | STRING |  |
| prscrbr_me | STRING |  |
| prod | STRING |  |
| pa_status | STRING |  |
| open_dt | DATE |  |

### `pharma_demo.sandbox.copay_card_test`

Rows: 2000.

| Column | Type | Comment |
|---|---|---|
| clm_id | STRING |  |
| oop_amt | DOUBLE |  |
| buydn_amt | DOUBLE |  |

### `pharma_demo.sandbox.analyst_xyz_pull`

Rows: 66518.

| Column | Type | Comment |
|---|---|---|
| wk_end_dt | DATE |  |
| prscrbr_me | STRING |  |
| ndc | STRING |  |
| plan_id | STRING |  |
| chnl_cd | STRING |  |
| trx | INT |  |
| nrx | INT |  |

### `pharma_demo.sandbox.lacrivia_shr_scratch`

Rows: 52.

| Column | Type | Comment |
|---|---|---|
| wk_end_dt | DATE |  |
| trx_qty | INT |  |
| tot | INT |  |
| lac_shr | DOUBLE |  |

## Fabric

### `supply_demo.dbo.material`

Rows: 3422.

| Column | Type | Comment |
|---|---|---|
| MATERIAL_ID | STRING |  |
| MATERIAL_DESC | STRING |  |
| MATERIAL_TYP | STRING |  |
| PACK_SZ | STRING |  |

### `supply_demo.dbo.bom`

Rows: 7292.

| Column | Type | Comment |
|---|---|---|
| PARENT_MATERIAL_ID | STRING |  |
| CHILD_MATERIAL_ID | STRING |  |
| QTY_PER | DECIMAL(18,6) |  |
| EFF_FROM | DATE |  |
| EFF_TO | DATE |  |

### `supply_demo.dbo.bom_flat_legacy`

Rows: 33604.

| Column | Type | Comment |
|---|---|---|
| FG_MATERIAL_ID | STRING |  |
| COMPONENT_MATERIAL_ID | STRING |  |
| SUPPLIER_ID | STRING |  |
| LAST_SYNC_DT | DATE |  |

### `supply_demo.dbo.supplier`

Rows: 270.

| Column | Type | Comment |
|---|---|---|
| SUPPLIER_ID | STRING |  |
| SUPPLIER_NM | STRING |  |
| COUNTRY | STRING |  |
| TIER | INT |  |

### `supply_demo.dbo.supplier_material`

Rows: 5274.

| Column | Type | Comment |
|---|---|---|
| SUPPLIER_ID | STRING |  |
| MATERIAL_ID | STRING |  |
| QUALIFIED_FLG | STRING |  |
| PRIMARY_FLG | STRING |  |

### `supply_demo.dbo.plant`

Rows: 4.

| Column | Type | Comment |
|---|---|---|
| PLANT_ID | STRING |  |
| PLANT_NM | STRING |  |
| COUNTRY | STRING |  |

### `supply_demo.dbo.plant_material`

Rows: 1393.

| Column | Type | Comment |
|---|---|---|
| PLANT_ID | STRING |  |
| MATERIAL_ID | STRING |  |

### `supply_demo.dbo.material_ndc_xref`

Rows: 85.

| Column | Type | Comment |
|---|---|---|
| MATERIAL_ID | STRING |  |
| NDC | STRING |  |

### `supply_demo.dbo.purch_ord`

Rows: 5601.

| Column | Type | Comment |
|---|---|---|
| PO_ID | STRING |  |
| SUPPLIER_ID | STRING |  |
| MATERIAL_ID | STRING |  |
| ORDER_DT | DATE |  |
| PROMISED_SHIP_DT | DATE |  |
| ACTUAL_SHIP_DT | DATE |  |
| QTY | INT |  |
| STATUS | STRING |  |

### `supply_demo.dbo.purch_ord_archive`

Rows: 618.

| Column | Type | Comment |
|---|---|---|
| PO_ID | STRING |  |
| SUPPLIER_ID | STRING |  |
| MATERIAL_ID | STRING |  |
| ORDER_DT | DATE |  |
| PROMISED_SHIP_DT | DATE |  |
| ACTUAL_SHIP_DT | DATE |  |
| QTY | INT |  |
| STATUS | STRING |  |

### `supply_demo.dbo.dc`

Rows: 3.

| Column | Type | Comment |
|---|---|---|
| DC_ID | STRING |  |
| DC_NM | STRING |  |
| REGION | STRING |  |

### `supply_demo.dbo.dc_inv`

Rows: 390.

| Column | Type | Comment |
|---|---|---|
| DC_ID | STRING |  |
| MATERIAL_ID | STRING |  |
| SNAPSHOT_DT | DATE |  |
| ON_HAND_UNITS | INT |  |
| SAFETY_STOCK_UNITS | INT |  |

### `supply_demo.dbo.whslr`

Rows: 5.

| Column | Type | Comment |
|---|---|---|
| WHSLR_ID | STRING |  |
| WHSLR_NM | STRING |  |
| REGION | STRING |  |

### `supply_demo.dbo.whslr_ship`

Rows: 6550.

| Column | Type | Comment |
|---|---|---|
| SHIP_ID | STRING |  |
| DC_ID | STRING |  |
| WHSLR_ID | STRING |  |
| MATERIAL_ID | STRING |  |
| SHIP_DT | DATE |  |
| UNITS | INT |  |
