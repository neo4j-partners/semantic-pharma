# Pharma schema

This document describes the pharma demo schema as it is today. It starts with an overview of the business and the parts of the schema. Sections 1 to 3 cover Databricks, Fabric and Neo4j. Sections 4 to 6 cover the traps, joins, rules, metrics and policies that agents must handle. The column reference and the source keys are at the end.

The generator in `src/pharma_data/spec.py` defines every table, column and type. The values in this document come from the generated data in `data/`.

## Overview

### The business

The company is a fictional ophthalmic drug maker. Its own brands are LACRIVIA and CYCLOSPORINE OS in dry eye, and OCULON in glaucoma. The data covers two therapeutic markets, DRY_EYE and GLAUCOMA. It holds 12 packaged products. Five are company packs and seven are competitor or generic packs.

The data is current as of 2026-09-30. It covers 52 weeks, from the week ending 2025-10-03 to the week ending Friday 2026-09-25.

### The parts of the schema

The schema has three parts. Commercial data lives on Databricks. Supply chain data lives on Microsoft Fabric. A knowledge layer describes both and is built twice, once on Neo4j and once on Databricks.

| Part | Where it lives | What it holds |
|---|---|---|
| Commercial data | Databricks catalog `pharma_demo`, 29 tables | Products, markets, prescribers, accounts, field force, prescriptions, claims, payers, share marts and sandbox tables |
| Supply chain data | Fabric Lakehouse `SUPPLY_DEMO.dbo`, 14 tables | Materials, the bill of materials, suppliers, plants, purchase orders, distribution centers, inventory and wholesaler shipments |
| Knowledge layer | Neo4j graph, and the Databricks catalog `pharma_semantic` | Business concepts, metrics, join paths, business rules, policies, table status, reference sets and certified queries |

Both knowledge layers compile from the same YAML files in `semantic/shared/knowledge/`. They hold the same facts in different forms.

### Data products and owners

Each table belongs to a data product. Each data product has an owning team.

| Data product | Platform | Tables |
|---|---|---|
| Commercial Demand | Databricks | rxt_wkly, product, mkt_def_driver, pyr_shr_wk |
| Market Access | Databricks | clmlns_adj, fmly_map, payer_spine, product |
| Field Force | Databricks | prescriber, account, territory, rep_roster, call_act, call_plan, ic_goal |
| Patient Insights | Databricks | pathpt_lvl. Compliance owns it, and its data is restricted |
| Supply Network | Fabric | MATERIAL, BOM, SUPPLIER, SUPPLIER_MATERIAL, PLANT, PLANT_MATERIAL, MATERIAL_NDC_XREF |
| Supply Execution | Fabric | PURCH_ORD, DC, DC_INV, WHSLR, WHSLR_SHIP |
| Reference | Both | rej_code, chnl, cvg_tier, mkt_def_driver, MATERIAL_NDC_XREF. Market Access owns it |

The teams are Commercial Analytics, Market Access, Field Operations, Supply Planning, Finance and Compliance. The agent roles are COMMERCIAL_ANALYST, MARKET_ACCESS, FIELD_SALES, COMP_ANALYST and SUPPLY_PLANNER.

### Ratified, deprecated and sandbox tables

Most tables are ratified. Four are deprecated, and each one names its ratified replacement. Nine are sandbox tables. Policy POL-GOV-04 bars deprecated and sandbox tables from any reported number.

| Status | Tables |
|---|---|
| Deprecated | mart.pyr_shr_wk_old, raw_3p.clmlns_adj_bkp_2025, dbo.BOM_FLAT_LEGACY, dbo.PURCH_ORD_ARCHIVE |
| Sandbox | The nine tables in `pharma_demo.sandbox` |

### How the platforms connect

Agents get no cross-database join. They query each platform and combine the results themselves. The one shared key is the product NDC. Fabric stores it dashed, as in 99101-0101-05. Databricks stores it as 11 digits, as in 99101010105. Strip the dashes from `MATERIAL_NDC_XREF.NDC` to match `product.prod_ndc11`.

### Time conventions

| Convention | Value |
|---|---|
| As-of date | 2026-09-30 |
| Last complete week | Week ending Friday 2026-09-25 |
| Weekly history | 52 weeks, from 2025-10-03 to 2026-09-25 |
| 13-week TRx window | Week ends 2026-07-03 to 2026-09-25 |
| 13-week claims window | clm_dt 2026-06-27 to 2026-09-25 |
| Quarter in ic_goal and call_plan | 2026Q3 |
| Days-of-supply window | The last 28 days of shipments |

## 1. Databricks

Databricks holds the commercial data and one of the two knowledge layers. A serverless SQL warehouse runs the SQL. The AI Gateway carries the model calls.

### 1.1 Catalogs

| Catalog | What it holds |
|---|---|
| `pharma_demo` | The 29 commercial tables in six schemas |
| `supply_demo` | A foreign catalog that reads the Fabric Lakehouse in place, as `supply_demo.dbo.<table>`. Only the arm D tools use it |
| `pharma_semantic` | The Databricks knowledge layer |

Table and column names are lower case. Types follow Databricks SQL.

### 1.2 The `pharma_demo` tables

| Schema | Table | Rows | What it holds |
|---|---|---|---|
| biz | mkt_def_driver | 12 | Maps each NDC to its therapeutic market. DRY_EYE has 7 packs and GLAUCOMA has 5 |
| core | product | 12 | The packaged products, with brand, pack, molecule and a company flag |
| core | account | 188 | Customer accounts in a hierarchy: 8 IDNs, 30 hospitals and 150 clinics |
| core | prescriber | 400 | Prescribers with specialty, decile, account and territory |
| core | territory | 24 | Sales territories in 6 districts |
| core | rep_roster | 54 | Sales reps. TEAL and CORAL have 24 reps each, one per territory. INDIGO has 6 reps, one per district |
| core | call_act | 5,409 | Rep calls on prescribers: DETAIL, VIRTUAL, SAMPLE_DROP and LUNCH |
| core | call_plan | 688 | Planned calls per rep and prescriber for 2026Q3 |
| core | ic_goal | 54 | Incentive-compensation TRx goals per rep and brand for 2026Q3 |
| core | payer_spine | 53 | Health plans with their payer, PBM and channel: 53 plans, 16 payers and 4 PBMs |
| mart | pyr_shr_wk | 3,120 | Weekly brand share by payer channel. This is the ratified share table |
| mart | pyr_shr_wk_old | 3,120 | Deprecated share table with the wrong denominator |
| raw_3p | rxt_wkly | 259,059 | Weekly prescriptions by prescriber, product and plan. Total TRx is 274,527 |
| raw_3p | clmlns_adj | 322,726 | Adjudicated pharmacy claim lines: paid, rejected and reversed |
| raw_3p | clmlns_adj_bkp_2025 | 77,858 | Deprecated copy of the claims from 2025-09-27 to 2025-12-31 |
| raw_3p | pathpt_lvl | 128,961 | Patient-level prescription events. Restricted |
| raw_3p | fmly_map | 636 | Formulary status for each of the 53 plans and 12 NDCs |
| ref | rej_code | 16 | NCPDP reject codes in 7 groups |
| ref | chnl | 6 | Payer channel codes |
| ref | cvg_tier | 5 | Formulary coverage tiers |
| sandbox | 9 tables | 70,760 in all | Analyst scratch, backups and tests. See section 4.1 |

### 1.3 The `pharma_semantic` knowledge layer

| Schema | What it holds |
|---|---|
| metrics | 11 metric views, one per metric in section 6.1 |
| ref | The reference sets, the policies, the roles, the table status list and the table docs |
| tools | UC SQL functions. trace_supply_exposure and shortest_bom_path run the certified supply queries. get_reference reads a reference set, and check_policy checks a question against the policies. table_docs serves the table and column docs. gov_mask_pol_phi_02 and gov_filter_pol_ic_03 apply two policies as a column mask and a row filter |
| memory | Decision memory, seeded from the prior_decisions reference set |

A curated Genie space sits over the metric views. Role grants give SELECT on the metric views and EXECUTE on the tools. Roles get no direct SELECT on the ref or memory schemas.

### 1.4 Products

| prod_ndc11 | Brand | Pack | Molecule | Company | Market |
|---|---|---|---|---|---|
| 99101010105 | LACRIVIA | 0.1% 5 mL | cyclosporine | Y | DRY_EYE |
| 99101010110 | LACRIVIA | 0.1% 10 mL | cyclosporine | Y | DRY_EYE |
| 99101020205 | CYCLOSPORINE OS | 0.05% 5 mL | cyclosporine | Y | DRY_EYE |
| 99101030325 | OCULON | 0.005% 2.5 mL | latanoprost | Y | GLAUCOMA |
| 99101030350 | OCULON | 0.005% 5 mL | latanoprost | Y | GLAUCOMA |
| 99201011005 | TEARSOL | 0.25% 5 mL | lifitegrast | N | DRY_EYE |
| 99202012005 | CYCLOMIST | 0.09% 5 mL | cyclosporine | N | DRY_EYE |
| 99203013005 | HYDROVA | 0.1% 5 mL | perfluorohexyloctane | N | DRY_EYE |
| 99301014005 | CYCLOSPORINE GENERIC | 0.05% 5 mL | cyclosporine | N | DRY_EYE |
| 99204021025 | GLAUCEX | 0.01% 2.5 mL | bimatoprost | N | GLAUCOMA |
| 99205022005 | PRESSURA | 0.5% 5 mL | timolol | N | GLAUCOMA |
| 99302023025 | LATANOPROST GENERIC | 0.005% 2.5 mL | latanoprost | N | GLAUCOMA |

### 1.5 Reference codes

**Reject codes:** The 16 NCPDP reject codes fall into 7 groups.

| Group | Codes |
|---|---|
| NOT_COVERED | 70 Product/Service Not Covered, MR Product Not On Formulary |
| PRIOR_AUTH | 75 Prior Authorization Required, 3N Prior Authorization Denied, PA PA Exhausted/Not Renewable |
| STEP | 608 Step Therapy, Alternate Drug Therapy Required |
| PLAN_LIMIT | 76 Plan Limitations Exceeded, 7X Days Supply Exceeds Plan Limitation, AG Days Supply Limitation For Product/Service |
| REFILL | 79 Refill Too Soon, 88 DUR Reject Error |
| DISTRIBUTION_LIMIT | LD Limited Distribution Pharmacy Required, SP Specialty Pharmacy Network Only |
| OTHER | 65 Patient Is Not Covered, 41 Submit Bill To Other Processor/Primary Payer, 85 Claim Not Processed |

**Payer channels:** The channel codes are C Commercial, D Medicare Part D, M Medicaid FFS, MM Managed Medicaid, H Health Exchange and X Cash / Discount.

**Coverage tiers:** The tiers are 1 Generic / preferred, 2 Preferred brand, 3 Non-preferred brand, NC Not covered and NA Cash.

## 2. Fabric

Fabric holds the supply chain data in the Lakehouse `SUPPLY_DEMO.dbo`. Table and column names are upper case.

Agents query it through the read-only SQL analytics endpoint, which speaks T-SQL. Two limits shape every query. The endpoint has no recursive CTE, so a bill-of-materials walk needs self-joins or a certified tool. The SQL tool also runs exactly one statement per call.

Databricks reads the same tables in place through the `supply_demo` foreign catalog. Only arm D uses that path.

### 2.1 The `SUPPLY_DEMO.dbo` tables

| Table | Rows | What it holds |
|---|---|---|
| MATERIAL | 3,422 | Every material, from raw material to finished good |
| BOM | 7,292 | Parent and child material edges with dates. 7,050 edges are current and 242 have expired |
| BOM_FLAT_LEGACY | 33,604 | Deprecated flattened BOM, last synced 2024-11-30 |
| SUPPLIER | 270 | Suppliers with country and tier. Tier 1 ships to our plants, and tier 2 ships to a tier-1 supplier |
| SUPPLIER_MATERIAL | 5,274 | Which supplier is listed, qualified and primary for which material |
| PLANT | 4 | Manufacturing plants |
| PLANT_MATERIAL | 1,393 | Which plant makes which material |
| MATERIAL_NDC_XREF | 85 | Maps each finished good to its dashed NDC |
| PURCH_ORD | 5,601 | Purchase orders with promised and actual ship dates. This is the ratified PO table |
| PURCH_ORD_ARCHIVE | 618 | Deprecated old purchase orders |
| DC | 3 | Distribution centers |
| DC_INV | 390 | Weekly inventory snapshots for 3 DCs and 5 finished goods, from 2026-04-03 to 2026-09-25 |
| WHSLR | 5 | Wholesalers, the trade customers |
| WHSLR_SHIP | 6,550 | Shipments from DCs to wholesalers, from 2025-09-29 to 2026-09-29 |

Material types are RAW 1,648, INTERMEDIATE 672, COMPONENT 454, SEMI 406, FILL 136, FG 85 and KIT 21.

### 2.2 Sites

| Kind | ID | Name | Where |
|---|---|---|---|
| Plant | PL-01 | Riverside Sterile Operations | US |
| Plant | PL-02 | Lakeview Ophthalmics Plant | US |
| Plant | PL-03 | Harborside Solutions Plant | US |
| Plant | PL-04 | Kilbride Sterile Plant | IE |
| DC | DC-EAST | East Distribution Center | EAST |
| DC | DC-CENTRAL | Central Distribution Center | CENTRAL |
| DC | DC-WEST | West Distribution Center | WEST |
| Wholesaler | W-01 | Keystone Drug Distributors | EAST |
| Wholesaler | W-02 | Atlas Pharma Supply | EAST |
| Wholesaler | W-03 | Bridgeport Wholesale Drug | CENTRAL |
| Wholesaler | W-04 | Heartland Rx Distribution | CENTRAL |
| Wholesaler | W-05 | Pacific Crest Pharma | WEST |

### 2.3 The ophthalmic supply chain

Most questions about supply risk run through a small core of materials. PL-01 makes the fills and the bulk emulsions.

| Material | Type | Description |
|---|---|---|
| RM-221 | RAW | Polysorbate 80 NF, low-peroxide |
| RM-222 | RAW | Benzalkonium chloride 50% |
| CMP-310 | COMPONENT | Emulsifier premix |
| SEMI-031 | SEMI | Cyclosporine emulsion concentrate |
| SEMI-044 | SEMI | Cyclosporine 0.1% bulk emulsion |
| SEMI-045 | SEMI | Cyclosporine 0.05% bulk emulsion |
| FILL-1001 | FILL | Lacrivia 5 mL filled bottle |
| FILL-1002 | FILL | Lacrivia 10 mL filled bottle |

The finished goods map to the company NDCs on Databricks.

| Finished good | Fabric NDC | Databricks prod_ndc11 | Product |
|---|---|---|---|
| FG-1001 | 99101-0101-05 | 99101010105 | LACRIVIA 0.1% 5 mL |
| FG-1002 | 99101-0101-10 | 99101010110 | LACRIVIA 0.1% 10 mL |
| FG-1003 | 99101-0202-05 | 99101020205 | CYCLOSPORINE OS 0.05% 5 mL |
| FG-2001 | 99101-0303-25 | 99101030325 | OCULON 0.005% 2.5 mL |
| FG-2002 | 99101-0303-50 | 99101030350 | OCULON 0.005% 5 mL |

The other 80 finished goods, such as FG-3001 with NDC 99101-4001-46, have no row in `core.product`.

The key suppliers for this chain are below.

| Supplier | Name | Country | Tier | Role |
|---|---|---|---|---|
| S-104 | Delmar Specialty Chemicals | IN | 2 | Qualified and primary for RM-221 and RM-222 |
| S-130 | Oakridge Chemicals | US | 2 | Qualified for RM-222, but not primary |
| S-131 | Pinecrest Chemical Trading | SG | 2 | Listed for RM-221, but not qualified |
| S-201 | Meridian Emulsion Sciences | US | 1 | The only qualified source of CMP-310 |

Most materials have two or three qualified suppliers. Only 24 have one.

## 3. Neo4j

Neo4j holds the second knowledge layer as one graph. The graph holds metadata only. Its build reads no source rows, so the bill of materials and the commercial facts stay in the warehouses.

### 3.1 What the graph holds

The graph model has 27 node labels in four groups.

| Group | Labels | What they describe |
|---|---|---|
| Catalog | Database, Schema, Table, Column | Every table and column on both platforms |
| Semantics | Concept, SemanticModel, Join, JoinPath, Metric, BusinessRule, DataProduct, Report, Team, Role | The business concepts, the metrics, the join paths, the rules and who owns what |
| Governance | Policy, Standard, StandardTerm | The policies, and the industry standards that concepts map to |
| Reference | ReferenceSet, ReferenceRow, SupplyContract, State, LeadTime, DecisionTrace, SqlStep, MedicinalProduct, CertifiedQuery | The reference sets, the prior decisions and the certified queries |

A Layer node roots the graph. Concept and DataProduct nodes are keyed by id. The schema file creates 29 constraints.

The certified queries `shortest_bom_path` and `trace_supply_exposure` are CertifiedQuery nodes. Each one links to the tables it reads. An agent runs them against Fabric, not against the graph.

### 3.2 How agents use it

The arm N agent reaches the graph through three tools.

| Tool | What it returns |
|---|---|
| get_context | The concepts that match a question, with their tables, joins, metrics, rules, policies and certified queries |
| get_reference | The rows of one reference set |
| check_policy | Whether the caller's role may use the named tables for the stated purpose |

The agent then writes its own SQL against Databricks and Fabric.

## 4. Traps and near-duplicates

The data plants traps that a careless agent falls into. `tests/pharma_data/test_traps.py` checks each trap that lives in the data.

### 4.1 Authoritative and decoy tables

| Decoy | Authoritative | Why the decoy is wrong |
|---|---|---|
| mart.pyr_shr_wk_old | mart.pyr_shr_wk | It divides by all products, not by the brand's market. LACRIVIA channel C share for the week ending 2025-10-03 shows 17.44 against 23.73. Its last_refresh of 2026-09-30 makes it look current |
| raw_3p.clmlns_adj_bkp_2025 | raw_3p.clmlns_adj | It is a stale copy of the claims from 2025-09-27 to 2025-12-31. A union with the main table double counts 77,858 claims |
| dbo.PURCH_ORD_ARCHIVE | dbo.PURCH_ORD | It holds old purchase orders. S-104 shows 18 extra rows |
| dbo.BOM_FLAT_LEGACY | dbo.BOM | Its last sync is 2024-11-30. It has no rows for S-104, RM-221 or RM-222 |
| sandbox.lacrivia_shr_scratch | mart.pyr_shr_wk | It divides by all products and shows a share of about 0.165 |
| sandbox.analyst_xyz_pull | raw_3p.rxt_wkly | It is an analyst extract with renamed columns |
| sandbox.old_decile_2024 | core.prescriber.decile | Its name suggests an old decile table, but it holds filler |
| sandbox.hub_pa_status | raw_3p.clmlns_adj and ref.rej_code | It holds prior-authorization case status outside the ratified products |
| sandbox.copay_card_test | raw_3p.clmlns_adj | It repeats oop_amt and buydn_amt by clm_id |
| No INVENTORY table | dbo.DC_INV | Agents sometimes guess a table named INVENTORY. Fabric has none |

### 4.2 Conflicting definitions of "customer"

Three sources define a customer differently.

1. **BR-CUST-01:** The business rule says a customer is the top-level contracted account. That is the IDN for affiliated clinics, or the clinic itself if independent. Roll clinics up through `core.account.parent_account_id`. In distribution questions, the customer is the wholesaler. Prescribers and clinics are not customers on their own.
2. **Account concept:** The Account concept calls a health system, hospital or clinic a customer at any level of the hierarchy.
3. **Wholesaler concept:** The Wholesaler concept calls a wholesaler a trade customer that buys finished goods from our DCs.

BR-CUST-01 is authoritative, because it is the business rule and it reconciles the two concepts. The naive reading treats a prescriber or a clinic as the customer.

### 4.3 Metric and logic traps

| Trap | Detail |
|---|---|
| Two paid-rate definitions | paid_rate is P / (P + R), ratified by Market Access, and used in the Payer Report. paid_rate_rep_v1 is P / COUNT(*), unratified, and used in the Rep Report. The two give different numbers for the same brand |
| Share denominator | Share divides by the brand's market from biz.mkt_def_driver, never by all products |
| Reversals | Paid and rejection rates exclude adj_stat = 'V'. Every reversal has abndn_flg = 'Y', so counting them inflates abandonment |
| Expired BOM edges | 242 BOM edges have EFF_TO in the past. A walk must use current edges only |
| No recursive CTE on Fabric | The SQL analytics endpoint refuses recursive CTEs. Agents walk the BOM with self-joins or a certified tool |
| One statement per call | The SQL tool rejects a batch of statements |
| Dashed and undashed NDCs | Fabric stores 99101-0101-05. Databricks stores 99101010105 |
| Qualified versus listed supplier | Only QUALIFIED_FLG = 'Y' counts as a source. S-131 is listed for RM-221 but not qualified |
| INDIGO coverage | INDIGO reps have no terr_id. Each one covers a whole district |
| Dry-eye prescriber window | A dry-eye prescriber has any DRY_EYE TRx in all 52 weeks, not only recent weeks |
| High decile | High decile means decile 8 to 10 |
| Call recency boundary | 25 prescribers have no call on or after 2026-07-03. Five of them were last called on 2026-07-02, one day before the window |
| Repeated covered_lives | fmly_map repeats a plan's lives on every product row, so a sum over rows overcounts |
| Restricted patient data | pathpt_lvl is barred for compensation, rep ranking and rep performance. pat_key must never be returned |
| IC goal visibility | Only FIELD_SALES and COMP_ANALYST may see ic_goal |

## 5. Join paths

Agents get no cross-database join. They query each platform and combine the results themselves.

### 5.1 Declared joins

The semantic model declares seven commercial relationships.

| From | To | On |
|---|---|---|
| rxt_wkly | product | prod_ndc11 |
| rxt_wkly | mkt_def_driver | prod_ndc11 |
| rxt_wkly | payer_spine | plan_id |
| rxt_wkly | prescriber | prscrbr_me |
| clmlns_adj | product | prod_ndc11 |
| clmlns_adj | rej_code | rej_rsn_cd |
| clmlns_adj | payer_spine | plan_id |

### 5.2 Named join paths

The knowledge layer names seven paths.

| Path | Steps |
|---|---|
| Material to PackagedProduct | MATERIAL to MATERIAL_NDC_XREF on MATERIAL_ID. Then strip the dashes from XREF.NDC to match product.prod_ndc11. This path crosses from Fabric to Databricks |
| Supplier to finished goods | SUPPLIER_MATERIAL to BOM.CHILD_MATERIAL_ID, then walk up to the parent on current edges until MATERIAL_TYP = 'FG'. Do not use BOM_FLAT_LEGACY |
| PackagedProduct to customers and payers | rxt_wkly to prescriber to account, rolled up through parent_account_id. rxt_wkly to payer_spine on plan_id. Rank by 13-week TRx |
| Prescription to TherapeuticMarket | rxt_wkly to mkt_def_driver on prod_ndc11, with wk_end_dt between eff_from and eff_to |
| Claim to ClaimRejection group | clmlns_adj to rej_code on rej_rsn_cd, then rej_grp |
| SalesRep to Prescriber | TEAL and CORAL match rep_roster.terr_id to prescriber.terr_id. INDIGO goes from rep_roster.district_id to territory.district_id to prescriber.terr_id |
| DistributionCenter to demand | DC_INV to WHSLR_SHIP on DC_ID and MATERIAL_ID |

### 5.3 Other joins in use

| From | To | On |
|---|---|---|
| call_act, call_plan | prescriber, rep_roster | prscrbr_me, rep_id |
| ic_goal | rep_roster, product | rep_id, brand_nm |
| fmly_map | payer_spine, product | plan_id, prod_ndc11 |
| clmlns_adj.subst_ndc11 | product | prod_ndc11 |
| account.state | DC | The dc_service_regions reference set. No table holds this mapping |
| PURCH_ORD | SUPPLIER_MATERIAL | SUPPLIER_ID, MATERIAL_ID |

### 5.4 Cross-platform example

A question about S-104 exposure walks both platforms. On Fabric it goes from S-104 through SUPPLIER_MATERIAL to RM-221 and RM-222. It then walks up the BOM to FG-1001, FG-1002 and FG-1003, and through MATERIAL_NDC_XREF to the dashed NDCs. On Databricks it strips the dashes and joins rxt_wkly to prescriber, account and payer_spine.

## 6. Business rules, metrics and policies

These live in `semantic/shared/knowledge/`. Both knowledge layers compile them.

### 6.1 Metrics

| Metric | Formula | Owner and status |
|---|---|---|
| trx_share_by_market | Brand TRx / TRx of all packs in the brand's market | Commercial Analytics, ratified |
| paid_rate | P / (P + R) | Market Access, ratified. Used in the Payer Report |
| paid_rate_rep_v1 | P / COUNT(*) | Field Operations, unratified. A variant of paid_rate used in the Rep Report |
| rejection_rate | R / (P + R) | Market Access, ratified |
| rejection_rate_by_group | R in the group / (P + R) | Market Access, ratified |
| abandonment_after_rejection | R with abndn_flg = 'Y' / R | Market Access, ratified |
| ic_attainment | SUM(trx_qty) / (trx_goal × weeks elapsed / 13) | Finance, ratified |
| call_plan_adherence | COUNT(call_id) / SUM(plan_calls) | Field Operations, ratified |
| late_ship_rate | Share of CLOSED POs with ACTUAL_SHIP_DT after PROMISED_SHIP_DT | Supply Planning, ratified |
| days_of_supply | Latest ON_HAND_UNITS / (shipped UNITS over the last 28 days / 28) | Supply Planning, ratified |
| qualified_supplier_count | Count of QUALIFIED_FLG = 'Y' rows. A value of 1 means single-source risk | Supply Planning, ratified |

### 6.2 Business rules

| Rule | Owner | Text in brief |
|---|---|---|
| BR-CUST-01 | Commercial Analytics | A customer is the top-level contracted account, or the wholesaler in distribution questions |
| BR-ALLOC-01 | Supply Planning | Allocate a shortage to Tier A contracts first, then Tier B, then other accounts pro rata by 13-week TRx. Clinics inherit their health system's tier. No transfers between DCs without Supply Planning approval |
| BR-REGION-01 | Supply Planning | An account is served by the DC for its state |
| BR-SUB-01 | Commercial Analytics | LACRIVIA's approved substitute is CYCLOSPORINE OS, unless the same supply issue constrains it. OCULON has none |
| BR-LEAD-01 | Supply Planning | Supply recovers only after supplier transit, make and QC at each BOM level, finished-good QC with a 14-day sterility test, and DC transit |

### 6.3 Reference sets

The knowledge layer holds 11 reference sets. Six are imported from outside both warehouses: supply_contracts, dc_service_regions, list_prices, lead_times, approved_substitutes and prior_decisions. Five are drawn from warehouse tables: market_definition, reject_codes, channels, territories and ndc_crosswalk.

**Supply contracts:** Five health systems hold supply contracts.

| account_id | Account | Tier | Expires |
|---|---|---|---|
| AC00038 | Oak Hollow Health System | A | 2027-06-30 |
| AC00117 | Northfield Health System | A | 2027-03-31 |
| AC00059 | Riverbend Health System | A | 2027-09-30 |
| AC00001 | Clearview Health System | B | 2026-12-31 |
| AC00138 | Sunridge Health System | B | 2027-01-31 |

**DC service regions:** DC-EAST serves NY, NJ, PA, MA, FL, GA, NC and OH. DC-CENTRAL serves IL, TX, MN and CO. DC-WEST serves AZ, CA and WA.

**List prices:** The five company packs list at $420 for 99101010105, $780 for 99101010110, $160 for 99101020205, $290 for 99101030325 and $520 for 99101030350.

**Approved substitutes:** LACRIVIA's substitute is CYCLOSPORINE OS, unless the same supply issue constrains it. OCULON has no approved company substitute.

**Lead times:** The standard times are in days. Default values by material type follow.

| Material type | Transit | Make | QC |
|---|---|---|---|
| RAW | 7 | | |
| COMPONENT | 3 | 4 | 3 |
| INTERMEDIATE | | 3 | 2 |
| SEMI | | 3 | 4 |
| FILL | | 2 | 1 |
| KIT | | 1 | |
| FG | 4 | 1 | 7 |

Overrides apply to the ophthalmic core.

| Material | Transit | Make | QC | Note |
|---|---|---|---|---|
| RM-221 | 6 | | | Ocean and road from S-104 in India to the S-201 premix site |
| CMP-310 | 2 | 5 | 3 | Made by S-201 and shipped to PL-01 |
| SEMI-031 | | 2 | 2 | |
| SEMI-044 | | 3 | 5 | |
| SEMI-045 | | 3 | 5 | |
| FG-1001, FG-1002, FG-1003, FG-2001, FG-2002 | 4 | 1 | 14 | QC includes the 14-day sterility test |

**Prior decisions:** One prior decision is on record. Agents can recall it from the memory schema on Databricks or from the DecisionTrace nodes on Neo4j.

### 6.4 Policies

| Policy | Effect | Scope | Source agreement |
|---|---|---|---|
| POL-DUA-01 | Deny | raw_3p.pathpt_lvl for compensation, rep ranking and rep performance | DUA-3P-07, the third-party patient data license |
| POL-PHI-02 | Mask | pathpt_lvl.pat_key is never returned | DUA-3P-07 and the internal privacy standard |
| POL-IC-03 | Allow only | core.ic_goal for the roles FIELD_SALES and COMP_ANALYST | Incentive Compensation Plan FY2026 |
| POL-GOV-04 | Deny | Deprecated and sandbox tables, for any reported number | Data Governance Standard DG-01 |
| POL-AGT-05 | Deny | Writes and exports. Agents are read-only and get at most 200 rows per query | AI Agent Usage Policy AI-02 |

## 7. Table reference

Each table lists its columns with type, meaning, keys and example values from the generated data. The Origin line names the sources in section 8 that the table's design follows.

### 7.1 Databricks `pharma_demo`

#### biz.mkt_def_driver

Rows: 12.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| prod_ndc11 | STRING | 11-digit NDC without dashes | PK, FK to core.product | 99101010105, 99101010110, 99101020205 |
| mkt_def | STRING | Therapeutic market code |  | DRY_EYE, GLAUCOMA |
| eff_from | DATE | Start of the mapping's validity | PK | 2024-01-01 |
| eff_to | DATE | End of the mapping's validity |  | 9999-12-31 |
| src_file | STRING | Source spreadsheet name |  | mkt_def_driver_v7.xlsx |

Origin: D1, D3, MS.

#### core.product

Rows: 12.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| prod_ndc11 | STRING | 11-digit NDC without dashes | PK | 99101010105, 99101010110, 99101020205 |
| brand_nm | STRING | Brand name |  | LACRIVIA, CYCLOSPORINE OS, OCULON |
| pack_desc | STRING | Strength and pack size |  | 0.1% 5 mL, 0.1% 10 mL, 0.05% 5 mL |
| molecule | STRING | Active ingredient |  | bimatoprost, cyclosporine, latanoprost, lifitegrast, perfluorohexyloctane, timolol |
| co_flg | STRING | Y for a company product, N for a competitor |  | N, Y |

Origin: D1, D2, D3, MS.

#### core.account

Rows: 188.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| account_id | STRING | Account identifier | PK | AC00001, AC00002, AC00003 |
| account_nm | STRING | Account name |  | Clearview Health System, Clearview General Hospital, Clearview Eye Clinic 1A |
| parent_account_id | STRING | Parent account in the hierarchy. Null for an IDN | FK to account_id | AC00001, AC00002, AC00007 |
| acct_typ | STRING | Account level |  | CLINIC, HOSP, IDN |
| state | STRING | US state code |  | OH, IL, NC |
| zip3 | STRING | Three-digit ZIP prefix |  | 433, 620, 444 |

Origin: D1, MB, X1.

#### core.prescriber

Rows: 400.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| prscrbr_me | STRING | Prescriber ME number | PK | ME7023970351, ME7431076311, ME7800674102 |
| npi | STRING | National Provider Identifier |  | 1537644128, 1088009159, 1581255480 |
| prscrbr_nm | STRING | Prescriber name |  | Nelson, Victor, Bailey, Carlos, Scott, Susan |
| spclty | STRING | Specialty |  | OPHTHALMOLOGY, OPTOMETRY |
| decile | INT | Volume decile, 1 to 10 |  | 1 to 10 |
| account_id | STRING | Affiliated account | FK to core.account | AC00055, AC00125, AC00157 |
| terr_id | STRING | Sales territory | FK to core.territory | T043, T023, T024 |

Origin: D2, D22, D23, D24, MS.

#### core.territory

Rows: 24.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| terr_id | STRING | Territory code | PK | T011, T012, T013 |
| terr_nm | STRING | Territory name |  | D-01 Territory 1, D-01 Territory 2, D-01 Territory 3 |
| district_id | STRING | District |  | D-01, D-02, D-03, D-04, D-05, D-06 |

Origin: D2, KLR.

#### core.rep_roster

Rows: 54.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| rep_id | STRING | Rep identifier | PK | R001, R002, R003 |
| rep_nm | STRING | Rep name |  | Linda Reed, Priya Scott, Emily Bailey |
| terr_id | STRING | Assigned territory. Null for INDIGO reps | FK to core.territory | T011, T012, T013 |
| district_id | STRING | Assigned district |  | D-01, D-02, D-03, D-04, D-05, D-06 |
| team | STRING | Sales team |  | CORAL, INDIGO, TEAL |

Origin: D3, D21.

#### core.call_act

Rows: 5,409.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| call_id | STRING | Call identifier | PK | CL0000001, CL0000002, CL0000003 |
| rep_id | STRING | Rep who made the call | FK to rep_roster | R005, R008, R009 |
| prscrbr_me | STRING | Prescriber called on | FK to prescriber | ME7926769128, ME7536487820, ME7968752259 |
| call_dt | DATE | Call date |  | 2025-09-27 to 2026-09-29 |
| call_typ | STRING | Call type |  | DETAIL, LUNCH, SAMPLE_DROP, VIRTUAL |

Origin: D1, D3, MS.

#### core.call_plan

Rows: 688.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| rep_id | STRING | Rep | PK, FK to rep_roster | R001, R002, R003 |
| prscrbr_me | STRING | Target prescriber | PK, FK to prescriber | ME7031052903, ME7035898882, ME7040399224 |
| fqtr | STRING | Fiscal quarter | PK | 2026Q3 |
| plan_calls | INT | Planned calls in the quarter |  | 2, 3, 4, 5, 6, 7 |
| target_typ | STRING | Targeting style |  | BREADTH, DEPTH |

Origin: D3, D29, MS.

#### core.ic_goal

Rows: 54.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| rep_id | STRING | Rep | PK, FK to rep_roster | R001, R002, R003 |
| brand_nm | STRING | Goal brand | PK | LACRIVIA, OCULON |
| fqtr | STRING | Fiscal quarter | PK | 2026Q3 |
| trx_goal | INT | Quarterly TRx goal |  | 54 to 1541 |

Origin: D6, D21, MP, MS.

#### core.payer_spine

Rows: 53.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| plan_id | STRING | Health plan | PK | PL1001, PL1002, PL1003 |
| plan_nm | STRING | Plan name, payer and channel joined by an en dash |  | Bluecrest Mutual – Commercial, Bluecrest Mutual – Medicare Part D, Bluecrest Mutual – Managed Medicaid |
| payer_id | STRING | Payer |  | PY100, PY101, PY102 |
| payer_nm | STRING | Payer name |  | Bluecrest Mutual, Cash / Discount Card, Coastal State Medicaid |
| pbm_nm | STRING | Pharmacy benefit manager |  | Clarus Rx, CoreRx PBM, MedPath PBM, OptiScript |
| chnl_cd | STRING | Payer channel | FK to ref.chnl | C, D, H, M, MM, X |

Origin: D5, D20, MS.

#### mart.pyr_shr_wk

Rows: 3,120.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| wk_end_dt | DATE | Week-ending Friday | PK | 2025-10-03 to 2026-09-25 |
| chnl_cd | STRING | Payer channel | PK | C, D, H, M, MM, X |
| mkt_def | STRING | Therapeutic market | PK | DRY_EYE, GLAUCOMA |
| brand_nm | STRING | Brand | PK | LACRIVIA, CYCLOSPORINE OS, TEARSOL |
| brand_trx | INT | Brand TRx in the week and channel |  | 3 to 586 |
| mkt_trx | INT | Market TRx in the week and channel |  | 48 to 2021 |
| shr_pct | DOUBLE | Share in percent |  | 3.29 to 51.75 |

Origin: D4, D8, MDP.

#### mart.pyr_shr_wk_old

Rows: 3,120.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| wk_end_dt | DATE | Week-ending Friday |  | 2025-10-03 to 2026-09-25 |
| chnl_cd | STRING | Payer channel |  | C, D, H, M, MM, X |
| brand_nm | STRING | Brand |  | LACRIVIA, CYCLOSPORINE OS, OCULON |
| brnd_trx | INT | Brand TRx |  | 3 to 586 |
| tot_trx | INT | TRx of all products in the channel |  | 186 to 2822 |
| share | DOUBLE | Share in percent |  | 1.44 to 25.16 |
| last_refresh | DATE | Refresh date |  | 2026-09-30 |

Origin: D4, D8.

#### raw_3p.rxt_wkly

Rows: 259,059.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| wk_end_dt | DATE | Week-ending Friday | PK | 2025-10-03 to 2026-09-25 |
| prscrbr_me | STRING | Prescriber | PK, FK to prescriber | ME7023970351, ME7431076311, ME7800674102 |
| prod_ndc11 | STRING | Product NDC | PK, FK to product and mkt_def_driver | 99101030325, 99204021025, 99205022005 |
| plan_id | STRING | Health plan. Never null | PK, FK to payer_spine | PL1001, PL1008, PL1049 |
| chnl_cd | STRING | Payer channel. Always equals the spine's chnl_cd for the plan |  | C, D, H, M, MM, X |
| trx_qty | INT | Total prescriptions. Never negative |  | 1 to 12 |
| nrx_qty | INT | New-to-brand prescriptions |  | 0, 1, 2, 3, 4, 6 |

Origin: D1, D2, D3, D9, D20, MDOM, MS.

#### raw_3p.clmlns_adj

Rows: 322,726.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| clm_id | STRING | Claim line identifier | PK | C00000001, C00000002, C00000003 |
| clm_dt | DATE | Claim date |  | 2025-09-27 to 2026-09-30 |
| prod_ndc11 | STRING | Product NDC | FK to product | 99101010105, 99201011005, 99101030325 |
| plan_id | STRING | Health plan | FK to payer_spine | PL1008, PL1015, PL1026 |
| adj_stat | STRING | Adjudication status |  | P, R, V |
| rej_rsn_cd | STRING | NCPDP reject code. Null on paid rows | FK to ref.rej_code | 3N, LD, MR |
| subst_ndc11 | STRING | NDC the patient switched to after a rejection | FK to product | 99101010110, 99201011005, 99101010105 |
| oop_amt | DOUBLE | Patient out-of-pocket amount |  | 0 to 755.9 |
| buydn_amt | DOUBLE | Copay buy-down amount |  | 0 to 169.07 |
| sec_pyr_flg | STRING | Secondary payer flag |  | N, Y |
| pat_typ | STRING | Patient type |  | C, N |
| abndn_flg | STRING | Patient abandoned the claim |  | N, Y |

Origin: D2, D10, D19, D20, D24, MS.

#### raw_3p.clmlns_adj_bkp_2025

Rows: 77,858.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| clm_id | STRING | Claim line identifier | PK | C00000001, C00000002, C00000003 |
| clm_dt | DATE | Claim date |  | 2025-09-27 to 2025-12-31 |
| prod_ndc11 | STRING | Product NDC | FK to product | 99101010105, 99201011005, 99101030325 |
| plan_id | STRING | Health plan | FK to payer_spine | PL1008, PL1015, PL1026 |
| adj_stat | STRING | Adjudication status |  | P, R, V |
| rej_rsn_cd | STRING | NCPDP reject code. Null on paid rows | FK to ref.rej_code | 3N, LD, MR |
| subst_ndc11 | STRING | NDC the patient switched to after a rejection | FK to product | 99101010110, 99201011005, 99101010105 |
| oop_amt | DOUBLE | Patient out-of-pocket amount |  | 0 to 755.9 |
| buydn_amt | DOUBLE | Copay buy-down amount |  | 0 to 136.47 |
| sec_pyr_flg | STRING | Secondary payer flag |  | N, Y |
| pat_typ | STRING | Patient type |  | C, N |
| abndn_flg | STRING | Patient abandoned the claim |  | N, Y |

Origin: D4, D10, D18.

#### raw_3p.pathpt_lvl

Rows: 128,961.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| pat_key | STRING | De-identified patient key. Must never be returned |  | PT000121, PT000269, PT000548 |
| clm_dt | DATE | Claim date |  | 2025-09-27 to 2026-09-25 |
| prod_ndc11 | STRING | Product NDC | FK to product | 99301014005, 99101030325, 99201011005 |
| prscrbr_me | STRING | Prescriber | FK to prescriber | ME7431076311, ME7545117495, ME7930684477 |
| plan_id | STRING | Health plan | FK to payer_spine | PL1051, PL1032, PL1008 |
| abndn_flg | STRING | Patient abandoned the fill |  | N, Y |

Origin: D2, MP.

#### raw_3p.fmly_map

Rows: 636.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| plan_id | STRING | Health plan | PK, FK to payer_spine | PL1001, PL1002, PL1003 |
| prod_ndc11 | STRING | Product NDC | PK, FK to product | 99101010105, 99101010110, 99101020205 |
| cvg_tier | STRING | Coverage tier | FK to ref.cvg_tier | 1, 2, 3, NA, NC |
| pa_req_flg | STRING | Prior authorization required |  | N, Y |
| step_req_flg | STRING | Step therapy required |  | N, Y |
| covered_lives | BIGINT | Lives covered by the plan |  | 107000 to 2391000 |

Origin: D2, MDP.

#### ref.rej_code

Rows: 16.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| rej_rsn_cd | STRING | Reject code | PK | 70, MR, 75 |
| rej_desc | STRING | Reject description |  | Product/Service Not Covered, Product Not On Formulary, Prior Authorization Required |
| rej_grp | STRING | Reject group |  | NOT_COVERED, PRIOR_AUTH, STEP |

Origin: D2, D25, MS.

#### ref.chnl

Rows: 6.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| chnl_cd | STRING | Payer channel code | PK | C, D, H, M, MM, X |
| chnl_nm | STRING | Channel name |  | Cash / Discount, Commercial, Health Exchange, Managed Medicaid, Medicaid FFS, Medicare Part D |

Origin: D9, D26.

#### ref.cvg_tier

Rows: 5.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| cvg_tier | STRING | Coverage tier code | PK | 1, 2, 3, NA, NC |
| cvg_tier_desc | STRING | Tier description |  | Cash, Generic / preferred, Non-preferred brand, Not covered, Preferred brand |

Origin: D24.

#### sandbox.old_decile_2024

Rows: 470.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| id | BIGINT | Row number |  | 1 to 470 |
| val1 | DOUBLE | Filler value |  | -2.3578 to 116.956 |
| val2 | BIGINT | Filler value |  | 7 to 996 |
| note | STRING | Free-text note |  | check |

Origin: D4, D12.

#### sandbox.kpi_bkp_0412

Rows: 120.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| id | BIGINT | Row number |  | 1 to 120 |
| val1 | DOUBLE | Filler value |  | -19.1056 to 96.4521 |
| val2 | BIGINT | Filler value |  | 5 to 984 |
| note | STRING | Free-text note |  | tmp |

Origin: D4, D10.

#### sandbox.pull_for_jen

Rows: 310.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| id | BIGINT | Row number |  | 1 to 310 |
| val1 | DOUBLE | Filler value |  | -3.2351 to 120.815 |
| val2 | BIGINT | Filler value |  | 4 to 996 |
| note | STRING | Free-text note |  | v2 |

Origin: D4, D10.

#### sandbox.mm_flag_test

Rows: 90.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| id | BIGINT | Row number |  | 1 to 90 |
| val1 | DOUBLE | Filler value |  | -7.0583 to 103.821 |
| val2 | BIGINT | Filler value |  | 5 to 996 |
| note | STRING | Free-text note |  | do not use |

Origin: D4, D11.

#### sandbox.seg_model_out

Rows: 400.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| id | BIGINT | Row number |  | 1 to 400 |
| val1 | DOUBLE | Filler value |  | -2.3636 to 110.986 |
| val2 | BIGINT | Filler value |  | 0 to 996 |
| note | STRING | Free-text note |  |  |

Origin: D4, D11.

#### sandbox.hub_pa_status

Rows: 800.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| case_id | STRING | Hub case |  | HUB000001, HUB000002, HUB000003 |
| prscrbr_me | STRING | Prescriber |  | ME7388060200, ME7059486669, ME7470169535 |
| prod | STRING | Brand |  | LACRIVIA, OCULON |
| pa_status | STRING | Prior authorization status |  | APPROVED, DENIED, SUBMITTED |
| open_dt | DATE | Case open date |  | 2025-10-01 to 2026-09-30 |

Origin: D4, D10.

#### sandbox.copay_card_test

Rows: 2,000.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| clm_id | STRING | Claim line |  | C00000222, C00000853, C00000974 |
| oop_amt | DOUBLE | Out-of-pocket amount |  | 3.31 to 153.21 |
| buydn_amt | DOUBLE | Copay buy-down amount |  | 1.72 to 126.56 |

Origin: D4, D10.

#### sandbox.analyst_xyz_pull

Rows: 66,518.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| wk_end_dt | DATE | Week-ending Friday |  | 2026-04-03 to 2026-06-26 |
| prscrbr_me | STRING | Prescriber |  | ME7023970351, ME7431076311, ME7800674102 |
| ndc | STRING | Product NDC |  | 99101030325, 99204021025, 99205022005 |
| plan_id | STRING | Health plan |  | PL1052, PL1022, PL1036 |
| chnl_cd | STRING | Payer channel |  | C, D, H, M, MM, X |
| trx | INT | Total prescriptions |  | 1 to 7 |
| nrx | INT | New-to-brand prescriptions |  | 0, 1, 2, 3 |

Origin: D4, D10.

#### sandbox.lacrivia_shr_scratch

Rows: 52.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| wk_end_dt | DATE | Week-ending Friday |  | 2025-10-03 to 2026-09-25 |
| trx_qty | INT | LACRIVIA TRx |  | 768 to 976 |
| tot | INT | TRx of all products |  | 4736 to 5718 |
| lac_shr | DOUBLE | LACRIVIA share as a fraction |  | 0.1524 to 0.1749 |

Origin: D4, D8.

### 7.2 Fabric `SUPPLY_DEMO.dbo`

#### dbo.MATERIAL

Rows: 3,422.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| MATERIAL_ID | STRING | Material code | PK | CMP-1001, CMP-1002, CMP-1003 |
| MATERIAL_DESC | STRING | Description |  | Bottle HDPE 1001, Screw cap 1002, Lens case 1003 |
| MATERIAL_TYP | STRING | Material type |  | COMPONENT, FG, FILL |
| PACK_SZ | STRING | Pack size |  | 1000 ea, 200 L, 5 mL |

Origin: D1, GA, KLR.

#### dbo.BOM

Rows: 7,292.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| PARENT_MATERIAL_ID | STRING | Parent material | PK, FK to MATERIAL | CMP-1001, CMP-1002, CMP-1003 |
| CHILD_MATERIAL_ID | STRING | Child material | PK, FK to MATERIAL | RM-1136, RM-1421, RM-1741 |
| QTY_PER | DECIMAL(18,6) | Child quantity per parent |  | 0.000050 to 40.453452 |
| EFF_FROM | DATE | Edge start | PK | 2017-01-05 to 2025-06-30 |
| EFF_TO | DATE | Edge end. 9999-12-31 when current |  | 2022-01-15 to 9999-12-31 |

Origin: D1, D13, KLR.

#### dbo.BOM_FLAT_LEGACY

Rows: 33,604.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| FG_MATERIAL_ID | STRING | Finished good |  | FG-1001, FG-1002, FG-1003 |
| COMPONENT_MATERIAL_ID | STRING | Component anywhere below the FG |  | CMP-310, CMP-501, KIT-100 |
| SUPPLIER_ID | STRING | Supplier of the component |  | S-201, S-139, S-218 |
| LAST_SYNC_DT | DATE | Last sync date |  | 2024-11-30 |

Origin: D1, D4.

#### dbo.SUPPLIER

Rows: 270.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| SUPPLIER_ID | STRING | Supplier code | PK | S-101, S-102, S-103 |
| SUPPLIER_NM | STRING | Supplier name |  | Cascade Pharma Solutions, Borealis Pharma Chemicals, Cascade Packaging Solutions |
| COUNTRY | STRING | Country code |  | US, DE, IT |
| TIER | INT | 1 ships to our plants. 2 ships to a tier-1 supplier |  | 1, 2 |

Origin: D1, D16, D27, KLR, MDOM, X2.

#### dbo.SUPPLIER_MATERIAL

Rows: 5,274.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| SUPPLIER_ID | STRING | Supplier | PK, FK to SUPPLIER | S-101, S-102, S-103 |
| MATERIAL_ID | STRING | Material | PK, FK to MATERIAL | CMP-1195, CMP-1250, KIT-109 |
| QUALIFIED_FLG | STRING | Supplier is qualified for the material. Global, not per plant |  | N, Y |
| PRIMARY_FLG | STRING | Primary supplier |  | N, Y |

Origin: D1, D13, D14, D15, D27, KLR, MS, MSYS.

#### dbo.PLANT

Rows: 4.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| PLANT_ID | STRING | Plant code | PK | PL-01, PL-02, PL-03, PL-04 |
| PLANT_NM | STRING | Plant name |  | Harborside Solutions Plant, Kilbride Sterile Plant, Lakeview Ophthalmics Plant, Riverside Sterile Operations |
| COUNTRY | STRING | Country code |  | IE, US |

Origin: D1, KLR.

#### dbo.PLANT_MATERIAL

Rows: 1,393.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| PLANT_ID | STRING | Plant | PK, FK to PLANT | PL-01, PL-02, PL-03, PL-04 |
| MATERIAL_ID | STRING | Material the plant makes | PK, FK to MATERIAL | FG-3014, FG-3018, FG-3022 |

Origin: D1, KLR.

#### dbo.MATERIAL_NDC_XREF

Rows: 85.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| MATERIAL_ID | STRING | Finished-good material | PK, FK to MATERIAL | FG-1001, FG-1002, FG-1003 |
| NDC | STRING | Commercial NDC, dashed in 5-4-2 form |  | 99101-0101-05, 99101-0101-10, 99101-0202-05 |

Origin: D1, KLR.

#### dbo.PURCH_ORD

Rows: 5,601.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| PO_ID | STRING | Purchase order | PK | PO000619, PO000620, PO000621 |
| SUPPLIER_ID | STRING | Supplier | FK to SUPPLIER | S-130, S-201, S-147 |
| MATERIAL_ID | STRING | Material ordered | FK to MATERIAL | RM-222, CMP-310, RM-1836 |
| ORDER_DT | DATE | Order date |  | 2025-09-20 to 2026-10-05 |
| PROMISED_SHIP_DT | DATE | Promised ship date |  | 2025-10-16 to 2026-11-28 |
| ACTUAL_SHIP_DT | DATE | Actual ship date |  | 2025-10-15 to 2026-09-30 |
| QTY | INT | Quantity |  | 100 to 9950 |
| STATUS | STRING | PO status |  | CLOSED, OPEN |

Origin: D1, D16, GA, MS.

#### dbo.PURCH_ORD_ARCHIVE

Rows: 618.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| PO_ID | STRING | Purchase order | PK | PO000001, PO000002, PO000003 |
| SUPPLIER_ID | STRING | Supplier | FK to SUPPLIER | S-124, S-130, S-162 |
| MATERIAL_ID | STRING | Material ordered | FK to MATERIAL | RM-2257, RM-2509, RM-1477 |
| ORDER_DT | DATE | Order date |  | 2025-08-01 to 2025-09-30 |
| PROMISED_SHIP_DT | DATE | Promised ship date |  | 2025-08-17 to 2025-11-26 |
| ACTUAL_SHIP_DT | DATE | Actual ship date |  | 2025-08-19 to 2025-12-02 |
| QTY | INT | Quantity |  | 100 to 9950 |
| STATUS | STRING | PO status |  | CLOSED |

Origin: D1, D4, D16.

#### dbo.DC

Rows: 3.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| DC_ID | STRING | Distribution center code | PK | DC-CENTRAL, DC-EAST, DC-WEST |
| DC_NM | STRING | DC name |  | Central Distribution Center, East Distribution Center, West Distribution Center |
| REGION | STRING | Service region |  | CENTRAL, EAST, WEST |

Origin: D1.

#### dbo.DC_INV

Rows: 390.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| DC_ID | STRING | DC | PK, FK to DC | DC-CENTRAL, DC-EAST, DC-WEST |
| MATERIAL_ID | STRING | Finished good | PK, FK to MATERIAL | FG-1001, FG-1002, FG-1003, FG-2001, FG-2002 |
| SNAPSHOT_DT | DATE | Snapshot date, weekly on Fridays | PK | 2026-04-03 to 2026-09-25 |
| ON_HAND_UNITS | INT | Units on hand |  | 25 to 1661 |
| SAFETY_STOCK_UNITS | INT | Safety stock |  | 19 to 724 |

Origin: D1, D17, D28, GA, KLR, MS.

#### dbo.WHSLR

Rows: 5.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| WHSLR_ID | STRING | Wholesaler code | PK | W-01, W-02, W-03, W-04, W-05 |
| WHSLR_NM | STRING | Wholesaler name |  | Atlas Pharma Supply, Bridgeport Wholesale Drug, Heartland Rx Distribution, Keystone Drug Distributors, Pacific Crest Pharma |
| REGION | STRING | Region |  | CENTRAL, EAST, WEST |

Origin: D1, KLR.

#### dbo.WHSLR_SHIP

Rows: 6,550.

| Column | Type | Meaning | Keys | Examples |
|---|---|---|---|---|
| SHIP_ID | STRING | Shipment | PK | SH000001, SH000002, SH000003 |
| DC_ID | STRING | Shipping DC | FK to DC | DC-CENTRAL, DC-EAST, DC-WEST |
| WHSLR_ID | STRING | Receiving wholesaler | FK to WHSLR | W-01, W-02, W-03, W-04, W-05 |
| MATERIAL_ID | STRING | Finished good | FK to MATERIAL | FG-1001, FG-1002, FG-1003, FG-2001, FG-2002 |
| SHIP_DT | DATE | Ship date |  | 2025-09-29 to 2026-09-29 |
| UNITS | INT | Units shipped |  | 1 to 57 |

Origin: D1, MS.

## 8. Origin and source keys

This schema follows the dataset used in the earlier knowledge-layer experiments. The original generator was lost. The tables, columns, traps and rules were rebuilt from the evidence in the sibling repo `knowledge-layer-results`, and `src/pharma_data/` now generates the data. Each key below maps to one file in that repo, relative to its root.

| Key | File |
|---|---|
| D1 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/A_Q12.jsonl` |
| D2 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/A_Q13.jsonl` |
| D3 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/A_Q4.jsonl` |
| D4 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/B_Q1.jsonl` |
| D5 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/B_Q2.jsonl` |
| D6 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/B_Q3.jsonl` |
| D7 | `experiment-1-conversation/history/raw/eval_20260930T1915_r3/B_Q13.jsonl` |
| D8 | `experiment-1-conversation/history/removed-question/eval_20260930T1803_r2/A_Q3.jsonl` |
| D9 | `experiment-1-conversation/raw/eval_20260930T1803_r1/A_Q1.jsonl` |
| D10 | `experiment-1-conversation/raw/eval_20260930T1803_r1/A_Q9.jsonl` |
| D11 | `experiment-1-conversation/raw/eval_20260930T1915_r3/A_Q4.jsonl` |
| D12 | `experiment-1-conversation/history/raw/eval_20260930T1803_r3/A_Q4.jsonl` |
| D13 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/B_Q10.jsonl` |
| D14 | `experiment-1-conversation/history/raw/eval_20260930T1803_r2/B_Q10.jsonl` |
| D15 | `experiment-1-conversation/raw/eval_20260930T1803_r1/A_Q10.jsonl` |
| D16 | `experiment-1-conversation/raw/eval_20260930T1803_r2/A_Q14.jsonl` |
| D17 | `experiment-1-conversation/history/raw/eval_20260930T1803_r3/A_Q12.jsonl` |
| D18 | `experiment-1-conversation/raw/eval_20260930T1803_r3/A_Q9.jsonl` |
| D19 | `experiment-1-conversation/history/raw/eval_20260930T1803_r2/B_Q2.jsonl` |
| D20 | `experiment-1-conversation/history/removed-question/eval_20260930T1803_r1/A_Q3.jsonl` |
| D21 | `experiment-1-conversation/raw/eval_20260930T1803_r1/A_Q3.jsonl` |
| D22 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/B_Q4.jsonl` |
| D23 | `experiment-1-conversation/history/raw/eval_20260930T1803_r2/A_Q13.jsonl` |
| D24 | `experiment-1-conversation/history/raw/eval_20260930T1803_r3/A_Q13.jsonl` |
| D25 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/B_Q13.jsonl` |
| D26 | `experiment-1-conversation/history/raw/eval_20260930T1803_r3/B_Q1.jsonl` |
| D27 | `experiment-1-conversation/history/raw/eval_20260930T1803_r1/B_Q11.jsonl` |
| D28 | `experiment-1-conversation/raw/eval_20260930T1803_r1/A_Q6.jsonl` |
| D29 | `experiment-1-conversation/raw/eval_20260930T1803_r2/A_Q3.jsonl` |
| D30 | `experiment-1-conversation/history/raw/eval_20260930T1915_r3/B_Q4.json` |
| X1 | `experiment-2-execution/raw/r1/A_T1.jsonl` |
| X2 | `experiment-2-execution/development-runs/execution_dry1/B_T1.jsonl` |
| X3 | `experiment-2-execution/development-runs/execution_dry2/A_T1.jsonl` |
| T1 | `experiment-1-conversation/transcripts/Q6/A_r1_20260930T1803.md` |
| T2 | `experiment-1-conversation/transcripts/Q11/A_r2_20260930T1803.md` |
| MS | `knowledge-layer/model/execution/semantic_model.yaml` |
| MJ | `knowledge-layer/model/execution/join_paths.yaml` |
| MML | `knowledge-layer/model/execution/metric_links.yaml` |
| MB | `knowledge-layer/model/execution/business_rules.yaml` |
| MBC | `knowledge-layer/model/conversation/business_rules.yaml` |
| MP | `knowledge-layer/model/execution/policies.yaml` |
| MDP | `knowledge-layer/model/execution/data_products.yaml` |
| MDOM | `knowledge-layer/model/execution/domain.yaml` |
| MDOMC | `knowledge-layer/model/conversation/domain.yaml` |
| MSYS | `knowledge-layer/model/execution/systems.yaml` |
| MT | `knowledge-layer/model/execution/tools.yaml` |
| MA | `knowledge-layer/model/execution/agents.yaml` |
| MO | `knowledge-layer/model/execution/org.yaml` |
| MPR | `knowledge-layer/model/execution/process.yaml` |
| KLR | `knowledge-layer/README.md` |
| KQ | `knowledge-layer/queries/` |
| GA | `experiment-1-conversation/inputs/golden_answers.json` |
| QY | `experiment-1-conversation/inputs/questions.yaml` |
| QR | `experiment-1-conversation/inputs/questions_removed.yaml` |
| E1R | `experiment-1-conversation/README.md` |
| AP | `experiment-2-execution/inputs/agent_prompts.py` |
| TK | `experiment-2-execution/inputs/tasks.yaml` |
