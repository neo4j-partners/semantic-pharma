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

**Reader access approved.** Prefer verified existing tables on each platform. Ryan approved a dedicated Azure service principal and a restricted Snowflake role for the run user, with read access to only the four tables and necessary parent access. Keep existing readers and grants unchanged. Follow [answer 45](questions/FUP-QUESTIONS.md#reader-identity) for the exact scope and cleanup. Paid work still requires the checks below.

| Step | Assignment | Finish when |
| --- | --- | --- |
| 1 | [SLICE.1 · Prepare the data](both-todo/SLICE-four-tables.md) | Done. bldz froze the four-file input list and verified the local answer. Integrated in 63bd8d0a. |
| 2 | [SLICE.2–3 · Prepare both warehouses](both-todo/SLICE-four-tables.md) and [DEMO.1–3 · Build the live path](both-todo/DEMO-internal-comparison.md) | DEMO.1–3 are done offline. SLICE.2–3 are in progress. Status, owners and gates for every task left are in [Remaining work](#remaining-work). The log up to 2026-12-19 is in [tracker-history.md](tracker-history.md). |
| 3 | [SLICE.4 · Validate parity](both-todo/SLICE-four-tables.md) | Both warehouses match the expected counts and reproduce the Q1 reference results before inference. |
| 4 | [DEMO.4–5 · Run and compare](both-todo/DEMO-internal-comparison.md) | Run Azure first, then Snowflake. Report both live answers, facts matched out of eight, latency, tokens, observed SQL calls and approximate cost. |

[Active assignment CSV](both-todo/assignments.csv) · [Operating decisions 36–44](questions/FUP-QUESTIONS.md#follow-up-questions-round-4) · [Reader access and target choice, answer 45](questions/FUP-QUESTIONS.md#reader-identity) · [Spending limits](../12-pilot-decision.md)

Initial estimate is **12 h 30 min of effort** across setup and validation (3 h 45 min) and the live workflow (8 h 45 min). These estimates exclude waiting for access or cost information. Use Sol for routine work and reserve Astra for the most complex coding and architecture. Record progress in the two active task files.

## Folders

Files are sorted by platform and by whether their work is still open. When a task finishes, its file moves from the `-todo` folder to the matching `-finish` folder.

| Folder | What it holds |
| --- | --- |
| `snow-todo/` | Open Snowflake work: the operator account setup, the extra access list for Ryan, the permission audit design and the Snowflake setup report |
| `snow-finish/` | Finished Snowflake work: the first extra access list, accepted in Stage A |
| `dbx-todo/` | Open Azure Databricks work: the extra access rows for the Azure reader |
| `dbx-finish/` | Finished Azure Databricks work. Nothing is finished there yet. |
| `both-todo/` | Work that spans both platforms: the data slice, the live comparison, the setup preview and the assignment list |
| `questions/` | Questions for Ryan and Ryan's answers |
| `later/` | The deferred cutover backlog, which is out of scope for this milestone |

## Remaining work

Status on 2026-12-19. **Snowflake work is paused until Ryan sets priorities.** Ryan approved all 303 extra access rows ([Q16](questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them)): the agent's tool is the boundary, and the reader's grant check becomes a record, not a stop. All offline build work is done. On Snowflake, the read-only question user exists and its permission audit has run. Nothing has run live on Azure Databricks yet. No agent has answered the question live on either platform yet. Spend so far is $1.08 of the $10 Snowflake round budget and $0 of the $25 Databricks round budget.

**How to read the tables:**

- **Critical:** "Yes" means the final comparison cannot finish until this task is done. "No" means the task can slip without delaying the result.
- **Sizes:** XS is under 30 minutes, S is 30 minutes to 2 hours, and M is 2 to 4 hours.
- **Times:** Times are agent effort and exclude waiting.
- **Run order:** Live tasks run one at a time. arq releases each live task only after rvq accepts the one before it. Ryan approves each live task.
- **Switching platforms:** A live task on the other platform starts only when the last one is settled on the ledger with no open charge, and rvq has sent a separate "leg log read" message.
- **Logs:** Each runner writes its log to `runs-local/demo-round/`.

### Snowflake

| # | Task | Critical | Owner | Size | Time | Live cost | Status | Starts after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DEMO.3 | Connect the agent to Snowflake, offline | Done | buq, rvq | M | 2 h | $0 | Done | Nothing |
| SB.ab | Check that the four Snowflake tables match the reference data, and create the read-only question user (Stage B steps a and b) | Done | buq, snow, rvq | M | 1 h 15 min | $1.08 | Done. Step b passed its closure check. Its run report stays marked fail. | Nothing |
| R5 | Fix the permission audit so it stops only on real extra access (step h fixes) | Done | buq, rvq | M | 3–4 h | $0 | Done as 3ce989d8 | Nothing |
| R6 | Rerun the permission audit that lists everything the read-only user can reach (step h) | Done | snow, rvq | XS | 15 min | $0 | Done. It correctly stopped on 303 extra rows. | R5 |
| R2 | Ryan creates the operator account that agents sign in with. This is a one-time setup and the last browser sign-in. | Yes | Ryan | XS | 10 min of Ryan's time | $0 | Paused | Nothing |
| R3 | Fix the setup check, only if Ryan's check in R2 fails | No | buq, rvq | S | 30–60 min | $0 | Paused. Only if needed. | R2 |
| R7 | Ryan approves or refuses the 303 extra things the read-only user can reach. Agents turn the decision into code and rerun the permission audit until it passes. | Yes | buq writes, Ryan approves | S | 1 h 15 min, plus 15–30 min of Ryan's time | $0 | Paused. Ryan approved all 303 rows. Next: make the grant check a record, not a stop. | R6 |
| R4 | Sign in as the read-only user and prove it can read the four tables and nothing else (Stage B step c) | Yes | snow, rvq | XS | 15–30 min | At most $0.81 | Paused | R2 with all 14 checks PASS |
| R9 | Check that the Snowflake data gives the same Q1 answer as the reference calculation (SLICE.4) | Yes | snow, rvq | S–M | 1–2 h | Under $0.50 | Paused | R4, and R7 with the audit rerun passing |
| R12 | Ask the agent the Q1 question live on Snowflake (DEMO.4) | Yes | snow, rvq | M | 2–3 h | About $0.14 plus model calls | Paused | R11 settled with no open charge, and rvq's separate "leg log read" message |

### Azure Databricks

| # | Task | Critical | Owner | Size | Time | Live cost | Status | Starts after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DEMO.2 | Connect the agent to Azure Databricks offline, and write the Azure setup script | Done | bldz, rvq | M | 2 h | $0 | Done. Script integrated through 1904c949. | Nothing |
| R8 | Check that the four Azure tables match the reference data, create the read-only question user, and prove it can read the four tables and nothing else (Stage B steps a to c) | Yes | dbx, rvq | S | 1–2 h | Limit set when Ryan releases it | Waiting | Snowflake R4 settled with no open charge, and rvq's separate "leg log read" message |
| R10 | Check that the Azure data gives the same Q1 answer as the reference calculation (SLICE.4) | Yes | dbx, rvq | S–M | 1–2 h | Limit set when Ryan releases it | Waiting | R8 |
| R11 | Ask the agent the Q1 question live on Azure Databricks. Azure runs first. (DEMO.4) | Yes | dbx, rvq | M | 2–3 h | Warehouse and model calls, limit set at release | Waiting | R9 and R10 |

### Both platforms

| # | Task | Critical | Owner | Size | Time | Live cost | Status | Starts after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SLICE.1 | Freeze the four data files and check the local Q1 answer | Done | bldz | XS | 30 min | $0 | Done as 63bd8d0a | Nothing |
| DEMO.1 | Build the shared live agent path, offline | Done | bldz, buq, rvq | M | 2 h | $0 | Done | Nothing |
| R1 | Push the reviewed work to GitHub and get the automatic tests green | Done | arq | XS | 25 min | $0 | Done. CI passed on 96a9f250. | Nothing |
| R13 | Score both live answers against the eight known facts and write the comparison report (DEMO.5) | Yes | rvq checks, arq reports | M | 2–3 h | $0 | Waiting | R11 and R12 |
| R14 | Tidy small code issues found along the way and remove temporary access | No | buq, arq | S | 1–2 h | $0 | Listed | R13 |

### Total work remaining

Hours are agent effort, using the middle of each range. Done rows count their planned time. R3 runs only if R2 fails, so it is left out.

| Platform | Done | Remaining | Remaining range | Complete |
| --- | ---: | ---: | --- | ---: |
| Snowflake | 7 h 0 min | 5 h 38 min | 4 h 30 min to 6 h 45 min | 55% |
| Azure Databricks | 2 h 0 min | 5 h 30 min | 4 h to 7 h | 27% |
| Both platforms | 2 h 55 min | 4 h 0 min | 3 h to 5 h | 42% |
| **Total** | **11 h 55 min** | **15 h 8 min** | **11 h 30 min to 18 h 45 min** | **44%** |

Ryan's own time left is about 30 to 45 minutes, for R2, R7 and the live releases. The longest chain of waits is R2, R4, R8, R10, R11, R12 and R13, about 2 elapsed days.

## Task details

Each task below gives the plain goal first, then the checklist the agents work from.

### R1 · Push the reviewed work and get the automatic tests green

- [x] rvq accepted 3e849d5b. It moves the runtime-layer pin for `eval/config/principals-demo.yaml`.
- [x] Ryan approved the push of bb77783a through 42f3b9f9, six commits. arq pushed them.
- [x] From 2026-12-19, CI runs on every push to this branch. arq no longer asks before pushing reviewed work.
- [x] arq watches the run and polls at most once every 60 seconds. Every step must pass, including Import contracts and the tests.
- [x] On a failure, arq names the step and the commit. arq fixes it offline and sends the fix to rvq before the next push. The ff2d767a run failed one setup test. The fix 96a9f250 passed CI.

### R2 · Ryan creates the Snowflake operator account (PHARMA_OPS_SVC)

Ryan follows [pharma-ops-setup.md](snow-todo/pharma-ops-setup.md). This is the last browser sign-in. After it, agents run every Snowflake step with the key pair.

- [ ] Step 1: make the key pair with `scripts/live/make_ops_key.sh`. It prints the fingerprint.
- [ ] Step 2: run `infra/snowflake/ops_setup.sql` through the `pharma_stage_b` connection. This is the one browser sign-in.
- [ ] Step 3: add the `pharma_ops` connection. Only Ryan runs this step, because it names the account.
- [ ] Step 4: run `infra/snowflake/ops_verify.sql` through `pharma_ops`. All 14 rows must read PASS.
- [ ] Ryan pastes only the 14 check rows. The key body, the raw DESC USER dump and the account identifier stay out of messages and commits.
- [ ] rvq checks the 14 rows.

### R3 · Fix the setup check, only if it fails

This task runs only if step 4 of R2 fails. Each failure costs $0.

- [ ] If the verify needs a warehouse, buq moves the checks to the JSON route offline. The verify never runs USE WAREHOUSE.
- [ ] If the DESC USER column is named `property_value` and not `value`, buq changes the read and its fixture.
- [ ] rvq reviews the fix and arq integrates it.
- [ ] Ryan reruns step 4 only.

### R4 · Prove the Snowflake read-only user reads only the four tables (Stage B step c)

- [ ] arq releases step c to snow when the gate holds: the verify shows 14 PASS, and snow runs with `--connection pharma_ops`.
- [ ] snow runs step c once. It reserves its $0.81 bound before any statement. It signs in as the reader, checks that a table outside the slice is refused, counts the four tables and checks that a role switch is refused. Every statement is logged with its identity. The warehouse is suspended after the run.
- [ ] rvq reads the log and the report. The report must name operator PHARMA_OPS_SVC with role PHARMA_DEPLOYER and reader PHARMA_Q1_SVC with role PHARMA_Q1_MARKET_ACCESS.
- [ ] arq settles at the actual charge, at most $0.81. On a fault or exit 124 the charge stays open. rvq reads the log, and arq settles at the full $0.81.
- [ ] The Azure leg R8 starts only when R4 is settled with no open charge and rvq sends a separate "leg log read" message.

### R5 · Fix the permission audit (step h fixes)

buq fixes three stops offline against the recorded fixture `runs-local/demo-round/snow/hierarchy-q10c.json`. Each stop came before the designed stop on the 16 PUBLIC role rows.

- [ ] SHARE holders, 113 rows: a holder passes only when one extra $0 read as the reader links it to an imported database. Otherwise the row stops. Linked rows form their own exception class, which Ryan approves row by row.
- [ ] INSTANCE_ROLE, 1 row: either widen the accepted role types and cite the Snowflake doc that supports it, or stop on the row by name. It never passes silently.
- [ ] Identifiers: compare names in Snowflake's quoted form. Add a unit test for the exact pair `SNOWFLAKE."CORTEX-MODEL-ROLE-ALL"`.
- [x] changed_checks passes.
- [x] rvq reviews and arq integrates. Done as 3ce989d8: 359 tests pass and all 6 mutants are caught.
- [x] Replay of the recorded fixture: the share link passes. The check now stops on 303 rows: 113 share, 1 instance role, 16 PUBLIC role, 7 other-role memberships and 166 other-role grants, 133 of them on models.

### R6 · Rerun the permission audit (step h)

- [x] arq releases step h once, at $0. snow runs it as PHARMA_Q1_SVC with its key. Step h now runs 8 statements. The new one is SHOW DATABASES as the reader. It needs no warehouse and reserves nothing. A stop exits 3.
- [x] The run writes new files, `step-h-2.json` and `hierarchy-q10c-2.json`. Earlier step files stay unchanged, including `step-b-2.json`.
- [x] rvq reads the log. The run must reach the designed stop on the 16 PUBLIC role rows or pass with every exception row listed.
- [x] rvq checks the SHOW DATABASES column names, name, kind and origin, which no live run has read yet.
- Result on 2026-12-19 07:25Z: exit 3, $0, nothing reserved. The 559 rows match the first run. Both sample shares link to their imported databases. The stop names 303 rows reached through PUBLIC: 113 share rows, 1 instance-role row, 16 PUBLIC role rows, 7 other-role memberships and 166 other-role grants.

### R7 · Ryan approves the extra access list (exception-rows-q10c.md)

- [x] buq writes the rows from `hierarchy-q10c-2.json`. They cover the 16 PUBLIC role rows expanded under Q10 (c), the linked SHARE rows and the INSTANCE_ROLE row if it stopped.
- [x] rvq checks that each row matches the recording.
- [x] Ryan approved all 303 rows on 2026-12-19, the instance role included. The agent's tool is the boundary. See [Q16](questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them).
- [ ] Paused: change the reader grant check so extra rows are recorded in the run report and do not stop the step. Confirm the agent tool refuses each class: other tables through `TableScope`, and qualified, AI and non-built-in function calls.
- [ ] Once Ryan has released it, snow reruns the permission audit (step h) at $0 on the integrated code, and rvq accepts the result. The audit must pass. SLICE.4 on Snowflake (R9) stays held until it does.

### R8 · Set up and prove the Azure read-only user (Stage B steps a to c)

Azure needs no new sign-in process. Every Databricks profile, including `azure-rk-knight`, uses OAuth through the Databricks CLI and refreshes without a browser. dbx runs each step with `scripts/live/stage_b_azure.py`.

- [ ] arq releases step a, `reuse`, with its bound on the round ledger. It compares columns, counts and content hashes of the four tables with the frozen slice.
- [ ] arq releases step b, `reader`, at $0. It creates the reader service principal, writes its secret outside any git work tree, adds the exact grants and the one warehouse CAN_USE row, and reads them back.
- [ ] arq releases step c, `access`, with its bound. It signs in as the reader, counts the four tables and probes two tables the reader must not read.
- [ ] rvq reads each log before the next step. The Q12 and Q13 rows in [exception-rows-azure.md](dbx-todo/exception-rows-azure.md) are the only accepted extra rows.
- [ ] arq settles each step on the ledger.
- [ ] The first Azure reserve is timestamped after the last Snowflake settle.

### R9 and R10 · Check that each warehouse gives the reference Q1 answer (SLICE.4)

The same checklist runs on Snowflake through snow and on Azure Databricks through dbx. See [SLICE.4](both-todo/SLICE-four-tables.md#slice4-validate-both-warehouses).

- [ ] As the read-only Q1 reader, check the four logical schemas, the key types and the row counts: 259,059, 12, 12 and 6.
- [ ] Run the reference calculation in the warehouse dialect for the window ending 2026-09-25.
- [ ] Compare all six channels, the market totals, the 13-week shares, the first and last four-week shares and the trend directions with DuckDB at the reference rounding.
- [ ] Keep the validation SQL, the expected answers and the results out of the agent context.
- [ ] Record counts, mapped names and the snapshot identifier privately.
- [ ] Price this as setup work, apart from the answering cost.
- [ ] Stop on any mismatch and fix the data or the mapping before any agent call.
- [ ] Record owned objects, cleanup steps and any continuing cost. Stop idle demo compute.

### R11 and R12 · Ask the agent Q1 live on each warehouse (DEMO.4)

Azure runs first, then Snowflake. See [DEMO.4](both-todo/DEMO-internal-comparison.md#demo4-check-limits-and-run-both-platforms).

- [ ] Before any agent call, confirm that both warehouses passed SLICE.4 on the same snapshot.
- [ ] Use one clean revision and the same committed lock for both runs.
- [ ] Check the ledger: prior spend, headroom and the maximum new charge. Keep retries and redirects off. Test the stop conditions first.
- [ ] Ask public Q1 as MARKET_ACCESS with warehouse tools only, through Databricks AI Gateway.
- [ ] Use one worker and one attempt. Allow at most one task SQL submission, two answering requests and zero extraction requests.
- [ ] Record the local MLflow trace, the answer, elapsed time, tokens, SQL calls and cost.
- [ ] If a leg is blocked, record the failed check, its owner and the next action. Keep any completed attempt and avoid a second charge.

### R13 · Score both answers and write the report (DEMO.5)

- [ ] rvq checks each saved answer against the [eight public facts](../../eval/b1_schemas/Q1.yaml), following answer 32. rvq opens Q1.yaml only after both answers are saved.
- [ ] arq fills the results table in [DEMO.5](both-todo/DEMO-internal-comparison.md#demo5-compare-the-live-results) with the same timing and cost coverage for both rows. Unknown values stay marked unknown.
- [ ] The report is labelled "W with schema supplied". It gives one observation and one limitation. It states that one question on four tables names no general winner.
- [ ] Setup cost and validation time stay apart from answering cost and latency.
- [ ] Apply the cleanup plan on success or failure.

### R14 · Tidy up after the live runs

- [ ] Remove the dead `cause` branch in `stage_b_snowflake.py`.
- [ ] Record the precheck row in the step reports.
- [ ] Fix the "1 role grants" wording.
- [ ] Optional: revoke OPERATE on PHARMA_BENCH_WH and delete the old Snowflake config backup.
- [ ] Retire PHARMA_DEPLOYER_SVC, which was never tested.
- [ ] Known limit: a malformed origin on any database stops the step h recording, so that run writes no fixture. It fails closed, but the rows needed for a fix are lost. buq proposes keeping the origin as is when it does not split. Not assigned.
- [ ] Fix the step h statement count. The log lists 6 statements but 8 are sent, because the report leaves out the two pin statements.
- [ ] Known limit: two providers can share a share name. The share link does not tell them apart.

### Other platforms

- **Azure Databricks:** Azure needs no new sign-in process. An operator service principal for fully unattended runs would be size S, 1 to 2 hours. It is not planned. The existing Databricks role OAuth secrets, recreated on 2026-11-25, expire on 2027-02-23 and should be renewed by 2027-02-09. The Stage B reader service principal gets its own secret in R8 step b. That secret lasts 14 days from creation.
- **Fabric:** Fabric is out of scope for this milestone. A later service principal setup would be size M, 3 to 5 hours, plus its own reader access setup.

## Keep the comparison simple

- Supply the four-table schema up front. Allow one read-only SQL tool call, no discovery or samples, then one final answer. Keep the two-request ceiling. Label the result “W with schema supplied”.
- Use the same tested code, lock, answering model revision, settings, timing boundaries and data on both platforms. Use Databricks AI Gateway for both. Keep the agent's answer free-form and the answer key private. Use the existing [offline command](../14-setup-and-run.md) for smoke tests only. The [candidate](../../src/pharma_eval/candidate.py) still needs a live mode.
- Use local open-source MLflow for both live traces. Skip automated extraction for this comparison. One operator compares the answers manually against [eight public facts](../../eval/b1_schemas/Q1.yaml). No independent auditor, query-history export, statistical study or formal release review is required. This tests SQL generation and interpretation on a supplied schema. It does not measure table discovery.
- **Expand only after the matched comparison.** Add the next business question and only its required tables. Defer the full 43-table load, Neo4j, Fabric, Genie, semantic layers, broad campaigns and the [cutover backlog](later/CUTOVER.md).

## Before any paid work

opopo releases in-scope steps once access, prior spend and maximum costs are verified and reserved. Paid setup and execution stay on hold until then. Continue offline work now. Use separate setup and read-only agent identities. Keep applicable masking, filters and role checks. Budget for creation, staging, storage, loading, validation, inference, failures and shutdown. The cumulative limits remain **$50 Databricks including Gateway for both runs** and **$50 Snowflake**. Skip unpriced work. If a step is blocked, name the blocker, owner and next action. Continue independent work and leave the comparison incomplete.
