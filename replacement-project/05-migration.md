# Migration, cutover and rollback

**End state** — one supported implementation for new runs. Use the pinned Git release to reproduce old runs. Avoid a compatibility mode, dual writes or a permanently maintained reader for every historical transcript.

## Scope of retirement

At `27a5815f`, [agent](../src/pharma_eval/agent/) contains 28 Python files and [scoring](../src/pharma_eval/scoring/) contains 18. Together they contain 12,105 lines, including comments, blank lines and domain logic worth keeping. This is an inventory, not a target for deletion.

The map below uses paths relative to [src/pharma_eval](../src/pharma_eval/). Each replacement must work independently of the old runtime before the corresponding source is retired. Keep the historical checkout immutable during qualification.

| Current responsibility | Destination | Evidence required before removal |
|---|---|---|
| `agent/llm.py`, `gateway.py`, request previews and client construction | Official chat model in `graph.py` and the trusted extraction process. Databricks AI Gateway remains authoritative for sign-in and usage. | Approved model settings and attempt identifiers reach the integration. No project model client or provider protocol. |
| `agent/loop.py`, `registry.py`, `arm_tools.py`, `arm_adapters.py` and dynamic handler paths in [arms.yaml](../eval/config/arms.yaml) | One compiled LangGraph agent with native tools and runtime context. Keep descriptive arm data and remove implementation import strings. | Test two calls in one turn, a rejected call and a failure after a successful query. Every arm receives only its allowed tools. |
| Base tools, Snowflake tools, Genie, SQL execution and governance checks | `tools/` with native tool signatures. Keep the existing domain queries, governed connections, role checks and read limits. | Match tool schemas, error behavior and model-visible fields. Prove the restricted artifacts contain the evidence required for audit. |
| `agent/runner.py`, `bench.py`, `agent/plan.py`, `agent/manifest.py` and cost tracking | `experiment.py` freezes the design. `benchmark.py` defines section transitions and stop rules. Native checkpoints record progress. | Seeded plans and interrupted sections pass. No duplicate model calls, silent spend loss or private worker pool. |
| `records.py`, transcript files, score tables and intermediate JSONL files | Native messages, checkpoints, restricted trace artifacts, versioned assessments and analysis exports. Shared role definitions move to `pharma_settings`. | All planned cases have an explained status. Every attempt has attributable evidence. Historical releases can still read their own results. |
| `scoring/extract.py`, `answer_schema.py`, `compare.py`, `lenient.py` and `route.py` | Trusted extraction, typed expectations and native MLflow scorers under `evaluation/`. Keep the benchmark definitions, tolerances and policy decisions. | Blind inputs, quote checks, accuracy and route metrics agree with the frozen fixtures. Replaying saved evidence makes no new calls. |
| `scoring/audit_*.py`, `auditor.py`, `session_audit.py`, `holdout_audit.py` | Independent audit and holdout checks in trusted evaluation. Preserve warehouse history, SQL classification, attribution and leakage rules. | Demonstrate blocked, unattributed, unchecked and missing evidence separately. Check session isolation across retries. |
| `scoring/cli.py`, `scores.py`, `scoring_files.py`, `report.py` and report helpers | Direct MLflow evaluation over saved evidence and benchmark-specific analysis in `analysis.py` and `reporting.py`. | Compare the exact paired population and research outputs. List any historical-only tables with the pinned release that reproduces them. |

### Look outside the retiring packages

The [Databricks tool module](../src/pharma_semantic/databricks/tools.py) holds a mutable configured executor and handler factories. The [Neo4j tools](../src/pharma_semantic/neo4j/tools.py) expose separate graph and warehouse registries. Replace their use in benchmark execution with native tool functions that call the domain operations directly. Preserve logical table names, SQL limits, platform errors and the calling principal for warehouse-backed reference lookups. Move standalone command callers before removing obsolete factories. Decorating an old handler or keeping its hidden global executor does not complete the migration.

## Migrate the callers before deleting the packages

A scan of absolute Python imports outside the two retiring directories found **10 source files, 19 scripts and 106 test files** referencing `pharma_eval.agent`, `pharma_eval.scoring` or `pharma_eval.records`. This count excludes dynamic import strings, shell commands and documentation. Refresh it at phase 0 and before task 7D.

| Caller | Migration decision | Check |
|---|---|---|
| [Snowflake compiler and deployer](../src/pharma_eval/sf/) | Give `sf/plan.py` and `sf/preflight.py` ownership of plan and preflight definitions. Separate deployment credentials and connection setup from graph execution. | Compile and validate a fixture with no agent or evaluator imports. Preserve the `pharma-sf` command. |
| [Infrastructure roles](../src/pharma_infra/core/roles.py), [Fabric principals](../src/pharma_infra/fabric/principals.py) and [questions](../src/pharma_eval/questions.py) | Import the shared role enum from the SDK-free settings package. | The same roles resolve on every platform without loading the runtime. |
| [Snowflake setup](../scripts/snowflake_setup.py) and [tool check](../scripts/snowflake_tool_check.py) | Move preflight references to the Snowflake package and exercise the new native tools. | Run a fake-client rehearsal for every role. Include the command strings embedded in scripts. |
| [Live scripts](../scripts/live/) and [question utilities](../scripts/questions/) | Repoint active commands, leak scans and question checks. Classify historical scripts individually. Keep retired workflows reproducible at their old revision. | Active utilities import and pass their offline tests. No live deployments during import. |
| [Package configuration](../pyproject.toml), test fixtures and runbooks | Replace old command targets and import rules in the same changes as the new modules. Remove obsolete SDK fakes, lint exceptions and direct dependencies only after the last consumer moves. | Build and import the package, check console entry points, run the full suite and all import contracts. |

**Implementation sequence.** Move genuine shared definitions to their final homes as soon as a new path needs them. Update existing consumers directly. During phases 1–5, each builder replaces tests for their area with tests of observable behavior. Task 7D is the final caller sweep. It should never carry the entire test migration. Refresh the estimate at 0R if the inventory shows more work than the allotted tasks can cover.

## Scope decisions carried forward

| Previous proposal | Treatment in this project |
|---|---|
| D5, D6, D9, T3 and agent-facing T5 | Resolve through the replacement. Cancel separate rewrites of the retiring registry, runner, transcripts and report infrastructure. |
| H-02 follow-up, L-01, L-08 and audit completeness | Include dataset identity, uncertain-spend recovery, isolated test credentials and required audit evidence in the acceptance checks. |
| M-19 and M-04 | Preserve the existing per-resume reserve and arm-specific access rules for the baseline. A change needs a new benchmark decision and experiment version. |
| M-13 and L-04 | Use the question file as the wording authority. Record any alignment or ranking tie correction in a separate versioned fixture change so it cannot be mistaken for a runtime effect. |
| B7, B9 and B10 | Keep deployment, destructive-operation and release protections on the independent infrastructure track. They remain important before the affected operations. The replacement does not fix them automatically. |
| D8 and broad cosmetic cleanup | Keep the SQL safety rules stable. Defer changing parser behavior or cleaning code marked for removal. |

## Cutover runbook

**Current decision.** The [cutover review](13-cutover-review.md) keeps both live legs and retirement on hold. Use the reference harness from `b89be746` with the original `25c02e52` source for the public rollback check. The harness in the new branch refers to modules that did not exist at the reference revision.

| Point | Action | Stop if |
|---|---|---|
| Before implementation | Record the reference commit, lock, manifests, published outputs and location of private evidence. Use an isolated branch and separate storage for the candidate. | A reference cannot be reproduced or compared without changing its inputs. |
| Before pilot | Complete [offline acceptance](04-acceptance.md), name the owner of the go decision, declare the pilot budget and check resource identities. | A frozen batch would change, a required arm is unavailable or a comparison threshold has not been set. |
| After pilot | Reconcile every scheduled case, usage record and required audit. Record a disposition for each discrepancy. | A missing case, unaccounted charge, evidence leak, unexplained policy result or unresolved paired population remains. |
| Between batches | Migrate remaining callers and remove old paths. Rebuild from a clean checkout, replay the pilot evidence and freeze a new manifest for the final commit. | A caller still needs the old path or the final build changes accepted behavior. Repeat affected qualification if behavior changed. |
| First new section | Check counts and spend against the plan. Preserve the previous release until the new result and rollback rehearsal have both been reviewed. | A failed attempt disappears, a stop rule is bypassed or results from different runtime versions are mixed. |

### Rollback rehearsal

1. Stop new attempts. Preserve candidate checkpoints, traces, warehouse history, gateway usage and the first failing case. Identify pending external work before authorizing another attempt.
2. Open the previous pinned release in a separate clean checkout with its original dependencies and independent storage. Verify dataset and layer identities again. A Git checkout does not restore a changed warehouse or graph.
3. Reproduce a known result offline with the old release. Never feed a candidate checkpoint into a historical runner. Resume only a matching prior batch, or create a fresh experiment for any rerun.
4. Record the failure, affected results and spend. Keep candidate evidence quarantined from the comparison. Requalify the corrected commit against the failed check and all dependent checks before another cutover.
