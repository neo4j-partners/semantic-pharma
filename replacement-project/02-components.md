# Component decisions for the replacement

**Use one LangGraph runtime and one open-source MLflow GenAI evaluation system.** Call the libraries directly from the modules in the [architecture](01-architecture.md). Keep Databricks AI Gateway as the established source for authentication and token accounting. The project owns the business tools, experiment design, policy decisions and analysis.

## What each component owns

This table describes the target. The [cutover review](13-cutover-review.md) distinguishes tested integrations from the proposed final architecture. The current CLI runs synthetic transports, captures explicit MLflow spans and uses the domain scorer with native feedback. Only the trials use `mlflow.genai.evaluate` over stored traces.

| Need | Selected component | Public API or configuration | Project responsibility |
|---|---|---|---|
| Agent execution | LangChain on LangGraph | [`create_agent`](https://reference.langchain.com/python/langchain/agents/factory/create_agent) returns a compiled graph | Supply the model, prompt, native tools and limits for each arm. Use one execution path across comparable arms. |
| Section coordination | LangGraph [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | `StateGraph`, conditional edges and subgraphs | Specify the seeded run order, outstanding work, stop rules and eligible retries. Avoid a second worker pool or retry loop. |
| Model calls | [LangChain chat models](https://docs.langchain.com/oss/python/langchain/models) | `init_chat_model` where supported or an official model integration selected by configuration | Freeze endpoint and capabilities per experiment. Use the proven gateway for managed calls. |
| Structured output | [LangChain structured output on LangGraph](https://docs.langchain.com/oss/python/langchain/structured-output) | `create_agent` with a schema type in `response_format`, then `structured_response` in final state | Publish a versioned JSON Schema. Check extraction evidence and exclude invalid results. |
| Domain tools | [LangChain tools](https://docs.langchain.com/oss/python/langchain/tools) | `@tool`, typed arguments, `ToolRuntime`, `ToolMessage` | Keep role enforcement, read-only queries, truncation, timeouts and domain errors in the tool implementations. |
| Graph recovery | [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) | Checkpointer with a distinct thread per attempt, plus a separate section thread | Decide what can safely resume. Reconcile interrupted calls before repeating work. |
| Experiment evidence | [MLflow Tracing](https://mlflow.org/docs/latest/genai/tracing/integrations/listing/langgraph/) | `mlflow.langchain.autolog()`, traces and spans | Identify attempts, isolate sensitive fields and verify trace completeness against independent evidence. |
| Benchmark cases | [MLflow Evaluation Datasets](https://mlflow.org/docs/latest/genai/datasets/) | Dataset records, inputs, expectations and metadata | Freeze question identities and dataset revisions. Restrict access to the sealed key and distinguish practice, evaluation and holdout cases. |
| Grading | [MLflow GenAI evaluation](https://mlflow.org/docs/latest/genai/eval-monitor/running-evaluation/traces/) | `mlflow.genai.evaluate` over saved traces with [`@scorer`](https://mlflow.org/docs/latest/genai/eval-monitor/scorers/custom/) and `Feedback` | Define the fact, policy, route and audit outcomes. Keep the blind extractor separate from the comparison with the key. |
| Research analysis | NumPy and equivalent statistical library functions | Paired question-level resampling and Holm correction | Preserve the existing estimand, uncertainty intervals, comparison family and exclusion rules. |

## Runtime decisions

### Model and graph

Start with `create_agent`. It already implements the model and tool loop. Use native messages throughout, including the final answer and its finish metadata. The benchmark graph can invoke that agent directly as a subgraph. Keep section planning separate from conversation state so the model never receives other arms' answers, future questions, answer keys or grader instructions.

Use a supported gateway model for managed comparisons. Select an open-weight model through an official local integration such as [ChatOllama](https://docs.langchain.com/oss/python/integrations/chat/ollama) to exercise portability in development. Choose a model that supports the required tools. Use separate experiment identities and cost records. A local model has no Databricks gateway charges.

Record the model, integration version, capabilities and effective settings. Keep the [existing harness](../eval/config/harness.yaml) as historical evidence. A model that cannot meet a required setting is ineligible for that comparison. Do not implement a project model interface, protocol translator or authentication client.

### Portable structured output

**Use the framework API and an open data format.** LangChain’s [`create_agent`](https://reference.langchain.com/python/langchain/agents/factory/create_agent) builds a LangGraph graph. Its [structured-output API](https://docs.langchain.com/oss/python/langchain/structured-output) accepts a Pydantic schema type as `response_format` and returns the validated result in the final graph state's `structured_response` field. This is an application-level setting. The official integration handles the model's request format.

1. **Declare the result once.** Use strict Pydantic types and export [JSON Schema Draft 2020-12](https://docs.pydantic.dev/latest/concepts/json_schema/) with a stable version and digest. Use the schema class in the agent. Keep the exported JSON Schema as a portable artifact for independent validators and downstream consumers.
2. **Keep grading blind.** The answering agent returns natural language. A separate extraction agent receives the scrubbed answer, numbered prompts and allowed types. Give it no domain tools, answer keys or warehouse credentials. For each neutral position, require `given`, a typed nullable `value` and a `quote`. Reject missing or extra positions and check quotes against the source answer using the benchmark rules.
3. **Let the framework choose the mechanism.** A schema type allows native provider support or the standard tool-calling strategy. When endpoint detection is unreliable, pin the framework's `ToolStrategy` for a tool-capable model in the experiment configuration. An output tool belongs to extraction only. It never counts as a warehouse action. An exported JSON Schema dictionary requires an explicit framework strategy if used directly.
4. **Bound errors.** Freeze the effective strategy and retry policy per experiment. Where the tool strategy would retry validation internally, set `handle_errors=False` and give the extraction workflow sole ownership of the permitted retry. A missing result, multiple responses or invalid field types enter the extraction failure path. Never parse prose as a fallback or assign a zero for an unread extraction.
5. **Prove portability.** Run the same fixture through native schema and tool-calling paths. Validate both against the exported schema and compare the facts, quote decisions and scores. Keep the graph and evaluator unchanged. If neither path is supported, reject that model before starting a batch.

The first reference case yields a given numeric value of 42 with the quote “The total is 42.” The model never receives an expected value. The [acceptance matrix](04-acceptance.md) tests this separation.

### Tools, order and errors

- Provide each arm only its permitted tools. Inject role, purpose, run identity and scoped data access through runtime context. Keep secrets and connections out of model arguments, persisted graph state and trace payloads.
- Use the native [content and artifact return format](https://reference.langchain.com/python/langchain-core/tools/convert/tool). Return a bounded result to the model and retain the evidence required by the [tool contract](../contracts/tools.md) in the artifact. Capture statement order, principal, time, row count and error, including partial failures. Never assume an artifact is automatically retained by every trace exporter.
- [`ToolNode`](https://reference.langchain.com/python/langgraph.prebuilt/tool_node/ToolNode) supports parallel calls. Test a turn with two tool calls against one role-bound session. If native settings cannot enforce the required order, use an explicit `StateGraph` with one outstanding call dispatched to the native tool node at a time. Preserve tool call IDs and deliver all results before the next model turn. Use the same graph choice for all arms in that comparison.
- Apply a model-call limit to match the turn limit. Graph recursion counts execution steps and includes tool nodes. Use [native retry policies and middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in) at one level for each error class. Return query mistakes to the model. End the attempt on infrastructure failure and let the section policy decide whether to retry. Preserve the failed attempt's evidence.

## Checkpoints, traces and the audit record

| Question | Authoritative evidence | Incomplete evidence |
|---|---|---|
| What work remains? | Frozen experiment plan and section checkpoint | Refuse to resume across a changed plan, model, dataset or layer. |
| Where did the attempt stop? | LangGraph attempt thread and checkpoint | Check the last external action before resuming. A checkpoint cannot guarantee that an external service executed a call exactly once. |
| What did the agent and grader do? | MLflow traces for the attempt and the separately identified extraction | Flag a missing or truncated trace. Keep failed and superseded attempts for audit. |
| What actually executed? | Tool artifacts reconciled with warehouse query history and role identity | Record ambiguous or unparseable SQL as unresolved. A missing audit cannot establish a clean result. |
| What usage was billed? | Databricks gateway usage attributed to the attempt and operation | Resolve uncertain charges before authorizing more work under a cap. Avoid summing trace estimates and gateway totals twice. |

Record experiment revision, section, question, arm, replicate, attempt and warehouse as join fields or metadata. Use references to trace IDs and checkpoint threads. Never rely on a one-to-one relationship between traces and attempts after recovery. An infrastructure retry creates a new attempt. A safe continuation uses the previous attempt's thread.

For local execution, use an OSS MLflow Tracking Server with a SQLite backend. Its evaluation datasets require SQL storage. Use a separate LangGraph checkpoint database and separate artifact storage. For shared concurrent runs, use PostgreSQL-backed persistence with distinct access controls. LangSmith, managed LangGraph hosting and hosted evaluation services are unnecessary. The existing Databricks gateway and warehouses remain external services.

Use [MLflow span redaction](https://mlflow.org/docs/latest/genai/tracing/observe-with-traces/masking/) and verify the stored trace, including nested tool inputs, outputs and errors. Restrict access to SQL evidence. If the exporter drops a required artifact field, retain a restricted MLflow artifact linked by attempt and tool-call ID. Do not recreate the transcript logger. Apply retention and access controls to checkpoint data as well.

## Target evaluation workflow

Before changing the writer, prove that trace-level provenance and replay counts survive a second evaluation. Never run both assessment paths on the same evidence. Keep automatic tracing disabled until blind inputs, restricted tool artifacts and possible duplicate spans have been checked.

1. **Freeze inputs.** Pin the approved dataset revision, answer-key dataset hash, tool set, prompts, model settings and analysis version. Only public task inputs reach the agent. Keep expectations in the evaluator's access boundary.
2. **Capture attempts.** Execute the graph once per planned attempt. Check planned IDs against traces and audit evidence before calculating scores. Retain infrastructure failures even when no final model answer exists.
3. **Extract once.** Give the blind extraction graph only the scrubbed answer, neutral fact prompts and types. Validate the structured result and quotes. Save the result with its input digest, schema version and extractor revision. A retry follows the benchmark's extraction policy.
4. **Score saved evidence.** Select the intended traces and supply them to `mlflow.genai.evaluate` without a prediction function. Pass the authorized expectations and validated extraction to the scoring stage. Keep scorers independent of evaluation order. Deterministic rescoring of existing evidence requires no model call. Re-extracting a missing or invalid answer may incur a charge.
5. **Apply benchmark rules.** Emit separate fact, strict, policy, route and coverage assessments. Reconcile all attempt evidence for the audit and select the eligible outcome for each planned run. Preserve the [existing distinctions](../src/pharma_eval/scoring/scores.py) among a zero, an unread fact, an unchecked policy and an infrastructure failure. A generic LLM quality judge cannot establish SQL policy compliance.
6. **Analyze by question.** Average eligible replicates within each question and arm, then pair questions across arms. Save analysis inputs, exclusions and outputs as MLflow artifacts. Keep exploratory metrics separate from the registered outcomes.

### Statistical compatibility

The [benchmark design](../docs/benchmark-design.md) calls for 10,000 paired resamples over questions, seed 298895000, percentile intervals, empirical two-sided probabilities and Holm correction. Freeze the applicable arm comparisons for each experiment. Preserve the original NumPy draws unless a fixture proves equivalence. [SciPy bootstrap](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html) supports paired percentile intervals but defaults to BCa. [statsmodels](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) provides Holm correction. Compare actual draws, adjusted probabilities and decisions with the reference outputs before adopting either substitution.

MLflow's [experimental comparison API](https://mlflow.org/docs/latest/genai/eval-monitor/comparing-evaluation-runs/) uses different confidence intervals and hypothesis tests. Use it for exploration only. It cannot silently replace the published benchmark analysis.

## Open-source alternatives considered

| Framework and license | Useful capability | Decision for this project |
|---|---|---|
| [MLflow](https://github.com/mlflow/mlflow) · Apache-2.0 | LangGraph tracing, dataset management, deterministic scoring and evaluation of existing traces | **Selected.** One system holds execution evidence and evaluation results without a custom prediction wrapper. |
| [Inspect AI](https://github.com/UKGovernmentBEIS/inspect_ai) · MIT | Research tasks, repeated trials and [metrics](https://inspect.aisi.org.uk/metrics.html) | Its documented [agent bridge](https://inspect.aisi.org.uk/agent-bridge.html) routes model calls through Inspect. Avoid introducing a second execution system. |
| [DeepEval](https://github.com/confident-ai/deepeval) · Apache-2.0 | [LangGraph callbacks and CI evaluations](https://deepeval.com/integrations/frameworks/langgraph) | Useful for component tests. A second trace and scoring integration duplicates work already assigned to MLflow. |
| [AgentEvals](https://github.com/langchain-ai/agentevals) · MIT | Trajectory comparison and tool sequence metrics | A narrower option for future trajectory studies. The benchmark requires independent SQL evidence and cross-run analysis. |

## Dependency and removal rules

- Declare direct dependencies where used. [LangGraph](https://github.com/langchain-ai/langgraph) and [LangChain](https://github.com/langchain-ai/langchain) publish MIT licenses. Install only the official integrations selected for each deployment profile. Keep local development dependencies optional. Choose the checkpointer package for the target database. Keep the existing warehouse drivers, SQL parser and data libraries used by domain code. Resolve compatible releases together against the [project Python range](../pyproject.toml), lock them, and record the lock digest with each comparison.
- Delete the custom model protocol, project-owned SDK client code, tool registry, manual agent loop, general-purpose runner, transcript pipeline and evaluator infrastructure as their replacement passes parity tests. Keep historical outputs immutable. Reproduce the prior implementation from its Git revision.
- Check for remaining direct imports before removing dependencies. A provider SDK may still be installed transitively by a supported integration. Reject any proposed compatibility class that duplicates a public framework interface.
