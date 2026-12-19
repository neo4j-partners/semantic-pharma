# Replace the benchmark runtime with LangGraph and MLflow

**[Active goal](next-assignements/README.md) — compare the new LangGraph agent live on Azure Databricks and Snowflake.** Start with empty targets. [Load and validate the four complete Q1 tables](next-assignements/both-todo/SLICE-four-tables.md) on both platforms. Complete the [live implementation checklist](next-assignements/both-todo/DEMO-internal-comparison.md) and record both runs in MLflow. The [CSV](next-assignements/both-todo/assignments.csv) tracks the assignment. Synthetic and historical results cannot complete it. The [full cutover plan](next-assignements/later/CUTOVER.md) is deferred.

**[Start here · Setup and run guide](14-setup-and-run.md)** — copy the Mac commands to install the locked environment, run and replay four offline cases, inspect results and preview the next team assignment.

**Cutover is on hold.** The [18 December review](13-cutover-review.md) compares 18 library versions, tests proposed upgrades and records the remaining release blockers. Run `uv run --locked replacement-project/run.py check` for the Q1 Gateway, concurrent recovery and quote verification tests. These tests use simulated transports. Live execution and retirement of the original commands still require separate decisions.

**Decision** — replace the agent runtime and evaluation framework in full. LangGraph owns section execution and individual conversations. Open-source MLflow GenAI owns experiment evidence and scoring execution. Databricks AI Gateway remains the proven source of authentication and token accounting. The project owns the pharmaceutical tools and the scientific rules of the benchmark.

**Portability rule.** The application defines the fields it needs. The framework chooses how a compatible model returns them. A model-specific request format, parser or SDK schema helper does not belong in the benchmark. Keep the model’s answer free-form for the existing experiment and apply structured output in the isolated blind extractor.

**Try the offline candidate.** From the repository root, run `uv run --locked replacement-project/run.py quickstart`. This uses synthetic data and model responses. The [delivery plan](03-delivery-plan.md) records which additional checks have passed and what still blocks live use.

| Project measure | Proposed baseline |
|---|---|
| Scope | 8 phases, 38 tasks, 30 minutes to 3 hours each |
| Total effort | 73 person-hours, including 7 hours of independent review |
| Elapsed working time | 35 hours first pass with up to three builders, lead coordination and independent review. Allow 42–45 hours with contingency. |
| Excluded time | External waits, approvals, upstream Snowflake graph provisioning and data loads |
| Status | **28 of 38 tasks accepted**, representing 57 of 73 estimated hours (78%). [Offline qualification](03-delivery-plan.md#phase-5--qualify-the-candidate-offline) passed at `eaa418e2` and was repeated at `b0c1c070`. The [live pilot](12-pilot-decision.md) was skipped. The original runtime remains available. |
| Reference | `25c02e52`, the same tree as `27a5815f`. See the phase 0 review for lock and fixture digests. |

## Inspect the offline example

A successful run returns the synthetic answer 42, an eligible extraction, strict score 1 and no policy break. The output directory is private. Keep the database and raw artifacts out of Git.

| Evidence | What to check |
|---|---|
| `manifest.json` and `dataset.json` | The frozen inputs and the local MLflow dataset used to score them. The example uses a synthetic commit pin. |
| `checkpoints.db` and `attempts.json` | Separate LangGraph conversation state and ordered MLflow trace IDs. A continuation retains the same attempt. |
| `audits.json` and `observations.json` | Policy evidence and the validated extraction consumed by [offline replay](../src/pharma_eval/evaluation/replay.py). |
| CLI output | `policy_break` refers to the final attempt. `any_policy_break` also includes prior attempts. Inspect both before reporting. |

Use one evaluator per isolated MLflow experiment. Replaying the same evidence sequentially verifies the stored assessment. The command holds `candidate.lock` across recovery and publication. Direct library calls still need exclusive ownership.

## Stop, resume and replay a section

The script creates a fresh private folder and remembers it. Use a fresh run after upgrading. Previous checkpoint databases support replay only. The first invocation pauses after one completed case. The next completes the four scheduled cases for W and K. The last rebuilds the paired result from stored evidence without calling a model or warehouse.

```bash
uv run --locked replacement-project/run.py init
uv run --locked replacement-project/run.py resume
uv run --locked replacement-project/run.py replay
```

Keep the whole directory together, including the section database, owner lock, conversation checkpoints, MLflow tracking store and history snapshot. A partial or inconsistent record needs reconciliation. Do not delete a lock or alter a manifest to force a restart.

The two invented questions exercise checkpoint and reporting behavior. An equal score on this sample says nothing about the relative accuracy of W and K on real questions. The live pilot still depends on the [dispatch limits](03-delivery-plan.md#approved-scope-and-operating-limits).

## Project documents

| Read this | To decide |
|---|---|
| [01 · Architecture and benchmark](01-architecture.md) | How the two graphs, trusted evaluation, warehouse access and module boundaries fit together. Includes the architecture diagram and contributor rules. |
| [02 · Component decisions](02-components.md) | Which native APIs to use, why MLflow was selected and where each library's responsibility ends. |
| [03 · Delivery plan](03-delivery-plan.md) | Who builds what, in which order, with effort estimates, dependencies and phase reviews. This is the progress tracker. |
| [04 · Acceptance tests](04-acceptance.md) | How to test one complete warehouse question and prove benchmark behavior across 13 scenarios. |
| [05 · Migration and rollback](05-migration.md) | What to retire, which callers must move, which cleanup proposals still matter and how to recover from a failed release. |
| [06 · Databricks research](06-databricks.md) | How to switch models behind the gateway while preserving a shared JSON Schema, usage attribution and SQL evidence. |
| [07 · Snowflake research](07-snowflake.md) | How to isolate sessions, match bound statements and qualify the five Neo4j mapping tools. |
| [08 · SDK review](08-sdk-review.md) | Which custom clients to retire with the runtime, which infrastructure already uses SDKs and what to test separately. |
| [09 · Databricks readiness](09-dbx-readiness.md) and [Snowflake readiness](09-snow-readiness.md) | Which platform charges have published rates, which bounds are missing and what to skip. |
| [10 · Caller ownership](10-caller-ownership.md) | Which task owns each of the 135 callers and where to look for hidden consumers. |
| [11 · Snowflake qualification](11-snow-qualification.md) | Which checks are simulated, which evidence is unavailable and why Snowflake N is disabled. |
| [12 · Public pilot decision](12-pilot-decision.md) | Which case to run first if every charge can be bounded and why the current live run is skipped. |
| [13 · Cutover review](13-cutover-review.md) | Tested dependency versions, reproduced failures, fixes, remaining blockers and parallel work assignments. |
| [14 · Setup and run](14-setup-and-run.md) | How to run locally, check configuration, coordinate the team and decide when a live pilot can start. |
| [Team guide](team/README.md) and [launcher](start-agent-team) | How to preview a wave, assign models, run parallel work and review the combined result. |

Preview the first three assignments from the repository root with `./replacement-project/start-agent-team --phase 0 --dry-run`. This reads the plan without opening Codex sessions.

**Team coordinator** — [opopo](03-delivery-plan.md#coordination-and-escalation) owns assignments and release decisions. Ask the relevant peer first about routine work. Send critical questions and final handoffs to opopo.

## Decisions for the team

| Decision | Default | Evidence or owner |
|---|---|---|
| Native agent | Start with LangChain's compiled LangGraph agent. Use an explicit LangGraph graph if tool order or stopping behavior requires it. | Reviewer at 0R checks a two-tool turn, partial failure, refusal and turn limit. |
| Model access | Select a supported chat model in configuration. Keep the gateway for managed runs and allow a local open-weight model for development. | Builder A checks tool calling, limits and request attribution. Do not rebuild sign-in or metering. |
| Structured output | Use the [standard agent response format](02-components.md#portable-structured-output) with a typed schema. Export JSON Schema for independent validation. | Builders A and B verify the same contract using two integrations. Changing models must require no edits to the graph, tools or scorers. |
| Evidence | Use a local SQL-backed MLflow server for development and a separate checkpoint store. Keep evaluation keys outside agent access. | Builder B proves deterministic replay with no warehouse or model access. Review storage access and retention before the pilot. |
| Benchmark parity | Freeze the existing behavior and explicitly name corrections, including missing audit evidence. | Builder C records examples. The reviewer rules on conflicting prose and fixtures before implementation. |
| Arm coverage | Preserve all current warehouse and arm combinations. Qualify Snowflake N separately under the [Round 3 plan](../docs/plans/snowflake-round-three.md). | No four-arm Snowflake claim until the mapping contract, graph and tool comparisons pass. |
| Live validation | A bounded pilot on public questions with an explicit cap and comparison criteria. | opopo records public cases and acceptance thresholds at 6C. The approved project caps are $50 per platform. All gateway usage counts toward Databricks. |
| Release | Switch between batches after matching the reference and rehearsing rollback. | The release owner records the selection at 7R. Separate old and new experiments and checkpoints. |

## Repeat the offline isolation check

Run this from the repository root in the locked environment. It blocks imports of the legacy runtime and scorer before pytest collects the replacement tests. The separate historical reference tests still need the original implementation.

```bash
uv run --locked replacement-project/run.py isolation
```

## Independent review

The team tested portable extraction, audit coverage across failed attempts, governance before inference and historical comparison rules offline. The [delivery plan](03-delivery-plan.md) records each decision. The [Snowflake qualification record](11-snow-qualification.md) identifies the outstanding checks that require recorded evidence or a provisioned graph.

## Time-sensitive dependency

The [Round 3 tracker](../docs/plans/snowflake-round-three.md) targets **December 22, 2026** for R3-06. Capture a restricted sample of how Snowflake records a bound metric and policy call while the original query history is available. Task 4C uses it to verify that one execution is counted once. Continue offline work with synthetic cases if the sample is pending.

## Where to draw the line

Build one native execution path. Do not add a project model interface, SDK wrapper, handler registry, transcript translator, compatibility runner or evaluation engine. Use native tools and scorers for domain rules. If a framework feature falls short, record a failing example and choose a supported design before proceeding.

Keep the existing data generation, infrastructure, warehouse deployment, semantic definitions and Neo4j knowledge logic. Move shared definitions and update direct callers as required. Handle independent resource ownership and teardown fixes on their own schedule.

The strongest release test is a **failed attempt that already executed SQL**. A retry must have its own identity, preserve the earlier query and cost, produce one eligible outcome and remain auditable after the model and warehouse are disconnected. A clean demo alone cannot demonstrate this.

## Handoff for each implementation task

Use the task ID from the delivery plan. Name the files owned, predecessor commit, observable behavior, negative test and applicable A01–A13 checks. Return a focused change with the tested commit, evidence location, unresolved differences and next dependency. opopo records the independent verdict in the tracker on integration. Keep secrets, raw SQL, real traces and sealed materials outside this folder.

**Working-tree note.** The legacy [manifest check](../src/pharma_eval/agent/manifest.py) includes untracked paths outside `docs/`. Run a frozen reference from its own clean checkout. Keep the guard intact.
