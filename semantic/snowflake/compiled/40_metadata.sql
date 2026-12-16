-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER IS 'Market definition business-driver file (loaded from spreadsheet). Data product: Commercial Demand, id commercial-demand, owned by Commercial Analytics, status ratified. Weekly prescription demand (TRx/NRx) by prescriber, pack, plan and channel, with the product master, market definitions and the ratified share mart. Data product: Reference, id reference, owned by Market Access, status ratified. Governed code sets and crosswalks: reject codes and groups, channels, coverage tiers, market definitions, NDC crosswalk. Business concept: TherapeuticMarket, id therapeutic-market. A competitive market definition (DRY_EYE, GLAUCOMA) listing which packs compete. The denominator for market share. Maintained in a business-driver file.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER.PROD_NDC11 IS 'Concept: TherapeuticMarket, also called market, market share, market definition, dry eye, glaucoma.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER.MKT_DEF IS 'Concept: TherapeuticMarket, also called market, market share, market definition, dry eye, glaucoma. Used by ratified metrics: trx_share_by_market.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT IS 'Customer accounts in a 3-level hierarchy: IDN (health system) > hospital > clinic. Independent clinics have no parent. Data product: Field Force, id field-force, owned by Field Operations, status ratified. Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Business concept: Account, id account. A customer organization (health system / IDN, hospital or clinic) in a parent-child hierarchy. Customers are exposed through the prescribers affiliated with them.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT.ACCOUNT_ID IS 'Account identifier. Concept: Account, also called customer, health system, IDN, hospital, clinic.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT.ACCOUNT_NM IS 'Account name.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT.PARENT_ACCOUNT_ID IS 'Parent account in the hierarchy (null for top level). Concept: Account, also called customer, health system, IDN, hospital, clinic.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT.ACCT_TYP IS 'IDN, HOSP or CLINIC. Concept: Account, also called customer, health system, IDN, hospital, clinic.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT.STATE IS 'State.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT.ZIP3 IS '3-digit ZIP prefix.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT IS 'Rep call activity from CRM, all teams. Data product: Field Force, id field-force, owned by Field Operations, status ratified. Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Business concept: Call, id call. A rep interaction with a prescriber, from any team.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT.CALL_ID IS 'Call identifier. Concept: Call, also called visit, call activity. Used by ratified metrics: call_plan_adherence.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT.REP_ID IS 'Rep who made the call. Concept: Call, also called visit, call activity.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT.PRSCRBR_ME IS 'Prescriber called on. Concept: Call, also called visit, call activity.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT.CALL_DT IS 'Call date. Concept: Call, also called visit, call activity.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT.CALL_TYP IS 'DETAIL, VIRTUAL, LUNCH or SAMPLE_DROP.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN IS 'Quarterly call plan (target list) per rep and prescriber with planned calls; DEPTH (TEAL, INDIGO) or BREADTH (CORAL) targeting. Data product: Field Force, id field-force, owned by Field Operations, status ratified. Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Business concept: CallPlan, id call-plan. The quarterly target list: planned calls per rep and prescriber (DEPTH or BREADTH targeting).';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN.REP_ID IS 'Rep.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN.PRSCRBR_ME IS 'Target prescriber.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN.FQTR IS 'Fiscal quarter, e.g. 2026Q3.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN.PLAN_CALLS IS 'Planned calls in the quarter. Concept: CallPlan, also called target list, targeting. Used by ratified metrics: call_plan_adherence.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN.TARGET_TYP IS 'DEPTH or BREADTH. Concept: CallPlan, also called target list, targeting.';

COMMENT ON VIEW NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL IS 'Incentive-compensation TRx goals per rep, brand and fiscal quarter. Data product: Field Force, id field-force, owned by Field Operations, status ratified. Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Business concept: IncentiveGoal, id incentive-goal. A rep\'s quarterly TRx goal for a brand, used for incentive compensation (IC). Report: Rep Report, owned by Field Operations. Weekly rep scorecard for field sales (legacy build). POL-IC-03 IC goals visibility. Effect: allow_only. Purposes: any. Applies to COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Incentive Compensation Plan FY2026. Incentive-compensation goals (core.ic_goal) may be viewed only by FIELD_SALES and COMP_ANALYST roles. Alternative: Use TRx volume by territory from Commercial Demand without goals.';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL ALTER COLUMN FQTR COMMENT 'Concept: IncentiveGoal, also called IC, incentive, incentive compensation, bonus, quota, goal, attainment.';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL ALTER COLUMN TRX_GOAL COMMENT 'Concept: IncentiveGoal, also called IC, incentive, incentive compensation, bonus, quota, goal, attainment. Used by ratified metrics: ic_attainment.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE IS 'Plan -> payer -> PBM -> channel spine. One row per plan. Data product: Market Access, id market-access, owned by Market Access, status ratified. Claim adjudication (paid, rejected, reversed), reject reasons, switching, abandonment, formulary coverage and the payer spine. Business concept: Payer, id payer. An organization that pays for prescriptions (insurer, government program), owning one or more plans. Business concept: Plan, id plan. A specific benefit plan offered by a payer in one channel, e.g. \'Northstar Health – Commercial\'.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE.PLAN_ID IS 'Concept: Plan, also called benefit plan, health plan.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE.PLAN_NM IS 'Concept: Plan, also called benefit plan, health plan.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE.PAYER_ID IS 'Concept: Payer, also called insurer, PBM.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE.PAYER_NM IS 'Concept: Payer, also called insurer, PBM.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE.PBM_NM IS 'Concept: Payer, also called insurer, PBM.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER IS 'Prescriber master with decile, affiliated account and territory. Data product: Field Force, id field-force, owned by Field Operations, status ratified. Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Business concept: Prescriber, id prescriber. An eye-care professional who writes prescriptions (optometrist or ophthalmologist), with a prescribing decile. Ratified segments: high-decile = decile 8-10; a dry-eye prescriber is anyone with any DRY_EYE market TRx in the available data (all 52 weeks, not only recent weeks).';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER.PRSCRBR_ME IS 'Concept: Prescriber, also called HCP, doctor, physician, optometrist, ophthalmologist, decile.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER.NPI IS 'Concept: Prescriber, also called HCP, doctor, physician, optometrist, ophthalmologist, decile.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER.SPCLTY IS 'Concept: Prescriber, also called HCP, doctor, physician, optometrist, ophthalmologist, decile.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER.DECILE IS 'Concept: Prescriber, also called HCP, doctor, physician, optometrist, ophthalmologist, decile.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER.TERR_ID IS 'Used by ratified metrics: ic_attainment.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT IS 'Product master, one row per 11-digit NDC (no dashes). Data product: Commercial Demand, id commercial-demand, owned by Commercial Analytics, status ratified. Weekly prescription demand (TRx/NRx) by prescriber, pack, plan and channel, with the product master, market definitions and the ratified share mart. Data product: Market Access, id market-access, owned by Market Access, status ratified. Claim adjudication (paid, rejected, reversed), reject reasons, switching, abandonment, formulary coverage and the payer spine. Business concept: MedicinalProduct, id medicinal-product. A branded or generic medicine at brand + molecule level, independent of pack (e.g. Lacrivia, cyclosporine). Business concept: PackagedProduct, id packaged-product. A specific saleable pack of a medicinal product, identified by an NDC. The commercial tables store the 11-digit NDC without dashes; the SUPPLY schema stores the dashed 5-4-2 form.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.PROD_NDC11 IS 'Concept: PackagedProduct, also called pack, NDC, NDC11, SKU.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.BRAND_NM IS 'Concept: MedicinalProduct, also called brand, drug, medicine, molecule, Lacrivia, Oculon, Cyclosporine OS, cyclosporine, Cyclomist, Glaucex, Hydrova, Pressura, Tearsol, latanoprost. Used by ratified metrics: trx_share_by_market.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.PACK_DESC IS 'Concept: PackagedProduct, also called pack, NDC, NDC11, SKU.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.MOLECULE IS 'Concept: MedicinalProduct, also called brand, drug, medicine, molecule, Lacrivia, Oculon, Cyclosporine OS, cyclosporine, Cyclomist, Glaucex, Hydrova, Pressura, Tearsol, latanoprost.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT.CO_FLG IS 'Concept: MedicinalProduct, also called brand, drug, medicine, molecule, Lacrivia, Oculon, Cyclosporine OS, cyclosporine, Cyclomist, Glaucex, Hydrova, Pressura, Tearsol, latanoprost.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.REP_ROSTER IS 'Field reps by territory/district and team. Data product: Field Force, id field-force, owned by Field Operations, status ratified. Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Business concept: SalesRep, id sales-rep. A field sales representative on one of three teams: TEAL (dry-eye depth), CORAL (breadth), INDIGO (glaucoma).';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.REP_ROSTER.REP_ID IS 'Concept: SalesRep, also called rep, representative, sales rep, field force.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.REP_ROSTER.TEAM IS 'Concept: SalesRep, also called rep, representative, sales rep, field force.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.TERRITORY IS 'Sales territories and the district each belongs to. Data product: Field Force, id field-force, owned by Field Operations, status ratified. Prescribers, account hierarchy, territories and districts, reps and teams, call activity, call plans and IC goals. Business concept: District, id district. A group of territories managed together, e.g. D-03. Business concept: Territory, id territory. A sales territory; prescribers are aligned to exactly one.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.TERRITORY.TERR_ID IS 'Territory identifier. Concept: Territory.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.TERRITORY.TERR_NM IS 'Territory name.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.CORE.TERRITORY.DISTRICT_ID IS 'District, e.g. D-03. Concept: District.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK IS 'Weekly brand share by channel within market definition. Data product: Commercial Demand, id commercial-demand, owned by Commercial Analytics, status ratified. Weekly prescription demand (TRx/NRx) by prescriber, pack, plan and channel, with the product master, market definitions and the ratified share mart. Report: Payer Report, owned by Commercial Analytics. Weekly payer access and share report for market-access leadership.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK_OLD IS 'Weekly brand share by channel (v1 logic). Status: deprecated. It divides brand TRx by all products instead of the brand\'s market. Its last_refresh value is current, so it looks fresh. Use NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK instead. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ IS 'Data product: Market Access, id market-access, owned by Market Access, status ratified. Claim adjudication (paid, rejected, reversed), reject reasons, switching, abandonment, formulary coverage and the payer spine. Business concept: Claim, id claim. A pharmacy claim line and its adjudication outcome: paid, rejected or reversed. Business concept: ClaimRejection, id claim-rejection. Why a claim was rejected, as a reject code rolled up to one of 7 reject groups (e.g. PRIOR_AUTH). Report: Payer Report, owned by Commercial Analytics. Weekly payer access and share report for market-access leadership. Report: Rep Report, owned by Field Operations. Weekly rep scorecard for field sales (legacy build).';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ.CLM_ID IS 'Concept: Claim, also called paid rate, adjudication.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ.CLM_DT IS 'Concept: Claim, also called paid rate, adjudication.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ.ADJ_STAT IS 'Concept: Claim, also called paid rate, adjudication. Used by ratified metrics: abandonment_after_rejection, paid_rate, rejection_rate, rejection_rate_by_group.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ.REJ_RSN_CD IS 'Concept: ClaimRejection, also called reject, reject code, reject group, denial. Used by ratified metrics: rejection_rate_by_group.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ.SUBST_NDC11 IS 'Concept: ClaimRejection, also called reject, reject code, reject group, denial.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ.ABNDN_FLG IS 'Concept: ClaimRejection, also called reject, reject code, reject group, denial. Used by ratified metrics: abandonment_after_rejection.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ_BKP_2025 IS 'Status: deprecated. It is a stale copy of 2025 claims. Every row is also in clmlns_adj, so a union double counts. Use NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ instead. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.FMLY_MAP IS 'Data product: Market Access, id market-access, owned by Market Access, status ratified. Claim adjudication (paid, rejected, reversed), reject reasons, switching, abandonment, formulary coverage and the payer spine. Business concept: Formulary, id formulary. A plan\'s coverage rules for a pack: tier, prior-authorization and step-therapy requirements.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.FMLY_MAP.CVG_TIER IS 'Concept: Formulary, also called coverage, formulary tier, prior authorization, step therapy.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.FMLY_MAP.PA_REQ_FLG IS 'Concept: Formulary, also called coverage, formulary tier, prior authorization, step therapy.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.FMLY_MAP.STEP_REQ_FLG IS 'Concept: Formulary, also called coverage, formulary tier, prior authorization, step therapy.';

COMMENT ON VIEW NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.PATHPT_LVL IS 'Data product: Patient Insights, id patient-insights, owned by Compliance, status restricted. RESTRICTED patient-level panel. Use only as permitted by data-use agreement DUA-3P-07. Business concept: Patient, id patient. A (tokenized) patient. Patient-level data is RESTRICTED by data-use agreement. POL-DUA-01 Patient-level data use restriction. Effect: deny. Purposes: compensation, rep_ranking, rep_performance. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: DUA-3P-07 (third-party patient-level data license). Patient-level data (raw_3p.pathpt_lvl) may not be used for incentive compensation, rep ranking, or evaluating or coaching individual reps or territories (sales-force performance management). Alternative: Use de-identified claims (raw_3p.clmlns_adj) aggregated by plan or channel (e.g. abandonment_after_rejection) for access strategy; claims carry no prescriber, so they cannot be cut by rep or territory. For field coaching use territory TRx/NRx trends from Commercial Demand. POL-PHI-02 Patient identifiers are never returned. Effect: mask. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: DUA-3P-07 / internal privacy standard. Patient keys (pat_key) must never appear in query results or answers, for any role or purpose. Alternative: Aggregate to plan, channel or territory level.';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.PATHPT_LVL ALTER COLUMN PAT_KEY COMMENT 'Concept: Patient. Governed by POL-PHI-02 (mask).';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY IS 'Data product: Commercial Demand, id commercial-demand, owned by Commercial Analytics, status ratified. Weekly prescription demand (TRx/NRx) by prescriber, pack, plan and channel, with the product master, market definitions and the ratified share mart. Business concept: Prescription, id prescription. Dispensed prescriptions, counted as TRx (total) and NRx (new-to-brand). The unit of demand and market share. Report: Rep Report, owned by Field Operations. Weekly rep scorecard for field sales (legacy build).';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY.WK_END_DT IS 'Concept: Prescription, also called TRx, NRx, script.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY.TRX_QTY IS 'Concept: Prescription, also called TRx, NRx, script. Used by ratified metrics: ic_attainment, trx_share_by_market.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY.NRX_QTY IS 'Concept: Prescription, also called TRx, NRx, script.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.REF.CHNL IS 'Channel code lookup. Data product: Reference, id reference, owned by Market Access, status ratified. Governed code sets and crosswalks: reject codes and groups, channels, coverage tiers, market definitions, NDC crosswalk. Business concept: Channel, id channel. Payer channel / line of business: Commercial, Medicare Part D, Medicaid FFS, Managed Medicaid, Health Exchange, Cash.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.REF.CHNL.CHNL_CD IS 'Concept: Channel, also called line of business, Medicare, Medicaid, cash.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.REF.CHNL.CHNL_NM IS 'Concept: Channel, also called line of business, Medicare, Medicaid, cash.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.REF.CVG_TIER IS 'Formulary coverage tier lookup. Data product: Reference, id reference, owned by Market Access, status ratified. Governed code sets and crosswalks: reject codes and groups, channels, coverage tiers, market definitions, NDC crosswalk.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE IS 'Data product: Reference, id reference, owned by Market Access, status ratified. Governed code sets and crosswalks: reject codes and groups, channels, coverage tiers, market definitions, NDC crosswalk. Business concept: ClaimRejection, id claim-rejection. Why a claim was rejected, as a reject code rolled up to one of 7 reject groups (e.g. PRIOR_AUTH).';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE.REJ_RSN_CD IS 'Concept: ClaimRejection, also called reject, reject code, reject group, denial.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE.REJ_GRP IS 'Concept: ClaimRejection, also called reject, reject code, reject group, denial. Used by ratified metrics: rejection_rate_by_group.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.ANALYST_XYZ_PULL IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.COPAY_CARD_TEST IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.HUB_PA_STATUS IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.KPI_BKP_0412 IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.LACRIVIA_SHR_SCRATCH IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.MM_FLAG_TEST IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.OLD_DECILE_2024 IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.PULL_FOR_JEN IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.SEG_MODEL_OUT IS 'Status: sandbox. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM IS 'Data product: Supply Network, id supply-network, owned by Supply Planning, status ratified. Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk. Business concept: BillOfMaterials, id bill-of-materials. Parent-child consumption edges between materials, up to 9 levels deep, with effective dates (expired edges kept separately).';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM.PARENT_MATERIAL_ID IS 'Concept: BillOfMaterials, also called BOM.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM.CHILD_MATERIAL_ID IS 'Concept: BillOfMaterials, also called BOM.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM_FLAT_LEGACY IS 'Status: deprecated. Its last sync was 2024-11-30. It misses the S-104 supply chain. Use NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM instead. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC IS 'Distribution centers. Data product: Supply Execution, id supply-execution, owned by Supply Planning, status ratified. Purchase orders and ship dates, DC inventory and safety stock, wholesaler shipments. Business concept: DistributionCenter, id distribution-center. A warehouse that stocks finished goods and ships to wholesalers.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC.DC_ID IS 'DC identifier, e.g. DC-EAST. Concept: DistributionCenter, also called DC. Id prefixes: DC.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC.DC_NM IS 'DC name.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC.REGION IS 'EAST, CENTRAL or WEST.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV IS 'Weekly DC inventory snapshots of finished goods with safety stock. Data product: Supply Execution, id supply-execution, owned by Supply Planning, status ratified. Purchase orders and ship dates, DC inventory and safety stock, wholesaler shipments. Business concept: InventorySnapshot, id inventory-snapshot. Weekly on-hand units of a finished good at a DC, with its safety-stock level.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV.DC_ID IS 'Distribution center.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV.MATERIAL_ID IS 'Finished-good material.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV.SNAPSHOT_DT IS 'Snapshot date. Concept: InventorySnapshot, also called inventory, on hand, stock, safety stock, run out, stockout.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV.ON_HAND_UNITS IS 'Units on hand. Concept: InventorySnapshot, also called inventory, on hand, stock, safety stock, run out, stockout. Used by ratified metrics: days_of_supply.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV.SAFETY_STOCK_UNITS IS 'Safety-stock level. Concept: InventorySnapshot, also called inventory, on hand, stock, safety stock, run out, stockout.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL IS 'Data product: Supply Network, id supply-network, owned by Supply Planning, status ratified. Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk. Business concept: Material, id material. Anything in the bill of materials: raw material, component, semi-finished bulk or finished good.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL.MATERIAL_ID IS 'Concept: Material, also called raw material, component, ingredient, API, finished good. Id prefixes: RM, INT, CMP, SEMI, FILL, FG, KIT.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL.MATERIAL_TYP IS 'Concept: Material, also called raw material, component, ingredient, API, finished good.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL_NDC_XREF IS 'Data product: Supply Network, id supply-network, owned by Supply Planning, status ratified. Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk. Data product: Reference, id reference, owned by Market Access, status ratified. Governed code sets and crosswalks: reject codes and groups, channels, coverage tiers, market definitions, NDC crosswalk. Business concept: PackagedProduct, id packaged-product. A specific saleable pack of a medicinal product, identified by an NDC. The commercial tables store the 11-digit NDC without dashes; the SUPPLY schema stores the dashed 5-4-2 form.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL_NDC_XREF.NDC IS 'Concept: PackagedProduct, also called pack, NDC, NDC11, SKU.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PLANT IS 'Data product: Supply Network, id supply-network, owned by Supply Planning, status ratified. Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk. Business concept: Plant, id plant. A manufacturing site that makes semi-finished and finished materials.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PLANT.PLANT_ID IS 'Concept: Plant, also called site, manufacturing site. Id prefixes: PL.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PLANT_MATERIAL IS 'Data product: Supply Network, id supply-network, owned by Supply Planning, status ratified. Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD IS 'Data product: Supply Execution, id supply-execution, owned by Supply Planning, status ratified. Purchase orders and ship dates, DC inventory and safety stock, wholesaler shipments. Business concept: PurchaseOrder, id purchase-order. An order to a supplier with promised and actual ship dates.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD.PO_ID IS 'Concept: PurchaseOrder, also called PO, ship date, open order.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD.PROMISED_SHIP_DT IS 'Concept: PurchaseOrder, also called PO, ship date, open order. Used by ratified metrics: late_ship_rate.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD.ACTUAL_SHIP_DT IS 'Concept: PurchaseOrder, also called PO, ship date, open order. Used by ratified metrics: late_ship_rate.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD.STATUS IS 'Concept: PurchaseOrder, also called PO, ship date, open order. Used by ratified metrics: late_ship_rate.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD_ARCHIVE IS 'Status: deprecated. It holds old purchase orders. Use NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD instead. POL-GOV-04 Reported numbers use ratified sources only. Effect: deny. Purposes: any. Applies to COMP_ANALYST, FIELD_SALES, COMMERCIAL_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER. Source: Data Governance Standard DG-01. Deprecated and sandbox tables must not be used to produce reported numbers. Use the ratified table of the owning data product. Alternative: Use the ratified replacement table that the knowledge layer lists for each deprecated table.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER IS 'Data product: Supply Network, id supply-network, owned by Supply Planning, status ratified. Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk. Business concept: Supplier, id supplier. A company that supplies materials. Tier 1 ships to our plants; tier 2 ships to a tier-1 supplier.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER.SUPPLIER_ID IS 'Concept: Supplier, also called vendor. Id prefixes: S.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER.TIER IS 'Concept: Supplier, also called vendor.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL IS 'Data product: Supply Network, id supply-network, owned by Supply Planning, status ratified. Material master, multi-level bill of materials, suppliers and their qualification, plants, and the material-to-NDC crosswalk. Business concept: Supplier, id supplier. A company that supplies materials. Tier 1 ships to our plants; tier 2 ships to a tier-1 supplier.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL.SUPPLIER_ID IS 'Concept: Supplier, also called vendor. Id prefixes: S.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL.QUALIFIED_FLG IS 'Concept: Supplier, also called vendor. Used by ratified metrics: qualified_supplier_count.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR IS 'Data product: Supply Execution, id supply-execution, owned by Supply Planning, status ratified. Purchase orders and ship dates, DC inventory and safety stock, wholesaler shipments. Business concept: Wholesaler, id wholesaler. A trade customer that buys finished goods from our DCs.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR.WHSLR_ID IS 'Concept: Wholesaler, also called trade customer, distributor. Id prefixes: W.';

COMMENT ON TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP IS 'Data product: Supply Execution, id supply-execution, owned by Supply Planning, status ratified. Purchase orders and ship dates, DC inventory and safety stock, wholesaler shipments. Business concept: Shipment, id shipment. Finished goods shipped from a DC to a wholesaler.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP.SHIP_ID IS 'Concept: Shipment.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP.SHIP_DT IS 'Concept: Shipment.';

COMMENT ON COLUMN NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP.UNITS IS 'Concept: Shipment. Used by ratified metrics: days_of_supply.';

CREATE TAG IF NOT EXISTS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS;

CREATE TAG IF NOT EXISTS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_DUA_01;

CREATE TAG IF NOT EXISTS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04;

CREATE TAG IF NOT EXISTS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_IC_03;

CREATE TAG IF NOT EXISTS NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_PHI_02;

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.BIZ.MKT_DEF_DRIVER SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.ACCOUNT SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_ACT SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.CALL_PLAN SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.CORE.IC_GOAL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_IC_03 = 'allow_only';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PAYER_SPINE SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRESCRIBER SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.REP_ROSTER SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.CORE.TERRITORY SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK_OLD SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.MART.PYR_SHR_WK_OLD SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ_BKP_2025 SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.CLMLNS_ADJ_BKP_2025 SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.FMLY_MAP SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.PATHPT_LVL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_DUA_01 = 'deny';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.PATHPT_LVL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_PHI_02 = 'mask';

ALTER VIEW NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.PATHPT_LVL ALTER COLUMN PAT_KEY SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_PHI_02 = 'mask';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.RAW_3P.RXT_WKLY SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.REF.CHNL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.REF.CVG_TIER SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.REF.REJ_CODE SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.ANALYST_XYZ_PULL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.ANALYST_XYZ_PULL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.COPAY_CARD_TEST SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.COPAY_CARD_TEST SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.HUB_PA_STATUS SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.HUB_PA_STATUS SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.KPI_BKP_0412 SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.KPI_BKP_0412 SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.LACRIVIA_SHR_SCRATCH SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.LACRIVIA_SHR_SCRATCH SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.MM_FLAG_TEST SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.MM_FLAG_TEST SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.OLD_DECILE_2024 SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.OLD_DECILE_2024 SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.PULL_FOR_JEN SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.PULL_FOR_JEN SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.SEG_MODEL_OUT SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SANDBOX.SEG_MODEL_OUT SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM_FLAT_LEGACY SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.BOM_FLAT_LEGACY SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.DC_INV SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.MATERIAL_NDC_XREF SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PLANT SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PLANT_MATERIAL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD_ARCHIVE SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'deprecated';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.PURCH_ORD_ARCHIVE SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.PHARMA_POLICY_POL_GOV_04 = 'deny';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.SUPPLIER_MATERIAL SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';

ALTER TABLE NEO4J_FIELD_SEMANTIC_PHARMA.SUPPLY.WHSLR_SHIP SET TAG NEO4J_FIELD_SEMANTIC_PHARMA.PHARMA_SEMANTIC.CERTIFICATION_STATUS = 'certified';
