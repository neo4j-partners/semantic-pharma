# Stage B on Snowflake: report

Written by buq from each step's log line and JSON report. rvq reads each log before its section is written, and arq settles each step on the round ledger. Ryan runs every step himself, from the main checkout, after arq releases it. No section names the account, a credential or driver error text. The account is written as `<account_locator>`.

## Step a: the reuse check

**Verdict:** Step a passed with exit 0. rvq accepted it, and arq settled it at the $1.08 bound.

| Field | Value |
| --- | --- |
| Run | 2026-12-19, window 06:10:41Z to 06:11:07Z, 26.4 s |
| Command | `scripts/live/stage_b_snowflake.py --step a --connection pharma_stage_b`, ledger id `33f5524d-2e11-4c7e-af27-5a176a8c73ec`, slice `runs-local/demo-round/q1-slice` |
| Session | One operator session as Ryan's own user with role `PHARMA_DEPLOYER`, on `PHARMA_BENCH_WH` |
| Statements | 17: 9 metadata, 8 priced |
| Ledger | Operation `demo-round:stage-b:snowflake:a` reserved 1,080,000 micros and settled 1,080,000 on SNOWFLAKE_SQL |
| Settle label | Bound, not metered |
| Suspend | `ALTER WAREHOUSE PHARMA_BENCH_WH SUSPEND`, confirmed SUSPENDED on the first poll |
| Files | `runs-local/demo-round/snow/stage-b-snowflake-a.log` and `step-a.json` |

### What step a checked

Step a reads the four `PHARMA_BENCH` tables and compares each one with its frozen SLICE.1 parquet file. For each table it compares the row count and the hash of the sorted contract-column rows. Every table matched, so the four tables loaded in Stage A are reused as they are. Nothing was created or loaded.

| Table | Rows expected | Rows counted | Sorted-row hash, both sides |
| --- | ---: | ---: | --- |
| `PHARMA_BENCH.RAW_3P.RXT_WKLY` | 259,059 | 259,059 | `84b9472cae2d373e682c3ad8f2ffdbe7de1c2f52202eaa0b195d9f96066d715a` |
| `PHARMA_BENCH.BIZ.MKT_DEF_DRIVER` | 12 | 12 | `e975804db304f1d421530f6fe0b2cbf2c0d622dfc4d61003631b9c671d43d13b` |
| `PHARMA_BENCH.CORE.PRODUCT` | 12 | 12 | `51ac368baf7aa56397139f1718ad947d49a06099f3ff134bab77d4f6c476773c` |
| `PHARMA_BENCH.REF.CHNL` | 6 | 6 | `f87838464f6e7adb61641e5bc7d32168ee90526028f9139b4b4909072fce1b5a` |

Step a also chose the outside table for step c's deny check: `PHARMA_BENCH.CORE.PRESCRIBER`. Step c reads it as the reader and expects Snowflake to refuse.

### The bound

Each priced statement is priced at 180 s: its 60 s timeout plus 120 s. Step a has 8 priced statements, 4 `COUNT(*)` and 4 contract-column `SELECT`s, so the priced window is 1,440 s, which is $1.08 at 135,000 micros a statement. The real window was 26.4 s. The settlement is the bound, not a metered charge.

### Statements

Every statement ran once with the connector's retries off, and every one returned ok with no errno.

| # | Statement | Query id |
| ---: | --- | --- |
| 1 | `SELECT CURRENT_USER(), CURRENT_ROLE()` | `01c92b32-010e-3994-006e-788707d6f592` |
| 2 | `SHOW WAREHOUSES LIKE 'PHARMA_BENCH_WH'` | `01c92b32-010e-3994-006e-788707d6f596` |
| 3 | `DESCRIBE TABLE PHARMA_BENCH.RAW_3P.RXT_WKLY` | `01c92b32-010e-3992-006e-788707d704b6` |
| 4 | `DESCRIBE TABLE PHARMA_BENCH.BIZ.MKT_DEF_DRIVER` | `01c92b32-010e-3992-006e-788707d704ba` |
| 5 | `DESCRIBE TABLE PHARMA_BENCH.CORE.PRODUCT` | `01c92b32-010e-39ab-006e-788707d7153a` |
| 6 | `DESCRIBE TABLE PHARMA_BENCH.REF.CHNL` | `01c92b32-010e-3994-006e-788707d6f59a` |
| 7 | `SHOW TABLES LIKE 'PRESCRIBER' IN SCHEMA PHARMA_BENCH.CORE` | `01c92b32-010e-39ab-006e-788707d7153e` |
| 8 | `SELECT COUNT(*) FROM PHARMA_BENCH.RAW_3P.RXT_WKLY` | `01c92b32-010e-39b8-006e-788707d6e71e` |
| 9 | Contract-column `SELECT` on `PHARMA_BENCH.RAW_3P.RXT_WKLY` | `01c92b32-010e-39b8-006e-788707d6e722` |
| 10 | `SELECT COUNT(*) FROM PHARMA_BENCH.BIZ.MKT_DEF_DRIVER` | `01c92b33-010e-39ab-006e-788707d7154a` |
| 11 | Contract-column `SELECT` on `PHARMA_BENCH.BIZ.MKT_DEF_DRIVER` | `01c92b33-010e-3992-006e-788707d704be` |
| 12 | `SELECT COUNT(*) FROM PHARMA_BENCH.CORE.PRODUCT` | `01c92b33-010e-3992-006e-788707d704c2` |
| 13 | Contract-column `SELECT` on `PHARMA_BENCH.CORE.PRODUCT` | `01c92b33-010e-3994-006e-788707d6f5a6` |
| 14 | `SELECT COUNT(*) FROM PHARMA_BENCH.REF.CHNL` | `01c92b33-010e-3994-006e-788707d6f5aa` |
| 15 | Contract-column `SELECT` on `PHARMA_BENCH.REF.CHNL` | `01c92b33-010e-39ab-006e-788707d7154e` |
| 16 | `ALTER WAREHOUSE PHARMA_BENCH_WH SUSPEND` | `01c92b33-010e-39b8-006e-788707d6e72e` |
| 17 | `SHOW WAREHOUSES LIKE 'PHARMA_BENCH_WH'` | `01c92b33-010e-39ab-006e-788707d71552` |

### Gap: the warehouse state before step a was not recorded

rvq found this gap when accepting step a. Statement 2 checked the warehouse before any priced statement. The check passed: the warehouse was X-Small, with the planned auto-suspend, auto-resume on, and nothing running or queued. In step a, though, the check accepts both SUSPENDED and STARTED, because the session's own role check may already have resumed the warehouse. The report keeps only the verdict, not the row. So it does not show whether the warehouse was SUSPENDED or STARTED before step a.

Step b checks the state again. Its precheck accepts SUSPENDED only. If the warehouse is not suspended, step b ends with a fail verdict before any CREATE.

After the live steps, a follow-up will record the precheck row in each step report: state, size, auto_suspend, running and queued. That change waits until every live step is done.
