# Round 3: arm N on Snowflake and the first four-arm pilot

Status as of 2026-12-16. Nothing in Round 3 has started.

Round 3 builds arm N on Snowflake and runs arms W, K, S and N together for the first time. Arm N gets a Neo4j graph that describes the Snowflake tables and holds no SQL. The model writes the SQL itself.

This file is the one home for Round 3 status. The step details and the builder guide stay in [snowflake.md](../../snowflake.md), and a step number below points there.

## Waiting on you

Decisions come first, because they hold up the most work.

| When | ID | What you do | Time |
|---|---|---|---|
| Now | R3-01 | Choose who builds | 5 min |
| Now | R3-05 | Pick the pilot questions and the dollar cap | 15 min |
| Now | R3-07 | Choose the Aura setup | 10 min |
| Now | R3-02 | Apply the arm N contract edit | 5 min |
| By 2026-12-22 | R3-06 | Record the bound statements from query history | 10 min |
| Soon | R3-04 | Push `integ/flk` and merge it into `next` | 30 min |
| Before the pilot | R3-11, R3-12, R3-14 | Run the answer check, read the catalog differences and check access | 1 h 20 min |
| After the build | R3-42, R3-51, R3-53 | Publish, load the graph and check arm N | 50 min |
| Last | R3-60, R3-67, R3-63, R3-64, R3-65 | Run the pilot, read the report and restore the graph | 2 h |

## Status summary

| Section | What it is | Why it matters | Type | Size | Agent time | User time | Status |
|---|---|---|---|---|---|---|---|
| 1. Get ready | Decisions, contract edit, base branch, query fixture | Builders and the pilot stall without them | docs, run | M | 40 min | 1 h 15 min | Not started |
| 2. Close Round 2 checks | Compare answers, catalogs and access | Proves arm S is right before it is scored | code, run, docs | M | 1 h | 1 h 20 min | Not started |
| 3. Build | Audit fix, graph, tools, checks, rehearsal, plan file | This is arm N | code | XL | 5 to 6.5 h | None | Not started |
| 4. Review and publish | Review, full test run, pull request | Catches what green tests miss | code, run, docs | M | 2 h 35 min | 15 min | Not started |
| 5. Arm N live | Graph load and live tool check | Finds live faults before money is spent | run | S | None | 35 min | Not started |
| 6. Pilot | Checks, manifest, paid run, report | The result of the round | run, docs | M | 40 min | 2 h | Not started |

- **Total:** It is about 10 to 11.5 hours of agent work and 5.5 hours of your time.
- **With builders in parallel:** The build, review and merge chain takes about 4.5 to 6 hours. SF-020, its review and SF-021 set the length.
- **Time basis:** Round 2 built seven tasks in about 2.5 hours and needed about 2.3 more for follow-ups. A build time includes one fix round. Time spent waiting for you is left out.
- **Size:** For code and docs, S is under 150 changed lines, M is 150 to 450, L is 450 to 900 and XL is over 900. For a run or a decision, S is under 30 minutes, M is 30 minutes to 2 hours and L is longer.
- **Status values:** Not started, In progress, In review, Done or Blocked.

## One rule for the paid run

The run refuses to start if any file outside `docs/` differs from the commit in its manifest. That includes [snowflake.md](../../snowflake.md). Change nothing outside `docs/` from R3-66 until the end of R3-63.

## 1. Get ready

**Done when:** every decision is made, the contract edit is applied and the fixture is saved.

| ID | Task | What it is | Why it matters | Type | Who | Size | Time | Depends on | Status |
|---|---|---|---|---|---|---|---|---|---|
| R3-01 | Choose the builder | flk or seq builds Round 3 | The plan names seq, and flk has offered | docs | User | S | 5 min | None | Not started |
| R3-02 | Arm N contract edit | An agent drafts the change to `contracts/tools.md` and the user applies it | Agents cannot edit the file. The same edit can cover step 15.2 | docs | Agent, user | S | 10 min, plus 5 min user | R3-01 | Not started |
| R3-03 | List the readers of arm N | Find code in scoring, reports, audit and setup that assumes eight tools or Databricks only | Round 2 found a missing step late | docs | Agent | S | 15 min | None | Not started |
| R3-04 | Publish the base branch | Push `integ/flk` and merge it into `next` | The secure views and check scripts exist on one laptop only. It does not block builders | run | User | M | 30 min | None | Not started |
| R3-05 | Pick questions and cap | Choose questions that have Databricks results, including arm N's two supply questions, and a dollar cap | The plan file needs both | docs | User | S | 15 min | None | Not started |
| R3-06 | Record bound statements | An agent writes the query and the user saves the result as a test fixture | SF-033 needs a real format. Snowflake keeps this history for 7 days | run | Agent, user | S | 15 min, plus 10 min user | None | Not started |
| R3-07 | Choose the Aura setup | Reuse instance 1, or allow runs to use a second instance | Benchmark runs refuse the instance selector today, so a second instance needs a code task | docs | User | S | 10 min | None | Not started |

- **If R3-06 is late:** Run the arm S tool check again first. It takes about 3 minutes and uses Snowflake credits.

## 2. Close the Round 2 checks

The arm S tools all answered on live Snowflake. Nobody has compared those answers with the golden answers. This section can run beside the build, and it blocks the pilot.

**Done when:** each difference from the golden answers is fixed or ruled on, the catalog differences are read and the access checks pass.

| ID | Task | What it is | Why it matters | Type | Who | Size | Time | Depends on | Status |
|---|---|---|---|---|---|---|---|---|---|
| R3-10 | Script for step 9.3 | Compare each metric and both certified queries with the golden answers. New | Step 9.3 has no script, and a hand comparison is slow and easy to get wrong | code | Agent | M | 45 min | None | Not started |
| R3-11 | Run step 9.3 | Run the script, then the query safety checks listed in the step | A wrong layer would make arm S scores meaningless | run | User | M | 1 h | R3-10 | Not started |
| R3-12 | Compare the catalogs, step 9.4 | List every difference between the native and Round 1 table catalogs | Arms read table descriptions from the catalog | run | Agent, user | S | 10 min, plus 5 min user | None | Not started |
| R3-13 | Record step 6.0 | Write down what the live runs showed about semantic views, recursive functions and secure views | The step still reads as partly done | docs | Agent | S | 10 min | None | Not started |
| R3-14 | Access check, step 0.6 | Confirm what the preflight does not cover, such as refused writes | Each role must be read only | run | User | S | 15 min | None | Not started |

- **Saved results:** The arm S tool run kept full results. R3-10 can compare those first. Five grouped metric calls were cut at 200 rows, so they need a new call.
- **Where the hours are counted:** In [snowflake.md](../../snowflake.md), R3-14 counts under Round 1 and the rest of this section under Round 2.

## 3. Build

**Done when:** each task meets its rule, and Databricks prompts, tools, Cypher and audit results are unchanged.

Builders branch from local `integ/flk` at commit ebb2ccb4 or later, which holds the secure views.

| ID | Task | What it is | Why it matters | Type | Who | Size | Time | Depends on | Status |
|---|---|---|---|---|---|---|---|---|---|
| SF-033 | Audit bound statements, step 10.0 | Treat `:name` and `?` forms of one statement as the same | The audit counts them twice and can miss another arm's statement | code | Agent | S | 30 min | R3-06 | Not started |
| SF-020a | Build the graph, step 10.1 | Read the Snowflake inputs and load tables, columns and meaning into Neo4j, with no SQL | Arm N reads everything it knows from this graph | code | Agent | M | 45 to 75 min | R3-01 | Not started |
| SF-020b | Reset and check for Snowflake | Give `reset`, `check` and `snapshot` the same Snowflake inputs | The live load uses `reset`, which step 10.1 does not name | code | Agent | S | 30 to 45 min | SF-020a | Not started |
| SF-021 | Arm N tools, step 10.2 | Five mapping tools, a Snowflake prompt and a check that the graph matches the warehouse | A graph built for the wrong warehouse would spoil a paid run | code | Agent | M | 45 to 90 min | SF-033, SF-020b, R3-02 | Not started |
| SF-032 | Pair tests, step 10.3 | Offline tests that arms S and N agree on the five shared tools | The arms are only comparable if the pairs match | code | Agent | S | 30 min | SF-021 | Not started |
| SF-035 | Snowflake rehearsal | Let the offline dry run use a fake Snowflake backend and arm S tools | With W and K it passes today but records Databricks. With S it fails | code | Agent | M | 45 min | SF-021 | Not started |
| SF-036 | Pilot plan file | A plan file with the four arms, the approved questions and the cap | Step 11.1 has no plan file, and the run command needs one | code | Agent | S | 20 min | R3-05 | Not started |
| SF-037 | Arm N tool check | A script that calls every arm N tool as each role, like the arm S check | Arm N would otherwise first run live during a paid pilot | code | Agent | M | 45 min | SF-021 | Not started |

The four new tasks have these rules. SF-020a and SF-020b share the step 10.1 rules.

| ID | Done when | May change | Reviewer |
|---|---|---|---|
| R3-10 | It compares every metric and both certified queries, reports each difference, fails on a cut result and passes its tests on recorded results | `scripts/`, `tests/scripts/`, `tests/fixtures/snowflake/` | zim |
| SF-035 | With Snowflake selected, the dry run of W, K, S and N passes and every record says Snowflake. The Databricks dry run is unchanged | `src/pharma_eval/agent/`, `tests/pharma_eval/` | zim |
| SF-036 | A test loads the file, and it names the four arms, the approved questions and the cap | `eval/plans/`, `tests/pharma_eval/` | zim |
| SF-037 | It calls every arm N tool as each role, logs each result and fails on an error or a mismatched graph. Its tests pass offline | `scripts/`, `tests/scripts/`, `tests/fixtures/snowflake/` | zim |

## 4. Review and publish

Review is on the critical path. Each branch is reviewed and merged as it lands, because later tasks start from it.

**Done when:** every branch is reviewed, the full checks pass on the merged tip and the pull request into `next` is merged.

| ID | Task | What it is | Why it matters | Type | Who | Size | Time | Depends on | Status |
|---|---|---|---|---|---|---|---|---|---|
| R3-40 | Review nine branches | A second agent reads each change against its rule. This covers R3-10 and the eight tasks in section 3 | Review found faults in Round 2 that green tests passed | code | Reviewer | M | 15 min each, about 2 h 15 min | Each build task | Not started |
| R3-41 | Full checks, once | Lint, format, types and the whole test suite on the merged tip | One run per wave keeps cost and time down | run | Agent | S | 10 min | R3-40 | Not started |
| R3-42 | Publish | Push and merge the pull request into `next` | Pushes and merges are your call | run | User | S | 15 min | R3-41 | Not started |
| R3-43 | Update this file | Task status and the summary | A stale tracker misleads the next agent | docs | Agent | S | 10 min | R3-42 | Not started |

## 5. Get arm N live

The plan in snowflake.md goes from building arm N straight to the paid pilot. These tasks are new.

**Done when:** the graph matches the Snowflake catalog and every arm N tool call returns data or a clear error.

| ID | Task | What it is | Why it matters | Type | Who | Size | Time | Depends on | Status |
|---|---|---|---|---|---|---|---|---|---|
| R3-51 | Load the graph | Run `pharma-neo reset` with the Snowflake inputs, then the graph check | No step in the current plan loads it. `reset` already wipes, loads and saves the snapshot | run | User | S | 20 min | R3-42, R3-07 | Not started |
| R3-53 | Run the arm N check | Run the SF-037 script and read its log | Same reason as step 9.2 for arm S | run | User | S | 15 min | R3-51 | Not started |

- **Do not use:** `scripts/live/reset_aura.py` belongs to the earlier benchmark.
- **Databricks graph:** A reset of instance 1 removes it. R3-65 puts it back.

## 6. Pilot

**Done when:** every run finishes or stops with a clear reason, the audit matches every statement to its role and the report ends with a go or no-go for Round 4.

| ID | Task | What it is | Why it matters | Type | Who | Size | Time | Depends on | Status |
|---|---|---|---|---|---|---|---|---|---|
| R3-60 | Check the model gateway and rate limits | Send a test message through the Databricks AI Gateway and check the limits there and on Snowflake | A Snowflake run still needs Databricks for the model | run | User | S | 15 min | None | Not started |
| R3-62 | Rehearse offline | Dry run of W, K, S and N with fakes | It finds prompt and record faults. It does not check the manifest, settings, layer snapshot or graph | run | Agent | S | 5 min | SF-035 | Not started |
| R3-66 | Write the manifest | Freeze the run setup at the final commit | A later change outside `docs/` stops the run | run | Agent | S | 5 min | R3-11, R3-53, SF-036 | Not started |
| R3-67 | Live preflight | Run `snowflake-preflight` again, with no model calls | It is the last check before money is spent | run | User | S | 10 min | R3-66 | Not started |
| R3-63 | Run, score and audit, step 11.1 | The paid run on live Snowflake | The goal of the round | run | User | M | 1 h | R3-12, R3-14, R3-60, R3-62, R3-67 | Not started |
| R3-64 | Pilot report, step 11.2 | Scores beside the Databricks results, model cost, Snowflake credits, audit results and go or no-go. Supply questions and gateway errors are counted apart | Round 4 starts from it | docs | Agent | S | 30 min, plus 15 min user | R3-63 | Not started |
| R3-65 | Restore the Databricks graph | Reset instance 1 with the Databricks inputs. Skip it if R3-07 chose a second instance | Databricks arm N reads that graph | run | User | S | 20 min | R3-63 | Not started |

## Not in Round 3

- **No Genie or Cortex Analyst arm:** The Snowflake plan has neither.
- **No Fabric federation:** The supply tables stay a loaded copy until Round 4.
- **No change to Databricks arm N:** Its graph changes in Round 5.
- **No new dependency:** Any new one needs your approval.

## Risks

- **Databricks behavior:** SF-021 lets arm N list tools per platform. A mistake there changes past Databricks results, so its tests pin the Databricks list.
- **Unproven formats:** Hand-written Snowflake fixtures stay marked UNTESTED until a live run confirms them.
- **Estimates:** Round 2 ran far over its line estimate. SF-020 and SF-021 have time ranges for that reason. Tell the integrator when a task passes about 400 lines.

## Keeping this file current

The agent that merges a task changes its Status cell and the section's row in the summary. The step status lines and round table in [snowflake.md](../../snowflake.md) are updated once, after the pilot.
