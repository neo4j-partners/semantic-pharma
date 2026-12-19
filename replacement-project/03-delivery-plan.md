# Delivery plan for the replacement

**Deferred for the internal demo.** Start with the [four-table setup](next-assignements/both-todo/SLICE-four-tables.md), then follow the [live comparison checklist](next-assignements/both-todo/DEMO-internal-comparison.md). The phase reviews, formal audit and release milestones below apply to a future cutover.

| Task name | Brief summary | Estimated T-shirt size | Time to complete | Percentage complete |
|---|---|---|---:|---:|
| 0A · Native execution | Test ordered tools, limits and model failures in a compiled graph. | M | 2 h | 100% |
| 0B · Trace evaluation | Score stored MLflow traces locally and inspect the evidence they retain. | M | 2 h | 100% |
| 0C · Reference cases | Freeze a sanitized sample of current behavior and known corrections. | M | 2 h | 100% |
| 0D · Portable output | Test one schema through two official chat integrations with simulated transports. | M | 2 h | 100% |
| 0E · Recovery and concurrency | Verify nested checkpoints, attempt identity and concurrent stop semantics. | M | 2 h | 100% |
| 0R · Architecture review | Select the simplest native graph that passes the trials. | S | 30 min | 100% |
| 1D · Shared definitions | Move roles and shared Snowflake plan and preflight definitions before building on them. | M | 2 h | 100% |
| 1A · Shared agent | Build the model and tool graph with native messages and runtime context. | L | 2 h 30 min | 100% |
| 1B · Experiment design | Create the dataset, seeded schedule, stable identities and manifest. | L | 2 h 30 min | 100% |
| 1C · Warehouse tools | Implement native discovery and read-only SQL tools for W. | L | 2 h 30 min | 100% |
| 1R · First complete example | Run one W question through a trace and deterministic score. | S | 1 h | 100% |
| 2A · Knowledge and Snowflake | Add K prompts and S tools with access checks. | L | 2 h 30 min | 100% |
| 2B · Neo4j | Port Databricks N and test rejection of unsupported graph and warehouse combinations. | L | 3 h | 100% |
| 2C · Databricks and Genie | Port D and G, preserving their distinct tool sets. | L | 3 h | 100% |
| 2R · Arm comparison | Check the warehouse matrix, role isolation and paired tools. | S | 1 h | 100% |
| 3A · Attempt lifecycle | Persist graph progress and retain evidence across failures and retries. | L | 3 h | 100% |
| 3B · Blind extraction | Extract quoted facts and implement deterministic accuracy checks. | L | 3 h | 100% |
| 3C · SQL policy evidence | Evaluate trace evidence against the benchmark governance rules. | L | 3 h | 100% |
| 3R · Scoring review | Check attempts, incomplete evidence and final scoring decisions together. | S | 1 h | 100% |
| 4A · Section control | Enforce budget, stop conditions, concurrency and safe resume. | L | 2 h 30 min | 100% |
| 4B · Paired analysis | Reproduce the B2 and B3 comparison families and their exclusion rules. | L | 2 h 30 min | 100% |
| 4C · Snowflake history | Match sessions and bound statements using query identities and auditor history. | L | 2 h 30 min | 50% |
| 4D · Secondary reports | Rebuild context, usage, route, failure and release tables from native evidence. | M | 2 h | 100% |
| 4E · Databricks history | Attribute repeated executions, role-scoped reads and Genie statements. | M | 2 h | 100% |
| 4F · Snowflake N qualification | Verify the upstream mapping tools and compare their behavior with S after SF-033. | S | 1 h | 0% |
| 4R · Integrated rehearsal | Run a complete offline section and rescore it from stored evidence. | S | 1 h | 100% |
| 5A · Recovery tests | Interrupt execution, restart and verify stops and spend. | M | 2 h | 100% |
| 5B · Reference comparison | Compare decisions, denominators and statistics on fixed examples. | M | 2 h | 100% |
| 5C · Isolation tests | Check prompt visibility, audit completeness and access boundaries. | M | 2 h | 100% |
| 5R · Offline release decision | Review the test results and freeze an eligible candidate. | S | 30 min | 100% |
| 6C · Pilot readiness | Pin approved cases, targets, budget and decision criteria. | S | 1 h | 50% |
| 6A · Limited live pilot | Run a bounded comparison using isolated experiments. | M | 1 h 30 min | 0% |
| 6R · Pilot decision | Classify all discrepancies before authorizing retirement. | S | 1 h | 0% |
| 7D · Downstream callers | Move remaining imports in infrastructure, Snowflake utilities and live scripts. | M | 2 h | 0% |
| 7A · Runtime retirement | Remove the old agent, runner, entry points and redundant dependencies. | M | 2 h | 0% |
| 7B · Evaluator retirement | Remove superseded scoring and reporting machinery after parity. | M | 2 h | 0% |
| 7C · Operator handoff | Update runbooks and demonstrate rollback from a clean checkout. | M | 2 h | 0% |
| 7R · Cutover | Verify the final build and publish one supported workflow between batches. | S | 1 h | 0% |

## Approved scope and operating limits

The [deferred cutover handoff](next-assignements/later/CUTOVER.md) breaks the remaining work into assignable specifications. It preserves this historical baseline and estimates the additional pilot integration and caller migrations separately.

**18 December review.** The [cutover findings](13-cutover-review.md) and [next assignments](13-cutover-review.md#next-assignments) refine the work required for 6C and 7D. The table above retains the original 73-hour baseline. The 78% figure measures accepted scope against that baseline. It does not estimate remaining calendar time.

**Offline fixes for 6C.** A1 pins the two model configurations and checks the Q1 tool schema. B1 claims each attempt and continuation in the LangGraph checkpoint database. C1 withholds scores when quoted evidence fails to support an extracted value. Reproduce the focused checks with `uv run --locked replacement-project/run.py check`. The live pilot remains on hold for transport, recovery, session and spend qualification.

opopo manages assignments, dependencies, evidence and release decisions. Engineers own implementation. dbx and snow own platform research, published rate verification and platform-specific code. xol independently reviews the evidence. The budget engineer implemented the reservation ledger from 4A early so that no paid work relies on the original post-call stop.

Use Sol for coordination, readiness checks, routine implementation, tests, review and documentation. Reserve Astra for the most complex coding and architecture assignments. The [team roster](team/roster.toml) marks the implementation tasks eligible for Astra.

| Scope | Limit or decision |
|---|---|
| Databricks | **$50 USD total**, including SQL compute and every AI Gateway call across both platforms. Include agent calls, extraction, retries, failures, preflights, reconciliation and pilot comparisons. |
| Snowflake | **$50 USD total** for Snowflake services. No transfer from either platform's unused balance. |
| Other services | Existing Codex allowance only. No additional paid services. Skip unpriced operations, including any paid external dependency. |
| Cost admission | Require verified applicable published on-demand rates and defensible upper bounds. Reserve before dispatch in one persistent project ledger. Count startup, minimum charges, timeout, idle time and shutdown. Reconcile failed and interrupted attempts before retry. No reset on resume or phase change. |
| Pilot | Approved for bounded public cases after 5R and 6C. Use a serial run, predeclare comparison criteria and skip unqualified arms. No sealed questions, production changes or full campaign. |
| Delivery | Work on `replacement/langgraph-mlflow`. Push, merge and deploy the qualified candidate to `integration/langgraph-mlflow` only. Keep `main` and `next` unchanged. Do not include unrelated working files, local thread addresses or restricted evidence. |

The approved dependencies are LangGraph, LangChain, the official OpenAI and Ollama integrations for offline portability trials, SQLite checkpointing and open-source MLflow. These trials use synthetic transports. Selecting either integration does not authorize a billable provider.

## Goal and estimates

Replace the custom runtime and evaluation framework in a separate branch. Deliver one supported LangGraph and MLflow workflow. Retain a pinned Git reference and immutable prior results for comparisons and rollback. The [architecture](01-architecture.md) and [component guide](02-components.md) define the target.

**Planning estimate, 73 person-hours**, including 66 hours of implementation, focused tests and pilot preparation or execution, plus 7 hours of independent review. The schedule below takes **35 hours elapsed** on the first pass. Allow **42–45 working hours elapsed** with roughly 20–30% contingency. The estimates exclude waiting for decisions, remote jobs, service availability, data loads and new upstream infrastructure. Re-estimate after phase 0 using measured effort and the actual number of tool and report variants.

- S takes up to 1 hour, M takes over 1 through 2 hours and L takes over 2 through 3 hours. Split work forecast to exceed 3 hours before starting it. Each implementation task includes writing its acceptance test first and running it locally.
- All percentages measure **replacement delivery**. Existing code and this proposal carry no implementation credit. Mark rows 50% when the change and focused tests are ready for review, 100% when accepted. Calculate delivered progress from accepted hours divided by current scoped hours.
- Databricks AI Gateway authentication and token accounting are established. Use them directly. Work here concerns associating usage with the correct attempt and enforcing benchmark limits. No gateway replacement or separate authentication trial is planned.

## Coordination and escalation

**opopo coordinates the project.** The [roster](team/roster.toml) reserves specialist tasks. The [team guide](team/README.md) explains how to keep actual thread addresses local. opopo owns assignments, shared interfaces, integration evidence, progress and wave releases. dbx owns Databricks tasks 2C and 4E. snow owns Snowflake tasks 1D, 2A, 4C and conditional 4F. Both advise on 1C and 3C. xol can review independently. The optional integration helper reports to opopo.

1. Existing threads acknowledge ownership to opopo. Batch workers rely on the launcher for routine notices. For a routine question, speak to the affected peer first. Resolve details within scope and summarize the decision in the handoff.
2. Escalate critical questions or unresolved blockers to opopo with the affected task, impact, peer input and recommendation. Pause risky actions immediately for access, expenditure, evidence integrity or destructive changes. Continue independent work.
3. Report completion, checks, blockers and review readiness to opopo. The [launcher](team/README.md#reporting-to-opopo) queues batch status and preserves local reports. opopo verifies the evidence and records the independent verdict before releasing dependent work. A queued notice alone cannot advance the tracker.

## Parallel schedule and dependencies

The [team launcher](team/README.md) starts up to three builders in one isolated integration checkout. Each owns distinct files. opopo integrates shared changes and a fresh read-only reviewer validates the combined result. Each row starts after the previous review passes. Arrows indicate sequence within a lane. Tasks on different lanes run in parallel unless a prerequisite is named. The pilot runs serially.

| Phase | Predecessor | Builder A | Builder B | Builder C | Review after all builders | Effort | Elapsed |
|---|---|---|---|---|---|---:|---:|
| 0 · Evaluate | Start | 0A → 0D | 0B → 0E | 0C | 0R | 10.5 h | 4.5 h |
| 1 · Prove W end to end | 0R | 1A | 1B | 1D → 1C | 1R | 10.5 h | 6 h |
| 2 · Extend arms | 1R | 2A | 2B | 2C | 2R | 9.5 h | 4 h |
| 3 · Preserve evidence | 2R | 3A | 3B | 3C | 3R | 10 h | 4 h |
| 4 · Run sections | 3R | 4A → 4F after 4C | 4B → 4D | 4C → 4E | 4R | 13.5 h | 5.5 h |
| 5 · Verify offline | 4R | 5A | 5B | 5C | 5R | 6.5 h | 2.5 h |
| 6 · Pilot | 5R and live authorization | 6A after 6C | — | 6C first | 6R after 6A | 3.5 h | 3.5 h |
| 7 · Retire and switch | 6R | 7A after 7D | 7B after 7D | 7D first, then 7C | 7R | 9 h | 5 h |

The schedule sums the longest task in each wave plus review. Phase 1 includes a half-hour wait for 1A and 1B before the second wave. All three tasks in phase 6 run serially. Phase 7 starts with 7D before the final parallel tasks. Parallel development does not change the benchmark's execution order.

**Editing rules.** opopo owns dependencies, packaging, shared interfaces and the tracker. A owns the candidate entry point code and graph composition. B owns experiment definitions, evaluation datasets, extraction, accuracy and reporting. C owns shared warehouse tools, audit evidence and history. In phase 2 each builder owns only their named arm files and tests. opopo integrates arm selection into the shared graph after the tool changes land. Use the phase 0 fixtures to develop independently. opopo publishes import rules for the planned modules at the start of each phase. Before each review, name any other shared file change and assign it to one owner.

**Review record.** Each checked item below is the phase's acceptance decision. Record the accepted commit, test evidence, remaining blockers and any revised estimate next to it. Update the task rows at the same time. A failed decision returns the affected tasks to their owners. An unresolved prerequisite blocks only its dependent work.

## Phase 0 · Evaluate the replacement

**Accepted for offline implementation.** The baseline is `25c02e52` on the same source tree as `27a5815f`. Original lock SHA-256 `0be1fd3b0db0fec833f9c7f16ad8e1649dde7c0afe9f1a13b6d3d8bd0ad7f2e5`. The launcher passed 12 offline tests after private routing was separated from the roster. The team also verified 22 targeted legacy checks. No paid platform work has been dispatched.

| Assignment | Owner | Evidence and next decision |
|---|---|---|
| 0A | Execution engineer | Six offline cases passed, including recovery at the turn limit. Serialize native tools inside each conversation. Remove private artifacts from model input while retaining checkpoint evidence. |
| 0B | Trace engineer | Two SQLite and MLflow cases passed. The linked trial preserves the first failed query, resumes the second attempt and blocks scoring on a missing trace. Replace the reference extractor dependency during 3B. |
| 0C | Reference engineer | Nine new cases passed. Preserve strict scoring of the final attempt and audit all attempts. Block publication on a missing audit row. Retire tests importing the reference runtime at cutover, preserving the public fixture. |
| 0D and 0E | Output and recovery engineers | Twelve structured output cases passed on simulated provider transports. A separate SQLite stop and resume case passed. Verify them together with the earlier trials before 0R. |
| 0R | xol and opopo | Independent review completed with conditions recorded below. The [ownership inventory](10-caller-ownership.md) covers 10 source files, 19 scripts and 106 test-side callers. Re-estimate the 7D sweep after callers migrate. |
| 4A prerequisite | Budget engineer | Eleven offline tests passed for a persistent project ledger. Pin its identity outside the database. The dispatch path still needs integration and pricing evidence. |
| 6C prerequisites | dbx and snow | [Azure Databricks](09-dbx-readiness.md) and [Snowflake](09-snow-readiness.md) have conditional unit estimates. Both require additional bounds before paid dispatch. Azure CLI and both fresh and running workspace MCP sessions matched the project target using authenticated metadata. |

Trial dependencies are in the development group. Move each production dependency to the runtime group with its first runtime import. Working lock SHA-256 `b47c9143871d0a6cc0c14679a118a7b42759878fb31a003dab4a41de81f9ec5f`.

- **0A.** Start with the compiled LangGraph agent. Script two ordered tool calls, a tool error, a refusal and a turn limit. Confirm model-visible results and audit-only evidence. Choose an explicit LangGraph graph if native defaults change tool order or stop conditions.
- **0B.** Use a local SQL-backed MLflow experiment. Run a minimal section graph with two attempts. The first fails after a forbidden read. Interrupt and continue the second. Check independent checkpoint identities, parent and child traces, redaction and usage. Score saved evidence offline once per eligible case. Remove a required trace and verify the gap is detected. Keep restricted or unrelated spans out of the blind extraction.
- **0C.** Pin the old commit, dependencies, public fixtures and expected results. Include a retry, a missing audit, an unparseable query, an incomplete answer and repeated questions. Record intentional corrections separately from expected matches. Keep sealed keys out of fixtures. Inventory downstream callers and test imports using the [migration map](05-migration.md).
- **0D.** Prove [portable structured output](02-components.md#portable-structured-output) on the blind extractor using two official integrations with simulated transports. Exercise a schema-capable model and tool-calling fallback. Compare JSON Schema digests, validated facts, quote failures, retry counts and scores. No provider-specific parsing.
- **0E.** Use 0B’s fixture to interrupt and restore the workflow. Prove section and attempt identities remain separate. Simulate three workers, two completions arriving out of order, single Genie admission and a load stop. A framework limitation needs a recorded scope decision before promising parity.
- [x] **0R.** Select one native graph design. Require a successful interrupted recovery and a common schema across integrations. Agree on run, attempt, trace and dataset identities, visible fields, failure semantics and report coverage using the [acceptance matrix](04-acceptance.md). Record the resolved output strategies, retry limits and dependency pins. Assign every impacted test file and script to an owner and revise estimates against that inventory. Stop if a mandatory behavior has no supported implementation.

**0R decision, milestone `b89be746` on the integration branch.** xol accepted the feasibility trials subject to the 0A correction. opopo confirmed native per-attempt thread limits and the model-visible allowlist after the fix. The combined offline run passed 41 tests with sockets blocked. Investigate blocked socket attempts separately. No live qualification is implied. The reference YAML digest is `197c072e5f3669ac1c0dee38a896ff8568cf08ad0cf16fae2587eb3ba9089209`.

- Use synchronous `create_agent` with serial tool invocation per conversation and a distinct checkpoint thread per attempt. Return only results, truncation, public SQL and controlled errors to the model. Preserve full evidence separately. This intentionally tightens the historical payload.
- Freeze the official integration and resolved schema or tool strategy. Disable hidden repair, allow two extraction passes and at most three infrastructure tries per pass in parity mode. The public pilot can reduce these within the frozen budget. Preserve failed calls and distinguish unread from outstanding. The numeric trial does not qualify every fact type.
- Keep the trial queue out of production. Use native graph transitions for admission, order and checkpointed completion. Prove the combined trace and checkpoint path, 429 handling, interruption during dispatch and section parity before A12 acceptance.
- One outcome per planned case. Keep the last-attempt strict result, all-attempt governance and spend, one or more linked traces per attempt, and a distinct physical billing ID per transmission. Missing audit evidence blocks publication.
- Reserve 7D’s two hours for verification only. Schedule remaining implementation in separate tasks before final verification. Reference-only imports in 0B and 0C must retire with the legacy packages.

## Phase 1 · Deliver one end-to-end warehouse question

**Offline evidence.** 1A and 1B passed seven graph tests and eleven experiment tests respectively. The integration engineer owns shared types, packaging and import checks. After snow confirmed the shared API paths, opopo released the independent W tools, governance and demo files alongside the remaining 1D checks. xol accepted the integrated example after the graph owner corrected checkpoint identity and malformed tool handling.

| Assignment | Exclusive scope |
|---|---|
| 1A | Graph engineer owns `graph.py` and graph tests. Implement native agent construction and invocation using injected native chat models, tools, a checkpointer and a trusted frozen attempt context. Take runtime strings for identifiers so work does not depend on 1D. Expose a callable candidate entry point. Shared packaging belongs to the integration engineer. |
| 1B | Experiment engineer owns `experiment.py`, `evaluation/scorers.py` and their tests. Reproduce the seeded schedule, scenario IDs and frozen manifest and provide the first deterministic numeric MLflow scorer and dataset. Avoid imports of the graph or legacy agent, scoring and records modules. |
| 1D | snow owns the shared Role enum and preflight, Snowflake plan and consumer moves in the ownership map. The graph and experiment engineers must not edit these paths. |
| 1C and 1R | The warehouse engineer owns W tools and deployed governance after wave 1. An integration engineer owns imports, dependency promotion, command wiring and the end-to-end smoke test. Independent verification is required before acceptance. |

- **1D.** Move the shared role definition to the SDK-free settings package and move Snowflake plan and preflight definitions to their final homes. Update direct consumers and exercise offline compilation. C owns these moves. A coordinates the import contracts and starts graph tests with synthetic runtime context.
- **1A.** Add the candidate command entry point and implement the shared graph in `graph.py`. Use native chat models, typed runtime context and native tools. Test a second supported model with a scripted response and unchanged graph logic.
- **1B.** In `experiment.py`, define the seed, arm order, replicate, version pins and immutable input identity. Separate model-visible inputs from trusted expectations. Establish the MLflow dataset and a deterministic score for the first case.
- **1C.** Implement native warehouse tools under `tools/`. Preserve read-only checks, role identity, row, size and timeout limits, and ordered SQL evidence. Exercise both dialects using fixtures. For every Databricks run, check deployed governance for all principals before inference, even for W or G alone. Verify a missing mask or row filter stops the run.
- [x] **1R.** Run W from the new entry point on the [numeric example](04-acceptance.md#first-end-to-end-test). Trace its tool calls and obtain the expected MLflow score using a scripted blind extraction and recorded history. Confirm the new path imports no legacy runtime or evaluator. Capture this as a repeatable smoke test.

**1R evidence, milestone `06852d17` on the integration branch.** The candidate built from the integration sources completed an isolated offline wheel smoke test. The synthetic answer was 42, with one MLflow assessment, strict score 1 and no policy break. The manifest, checkpoint and trace experiment identities matched. The 74 affected legacy test modules, statement-ID cases and replacement fixtures yielded 2,144 passing tests. Ruff lint and format passed, mypy checked 527 source files and all ten import contracts passed. The optional Snowflake pandas extra emits a PyArrow warning. The candidate uses the SQL connector directly. The study is synthetic and provides no live accuracy or billing result.

## Phase 2 · Cover the benchmark arms

Keep one execution graph and vary prompts, capabilities and input sources by arm. Split the work across the following exclusive files. These assignments refine the 2A–2C estimates and require re-estimation if any exceeds three hours.

| Owner | Scope | Shared contract |
|---|---|---|
| snow | S in `tools/snowflake.py` | Eight native `sf_*` tools in pair order. All S calls including base tools use the isolated layer reader. |
| dbx | D in `tools/databricks.py` | Eight UC tools in pair order. Preserve the D base SQL fence. |
| Neo4j engineer | N in `tools/neo4j.py` | Eight native tools. Keep role-specific P7 execution and reject Snowflake N. |
| dbx | G in `tools/genie.py` | One native `genie_ask` with scoped identity and attachment evidence. |
| Composition engineer | `arms.py` and prompts | Explicit native selection, W and K on both warehouses. Only K receives the shared knowledge text. Reject unsupported or surplus capabilities. |
| Warehouse engineer | W tool boundary, shared context and restricted evidence | Preserve fences on W, K, N and D. S still requires read-only SQL. Keep principal and SQL evidence in artifacts. |
| Integration engineer | Dependency and import rules, resources and wheel | Test combined access without importing either legacy package. |

All native factories take the bound backend and principal and return a tuple of native tools. For Genie, pass a bound SDK client and space and return a single tool. Validate authorization from trusted runtime context. Preserve ordered statement records, including repeated SQL, IDs, failures and missing evidence. Keep model-visible results limited to approved fields. Do not replace a registry with a new registry.

- **2A.** Add K's fixed knowledge text and S's Snowflake tools. Check W and K on both warehouses and S on Snowflake. Confirm role-specific access and tool names.
- **2B.** Preserve Databricks N’s eight tools and role-specific behavior. Use domain operations directly without a legacy registry. The [current configuration](../eval/config/arms.yaml) permits N only on Databricks. Keep Snowflake N disabled here. The [Round 3 tracker](../docs/plans/snowflake-round-three.md) owns the mapping contract, graph inputs and SF-021 implementation. Coordinate one native implementation and defer its qualification to 4F after the SF-033 matcher.
- **2C.** Port D and G on Databricks. Remove reliance on global handler configuration and keep scoped execution per principal. Check the [SDK waiter](08-sdk-review.md) against timeout, cancellation and expired results. Confirm G exposes only Genie and handles missing results, truncation and failed statements. Verify the D and N tool pairs. Resolve the older Genie description against the current arm configuration before freezing the fixtures.
- [x] **2R.** Compare declared tools, safe outputs and role isolation on every supported combination. Reject unsupported selections before inference. If the Snowflake N contract or graph is unavailable, retain the restriction, record the dependency and proceed with existing combinations. A four-arm Snowflake pilot remains blocked until N passes its own checks.

**2R evidence, milestone `188d0e1c` on the integration branch.** The integrated run passed 826 tests with sockets disabled, including 220 replacement and reference tests. Ruff checked source formatting, mypy checked 539 files, all ten import contracts passed and dependency checks were clean. An isolated wheel exercised all eight supported warehouse and arm combinations, 31 packaged resources, the 43 mappings and a mocked Neo4j query.

Review caught a mismatched knowledge prompt before inference, differences in public schemas and SQL visibility, missing G-only preflight coverage and a semantic result limit that affected only N. Regression tests now cover each correction. Missing filters or masks stop W and G for every tested principal. D, N and S reject explicit nulls, accept omitted optional arguments and retain a single 50,001-character semantic row. The 200-row semantic limit remains. Snowflake N stays disabled pending 4F. The tests use simulated services and provide no live quality or billing result.

xol approved the corrected offline implementation after opopo verified the integrated files and tests. This decision covers offline work only.

## Phase 3 · Preserve evidence and score outcomes

**Accepted offline.** The team implemented attempt tracking, extraction and audit in parallel. The integrated command links attempt evidence to deterministic MLflow replay, including attempts that never produce a final answer.

- **3A.** Use native checkpoints with distinct attempt threads. Keep section progress separate. Exercise a model error after SQL, a retry and a restart. Preserve every attempt's trace and usage. Prevent duplicate recovery of the same external action.
- **3B.** In `evaluation/extract.py` and `evaluation/scorers.py`, bind a strict positional Pydantic schema through `create_agent` and read `structured_response`. Export JSON Schema with its version and digest. Test invalid output, quote retry, transport exhaustion, tolerance, ordering, refusals and unread outcomes. Keep the key isolated. Save validated evidence once for deterministic rescoring.
- **3C.** In `evaluation/audit.py`, evaluate recorded SQL, blocked calls, masked outputs and forbidden reads. Distinguish missing evidence, an unchecked statement and a verified clean result.
- [x] **3R.** Join results by stable identities. Run the variations of the phase 1 example through the full extract and score logic. Verify failures survive retries, absent required audits prevent publication, and incomplete extraction cannot silently become a wrong answer. Confirm blind inputs contain no answer key or arm clues.

**3R offline acceptance, milestone `d53a6dc9` on the integration branch.** xol verified the corrections. The combined replacement and reference suite passed 409 tests with sockets disabled. Ruff lint and formatting, mypy across 552 files, ten import contracts and dependency checks passed. A wheel rehearsal produced the synthetic answer 42 and one strict assessment using packaged resources. Existing Snowflake optional PyArrow and MLflow SQLAlchemy warnings remain.

- The native graph stops terminal replies before tool routing. Each retry after an infrastructure failure receives a distinct identity. An interrupted attempt continues its existing thread only after trace and checkpoint verification.
- Both official simulated model integrations use standard structured responses on the blind extractor. They passed quote validation, retries and exhaustion. The Databricks SDK credential callback and Gateway correlation headers were exercised with synthetic transports only. No live route has been qualified.
- Audit records bind the manifest, ordered evidence and forbidden tables. Replay checks model call IDs independently and rejects stale or missing audits before writing assessments. Strict scores use the final attempt while governance retains earlier breaches. Run one evaluator at a time per isolated experiment.
- Platform history checks are still required. All evidence in this phase used simulated services.

## Phase 4 · Execute and compare sections

**Accepted for the supported offline scenarios.** After 3R, dbx and snow implemented their history checks in parallel with section control and statistical analysis. The reporting engineer completed 4D after 4B. Two Snowflake tasks still require external evidence.

- **4A.** In `benchmark.py`, use LangGraph for section transitions. Respect the frozen order and plan's concurrency rules. Count billed usage across attempts, preserve existing resume policy unless changed explicitly, and stop on uncertain spend or changed inputs.
- **4B.** In `analysis.py`, reproduce the B2 and B3 paired analyses separately. Check equal question weighting, seeded resampling, stratification and Holm adjustment against A13 before accepting library substitutions.
- **4C.** Complete SF-033 with [Snowflake query IDs and the R3-06 fixture](07-snowflake.md). Exercise bound statements across the evidence, attribution and session checks. Preserve distinct attempts and flag ambiguous history.
- **4D.** In `reporting.py`, inventory the prior [context metrics](../src/pharma_eval/scoring/context.py) that depend on raw logs. Map required fields to stored native evidence. Reproduce secondary breakdowns, cost tables and release rules. Identify any report specific to archived studies.
- **4E.** Test [Databricks statement IDs](06-databricks.md) against repeated SQL, effective principals, Genie attachment statements, independent history and failed executions. Report gaps and duplicates explicitly.
- **4F.** After 4C and the upstream mapping contract and graph, qualify SF-021 with SF-032 paired fixtures and reject wrong-warehouse snapshots. Keep Snowflake N disabled if inputs are unavailable. A four-arm pilot cannot proceed until this check passes.
- [x] **4R.** Run a seeded offline section, stop, resume and rebuild its report from recorded traces, extraction evidence and warehouse fixtures. Confirm no new inference or SQL occurs during deterministic rescoring.

**4R decision, milestone `706ddfdb` on the integration branch.** The paired W/K rehearsal stopped after one case and resumed to four. A new process rebuilt the same report from the local MLflow, checkpoint and independent synthetic history evidence, without new inference or warehouse calls. All four synthetic scores were 1. Missing leak-check evidence keeps the release gate closed. Cost accounting in this exercise uses synthetic receipts.

The review covered load stops during checkpoint writes, one active Genie request, immutable attempt identities, incomplete history, and missing or stale evidence on restart. The current comparison uses the declared Holm family size even when pairs are unavailable. Explicit historical mode preserves the earlier B3 behavior. Missing attempts cannot silently improve scheduled results or remove known spending. Route metrics exclude terminal infrastructure, overflow and cutoff cases and include failed submitted SQL.

**Limits.** The [Snowflake qualification record](11-snow-qualification.md) explains why 4C remains at 50% pending a recorded R3-06 fixture and why 4F remains at 0%. Synthetic history checks include bound P3/P8 operations and session isolation. The absence of a qualified Snowflake N arm excludes it from this decision. Both platforms require independently captured, complete history for a live run. The [pilot decision](12-pilot-decision.md) keeps paid operations disabled.

xol accepted the supported offline scope after the reporting corrections. The combined suite passed 565 cases, mypy checked 571 files, and Ruff, dependency and ten import checks passed. The isolated wheel contained all 32 canonical resources.

## Phase 5 · Qualify the candidate offline

**Accepted for offline use.** Three parallel assignments checked recovery, parity and isolation against the integrated build. The remaining live prerequisites are recorded in phase 6.

- **5A.** Interrupt at checkpoint and billing boundaries. Test unfinished attempts, completed questions, exhausted limits and changed manifests. Confirm no automatic replay when a charge is uncertain.
- **5B.** Compare eligible populations, strict results, governance decisions, statistical intervals and report totals. Account for each difference against the phase 0 decision record.
- **5C.** Inspect graph state, tool artifacts, stored traces, logs and reports for unintended disclosure. Clear inherited service credentials in offline fixtures. Verify missing evidence stops publication and one role cannot inherit another's session.
- [x] **5R.** Run the integrated offline suite, lint, format, types and import checks. Record the tested candidate commit and dependency lock. Resolve all unexplained differences before the pilot.

**5R decision, 2026-12-18.** opopo accepted code `eaa418e20237ea03ceb4cca3e596d0e0730337a1` for offline use after resolving xol’s two review conditions. The SHA-256 of `uv.lock` is `12c0bb2bb74d22754d9f981990e7cd9bab89764cea44afc7c62cf6c08b8be08b`. The review covers the supported combinations in 2R. It does not clear 4C, 4F or live execution.

| Verification | Result |
|---|---|
| [Recovery](../tests/pharma_eval/replacement/verification/test_recovery.py) | Interruptions before inference, after SQL and after trace settlement preserved attempt identity and prior spend. Unknown charges stopped automatic replay. |
| [Reference comparison](../tests/pharma_eval/replacement/verification/test_parity.py) | Eight scheduled runs produced nine attempt traces and six strict scores. Four runs entered the paired analysis and three entered the effort summary. The successful retry scored 1 and retained the earlier violation in governance. Unread extraction remains unscored. The candidate preserves independently verified policy evidence where the reference left it blank. |
| [Isolation](../tests/pharma_eval/replacement/verification/test_isolation.py) | Removing evidence stopped publication and identified the affected run. The [pool regression](../tests/pharma_eval/replacement/sf_history/test_pool.py) now separates different principals with the same display name on one thread. Credential and trace settings are cleared before collection and before each test. |
| Independent review | The original trial now uses the native extractor and scorer. All 625 replacement tests passed [with legacy imports blocked](README.md#repeat-the-offline-isolation-check). The [publication tests](../tests/pharma_eval/replacement/rehearsal/test_publication.py) require saved conversation checkpoints, receipts and ordered tool evidence to agree before MLflow feedback is written, including the single-case path. |

The full offline suite passed 6,572 tests with 13 Docker tests deselected. All 12 launcher tests, Ruff checks and formatting, mypy, dependency checks and ten import contracts passed. Warnings include the Snowflake connector’s optional pandas/PyArrow constraint, unrecorded Snowflake fixtures and SDK deprecations. Synthetic results establish behavior on these fixtures only.

**Follow-up offline verification, `b0c1c070`.** The [review](13-cutover-review.md#verification-after-corrections) covers the CLI ownership fix, MLflow feedback provenance, ledger rollback detection, portable terminal handling, leak scan and opt-in pilot limits. The revised candidate passed 6,664 offline tests and 716 isolated replacement checks. The lock is unchanged. This supersedes the original 5R code pin for further offline work. No live acceptance is implied.

## Phase 6 · Validate with a limited live pilot

**Live pilot skipped under the approved pricing limits.** The [pilot decision](12-pilot-decision.md) proposes a serial public Q1 run with warehouse tools only. The readiness inventory is complete. Live route qualification, billing bounds, per-call reservations and independent evidence collection are unresolved. Neither platform received a billable pilot request. Authorization is limited to the public pilot and cumulative caps above. Verify candidate eligibility, rates and reservation bounds before dispatch.

- **6C → 6A.** Before execution, record the approved public cases, target identities, model settings, cap, run order and acceptance thresholds. Confirm that no frozen batch will change. Require R3-10 through R3-14 before a live S comparison and passed 4F before Snowflake N. Check all Databricks principals against the deployed governance definitions before any Databricks warehouse run. Use existing comparable evidence where possible. Bound any new reference calls within the same approved budget.
- **6A → 6R.** Execute the candidate and any necessary reference runs from separate pinned checkouts, isolated experiments and distinct attempt IDs. Run serially for reliable attribution. Compare only shared capabilities. Evaluate new Snowflake N separately against its approved contract.
- [ ] **6R.** Reconcile the attempt list with trace evidence, warehouse history and gateway usage. Compare tool behavior, task outcomes, latency and spend against the agreed criteria. Explain stochastic variation separately from deterministic errors. A failed pilot returns to the affected phase and requires a fresh candidate.

## Phase 7 · Retire the original implementation

**Deferred until 6R passes.** Keep the original runtime and evaluator available for the reference comparison. Follow the [migration map and rollback procedure](05-migration.md) after live acceptance.

- **7D first.** Update consumers in `pharma_eval/sf`, Snowflake setup and tool checks, `scripts/live/` and `pharma_infra`, including shared role definitions. Prove those entry points import cleanly and run their offline tests. Check the dependency map before handing the branch to all three builders.
- **7A.** Remove old model clients, registry, loop, batch runner and obsolete command wiring. Remove obsolete handler factories in the semantic packages after migrating every caller, including the standalone Neo4j tool command. Remove dependencies only after checking all remaining callers.
- **7B.** Remove retired scoring and report paths. Preserve benchmark-specific checks and archive prior evidence unchanged. Ensure old data remains reviewable through its pinned release.
- **7C.** Update operator and contributor instructions. Rehearse recovery in separate clean checkouts without overwriting checkpoints, experiment data or scored artifacts.
- [ ] **7R.** Repeat the full offline checks and replay the pilot evidence after deletion. Check for stale imports and references. If execution changed, repeat the affected qualification. Cut over between batches with a new manifest. Roll back to the prior pinned build and its own state if the release fails.
