# Deferred cutover plan

**Archived scope. No tasks on this page are required for the [internal demo](../README.md).** The independent review, history collection and December 22 capture were for the earlier release plan. Revisit these estimates only if the full cutover resumes.

**Original sequence. Start [A2](A2-request-counting.md), [B2](B2-durable-completion.md) and [D1](D1-session-behavior.md) in parallel, offline.** They address physical sends, recovery after interruption and Snowflake connector behavior. Both live pilots remain **SKIP**. Keep the current runtime available.

[Import the 97 sub-tasks as CSV](cutover-assignments.csv) · [Set up and run](../../14-setup-and-run.md) · [Architecture](../../01-architecture.md) · [Acceptance checks](../../04-acceptance.md) · [Current live decision](../../12-pilot-decision.md)

## First shift

1. Confirm the incoming team. `opopo` coordinates, integrates changes and reconciles both budgets until a successor acknowledges the assignment. `xol` reviews independently. `dbx` and `snow` supply platform evidence. Ryan retains authority over budget changes, retirement and release. Verify actual contacts before sending assignments.
2. Track work in each task file in Git. Fill the owner cells, check off requirements, append a dated [completion report](#completion-report) and have the coordinator record acceptance or blockers. The CSV is an import snapshot. Keep [the original delivery plan](../../03-delivery-plan.md) for milestone changes.
3. Verify a clean `integration/langgraph-mlflow` checkout with [quickstart, check and isolation](../../14-setup-and-run.md). Expect four synthetic cases, zero billed and byte-identical replay. Record the actual base SHA and lock checksum. Preserve unrelated local changes in their original checkout.
4. Give each parallel builder a clean worktree and task branch from that same integration SHA, a separate virtual environment and a private `PHARMA_RUNS_DIR`. Use `run` and focused tests on task branches. [Setup and quickstart](../../run.py#L54-L59) require a named integration or replacement branch. Repeat the full checks on the integrated revision.
5. Send the [assignment brief](#assignment-brief) and confirm shared paths. Start [L1](L1-live-evidence.md) at intake, prioritizing the December 22 Snowflake capture decision. Reuse existing evidence within the [documented authorization](../questions/FUP-QUESTIONS.md#connection-authorization-record). A documented gap can complete the inventory while keeping live activity blocked.

**Models.** Use Sol by default, including coordination, routine implementation, tests, documentation and review. Reserve Astra for the most complex coding and architecture within B2.1–2, C2.2, E1.1–2 and P4.2. See the [tier descriptions](../../team/README.md#models-and-skills), [model IDs](../../team/roster.toml) and [dispatch decisions](../questions/FUP-QUESTIONS.md#people-and-tools). Use the existing Codex allowance only.

**Launcher.** Assign backlog files directly. The [legacy launcher](../../team/README.md#preview-and-prepare) uses one shared working tree and its own roster. The optional `team-review` action in [run.py](../../run.py) consumes Codex allowance for the earlier read-only inventory. Assign [6C](6C-pilot-readiness.md) separately after E2 and L1. No launcher result authorizes a pilot.

## Task directory

The 27 specifications cover eight open [review assignments](../../13-cutover-review.md#next-assignments), ten unfinished [delivery tasks](../../03-delivery-plan.md), eight proposed implementation tasks and one evidence collection task. **P1–P4** make live integration work explicit. **M1–M4** separate caller migration from 7D verification. Recheck proposed scope against the checkout, and close already-satisfied items with evidence. P1–P4 here are work IDs. In the Snowflake tool contract, P1 through P8 refer to semantic tools.

| Wave | Task and specification | Effort | Depends on | Initial state | Outcome |
| --- | --- | ---: | --- | --- | --- |
| Intake | [L1 · Collect platform and budget evidence](L1-live-evidence.md) | 120 min | None | Ready | Record platform evidence, budget gaps and the time-sensitive capture decision. |
| 1 | [A2 · Request counting](A2-request-counting.md) | 150 min | None | Ready | Count physical sends and expose retry behavior. |
| 1 | [B2 · Durable completion](B2-durable-completion.md) | 180 min | None | Ready | Persist one recoverable record before claiming completion. |
| 1 | [D1 · Snowflake session behavior](D1-session-behavior.md) | 150 min | None | Ready | Isolate driver changes and prove session behavior. |
| 2 | [C2 · Native evaluation](C2-native-evaluation.md) | 180 min | B2 | Waiting | Publish through one native MLflow evaluator. |
| 2 | [D2 · Package Snowflake commands](D2-packaging.md) | 120 min | D1 | Waiting | Prove installed commands or document checkout requirements. |
| 2 | [E1 · Lifetime spend](E1-lifetime-spend.md) | 180 min | A2 B2 D1 | Waiting | Bound overlapping charges and prevent restart from resetting limits. |
| 3 | [P1 · Gateway route and usage evidence](P1-gateway-evidence.md) | 150 min | A2 E1 | Proposed | Qualify model settings and reconcile all Gateway invocations. |
| 3 | [P2 · Databricks governance and independent SQL history](P2-databricks-evidence.md) | 150 min | A2 E1 | Proposed | Verify Azure controls and collect independent SQL evidence. |
| 3 | [P3 · Snowflake W sessions and independent SQL history](P3-snowflake-evidence.md) | 150 min | D1 D2 E1 | Proposed | Verify Snowflake W roles, public key and query history. |
| 4 | [P4 · Integrate the guarded public pilot command](P4-pilot-command.md) | 180 min | P1 P2 P3 C2 E1 | Proposed | Connect the gated operator command and rehearse with fakes. |
| 5 | [E2 · Integration verification](E2-integration-verification.md) | 120 min | P4 D2 | Waiting | Verify the integrated revision and wheel offline. |
| 6 | [6C · Assemble the public pilot evidence](6C-pilot-readiness.md) | 60 min | E2 L1 | Waiting | Refresh scope, rates and per-platform readiness evidence. |
| 7 | [R · Decide whether each leg may start](R-independent-review.md) | 60 min | 6C | Waiting | Independently decide PROCEED or SKIP for each leg. |
| 8 | [6A · Run only independently eligible public legs](6A-limited-live-pilot.md) | 90 min | R | Skip | Run only eligible public Q1 legs in sequence. |
| 9 | [6R · Evaluate outcomes and decide whether to hold](6R-pilot-decision.md) | 60 min | R 6A | Conditional | Classify actual results or document a hold if skipped. |
| 10 | [M1 · Snowflake callers](M1-snowflake-callers.md) | 90 min | 6R | Deferred | Finish Snowflake, setup and shared role migrations. |
| 10 | [M2 · Active commands](M2-active-commands.md) | 180 min | 6R | Deferred | Move active operational commands and preserve safeguards. |
| 10 | [M3 · Question utilities](M3-question-utilities.md) | 120 min | 6R | Deferred | Remove legacy dependencies in validation and leak checks. |
| 10 | [M4 · Historical callers](M4-historical-callers.md) | 150 min | 6R | Deferred | Separate historical R5 and Genie reproduction from active code. |
| 11 | [7D · Downstream callers](7D-downstream-callers.md) | 120 min | M1 M2 M3 M4 | Deferred | Verify all downstream callers and remaining imports. |
| 12 | [7A · Runtime retirement](7A-runtime-retirement.md) | 120 min | 7D | Deferred | Retire the superseded runtime and command routes. |
| 12 | [7B · Evaluator retirement](7B-evaluator-retirement.md) | 120 min | 7D | Deferred | Retire old scoring after replay and provenance parity. |
| 12 | [7C · Operator handoff](7C-operator-handoff.md) | 120 min | 7D | Deferred | Document the supported path and rehearse rollback. |
| 13 | [7R · Cutover](7R-cutover.md) | 60 min | 7A 7B 7C | Deferred | Verify the release and decide at a batch boundary. |
| Side 1 | [4C · Reconcile Snowflake bound history](4C-snowflake-history.md) | 75 min | None | Blocked | Qualify recorded Snowflake S history and sessions. |
| Side 2 | [4F · Qualify Snowflake N](4F-snowflake-n-qualification.md) | 60 min | 4C | Blocked | Qualify the five-tool Snowflake N contract and parity. |

**Scheduling.** Work in the same wave can run concurrently when paths are disjoint. With three builders, give M1 and M3 to one builder sequentially and M2 and M4 to the other two. The side track can proceed when the recorded R3-06 fixture and upstream deliverables become available. Flag the [December 22 evidence target](../../11-snow-qualification.md) during intake. Missing S or N evidence does not block the warehouse-only W pilot.

**Estimates.** XS covers 1–30 minutes, S covers 31–60 and M covers 61–120 per sub-task. Each file totals at most three hours. These are new remaining-work allowances. The original plan's 78% measures its original scope. The 4C estimate covers the remaining recorded checks. The 6C estimate allows a fresh review of the integrated build.

| Scope | Person-hours | What the estimate assumes |
| --- | ---: | --- |
| Work through R including L1 | 32 h 30 min | The 15 h 30 min dependency path assumes L1 fits alongside engineering. Shared staff, missing evidence and rework can extend elapsed time. SKIP is a valid outcome. |
| Conditional pilot and verdict | 2 h 30 min | One operator, serial execution and evidence ready for review. |
| Deferred caller migration and retirement | 18 h | M1–M4 plus 7D, 7A–7C and 7R. Requires passed 6R and separate retirement sign-off. |
| Separate Snowflake S and N qualification | 2 h 15 min | Upstream implementations and recorded evidence already available. |
| **All listed work** | **55 h 15 min** | Excludes external waits, upstream construction, approvals, remediation and any additional qualification. |

## Baseline to preserve

Record the exact commit each builder starts from. The last application-code revision at handoff is `f62248707ccf3b5ad4d1fad9f5fc8f4bb67b97a0`. Its committed `uv.lock` SHA-256 is `12c0bb2bb74d22754d9f981990e7cd9bab89764cea44afc7c62cf6c08b8be08b`. [Prior verification](../../13-cutover-review.md#verification-after-corrections) includes 783 isolated tests with the original dependencies. The larger working-tree run used a different PyArrow version. E2 must report fresh results on the actual candidate.

| Completed offline | Preserve | Still open |
| --- | --- | --- |
| [A1 · Pinned Q1 schema](../../../tests/pharma_eval/replacement/gateway/test_q1.py) | Free-form answers, separate blind single-pass scalar v2 ToolStrategy and exact model pins. | Provider capability, physical sends and authoritative usage. |
| [B1 · Atomic claims](../../../tests/pharma_eval/replacement/attempts/test_claims.py) | Manifest-bound claims in the LangGraph checkpoint database, exclusive command ownership and replay-only older stores. | Durable completion and project-wide exposure across fresh stores. |
| [C1 · Value support](../../../tests/pharma_eval/replacement/accuracy/test_support.py) | Withhold unsupported values under value-v2. Preserve quote-v1 historical replay. | One native MLflow writer and evidence-preserving replay. |

Use official SDKs directly. Keep orchestration in LangGraph and use standard LangChain structured output. Retain project-specific governance, scientific scoring and evidence rules. Avoid provider-specific parsers, compatibility wrappers and duplicate evaluation paths.

## Shared files and decisions

| Area | Editing order | Agreement before integration |
| --- | --- | --- |
| Execution and evidence | B2 owns `benchmark.py`, `candidate.py` and recovery changes first. C2 owns scoring and replay next. E1 owns `budget.py` and coordinates scheduler edits. P4 integrates last. | One durable identity per attempt, no duplicate feedback and no repeat of an uncertain paid action. |
| Model and transport | A2 measures the send boundary. P1 takes `gateway.py` next. P2 owns Azure statements. | Separate logical operations, physical sends, server executions and billable invocations. |
| Warehouse sessions | D1 uses an isolated lab. P2 and P3 split platform-specific work. One integrator merges shared `warehouse/sql.py` changes in P2 then P3 order. | Exact IDs and independent history for the pilot, with retained historical replay behavior. |
| Packaging and retirement | D2 documents supported installation modes. One integrator edits shared entry points, dependency files, test configuration and lock across P4 and phase 7. | Record supported commands, checkout requirements, dependency decisions and rollback pins. |

Ask peers first about interfaces or test conflicts. Escalate unresolved design changes, inconsistent evidence, policy risks, unexpected cost or irreversible work to the coordinator. Keep other assignments moving. Route requests outside existing authority to the project owner.

## Decision record

Copy one row per leg into the dated project record. Replace each missing field with a private evidence reference or a specific blocker. Keep the earlier decisions for audit.

| Leg | Current decision | Required evidence | Action to reopen |
| --- | --- | --- | --- |
| Azure Databricks W | SKIP | Exact Gateway route, pricing and invocation bounds, deployment checks, complete statement IDs and bounded warehouse lifetime. | Verify P1, P2, P4 and the common ledger before R. |
| Snowflake W | SKIP | Shared Gateway coverage, actual session roles, exact query IDs, auditor visibility, warehouse and cloud services bounds. | Verify P1, P3, P4 and the common ledger before R. |

Record timestamp, reviewer, coordinator, scope, SHA and lock, configuration digest, rate sources and expiry, prior spend, open exposure, maximum new charge, remaining headroom, evidence references, decision and invalidation conditions. R decides eligibility. A skipped 6A gets an explicit zero-dispatch record. 6R judges outcomes. Only a pass for the required scope and separate retirement authorization open the migration work. 7R requires release authority before a switch.

- Keep cumulative charges within **$50 Databricks including every Gateway call for both platforms** and **$50 Snowflake**. No transfers, extra paid services or resets. Use the existing Codex allowance only. Use verified applicable published on-demand rates as ceilings and skip unpriced work.
- The approved pilot covers public Q1, MARKET_ACCESS, W, Azure first and Snowflake only if independently eligible. One worker and one attempt per eligible leg. At most one physical task SQL submission, two physical answering requests and one physical blind extraction. Price setup, audit and shutdown separately. No automatic retries, redirects, sealed runs, full campaign or production deployment.
- On unknown spend or a disputed send, stop dispatch, preserve the ledger and adjacent `.witness`, retain the evidence and reconcile independently. Never reset state to get a fresh allowance. Use the [migration and rollback procedure](../../05-migration.md) for release recovery.

## Assignment brief

> Take task **[ID and file]** on **[revision]**. Read the scope and prerequisites first. Claim the agreed rows, confirm shared paths with peers and work only within the stated authority. Preserve existing edits. Reproduce the starting behavior, implement or verify each requirement, and report the evidence below. Stop the affected operation on uncertain spend, missing evidence or a scope conflict. Send critical unresolved questions to **[incoming coordinator]**.

## Completion report

| Field | Required handoff |
| --- | --- |
| Assignment | Task and sub-task IDs, owner, independent reviewer, status, elapsed time and next dependency. |
| Revision | Base and result SHA, lock digest, changed paths, configuration or fixture pins and intentional behavior changes. |
| Proof | One result per finish condition, exact checks run, success and failure counts, exclusions, warnings, negative cases and replay evidence. |
| Safety | External sends, charges and open exposure by platform. Include zeros when verified. Keep credentials, raw SQL, traces and identities private. |
| Decision | Accepted, changes required or blocked. Name the next action, blocker owner, recovery path and evidence needed to reopen. |

A builder marks work ready for review. The reviewer verifies the finish conditions against the exact revision. The coordinator records acceptance and releases dependent tasks. Reopen affected checks when a shared contract, dependency or candidate pin changes.
