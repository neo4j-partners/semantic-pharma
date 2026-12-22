# Next steps

This is the one plan for refactoring and cleanup. It replaces the old operator runbook of the same name and `refactoring-project-plan.md`. Task status was checked against the code at commit `8267b0a9` on 2026-12-21.

## Goals and direction

The code works and its import rules pass. The problem is that code sits in the wrong places. One package holds four jobs, shared types live inside the semantic layer, and cloud clients live inside the loader.

- **One job per package:** Each package should do one thing, and its name should say what that is.
- **A fair benchmark by construction:** The import rules should make it impossible for the agent to see the scorers or the answer keys.
- **Safe live operations:** No command should change or delete a cloud resource that it cannot prove it owns.
- **Results that can be traced:** Every score should name the data, the layer and the code that produced it.
- **Less to maintain:** Two copies of the same reader or rule should become one.

The target layout is in [Proposed module layout](code-overview.md#proposed-module-layout). That page explains what each module is, what it may import and what moves where. This page covers the order of work.

**The direction in one line:** Clean up first, move the shared code down, split `pharma_eval`, and then simplify the hard parts. Work on resource safety runs beside the moves.

## Stages at a glance

| Stage | Overview | Priority | Complexity | Size | % done | Status |
|---:|---|---|---|---|---:|---|
| [0](#stage-0-clean-baseline-and-one-plan) | Settle the working tree, fix stale docs and names, remove leftovers | P0 | Low | L | 30% | In progress |
| [1](#stage-1-contracts-and-clients) | Move shared types and cloud clients into two new packages | P1 | Medium | XL | 0% | Pending |
| [2](#stage-2-split-pharma_eval) | Split `pharma_eval` into agent, cases, scoring and bench | P1 | High | XL | 0% | Pending |
| [3](#stage-3-simplify-the-hard-spots) | Split `reporting.py` and simplify the hardest functions | P2 | High | L | 0% | Pending |
| [4](#stage-4-live-operations-in-one-place) | Move Stage B setup into `pharma_infra` and thin out the scripts | P2 | Medium | L | 0% | Pending |
| [5](#stage-5-protect-shared-resources) | Check ownership before any live change or delete | P1 | Medium | L | 28% | In progress |
| [6](#stage-6-releases-and-dataset-identity) | Validate deploy plans, protect releases, tie runs to their data | P2 | Medium | M | 37% | In progress |
| [7](#stage-7-golden-answers) | Settle check wording and ranking ties | P2 | Medium | S | 75% | In progress |
| [8](#stage-8-one-copy-of-each-reader-and-rule) | Merge duplicate readers, parsers and rules | P3 | Medium | L | 25% | In progress |

About 14% of the whole plan is done, counted by task points.

### How to read the columns

- **Priority:** P0 blocks other work. P1 comes next. P2 follows P1. P3 waits for its start condition.
- **Complexity:** This is the chance of getting it wrong. Low means mechanical. Medium means wide or live. High means the behavior or the fairness rules could change by accident.
- **Size of a task:** XS is one small edit. S is a few files. M is one module and its tests. L is several modules and their tests. These letters measure scope, and they carry 1, 3, 4 and 8 points.
- **Size of a stage:** S is up to 6 points, M up to 14, L up to 27 and XL above that.
- **% done:** Each stage is the average of its tasks, weighted by points. Task percentages are estimates from reading the code. Only 0% and 100% are facts.
- **Status:** The values are Pending, In progress, Complete and Blocked.

There are no hour estimates. The old plan's 12 hours included tasks that are now finished or dropped, and nothing has been measured since.

## Decisions needed from Ryan

No decision is open. The last two were answered on 2026-12-21 and are listed under [Decisions already made](#decisions-already-made).

## Stage 0: Clean baseline and one plan

**Outcome:** The working tree is clean, the test suite passes, and the docs name only files and commands that exist.

| Task | What | Size | % done | Status | Depends on |
|---|---|---|---:|---|---|
| 0.1 | One plan and a corrected code overview | M | 100% | Complete | None |
| 0.2 | Settle the working tree | S | 100% | Complete | None |
| 0.3 | Fix the docs that name deleted commands | M | 0% | Pending | 0.2 |
| 0.4 | Delete the dead code | XS | 0% | Pending | 0.2 |
| 0.5 | Fix the old id file and env file names | S | 0% | Pending | 0.2 |
| 0.6 | Remove merged branches, worktrees and leftover folders | S | 10% | In progress | None |
| 0.7 | Add a test that checks commands named in docs | S | 0% | Pending | 0.3 |
| 0.8 | Move the operator steps into the runbooks | S | 0% | Pending | 0.2 |

- **0.1 One plan:** This file and the rewritten [code overview](code-overview.md) are the first finished part. All numbers in the overview now come from one commit.
- **0.2 Working tree:** The `replacement-project/` folder and two replaced B3 docs are deleted. The test and the CI path rule that depended on the folder are gone too. Ryan decided on this cleanup on 2026-12-21. The new docs and the Databricks MCP script are now in git. The full test run also found one test that passed only because of an import side effect in a deleted script. That test now sets its own import path.
- **0.3 Stale docs:** 74 lines in eight docs mention `pharma-eval`, `pharma-bench`, `pharma-score` or `harness_checks`. Start with `runbooks/run-eval.md`, which holds 35 of them.
- **0.4 Dead code:** Seven names have no references. They are listed under [Safe to delete now](code-overview.md#safe-to-delete-now), and they come to about 30 lines.
- **0.5 Old names:** `scripts/live/reset_aura.py` reads `aura-b2.id`, but `pharma-infra neo4j aura record-ids` writes `aura-1.dbid` and `aura-2.dbid`. The live guard still expects a file named `b3-live.env`. Pick one name for each and update the tests.
- **0.6 Leftovers:** Two branches with unmatched commits were deleted on 2026-12-21. Their last commits were `ebe56ae5` for `task/bldz-slice1-demo1` and `1f498425` for `task/buq-demo2-demo3`. The other 15 local task and backup branches have every patch in the current branch. Two worktrees are clean and sit on merged branches. `src/pharma_eval/agent` and `src/pharma_eval/scoring` hold only `__pycache__`, and stage 2 needs those names.
- **0.7 Doc check:** A small test reads the command names in the docs and compares them with the installed commands. It would have caught all of 0.3.
- **0.8 Operator steps:** The Aura and arm D steps already have runbooks. The Snowflake redeploy has none, so its steps stay [on this page](#operator-steps-that-still-apply) until they move.

**Done when:**

- [ ] `git status` is clean.
- [ ] The full offline suite passes.
- [ ] No doc names a deleted command, and the new test proves it.
- [ ] Only branches with open work remain.

## Stage 1: Contracts and clients

**Outcome:** Shared types live in `pharma_contracts`. Every cloud connection is built in `pharma_clients`. `pharma_data` no longer imports `pharma_load` or `pharma_semantic`.

| Task | What | Size | % done | Status | Depends on |
|---|---|---|---:|---|---|
| 1.1 | Create `pharma_contracts` | L | 0% | Pending | 0.2, 0.4 |
| 1.2 | Load the cloud SDKs only when an error needs them | S | 0% | Pending | 1.1 |
| 1.3 | Create `pharma_clients` | L | 0% | Pending | 1.1, 1.2 |
| 1.4 | One reader for the principals file | L | 0% | Pending | 1.3 |
| 1.5 | Break the import cycle in `pharma_infra.core` | S | 0% | Pending | 0.2 |
| 1.6 | One Databricks client factory and one repo root | S | 0% | Pending | 1.3 |

- **1.1 Contracts:** Nine files and about 1,475 lines move. The tool contract alone is named in 91 files, so this is wide and mostly mechanical. The three manifest types move as they are. Merging them changes logic, so that is task 8.1.
- **1.2 Lazy SDK errors:** The error classifier imports Databricks, Neo4j, Snowflake and `requests` when it loads. It should load each one only when it is needed. This is old task D12.
- **1.3 Clients:** Seventeen files and about 2,764 lines move out of the loader, the evaluation package and the Neo4j layer. The two infra modules that need the infra context stay where they are.
- **1.4 Principals:** `pharma_eval` and `pharma_infra` each parse `principals.yaml`. One typed reader replaces both. This changes logic, so it gets its own review. This is old task T1.
- **1.5 Cycle:** `core.context` and `core.databricks` import each other, and a function-level import hides it. The fix is independent of every other task here.
- **1.6 Factory and root:** Eight `WorkspaceClient` calls in six files become calls to one factory. Nine files that work out the repo root use `REPO_DIR`.

**Done when:**

- [ ] The import rules cover both new packages, and `pharma_contracts` imports no SDK.
- [ ] `pharma_data` imports only settings and contracts.
- [ ] No re-export shim is left behind.
- [ ] `lint-imports`, `pytest`, `ruff` and `mypy` pass.

## Stage 2: Split pharma_eval

**Outcome:** `agent`, `cases`, `scoring` and `bench` are subpackages with their own import rules. The benchmark gives the same results as before.

| Task | What | Size | % done | Status | Depends on |
|---|---|---|---:|---|---|
| 2.1 | Create `agent` | L | 0% | Pending | 1.3, live Q1 run |
| 2.2 | Move the platform tool logic into `agent/tools` | L | 0% | Pending | 2.1 |
| 2.3 | Create `cases` | S | 0% | Pending | 2.1 |
| 2.4 | Create `scoring` | M | 0% | Pending | 2.3 |
| 2.5 | Create `bench` | M | 0% | Pending | 2.4 |
| 2.6 | Prove that each fairness rule still fails when it should | S | 0% | Pending | 2.2, 2.5 |
| 2.7 | Move the table fingerprints into `pharma_load` | XS | 0% | Pending | 1.3 |

- **2.1 Agent:** The graph, arms, prompts, gateway and SQL guard move together. `warehouse/demo.py` gets a clearer name, because it holds the check that limits the agent to four tables.
- **2.2 Tool logic:** The Databricks and Neo4j tool logic leaves `pharma_semantic`. One `pharma-neo` command uses `NeoTools`, so that command must move or go away.
- **2.3 Cases:** Questions and experiment plans move. They sit above the agent because the plans use its arm type.
- **2.4 Scoring:** The evaluation package, analysis and reporting move without edits. Splitting `reporting.py` waits for stage 3. Some names in these files are used only by tests. Keep or delete each one as its file moves.
- **2.5 Bench:** The runner, budget, candidate, rehearsal and live Q1 files move.
- **2.6 Fairness rules:** Each move carries its import rule in the same change. This last task adds a forbidden import on purpose and confirms that the check fails. The rules are listed under [Fairness rules](code-overview.md#fairness-rules).
- **2.7 Fingerprints:** One file moves. It can go any time after stage 1.

**Done when:**

- [ ] The three fairness contracts name the new modules.
- [ ] A forbidden import fails the check for each contract.
- [ ] A recorded rehearsal gives the same scores before and after.
- [ ] `lint-imports`, `pytest`, `ruff` and `mypy` pass.

## Stage 3: Simplify the hard spots

**Outcome:** The hardest functions are readable, and the reports they produce are unchanged.

| Task | What | Size | % done | Status | Depends on |
|---|---|---|---:|---|---|
| 3.1 | Pin the report output with recorded runs | M | 0% | Pending | 0.2 |
| 3.2 | Split `reporting.py` into modules | M | 0% | Pending | 2.4, 3.1 |
| 3.3 | Simplify the three hardest functions | L | 0% | Pending | 3.2 |
| 3.4 | Simplify the next hot spots | L | 0% | Pending | 3.1 |
| 3.5 | Remove the lint exceptions that are no longer needed | S | 0% | Pending | 3.3, 3.4 |

- **3.1 Pin the output:** Save the full report from recorded runs before any edit. This is the safety net for the rest of the stage.
- **3.2 Split the file:** `reporting.py` has 1,675 lines. This task only moves code.
- **3.3 Top three:** `_run_report`, `_layer_use` and `_release_row` score 53, 50 and 47. Ruff's limit is 10. Each one gets its own change.
- **3.4 Next hot spots:** The candidates are `evaluate_policies`, the validator class in `shared/validate.py` and the supply data generators. The generators must write identical files, so compare hashes.
- **3.5 Lint exceptions:** The complexity check is off for 14 files. Remove each file from that list once it passes.

**Done when:**

- [ ] The pinned report output is identical.
- [ ] The generated data hashes are identical.
- [ ] No function in `reporting` scores above 15 in complexipy.
- [ ] The list of lint exceptions is shorter than 14.

## Stage 4: Live operations in one place

**Outcome:** `pharma_infra` holds all live setup and teardown code. Each script only parses arguments and makes one call.

| Task | What | Size | % done | Status | Depends on |
|---|---|---|---:|---|---|
| 4.1 | Move the Stage B files into `pharma_infra` | M | 0% | Pending | 1.3, live Q1 run |
| 4.2 | Call the loader through its API | S | 0% | Pending | 1.3 |
| 4.3 | Thin out the Databricks scripts | M | 0% | Pending | 4.1, 5.1, 5.2 |
| 4.4 | Thin out the Snowflake scripts | M | 0% | Blocked while Snowflake is paused | 4.1 |

- **4.1 Stage B:** Two setup files leave the agent's SQL package. Nine files refer to them.
- **4.2 Loader call:** The Fabric load step runs the loader's command-line function. It should call the loader directly.
- **4.3 Databricks scripts:** `deploy_layers.py` and `fresh_genie.py` hold most of the logic, with 357 and 298 lines. Move one script per change.
- **4.4 Snowflake scripts:** `snowflake_setup.py` and `snowflake_signin.py` have 528 and 342 lines. They wait until Snowflake work resumes.

**Done when:**

- [ ] `pharma_eval` holds no setup or grant code.
- [ ] Every active script is a thin wrapper.
- [ ] A dry run of each moved command prints the same plan as before.

## Stage 5: Protect shared resources

**Outcome:** A live command changes or deletes only resources that it can prove belong to this project.

| Task | Old ID | What | Size | % done | Status | Depends on |
|---|---|---|---|---:|---|---|
| 5.1 | 4A | Check who owns a catalog, connection or credential before replacing it | M | 40% | In progress | 0.2 |
| 5.2 | 4B | Check who owns a domain or Genie space before updating it | M | 50% | In progress | 0.2 |
| 5.3 | 4C | Make the smoke test teardown safe | S | 0% | Pending | 0.2 |
| 5.4 | 4D | Save each Fabric secret as soon as it is issued | S | 0% | Pending | 0.2 |
| 5.5 | 4E | Correct the role in the virtual graph instructions | XS | 0% | Pending | None |
| 5.6 | 4F | Clear the Fabric variables in tests | XS | 90% | In progress | None |

- **5.1 Catalogs:** The delete step force-deletes a catalog by name after a prompt, without an ownership check. The storage credential is checked only for existence.
- **5.2 Updates:** Any domain with the same ID is updated. The Genie space is checked only when its name differs from the default.
- **5.3 Teardown:** The smoke teardown deletes the Fabric table unless a flag says to keep it. It also reads every Databricks error as "the schema is gone". The safe choice should be the default, and a failed read should raise an error.
- **5.4 Secrets:** Secrets are saved once at the end of a loop. A failure partway through loses the ones already issued.
- **5.5 Instructions:** `snowflake_vg_views.sql` still says that Aura connects as ACCOUNTADMIN.
- **5.6 Tests:** The shared test setup clears most variables but misses the `FABRIC_` ones.

**Risk:** The existing resources carry no ownership record. A name match is not proof. When ownership is unknown, the command must stop and ask.

**Done when:**

- [ ] Each delete and update has a test for "owned", "not owned" and "cannot tell".
- [ ] A failed read never counts as "not found".
- [ ] A failure partway through secret creation keeps the earlier secrets.

## Stage 6: Releases and dataset identity

**Outcome:** A bad deploy plan is rejected before any live call. A released layer is never overwritten by accident. Each live run records the data it used.

| Task | Old ID | What | Size | % done | Status | Depends on |
|---|---|---|---|---:|---|---|
| 6.1 | 5A | Reject deploy plans with unknown steps or fields | M | 40% | In progress | 0.2 |
| 6.2 | 5B | Refuse to replace a released layer without a clear request | M | 10% | Pending | 6.1 |
| 6.3 | 5C | Check the dataset on the live path | M | 60% | In progress | 2.5 |

- **6.1 Deploy plans:** Any step that is not SQL is treated as an API call today. Unknown kinds should fail when the plan loads. The metadata check should also run for the default catalog.
- **6.2 Releases:** Nothing stops a deploy from replacing a frozen layer. The live guard checks for local changes only under `scripts/live`. It should cover all code that the deploy runs.
- **6.3 Dataset identity:** The dataset hash and its mismatch error exist, but only the rehearsal uses them. The live path should use the same check.

**Done when:**

- [ ] A plan with an unknown kind or field fails offline.
- [ ] Replacing a release needs an explicit option.
- [ ] A live run with the wrong dataset stops before the first paid call.

## Stage 7: Golden answers

**Outcome:** The golden answers match the questions as asked, and tied ranks have one correct order.

| Task | Old ID | What | Size | % done | Status | Depends on |
|---|---|---|---|---:|---|---|
| 7.1 | 6C | Keep one check text per question | S | 100% | Complete | 0.2 |
| 7.2 | 6D | Give every ranking a tie rule and test it | S | 50% | In progress | 0.2 |

- **7.1 Wording:** The golden key now copies each check text from `questions.yaml`, so one copy is left. Ryan saw all 12 differences and approved the change on 2026-12-21. Only the check texts changed. Every answer and every SQL statement in the key is the same as before. The current benchmark does not read the check text, so no score changed.
- **7.2 Ties:** Q1, both Q2 rankings, Q3, Q5 and the supply questions have no tie rule. No test covers a tie. A changed answer key changes scores, so do this between benchmark runs.

**Done when:**

- [ ] Each ranking question has a tie rule and a test with a real tie.
- [ ] The answer keys are rebuilt once, and any changed value is listed in the change.

## Stage 8: One copy of each reader and rule

**Outcome:** Each file format and each shared rule has one implementation.

These tasks are small gains. Start one when its condition is met, or when other work touches the same code.

| Task | Old ID | What | Size | % done | Status | Start when |
|---|---|---|---|---:|---|---|
| 8.1 | T2 | Merge the three manifest types | L | 0% | Pending | The loader and the compiler need the same schema change |
| 8.2 | T4 | One reader for question files | M | 60% | In progress | A question field changes |
| 8.3 | T5 | Validate Neo4j tool requests with typed models | S | 0% | Pending | The service gets another outside caller |
| 8.4 | T5 | One set of metric filters for both arms | M | 50% | In progress | A filter is added, dropped or changed |
| 8.5 | D7 | Share the parity logic between the two layers | M | 0% | Pending | A parity rule changes |
| 8.6 | D10 | One preflight for all live scripts | M | 60% | In progress | Another live script copies a guard |

- **8.1 Manifests:** Three modules describe the same tables with different classes. Stage 1 only moves them. The copy in `check_questions.py` stays separate on purpose.
- **8.2 Questions:** Shared readers exist, but the Genie examples still use their own.
- **8.3 Tool requests:** Only the metric tool checks its input with Pydantic.
- **8.4 Metric filters:** Both arms use Pydantic, each with its own copy. The arms may not import each other, so the shared part belongs in `pharma_contracts`.
- **8.5 Parity:** The metric SQL builder exists twice.
- **8.6 Preflight:** Most live scripts already share one guard.

**Done when:**

- [ ] The second copy is deleted in the same change that adds the shared one.

## What can run in parallel

The layout work is a chain, because each stage changes imports across the repo. The safety and data work touches other files and can run beside it.

| Wave | Track A: layout | Track B: safety and data | Track C: docs and cleanup |
|---:|---|---|---|
| 1 | 0.4 and 0.5 | 5.5, 5.6 | 0.6 |
| 2 | 1.1, then 1.2 | 5.1, 5.2, 5.3, 5.4 | 0.3, then 0.7 |
| 3 | 1.3, then 1.4 and 1.6 | 7.2, 3.1 | 0.8 |
| 4 | 2.1 to 2.7 | 1.5, 6.1, then 6.2 | Diagram updates |
| 5 | 3.2, then 3.3 | 4.1, 4.2, then 4.3 | 3.4 |
| 6 | 3.5 | 6.3 | Stage 8 tasks whose condition is met |

Task 4.4 is not in a wave, because it is blocked. The rest of stage 0 does not hold up stage 1.

**Rules that keep parallel work safe:**

- **One layout stage at a time:** Two wide moves at once would conflict in almost every import.
- **Two builders and one reviewer:** One builder takes track A. The other takes track B and picks up track C between tasks. The reviewer owns the merge.
- **One owner per file in each wave:** A task that needs another builder's file waits for the next wave.
- **Land small changes before a wide move:** Finish the stage 5 tasks before 1.3 starts, because both touch `pharma_infra`.
- **Merge order:** The layout change lands last in its wave. The other branches then rebase once.
- **Pure moves and logic changes stay apart:** A move is reviewed by the checks. A logic change is reviewed by a person.
- **Keep clear of the live run:** Tasks 2.1 and 4.1 wait until the Azure Q1 run is finished. They move the files that it uses.

## Live work outside this plan

The live comparison of question Q1 is separate from the refactoring, but it uses the same files. Its tracker was deleted with `replacement-project/`, so the open items are kept here. The full text stays in git: `git show 8267b0a9:replacement-project/next-assignements/README.md`.

| Item | What | Status |
|---|---|---|
| R8 | Prepare Azure Databricks for the run | Waiting for Ryan's release |
| R11 | Ask Q1 live on Azure | After R8 |
| R13 | Score and compare the platforms | After R11 and R12 |
| R14 | Tidy small code issues and remove temporary access | Pending |
| R2, R3, R4, R9, R12 | The Snowflake half | Paused until Ryan sets priorities |

R13 needs the paused Snowflake run. Decide whether to score Azure alone while Snowflake waits.

## Operator steps that still apply

| Job | Where the steps are |
|---|---|
| Offline checks before a live step | [running-tests.md](runbooks/running-tests.md) |
| Create, check and rebuild the Aura instances | [neo4j-aura.md](runbooks/neo4j-aura.md) |
| Redeploy the arm D layer on Databricks | [fabric-databricks.md](runbooks/fabric-databricks.md) |
| Redeploy the Snowflake layer | Below, until task 0.8 moves it |

- **Aura:** Never pause or delete an Aura instance. Set `PHARMA_NEO4J_INSTANCE` in the shell, never in `.env`.
- **Arm D:** The live layer differed from the committed one when the old runbook was written on 2026-12-17. Check the hash before the next scored run. Suspend the Fabric capacity afterward, because it bills by the hour.
- **Batch tag:** There is no written procedure for a new batch tag. Agree on the name and the commit first.

**Snowflake redeploy, paused:** Use the catalog file that is already frozen. Do not create a new one, because an earlier deploy changed the comments that it records. Do not touch the `NEO4J_FIELD_SEMANTIC_PHARMA` database. The first command stops before any live change. The second deploys, runs the preflight and takes the fingerprints. If a deploy fails partway, run it again before anything else.

```bash
uv run python scripts/dev/snowflake_redeploy.py --catalog <FROZEN_CATALOG_FILE> < /dev/null
uv run python scripts/dev/snowflake_redeploy.py --catalog <FROZEN_CATALOG_FILE> --live < /dev/null
```

## Better planning and cleanup

### Planning

- **One plan, in git:** Status was spread over this file, the refactoring plan, the tracker and `snowflake.md`, and each one went stale at a different time. Keep the tables on this page as the only status and commit them with the code.
- **Update status in the same change as the work:** The change that finishes a task also edits its row. A task is complete only when its row links to a commit or a test.
- **Check the plan against the code at each stage start:** This rewrite found three old tasks already done by replacement and one whose target had been deleted.
- **Give every deferred task a start condition:** A task without one is either scheduled or dropped. Stage 8 follows this rule.
- **Keep decisions apart from tasks:** The decision table shows what waits for Ryan. Builders can then see what is free to start.
- **Merge at the end of each stage:** The current branch is 187 commits ahead of `next`. Shorter branches make review and rollback easier.

### Cleanup

- **Clean up when a stage ends:** Delete its merged branches and worktrees, run the dead-code scan and rerun the size numbers.
- **Let tests catch stale docs:** Task 0.7 checks the commands. The same test can check that linked files and headings exist.
- **Delete the user of a file with the file:** The `replacement-project/` cleanup first removed a script and left its test failing. Search for the path before deleting it.
- **Archive finished plans in one place:** `docs/plans/` mixes active, paused and cancelled plans. `snowflake.md` is 136 KB at the repo root. Move finished history to one archive folder.
- **Clear the sibling folders:** Seven `semantic-pharma-*` folders and `semantic-benchmark-results` sit beside the repo, in addition to the two task worktrees. Check each one for unique content, then archive or delete it.
- **Drop old round names:** Names such as `aura-b2.id` and `b3-live.env` outlived the rounds they came from. Name files by purpose.
- **Keep the scripts that make docs:** The diagram generator is only in `runs-local/docs-backup-2026-12-21/`, which git ignores. Move it to `scripts/dev/`, because the diagrams are now in git.

## Decisions already made

| Decision | Reason | Dropped alternative |
|---|---|---|
| Split `pharma_eval` into subpackages | They give the same import rules with far fewer renamed paths | Four new top-level packages |
| No re-export shims | A shim in the semantic layer would itself import upward | Moving files gradually behind old names |
| Commands stay in their packages | Each one sits next to the code it runs | A top-level `cli` package |
| `pharma_infra` keeps its name | A rename touches many files and changes no behavior | `pharma_ops` |
| Snowflake code stays in `pharma_eval/sf` | The work is paused | Moving it now |
| The agent's SQL tool is the only table boundary on both platforms | Ryan accepted this on 2026-12-19 | Separate grant audits and exception rows |
| The check text in `questions.yaml` is the real one | It holds the later, more detailed grading rules | The shorter text in `golden/checks.py` |
| The two unmatched task branches are deleted | Their work served the dropped grant audits and exception rows | Reviewing or keeping them |
| The Codex and MCP config files stay local | The repo is public, and the files hold a real workspace address and laptop paths | Committing them |

## Deliberately not doing

- **Finished by replacement:** Old tasks 6A, 6B and 6E covered audit coverage, interrupted runs and the resume budget. The new audit code, the budget ledger and the cumulative cap now do those jobs. Calls already in flight when the cap is reached can still overshoot it.
- **Dropped:** Old task 5D covered the JSONL run records. That code was deleted.
- **Waiting for Ryan:** Old items M-04, M-19, M-30 and M-41 stay parked. M-04 covers the SQL differences between Snowflake and Databricks, so keep those documented.
- **Deferred:** Replacing the SQL guard is a separate behavior change, listed before as D8. The same goes for an allowlist of SQL functions in place of the refused list. About 550 built-in functions still pass today.
- **Only when they block work:** Old cleanup items D1 to D6, D9 and D11 stay out, and so do the Genie follow-ups.
- **Only if useful later:** Package renames and the Snowflake move are under [Later](code-overview.md#later-only-if-it-proves-useful).
- **Unverified:** The Local Docker database id in `semantic/neo4j/README.md` has not been checked.
