# Target architecture

**Deploy once and run only the selected arms.** The proposed pipeline prepares data and services. The benchmark reads the verified releases it needs and runs the selected arms. A developer can add a new prompt or retrieval method without changing the scheduler, gateway or core scorer.

Use the [module layout](#recommended-module-layout), [knowledge design](#knowledge-layers) and [interface map](#where-the-interfaces-belong) to divide the work. The [architecture review](architecture-review.md) describes today's code. The [refactor plan](architecture-refactor-plan.md) tracks tasks and acceptance tests.

## Problems and proposed fixes

| Name | Criticality | Problem and impact | Proposed fix | Proof it works |
| --- | --- | --- | --- | --- |
| Arm selection | Critical | [The CLI](../../src/pharma_eval/candidate.py#L875) offers fixed demos. Moving it into `bench` still leaves no way to request only N. | Add a benchmark command. Pass the chosen arms to the existing [Phase](../../src/pharma_eval/experiment.py#L57) before scheduling. | N alone runs every planned question once per section. W never runs. |
| Adding an arm | Critical | [Validation](../../src/pharma_eval/tool_context.py#L16), [tool setup](../../src/pharma_eval/arms.py#L66) and the [model gateway](../../src/pharma_eval/gateway.py#L309) each know arm names. A new arm can pass setup and fail on its first model call. | Give each arm one typed definition. Use the same list for validation, plans and gateway checks. Replace the fixed `Arm` type with an ID checked against that list. Keep its setup code separate. | A test arm using existing tools runs alone and beside W without edits to the runner or gateway. |
| Answer key access | Critical | [experiment.py](../../src/pharma_eval/experiment.py#L285) defines plans and reads answer keys. An import rule alone cannot hide those keys. | Put key loading and trusted datasets under scoring. Pass only `PublicQuestion` to execution. | A test key stays out of prompts, tool inputs and the answer extractor. |
| Service setup | High | [Arm setup](../../src/pharma_eval/candidate.py#L325) accepts clients the caller already created. Choosing tools alone cannot prevent unused sign-ins. | Open only the services the plan needs. Keep mandatory access checks separate from optional tools. | W runs on Databricks without Neo4j, Genie or Snowflake credentials. |
| Deployment | High | Snowflake builds its layer inside evaluation. Other targets use separate commands. The runner has no common record of which sources are ready. | Use one deployment pipeline. Give each target its own implementation and its own verified release. | A W/N run checks the warehouse and graph versions before the first model call. |
| Subset results | High | [The rehearsal](../../src/pharma_eval/rehearsal.py#L552) assumes B3 for multiple results. [Analysis](../../src/pharma_eval/analysis.py#L118) has separate rules for Genie and Snowflake. | Report each selected arm first. Run only approved comparisons with matching evidence. | A solo run gives scores and costs. A missing comparison has a reason. |
| Resume and replay | High | [Replay](../../src/pharma_eval/evaluation/replay.py#L432) checks the whole saved schedule. Filtering jobs after saving it makes a smaller run look unfinished. | Save the selected schedule and its inputs before dispatch. Give a changed selection a fresh run. | Resume rejects a changed arm list before any model call. |
| Tool safety and audit | High | [SQL access](../../src/pharma_eval/tools/warehouse.py#L122), [audit](../../src/pharma_eval/evaluation/audit.py#L247) and [reports](../../src/pharma_eval/reporting.py#L790) interpret arm names separately. A new tool can lack an audit rule. | Require a reviewed access rule, evidence format and [name removal rule](../../eval/grader/scrub.yaml) for each new tool. | Missing rules stop setup. Missing evidence leaves the strict score unknown. |
| Package moves | High | The [wheel](../../pyproject.toml#L75) lists packages and data files explicitly. Moving them can break an installed command while source tests pass. | Update entry points, package lists and resource paths in the same change. | Install the wheel outside the checkout and run an offline case. |
| Knowledge consistency | High | Shared tool names can hide different definitions, query results or role restrictions. | Freeze common inputs. Check the facts each tool returns and record gaps. | A changed definition blocks the affected comparison. Unrelated arms still run. |
| Shared code | Medium | [Snowflake tools](../../src/pharma_eval/tools/snowflake.py#L36) import Databricks logic. Cloud connection code lives beside [Parquet checks](../../src/pharma_load/report.py#L31). | Share common tool logic below both platforms. Keep file checks and load reports in `pharma_load`. | Platform tools can load independently. Client code has no loader dependency. |

## Plain English overview

- **Arm:** One way to answer a question. W uses warehouse tables. K adds written knowledge. D adds Databricks tools. N adds Neo4j tools. G uses Genie. S adds Snowflake tools.
- **Interface:** The agreement between two modules. It says what one sends, what the other returns and how each handles failure.
- **Contract test:** One test that runs against every implementation of an interface. Both warehouses must report a timeout in the same way, even when their drivers return different errors.
- **Warehouse:** The system that runs queries. The proposed `--platform` option chooses a registered warehouse. Start with Databricks and Snowflake.
- **Source:** Where data comes from. Fabric can supply tables for a Databricks query.
- **Deployment target:** A system the pipeline prepares or checks. Neo4j is a target when an arm needs graph tools.
- **Plan:** The arms, questions, sections and limits for one run. Each section runs each question once per selected arm.
- **Manifest:** The saved record of the plan and the exact code, data, prompts and tools used.
- **Comparison:** A separate calculation over matching results. Asking for N alone should never add W or charge for it.
- **Runner:** The scheduler that dispatches public jobs, handles retries, tracks costs and recovers interrupted runs.

## How a run should work

These examples show a proposed command. Today `pharma-candidate` runs an offline W demo, a W/K rehearsal or a live W-only Q1 check. Keep those commands and the [public pilot restrictions](../../src/pharma_eval/experiment.py#L126) intact.

```sh
pharma-benchmark plan --platform databricks --arms N --questions Q1,Q2 --sections 2
pharma-benchmark run --platform databricks --arms W,N --questions Q1,Q2 --sections 2
```

1. **Preview the work.** Use one planner for both commands. The first example shows four planned runs and the services they need. It opens no connections. The second schedules eight runs before retries.
2. **Reject invalid requests early.** Require one platform and an explicit, nonempty list of unique arms. Reject unknown IDs and unsupported combinations such as N on Snowflake. Show the valid choices before opening a session.
3. **Prepare only selected arms.** Before execution and resume, check each required target against its [verified release](#one-deployment-pipeline-for-all-sources) and verify current access. This check is read-only and needs only benchmark credentials. Build once per arm and role. Command setup owns session lifetimes. N needs the graph. G needs Genie and a space. S needs its own Snowflake reader session. Keep the [Databricks access checks](../../src/pharma_eval/tools/preflight.py#L13) for every role, even for G alone. Close sessions on success and failure.
4. **Save the plan.** Use `Manifest` to record the ordered selection, seed, questions, sections, model, prompt and tool versions, data, limits and comparison rules. Give the manifest a version. Save each selected arm's definition, the exact release reference for each required target and the versions of the artifacts used. Show unused services in the preview. Adding an unrelated target leaves the saved plan unchanged. Reject a manifest in any other format version.
5. **Run and recover.** Pass the saved plan to [run_section](../../src/pharma_eval/benchmark.py#L741). Keep its budget checks, retries and checkpoints. Paid runs take one job at a time, with one cost ceiling per attempt for every arm in a section. Resume only against the same plan after fresh checks. Replay grades saved evidence offline using the rules saved with the run.
6. **Show what happened.** List planned, completed, failed and unscored runs per selected arm. Show cost and how many questions contributed to each score. Mark interrupted runs incomplete. Keep omitted arms out of score totals.

**Keep run choices separate from comparison rules.** B3 is a set of approved Databricks comparisons. It includes W against N. Keep its [statistical correction](../../src/pharma_eval/analysis.py#L226) when other pairs are absent. The Genie comparison requires a separate 30-question sample. A smaller G run can still show its own results. Use the arm list to decide what can run. The [Snowflake comparison list](../../src/pharma_eval/analysis.py#L29) includes N even though Snowflake rejects it.

## What to redesign completely

Replace the following design choices during the refactor. Preserve tested calculations, access checks and recovery rules behind the new interfaces.

| Priority | Current problem | Target design | Test that proves the change |
| --- | --- | --- | --- |
| Critical | [Platform](../../src/pharma_semantic/shared/tool_contract.py#L62) serves several purposes. Fabric supplies data. Neo4j supplies a graph. Neither is a benchmark warehouse. | Model the data source, deployment target, query warehouse and arm separately. Express dependencies as required services and datasets. | A new supply source requires no new arm or warehouse ID. |
| Critical | [Snowflake history](../../src/pharma_eval/evaluation/snowflake_history.py#L333) accepts N. [Run validation](../../src/pharma_eval/tool_context.py#L19) rejects it. [Reporting](../../src/pharma_eval/reporting.py#L701) indexes a fixed map by arm ID. | Use one eligibility check for every run. Save a description of the selected tools and evidence rules with the run. Replay uses the saved description. | Reject N on Snowflake today. Produce a full report for a new arm X. |
| Critical | The existing command combines [demo setup, live runs, private grading and CLI code](../../src/pharma_eval/candidate.py#L576). | Give the command ownership of setup and handoffs. Give the runner only public jobs and an execution function. Keep simulations and Q1 restrictions in separate entry points. | The scheduler runs without loading keys, fake answers or the Q1 configuration. |
| High | [Prompts](../../src/pharma_eval/prompts.py#L155) replace Databricks text for Snowflake. The [Snowflake compiler](../../src/pharma_eval/sf/compile.py#L33) imports Databricks internals. | Give tables stable logical names. Each platform maps them to physical names and supplies its own prompt section. Share neutral compiler inputs. | Build either platform without importing the other. Compare saved prompt text and compiled outputs. |
| High | [Principal](../../src/pharma_eval/warehouse/principals.py#L141) carries provider credential settings. [Arm setup](../../src/pharma_eval/arms.py#L124) reads the environment. | Resolve configuration once at startup. Pass a public identity to the runner. Keep credentials, SDKs and session reuse inside each client. | Preview works without credentials. Two same-name users with different sign-ins never share a session. |
| High | [Governance](../../src/pharma_eval/warehouse/governance.py#L1) combines the policy definition with live inspection. Moving it into the agent makes the auditor depend on the agent. | Keep policy definitions independent. Give deployment, runtime enforcement and audit separate checks against the approved policy version. | A missing mask blocks execution. Missing evidence cannot produce a passing audit. |
| High | [Evidence](../../src/pharma_eval/tool_context.py#L130) depends on LangChain messages. [Scoring](../../src/pharma_eval/evaluation/scorers.py#L14) imports MLflow. | Convert framework objects at the edges. Pass typed observations to the scorer and map scores to MLflow only when publishing. | Calculate a score from a saved fixture without a tracker, model or warehouse. Preserve unknown verdicts. |
| High | [Stage B setup](../../src/pharma_eval/warehouse/stage_b_azure.py#L53) and [Snowflake setup](../../src/pharma_eval/warehouse/stage_b_snowflake.py#L48) import evaluation for more than the ledger. | Move slice types to contracts, data checks to the loader, configuration and names to settings, session helpers and credentials to clients, and charges to the shared ledger. | Infrastructure and evaluation load independently. An unresolved charge blocks both after restart. |
| Medium | Shared types sit alongside CLI helpers, hashing and SQL conversion. | Keep only shared schemas and validation in contracts. Put execution in its owning module. Keep the dataset manifest, deployment release and run manifest distinct. | Importing shared records loads no SDK, reads no environment and opens no files. |

Reuse the scheduling algorithm, SQL guard, row limits, tool schemas, budget accounting, recovery checks, scoring formulas and statistics. Replace the assumptions around these functions one at a time. Match recorded results before deleting each old path.

## Recommended module layout

Organize modules around the work they own. The planner and grader read the same public definitions without loading the agent. The deployment pipeline and benchmark exchange records without importing each other.

![One deployment pipeline prepares Databricks, Fabric and OneLake, Snowflake and Neo4j. Verified releases connect the selected targets to the benchmark.](diagrams/target-modules.svg)

```text
pharma_settings/       Configuration, resource names, roles and repo root
pharma_data/           Seeded data and golden answer generation
pharma_infra/          Provisioning, teardown and Stage B setup
  deploy/              Plan, apply and verify selected deployment targets
    targets/           databricks.py, fabric.py, snowflake.py, neo4j.py
pharma_contracts/      Dataset types, deployment requests and verified releases
pharma_budget/         Shared ledger, reservations and settlement
pharma_load/           Data loading, table checks and fingerprints
pharma_semantic/       Shared knowledge and platform-specific compilers
  shared/              Knowledge model and common compiler inputs
  databricks/          Unity Catalog and Genie
  snowflake/           Snowflake catalog and semantic layer
  neo4j/               Graph build and checks
pharma_clients/        Connections and drivers used by deployment and evaluation
  azure/ databricks/ fabric/ neo4j/ snowflake/ sql/
pharma_eval/
  contracts/           Arm and warehouse definitions, public inputs and evidence
  cases/               Question selection, Phase, Scenario and Manifest
  agent/               Shared model loop, gateway, prompts and tool wrappers
    arms/              One builder per arm, each returning ArmInputs
    tools/             Platform tool logic and wrappers
  bench/               Scheduler, retries and recovery for public jobs
  cli/                 Wire the benchmark, offline demo and Q1 commands separately.
                       Check required targets before a run
  adapters/            Framework messages, tracking and saved evidence
  scoring/             Private keys, datasets, audit, replay, scores and reports
scripts/               Thin wrappers around package APIs
```

- **Shared definitions:** Keep benchmark types local to evaluation. Reserve `pharma_contracts` for types used by several top-level packages. Keep SDKs, live clients and answer keys out of both sets of definitions.
- **Shared rules:** Both the agent and the auditor need [the same access rules](../../src/pharma_eval/evaluation/audit.py#L25). Put those rules in a neutral module. Let the auditor check saved evidence without loading agent tools.
- **Private data:** Let a small command module coordinate execution and grading. Block imports of scoring and golden answers from arm builders, public cases and the scheduler. Keep [tracking isolation](../../src/pharma_eval/candidate.py#L576) ahead of MLflow imports.
- **Independent checks:** Builders declare tools. The auditor owns the rules that check them. A new arm can reuse an approved policy. A new tool needs independent rules before its evidence can count.

### Layers and dependency direction

Settings and shared contracts are the foundation. Budget and clients use shared records. Data generation depends on settings and contracts. Loaders and semantic compilers use clients and common records. Infrastructure composes these APIs and the budget to deploy a release.

Evaluation contracts are the foundation for public cases, agent execution and grading. The agent uses clients, shared knowledge and public contracts. The scheduler uses cases, contracts and budget with an injected execution function. Scoring reads cases and evidence and checks policy and history independently. The commands coordinate execution and grading. Deployment and evaluation exchange requirements and releases through shared records. Import rules enforce these dependencies.

### Fairness rules

Carry the existing import contracts into the new layout and test the data flow as well as imports.

- **Candidate blind:** Block imports of scoring, analysis, reporting and golden answers throughout the agent, builders, public cases and scheduler. Command coordination can invoke execution and grading. Only public inputs reach execution. The extractor receives public item definitions and candidate answers. Load private facts separately for scoring.
- **Evaluation arm neutral:** Scoring uses shared policy, public evidence and versioned history checks. Keep platform tools and platform semantic layer dependencies out of its calculations.
- **Arms independent:** Databricks, Snowflake and Neo4j tools share neutral logic. Each platform implementation loads independently.
- **Tool safety:** Preserve the SQL guard and the live Q1 demo's four-table limit. Review access rules, audit rules and identifying-name removal independently. Missing evidence yields an unknown strict verdict. Preserve mandatory deployment controls and role checks even for arms with fewer tools.

## Knowledge layers

**Give each compiler the same version of the business facts.** Today the [knowledge layers](../knowledge-layers.md) share many definitions, while [Snowflake also loads native model files](../../src/pharma_semantic/shared/native.py#L47). Matching tool names alone cannot establish that two arms see the same facts. Verify what the tools return for the same request and role.

### From source files to a verified release

1. **Freeze the inputs.** Start with the [manifest catalog reader](../../src/pharma_semantic/neo4j/catalog.py#L28). In `pharma_semantic/shared/`, combine the catalog, curated YAML, metric definitions, policies, approved queries, reference index and as-of date into a versioned `KnowledgeBundle`. Preserve stable logical IDs for tables, columns and business concepts. Keep answer keys, holdout text and sampled warehouse rows out.
2. **Build each layer independently.** Map logical IDs to physical names in each platform compiler. Keep native SQL, Cypher and platform settings local. Check any native overrides against the shared definitions. A conflicting formula or missing mapping must identify the affected metric or table. Fabric supplies data through the load pipeline.
3. **Record what was built.** Each compiler returns a `LayerArtifact` with its input digest, platform-specific inputs, output digest and supported features. Keep separate hashes for independently selectable features. A Genie-only change should leave an otherwise unchanged D build usable.
4. **Verify what was deployed.** The deployment adapter checks the actual target and records evidence in that target's `VerifiedRelease`. For example, a Databricks compile hash describes generated files. A Neo4j snapshot describes a graph export. Check each against its own expected version. Comparing those two hashes would say nothing about equivalent answers.

### What each arm needs

Every arm keeps the applicable dataset, role and access checks. Require only the additional knowledge selected below.

| Arm | Additional requirement | What to verify |
| --- | --- | --- |
| W | None | Base descriptions stay free of curated answers and semantic annotations. |
| K | Approved knowledge rendered as prompt text | Save the rendered text digest. Exclude private audit fields and graph implementation details. |
| D | Unity Catalog tools and their dependencies | Verify the required functions, metadata, reference data and metric views independently of the Genie space. |
| N | Neo4j graph and referenced warehouse data | Check database identity, graph snapshot and reference versions. Metrics and some reference lookups still use the warehouse. |
| G | Genie space and the objects it uses | Verify the space identity, exported configuration and approved examples. |
| S | Snowflake layer and isolated reader | Verify the frozen catalog, native mapping, deployed objects and correct session role. |

**Test the facts behind the eight paired tools.** Extend the [D and N coverage tests](../../tests/pharma_semantic_databricks/knowledge_parity/test_item_parity.py#L183) with fixed requests and independent expected values. For example, a join test should check that the NDC transformation strips dashes. A policy test should check the outcome for an allowed role and a restricted role. Normalize platform names before comparing. Record unsupported or unverified cases explicitly. The [Snowflake tool check](../../semantic/snowflake/README.md) established that calls completed. Answer equivalence remains open.

**Treat search as an experiment.** Keep the [shared word matcher](../../src/pharma_semantic/shared/concept_match.py#L113) as the baseline. The [neocarta comparison](../layer-design.md#refactor-recommendation) suggests two independent trials. A catalog connector can propose metadata changes for review. A search index can support a separate arm using the same frozen graph. Keep index data outside the exported graph, record its version and change only the retrieval method. Neither experiment is required for the [refactor](architecture-refactor-plan.md#knowledge-layer-work).

## One deployment pipeline for all sources

The pipeline moves Snowflake catalog preparation and compilation from [`pharma_eval/sf`](../../src/pharma_eval/sf/cli.py) into the semantic layer, fingerprints into the loader, connections into clients and deployment checks into infrastructure. It also moves the code that [applies the Databricks deploy plan](../../src/pharma_semantic/databricks/deploy_live.py) into the Databricks adapter. Preserve the `pharma-sf` and `pharma-dbx` commands through their entry points. Build both warehouse implementations in parallel against recordings. Only [live Snowflake operations](../../snowflake.md#status) stay paused.

**Deploy once and reuse the result.** A deployment prepares data and services. A benchmark chooses arms and checks that their requirements are met. Choosing N must never trigger a graph rebuild. Choosing W must never deploy a Genie space.

1. **Plan offline.** Accept explicit targets or the requirements from a benchmark preview. Combine the selected arms' requirements with the data the questions need. Include dependencies once. Check the plan against a strict schema and a fixed list of step types. Show the order, the reason for each step and any resource that would be replaced.
2. **Apply the approved plan.** Confirm the target identity, ownership and input versions. Check the ownership record before each update or delete. Refuse to replace a frozen release unless the command has the replace option and an authorized principal. Run independent steps in parallel when they touch different resources. Keep sign-in, SQL, API calls and Cypher inside each target's implementation.
3. **Verify each target.** Read back the deployed state. Check the data, access controls and selected services. A failed or uncertain step blocks the affected capability and its dependents. Record the failure and recheck actual state before retrying. Keep independently verified capabilities available.
4. **Publish one verified release for each target.** Save the environment, target ID, dataset hash, plan version and verified capabilities. Give each artifact its own digest, inputs, dependencies and evidence. Omit unverified capabilities. Keep credentials and answer keys out of the record.
5. **Check before running.** The benchmark runs its own read-only check, because evaluation cannot import `pharma_infra`. Before execution and resume, use benchmark roles to verify current permissions, masks, filters, target identity, dataset and required services. Collect failures and stop before model dispatch on a mismatch, denied read, missing result or timeout. A saved release proves build facts only. Budget any billable checks.

**Match only the dependencies in use.** Pin the original release ID and digest for provenance. Verify the integrity of that record. Compare current state with the selected artifact versions and their prerequisites. Check that the warehouse, graph and any external data agree on the expected environment, data and shared knowledge versions where applicable. A new Genie export requires G to be checked again. W, K and D remain usable when their own requirements still match.

**Keep release records private.** Store local records in a git-ignored directory. Store shared records in a private Unity Catalog volume in the Azure Databricks workspace, with one folder per release ID. Retrieve the original immutable record by digest from a clean checkout. Keep public examples sanitized.

| Target | What the adapter prepares | What it verifies |
| --- | --- | --- |
| Fabric / OneLake | Load supply tables and refresh the SQL endpoint. | Compare the tables with the source manifest. When Databricks uses federation, check the foreign catalog after both sides are ready. |
| Databricks | Load warehouse tables, restore governance after reload, then prepare the requested Unity Catalog features or Genie space. | Check table fingerprints, masks, row filters and each requested service. |
| Snowflake | Use the loaded supply copy and frozen catalog. Build the semantic layer when S needs it. | Check the actual database, data fingerprints, secure views and S's separate reader when selected. Keep live work paused. |
| Neo4j | Build the graph from catalog metadata, shared knowledge and imported references. | Confirm the expected database ID before any replacement. Check node and relationship counts and record the graph snapshot. |

**Example.** W and N on Databricks share one warehouse deployment. N adds a graph. A supply question can also require Fabric and a verified foreign catalog. W alone reads only the warehouse release and never opens Neo4j. On Snowflake, supply data comes from a [loaded copy](../../snowflake.md#what-was-never-done). The plan follows the actual data path.

**Keep custom steps local.** Each target implements `DeploymentTarget` with three operations. `plan` returns ordered steps and prerequisites. `apply` runs a reviewed step and records its result. `verify` returns evidence for a specific target and version. A target can verify an existing source without writing to it. Fabric needs no semantic compiler. Neo4j keeps its graph API.

## Where the interfaces belong

The table gives proposed paths under `src/`. Use frozen dataclasses for internal values, Pydantic at external boundaries and typed records between modules. Failed reads raise errors and empty results have their own representation. Agree on the exact signatures and tests in [stage 1](architecture-refactor-plan.md#stage-1-contracts-and-clients). A typed function or record is enough when a module only passes data.

| Interface | Proposed home | Who uses it | What to agree on |
| --- | --- | --- | --- |
| Deployment targets | `pharma_infra/deploy/base.py` | The pipeline calls `DeploymentTarget` for each required source. | Plan offline, apply approved steps, verify the result and surface partial failures. |
| Deployment handoff | `pharma_contracts/deployment.py` | The planner exports requirements. Deployment publishes a `VerifiedRelease` for each target. The benchmark validates the ones it needs. | Match the dataset, target identity, environment and selected artifact dependencies. Keep deployment code out of evaluation. |
| Check before a run | `pharma_eval/cli/readiness.py` | Command setup calls `ReadinessCheck` for each required target. | Require fresh read-only evidence for mandatory checks. Report every failure before dispatch. |
| Knowledge inputs | `pharma_semantic/shared/` | The catalog reader and knowledge loader create a `KnowledgeBundle` for the compilers. | Stable logical IDs, reference hashes, as-of date and approved definitions. |
| Build output | `pharma_contracts/deployment.py` | A compiler produces a `LayerArtifact`. The adapter verifies its deployment. | Input versions, output digest, supported features and evidence of deployment stay distinct. |
| Spending | `pharma_budget/ledger.py` | Setup and the runner reserve and settle charges. | Carry the same ledger identity and unresolved operations across restarts. |
| Warehouse registration | `pharma_eval/contracts/warehouses.py` | The planner reads capabilities. Command setup binds the client, readiness and history implementations. | Select compatible arms by requirements. Keep registration data free of SDKs. Register deployment adapters separately in infrastructure. |
| Warehouse queries | `pharma_clients/sql/backend.py` | Warehouse tools call `SqlBackend`. Databricks and Snowflake implement it. | Caller identity, bound parameters, limits, rows, truncation, statement IDs and errors. Keep bulk loads on `SqlEngine`. |
| Arm selection | `pharma_eval/contracts/arms.py` | The planner, gateway and builders read `ArmSpec`. | Which capabilities, services and tools each arm needs. Arm IDs are strings checked against this list. Reading the list opens no connections. |
| Run plan | `pharma_eval/cases/plan.py` | The command creates a `Phase`. The scheduler and replay read the saved `Manifest`. | Validate selections, generate the same schedule from the same inputs and reject changes on resume. Save the version, arm definitions, release references and selected artifact digests. |
| Arm setup | `pharma_eval/agent/arms/base.py` | Command setup calls an `ArmBuilder` for each selected arm and role. | Command setup owns the sessions. Each builder receives only the service clients its `ArmSpec` names and returns `ArmInputs` with the prompt and ordered tools. Any other client is refused by default, including deployment clients and database drivers. |
| Attempt execution | `pharma_eval/bench/execution.py` | The scheduler calls [Execute](../../src/pharma_eval/benchmark.py#L451). | One `Dispatch` returns one `Receipt` with the matching attempt ID, outcome and cost. The scheduler enforces retries and limits. The executor links each billable operation to its attempt. |
| Saved evidence | `pharma_eval/contracts/evidence.py` | Tools record evidence. Audit and replay read it. | Preserve identities, call order and missing evidence. Keep keys and scoring rules private to scoring. |
| Graph access | `pharma_clients/neo4j/` | Graph tools and deployment use the existing graph interface. | Typed parameters, rows, writes and errors. Runtime tools receive read access. |
| Model factory | `pharma_eval/agent/gateway.py` | The agent and extraction receive a bound model. | Gateway settings, authentication, timeouts and a scripted model for tests. |
| Loader | `pharma_load/` | Deployment adapters call the loader APIs. | Accept a dataset manifest and return a load report. Start from the existing Fabric loader protocol. |
| Scoring | `pharma_eval/scoring/` | Grading and reporting calculate scores from facts and verdicts. | Typed extraction, facts and scores, preserving unknown verdicts. Publish through MLflow adapters. |
| History checks | `pharma_eval/scoring/history/base.py` | The live audit captures each platform’s query history. Replay uses the saved evidence. | Report missing or ambiguous queries. Keep Databricks time windows and Snowflake session checks in their own implementations. |

### How two agents can work in parallel

**Start with one shared test.** Ask both warehouses for three rows with a two-row limit. Each must return two rows in order and mark the result as truncated. Also test an empty result, a timeout and a failed query. Preserve a statement ID whenever the driver supplies one.

- **Interface owner:** Publish the [current SQL signature](../../src/pharma_eval/warehouse/sql.py#L71), result and error types, a fake backend and shared tests in `tests/contracts/`. Keep shared SQL code and registration in one owner's hands.
- **Databricks agent:** Own `pharma_clients/databricks/` and its tests. Use recorded responses to check parameter binding and separation between users.
- **Snowflake agent:** Own `pharma_clients/snowflake/` and its tests. Check parameter conversion and the separate reader session for S. Keep live Snowflake work paused.
- **Reviewer:** Run the same tests against both implementations. Verify that a W-only plan on either warehouse opens no service for an excluded arm. The runner can use the fake while both agents work.

**Handle changes once.** If either agent needs another field, send a failing example to the interface owner. Update the shared types, fake and tests together. Both agents then work from the same revision.

## How to add an arm

1. **Describe it once.** Add a definition in `contracts/arms.py`. Give it a stable ID, required warehouse capabilities, services, ordered tools, access policy and any limit on parallel work. For example, [the scheduler runs one G job at a time](../../src/pharma_eval/benchmark.py#L644). The limit affects unpaid runs only, because paid runs take one job at a time.
2. **Build its inputs.** Add a function in `agent/arms/` that returns [ArmInputs](../../src/pharma_eval/arms.py#L30). Match each ID to exactly one builder. Keep that mapping on the agent side so the planner loads no tools.
3. **Prove it works.** For example, give a test arm X a shorter prompt and reuse W's tools and access rules. Run X alone, W with X, then W alone. Check that only X gets the new prompt. Fail the test if an unused service opens.
4. **Approve comparisons separately.** Give a new arm its own report immediately. Add a comparison only after defining the baseline, eligible questions and scoring rules.

## How to add a warehouse

1. **Describe its capabilities.** Register the supported query and tool features. The planner matches them to each arm's requirements. W and K can reuse the same builders across warehouses.
2. **Implement the boundaries.** Supply a client, logical table mapping, prompt section, readiness checks and history checks. Register a deployment adapter with the common pipeline. Keep provider code behind those interfaces.
3. **Run the shared tests.** Give an independent agent the [test warehouse task](architecture-refactor-plan.md#prove-that-another-warehouse-fits). Deploy fixtures, verify access, run W and K, score both, remove the registration and replay offline. The shared planner, scheduler, gateway and grader stay unchanged.

## Paid execution

**Run one paid job at a time.** Keep the [public pilot](../../src/pharma_eval/experiment.py#L126) limited to W on Q1. Test the new multi-arm executor [with recorded responses](architecture-refactor-plan.md#stage-4-live-execution). The refactor has no paid multi-arm run.

- **Reserve each operation once.** Assign each billable readiness check, model call, SQL query, extraction and history check a unique operation ID. Link it to the run, service and applicable attempt. Check the platform cap, run budget and any remaining attempt allowance before sending it.
- **Reconcile charges.** Settle each operation before the next charge. Derive the attempt receipt from its settled operations. Include run-level expenses separately in the report. The scheduler must never bill the receipt again.
- **Stop on an unknown cost.** Keep the reservation open after a lost reply. Block subsequent paid work, including retries and setup, until reconciliation. Preserve outstanding charges and cumulative spend across restarts.

## Migration

**Make a clean break.** The new code reads only the new run format. Runs saved in an older format stay on disk unchanged. Build no reader, frozen environment or compatibility layer for them.

- **Replay** uses the saved schedule, arm definitions, evidence and scoring rules. Report missing inputs. Replay needs no active registration, deployment access or new model calls.
- **Resume** dispatches new work. Require unchanged inputs, current access checks and a reconciled ledger. Reject any other format version before opening a client.

Follow the [refactor plan](architecture-refactor-plan.md) for sequencing and acceptance tests. Preserve recorded schedules, prompts, tool order, scores, costs and replay before moving code. Agree on contracts and tests before parallel implementation. Update imports and package resources together, including string references in tests and configuration. Use direct imports from the new locations. Run import checks, tests, formatting, type checks and an installed-wheel check after each move. Review behavior changes separately against recorded fixtures.

## Later, only if it proves useful

- Moving evaluation subpackages into top-level packages would change import paths. The proposed subpackages provide the needed boundaries.
- Renaming `pharma_semantic.shared` or `pharma_infra` is optional.
- Generalize the tool wrapper or compiler interface when actual callers need it. Use the existing wrappers and target adapters for the planned work.

## What was verified

Three Sol reviewers examined selection, adding arms and result integrity against the working tree at `9b10972f`. An offline check tried all 63 nonempty subsets of the six current arms on each warehouse. The manifest accepted 31 Databricks subsets and 7 Snowflake subsets. Each produced exactly the requested schedule and a distinct manifest digest. It rejected the other 88 combinations.

All 28 focused benchmark tests passed. A separate review ran 215 offline cases covering knowledge availability, concept matching, compiler output and snapshots. These checks cover the existing library. The proposed command and layout remain design recommendations.
