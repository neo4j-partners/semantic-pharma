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

Step a also chose an outside table for step c's deny check. That check is dropped under the 2026-12-19 ruling that the agent's tool is the only scope boundary.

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

rvq found this gap when accepting step a. Statement 2 checked the warehouse before any priced statement. The check passed: the warehouse was X-Small, with the planned auto-suspend, auto-resume on, and nothing running or queued. In step a, though, the check accepts both SUSPENDED and STARTED: `allow_started` is there for the case where the session resumed the warehouse. The report keeps only the verdict, not the row. So it does not show whether the warehouse was SUSPENDED or STARTED before step a.

Step b checks the state again. Its precheck accepts SUSPENDED only. If the warehouse is not suspended, step b ends with a fail verdict before any CREATE.

After the live steps, a follow-up will record the precheck row in each step report: state, size, auto_suspend, running and queued. That change waits until every live step is done.

## Step b: the reader role and user

**Verdict:** Step b took two attempts. Attempt 1 stopped with exit 3 and created nothing. Attempt 2 created the role, the user and the ten grants, then failed its final check with exit 1. The cause was in the check, not in what was created. Ryan's $0 closing reads confirmed every object, and rvq accepted that closure under ruling (A): the objects stay, and step b is not rerun. Neither attempt reserved or settled anything on the ledger.

| Field | Attempt 1 | Attempt 2 |
| --- | --- | --- |
| Run | 2026-12-19, log line 06:20:45Z | 2026-12-19, log line 06:30:42Z |
| Command | `scripts/live/stage_b_snowflake.py --step b --connection pharma_stage_b` | The same, after the attempt 1 fix |
| Sessions | Observer as Ryan's own user with role `PHARMA_DEPLOYER` | Observer with `PHARMA_DEPLOYER`, granter with `SECURITYADMIN`, identity with `USERADMIN`, all as Ryan's own user |
| Statements | 5, all ok | 36, all ok |
| Verdict | stop, exit 3 | fail, exit 1 |
| Ledger | Reserved 0, nothing settled | Reserved 0, nothing settled |
| Files | `runs-local/demo-round/snow/stage-b-snowflake-b.log` and `step-b.json` | The same log and `step-b-2.json` |

Step b runs only metadata statements, so it has no priced window and no bound.

### Attempt 1: stop before any CREATE

The grant role precheck reads `SHOW GRANTS TO USER` for Ryan's own user. Five of its rows are grants on that user's own `USER$` objects, and Snowflake returns their `role` column as NULL. `UserGrantRow.role` was typed `str`, so both grant roles failed the precheck on the row shape. Step b stopped with "no grant role passed the precheck" before its first CREATE.

The fix is eace721c. `role` is now `str | None`. Each row is sorted into one of three classes: a role grant, a grant on the user's own `USER$` objects, or a row of no known shape. A row of no known shape stops the step. A row shape error now names only the model, the field and the error type, never the value.

### Attempt 2: everything created, the final check misread

Statements 1 to 16 were the observer and granter prechecks. Statements 17 to 19 confirmed, as `USERADMIN`, that neither the role nor the user existed yet. Statements 20 to 22 created the role `PHARMA_Q1_MARKET_ACCESS` and the service user `PHARMA_Q1_SVC` with its public key, and granted the role to the user. Statements 23 to 32 sent the ten object grants as `SECURITYADMIN`. Every one returned ok with no errno. Statement 36 read the warehouse again after the final check.

The final check then read the reader. Statement 33, `SHOW GRANTS TO USER`, and statement 34, `SHOW GRANTS OF ROLE`, both passed. Statement 35 read `SHOW GRANTS TO ROLE PHARMA_Q1_MARKET_ACCESS` in the identity session, as `USERADMIN`. It returned 0 rows, so the check reported all ten grants missing and step b ended with a fail verdict. `step-b-2.json` keeps that verdict as recorded.

The cause is Snowflake's visibility rule. `SHOW GRANTS` lists only objects that the current role holds a privilege on, or every object for a role with MANAGE GRANTS. `USERADMIN` holds neither on the warehouse, the database, the schemas or the tables, so it saw none of the ten grants.

### Closure: Ryan's $0 reads

Ryan ran these reads himself. None used a warehouse, so they cost $0. rvq checked each one. Only the checked field values are recorded here.

| Read | What it showed |
| --- | --- |
| (a) `SHOW GRANTS TO ROLE PHARMA_Q1_MARKET_ACCESS` as `SECURITYADMIN` | Exactly the ten planned grants. Each has grant_option false, and none is OWNERSHIP. Each grantor is the object's owner: `ACCOUNTADMIN` for the warehouse, the database and the four schemas, and `PHARMA_DEPLOYER` for the four tables. |
| `SHOW GRANTS OF ROLE PHARMA_Q1_MARKET_ACCESS` | One holder, the user `PHARMA_Q1_SVC`, granted by `USERADMIN`. |
| (b) `SHOW GRANTS ON ROLE PHARMA_Q1_MARKET_ACCESS` | One OWNERSHIP row, to `USERADMIN`. |
| (c) `SHOW USERS LIKE 'PHARMA_Q1_SVC'` | type SERVICE, disabled false, has_password false, has_rsa_public_key true, default_role `PHARMA_Q1_MARKET_ACCESS`, default_secondary_roles `[]`. |
| (d) `DESC USER PHARMA_Q1_SVC` | RSA_PUBLIC_KEY_FP is `SHA256:zScqtQbBOkmkylbl6SDnYsfbCJoHPpiZuDZTzv8h0Ik=`, which matches the local key. KEY_2 and KEY_2_FP are null. |

Every created_on in these reads falls inside 06:30:37Z to 06:30:40Z, the window of attempt 2.

**The gate:** The gate read ran in one snow CLI session. CURRENT_ROLE was `USERADMIN`, CURRENT_SECONDARY_ROLES was `{"roles":"","value":""}`, and `SHOW GRANTS TO ROLE PHARMA_Q1_MARKET_ACCESS` returned 0 rows. Read (a), the same statement as `SECURITYADMIN`, returned all ten. This confirms the visibility cause and rules out a delay before the grants showed.

An earlier worksheet read does not count toward the closure. It ran as `SECURITYADMIN` with secondary roles ALL, so it could not show what `USERADMIN` alone sees.

### The code fix

92599fcb reads the reader role's grants as a grant role. The final check reads them as the grant role that sent the last grant. If the first grant role is refused partway, the second grant role reads what is already granted, so present grants are not sent again. The `SHOW GRANTS TO USER`, `OF ROLE` and `ON ROLE` reads stay on the identity session. The test fake now returns 0 rows to the identity session for this read, which reproduces the live failure. a2d86a10 moves a test docstring back under its attribute.

## Step h and the deny checks are dropped

On 2026-12-19 Ryan ruled that the agent's tool is the only scope boundary. Step h, the grant audit, and the deny checks in step c no longer run. The step h records are in [archive/exception-rows-q10c.md](../archive/exception-rows-q10c.md). Snowflake is paused after the code cleanup, so no further Stage B step is planned.
