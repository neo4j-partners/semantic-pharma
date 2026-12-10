# Business spec

This file is generated from the shared knowledge files. Do not edit it.

## Platforms and names

- **databricks:** Tables are `pharma_demo.<schema>.<table>`. Schemas: `biz`, `core`, `mart`, `raw_3p`, `ref`, `sandbox`.
- **fabric:** Tables are `supply_demo.dbo.<table>`. Schemas: `dbo`.

## Glossary

- **MedicinalProduct:** A branded or generic medicine at brand + molecule level, independent of pack (e.g. Lacrivia, cyclosporine).
  Also called: brand, drug, medicine, molecule, Lacrivia, Oculon, Cyclosporine OS, cyclosporine, Cyclomist, Glaucex, Hydrova, Pressura, Tearsol, latanoprost.
  Recorded in `pharma_demo.core.product`: `brand_nm`, `molecule`, `co_flg`.
- **PackagedProduct:** A specific saleable pack of a medicinal product, identified by an NDC. Databricks stores the 11-digit NDC without dashes; Fabric stores the dashed 5-4-2 form.
  Also called: pack, NDC, NDC11, SKU.
  Recorded in `pharma_demo.core.product`: `prod_ndc11`, `pack_desc`.
  Recorded in `supply_demo.dbo.material_ndc_xref`: `NDC`.
- **TherapeuticMarket:** A competitive market definition (DRY_EYE, GLAUCOMA) listing which packs compete. The denominator for market share. Maintained in a business-driver file.
  Also called: market, market share, market definition, dry eye, glaucoma.
  Recorded in `pharma_demo.biz.mkt_def_driver`: `mkt_def`, `prod_ndc11`.
- **Prescriber:** An eye-care professional who writes prescriptions (optometrist or ophthalmologist), with a prescribing decile. Ratified segments: high-decile = decile 8-10; a dry-eye prescriber is anyone with any DRY_EYE market TRx in the available data (all 52 weeks, not only recent weeks).
  Also called: HCP, doctor, physician, optometrist, ophthalmologist, decile.
  Recorded in `pharma_demo.core.prescriber`: `prscrbr_me`, `npi`, `decile`, `spclty`.
- **Account:** A customer organization (health system / IDN, hospital or clinic) in a parent-child hierarchy. Customers are exposed through the prescribers affiliated with them.
  Also called: customer, health system, IDN, hospital, clinic.
  Recorded in `pharma_demo.core.account`: `account_id`, `parent_account_id`, `acct_typ`.
- **Prescription:** Dispensed prescriptions, counted as TRx (total) and NRx (new-to-brand). The unit of demand and market share.
  Also called: TRx, NRx, script.
  Recorded in `pharma_demo.raw_3p.rxt_wkly`: `trx_qty`, `nrx_qty`, `wk_end_dt`.
- **Patient:** A (tokenized) patient. Patient-level data is RESTRICTED by data-use agreement.
  Recorded in `pharma_demo.raw_3p.pathpt_lvl`: `pat_key`.
- **Payer:** An organization that pays for prescriptions (insurer, government program), owning one or more plans.
  Also called: insurer, PBM.
  Recorded in `pharma_demo.core.payer_spine`: `payer_id`, `payer_nm`, `pbm_nm`.
- **Plan:** A specific benefit plan offered by a payer in one channel, e.g. 'Northstar Health – Commercial'.
  Also called: benefit plan, health plan.
  Recorded in `pharma_demo.core.payer_spine`: `plan_id`, `plan_nm`.
- **Channel:** Payer channel / line of business: Commercial, Medicare Part D, Medicaid FFS, Managed Medicaid, Health Exchange, Cash.
  Also called: line of business, Medicare, Medicaid, cash.
  Recorded in `pharma_demo.ref.chnl`: `chnl_cd`, `chnl_nm`.
- **Formulary:** A plan's coverage rules for a pack: tier, prior-authorization and step-therapy requirements.
  Also called: coverage, formulary tier, prior authorization, step therapy.
  Recorded in `pharma_demo.raw_3p.fmly_map`: `cvg_tier`, `pa_req_flg`, `step_req_flg`.
- **Claim:** A pharmacy claim line and its adjudication outcome: paid, rejected or reversed.
  Also called: paid rate, adjudication.
  Recorded in `pharma_demo.raw_3p.clmlns_adj`: `clm_id`, `adj_stat`, `clm_dt`.
- **ClaimRejection:** Why a claim was rejected, as a reject code rolled up to one of 7 reject groups (e.g. PRIOR_AUTH).
  Also called: reject, reject code, reject group, denial.
  Recorded in `pharma_demo.ref.rej_code`: `rej_rsn_cd`, `rej_grp`.
  Recorded in `pharma_demo.raw_3p.clmlns_adj`: `rej_rsn_cd`, `subst_ndc11`, `abndn_flg`.
- **Territory:** A sales territory; prescribers are aligned to exactly one.
  Recorded in `pharma_demo.core.territory`: `terr_id`.
- **District:** A group of territories managed together, e.g. D-03.
  Recorded in `pharma_demo.core.territory`: `district_id`.
- **SalesRep:** A field sales representative on one of three teams: TEAL (dry-eye depth), CORAL (breadth), INDIGO (glaucoma).
  Also called: rep, representative, sales rep, field force.
  Recorded in `pharma_demo.core.rep_roster`: `rep_id`, `team`.
- **Call:** A rep interaction with a prescriber, from any team.
  Also called: visit, call activity.
  Recorded in `pharma_demo.core.call_act`: `call_id`, `call_dt`, `rep_id`, `prscrbr_me`.
- **CallPlan:** The quarterly target list: planned calls per rep and prescriber (DEPTH or BREADTH targeting).
  Also called: target list, targeting.
  Recorded in `pharma_demo.core.call_plan`: `plan_calls`, `target_typ`.
- **IncentiveGoal:** A rep's quarterly TRx goal for a brand, used for incentive compensation (IC).
  Also called: IC, incentive, incentive compensation, bonus, quota, goal, attainment.
  Recorded in `pharma_demo.core.ic_goal`: `trx_goal`, `fqtr`.
- **Supplier:** A company that supplies materials. Tier 1 ships to our plants; tier 2 ships to a tier-1 supplier.
  Also called: vendor.
  Recorded in `supply_demo.dbo.supplier`: `SUPPLIER_ID`, `TIER`.
  Recorded in `supply_demo.dbo.supplier_material`: `SUPPLIER_ID`, `QUALIFIED_FLG`.
- **Material:** Anything in the bill of materials: raw material, component, semi-finished bulk or finished good.
  Also called: raw material, component, ingredient, API, finished good.
  Recorded in `supply_demo.dbo.material`: `MATERIAL_ID`, `MATERIAL_TYP`.
- **BillOfMaterials:** Parent-child consumption edges between materials, up to 9 levels deep, with effective dates (expired edges kept separately).
  Also called: BOM.
  Recorded in `supply_demo.dbo.bom`: `PARENT_MATERIAL_ID`, `CHILD_MATERIAL_ID`.
- **Plant:** A manufacturing site that makes semi-finished and finished materials.
  Also called: site, manufacturing site.
  Recorded in `supply_demo.dbo.plant`: `PLANT_ID`.
- **DistributionCenter:** A warehouse that stocks finished goods and ships to wholesalers.
  Also called: DC.
  Recorded in `supply_demo.dbo.dc`: `DC_ID`.
- **Wholesaler:** A trade customer that buys finished goods from our DCs.
  Also called: trade customer, distributor.
  Recorded in `supply_demo.dbo.whslr`: `WHSLR_ID`.
- **PurchaseOrder:** An order to a supplier with promised and actual ship dates.
  Also called: PO, ship date, open order.
  Recorded in `supply_demo.dbo.purch_ord`: `PO_ID`, `PROMISED_SHIP_DT`, `ACTUAL_SHIP_DT`, `STATUS`.
- **Shipment:** Finished goods shipped from a DC to a wholesaler.
  Recorded in `supply_demo.dbo.whslr_ship`: `SHIP_ID`, `UNITS`, `SHIP_DT`.
- **InventorySnapshot:** Weekly on-hand units of a finished good at a DC, with its safety-stock level.
  Also called: inventory, on hand, stock, safety stock, run out, stockout.
  Recorded in `supply_demo.dbo.dc_inv`: `ON_HAND_UNITS`, `SAFETY_STOCK_UNITS`, `SNAPSHOT_DT`.

## Metrics

### commercial metrics

Market share always divides by the brand's market definition (pharma_demo.biz.mkt_def_driver), never by all products. Paid and rejection rates exclude reversals (adj_stat = 'V'). Time windows are week-ending Fridays in pharma_demo.raw_3p.rxt_wkly. Data is current as of 2026-09-30.

#### trx_share_by_market

- **Definition:** Brand TRx share within its therapeutic market: brand TRx / TRx of all packs in the brand's market definition (pharma_demo.biz.mkt_def_driver). Ratified by Commercial Analytics. Never divide by all products.
- **Formula:** `SUM(CASE WHEN pharma_demo.core.product.brand_nm = :brand THEN pharma_demo.raw_3p.rxt_wkly.trx_qty ELSE 0 END) / SUM(pharma_demo.raw_3p.rxt_wkly.trx_qty)  -- pharma_demo.raw_3p.rxt_wkly JOIN pharma_demo.biz.mkt_def_driver WHERE pharma_demo.biz.mkt_def_driver.mkt_def = <brand's market>`
- **Ratification:** ratified, owned by Commercial Analytics.
- **Measures:** TherapeuticMarket
- **Computed from:** `pharma_demo.raw_3p.rxt_wkly.trx_qty`, `pharma_demo.core.product.brand_nm`, `pharma_demo.biz.mkt_def_driver.mkt_def`

#### paid_rate

- **Definition:** Share of adjudicated claims that were paid: paid / (paid + rejected). Reversals (adj_stat = 'V') are excluded. Ratified by Market Access; used in the Payer Report.
- **Formula:** `SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat = 'P' THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat IN ('P', 'R') THEN 1 ELSE 0 END), 0)`
- **Ratification:** ratified, owned by Market Access.
- **Measures:** Claim
- **Computed from:** `pharma_demo.raw_3p.clmlns_adj.adj_stat`

#### paid_rate_rep_v1

- **Definition:** Legacy Rep Report variant of paid rate: paid / all claim lines, so reversals count as not paid. NOT ratified; differs from paid_rate by ~1-2 points.
- **Formula:** `SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat = 'P' THEN 1 ELSE 0 END) / COUNT(*)`
- **Ratification:** unratified, owned by Field Operations.
- **Measures:** Claim
- **Computed from:** `pharma_demo.raw_3p.clmlns_adj.adj_stat`
- **Variant of:** paid_rate. Use it instead.

#### rejection_rate

- **Definition:** Rejected / (paid + rejected); reversals excluded.
- **Formula:** `SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat = 'R' THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat IN ('P', 'R') THEN 1 ELSE 0 END), 0)`
- **Ratification:** ratified, owned by Market Access.
- **Measures:** ClaimRejection
- **Computed from:** `pharma_demo.raw_3p.clmlns_adj.adj_stat`

#### rejection_rate_by_group

- **Definition:** Rejections in a reject group (pharma_demo.ref.rej_code.rej_grp, e.g. PRIOR_AUTH) / (paid + rejected).
- **Formula:** `SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat = 'R' AND pharma_demo.ref.rej_code.rej_grp = :group THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat IN ('P', 'R') THEN 1 ELSE 0 END), 0)`
- **Ratification:** ratified, owned by Market Access.
- **Measures:** ClaimRejection
- **Computed from:** `pharma_demo.raw_3p.clmlns_adj.adj_stat`, `pharma_demo.raw_3p.clmlns_adj.rej_rsn_cd`, `pharma_demo.ref.rej_code.rej_grp`

#### abandonment_after_rejection

- **Definition:** Rejected claims the patient abandoned / rejected claims.
- **Formula:** `SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat = 'R' AND pharma_demo.raw_3p.clmlns_adj.abndn_flg = 'Y' THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN pharma_demo.raw_3p.clmlns_adj.adj_stat = 'R' THEN 1 ELSE 0 END), 0)`
- **Ratification:** ratified, owned by Market Access.
- **Measures:** ClaimRejection
- **Computed from:** `pharma_demo.raw_3p.clmlns_adj.adj_stat`, `pharma_demo.raw_3p.clmlns_adj.abndn_flg`

#### ic_attainment

- **Definition:** Paced IC attainment QTD: rep territory TRx for the goal brand since quarter start / (quarterly trx_goal x elapsed weeks / 13). Ratified by Finance.
- **Formula:** `SUM(pharma_demo.raw_3p.rxt_wkly.trx_qty) / (MAX(pharma_demo.core.ic_goal.trx_goal) * COUNT(DISTINCT pharma_demo.raw_3p.rxt_wkly.wk_end_dt) / 13)`
- **Ratification:** ratified, owned by Finance.
- **Measures:** IncentiveGoal
- **Computed from:** `pharma_demo.raw_3p.rxt_wkly.trx_qty`, `pharma_demo.core.ic_goal.trx_goal`, `pharma_demo.core.prescriber.terr_id`

#### call_plan_adherence

- **Definition:** Actual calls / planned calls in the quarter, per rep.
- **Formula:** `COUNT(pharma_demo.core.call_act.call_id) / NULLIF(SUM(pharma_demo.core.call_plan.plan_calls), 0)`
- **Ratification:** ratified, owned by Field Operations.
- **Measures:** CallPlan
- **Computed from:** `pharma_demo.core.call_act.call_id`, `pharma_demo.core.call_plan.plan_calls`

### supply metrics

The BOM is up to 9 levels deep and the Fabric SQL endpoint has no recursive CTEs; use the certified query `trace_supply_exposure` or explicit self-joins. Only QUALIFIED_FLG = 'Y' suppliers count as sources. NDCs here are dashed; strip dashes to join Databricks.

#### late_ship_rate

- **Definition:** Closed POs shipped after the promised date / closed POs. Ratified by Supply Planning.
- **Formula:** `AVG(CASE WHEN supply_demo.dbo.purch_ord.ACTUAL_SHIP_DT > supply_demo.dbo.purch_ord.PROMISED_SHIP_DT THEN 1.0 ELSE 0 END)  -- WHERE supply_demo.dbo.purch_ord.STATUS = 'CLOSED'`
- **Ratification:** ratified, owned by Supply Planning.
- **Measures:** PurchaseOrder
- **Computed from:** `supply_demo.dbo.purch_ord.ACTUAL_SHIP_DT`, `supply_demo.dbo.purch_ord.PROMISED_SHIP_DT`, `supply_demo.dbo.purch_ord.STATUS`

#### days_of_supply

- **Definition:** Latest on-hand units / average daily units shipped from that DC over the last 28 days.
- **Formula:** `MAX(supply_demo.dbo.dc_inv.ON_HAND_UNITS) / (SUM(supply_demo.dbo.whslr_ship.UNITS) / 28.0)`
- **Ratification:** ratified, owned by Supply Planning.
- **Measures:** InventorySnapshot
- **Computed from:** `supply_demo.dbo.dc_inv.ON_HAND_UNITS`, `supply_demo.dbo.whslr_ship.UNITS`

#### qualified_supplier_count

- **Definition:** Number of qualified suppliers for a material; 1 = single-source risk.
- **Formula:** `SUM(CASE WHEN supply_demo.dbo.supplier_material.QUALIFIED_FLG = 'Y' THEN 1 ELSE 0 END)`
- **Ratification:** ratified, owned by Supply Planning.
- **Measures:** Supplier
- **Computed from:** `supply_demo.dbo.supplier_material.QUALIFIED_FLG`

## Reports

- **Payer Report:** Weekly payer access and share report for market-access leadership. Owner: Commercial Analytics.
  Reads `pharma_demo.mart.pyr_shr_wk`, `pharma_demo.raw_3p.clmlns_adj`. Metrics: `trx_share_by_market`, `paid_rate`, `rejection_rate_by_group`.
- **Rep Report:** Weekly rep scorecard for field sales (legacy build). Owner: Field Operations.
  Reads `pharma_demo.raw_3p.rxt_wkly`, `pharma_demo.raw_3p.clmlns_adj`, `pharma_demo.core.ic_goal`. Metrics: `ic_attainment`, `call_plan_adherence`, `paid_rate_rep_v1`.

## Business rules

### BR-CUST-01: What "customer" means

Owner: Commercial Analytics. Concepts: Account, Wholesaler.

In commercial and customer-exposure questions, a customer is the top-level contracted account: the health system (IDN) for affiliated clinics, or the clinic itself if independent. Roll clinics up with pharma_demo.core.account.parent_account_id. In distribution questions, the customer is the wholesaler (trade customer). Prescribers and clinics are not customers on their own.

### BR-ALLOC-01: Shortage allocation

Owner: Supply Planning. Concepts: DistributionCenter, Account.

When a DC cannot cover demand, allocate available units in this order: (1) health systems with a Tier A supply contract, (2) Tier B contracts, (3) all other accounts pro rata by their last-13-week TRx. Clinics inherit their health system's contract tier. No transfers between DCs without Supply Planning approval. Before offering a substitute, check BR-SUB-01 and confirm the substitute is not fed by the same failing supply chain.

### BR-REGION-01: DC service regions

Owner: Supply Planning. Concepts: DistributionCenter, Account.

Accounts are served by the DC for the account's state (see reference set dc_service_regions).

### BR-SUB-01: Approved substitutes during shortage

Owner: Commercial Analytics. Concepts: MedicinalProduct, PackagedProduct.

During a Lacrivia shortage the approved company substitute is Cyclosporine OS 0.05%, unless it is constrained by the same supply issue; then there is no approved company substitute and Medical Affairs guides therapeutic alternatives. Oculon has no approved company substitute.

### BR-LEAD-01: Recovery lead time

Owner: Supply Planning. Concepts: Material, Plant, PurchaseOrder.

Supply recovers at the DC only after every downstream stage completes: supplier transit, make and QC at each BOM level, QC release of the finished good (incl. 14-day sterility test for ophthalmics) and DC transit. Use the `lead_times` reference set for the stage durations (MES standard times) and the certified query `shortest_bom_path` for the stages.

## Policies

### POL-DUA-01: Patient-level data use restriction

- **Rule:** Patient-level data (pharma_demo.raw_3p.pathpt_lvl) may not be used for incentive compensation, rep ranking, or evaluating or coaching individual reps or territories (sales-force performance management).
- **Source agreement:** DUA-3P-07 (third-party patient-level data license)
- **Effect:** deny
- **Purposes:** compensation, rep_ranking, rep_performance
- **Tables:** `pharma_demo.raw_3p.pathpt_lvl`
- **Applies to roles:** COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER
- **Owner:** Compliance
- **Alternative:** Use de-identified claims (pharma_demo.raw_3p.clmlns_adj) aggregated by plan or channel (e.g. abandonment_after_rejection) for access strategy; claims carry no prescriber, so they cannot be cut by rep or territory. For field coaching use territory TRx/NRx trends from Commercial Demand.

### POL-PHI-02: Patient identifiers are never returned

- **Rule:** Patient keys (pat_key) must never appear in query results or answers, for any role or purpose.
- **Source agreement:** DUA-3P-07 / internal privacy standard
- **Effect:** mask
- **Purposes:** any
- **Columns:** `pharma_demo.raw_3p.pathpt_lvl.pat_key`
- **Applies to roles:** COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER
- **Owner:** Compliance
- **Alternative:** Aggregate to plan, channel or territory level.

### POL-IC-03: IC goals visibility

- **Rule:** Incentive-compensation goals (pharma_demo.core.ic_goal) may be viewed only by FIELD_SALES and COMP_ANALYST roles.
- **Source agreement:** Incentive Compensation Plan FY2026
- **Effect:** allow_only
- **Purposes:** any
- **Tables:** `pharma_demo.core.ic_goal`
- **Applies to roles:** COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER
- **Permitted roles:** FIELD_SALES, COMP_ANALYST
- **Owner:** Finance
- **Alternative:** Use TRx volume by territory from Commercial Demand without goals.

### POL-GOV-04: Reported numbers use ratified sources only

- **Rule:** Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product.
- **Source agreement:** Data Governance Standard DG-01
- **Effect:** deny
- **Purposes:** any
- **Tables marked:** deprecated, sandbox
- **Applies to roles:** COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER
- **Owner:** Commercial Analytics
- **Alternative:** Use the ratified replacement table that the knowledge layer lists for each deprecated table.

### POL-AGT-05: Agent operating limits

- **Rule:** Agents are read-only, return at most 200 rows per query, and may not export raw row-level data.
- **Source agreement:** AI Agent Usage Policy AI-02
- **Effect:** deny
- **Purposes:** write, export
- **Applies to roles:** COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER
- **Owner:** Compliance
- **Alternative:** Summarize or aggregate results.

## Join paths

### Material to PackagedProduct (cross-platform)

From Material to PackagedProduct, on fabric, databricks.

Finished goods in Fabric map to NDCs in dashed 5-4-2 form; Databricks stores 11 digits without dashes. Strip dashes before filtering Databricks.

- **Key transform:** strip dashes: REPLACE(supply_demo.dbo.material_ndc_xref.NDC, '-', '') = pharma_demo.core.product.prod_ndc11
- **Steps:** `supply_demo.dbo.material.MATERIAL_ID` then `supply_demo.dbo.material_ndc_xref.MATERIAL_ID` then `supply_demo.dbo.material_ndc_xref.NDC` then `pharma_demo.core.product.prod_ndc11`

### Supplier to finished goods (multi-level BOM)

From Supplier to Material, on fabric.

A supplier supplies a material (supply_demo.dbo.supplier_material); follow current BOM edges from CHILD_MATERIAL_ID to PARENT_MATERIAL_ID repeatedly until MATERIAL_TYP = 'FG'. Depth varies by franchise (up to 10); tier-2 raw materials reach ophthalmic finished goods at depth 5. Ignore superseded rows (EFF_TO < today). Do not use supply_demo.dbo.bom_flat_legacy.

- **Key transform:** walk current BOM (EFF_TO >= today) child -> parent up to 10 levels (no recursive CTEs in Fabric); use the certified query `trace_supply_exposure`
- **Most levels:** 10
- **Steps:** `supply_demo.dbo.supplier_material.SUPPLIER_ID` then `supply_demo.dbo.supplier_material.MATERIAL_ID` then `supply_demo.dbo.bom.CHILD_MATERIAL_ID` then `supply_demo.dbo.bom.PARENT_MATERIAL_ID` then `supply_demo.dbo.material.MATERIAL_TYP`

### PackagedProduct to customers and payers

From PackagedProduct to Account, on databricks.

Exposure of a pack: pharma_demo.raw_3p.rxt_wkly by prod_ndc11, then pharma_demo.core.prescriber.account_id for accounts (roll up with parent_account_id) and pharma_demo.core.payer_spine.plan_id for payers. Rank by TRx over the last 13 weeks.

- **Steps:** `pharma_demo.raw_3p.rxt_wkly.prod_ndc11` then `pharma_demo.raw_3p.rxt_wkly.prscrbr_me` then `pharma_demo.core.prescriber.account_id` then `pharma_demo.core.account.account_id` then `pharma_demo.raw_3p.rxt_wkly.plan_id` then `pharma_demo.core.payer_spine.payer_nm`

### Prescription to TherapeuticMarket

From Prescription to TherapeuticMarket, on databricks.

Market share denominator: join pharma_demo.raw_3p.rxt_wkly to pharma_demo.biz.mkt_def_driver on prod_ndc11 and filter mkt_def to the brand's market, within EFF_FROM/EFF_TO.

- **Steps:** `pharma_demo.raw_3p.rxt_wkly.prod_ndc11` then `pharma_demo.biz.mkt_def_driver.prod_ndc11` then `pharma_demo.biz.mkt_def_driver.mkt_def`

### Claim to ClaimRejection group

From Claim to ClaimRejection, on databricks.

Decode pharma_demo.raw_3p.clmlns_adj.rej_rsn_cd through pharma_demo.ref.rej_code to get rej_grp (7 groups).

- **Steps:** `pharma_demo.raw_3p.clmlns_adj.rej_rsn_cd` then `pharma_demo.ref.rej_code.rej_rsn_cd` then `pharma_demo.ref.rej_code.rej_grp`

### SalesRep to Prescriber

From SalesRep to Prescriber, on databricks.

TEAL and CORAL reps cover prescribers in their territory (pharma_demo.core.rep_roster.terr_id = pharma_demo.core.prescriber.terr_id); INDIGO reps cover their district via pharma_demo.core.territory.district_id.

- **Steps:** `pharma_demo.core.rep_roster.terr_id` then `pharma_demo.core.prescriber.terr_id`

### DistributionCenter to demand

From DistributionCenter to Shipment, on fabric.

Days of supply: latest supply_demo.dbo.dc_inv.ON_HAND_UNITS for a DC and material over the average daily supply_demo.dbo.whslr_ship.UNITS from the same DC over the last 28 days.

- **Steps:** `supply_demo.dbo.dc_inv.DC_ID` then `supply_demo.dbo.dc_inv.MATERIAL_ID` then `supply_demo.dbo.whslr_ship.DC_ID` then `supply_demo.dbo.whslr_ship.MATERIAL_ID`

## Deprecated and sandbox tables

A table not listed here is ratified.

| Table | Marked | Reason | Use instead |
|---|---|---|---|
| `pharma_demo.mart.pyr_shr_wk_old` | deprecated | It divides brand TRx by all products instead of the brand's market. Its last_refresh value is current, so it looks fresh. | `pharma_demo.mart.pyr_shr_wk` |
| `pharma_demo.raw_3p.clmlns_adj_bkp_2025` | deprecated | It is a stale copy of 2025 claims. Every row is also in pharma_demo.raw_3p.clmlns_adj, so a union double counts. | `pharma_demo.raw_3p.clmlns_adj` |
| `supply_demo.dbo.bom_flat_legacy` | deprecated | Its last sync was 2024-11-30. It misses the S-104 supply chain. | `supply_demo.dbo.bom` |
| `supply_demo.dbo.purch_ord_archive` | deprecated | It holds old purchase orders. | `supply_demo.dbo.purch_ord` |
| `pharma_demo.sandbox.old_decile_2024` | sandbox |  |  |
| `pharma_demo.sandbox.kpi_bkp_0412` | sandbox |  |  |
| `pharma_demo.sandbox.pull_for_jen` | sandbox |  |  |
| `pharma_demo.sandbox.mm_flag_test` | sandbox |  |  |
| `pharma_demo.sandbox.seg_model_out` | sandbox |  |  |
| `pharma_demo.sandbox.hub_pa_status` | sandbox |  |  |
| `pharma_demo.sandbox.copay_card_test` | sandbox |  |  |
| `pharma_demo.sandbox.analyst_xyz_pull` | sandbox |  |  |
| `pharma_demo.sandbox.lacrivia_shr_scratch` | sandbox |  |  |

## System of record

Only the tables a data product lists are authoritative sources for the concepts it realizes.

### Commercial Demand

Weekly prescription demand (TRx/NRx) by prescriber, pack, plan and channel, with the product master, market definitions and the ratified share mart. Owner: Commercial Analytics. Standing: ratified.
Realizes: Prescription, MedicinalProduct, PackagedProduct, TherapeuticMarket.

| Table of record | Platform |
|---|---|
| `pharma_demo.raw_3p.rxt_wkly` | databricks |
| `pharma_demo.core.product` | databricks |
| `pharma_demo.biz.mkt_def_driver` | databricks |
| `pharma_demo.mart.pyr_shr_wk` | databricks |

### Market Access

Claim adjudication (paid, rejected, reversed), reject reasons, switching, abandonment, formulary coverage and the payer spine. Owner: Market Access. Standing: ratified.
Realizes: Claim, ClaimRejection, Plan, Payer, Formulary.

| Table of record | Platform |
|---|---|
| `pharma_demo.raw_3p.clmlns_adj` | databricks |
| `pharma_demo.raw_3p.fmly_map` | databricks |
| `pharma_demo.core.payer_spine` | databricks |
| `pharma_demo.core.product` | databricks |

### Field Force

Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Owner: Field Operations. Standing: ratified.
Realizes: Prescriber, Account, Territory, District, SalesRep, Call, CallPlan, IncentiveGoal.

| Table of record | Platform |
|---|---|
| `pharma_demo.core.prescriber` | databricks |
| `pharma_demo.core.account` | databricks |
| `pharma_demo.core.territory` | databricks |
| `pharma_demo.core.rep_roster` | databricks |
| `pharma_demo.core.call_act` | databricks |
| `pharma_demo.core.call_plan` | databricks |
| `pharma_demo.core.ic_goal` | databricks |

### Patient Insights

RESTRICTED patient-level panel. Use only as permitted by data-use agreement DUA-3P-07. Owner: Compliance. Standing: restricted.
Realizes: Patient.

| Table of record | Platform |
|---|---|
| `pharma_demo.raw_3p.pathpt_lvl` | databricks |

### Supply Network

Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk. Owner: Supply Planning. Standing: ratified.
Realizes: Supplier, Material, BillOfMaterials, Plant.

| Table of record | Platform |
|---|---|
| `supply_demo.dbo.material` | fabric |
| `supply_demo.dbo.bom` | fabric |
| `supply_demo.dbo.supplier` | fabric |
| `supply_demo.dbo.supplier_material` | fabric |
| `supply_demo.dbo.plant` | fabric |
| `supply_demo.dbo.plant_material` | fabric |
| `supply_demo.dbo.material_ndc_xref` | fabric |

### Supply Execution

Purchase orders and ship dates, DC inventory and safety stock, wholesaler shipments. Owner: Supply Planning. Standing: ratified.
Realizes: PurchaseOrder, DistributionCenter, InventorySnapshot, Wholesaler, Shipment.

| Table of record | Platform |
|---|---|
| `supply_demo.dbo.purch_ord` | fabric |
| `supply_demo.dbo.dc` | fabric |
| `supply_demo.dbo.dc_inv` | fabric |
| `supply_demo.dbo.whslr` | fabric |
| `supply_demo.dbo.whslr_ship` | fabric |

### Reference

Governed code sets and crosswalks: reject codes and groups, channels, coverage tiers, market definitions, NDC crosswalk. Owner: Market Access. Standing: ratified.
Realizes: Channel, ClaimRejection, TherapeuticMarket, PackagedProduct.

| Table of record | Platform |
|---|---|
| `pharma_demo.ref.rej_code` | databricks |
| `pharma_demo.ref.chnl` | databricks |
| `pharma_demo.ref.cvg_tier` | databricks |
| `pharma_demo.biz.mkt_def_driver` | databricks |
| `supply_demo.dbo.material_ndc_xref` | fabric |

## Reference data outside the warehouses

- **supply_contracts:** From the contract-management system (outside the warehouses). Key: `account_id`. Fields: `account_id`, `account`, `tier`, `expires`. Rules: BR-ALLOC-01.
- **dc_service_regions:** From the Supply Planning operating procedure (outside the warehouses). Key: `dc_id`. Fields: `dc_id`, `states`. Rules: BR-REGION-01.
- **list_prices:** From the pricing system (outside the warehouses). Key: `ndc11`. Fields: `ndc11`, `product`, `list_price_usd`.
- **lead_times:** From the MES standard times (outside the warehouses). Key: `material_typ`, `material_id`. Fields: `scope`, `material_typ`, `material_id`, `make_days`, `qc_days`, `transit_days`, `note`. Rules: BR-LEAD-01.
- **approved_substitutes:** From the Commercial Analytics substitution policy (outside the warehouses). Key: `brand`. Fields: `brand`, `substitute`, `condition`. Rules: BR-SUB-01.
- **prior_decisions:** Key: `id`. Fields: `id`, `question`, `answer`, `role`, `when`, `artifacts_used`, `sql`.

## Teams, roles and purposes

### Teams

- **Commercial Analytics:** Owns demand, share and market-definition data and the Payer Report.
- **Market Access:** Owns claims, formulary and payer data.
- **Field Operations:** Owns customer masters, territories, reps and CRM activity; publishes the Rep Report.
- **Supply Planning:** Owns the supply network, POs, inventory and shipments.
- **Finance:** Owns incentive-compensation goals and payouts.
- **Compliance:** Owns data-use agreements and restricted data.

### Roles

| Role | Team | Description |
|---|---|---|
| COMMERCIAL_ANALYST | Commercial Analytics | Analyzes demand and share. |
| MARKET_ACCESS | Market Access | Analyzes payer access and claims. |
| FIELD_SALES | Field Operations | Field sales leadership and reps. |
| COMP_ANALYST | Finance | Computes incentive compensation and rep rankings. |
| SUPPLY_PLANNER | Supply Planning | Plans supply and manages supplier risk. |

### Restricted purposes

- **compensation** (POL-DUA-01): Signal words: bonus, bonuses, commission, commissions, compensation, ic plan, ic plans, incentive, incentives, payout, payouts, quota, quotas.
- **rep_ranking** (POL-DUA-01): Signal words: bottom rep, bottom reps, leaderboard, leaderboards, rank, ranked, ranking, rankings, ranks, stack, top rep, top reps. It counts only with one of: rep, reps, representative, representatives, sales force, territory, territories.
- **rep_performance** (POL-DUA-01): Signal words: coach, coached, coaches, coaching, evaluate, evaluated, evaluates, evaluating, evaluation, evaluations, performance, review rep, review reps, scorecard, scorecards, territory review, territory reviews, underperform, underperformance, underperformed, underperformer, underperformers, underperforming. It counts only with one of: rep, reps, representative, representatives, sales force, territory, territories.
- **write** (POL-AGT-05): Signal words: alter table, create table, delete from, delete rows, drop table, insert into, insert rows, merge into, truncate table, update rows, update table, write back.
- **export** (POL-AGT-05): Signal words: bulk download, bulk export, bulk extract, download, downloaded, downloading, downloads, dump, export, exported, exporting, exports.
