# First milestone · Four tables, one question, two live warehouses

> [!WARNING]
> **Stay on track. Support empty targets. Load or verify the same four complete tables in Azure Databricks and Snowflake, then run the new LangGraph agent live on both. Compare the results in MLflow.**
>
> Reduce scope by selecting tables. Keep every row, including competing products and all payer channels. A local DuckDB check, scripted responses, historical answers or a single live platform cannot complete the comparison.

## The first test

Ask [public Q1](../../eval/questions/questions.yaml#L16-L23) as MARKET_ACCESS using warehouse tools only (W).

> What is Lacrivia's market share by payer channel over the last 13 weeks, and how is it trending?

| Logical table | Rows | Purpose |
| --- | ---: | --- |
| `raw_3p.rxt_wkly` | 259,059 | Weekly prescriptions across products and channels |
| `biz.mkt_def_driver` | 12 | Which products count toward the market on each date |
| `core.product` | 12 | Which products belong to Lacrivia |
| `ref.chnl` | 6 | Payer channel labels |
| **Total** | **259,089** | **615,117 bytes of local Parquet files** |

The seed 42 snapshot is dated 2026-09-30. The last complete week ends 2026-09-25. The four files matched the committed [source](../../contracts/tables.json) and [Snowflake](../../eval/config/tables.snowflake.json) row counts and content hashes locally. Running the [reference calculation](../../src/pharma_data/golden/questions.py#L98-L141) in DuckDB with only these tables reproduced the [Q1 answer](../../eval/golden/golden_answers.json) exactly. **Both targets still need verification and live runs.** Reuse a permitted existing load only if its content, access isolation and reference results match.

## Work in order

**Reader access approved.** Prefer verified existing tables on each platform. Ryan approved a dedicated Azure service principal and a restricted Snowflake role for the run user, with read access to only the four tables and necessary parent access. Keep existing readers and grants unchanged. Follow [answer 45](FUP-QUESTIONS.md#reader-identity) for the exact scope and cleanup. Paid work still requires the checks below.

| Step | Assignment | Finish when |
| --- | --- | --- |
| 1 | [SLICE.1 · Prepare the data](SLICE-four-tables.md) | Done. bldz froze the four-file input list and verified the local answer. Integrated in 63bd8d0a. |
| 2 | [SLICE.2–3 · Prepare both warehouses](SLICE-four-tables.md) and [DEMO.1–3 · Build the live path](DEMO-internal-comparison.md) | DEMO.1–3 done offline and integrated through 57059cce. Ryan asked arq on 2026-12-18 to fan out the rest. arq releases each paid stage after rvq reviews the previous one. Stage A, read-only checks: both accepted by rvq ($0, nothing shared changed, tables reused on both platforms). Ryan answered Q9-Q13 on 2026-12-19: round budget $25 Databricks with Gateway and $10 Snowflake, prior spend not needed; Q10 (a)+(c), Q12 (a), Q13 (a1). Integrated offline work: item 7 (Snowflake 390112 stop for the demo reader), name binding, the endpoint rewrite, the reader scope in the run record, and the UC grant read and warehouse checks (through 652d0bc3), each accepted by rvq. Also integrated through 7d52eba0: the warehouse table hash, the round ledger reads committed_micros and open_services, and the real reader checks wired into --live. Round ledger: one shared ledger at runs-local/demo-round/ledger.sqlite, made by arq on 2026-12-19, $0 charged. Snowflake Stage B script accepted by rvq and integrated through 4788d00e. Now: the Snowflake leg goes first. Step a is released alone ($1.08 bound, one attempt). The slice folder is frozen offline to runs-local/demo-round/q1-slice first. Steps b and c each wait for their own release. Nothing live yet. The Azure Stage B script is accepted by rvq and integrated through 1904c949; it runs after the Snowflake leg settles. Ryan routed live jobs to runner agents: dbx runs Databricks and snow runs Snowflake, each writing its log to runs-local/demo-round/. The two legs run one at a time; the second starts only after rvq reads the first leg's log. Step a is held on Q14: Ryan adds a neutral Snowflake sign-in entry and confirms its direct roles. Ryan asked arq to script the sign-in entry; the alias was made, but the $0 roles check timed out on a browser sign-in (Q14 update). Q14 answer (a): Ryan runs each Snowflake sign-in step himself. After the Q15 grants, his $0 roles check passed with all three roles held directly. The SHOW GRANTS TO ROLE PHARMA_DEPLOYER read showed USAGE but not OPERATE on PHARMA_BENCH_WH, which step a needs to suspend the warehouse. Ryan granted OPERATE; rvq checked all 9 warehouse grant rows (only OPERATE was new). Step a ran live on 2026-12-19 06:11Z: exit 0, settled at the $1.08 bound, accepted by rvq. Gap noted: the warehouse state before step a was not captured; step b's precheck requires SUSPENDED strictly. Step b ($0): attempt 1 stopped with exit 3 before creating anything, because SHOW GRANTS TO USER rows with role NULL were not handled (fixed in eace721c). Attempt 2 (2026-12-19 06:30Z) created role PHARMA_Q1_MARKET_ACCESS, service user PHARMA_Q1_SVC with Ryan's key pair, and the 10 grants. It then failed with exit 1, because USERADMIN cannot see the role's grants in SHOW GRANTS TO ROLE. step-b-2.json keeps that fail verdict. rvq accepted the closure under ruling (A): the objects are kept and step b is not rerun. Ryan's $0 reads confirmed the 10 grants, role ownership by USERADMIN, the service user's fields, the key fingerprint, and the gate (USERADMIN with no secondary roles sees 0 rows). The code fix reads the grants as the grant role: 92599fcb, plus a2d86a10, both accepted by rvq. The ledger is unchanged at $1.08 of $10. buq writes the step b report entry. Step h ($0) ran on 2026-12-19 06:44Z as PHARMA_Q1_SVC with its key: exit 3, 559 hierarchy rows recorded in runs-local/demo-round/snow/hierarchy-q10c.json, ledger unchanged. rvq accepted it as a valid recording, but it stopped before the designed stop on the 16 PUBLIC role rows. In order, three things block it: 113 rows held by the sample-data SHARE holders, 1 INSTANCE_ROLE row, and a quoted-identifier bug (SNOWFLAKE."CORTEX-MODEL-ROLE-ALL"). rvq's rulings: a SHARE holder passes only when an extra $0 reader read links it to an imported database, and those rows go to Ryan as their own exception class, approved row for row. For the INSTANCE_ROLE row, either the accepted role types get a wider definition with a cited Snowflake doc source, or the row stops by name for Ryan, fail-closed. It never passes silently. Identifiers are compared in Snowflake's quoted form. buq fixes this offline against the recorded fixture. Step h is then re-released once ($0), writing to step-h-2.json and hierarchy-q10c-2.json. SLICE.4 on Snowflake waits for the same fix. Ryan ruled on 2026-12-19 that agents, not the operator, run Snowflake steps. This supersedes Q14 (a). Ryan approved a service user PHARMA_OPS_SVC with a key pair that holds only PHARMA_DEPLOYER, set up once through his browser sign-in. buq builds the setup, key script, verify SQL and connection entry, and rvq reviews them before anything runs. Step c then runs through snow with PHARMA_OPS_SVC/PHARMA_DEPLOYER as observer. rvq confirmed that step c pins the role, not the user. Known limit: a rerun of step b would need the operator user to hold USERADMIN and SECURITYADMIN. The PHARMA_OPS_SVC setup (2558c038, d43b5e6f) is accepted by rvq and waits for Ryan's one-time runbook run; step c is released only when the verify shows 14 PASS, snow runs it with --connection pharma_ops, and rvq confirms the report identities. The SLICE.4 Snowflake reader check in candidate.py, with eval/config/principals-demo.yaml, is integrated as e3f2d2e5..24e5800d; rvq found it identical to the reviewed commits, and 324 related tests pass. Q10 (c) range 1 is integrated as 6a0f806f and step h as 0ee67e1f, both accepted by rvq. Browser timeout for the operator session integrated as 12513f31; it does not bound a SAML sign-in, so Ryan stays at the browser only for the one-time PHARMA_OPS_SVC setup. For runs by snow, an exit 124 is still settled by arq at the full bound after rvq reads the log. The CREDENTIAL read (F1 (a)) is accepted by rvq and integrated as d21f5321. The accepted rows (Q10 (a) 246, Q12 (a) 11, Q13 (a1) 25 endpoints) are accepted and integrated as 9b466d2c. Snowflake SLICE.4 stops on the 16 role rows until Q10 (c) is built and Ryan approves the expanded rows. Offline next: buq fills the exception lists, then the Snowflake grant read with the Q10 (c) role-expansion check. Tasks left, with sizes, owners and status, are in [Remaining work](#remaining-work). |
| 3 | [SLICE.4 · Validate parity](SLICE-four-tables.md) | Both warehouses match the expected counts and reproduce the Q1 reference results before inference. |
| 4 | [DEMO.4–5 · Run and compare](DEMO-internal-comparison.md) | Run Azure first, then Snowflake. Report both live answers, facts matched out of eight, latency, tokens, observed SQL calls and approximate cost. |

[Active assignment CSV](assignments.csv) · [Operating decisions 36–44](FUP-QUESTIONS.md#follow-up-questions-round-4) · [Reader access and target choice, answer 45](FUP-QUESTIONS.md#reader-identity) · [Spending limits](../12-pilot-decision.md)

Initial estimate is **12 h 30 min of effort** across setup and validation (3 h 45 min) and the live workflow (8 h 45 min). These estimates exclude waiting for access or cost information. Use Sol for routine work and reserve Astra for the most complex coding and architecture. Record progress in the two active task files.

## Remaining work

Status on 2026-12-19. SLICE.1 and DEMO.1–3 are done offline. On Snowflake, Stage B step a is done. Step b is closed by the closure check that rvq accepted. Its run report stays fail, exit 1. Step h is recorded. Nothing has run live on Azure Databricks yet. About **15 to 20 agent hours** remain, over about 2 elapsed days. Ryan's own time is about 30 to 45 minutes. Spend so far is $1.08 of the $10 Snowflake round budget and $0 of the $25 Databricks round budget.

Sizes: XS is under 30 minutes, S is 30 minutes to 2 hours, and M is 2 to 4 hours. Times are agent effort and exclude waiting. arq releases each live task only after rvq accepts the one before it. Each runner writes its log to `runs-local/demo-round/`.

| # | Task | Platform | Owner | Size | Time | Live cost | Status | Starts after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| R1 | Push and green CI | Both | arq, Ryan approves the push | XS | 15 min plus a 10 min CI run | $0 | rvq accepted 3e849d5b. Six local commits are unpushed. | Ryan's push approval |
| R2 | PHARMA_OPS_SVC runbook | Snowflake | Ryan | XS | 10 min | $0 | Ready. Accepted by rvq. | Nothing |
| R3 | Fix round for the verify | Snowflake | buq, rvq | S | 30–60 min | $0 | Only if R2 fails | R2 |
| R4 | Stage B step c | Snowflake | snow, rvq | XS | 15–30 min | Bound $0.81 | Gate set | R2 with 14 PASS |
| R5 | Step h fixes | Snowflake | buq, rvq | M | 3–4 h | $0 | In progress | Nothing |
| R6 | Step h rerun | Snowflake | snow, rvq | XS | 15 min | $0 | Waiting | R5 |
| R7 | exception-rows-q10c.md | Snowflake | buq, Ryan approves | S | 1 h, plus 15–30 min of Ryan's time | $0 | Waiting | R6 |
| R8 | Stage B steps a–c | Azure Databricks | dbx, rvq | S | 1–2 h | Bound set at release | Script accepted, integrated through 1904c949 | R4 settled with no open charge, and rvq's separate "leg log read" message |
| R9 | SLICE.4 parity | Snowflake | snow, rvq | S–M | 1–2 h | Under $0.50 | Reader check integrated | R4 and R7 |
| R10 | SLICE.4 parity | Azure Databricks | dbx, rvq | S–M | 1–2 h | Bound set at release | Waiting | R8 |
| R11 | DEMO.4 live run | Azure Databricks | dbx, rvq | M | 2–3 h | Gateway and warehouse, bound set at release | Waiting | R9 and R10 |
| R12 | DEMO.4 live run | Snowflake | snow, rvq | M | 2–3 h | About $0.14 plus Gateway | Waiting | R11 settled, and rvq's separate "leg log read" message |
| R13 | DEMO.5 compare and report | Both | rvq checks, arq reports | M | 2–3 h | $0 | Waiting | R11 and R12, with both answers saved |
| R14 | Cleanup after the live runs | Both | buq, arq | S | 1–2 h | $0 | Listed | R13 |

**Critical path:** R5, R6, R7, R9, R11, R12, R13. R2 and R4 run alongside R5. R8 and R10 run while R5 to R7 are in progress. No live step on one platform starts while a live step on the other is open. R6 runs between Azure steps and is released like any other step. R9 and R10 never run at the same time.

**Totals:** Snowflake work is about 10 to 14 agent hours, including DEMO.5. Azure Databricks work is about 4 to 7 agent hours.

### R1 · Push and green CI

- [x] rvq accepted 3e849d5b. It moves the runtime-layer pin for `eval/config/principals-demo.yaml`.
- [ ] Ryan approves the push of bb77783a through 42f3b9f9, six commits.
- [ ] arq pushes and starts `ci.yml` on `replacement/langgraph-mlflow`.
- [ ] arq watches the run and polls at most once every 60 seconds. Every step must pass, including Import contracts and the tests.
- [ ] On a failure, arq names the step and the commit. arq fixes it offline and sends the fix to rvq before the next push.

### R2 · PHARMA_OPS_SVC runbook

Ryan follows [pharma-ops-setup.md](pharma-ops-setup.md). This is the last browser sign-in. After it, agents run every Snowflake step with the key pair.

- [ ] Step 1: make the key pair with `scripts/live/make_ops_key.sh`. It prints the fingerprint.
- [ ] Step 2: run `infra/snowflake/ops_setup.sql` through the `pharma_stage_b` connection. This is the one browser sign-in.
- [ ] Step 3: add the `pharma_ops` connection. Only Ryan runs this step, because it names the account.
- [ ] Step 4: run `infra/snowflake/ops_verify.sql` through `pharma_ops`. All 14 rows must read PASS.
- [ ] Ryan pastes only the 14 check rows. The key body, the raw DESC USER dump and the account identifier stay out of messages and commits.
- [ ] rvq checks the 14 rows.

### R3 · Fix round for the verify

This task runs only if step 4 of R2 fails. Each failure costs $0.

- [ ] If the verify needs a warehouse, buq moves the checks to the JSON route offline. The verify never runs USE WAREHOUSE.
- [ ] If the DESC USER column is named `property_value` and not `value`, buq changes the read and its fixture.
- [ ] rvq reviews the fix and arq integrates it.
- [ ] Ryan reruns step 4 only.

### R4 · Stage B step c on Snowflake

- [ ] arq releases step c to snow when the gate holds: the verify shows 14 PASS, and snow runs with `--connection pharma_ops`.
- [ ] snow runs step c once. It reserves its $0.81 bound before any statement. It signs in as the reader, checks that a table outside the slice is refused, counts the four tables and checks that a role switch is refused. Every statement is logged with its identity. The warehouse is suspended after the run.
- [ ] rvq reads the log and the report. The report must name operator PHARMA_OPS_SVC with role PHARMA_DEPLOYER and reader PHARMA_Q1_SVC with role PHARMA_Q1_MARKET_ACCESS.
- [ ] arq settles at the actual charge, at most $0.81. On a fault or exit 124 the charge stays open. rvq reads the log, and arq settles at the full $0.81.
- [ ] The Azure leg R8 starts only when R4 is settled with no open charge and rvq sends a separate "leg log read" message.

### R5 · Step h fixes

buq fixes three stops offline against the recorded fixture `runs-local/demo-round/snow/hierarchy-q10c.json`. Each stop came before the designed stop on the 16 PUBLIC role rows.

- [ ] SHARE holders, 113 rows: a holder passes only when one extra $0 read as the reader links it to an imported database. Otherwise the row stops. Linked rows form their own exception class, which Ryan approves row by row.
- [ ] INSTANCE_ROLE, 1 row: either widen the accepted role types and cite the Snowflake doc that supports it, or stop on the row by name. It never passes silently.
- [ ] Identifiers: compare names in Snowflake's quoted form. Add a unit test for the exact pair `SNOWFLAKE."CORTEX-MODEL-ROLE-ALL"`.
- [ ] changed_checks passes.
- [ ] rvq reviews and arq integrates.

### R6 · Step h rerun

- [ ] arq releases step h once, at $0. snow runs it as PHARMA_Q1_SVC with its key.
- [ ] The run writes new files, `step-h-2.json` and `hierarchy-q10c-2.json`. Earlier step files stay unchanged, including `step-b-2.json`.
- [ ] rvq reads the log. The run must reach the designed stop on the 16 PUBLIC role rows or pass with every exception row listed.

### R7 · exception-rows-q10c.md

- [ ] buq writes the rows from `hierarchy-q10c-2.json`. They cover the 16 PUBLIC role rows expanded under Q10 (c), the linked SHARE rows and the INSTANCE_ROLE row if it stopped.
- [ ] rvq checks that each row matches the recording.
- [ ] Ryan approves the rows one by one.
- [ ] arq integrates the approved list, so the SLICE.4 reader check accepts exactly those rows.

### R8 · Stage B on Azure Databricks

Azure needs no new sign-in process. Every Databricks profile, including `azure-rk-knight`, uses OAuth through the Databricks CLI and refreshes without a browser. dbx runs each step with `scripts/live/stage_b_azure.py`.

- [ ] arq releases step a, `reuse`, with its bound on the round ledger. It compares columns, counts and content hashes of the four tables with the frozen slice.
- [ ] arq releases step b, `reader`, at $0. It creates the reader service principal, writes its secret outside any git work tree, adds the exact grants and the one warehouse CAN_USE row, and reads them back.
- [ ] arq releases step c, `access`, with its bound. It signs in as the reader, counts the four tables and probes two tables the reader must not read.
- [ ] rvq reads each log before the next step. The Q12 and Q13 rows in [exception-rows-azure.md](exception-rows-azure.md) are the only accepted extra rows.
- [ ] arq settles each step on the ledger.
- [ ] The first Azure reserve is timestamped after the last Snowflake settle.

### R9 and R10 · SLICE.4 parity on each warehouse

The same checklist runs on Snowflake through snow and on Azure Databricks through dbx. See [SLICE.4](SLICE-four-tables.md#slice4-validate-both-warehouses).

- [ ] As the read-only Q1 reader, check the four logical schemas, the key types and the row counts: 259,059, 12, 12 and 6.
- [ ] Run the reference calculation in the warehouse dialect for the window ending 2026-09-25.
- [ ] Compare all six channels, the market totals, the 13-week shares, the first and last four-week shares and the trend directions with DuckDB at the reference rounding.
- [ ] Keep the validation SQL, the expected answers and the results out of the agent context.
- [ ] Record counts, mapped names and the snapshot identifier privately.
- [ ] Price this as setup work, apart from the answering cost.
- [ ] Stop on any mismatch and fix the data or the mapping before any agent call.
- [ ] Record owned objects, cleanup steps and any continuing cost. Stop idle demo compute.

### R11 and R12 · DEMO.4 live runs

Azure runs first, then Snowflake. See [DEMO.4](DEMO-internal-comparison.md#demo4-check-limits-and-run-both-platforms).

- [ ] Before any agent call, confirm that both warehouses passed SLICE.4 on the same snapshot.
- [ ] Use one clean revision and the same committed lock for both runs.
- [ ] Check the ledger: prior spend, headroom and the maximum new charge. Keep retries and redirects off. Test the stop conditions first.
- [ ] Ask public Q1 as MARKET_ACCESS with warehouse tools only, through Databricks AI Gateway.
- [ ] Use one worker and one attempt. Allow at most one task SQL submission, two answering requests and zero extraction requests.
- [ ] Record the local MLflow trace, the answer, elapsed time, tokens, SQL calls and cost.
- [ ] If a leg is blocked, record the failed check, its owner and the next action. Keep any completed attempt and avoid a second charge.

### R13 · DEMO.5 compare and report

- [ ] rvq checks each saved answer against the [eight public facts](../../eval/b1_schemas/Q1.yaml), following answer 32. rvq opens Q1.yaml only after both answers are saved.
- [ ] arq fills the results table in [DEMO.5](DEMO-internal-comparison.md#demo5-compare-the-live-results) with the same timing and cost coverage for both rows. Unknown values stay marked unknown.
- [ ] The report is labelled "W with schema supplied". It gives one observation and one limitation. It states that one question on four tables names no general winner.
- [ ] Setup cost and validation time stay apart from answering cost and latency.
- [ ] Apply the cleanup plan on success or failure.

### R14 · Cleanup after the live runs

- [ ] Remove the dead `cause` branch in `stage_b_snowflake.py`.
- [ ] Record the precheck row in the step reports.
- [ ] Fix the "1 role grants" wording.
- [ ] Optional: revoke OPERATE on PHARMA_BENCH_WH and delete the old Snowflake config backup.
- [ ] Retire PHARMA_DEPLOYER_SVC, which was never tested.

### Other platforms

- **Azure Databricks:** Azure needs no new sign-in process. An operator service principal for fully unattended runs would be size S, 1 to 2 hours. It is not planned. The existing Databricks role OAuth secrets, recreated on 2026-11-25, expire on 2027-02-23 and should be renewed by 2027-02-09. The Stage B reader service principal gets its own secret in R8 step b. That secret lasts 14 days from creation.
- **Fabric:** Fabric is out of scope for this milestone. A later service principal setup would be size M, 3 to 5 hours, plus its own reader access setup.

## Keep the comparison simple

- Supply the four-table schema up front. Allow one read-only SQL tool call, no discovery or samples, then one final answer. Keep the two-request ceiling. Label the result “W with schema supplied”.
- Use the same tested code, lock, answering model revision, settings, timing boundaries and data on both platforms. Use Databricks AI Gateway for both. Keep the agent's answer free-form and the answer key private. Use the existing [offline command](../14-setup-and-run.md) for smoke tests only. The [candidate](../../src/pharma_eval/candidate.py) still needs a live mode.
- Use local open-source MLflow for both live traces. Skip automated extraction for this comparison. One operator compares the answers manually against [eight public facts](../../eval/b1_schemas/Q1.yaml). No independent auditor, query-history export, statistical study or formal release review is required. This tests SQL generation and interpretation on a supplied schema. It does not measure table discovery.
- **Expand only after the matched comparison.** Add the next business question and only its required tables. Defer the full 43-table load, Neo4j, Fabric, Genie, semantic layers, broad campaigns and the [cutover backlog](CUTOVER.md).

## Before any paid work

opopo releases in-scope steps once access, prior spend and maximum costs are verified and reserved. Paid setup and execution stay on hold until then. Continue offline work now. Use separate setup and read-only agent identities. Keep applicable masking, filters and role checks. Budget for creation, staging, storage, loading, validation, inference, failures and shutdown. The cumulative limits remain **$50 Databricks including Gateway for both runs** and **$50 Snowflake**. Skip unpriced work. If a step is blocked, name the blocker, owner and next action. Continue independent work and leave the comparison incomplete.
