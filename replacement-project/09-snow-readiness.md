# Snowflake pilot cost readiness

**6C decision as of 2026-12-17 — skip paid Snowflake operations for now.** The public unit prices are available. A statement timeout alone cannot bound the warehouse’s billable lifetime or the cloud services it consumes. Keep the cumulative Snowflake limit at **$50**. All gateway calls on either platform, including extraction and retries, draw from the separate **$50 Databricks** limit. No other paid services.

## Target and price evidence

Research used revision `25c02e52`, local configuration and manifest metadata, public DNS and official publications. No login, SQL, model call, warehouse start or service change was made for this review.

- The configured warehouse matches [the project DDL](../infra/snowflake/snowflake_roles.sql#L17-L19). It specifies X-Small, auto-resume and 60 seconds to idle suspension. [The project’s December 16 check](../snowflake.md#L174) records Standard Edition. The configured endpoint’s DNS alias identifies AWS `us-west-2`, consistent with [US West (Oregon)](https://docs.snowflake.com/en/user-guide/intro-regions). DNS indicates routing. It does not attest to a billing contract or live warehouse configuration.
- [Snowflake’s Service Consumption Table, effective December 16, 2026](https://www.snowflake.com/legal-files/CreditConsumptionTable.pdf#page=4), Table 2(a), lists **$2.00 per platform credit** for AWS Oregon Standard. Use this approved on-demand ceiling for that match. Actual discounts are unknown. The highest listed Standard rate across pages 4–6 is $3.25. That sensitivity check only covers listed Standard regions.
- [Tables 1(a) and 1(b)](https://www.snowflake.com/legal-files/CreditConsumptionTable.pdf#page=2) give one AWS X-Small standard cluster **1 credit/hour Gen1 or 1.35 Gen2**. The DDL omits generation. Allow **$2.70/hour** for either generation at the matched price. [Gen2 defaults](https://docs.snowflake.com/en/user-guide/warehouses-gen2) cannot identify an existing deployment. [Query acceleration](https://docs.snowflake.com/en/user-guide/query-acceleration-service) requires Enterprise or higher. Reject a different product, size, edition, added clusters or unpriced features.
- [Billing terms, page 1](https://www.snowflake.com/legal-files/CreditConsumptionTable.pdf#page=1) set a **60-second minimum per start or resume** for this warehouse, then bill by whole seconds rounded up. For each continuous active interval of `t` seconds reserve `$2.70 × max(60, ceil(t)) / 3600`. Include idle time through suspension. The minimum at that rate is **$0.045**. A resume starts a new minimum.

## Small public case, conditional warehouse amounts

The planning unit agreed with dbx is one W case, two agent turns, one SQL read and one extraction, with zero retries. This is illustrative. The [current harness](../eval/config/harness.yaml) allows 25 turns and two extra infrastructure attempts. A turn can request multiple tools. Enforce the frozen statement and retry counts separately before using these numbers.

Assume each statement can cause a separate resume. For arithmetic below allow **120 additional seconds per statement** for all time outside its timeout, including startup, cancellation, idle time and suspension. This is a sensitivity assumption. [Snowflake checks for suspension roughly every 30 seconds](https://docs.snowflake.com/en/sql-reference/sql/create-warehouse#optional-properties) and gives no precise deadline. These amounts become upper bounds only with evidence guaranteeing those total intervals.

| Operation | Assumed maximum active seconds | Warehouse USD at $2 per credit |
|---|---:|---:|
| One [tool statement](../src/pharma_semantic/shared/tool_contract.py#L25) | 60 + 120 | $0.135 |
| One [auditor history window](../src/pharma_eval/scoring/audit_history.py#L178) | 60 + 120 | $0.135 |
| One [preflight statement](../src/pharma_eval/agent/snowflake_preflight.py#L87) | 120 + 120 | $0.180 |
| Base preflight, one W read and one history window | 108 × 240 + 2 × 180 | $19.71 |
| Layer-inclusive preflight instead, same W read and history | 168 × 240 + 2 × 180 | $30.51 |

The [preflight loops](../src/pharma_eval/agent/snowflake_preflight.py#L501-L524) give 22 fixed calls across four roles and the auditor plus one per non-VG table count and fingerprint. Local `data/manifest.json` and `data/fingerprints.json` each list 43 entries, conservatively counting all. Layer checks add four times eight setup/probe statements plus four times seven functions from the local `runs-local/snowflake-layer/deploy_plan.json`. Recount from frozen inputs. Include every additional connection setup, sample, audit window, retry and reconciliation call. At $3.25 per credit the layer-inclusive example reaches **$49.58** rounded up before cloud services.

## What still prevents dispatch

1. **Cloud services.** [Page 1](https://www.snowflake.com/legal-files/CreditConsumptionTable.pdf#page=1) prices usage at 4.4 credits per cloud service hour, or **$8.80 per resource-hour** here. [Daily UTC billing](https://docs.snowflake.com/en/user-guide/cost-understanding-compute) deducts up to 10% of eligible warehouse credits. Assume zero deduction. Authentication, compilation and metadata activity can consume services. No reviewed source guarantees a maximum resource-hour count per request or a one-to-one relationship with elapsed time. Do not use 10% as a surcharge ceiling.
2. **Runtime and attribution.** Verify exclusive warehouse use, effective configuration and bounded time to suspension. [Statement timeout](https://docs.snowflake.com/en/sql-reference/parameters#statement-timeout-in-seconds) covers queueing, locks, compilation and execution. The [connector](../src/pharma_eval/agent/sql_backends.py#L318) sets it at connection creation. Verify fresh session limits. [Resource monitors](https://docs.snowflake.com/en/user-guide/resource-monitors) can overshoot and cannot stop cloud services. The [existing credits check](../scripts/snowflake_tool_check.py#L431-L483) uses the warehouse, totals whole clock hours and allows six hours after hour-end for reporting. It cannot authorize dispatch.
3. **Admission.** Require defensible upper bounds on both resource quantities, prior spend and outstanding reservations. Reserve the complete next operation, including checks and recovery, against both applicable ledgers before calling either platform. Stop on ambiguous usage, a changed target, missing price, omitted operation or insufficient balance. Until those conditions hold, retain offline fixtures and skip the Snowflake leg, including live preflight and metering.
