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

The seed 42 snapshot is dated 2026-09-30. The last complete week ends 2026-09-25. The four files matched the committed [source](../../contracts/tables.json) and [Snowflake](../../eval/config/tables.snowflake.json) row counts and content hashes locally. Running the [reference calculation](../../src/pharma_data/golden/questions.py#L98-L141) in DuckDB with only these tables reproduced the [Q1 answer](../../eval/golden/golden_answers.json) exactly. **Both targets still need verification and live runs.** Reuse a permitted existing load only if its content and reference results match.

## Work in order

**Reader access approved.** Prefer verified existing tables on each platform. Ryan approved a dedicated Azure service principal and a restricted Snowflake role for the run user, with read access to only the four tables and necessary parent access. Keep existing readers and grants unchanged. Follow [answer 45](questions/FUP-QUESTIONS.md#reader-identity) for the exact scope and cleanup. The agent's SQL tool is the scope boundary. Extra access the reader inherits, through PUBLIC or account users, is accepted and not audited ([Q16](questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them)). Paid work still requires the checks below.

| Step | Assignment | Finish when |
| --- | --- | --- |
| 1 | [SLICE.1 · Prepare the data](both-todo/SLICE-four-tables.md) | Done. bldz froze the four-file input list and verified the local answer. Integrated in 63bd8d0a. |
| 2 | [SLICE.2–3 · Prepare both warehouses](both-todo/SLICE-four-tables.md) and [DEMO.1–3 · Build the live path](both-todo/DEMO-internal-comparison.md) | DEMO.1–3 are done offline. SLICE.2–3 are in progress. Status, owners and gates for every task left are in [Remaining work](#remaining-work). The log up to 2026-12-19 is in [tracker-history.md](tracker-history.md). |
| 3 | [SLICE.4 · Validate parity](both-todo/SLICE-four-tables.md) | Both warehouses match the expected counts and reproduce the Q1 reference results before inference. |
| 4 | [DEMO.4–5 · Run and compare](both-todo/DEMO-internal-comparison.md) | Run Azure first, then Snowflake once it resumes. Report both live answers, facts matched out of eight, latency, tokens, observed SQL calls and approximate cost. |

[Active assignment CSV](both-todo/assignments.csv) · [Operating decisions 36–44](questions/FUP-QUESTIONS.md#follow-up-questions-round-4) · [Reader access and target choice, answer 45](questions/FUP-QUESTIONS.md#reader-identity) · [Spending limits](../12-pilot-decision.md)

Initial estimate is **12 h 30 min of effort** across setup and validation (3 h 45 min) and the live workflow (8 h 45 min). These estimates exclude waiting for access or cost information. Use Sol for routine work and reserve Astra for the most complex coding and architecture. Record progress in the two active task files.

## Folders

Files are sorted by platform and by whether their work is still open. When a task finishes, its file moves from the `-todo` folder to the matching `-finish` folder.

| Folder | What it holds |
| --- | --- |
| `snow-todo/` | Open Snowflake work: the operator account setup and the Snowflake setup report |
| `snow-finish/` | Finished Snowflake work. Nothing is there now. |
| `dbx-todo/` | Open Azure Databricks work. The tasks are in this README. |
| `dbx-finish/` | Finished Azure Databricks work. Nothing is finished there yet. |
| `both-todo/` | Work that spans both platforms: the data slice, the live comparison, the setup preview and the assignment list |
| `questions/` | Questions for Ryan and Ryan's answers |
| `archive/` | Superseded records: the extra access lists and the permission audit design, replaced by the 2026-12-19 ruling |
| `later/` | The deferred cutover backlog, which is out of scope for this milestone |

## Remaining work

Status on 2026-12-19. **The agent's tool is the only scope boundary, on both platforms.** Ryan ruled on 2026-12-19 that a simpler design is better: the agent's SQL tool limits it to one SELECT on the four tables, and nothing else audits what the read-only user can reach ([Q16](questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them)). Ryan has no concern about anyone using the read-only key directly. The extra access lists and the permission audit are retired.

**Snowflake work is paused after its code cleanup, until Ryan sets priorities.** Azure Databricks goes ahead on its own. Nothing has run live on Azure Databricks yet. No agent has answered the question live on either platform yet. Spend so far is $1.08 of the $10 Snowflake round budget and $0 of the $25 Databricks round budget.

**How to read the tables:**

- **Critical:** "Yes" means the final comparison cannot finish until this task is done. "No" means the task can slip without delaying the result.
- **Sizes:** XS is under 30 minutes, S is 30 minutes to 2 hours, and M is 2 to 4 hours.
- **Times:** Times are agent effort and exclude waiting.
- **Run order:** Each platform runs on its own, one live task at a time. arq releases each live task only after rvq accepts the one before it on that platform. Ryan approves each live task.
- **Logs:** Each runner writes its log to `runs-local/demo-round/`.

### Both platforms

| # | Task | Critical | Owner | Size | Time | Live cost | Status | Starts after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SLICE.1 | Freeze the four data files and check the local Q1 answer | Done | bldz | XS | 30 min | $0 | Done as 63bd8d0a | Nothing |
| DEMO.1 | Build the shared live agent path, offline | Done | bldz, buq, rvq | M | 2 h | $0 | Done | Nothing |
| R1 | Push the reviewed work to GitHub and get the automatic tests green | Done | arq | XS | 25 min | $0 | Done. CI passed on 9d836479. | Nothing |
| TB | Make the agent's tool the only boundary: delete the permission audits and extra access lists, prove the tool refuses each kind of extra access, and update the docs | Yes | buq code, bldz docs, arq tracker, rvq reviews | M | 2–3 h | $0 | Done. CI passed on cc8984c2. | Nothing |
| R13 | Score both live answers against the eight known facts and write the comparison report (DEMO.5) | Yes | rvq checks, arq reports | M | 2–3 h | $0 | Waiting. Needs Snowflake R12, which is paused. | R11 and R12 |
| R14 | Tidy small code issues found along the way and remove temporary access | No | buq, arq | S | 1–2 h | $0 | Listed | R13 |

### Azure Databricks

| # | Task | Critical | Owner | Size | Time | Live cost | Status | Starts after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DEMO.2 | Connect the agent to Azure Databricks offline, and write the Azure setup script | Done | bldz, rvq | M | 2 h | $0 | Done. Script integrated through 1904c949. | Nothing |
| R8 | Prepare Azure: check that the four tables match the reference data, create the read-only user, count the four tables as that user, and check that the data gives the reference Q1 answer (Stage B steps a to c and SLICE.4) | Yes | dbx, rvq | S–M | 1 h 30 min to 3 h | Limit set when Ryan releases it | Waiting | TB integrated, and Ryan's release |
| R11 | Ask the agent the Q1 question live on Azure Databricks (DEMO.4) | Yes | dbx, rvq | M | 2–3 h | Warehouse and model calls, limit set at release | Waiting | R8 |

### Snowflake

| # | Task | Critical | Owner | Size | Time | Live cost | Status | Starts after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DEMO.3 | Connect the agent to Snowflake, offline | Done | buq, rvq | M | 2 h | $0 | Done | Nothing |
| SB.ab | Check that the four Snowflake tables match the reference data, and create the read-only question user (Stage B steps a and b) | Done | buq, snow, rvq | M | 1 h 15 min | $1.08 | Done. Step b passed its closure check. Its run report stays marked fail. | Nothing |
| R5, R6 | Fix and rerun the permission audit | Done | buq, snow, rvq | M | 3 h 45 min | $0 | Done, then retired by TB | Nothing |
| R7 | Ryan approves the extra access list | Dropped | | | | | Dropped. Ryan approved all 303 rows, and TB retires the audit. | |
| R2 | Ryan creates the operator account that agents sign in with. This is a one-time setup and the last browser sign-in. | Yes | Ryan | XS | 10 min of Ryan's time | $0 | Paused | TB |
| R3 | Fix the setup check, only if Ryan's check in R2 fails | No | buq, rvq | S | 30–60 min | $0 | Paused. Only if needed. | R2 |
| R4 | Sign in as the read-only user and count the four tables (Stage B step c) | Yes | snow, rvq | XS | 15–30 min | At most $0.81 | Paused | R2 with all 14 checks PASS |
| R9 | Check that the Snowflake data gives the same Q1 answer as the reference calculation (SLICE.4) | Yes | snow, rvq | S–M | 1–2 h | Under $0.50 | Paused | R4 |
| R12 | Ask the agent the Q1 question live on Snowflake (DEMO.4) | Yes | snow, rvq | M | 2–3 h | About $0.14 plus model calls | Paused | R9 |

### Total work remaining

Hours are agent effort, using the middle of each range. Done rows count their planned time. R3 runs only if R2 fails, and R7 is dropped, so both are left out.

| Platform | Done | Remaining | Remaining range | Complete |
| --- | ---: | ---: | --- | ---: |
| Both platforms | 5 h 25 min | 4 h 0 min | 3 h to 5 h | 58% |
| Azure Databricks | 2 h 0 min | 4 h 45 min | 3 h 30 min to 6 h | 30% |
| Snowflake, paused | 7 h 0 min | 4 h 23 min | 3 h 15 min to 5 h 30 min | 62% |
| **Total** | **14 h 25 min** | **13 h 8 min** | **9 h 45 min to 16 h 30 min** | **52%** |

Without the paused Snowflake work, about 8 h 45 min is left: Azure R8 and R11, then R13 and R14 once Snowflake resumes. TB is done. It replaced R7 and removed every permission audit rerun and the wait between platforms. Ryan's own time left is about 30 minutes, for R2 and the live releases.

## Task details

Each task below gives the plain goal first, then the checklist the agents work from.

### R1 · Push the reviewed work and get the automatic tests green

- [x] rvq accepted 3e849d5b. It moves the runtime-layer pin for `eval/config/principals-demo.yaml`.
- [x] Ryan approved the push of bb77783a through 42f3b9f9, six commits. arq pushed them.
- [x] From 2026-12-19, CI runs on every push to this branch. arq no longer asks before pushing reviewed work.
- [x] arq watches the run and polls at most once every 60 seconds. Every step must pass, including Import contracts and the tests.
- [x] On a failure, arq names the step and the commit. arq fixes it offline and sends the fix to rvq before the next push. The ff2d767a run failed one setup test. The fix 96a9f250 passed CI.

### TB · Make the agent's tool the only boundary

Ryan's ruling on 2026-12-19: "I have zero concerns about users taking the read-only key and reading extra items. we need to simplify this greatly." The agent's SQL tool, `TableScope` with `sql_guard`, already allows only one SELECT on the four tables. TB deletes everything that audited the reader's wider access.

- [x] buq, on `task/buq-tool-boundary`: delete the extra access lists (`accepted_rows.py`), the grant, role and endpoint checks, the reader scope step in the live path, the Snowflake permission audit (step h) and the "must not read" probes in Stage B step c. Keep the ledger, the spend caps, the exit codes, the Azure reuse checks, the secret lifetime and the rule that no call names warehouse 1ad956697a680c71.
- [x] buq adds one refusal test per kind of extra access on each platform, through the agent's real tool path. Each test checks the refusal and that the warehouse received no statement. The kinds are: a table outside the four, a qualified function, a non-built-in function, a quoted function name, AI and model functions, a table function, IDENTIFIER, system functions and query history reads, a non-SELECT statement and a second statement.
- [x] rvq reviews in full, with a mutant pass that removes each refusal in turn. rvq accepted cc8984c2. All 16 mutants were caught.
- [x] bldz, on `task/bldz-tool-boundary-docs`: move the extra access lists and the audit design to `archive/`, and rewrite the plans around the tool boundary. rvq does a light review.
- [x] arq integrates both branches, pushes and watches CI. The docs went out in 4e9bf329 and the code in cc8984c2. CI passed on cc8984c2.
- [x] The tool also refuses `IDENTIFIER(...)`, `secret()`, `read_csv`, `read_parquet` and `TO_FILE`. buq found IDENTIFIER, read_csv and read_parquet. rvq's review found secret() and TO_FILE.
- Known limit: the old endpoint check also stopped paid model calls from SQL. Now the tool's refusal of AI functions is the only guard against them. Ryan confirmed on 2026-12-19 that this is accepted. The rule never to change workspace or endpoint permissions still stands.
- Known limit: the tool still lets through about 550 built-in functions the parser knows, shared by both platforms. These are ordinary math, text, date and JSON functions, plus lookups such as the current user, role or account name. A search of their names found none that reads another table, a file, a secret or the network.
- Later, when more questions are added: replace the refused-function list with a list of allowed functions. A function nobody listed would then be refused, so each new question would first need a list update. Not planned for Q1.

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

### R4 · Count the four Snowflake tables as the read-only user (Stage B step c)

Paused until Ryan sets priorities.

- [ ] arq releases step c to snow when the gate holds: the verify shows 14 PASS, and snow runs with `--connection pharma_ops`.
- [ ] snow runs step c once. It reserves its $0.81 bound before any statement, signs in as the reader and counts the four tables. Every statement is logged with its identity. The warehouse is suspended after the run.
- [ ] rvq reads the log and the report. The report must name operator PHARMA_OPS_SVC with role PHARMA_DEPLOYER and reader PHARMA_Q1_SVC with role PHARMA_Q1_MARKET_ACCESS.
- [ ] arq settles at the actual charge, at most $0.81. On a fault or exit 124 the charge stays open. rvq reads the log, and arq settles at the full $0.81.

### R5, R6 and R7 · The permission audit (retired)

R5 fixed the Snowflake permission audit (3ce989d8) and R6 reran it. It stopped on 303 extra rows reached through PUBLIC. Ryan approved them all on 2026-12-19 and then retired the audit, so R7 is dropped and TB deletes the audit code. The records are in [archive/](archive/).

### R8 · Prepare Azure

Azure needs no new sign-in process. Every Databricks profile, including `azure-rk-knight`, uses OAuth through the Databricks CLI and refreshes without a browser. dbx runs each step with `scripts/live/stage_b_azure.py`.

- [ ] arq releases R8 once TB is integrated and Ryan has approved its limit.
- [ ] Step a, `reuse`, with its bound on the round ledger: compare columns, counts and content hashes of the four tables with the frozen slice.
- [ ] Step b, `reader`, at $0: create the reader service principal, write its secret outside any git work tree, add the exact grants and the one warehouse CAN_USE row, and read them back.
- [ ] Step c, `access`, with its bound: sign in as the reader and count the four tables.
- [ ] SLICE.4, with its bound: run the checklist below.
- [ ] rvq reads each log before the next step, and arq settles each step on the ledger.

### R9 and SLICE.4 · Check that each warehouse gives the reference Q1 answer

On Azure this runs as the last part of R8, through dbx. On Snowflake it is R9, through snow, and it is paused. See [SLICE.4](both-todo/SLICE-four-tables.md#slice4-validate-both-warehouses).

- [ ] As the read-only Q1 reader, check the four logical schemas, the key types and the row counts: 259,059, 12, 12 and 6.
- [ ] Run the reference calculation in the warehouse dialect for the window ending 2026-09-25.
- [ ] Compare all six channels, the market totals, the 13-week shares, the first and last four-week shares and the trend directions with DuckDB at the reference rounding.
- [ ] Keep the validation SQL, the expected answers and the results out of the agent context.
- [ ] Record counts, mapped names and the snapshot identifier privately.
- [ ] Price this as setup work, apart from the answering cost.
- [ ] Stop on any mismatch and fix the data or the mapping before any agent call.
- [ ] Record owned objects, cleanup steps and any continuing cost. Stop idle demo compute.

### R11 and R12 · Ask the agent Q1 live on each warehouse (DEMO.4)

Azure runs first. Snowflake R12 is paused. When Snowflake resumes, R12 must run on Azure's revision and lock, or Azure R11 reruns, so the comparison stays matched. Whether the two platforms may run live at the same time is decided again then, because they share one ledger. See [DEMO.4](both-todo/DEMO-internal-comparison.md#demo4-check-limits-and-run-both-platforms).

- [ ] Before the agent call on a platform, confirm that the platform passed SLICE.4 on the same snapshot.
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

- [ ] Remove the dead `cause` branch in `stage_b_snowflake.py`, if TB has not already.
- [ ] Record the precheck row in the step reports.
- [ ] Fix the "1 role grants" wording, if TB keeps that report line.
- [ ] Optional: revoke OPERATE on PHARMA_BENCH_WH and delete the old Snowflake config backup.
- [ ] Retire PHARMA_DEPLOYER_SVC, which was never tested.
- Dropped with the step h audit: the malformed origin limit, the step h statement count and the shared share name limit.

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
