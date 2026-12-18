# Target architecture and benchmark design

**Proposed replacement for the agent and evaluation runtime.** Build one LangGraph agent design for all arms. Let open-source MLflow GenAI evaluate the resulting traces. Preserve the warehouse, graph and pharmaceutical logic that makes this benchmark useful. Retire the homegrown model client, tool registry, worker pool, transcript protocol and scoring engine.

The benchmark asks how much the available knowledge changes answer quality, policy compliance, cost and latency. The unit of comparison is a question. Each arm gets an independent conversation, a fixed role and its declared tools. A model comparison is a separate experiment.

## What runs where

![LangGraph runs each arm with isolated checkpoints, a configured chat model and scoped tools. Trusted MLflow scorers combine blind extraction and SQL audits with protected keys. Gateway usage informs both the section budget and the final analysis.](diagrams/benchmark-architecture.svg)

The diagram shows the managed deployment. A local development model can use the same graph without gateway access. The arrows show data and execution dependencies. Tools return answers to the agent through native tool messages. The evaluator has no path back into an active conversation. A rerun of deterministic scoring reads existing evidence and validated extractions without calling the agent, warehouse or extraction model again.

### Two levels of execution

1. **Section workflow.** An explicit LangGraph workflow reads the frozen schedule, checks eligibility and budget, starts an attempt, records its outcome and advances, retries or stops. Keep only schedule position, attempt identities, completion status and spend references in section state. LangGraph owns transitions and checkpoints. The benchmark supplies the stop rules and seeded order. There is no separate scheduler or custom worker pool.
2. **Agent graph.** Start with the compiled graph from [LangChain `create_agent`](https://reference.langchain.com/python/langchain/agents/factory/create_agent). Configure a native model, arm prompt, native tools, call limits and per-attempt runtime context. Keep the current model turn limit independent of framework recursion limits. Use one implementation across arms. If the default execution cannot guarantee call order, choose an explicit [LangGraph `StateGraph`](https://docs.langchain.com/oss/python/langgraph/graph-api) for all arms and schedule one tool call at a time through the native tool node. Preserve each call ID and return all results in order before the next model turn. Verify this with a model reply containing two tool calls.

Use the [standard structured-output contract](02-components.md#portable-structured-output) across model integrations. Select the supported chat model in configuration and keep the graph independent of the provider. Databricks AI Gateway authentication and token accounting are established for managed runs. A local model can exercise the same graph and schema in a separate development experiment. Do not introduce a project provider interface, message format, credential refresh loop or second tokenizer.

## Proposed modules and allowed dependencies

Use the existing `src/pharma_eval/` package. These are target paths, distinct from the current implementation. Give each module a single reason to change.

| Path | Owns | May depend on |
|---|---|---|
| `experiment.py` | Validated design, allowed arm and platform combinations, seeded schedule, stable IDs and immutable manifest | Typed configuration, frozen artifact metadata and standard libraries |
| `benchmark.py` | Command entry point, section workflow, admission and stop decisions, experiment tags and checkpoint selection | Experiment design, agent graph, native LangGraph and MLflow APIs, gateway usage records |
| `graph.py` | Assemble the native model, prompt, tools, runtime context and limits for one arm | Framework packages, public experiment fields and tools |
| `tools/` | Native tool functions for warehouse reads, semantic views, Neo4j mapping and Genie. Enforce role, read-only SQL, result and time limits | Native tool APIs, domain queries, semantic definitions and platform clients |
| `sf/` | Snowflake catalog, compilation, deployment and preflight commands, isolated from agent execution | Snowflake client, shared settings, fingerprints and catalog definitions |
| `evaluation/audit.py` | Attribute SQL to attempts, classify blocked reads, permitted lookups, policy violations and unresolved evidence | Restricted traces, warehouse history, policy definitions, SQL parser and name maps |
| `evaluation/extract.py` | Blind extraction, schema validation and quote checks | Scrub rules, neutral fact prompts and the compiled agent’s validated `structured_response` |
| `evaluation/scorers.py` | MLflow scorers and evaluation of saved traces against trusted evidence | MLflow, validated facts, audit results, protected expectations and scoring rules |
| `analysis.py` | Pair questions across arms, estimate differences and apply the declared multiple-comparison rules | Replay outcomes, frozen design and statistical libraries |
| `reporting.py` | Rebuild route, context, failure, usage and release tables for the full schedule | Stored traces, audit records, approved observations and spend evidence |

**Dependency rules.** The agent and tools cannot import evaluation, golden answers or reporting. The evaluation process reads stored evidence without importing a runnable agent. The experiment definition exposes only the current question's allowed fields to execution. Keep loaders, provisioning and destructive operations outside the graph. Reuse pure SQL, Cypher and domain functions directly. Remove code that exists solely to convert the old registry, client or transcript into another interface.

### Enforce boundaries during the move

- Keep the [import contracts](../pyproject.toml) active on every branch. Add each new module to the exhaustive `eval-layers` list in the same change. Place `benchmark` above `graph`, and `graph` above `tools`. Keep `experiment` below its consumers. Make `evaluation` and `analysis` independent of agent execution. Keep shared warehouse names and pure SQL classification below both consumers.
- Extend `scoring-arm-neutral` to cover `evaluation` while old and new modules coexist, then retire the old source path and exceptions. Forbid imports of arm implementations, deploy modules, tools and the graph by the evaluators. Let auditors use frozen policy data and read-only history access. The SQL guard and audit should share pure facts about statements without importing the tool dispatcher.
- Move the shared `Role` enum to the SDK-free `pharma_settings` package. Update both infrastructure role readers before removing `records.py`. Move Snowflake plan definitions and preflight into `sf/plan.py` and `sf/preflight.py`. Repoint catalog, CLI, deploy and compile imports, including their credential and connection dependencies, before removing the old agent package. Test a Snowflake compile with agent execution unavailable.

## Experiment design

Use the [current arm definitions](../eval/config/arms.yaml) to establish coverage and the [Round 3 design](../docs/plans/snowflake-round-three.md) for the Snowflake extension.

| Arm | Permitted information | Warehouse coverage |
|---|---|---|
| W | Base tools for listing, describing and reading tables | Databricks and Snowflake |
| K | W plus the frozen shared knowledge text | Databricks and Snowflake |
| S | Base tools plus the Snowflake semantic layer | Snowflake |
| N | Base tools plus Neo4j knowledge, with the tool set fixed per warehouse | Databricks today. Snowflake after the mapping contract and graph are ready |
| D | Base tools plus the Databricks semantic layer | Databricks |
| G | Genie only, with no base SQL tools | Databricks |

The target Snowflake pilot compares W, K, S and N. Snowflake N depends on the [five mapping tools in step 10.2](../snowflake.md#phase-10-graph-and-arm-n-tools-on-native-snowflake), the Snowflake graph snapshot and a role-by-role rehearsal. The model writes SQL from the mapping. Keep Databricks N's eight existing tools until its own contract changes. Reject an unsupported arm before a model call.

- **Freeze before dispatch.** Record commit, dependency lock, plan and question versions, dataset hash, prompts, tool schemas, model and extractor settings, platform, semantic layer and graph hashes. Keep the run manifest digest separate from the dataset hash. Check the latter against the corresponding answer keys in trusted evaluation.
- **Pair by question.** Seed each section's question order and shuffle arms within each question. Run the live pilot serially to simplify attribution. Honor the declared worker count in historical designs and test their stop and recovery semantics separately. Never share chat memory or cached tool results across arms. Parallel implementation work does not imply concurrent scored attempts.
- **Control the comparison.** Hold question, role, model, limits, warehouse and data fixed within a comparison. Vary only the declared prompt knowledge and tools. Give each warehouse and each changed model or runtime a distinct experiment identity. Freeze the comparison family before viewing outcomes.
- **Score blind.** Send the extractor only a scrubbed final answer and neutral prompts by position and type. Verify quotes against that answer. Join keys after extraction. Compare typed facts, tolerances, sets and ranked lists deterministically. Strict success requires all main facts and no policy break. Track supporting facts, over-refusal, route quality and cost separately.
- **Aggregate after scoring.** Average repeats within a question before giving each question equal weight. Keep paired arms and repeats together in 10,000 question-level percentile bootstrap resamples using seed `298895000`. Apply Holm correction to the declared comparisons that ran. List omitted arms, excluded questions and denominators. Do not silently substitute a Snowflake comparison for a Databricks hypothesis. Preserve the [benchmark's statistical rules](../docs/benchmark-design.md#5-statistics) and [current exclusions](../src/pharma_eval/scoring/report.py).

## Evidence and recovery

| Record | Purpose and lifetime |
|---|---|
| Frozen experiment and planned cases | One case per experiment, phase, section, question and arm. Persist the complete expected case list before execution so a missing trace cannot disappear from the denominator. |
| Section checkpoint | Resume the same pinned plan. Skip completed cases and reconcile uncertain attempts before dispatch. |
| Attempt thread and traces | Assign a distinct attempt number and thread to each fresh attempt. Link all native trace IDs for that attempt, including failed calls and continuations. A recovery of an interrupted attempt reuses its identity only after checking previous effects. |
| Gateway and warehouse records | Correlate usage, query ID, role, timestamp and statement with the attempt. Keep failed and superseded attempts in the cost and audit evidence. |
| MLflow assessments and analysis | Store scorer versions and references to protected inputs. Keep new scoring runs distinct from historical findings. |

Use framework checkpoints for recovery and [MLflow traces for evaluation](https://mlflow.org/docs/latest/genai/eval-monitor/running-evaluation/traces/). A checkpoint cannot determine whether an external call completed. If a crash leaves a query or bill uncertain, reconcile history first. Stop when evidence is insufficient to decide whether replay is safe.

### Before the first model call

For every Databricks warehouse run, including W-only and G-only runs, check deployed masks and row filters across all principals. Refuse missing or inconsistent controls. Keep the [deployed governance check](../src/pharma_eval/tools/preflight.py) distinct from the independent policy definitions used for audit. For Snowflake, validate the approved roles, graph identity where applicable and [session isolation](07-snowflake.md).

### What the model sees

Return only the allowed result or actionable tool error as message content. Use [native tool artifacts](https://reference.langchain.com/python/langchain-core/tools/convert/tool) for the restricted metadata required by the [tool contract](../contracts/tools.md). Verify that each trace retains that evidence or links to a restricted MLflow artifact, including failed statements. Record missing metadata as a failed evidence check. Never put credentials, keys or private validation text in messages, checkpoints or traces. Keep holdout prompts and result evidence in restricted storage. Share redacted summaries with reviewers.

### Failure decisions

| Observation | Decision |
|---|---|
| Malformed tool input or rejected read | Return the tool error to the agent. Record blocked activity separately from successful reads. |
| Infrastructure failure after native call retries | Keep the partial trace and usage. Apply the plan's attempt limit and section stop rules once. A fresh attempt has a new ID. Score exhausted infrastructure failures under the frozen benchmark rule. |
| Invalid credentials, fatal request rejection, changed pins or unresolved spend | Stop the section with an explicit reason and retain completed work. |
| Context overflow or cut-off answer | Record the failure class and zero score. Still audit executed SQL. A turn-limit stop follows its separate scoring rule. |
| Missing audit, unparsed SQL or unread facts | Block publication for missing required audits. Disclose unchecked and unread cases separately and preserve confirmed violations. Never label unknown evidence clean. |
| Extraction retry | Repeat extraction for the affected answer under the frozen extraction policy. Never repeat a warehouse run to repair grading. |

For conflicts between older prose and actual outputs, use frozen fixtures to identify the difference. Resolve it explicitly before accepting results. Current examples include [unread extractions](../src/pharma_eval/scoring/scores.py) and [failed attempt retention](../src/pharma_eval/agent/runner.py).

## Rules for implementation agents

1. Start each change with a concrete benchmark example and its expected observable outcome. Include a failure or missing-evidence case.
2. Use native framework types and public extension points. If a feature appears to require a new wrapper, record a reproducer and choose a supported design at review. Do not add a compatibility layer.
3. Pass role, run identity and resource references through scoped runtime context. Never store open clients or secrets in graph state. Test isolation with two different roles and arms in the same process.
4. Preserve separation between model content, audit artifacts and protected answers. Test the exact fields visible to the agent and extractor, including on errors.
5. Treat any change to prompt content, arm capabilities, retry semantics or statistical rules as a benchmark change. Record the decision, affected comparisons and new experiment version.
6. Use archived outputs as evidence. Remove superseded code at cutover and keep the historical implementation available through Git.
