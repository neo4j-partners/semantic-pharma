# Architecture refactor plan

**Make it easy to add an arm and run only the arms a user selects.** Keep the existing scheduler, budget checks, recovery and scoring. Build a shared way to describe arms, a builder for each arm and one command to plan and run a benchmark.

**Refactor in small steps.** Record the existing behavior first. Agree on [interfaces](#stage-1-contracts-and-clients) and publish shared tests before parallel work. Replace the boundaries in the [redesign checklist](target-architecture.md#what-to-redesign-completely) one at a time. Keep each old path until the replacement matches its recorded results.

The [target architecture](target-architecture.md) defines the modules and their interfaces. Keep task status here. Follow the [development workflow](development-workflow.md) for reviews and merges.

## What success looks like

An **arm** is one way to answer a question. A **warehouse** runs queries. A **source** supplies data. A **deployment target** is a system the pipeline prepares or verifies. For example, N uses Databricks as its warehouse and Neo4j for graph tools. A supply question can also use data from Fabric.

| User request | Expected result |
| --- | --- |
| Run N on Databricks for Q1 and Q2 in two sections | Preview four jobs. Run exactly those four before retries. Open Neo4j for N. Charge nothing for W. |
| Run W and N on the same questions and sections | Preview eight jobs. Report each arm separately. Compare only matching results under an approved comparison rule. |
| Run W alone | Use the chosen warehouse and its mandatory checks. Skip Neo4j, Genie and the Snowflake layer reader. |
| Run N on Snowflake, repeat an arm or give an empty list | Explain the error and show valid choices before opening a connection. |
| Resume a W run with W and K | Reject the changed selection. Start a new run for W and K. |
| Add a new prompt variant X | Register X and its builder. Run X alone and beside W. The scheduler, gateway and core scorer stay unchanged. |
| Add a warehouse | An independent agent registers a fake warehouse, deploys test data, runs W and K, scores both and replays the results offline. The planner, scheduler and core grader stay unchanged. |
| Add a data source | Register a deployment adapter and its dependencies. Reuse the same planner and release format. Existing arms stay unchanged. |
| Run against a missing or changed layer | Stop before the first model call. Name the dependency that needs attention. The benchmark makes no deployment changes. |

## Stages at a glance

**Deliver selectable arms first.** Prove the full path from preview to replay before moving the warehouse clients. Then build the clients, knowledge layers and deployment adapters in parallel. Each target advances when its own dependencies pass.

Task IDs stay stable for existing references. The stage headings give the order of work. The [supporting tasks](#supporting-tasks) keep their original numbers.

**How to read the size and progress columns:**

- **T-shirt size:** XS is a small edit. S covers a few files. M spans a module and its tests. L spans several modules. The sizes are estimates, so recheck them when work starts.
- **Split tasks:** A task of size L or larger is split before work starts. Each part keeps the original ID and adds a number, such as 2.0-1 and 2.0-2. The original ID on its own means all of its parts.
- **Tasks inside another task:** Tasks 4.2, 4.3, 4.4, 6.1, 6.2 and 6.3 are built as part of a D task. Each has its own row and size, and the size of the D task leaves it out.
- **% complete:** A task at 0% has not started, and 10% means that work has begun. It reaches 90% when it is built and in review, and 100% when it is merged. Supporting tasks can start above 0%, because some of their behavior already existed.
- **Stage figures:** The size column counts the tasks of each size. The percentage is the average of those tasks, weighted by size. XS counts as 1, S as 3 and M as 4. [Remove the old assumptions](#remove-the-old-assumptions) and the supporting tasks have their own tables and are left out of these figures.

| Milestone | T-shirt size | % complete | Deliverable | Starts after | Status |
| --- | --- | ---: | --- | --- | --- |
| [0. Capture current behavior](#stage-0-capture-current-behavior) | 1 XS, 3 S, 2 M | 98% | Recorded results and a repeatable test for every arm selection | Ready now | In progress |
| [1. Agree on interfaces](#stage-1-contracts-and-clients) | 7 M | 3% | Shared types, test doubles and tests for each boundary. The benchmark interfaces come first. | Baseline recorded | In progress |
| [2A. Run selected arms offline](#2a-run-selected-arms-offline) | 2 S, 6 M | 0% | One command takes W, K or both through scoring and replay. A new test arm runs alone. | Benchmark interfaces ready in 2.0 | Pending |
| [2B. Add the D, N and G arms](#2b-add-the-d-n-and-g-arms) | 5 M | 0% | Each arm runs alone or beside the others with today's checks | 2A passes | Pending |
| [2C. Connect both platforms](#2c-connect-both-platforms) | 1 S, 3 M | 0% | Databricks and Snowflake pass the same offline tests | 2B and 1.3a | Pending |
| [3. Knowledge and deployment](#stage-3-knowledge-and-deployment) | 19 M | 0% | Independent builds and verified releases for each selected target | 2B and the relevant interfaces. Can overlap 2C. | Pending |
| [4. Live execution](#stage-4-live-execution) | 4 M | 0% | Readiness, recovery and cost checks pass in simulation. The plan has no paid run. | Selected client and release available for integration | Pending |
| [5. Cleanup](#stage-5-cleanup) | 1 XS, 3 S, 11 M | 0% | Installed commands work and reports match the baseline | Replacement passes offline for the affected path | Pending |

**Status as of 2026-12-22.** The [review of `9b10972f`](target-architecture.md#what-was-verified) checked all 126 platform and arm combinations. All 28 focused offline tests passed. The [proposed command](target-architecture.md#how-a-run-should-work) and new interfaces still need implementation. The [existing demo and live Q1 check](../runbooks/run-eval.md) stay available.

**Keep Snowflake live operations paused.** Develop both warehouse implementations now with recordings and fake services. This includes the Snowflake client, compiler, S builder, adapter and scripts. Keep the existing commands working. Record offline results separately from live verification.

![One deployment pipeline connects four targets to benchmark execution through verified releases](diagrams/target-modules.svg)

## Open questions

**One question is still open.** The [decisions table](#decisions-already-made) records the answers to the others.

| No. | Decision still needed | Working default | When to confirm |
| --- | --- | --- | --- |
| 2 | Which resources should Azure Q1 use? | Use a clean worktree at `azure-q1-baseline-v1`. Record the full commit ID, dependency lock, configuration, data and release versions. Protect the resources during the run. | Before [R8 and R11](#live-work-outside-this-plan) |

## Stage 0: Capture current behavior

**Protect existing results before moving code.** The test owner records the inputs and expected outputs. The reviewer reproduces them offline. Keep credentials and private answers out of public fixtures.

| Task | T-shirt size | % complete | Work | Done when |
| --- | --- | ---: | --- | --- |
| 0.11 | XS | 100% | Include the plan, target architecture, development workflow and module diagram in the baseline commit. | A fresh clone contains all four files and the links between them work. |
| 0.13 | S | 100% | Switch task PRs to `replacement/langgraph-mlflow`. Verify its GitHub rules, Sandwright profile and [CI checks](development-workflow.md#checks). Keep the old branch intact for the inventory. | A test PR targets the working branch. A failed partition, audit or required review blocks the aggregate. An allowed package addition passes with independent review. A mixed dependency change still needs maintainer approval. |
| 0.14 | S | 100% | Create the annotated tag `azure-q1-baseline-v1` once 0.11 and 0.13 pass and the baseline is reviewed. Record the commit SHA, lockfile, configuration and evidence references. | A separate clean worktree resolves the same commit and runs the [offline Q1 rehearsal](#offline-q1-rehearsal). Keep live approval separate. |
| 0.9 | M | 100% | Save the schedule, manifest digest, prompt and tool order, attempt records, costs and scores from current fixtures. Include a paused section. | A second run gives the same schedule and scores. A paused run resumes without repeating finished work. |
| 0.10 | S | 100% | Turn the [selection check](target-architecture.md#what-was-verified) into an automated test. Try all 63 nonempty subsets of the six current arms on each warehouse. | Databricks accepts 31 subsets of W, K, D, N and G. Snowflake accepts 7 subsets of W, K and S. The other 88 combinations fail. Each valid schedule contains exactly the requested jobs. |
| 3.1 | M | 90% | Save the complete report for recorded runs before editing reporting code. | The reviewer can compare every field, including missing scores, omitted comparisons and unknown costs. |

**Status by task:**

- **0.9 is complete.** The [baseline test](../../tests/pharma_eval/replacement/baseline/test_baseline.py) compares a fresh offline run with the recorded schedule, manifest digest, prompts, tool order, attempts, costs and scores. It includes a paused section that resumes. The one-run pilot path in `rehearsal.publish` has no baseline. Rebuild the recording with `uv run python -m tests.pharma_eval.replacement.baseline.record`. Give the reason in the PR and read the whole diff, because a new recording can hide a mistake.
- **0.10 is complete.** The [selection test](../../tests/pharma_eval/replacement/experiment/test_selection.py) tries all 126 combinations. Databricks accepts 31, Snowflake accepts 7 and the other 88 fail. Each valid schedule holds exactly the requested jobs. The test covers the manifest and the schedule. Stage 2A proves that the runner executes the same jobs.
- **0.11 is complete.** A fresh clone at `c58d06d7` contains all four files, and every link between them works.
- **0.13 is complete.** GitHub [ruleset 30272891](https://github.com/neo4j-partners/semantic-pharma/rules/30272891) requires a PR and `Offline checks` on the working branch. Sandwright uses the same base. The [hosted run](https://github.com/neo4j-partners/semantic-pharma/actions/runs/51212847154) after PR 82 merged, at `c58d06d7`, passed all nine jobs and 5,765 tests. [PR 83](https://github.com/neo4j-partners/semantic-pharma/pull/83) added a failing test and a mixed dependency change. Its [run](https://github.com/neo4j-partners/semantic-pharma/actions/runs/51214478859) failed the data tests, the configuration review and `Offline checks`, and GitHub blocked the merge. [PR 84](https://github.com/neo4j-partners/semantic-pharma/pull/84) added an allowed package. Its [run](https://github.com/neo4j-partners/semantic-pharma/actions/runs/51214488885) passed all nine jobs, and GitHub allowed the merge. Both PRs are closed unmerged. No test PR made the audit job fail. `Offline checks` requires that job in the same way as the others.
- **0.14 is complete.** The tag [`azure-q1-baseline-v1`](https://github.com/neo4j-partners/semantic-pharma/releases/tag/azure-q1-baseline-v1) points to `c58d06d7c0f6e25b5566a9291733d28c7701f77b`. The tag message records the hashes of the lockfile and configuration, the review and the CI links. The [rehearsal](#offline-q1-rehearsal) passed in a separate clean worktree at that commit, and the [results](#rehearsal-results) are below. The tag approves no live run.

Start with the existing [schedule tests](../../tests/pharma_eval/replacement/experiment/test_experiment.py), [mixed-arm setup](../../tests/pharma_eval/replacement/test_candidate.py) and [pause, resume and replay test](../../tests/pharma_eval/replacement/rehearsal/test_section_cli.py). Keep the six-arm test as a regression check. Add a test for each new supported combination as the list grows.

### Offline Q1 rehearsal

Task 0.14 runs these three parts in order from a clean worktree at the tag. They need no login and make no paid call. Choose output folders outside the worktree that do not exist yet. Their parent folder must exist.

1. **Q1 tests:** The tests run Q1 on simulated services.
2. **Q1 data check:** The commands generate the dataset with seed 42, freeze the four Q1 tables and verify them. Record the slice digest and the four table hashes for R8 and R11.
3. **Offline demo:** The commands run once, then pause, resume and replay a section. The demo uses made-up questions, so it checks the run process only.

```bash
timeout 900 uv run pytest tests/pharma_eval/test_q1_slice.py tests/pharma_eval/replacement/test_live_q1.py tests/pharma_eval/replacement/test_live_q1_backends.py tests/pharma_eval/replacement/test_candidate_live.py tests/pharma_eval/replacement/gateway/test_q1.py < /dev/null

timeout 900 uv run pharma-data generate --seed 42 --out <DATA_FOLDER> < /dev/null
timeout 900 uv run python -m pharma_eval.q1_slice freeze --data <DATA_FOLDER> --out <SLICE_FOLDER> < /dev/null
timeout 900 uv run python -m pharma_eval.q1_slice verify <SLICE_FOLDER> < /dev/null

timeout 900 uv run pharma-candidate --output-dir <RUN_FOLDER> < /dev/null
timeout 900 uv run pharma-candidate --output-dir <SECTION_FOLDER> --section init < /dev/null
timeout 900 uv run pharma-candidate --output-dir <SECTION_FOLDER> --section resume < /dev/null
timeout 900 uv run pharma-candidate --output-dir <SECTION_FOLDER> --section replay < /dev/null
```

**Every command must exit 0.** The section commands can exit 0 with a wrong answer, so check their output too. The single run must print `"strict": 1`. The `init` step must print `"status": "paused"`. The `resume` and `replay` steps must print `"status": "complete"`. This shows that the section finished. It does not check its answers.

#### Rehearsal results

The rehearsal ran once at the tag on 2026-12-22. All 130 Q1 tests passed. Every command exited 0 and printed the required output, and the billed cost was zero. R8 and R11 compare their data with these values:

| Item | Rows | SHA-256 |
| --- | ---: | --- |
| Q1 slice digest | | `fbbfff62b33bbcdc55f519a13b147c9cc272af563cb7c03fa7f99d36656bea1b` |
| `pharma_demo.raw_3p.rxt_wkly` | 259,059 | `56de0a589bfe0d4dfe991afcb617074b1dc3b6caaa42ce787d2349854770aee3` |
| `pharma_demo.biz.mkt_def_driver` | 12 | `417a9aab67e689eda13c93d514c16b0b703124a8a16cdc3eccacc1d98bd6e1ce` |
| `pharma_demo.core.product` | 12 | `4454fe81f62dcd7ce6f202f55f9b520baea380f130c77e4836fb0e559e377579` |
| `pharma_demo.ref.chnl` | 6 | `0b0d9293d3737ae2237f31c2a4c6f4f675249fe77e212a24b5247f724d517c29` |

The freeze and verify steps agree on these values. No earlier slice was available for comparison.

## Stage 1: Contracts and clients

**Design each interface with its callers (1.0).** Name the owner, write the exact Python signature and show one successful call, an empty result and a failure where applicable. Specify who opens and closes resources and which fields must survive replay. Use typed records for data and a small function or protocol for behavior.

**Publish the benchmark interfaces first.** Stage 2A needs arm and warehouse definitions, public plans, builders, execution, evidence and history checks. Agree on the read-only checks before 2B. Review each remaining interface before its first implementation.

**Read these two figures per interface.** The size covers the design, fake and shared tests. The work belongs to the stage 1 tasks and to later tasks, so the stage figures leave it out.

| Interface and proposed path under `src/` | T-shirt size | % complete | Owner | Shared test |
| --- | --- | ---: | --- | --- |
| `ArmSpec` in `pharma_eval/contracts/arms.py` | S | 10% | Benchmark interface owner | One definition lists required warehouse capabilities, services, ordered tools, access rules and limits on parallel work. The planner, gateway and manifest accept the same IDs. An unregistered ID fails before setup. |
| Warehouse registration in `pharma_eval/contracts/warehouses.py` | S | 10% | Platform interface owner | Declare capabilities and supported tools as data. Command setup binds clients, readiness and history checks. A compatible warehouse can reuse W and K without editing either arm. |
| `Phase` and `Manifest` in `pharma_eval/cases/plan.py` | M | 10% | Planner owner | The same inputs and seed give the same schedule. A changed selection changes the manifest digest. A manifest in any other format version is rejected. |
| `ArmBuilder` in `pharma_eval/agent/arms/base.py` | M | 10% | Agent owner | Each arm and role gets the right prompt, identity and ordered tools. A builder receives only the service clients its `ArmSpec` names. A request for any other client fails, including deployment clients and database drivers. Building the inputs makes no network call. |
| `Execute` in `pharma_eval/bench/execution.py` | M | 10% | Runner owner | Each dispatch returns a receipt for the same attempt. An uncertain charge stops further work for reconciliation. |
| Evidence records in `pharma_eval/contracts/evidence.py` | M | 10% | Evidence owner | Save identity, call order and statement IDs. Keep missing evidence distinct from a successful empty result. |
| History checks in `pharma_eval/scoring/history/base.py` | M | 10% | Scoring owner | Check the whole schedule. Flag missing or ambiguous queries before publishing scores. |
| `SqlBackend` in `pharma_clients/sql/backend.py` | M | 10% | SQL interface owner | Bind parameters separately. Limit three ordered rows to two and flag truncation. Distinguish empty results, timeouts and failures. Keep statement IDs when supplied. |
| `CatalogReader` and `KnowledgeBundle` in `pharma_semantic/shared/` | M | 0% | Knowledge owner | One frozen catalog and set of curated definitions reproduce the same logical IDs. Ambiguous names and mixed input versions fail. |
| `LayerArtifact` in `pharma_contracts/deployment.py` | S | 10% | Compiler owners | Each target identifies its own output, required inputs and supported tools. A compiled artifact alone cannot mark a target ready. |
| `DeploymentTarget` in `pharma_infra/deploy/base.py` | M | 10% | Deployment owner | Plan offline, apply only the approved steps and verify each target. Check every plan against a strict schema and a fixed list of step types before any step runs. Reject cycles, unknown steps, unknown fields and missing prerequisites. |
| Requirements and `VerifiedRelease` in `pharma_contracts/deployment.py` | M | 10% | Release owner | Record the target, environment, dataset and independently versioned artifacts. Reject incompatible inputs across targets. An unrelated artifact change leaves selected dependencies valid. |
| `ReadinessCheck` in `pharma_eval/cli/readiness.py` | M | 0% | Runner owner | Use benchmark roles to check current state before execution and resume. A missing mask, denied read or timeout blocks dispatch even with a verified release. |
| Shared ledger in `pharma_budget/ledger.py` | M | 0% | Budget owner | Setup and execution share one ledger. Track each billable operation once. An unresolved charge survives a restart and blocks both callers. |

**Settle these four points in the signatures.** Each one is missing from today's types.

- **Arm IDs:** `Arm` is a [fixed list of six letters](../../src/pharma_eval/tool_context.py#L16) today. Make it a string that must exist in the arm registry. Save the definition of each selected arm in the manifest. A saved run can then replay after its arm changes or leaves the registry.
- **Version the manifest.** Give the new format a version number and reject every other version. Record only selected dependencies. Stage 2 uses existing [layer and graph digests](../../src/pharma_eval/experiment.py#L115) where needed. D5 adds the exact release reference and the required artifact versions for each target. Report unused services separately so registering another target leaves saved runs unchanged.
- **Check before a run.** Keep the [role checks](../../src/pharma_eval/tools/preflight.py#L13) independent of deployment. Use a release for build facts. Verify current access, governance, dataset, target identity and required services directly. Stop on an unknown or failed required check.
- **Limit paid runs.** Keep [one job at a time](../../src/pharma_eval/benchmark.py#L769) and the same attempt ceiling across arms in a section. The [ledger](../../src/pharma_eval/budget.py#L138) allows one open charge. Define how to account for each operation in [stage 4](#stage-4-live-execution). Arm-specific parallel limits apply to unpaid runs.

**Reuse existing behavior.** Keep [agent SQL](../../src/pharma_eval/warehouse/sql.py#L71) separate from bulk loading. Keep [dispatch and receipt](../../src/pharma_eval/benchmark.py#L451) and the existing Neo4j graph interface. Review changes to result types, scoring rules and saved formats separately from file moves.

**Publish the shared records first.** Keep behavior out of the record definitions. Then publish the test doubles below independently.

| Task | T-shirt size | % complete | Work | Done when |
| --- | --- | ---: | --- | --- |
| 1.0-1 | M | 10% | Design the benchmark interfaces that 2A needs with their callers, as described at the start of this stage. Finish before 2.0-1. | Each of these interfaces has an owner, an exact Python signature and examples of success, an empty result and a failure. |
| 1.0-2 | M | 10% | Design the remaining interfaces the same way. Finish the SQL interface before 1.3a-2, the deployment interfaces before 1.7 and each other interface before its first implementation. | The same evidence exists for every remaining interface. |
| 2.0-1 | M | 0% | Publish the public records, warehouse capabilities and builder signature. Keep registration in one place. Update package discovery and import rules for every new module. | The records hold no behavior. An unregistered arm or warehouse fails before setup. |
| 2.0-2 | M | 0% | After 2.0-1, publish the fake builder, recorded evidence and test helpers. | The shared tests for the benchmark interfaces pass against the fakes. |
| 1.3a-1 | M | 0% | Move only the shared types the SQL clients need into `pharma_contracts`. | The new package imports no cloud SDK. |
| 1.3a-2 | M | 0% | After 1.3a-1, extract the SQL interface, errors and common driver code into `pharma_clients/sql/`. Supply a fake warehouse and shared tests in `tests/contracts/`. | The shared SQL tests pass against the fake warehouse. Cloud SDK imports stay inside the platform implementations. |
| 1.7 | M | 0% | Supply a fake target, an incomplete release and a verified release for deployment. | Tests cover a missing dependency, a changed target and a failed deployment without cloud access. One failed target leaves the other releases valid. |

**Ready for parallel work:** An independent reviewer runs each suite against its fake, then breaks one behavior and confirms the right test fails. Publish the reviewed revision and exact test names in both task briefs.

## What can run in parallel

**Use one local runner.** Start with two builders and one separate agent on this laptop for expensive checks. Builders run focused tests. The runner queues wider checks one at a time and records the revision, command, peak memory and result. CI runs the full suite. After 2B, try a third local builder on an independent module only if memory pressure stays low. Keep the same runner and serialize expensive checks. If memory pressure rises, return to two builders and queue the remaining task.

**Give each file one owner.** Assign separate worktrees from the same reviewed revision. The interface owner handles shared types, registration, common tests, package configuration and the plan. Each builder owns its implementation and tests. An independent reviewer checks the combined result.

| After | Agent A | Agent B | Shared check |
| --- | --- | --- | --- |
| 2.0 | Planner and public cases under `pharma_eval/cases/` | W and K builders under `pharma_eval/agent/arms/` | Match every planned arm to exactly one builder. |
| Public plans and example receipts | Runner under `pharma_eval/bench/` | Private grading and replay under `pharma_eval/scoring/` | Replay the same saved attempts and compare the report with 3.1. |
| 2B and 1.3a | Databricks client under `pharma_clients/databricks/` | Snowflake client under `pharma_clients/snowflake/` | Run the same SQL tests against each client with recorded driver responses. |
| 2B and K1 | Databricks compiler and Genie output | Neo4j graph compiler | Assign Snowflake D3 to the next available builder. Use the same frozen inputs and compare tool results by logical ID. |
| 2B and 1.7 | Databricks and Fabric adapters | Snowflake adapter | Assign Neo4j to the next available builder. Test each adapter with simulated services. The interface owner wires registration. |

**Resolve shared changes once.** Send the interface owner a failing example. Update the contract, fake, tests and task briefs together. Restart only the affected tasks from the new revision. Assign edits to old shared files such as `experiment.py` and `warehouse/sql.py` to one integrator.

## Stage 2: Split pharma_eval

### 2A. Run selected arms offline

**Deliver one complete run early.** Start after 2.0. Use the existing [SQL interface](../../src/pharma_eval/warehouse/sql.py#L71), a fake warehouse and a simulated model for the first end-to-end test. This work can finish before 1.3a moves the SQL code. Keep the existing `pharma-candidate` command separate.

**First acceptance test.** Preview W and K on Databricks for Q1 and Q2 in one section. Expect four jobs and zero connections. Run the same request offline. The executed jobs must match the preview. See the [proposed command](target-architecture.md#how-a-run-should-work).

| Task | T-shirt size | % complete | Work | Done when |
| --- | --- | ---: | --- | --- |
| 2.3 | M | 0% | Use one planner for preview and execution. Validate one warehouse, an explicit list of unique arms, questions, sections, limits and seed. | Preview lists jobs and required services without opening connections. Invalid inputs fail before setup. |
| 2.1a | M | 0% | Create W and K builders. In `agent/arms/base.py`, pass each builder only the service clients its `ArmSpec` names. | W and K use the same base tools. Only K gets the written knowledge. A builder that asks for an unlisted client fails before setup. |
| 2.5a-1 | M | 0% | Save the selection, data, code, model, prompts, tools, policies and budgets in the new manifest format before dispatch. | A W manifest holds no graph digest. A manifest in any other format version is rejected. |
| 2.5a-2 | M | 0% | After 2.5a-1, connect the command to [the section runner](../../src/pharma_eval/benchmark.py#L741). Show unused services in the preview. | W alone, K alone and W/K run end to end. Retries, spending limits and checkpoints still belong to the scheduler. |
| 2.4-1 | M | 0% | Separate public questions from answer keys and private datasets. | The planner and the agent load the public questions without the answer keys. |
| 2.4-2 | M | 0% | After 2.4-1, give scoring the saved evidence and the approved comparison rules. | Reports show planned, completed, failed and unscored jobs, costs and sample sizes per selected arm. A single arm gets its own report. |
| 2.6 | S | 0% | Test the boundaries with forbidden imports and a unique test answer. | The agent, public cases and scheduler cannot import scoring or golden answers. The test key stays out of prompts, tools and blind extraction. |
| 2.8 | S | 0% | Add a test-only arm X with a shorter prompt and W's tools. Keep X out of the production list. | X, W/X and W each run. Only X receives the new prompt, and W's results stay unchanged. |

**Keep execution and comparison separate.** A comparison can use only eligible results from matching questions. Give a reason for each omitted pair. Preserve the existing statistical correction and Genie's separate sample rule. Never schedule another arm to complete a comparison.

**Finish 2A when** W, K, W/K, X and W/X pass offline from preview through replay. An independent reviewer verifies that adding X required no change to scheduling, gateway validation logic or scoring.

### 2B. Add the D, N and G arms

**Complete the Databricks arm list.** Use the same command, scheduler and grader as 2A. Wrap the [governance check](../../src/pharma_eval/tools/preflight.py#L13), [graph snapshot](../../src/pharma_semantic/neo4j/snapshot.py#L93) and [Genie space check](../../src/pharma_semantic/databricks/genie_check.py#L129) in the read-only interface. D5 adds release comparisons to these checks.

| Task | T-shirt size | % complete | Work | Done when |
| --- | --- | ---: | --- | --- |
| 2.1b | M | 0% | Add D, N and G builders. Require an access rule, audit evidence and a rule for hiding identifying names from the extractor before adding a new tool. | Each builder gets only the tools and services its `ArmSpec` names. A new tool has all three rules before it is registered. |
| 2.2-1 | M | 0% | Move the Databricks tool logic for D into `pharma_eval/agent/tools`. Share common tool logic below the platform modules. | D's tools give the recorded results. The semantic layer holds no agent tool code for Databricks. |
| 2.2-2 | M | 0% | Move the Neo4j tool logic for N. Resolve the `pharma-neo` tool command before moving its `NeoTools` dependency. | N's tools give the recorded results. The semantic layer imports nothing from evaluation. |
| 2.5b | M | 0% | Open services only for selected arms and close them on success or failure. N needs the graph. G needs a Genie space and runs one job at a time. | A W-only run succeeds with every optional service factory set to fail if called. |
| 2.9 | M | 0% | Interrupt a section and resume it. Reject changed arms, questions, data or policies before dispatch. | Saved evidence replays without new inference. Incomplete runs stay visibly incomplete. |

**Finish 2B when** the selection, resume and new-arm rows in the [success cases](#what-success-looks-like) pass using recorded responses. Each Databricks arm runs alone. Mixed runs use only the selected services.

### 2C. Connect both platforms

**Start the clients offline after 1.3a and 2B.** Give the runner a public identity. Resolve each user's credentials inside the appropriate client. Keep deployment sessions separate from benchmark sessions.

| Task | T-shirt size | % complete | Work | Done when |
| --- | --- | ---: | --- | --- |
| 1.3b | M | 0% | Build the Databricks client. Keep sessions separate by principal and thread. | Tests verify parameter binding, timeouts and connection cleanup. The [access checks for every role](../../src/pharma_eval/tools/preflight.py#L13) still run, including for a Genie-only run. |
| 1.3c | M | 0% | Build the Snowflake client. Keep S on its own reader session. W and K use the base session. Use recordings and fake connections throughout. | Tests verify parameter conversion, statement IDs and cleanup after a lost reply. |
| 2.1d | S | 0% | Add the S builder with its own reader session after 1.3c. | S runs offline on Snowflake with its reader isolated from the base session. |
| 1.3d | M | 0% | Run every finished client through the shared SQL suite. Test each platform's history checks with recorded evidence, including overlapping sessions and missing time windows. | Every client passes the same suite. Neither client imports the other. |

**Finish each client independently.** Verify W and K on that warehouse with recorded responses. Run S on Snowflake with the reader isolated. Run the original selection matrix after both clients pass. Record completion of each client separately so the first can enter stage 4.

### Remove the old assumptions

**Finish each change before the milestone in the last column.** Each owner adds a failing test first. The reviewer checks the replacement and confirms the old path is gone.

| Task | T-shirt size | % complete | Owner | Work | Finish before |
| --- | --- | ---: | --- | --- | --- |
| 2.10-1 | M | 0% | Arm owner | Replace repeated arm lists in the gateway and scheduler. Read limits and tool behavior from the selected definitions. | 2A closes |
| 2.10-2 | M | 0% | Arm owner | Replace repeated arm lists in the history checks and reporting. Save the evidence rules with each run so replay applies the same rules. Test the full report for X. | 2A closes |
| 2.11-1 | M | 0% | Platform owners | Replace Databricks text substitutions with explicit platform prompt sections and logical table mappings. Preserve current prompt text. | Each platform's client finishes 2C |
| 2.11-2 | S | 0% | Platform owners | Test each compiler in isolation as part of K2 and D3-1. | That platform's compiler task finishes |
| 2.12-1 | M | 0% | Runner owner | Move demo setup, pilot restrictions and command coordination to separate entry points under `pharma_eval/cli/`. | 2B closes |
| 2.12-2 | M | 0% | Runner owner | Keep the scheduler independent of MLflow setup, answer keys and platform SDKs. | 2B closes |
| 2.13-1 | M | 0% | Scoring owner | Convert framework messages to evidence in `pharma_eval/adapters/`. Keep the scoring calculation independent of MLflow. | 2B closes |
| 2.13-2 | M | 0% | Scoring owner | Check access policy independently of the tools that executed each request. | 2B closes |
| 1.3e-1 | M | 0% | Databricks client owner | Move each remaining client dependency needed by Azure setup or the Fabric loader. Keep role checks, session limits and file validation intact. | 4.1-1 and 4.2 |
| 1.3e-2 | M | 0% | Snowflake client owner | Move each remaining client dependency needed by Snowflake setup. Keep role checks, session limits and file validation intact. | 4.1-2 |
| 2.14 | M | 0% | Budget owner | Extract the shared ledger before moving Stage B. Preserve existing limits, outstanding charges and recovery behavior. Test that a pending charge blocks both callers. | The first 4.1 move |
| 2.15-1 | M | 0% | Client and setup owners | Map the [Azure](../../src/pharma_eval/warehouse/stage_b_azure.py#L53) imports. Extract slice records into contracts, and configuration and names into settings. | 2.15-2 |
| 2.15-2 | M | 0% | Client and setup owners | After 2.15-1, extract the Azure credential handling, errors and session helpers into clients, and data checks into the loader. | 4.1-1. Verify setup can use its new dependencies without loading evaluation. |
| 2.15-3 | M | 0% | Client and setup owners | After 2.15-2, map the [Snowflake](../../src/pharma_eval/warehouse/stage_b_snowflake.py#L48) imports. Extract them the same way and reuse the shared parts. | 4.1-2. Verify setup can use its new dependencies without loading evaluation. |

## Stage 3: Knowledge and deployment

**Deliver one usable target at a time.** Start with a warehouse and its base data. Add optional capabilities independently. A compiler can start from frozen inputs while the client owner works against recordings. Each adapter can use fake clients until its own client passes 2C.

### Knowledge layer work

**Make shared meaning testable.** Use the [current layer guide](../knowledge-layers.md) to capture today's behavior. Follow the [knowledge design](target-architecture.md#knowledge-layers) for new interfaces. K1 to K4 are part of the refactor. The Snowflake compiler is task D3-1. The optional trial can wait.

| Task | T-shirt size | % complete | Owner and work | Done when |
| --- | --- | ---: | --- | --- |
| K1 | M | 0% | Knowledge owner. Reuse [CatalogReader](../../src/pharma_semantic/neo4j/catalog.py#L28) and the manifest reader. Freeze the catalog, curated YAML, metric specs, certified SQL, references and as-of date. Give each object a stable ID. | Two builds agree on the input digest. A missing reference, duplicate ID or ambiguous alias fails before compilation. No warehouse data rows or private evaluation material enter the catalog. |
| K2-1 | M | 0% | Databricks owner, after K1. Build the Databricks output independently. Keep native SQL and naming maps explicit. | Build the output offline without importing another compiler. Check that changing a shared metric affects D. Flag conflicting definitions. |
| K2-2 | M | 0% | Neo4j owner, after K1. Build the Neo4j output independently. Keep native queries and naming maps explicit. | Build the output offline without importing another compiler. Check that changing a shared metric affects N. Flag conflicting definitions. |
| K3-1 | M | 0% | Independent test owner, after K2. Move the [existing D/N coverage checks](../../tests/pharma_semantic_databricks/knowledge_parity/test_item_parity.py) to a neutral suite. | Compare normalized IDs, values, policy outcomes and source provenance. A missing required fact blocks the affected comparison. A solo run stays available when its own requirements pass. |
| K3-2 | M | 0% | Independent test owner, after K3-1. Cover P1 through P8 with fixed requests, roles, expected facts and refusal cases. Add S after D3-1 where evidence exists. | Compare the same fields as K3-1 for every case from P1 through P8. A missing required fact blocks the affected comparison. List unsupported or unverified cases separately. |
| K4 | M | 0% | Release and runner owners. Record inputs, output digest, dependencies and verification evidence per artifact. Include only the data and features a run needs. | W needs no semantic build. K pins the approved prompt text. N checks the graph. A changed Genie configuration blocks G and leaves W, K and D usable. A stale graph blocks N alone. |

**Optional retrieval trial.** Start only when a separate catalog or search experiment is requested. Use the [graph comparison](../layer-design.md#refactor-recommendation) to design it. Test a metadata import and a retrieval change separately. Keep the current graph and word matcher as the baseline. Run the search variant as its own arm and compare recall, answer quality, latency and cost on fixed questions. Keep neocarta out of the required build.

**Documentation check.** After each platform migration, update [the current layer guide](../knowledge-layers.md), its diagram, commands, snapshot contents and verified coverage. Keep the neocarta report tied to the revision it reviewed. Document new experiments separately.

### One deployment pipeline

**Prepare once and benchmark many times.** Build [one deployment workflow](target-architecture.md#one-deployment-pipeline-for-all-sources) in `pharma_infra/deploy/`. The benchmark sends requirements as data. Deployment returns one release record for each target. Neither package imports the other.

**Track D2, K4, D4 and D5 per target and capability.** A Databricks W/K run needs its warehouse, required data sources and K text. It can proceed while Snowflake, Neo4j and Genie work is pending. K3 governs comparisons involving the relevant tools. Ownership checks apply to every resource a step can change.

**Test independent upgrades.** Save a W/K plan, change only the Genie configuration and publish a new warehouse release. Verify the original release record by digest. Compare current state with the artifacts that W/K used. W/K can resume. A G run pinned to the old configuration must stop.

| Task | T-shirt size | % complete | Depends on | Implementation | Acceptance test |
| --- | --- | ---: | --- | --- | --- |
| D1 | M | 0% | 1.7 | Resolve targets from a request or benchmark preview. Combine shared prerequisites and show why each step is needed. Check each plan's schema and step types in `pharma_infra/deploy/base.py`, as [6.1](#releases-and-dataset-identity) describes. | W/N prepares a warehouse once and adds the graph. Choosing a supply question follows the correct data path. Preview makes zero service calls. A plan with an unknown kind or field fails offline, before any step runs. |
| D2-1 | M | 0% | D1, applicable [ownership checks](#protect-shared-resources) and that adapter's [script prerequisites](#deployment-scripts-and-stage-b) | Move the code that applies the Databricks deploy plan into `pharma_infra/deploy/targets/`, as described below this table. | The `pharma-dbx` command behaves as before. The semantic package no longer applies a deploy plan. |
| D2-5 | M | 0% | D2-1 | Build the Databricks adapter on the moved code. Call typed loaders and compilers. Include 4.3. Check ownership before each update or delete, including teardown. | Missing or mismatched ownership stops writes. Databricks restores governance after reload. |
| D2-2 | M | 0% | Same as D2-1 | Add the Fabric adapter under the same rules as D2-5. Include 4.2. | Missing or mismatched ownership stops writes. Fabric verifies the SQL endpoint and federation. |
| D2-3 | M | 0% | Same as D2-1 | Add the Neo4j adapter under the same rules as D2-5. | Missing or mismatched ownership stops writes. Neo4j verifies the database ID before graph replacement. |
| D2-4 | M | 0% | Same as D2-1 | Add the Snowflake adapter under the same rules as D2-5. Include 4.4. | Missing or mismatched ownership stops writes. Snowflake uses its frozen catalog and loaded supply copy. |
| D3-1 | M | 0% | K1 and 1.3a | Move catalog mapping and compilation from `pharma_eval/sf` to `pharma_semantic/snowflake`. Move the Snowflake logic out of [shared/native.py](../../src/pharma_semantic/shared/native.py). Move fingerprints to `pharma_load`. Keep native SQL and naming maps explicit. | Build the output offline without importing another compiler. Compare recorded plans and snapshot hashes. Flag conflicting definitions. A Snowflake-only name change leaves D and N unchanged. Preserve existing `pharma-sf` behavior through its entry point. |
| D3-2 | M | 0% | D3-1, D2-4 and 1.3c | Move the remaining connections from `pharma_eval/sf` to `pharma_clients/snowflake` and the deployment checks to the target adapter. | Preserve existing `pharma-sf` behavior through its entry point. |
| D4-1 | M | 0% | The D2 parts, K4 and applicable ownership checks for this target. Snowflake also needs D3-2. | Apply the reviewed plan in dependency order. Read back each result. Enforce [6.2](#releases-and-dataset-identity). | Simulate a lost reply after a write. Block dependents until the state is checked again. A failed graph leaves the warehouse usable. A frozen resource requires the replace option and an authorized principal. |
| D4-2 | M | 0% | D4-1 | Publish verified artifacts in an immutable private release. | Withhold evidence for any artifact whose state is unknown. Retrieve a release by digest and reject an altered record. |
| D5 | M | 0% | D4 for each required target and its selected client | Pin release IDs, digests and selected artifacts. Check compatible data, environment and knowledge versions across targets. Add [6.3](#releases-and-dataset-identity) to the current read-only checks. Repeat them on resume. | Reject mixed versions, a removed mask, unreadable permissions or a stale required artifact before dispatch. A W run ignores graph outages. Replay uses saved evidence without deployment access. |

**Move the Databricks deploy code in D2-1.** [deploy.py](../../src/pharma_semantic/databricks/deploy.py) and [deploy_live.py](../../src/pharma_semantic/databricks/deploy_live.py) apply the deploy plan from inside the semantic package. Keep the code that writes the plan there. Move the code that applies it to `pharma_infra/deploy/targets/databricks.py`. The [validate](../../src/pharma_semantic/databricks/validate.py), [Genie export](../../src/pharma_semantic/databricks/genie_export.py) and [command](../../src/pharma_semantic/databricks/cli.py) modules import that code, so move their live parts in the same change. Preserve the `pharma-dbx` command through its entry point.

**Record progress separately.** Attach test results to each completed cell. These checks use recorded responses. Live rollout has its own approval. Track the K prompt digest in K4 alongside its tests. K needs no deployment adapter of its own.

**Read the figures per row.** The size is the work that the row adds to the shared D2, K4, D4 and D5 tasks. Each of the last four columns shows how much of that check is complete, and % complete is their average. The stage figures leave this table out, because those tasks already count the work.

| Target or capability | T-shirt size | % complete | Adapter (D2) | Artifact evidence (K4) | Release (D4) | Readiness (D5) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Databricks warehouse | M | 0% | 0% | 0% | 0% | 0% |
| Unity Catalog tools for D | S | 0% | 0% | 0% | 0% | 0% |
| Genie for G | S | 0% | 0% | 0% | 0% | 0% |
| Fabric supply data and federation | M | 0% | 0% | 0% | 0% | 0% |
| Neo4j graph for N | M | 0% | 0% | 0% | 0% | 0% |
| Snowflake warehouse and supply copy | M | 0% | 0% | 0% | 0% | 0% |
| Snowflake layer and reader for S | S | 0% | 0% | 0% | 0% | 0% |

**Store release records privately.** Save local records in a git-ignored directory. Use a private Unity Catalog volume in the Azure Databricks workspace for shared runs, with one folder per release ID. Retrieve immutable records by digest. Commit schemas and sanitized fixtures. Test retrieval from a clean checkout, reject altered records and keep credentials and answer keys out of releases.

### Prove that another warehouse fits

**Give task 3.7 to an independent agent.** Supply the published interfaces and shared tests after 1.3a, 1.7 and the common D5 checks are ready. Use a test-only warehouse with its own registration, client, deployment, readiness and history implementations. Keep it outside production registration.

| Task | T-shirt size | % complete | Work | Done when |
| --- | --- | ---: | --- | --- |
| 3.7-1 | M | 0% | Register the test warehouse and supply its client, history checks and readiness implementation. | The preview, run and replay checks below pass on fixture data. |
| 3.7-2 | M | 0% | After 3.7-1, supply its deployment implementation. | The deployment check and the final diff review below pass. |

- [ ] Preview W, K and W/K without opening connections. Reject an unsupported arm before setup.
- [ ] Deploy fixture data through the common pipeline. Publish a test release. Reject a mismatched dataset and a failed permissions check.
- [ ] Run W and K alone and together. Check the exact schedule, prompts, costs and scores. Fail if another warehouse client opens.
- [ ] Remove the test registration and disconnect all services. Replay the saved evidence and reproduce the report.
- [ ] Review the diff. Only the new implementations, registration and tests should change. Keep the planner, W/K builders, scheduler, gateway and core grader unchanged.

**Finish stage 3** when each target has its own offline results and the independent warehouse passes 3.7. Stage 4 can start for a verified path while other targets finish.

## Stage 4: Live execution

**Prove the live path offline first.** Integrate one warehouse at a time after its client, D5 checks and shared ledger pass. Preserve the [public W-only Q1 pilot](../../src/pharma_eval/experiment.py#L126) as a separate command. Keep the multi-arm benchmark serial for paid jobs.

| Task | T-shirt size | % complete | Work | Required evidence |
| --- | --- | ---: | --- | --- |
| 2.5c | M | 0% | Separate live Q1 setup from the benchmark command. Keep the four-table limit and isolate tracking settings before loading MLflow. | Demo, rehearsal and W-only pilot retain their restrictions. The new command supports a serial W/K selection. |
| 3.6a-1 | M | 0% | Build the live executor against recorded services. Assign each billable operation a unique ID and link it to its run and, where applicable, its attempt. | Every readiness query, model call, tool query, extraction and history check has one ID in the evidence. |
| 3.6a-2 | M | 0% | After 3.6a-1, budget each of those operations through the shared ledger. | Check the run cap, platform limits and remaining attempt allowance before each applicable call. Reserve once per operation. Settle before the next call. Reconcile the receipt with the ledger without charging the aggregate again. |
| 3.6b | M | 0% | Simulate failures while running W and K. Test a missing mask after deployment, changed data on resume, a lost model reply and an interruption between SQL and extraction. | Failed readiness stops model dispatch. Unknown costs stay unknown. An outstanding charge blocks setup, execution and retries after restart until reconciled. Resume skips completed work and preserves cumulative spend. |

**Finish the implementation** when 2.5c, 3.6a and 3.6b pass with recorded responses. The plan has no paid W/K run, so arm selection is proven offline. Keep Snowflake live calls paused.

## Stage 5: Cleanup

**Retire each old path after its replacement passes.** Move prerequisites earlier when a target needs them. Keep this checklist for the remaining moves and final review.

| Task | T-shirt size | % complete | Work | Check |
| --- | --- | ---: | --- | --- |
| 1.1-1 | M | 0% | Move the shared tool types into `pharma_contracts`. Keep evaluation types local. | Shared types import no cloud SDK. |
| 1.1-2 | M | 0% | Move the three manifest types and any other remaining cross-package types without changing them. | `pharma_data` imports only settings and contracts from the project. |
| 1.2 | S | 0% | Load SDK errors on demand. | Importing the error classifier loads no cloud SDK. |
| 1.4-1 | M | 0% | Build one typed reader for the principals file and move evaluation to it. | Existing authentication, roles and session limits match the baseline. |
| 1.4-2 | M | 0% | Move infrastructure to the same reader and delete the second one. | Only one module parses the principals file. Loaders keep their file checks. Existing authentication, roles and session limits match the baseline. |
| 1.5 | S | 0% | Break the infra context cycle. | Import checks pass without a function-level import that hides the cycle. |
| 1.6 | M | 0% | Share the Databricks factory and repository root. | One factory creates every Databricks client, including those in `scripts/`. Existing authentication, roles and session limits match the baseline. |
| 2.7 | XS | 0% | Move table fingerprints to `pharma_load`. | Recorded fingerprints match. |
| 2.1c | M | 0% | Finish moving the agent and demo files. Check the live Q1 entry point from 2.5c. | Commands retain their existing behavior and limits. |
| 3.2 | M | 0% | Split reporting into modules without changing its logic. | Recorded reports match 3.1. |
| 3.3-1 | M | 0% | After 3.2, simplify `_run_report`. | Recorded reports match 3.1. The function scores at most 15 in complexipy. |
| 3.3-2 | M | 0% | After 3.2, simplify `_layer_use` and `_release_row` in separate changes. | Recorded reports match 3.1. Each reporting function scores at most 15 in complexipy. |
| 3.4-1 | M | 0% | Simplify policy checks and knowledge validation. | Existing tests pass unchanged. |
| 3.4-2 | M | 0% | Simplify the supply generators. | Data hashes stay identical. |
| 3.5 | S | 0% | Remove unused lint exceptions. | The exception list shrinks. |

**Check every change.** Update import rules, entry points, wheel packages and bundled resources with each move. Run the [offline checks](../runbooks/running-tests.md), including import checks, tests, formatting and type checks. Install the wheel outside the checkout and run an offline case. Verify the scrub rules, governance SQL, table definitions and Cypher files load from the installed package.

**Release check.** Rerun the baseline cases from 0.9 in the new format. Compare schedules, costs, scores and reports with the recorded results. Keep live deployment and paid runs under the [existing approval rules](development-workflow.md#live-services-and-spending).

- [ ] Compare all recorded outputs and document any approved behavior changes.
- [ ] Remove obsolete paths after checking imports and installed commands. Keep no reader for an older run format.
- [ ] Update runbooks, module and layer diagrams, examples and each target's verification status.

## Supporting tasks

**Keep the original task IDs.** Mark a task complete with a link to a test or commit.

- **Start resource protection early.** Finish the ownership checks for each resource before its adapter can modify it. Keep ranking changes between benchmark runs.
- **Move setup one platform at a time.** Complete 2.14 and the relevant parts of 2.15 and 1.3e before that platform's 4.1. Build each script with its D2 adapter.

### Earlier work and remaining cleanup

| Task | T-shirt size | % complete | Status | Result or next action |
| --- | --- | ---: | --- | --- |
| 0.1 | M | 100% | Complete | The [architecture review](architecture-review.md) records the earlier code and measurements. This page tracks the work. |
| 0.2 | S | 100% | Complete | The previous cleanup removed the replacement project, old B3 documents and their obsolete checks. |
| 0.3 | M | 100% | Complete | The [evaluation runbook](../runbooks/run-eval.md) describes the available demo and live Q1 commands. |
| 0.4 | XS | 0% | Pending | Recheck the [seven unused names](architecture-review.md#safe-to-delete-now) before removing them. |
| 0.5 | S | 0% | Pending | Align the Aura ID filenames used by reset and record commands. Update the live guard's old `b3-live.env` reference and tests. |
| 0.6 | S | 80% | In progress | Fifteen merged local branches, two worktrees and two leftover folders were checked for unique work and deleted on 2026-12-22. Review the two neighboring project folders that remain and delete them only after the maintainer confirms. Commit the diagram generator to `scripts/dev/` with `docs/design/diagrams/` as its output folder. |
| 0.7 | S | 0% | Pending | Check documented commands against the installed wheel. Keep proposed examples clearly labeled. |
| 0.8 | S | 0% | Pending | Move the remaining [operator steps](#operator-steps-that-still-apply) into the runbooks. |

### Deployment scripts and Stage B

**Outcome:** `pharma_infra` holds all live setup and teardown code. Each script only parses arguments and makes one call.

**Build 4.2, 4.3 and 4.4 as part of [D2](#one-deployment-pipeline).** Task 4.2 belongs to D2-2, 4.3 to D2-5 and 4.4 to D2-4. The notes below are requirements for those tasks. Task 4.1 stays separate, because it moves code before the adapters use it.

| Task | T-shirt size | % complete | What | Status | Depends on |
| --- | --- | ---: | --- | --- | --- |
| 4.1-1 | M | 0% | Move the Azure Stage B setup into `pharma_infra` | Pending | 2.14, 2.15-2 and 1.3e-1 |
| 4.1-2 | M | 0% | Move the Snowflake Stage B setup into `pharma_infra` | Pending | 2.14, 2.15-3 and 1.3e-2 |
| 4.2 | S | 0% | Call the loader through its API | Pending, part of D2-2 | 1.3e-1 |
| 4.3 | M | 0% | Thin out the Databricks scripts | Pending, part of D2-5 | 4.1-1 and applicable ownership checks |
| 4.4 | M | 0% | Thin out the Snowflake scripts using recordings | Pending, part of D2-4 | 4.1-2 and D3-1 |

- **4.1 Stage B:** Two setup files leave the agent's SQL package. Nine files refer to them.
- **4.2 Loader call:** The Fabric load step runs the loader's command-line function. It should call the loader directly.
- **4.3 Databricks scripts:** `deploy_layers.py` holds most of the logic, with 357 lines. Move one script per change.
- **4.4 Snowflake scripts:** Move the logic in `snowflake_setup.py` and `snowflake_signin.py` behind the same adapter interface. Use recorded responses to check planning and cleanup.

**Done when:**

- [ ] Stage B setup and deployment coordination live in `pharma_infra`. Import tests block dependencies between infrastructure and evaluation in both directions.
- [ ] Every active script is a thin wrapper.
- [ ] A dry run of each moved command prints the same plan as before.

### Protect shared resources

**Outcome:** A live command changes or deletes only resources that it can prove belong to this project.

**Apply the checks to each affected target.** D2 and D4 must pass 5.1 for catalogs, connections and credentials, and 5.2 for domains and Genie spaces. Finish the corresponding teardown and secret checks before those operations go live.

| Task | T-shirt size | % complete | Old ID | What | Status | Depends on |
| --- | --- | ---: | --- | --- | --- | --- |
| 5.1 | M | 100% | 4A | Check who owns a catalog, connection or credential before replacing it | Complete | 0.2 |
| 5.2 | M | 80% | 4B | Check who owns a domain or Genie space before updating it | In progress. Review found two live scripts that change objects before the check can refuse. | 0.2 |
| 5.3 | S | 0% | 4C | Make the smoke test teardown safe | Pending | 0.2 |
| 5.4 | S | 0% | 4D | Save each Fabric secret as soon as it is issued | Pending | 0.2 |
| 5.5 | XS | 0% | 4E | Correct the role in the virtual graph instructions | Pending | None |
| 5.6 | XS | 90% | 4F | Clear the Fabric variables in tests | In progress | None |

- **5.1 Catalogs:** The delete step force-deletes a catalog by name after a prompt, without an ownership check. The storage credential is checked only for existence.
- **5.2 Updates:** Any domain with the same ID is updated. The Genie space is checked only when its name differs from the default.
- **5.3 Teardown:** The smoke teardown deletes the Fabric table unless a flag says to keep it. It also reads every Databricks error as "the schema is gone". The safe choice should be the default, and a failed read should raise an error.
- **5.4 Secrets:** Secrets are saved once at the end of a loop. A failure partway through loses the ones already issued.
- **5.5 Instructions:** `snowflake_vg_views.sql` still says that Aura connects as ACCOUNTADMIN.
- **5.6 Tests:** The shared test setup clears most variables but misses the `FABRIC_` ones.

**Ownership:** Check the ownership record before changing a resource. This covers catalogs, storage credentials and Genie spaces in the deploy, update and teardown commands. If the record is missing or unclear, stop and ask.

**Later ownership work:** Tasks 5.1 and 5.2 leave two groups of resources unchecked. Tag policies and pages are updated by key or ID. The access connector and the Fabric role are deleted by name. Add ownership checks for both groups before D2 moves their code into an adapter.

**Done when:**

- [ ] Each delete and update has a test for "owned", "not owned" and "cannot tell".
- [ ] A failed read never counts as "not found".
- [ ] A failure partway through secret creation keeps the earlier secrets.

### Releases and dataset identity

**Outcome:** A bad deploy plan is rejected before any live call. A released layer is never overwritten by accident. Each live run records the data it used.

**Build these as part of the [deployment pipeline](#one-deployment-pipeline).** Task 6.1 belongs to D1, 6.2 to D4-1 and 6.3 to D5. The notes and checks below are requirements for those tasks.

| Task | T-shirt size | % complete | Old ID | What | Status | Depends on |
| --- | --- | ---: | --- | --- | --- | --- |
| 6.1 | M | 40% | 5A | Reject deploy plans with unknown steps or fields | In progress, part of D1 | 0.2 |
| 6.2 | M | 10% | 5B | Refuse to replace a released layer without a clear request | Pending, part of D4-1 | 6.1 |
| 6.3 | M | 60% | 5C | Check the dataset on the live path | In progress, part of D5 | D4 and the relevant client |

- **6.1 Deploy plans:** Any step that is not SQL is treated as an API call today. Check the plan against a strict schema and a fixed list of step types. Unknown kinds should fail when the plan loads. The metadata check should also run for the default catalog.
- **6.2 Releases:** Nothing stops a deploy from replacing a frozen layer. Refuse the replacement before the first step unless the command has the replace option and the deploying principal is authorized for that target. The live guard checks for local changes only under `scripts/live`. It should cover all code that the deploy runs.
- **6.3 Dataset identity:** The dataset hash and its mismatch error exist, but only the rehearsal uses them. The live path should use the same check.

**Done when:**

- [ ] A plan with an unknown kind or field fails offline.
- [ ] Replacing a release needs an explicit option and an authorized principal. Tests cover a missing option and a wrong principal.
- [ ] A live run with the wrong dataset stops before model dispatch. Include billable readiness queries in the budget.

### Golden answers

**Outcome:** The golden answers match the questions as asked, and tied ranks have one correct order.

| Task | T-shirt size | % complete | Old ID | What | Status | Depends on |
| --- | --- | ---: | --- | --- | --- | --- |
| 7.1 | S | 100% | 6C | Keep one check text per question | Complete | 0.2 |
| 7.2 | S | 50% | 6D | Give every ranking a tie rule and test it | In progress | 0.2 |

- **7.1 Wording:** The golden key now copies each check text from `questions.yaml`, so one copy is left. Ryan saw all 12 differences and approved the change on 2026-12-21. Only the check texts changed. Every answer and every SQL statement in the key is the same as before. The current benchmark does not read the check text, so no score changed.
- **7.2 Ties:** Q1, both Q2 rankings, Q3, Q5 and the supply questions have no tie rule. No test covers a tie. A changed answer key changes scores, so do this between benchmark runs.

**Done when:**

- [ ] Each ranking question has a tie rule and a test with a real tie.
- [ ] The answer keys are rebuilt once, and any changed value is listed in the change.

### One copy of each reader and rule

**Outcome:** Each file format and each shared rule has one implementation.

These tasks are small gains. Start one when its condition is met, or when other work touches the same code.

| Task | T-shirt size | % complete | Old ID | What | Status | Start when |
| --- | --- | ---: | --- | --- | --- | --- |
| 8.1-1 | M | 0% | T2 | Give the dataset and loader one shared table description while keeping dataset manifests, deployment releases and run manifests distinct | Pending | The loader and compiler need the same schema change |
| 8.1-2 | M | 0% | T2 | Move the compiler to the shared table description | Pending | After 8.1-1 |
| 8.2 | M | 60% | T4 | One reader for question files | In progress | A question field changes |
| 8.3 | S | 0% | T5 | Validate Neo4j tool requests with typed models | Pending | The service gets another outside caller |
| 8.4 | M | 50% | T5 | One set of metric filters for both arms | In progress | A filter is added, dropped or changed |
| 8.5 | M | 0% | D7 | Review duplicate metric SQL generation | Pending | K3 exposes a duplicated rule or a metric expression changes |
| 8.6 | M | 60% | D10 | One preflight for all live scripts | In progress | Another live script copies a guard |

- **8.1 Manifests:** Three modules describe the same tables with different classes. Task 1.1-2 only moves them. Each part of 8.1 deletes the copy that it replaces. The copy in `check_questions.py` stays separate on purpose.
- **8.2 Questions:** Shared readers exist, but the Genie examples still use their own.
- **8.3 Tool requests:** Only the metric tool checks its input with Pydantic.
- **8.4 Metric filters:** Both arms use Pydantic, each with its own copy. The arms may not import each other, so the shared part belongs in `pharma_contracts`.
- **8.5 Metric SQL:** Share the definition of the calculation. Keep platform syntax in each compiler and use independent expected results for K3.
- **8.6 Preflight:** Most live scripts already share one guard.

**Done when:**

- [ ] The second copy is deleted in the same change that adds the shared one.

## Live work outside this plan

**Isolate R8 and R11.** Use a clean worktree at `azure-q1-baseline-v1` after 0.14. Record the full commit ID, lockfile, configuration versions, Q1 slice digest and deployed versions. Use a separate output directory and the existing shared spending ledger. Protect the run's data, permissions and services from concurrent changes. If isolation fails, postpone conflicting changes until the run ends. The original tracker is archived at commit `8267b0a9` under `replacement-project/next-assignements/README.md`.

| Item | What | Status |
|---|---|---|
| R8 | Prepare Azure Databricks for the run | Waiting for Ryan’s release |
| R11 | Ask Q1 live on Azure | After R8 |
| R13 | Score and compare the platforms | After R11 and R12 |
| R14 | Tidy small code issues and remove temporary access | Pending |
| R2, R3, R4, R9, R12 | The Snowflake half | Paused until Ryan sets priorities |

R13 depends on the paused Snowflake run. A decision on scoring Azure alone can wait until R11 finishes.

## Operator steps that still apply

| Job | Where the steps are |
|---|---|
| Offline checks before a live step | [running-tests.md](../runbooks/running-tests.md) |
| Create, check and rebuild the Aura instances | [neo4j-aura.md](../runbooks/neo4j-aura.md) |
| Redeploy the arm D layer on Databricks | [fabric-databricks.md](../runbooks/fabric-databricks.md) |
| Redeploy the Snowflake layer | Below, until task 0.8 moves it |

- **Aura:** Set `PHARMA_NEO4J_INSTANCE` in the shell, never in `.env`.
- **Arm D:** The live layer differed from the committed one when the old runbook was written on 2026-12-17. Check the hash before the next scored run. Suspend the Fabric capacity afterward, because it bills by the hour.
- **Batch tag:** Follow 0.14 for Azure Q1. Give future batches their own reviewed tag and commit.

**Snowflake redeploy, paused:** Use the frozen catalog file and never create a new one, because a deploy changes the comments that it records. Do not touch the `NEO4J_FIELD_SEMANTIC_PHARMA` database. The first command makes no live call. The second deploys, runs the preflight and takes the fingerprints. After a partial failure, check the actual state and obtain fresh approval before retrying.

```bash
uv run python scripts/dev/snowflake_redeploy.py --catalog <FROZEN_CATALOG_FILE> < /dev/null
uv run python scripts/dev/snowflake_redeploy.py --catalog <FROZEN_CATALOG_FILE> --live < /dev/null
```

## Decisions already made

| Decision | Reason | Dropped alternative |
|---|---|---|
| 7. Send reviewed task PRs straight to `replacement/langgraph-mlflow` | One integration branch keeps builders on the same baseline. The maintainer promotes to `main`. | Merging through `next` |
| 8. Run CI jobs in parallel | Lint, types, four test groups, configuration review and audit report independently. The required `Offline checks` result covers all of them. | One failure hiding later results |
| 9. Run local checks for `pyproject.toml` edits | File moves need immediate feedback and full CI. A successful local check still exits 3. | Skipping all local checks |
| 10. Delegate routine package and import additions | A [base-commit policy](../../scripts/dev/pyproject_review.py) limits reviewer scope. Dependency edits, weaker boundaries and unrecognized changes need a maintainer. | Treating every TOML edit alike |
| 3. Drop the paid W/K run | Recorded services prove arm selection. The plan spends nothing on models. | A small paid run with its own dollar cap |
| 5. Keep shared releases and evidence in a private Unity Catalog volume | The Azure Databricks workspace already controls access to it. Local work keeps its git-ignored folder. | Local folders only, or a separate storage account |
| 6. Read only the new run format | The maintainer decided on 2026-12-22 that the refactor starts clean. Runs saved in an older format stay on disk, and the new code never reads them. This removes tasks 0.12 and 3.8. | Compatible readers, frozen environments and version 1 manifests |
| 11. Name the Azure tag `azure-q1-baseline-v1` | The exact SHA follows review and CI in 0.14. The maintainer approved creating it once 0.11 and 0.13 pass. | Running Q1 from a moving branch |
| 12. Inventory before deletion | A merged branch can still have local files worth keeping. The maintainer approved the checked list on 2026-12-22. | Removing old worktrees by age |
| 13. Use one dedicated local runner agent | On this laptop, serialize expensive checks and let builders run focused tests. | Concurrent local full suites |
| Design interfaces and shared tests first | Each agent can verify a module without waiting for another platform | Agreeing on behavior during integration |
| 1. Deliver selectable arms first | W, K and the new test arm X prove the main goal early | Waiting for deployment before testing selection |
| 4. Develop both warehouses offline in parallel | The same recorded tests expose gaps in the shared interfaces. Only live Snowflake work stays paused. | Deferring the Snowflake refactor until rollout |
| Select arms before scheduling | Execution, cost estimates, recovery and reports use the same plan | Filtering jobs after saving a full schedule |
| Split `pharma_eval` into subpackages | They give the same import rules with far fewer renamed paths | Four new top-level packages |
| No re-export shims | A shim in the semantic layer would itself import upward | Moving files gradually behind old names |
| Commands stay in their packages | Each one sits next to the code it runs | A top-level `cli` package |
| `pharma_infra` keeps its name | A rename touches many files and changes no behavior | `pharma_ops` |
| Put every deployment target behind one interface | The pause affects rollout timing. Every target needs a verified handoff to the runner. | Keeping a Snowflake deployment package inside evaluation |
| Publish a release per target with independent artifact versions | A failed graph leaves W and K usable. A Genie change leaves D usable. | One digest that invalidates all capabilities together |
| Require current read-only checks on execution and resume | Masks, filters and permissions can change after deployment | Treating a saved release as current access evidence |
| Check arm IDs against the registry | A new arm needs only a definition and a builder | Adding a letter to the fixed `Arm` type for each new arm |
| The agent's SQL tool is the only table boundary on both platforms | Ryan accepted this on 2026-12-19 | Separate grant audits and exception rows |
| The check text in `questions.yaml` is the real one | It holds the later, more detailed grading rules | The shorter text in `golden/checks.py` |
| The two unmatched task branches are deleted | Their work served the dropped grant audits and exception rows | Reviewing or keeping them |
| The B3-only scripts and their tests are deleted | B3 is cancelled, and the new layout separates the arms | Keeping them until the refactor |
| The Snowflake task files are archived as one summary | All 14 tasks were built, and live work is paused | Keeping the files in `tasks/` |
| Six old diagrams are deleted without a copy | No page links to them. `target-modules.svg` replaces the three proposed diagrams. The others are `architecture-snowflake`, `eval-run` and `pipeline`. | Redrawing them for plans that have changed |
| The Codex and MCP config files stay local | The repo is public, and the files hold a real workspace address and laptop paths | Committing them |

## Deliberately not doing

- **Finished by replacement:** Old tasks 6A, 6B and 6E covered audit coverage, interrupted runs and the resume budget. The new audit code, the budget ledger and the cumulative cap now do those jobs. Calls already in flight when the cap is reached can still overshoot it.
- **Dropped:** Old task 5D covered the JSONL run records. That code was deleted.
- **Waiting for Ryan:** Old items M-04, M-19, M-30 and M-41 stay parked. M-04 covers the SQL differences between Snowflake and Databricks, so keep those documented.
- **Deferred:** Replacing the SQL guard is a separate behavior change, listed before as D8. The same goes for an allowlist of SQL functions in place of the refused list. About 550 built-in functions still pass today.
- **Only when they block work:** Old cleanup items D1 to D6, D9 and D11 stay out, and so do the Genie follow-ups.
- **Only if useful later:** Cosmetic package renames can wait. The Snowflake split is part of task D3.
- **Unverified:** The Local Docker database id in `semantic/neo4j/README.md` has not been checked.
