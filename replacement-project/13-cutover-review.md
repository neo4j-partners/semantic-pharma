# Cutover review • 18 December 2026

**Keep the replacement on the integration branch. Do not switch benchmark traffic.** The conversation uses current LangChain and LangGraph APIs. The largest remaining risks are incomplete evidence after interruption, unreliable attribution of billable sends and unverified compatibility with the selected live model route.

opopo reviewed baseline `4abe0616` with xol (LangGraph and recovery), dbx (Gateway and Databricks), snow (Snowflake), and separate reviewers for portability, MLflow and release engineering. References below point to the reviewed code or identify the original failure. The supported command still runs **synthetic data only**. We made no live model, warehouse or Genie requests and used no sealed questions for the review probes. The [pilot limits](12-pilot-decision.md) remain in force.

| Decision | Evidence | Consequence |
|---|---|---|
| Continue offline work | Both official model integrations exercised a common schema. A full synthetic conversation used native tool and model limits with per-call evidence. | Keep one graph and one blind extraction contract. |
| Hold both live legs | The proposed model route cannot be assumed to accept the actual Q1 schema. Retries, warehouse billing windows and extraction charges remain unresolved. | No dispatch from either warehouse. Gateway charges for both belong to Databricks. |
| Hold retirement | Three operator commands depend on legacy packages. A reference rehearsal passed but deployment and recovery have no end-to-end proof. | Keep the previous runtime and data accessible in independent storage. |
| Keep the lock | Four of 18 packages have newer stable releases. Snowflake 5.4 changes connector behavior. | Run targeted upgrade reviews independently from the release. |

## Verification after corrections

**A1, B1 and C1 offline verification.** The focused command passed 76 pytest cases and 13 launcher tests. With the original dependency versions, 783 replacement tests passed with legacy imports blocked. A copy of a completed pre-change section reproduced its report byte for byte. A fresh four-case rehearsal also matched on replay.

The full working-tree run used the local PyArrow 23.0.1 environment. It passed 6,737 tests with 13 Docker cases excluded and 39 warnings. The sandbox denied a localhost bind in the remaining test. That test passed separately with loopback access. Ruff, formatting, mypy, dependency checks and all ten import contracts passed. The integration lock is unchanged. These checks establish offline behavior only.

**Historical verification at `b0c1c070015304f014446bcaf1a9c7a21c8a50ca`.** All 6,664 default offline tests passed with 13 Docker cases excluded and 40 warnings. All 716 replacement tests passed separately with legacy imports blocked. The launcher passed 12 tests. Ruff, formatting, mypy over 579 files, dependency checks and ten import contracts passed. The [lock](../uv.lock) stayed at SHA-256 `12c0bb2bb74d22754d9f981990e7cd9bab89764cea44afc7c62cf6c08b8be08b`.

xol independently reproduced the original concurrency failure and then verified the correction with four competing processes. The owner retained four audits, one strict score per trace and byte-identical replay. The full suite tests local behavior. Neither the test count nor the temporary version comparisons authorize a live benchmark.

## Findings in release order

### 1. The model route must support the actual schema

**Live compatibility remains open.** [The extractor](../src/pharma_eval/evaluation/extract.py) uses LangChain's [ProviderStrategy and ToolStrategy](https://docs.langchain.com/oss/python/langchain/structured-output) with a Pydantic schema, and disables automatic tool repairs. Retain the free-form answer and isolate extraction. A local strict validator does not imply that the provider enforces strict output on the wire.

The Azure [structured output limitations](https://learn.microsoft.com/en-us/azure/databricks/machine-learning/model-serving/structured-outputs) rule out Chat Completions `response_format` on the proposed Opus 5.5 route. Switching to tools is also unproven. Conversion of the eight public Q1 value items produced eight nested fields with four-way `anyOf` values. Azure's [function calling subset](https://learn.microsoft.com/en-us/azure/databricks/machine-learning/model-serving/function-calling) excludes that construct. A successful one-field mock cannot qualify this request.

**Acceptance.** Capture the *actual* answering tools and extractor request on a simulated HTTP transport. Check the route's published schema subset, forced-tool behavior, output cap and reasoning settings. Select a compatible, separately pinned extractor through standard LangChain configuration. Keep the task model, extractor model, strategy, resolved schema, single-pass setting and revision in the manifest. Reject incompatible combinations before admission. Do not silently change model, coerce the facts or introduce a provider parser.

**A1 implemented offline.** The public Q1 rehearsal exercises the actual W tool implementations against a synthetic backend and uses the eight public item positions in the [mock Gateway wire tests](../tests/pharma_eval/replacement/gateway/test_q1.py). Scalar slots v2 preserve integer, float, text and null values and use local validation for positions and slot consistency. V2 is opt-in and requires single-pass native ToolStrategy with a separate schema, model revision and limits pin. The [public pilot configuration](../src/pharma_eval/rehearsal.py#L73) binds both model revisions to the manifest. Replay checks the schema digest, version, strategy and single-pass setting independently of the supplied revision. The earlier v1 schema finding still applies. Exact live route compatibility and per-send accounting remain open.

### 2. A logical call can cause several physical sends

**Blocks both pilots.** The [section scheduler](../src/pharma_eval/benchmark.py#L637) accounts for a synthetic operation per attempt. The [project ledger](../src/pharma_eval/budget.py) has one outstanding reservation at a time. A real warehouse can remain billable while the next inference is needed. Releasing a reservation on SQL return would understate the charge. The [offline integration test](../tests/pharma_eval/replacement/verification/test_pilot.py) supplies immediate synthetic settlements to test call order and blocking. It cannot settle activation, idle time, history reads or shutdown.

- **Databricks.** A mocked HTTP pool recorded a second POST after each injected 429, 503, 307 or read timeout with the v3 retry policy set to one attempt on SQL connectors 4.9.0 and 4.11.0. The probe measured HTTP attempts. It could not establish whether the warehouse accepted or billed duplicate executions. A separate Gateway redirect probe produced two POSTs despite zero model retries. The revised [synchronous Gateway binding](../src/pharma_eval/gateway.py#L73) requires a caller-owned non-redirecting HTTP client. The transport must also have retries disabled. Verify statement tags, request IDs and execution identities against independent history. Include preflight and close operations.
- **Snowflake.** [The backend](../src/pharma_eval/warehouse/sql.py#L302) sets a server statement timeout. Version 4.8.1 retains separate login, network, chunk and teardown retry behavior. The [5.4.0 connector API](https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-api) limits initial sends and chunks with `retry_max_attempts=1`, but status checks for an accepted query can still retry under `query_timeout` or `execute(timeout=...)`. Check primary and secondary roles on each new session, capture setup and failed statement IDs, and close each attempt's pool. Test query acceptance followed by lost acknowledgement separately from polling. Require exact execution IDs for the new pilot. Keep the historical fallback separate.
- **Both.** A synthetic ledger rollback from a settled $30 Gateway charge to an empty snapshot with the same UUID admitted a second $30 before the fix. The adjacent `.witness` detects a database-only rollback, stale files and incomplete synchronization. Missing evidence stops both budgets. Keep the two files together. Existing ledgers without a witness need reconciliation. A coordinated rollback of both remains invisible without an independent billing record.

**Acceptance.** Freeze and reserve a full upper bound for each warehouse lifetime and per-send model charges, without double counting. Use authoritative settlement. Preserve unresolved exposure across crashes. Include failed attempts, blind extraction and independently collected history. Test delayed settlement and cap exhaustion before any live request. Do not weaken the current unsettled-charge stop to enable a demo.

### 3. Recovery needs ownership and durable evidence at the same boundary

**Blocks unattended execution.** [LangGraph checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) preserve graph state by thread. They cannot make an external side effect and a separate evidence file one atomic operation.

| Probe | Observed result | Disposition |
|---|---|---|
| Two resumes read the same pause | An older caller could replace four completed audit rows with one. The report still showed four. | Fixed at the [command boundary](../src/pharma_eval/candidate.py#L304). An exclusive output lock now spans recovery, execution, evidence writes and replay. Retain the section lock. |
| Two callers pass the same empty-thread check | Direct [run_attempt](../src/pharma_eval/benchmark.py#L162) callers obtained two answered traces and two synthetic SQL executions for one attempt. | B1 now requires an atomic claim before any model or tool runs. This row records the original probe. |
| Crash after section completion, before [evidence.save](../src/pharma_eval/candidate.py#L416) | The scheduler can checkpoint a receipt while the audit, observations and history exist only in process memory. Partial saves are rejected. | Persist one restricted evidence record per completed attempt before marking it complete. Interrupt after each durable write and require safe replay or an identified reconciliation case. |
| Explicit resume after an exhausted zero-retry run | One W run charged 50 synthetic microdollars. Resume admitted another attempt and raised the total to 100. | A [pinned public pilot](../src/pharma_eval/benchmark.py#L741) rejects retries and reuses the saved receipt even after repeated resumes. Historical sections keep their original retry windows. E1 must still cover new stores and outstanding charges across services. |

Keep [SQLite](https://docs.langchain.com/oss/python/langgraph/persistence) for local, synchronous rehearsals. Preserve synchronous checkpoint writes, distinct attempt and section threads and the tested worker drain rules. For distributed execution first prove competing owners cannot acquire the same attempt. A database change alone is insufficient. Use [LangGraph fault handling](https://docs.langchain.com/oss/python/langgraph/fault-tolerance) only for explicitly safe operations. Never retry ambiguous paid work automatically.

**B1 implemented offline.** Attempt ownership uses a manifest-bound SQLite transaction in the same `checkpoints.db` as LangGraph. Continuation must match the paused predecessor trace and checkpoint. An interrupted claim stays claimed for reconciliation. Pre-change stores are replay only. Start fresh for new runs and keep the command and section locks. The [claim tests](../tests/pharma_eval/replacement/attempts/test_claims.py) cover competing processes, lost writers and invalid stores. B2 still owns durable completion across audit and history writes.

### 4. Scoring must verify the quoted value

**Historical failure.** The original [quote check](../src/pharma_eval/evaluation/extract.py#L357) verifies that the cited excerpt appears in the answer. A reviewer reproduced a strict pass with an answer stating 41, a verbatim quote stating 41 and an extracted value of 42 matching the hidden key. This reproduces an existing benchmark limitation. Changing it in-place would invalidate historical comparisons.

**C1 implemented offline.** New manifests pin the blind `value-v2` policy. It checks whether the quoted answer supports the extracted value before scoring against the key. Unsupported claims withhold the score and retain disputed positions and reasons. Q1 uses one labelled observation per line, such as `Commercial share: 26.43%`. Labels and units live in the trusted case. Ambiguous prose requires review. The benchmark should report how many cases this excludes. Historical manifests retain `quote-v1`. The [support tests](../tests/pharma_eval/replacement/accuracy/test_support.py) cover the reproduced contradiction, numeric and unit boundaries, ordering, absence and public Q1.

**Fixed in this review.** A valid-looking structured response carrying refusal metadata could score. In a separate answering path, text alongside refusal blocks or incomplete metadata could reach tools. [Shared terminal classification](../src/pharma_eval/tool_context.py#L130) now rejects those responses before tool dispatch or scoring, while retaining the reason. Unknown provider SDK exceptions still propagate and need a corresponding unresolved receipt.

#### C1 evaluation cases

Separate support for an extraction from correctness against the key. Perform the support check blind. Preserve the original observation, disputed position, reason, audit evidence and spend, with no extra inference. Pydantic can validate shape, finite values and consistency with `given`. A type check alone cannot establish subject, sign, units or negation.

| Answer and extraction | Expected outcome under value-v2 |
|---|---|
| Quote states 41, extracted 42, key 42 | Withhold the answer score because the extraction contradicts its evidence. |
| Quote states 41, extracted 41, key 42 | Score 0. The extraction faithfully represents a wrong answer. |
| Quote states 42, extracted 42, key 42 | Score 1 if all other requirements pass. |
| Value taken from a different cohort, substring of 142, changed sign or mg converted to g without rescaling | Withhold. Require explicit unit and percentage conventions before normalization. |
| A and B presented as a set or a ranking | Allow reordering only for sets. Require evidence for an empty set. |
| Explicit negation versus silence | Preserve the distinction between a stated false value and an absent statement. |

**Why measure exclusions.** In a sensitivity check on the [synthetic reference](../tests/fixtures/replacement/baseline-0c.yaml), withholding only `sample-a/K/r1` reduced scored runs from 10 to 9 of 12, paired runs from 6 to 2 and paired questions from 2 to 1. The mean K minus W gap moved from −0.25 to −1.00. The common-question gap stayed at −1.00. This is a hypothetical exclusion. The fixture contains no raw quotes, so it cannot establish the prevalence of unsupported answers. Report common-population and full-population results separately.

### 5. MLflow owns evidence, but the application still runs the scorer

**Architecture decision before retirement.** [Replay](../src/pharma_eval/evaluation/replay.py#L348) calls the domain `score()` directly and writes native MLflow feedback. [The decorated accuracy scorer](../src/pharma_eval/evaluation/scorers.py#L326) and [GenAI evaluation](https://mlflow.org/docs/latest/api_reference/python_api/mlflow.genai.html#mlflow.genai.evaluate) are exercised in tests. The proposed end-to-end MLflow evaluation workflow has not yet replaced the production scoring path.

- Keep [MLflow datasets](../src/pharma_eval/experiment.py#L376), explicit attempt spans, evidence checks and pharmaceutical scoring rules. Automatic tracing should be enabled only after testing span duplication, private artifacts and blind inputs. Extraction runs outside the answering trace. Link its own receipt and restricted evidence to the attempt.
- Make [native evaluation over saved traces](https://mlflow.org/docs/latest/genai/eval-monitor/running-evaluation/traces/) the **single writer** for fresh, reconciled final traces if it preserves the required identity, coverage and exclusions. Prove this on the eight-run, nine-attempt fixture. Check that only six strict scores appear and a second replay writes none. Compare scores, trace IDs, experiment ownership, error cases and retry policy. Keep the reconciliation step read-only. Never dual-write via both evaluation and `log_feedback`.
- **Fixed locally.** Previously, span-level human feedback with a boolean false could masquerade as trace-level integer zero. [Replay validation](../src/pharma_eval/evaluation/replay.py#L402) now checks source, type, scope, validity and evidence. New value-checked records use `pharma_eval.strict.v2`. Historical replay accepts `pharma_eval.strict.v1` and old default CODE records only with otherwise matching evidence. This assumes a trusted store.
- Simultaneous low-level replay calls can still write duplicate feedback. The CLI now owns the directory throughout publication. Direct library calls still require an exclusive evaluator for the experiment. Never delete conflicting feedback automatically. See the [MLflow feedback API](https://mlflow.org/docs/latest/api_reference/python_api/mlflow.html#mlflow.log_feedback).

### 6. The operator workflow is incomplete

**Blocks retirement.** The [entry points](../pyproject.toml#L43) still direct `pharma-eval`, `pharma-score` and `pharma-bench` to retiring code. An AST inventory at review time found 108 Python paths importing legacy code outside the retiring packages, including one source file, 15 scripts and 92 test or support files. The candidate tests themselves passed with retired imports blocked. Repeat the [caller inventory](10-caller-ownership.md) after each migration. Include [script command routing](../scripts/live/bench.py), test fixtures and dynamic strings.

- **Packaging.** The [wheel resource list](../pyproject.toml#L86) does not cover native Snowflake knowledge, the governance script and native catalog used by the Snowflake compiler. Explicitly decide which commands require a checkout. For supported installed commands, exercise native loading, plan generation, compile and snapshot outside the repository, with outputs in a temporary directory.
- **Leak checks.** [The static scanner](../scripts/questions/leak_scan.py#L39) now covers the active paths. Synthetic markers were found in all 24 expected tracked paths. This does not cover generated prompts, live results or untracked files. Migrate the legacy schema and shingle imports before deletion.
- **Release automation.** [CI](../.github/workflows/ci.yml) push coverage targets main and next. Require a recorded check on the integration SHA before promotion, including the installed wheel, legacy-import isolation and launcher tests. No new paid CI job was started.
- **Rollback.** Nine public reference cases passed against archived `25c02e52` source with the original `b89be746` harness. A repeat confined third-party imports to matching historical versions. All 64 project modules came from that archive. Use the original harness (SHA-256 `5e04cc792fc60b2d8f34b535356795b1b4f699adce93a82f690f30c0766bd453`). The current harness imports moved modules. A clean historical install, external layer rollback and recovery of a frozen batch are still untested. Follow the [rollback procedure](05-migration.md#rollback-rehearsal).

## What to keep and what to simplify

| Area | Keep | Change next |
|---|---|---|
| Conversation | [create_agent](https://docs.langchain.com/oss/python/langchain/agents), typed tools, context validation, public result projection, checkpointed [call limits](https://docs.langchain.com/oss/python/langchain/middleware/built-in) | Retain the opt-in one-tool and single-pass controls. Derive the middleware policy digest from the immutable route and limits. A policy name alone cannot identify a configuration. Reject changes on resume. |
| Section scheduling | Seeded order, finish-order stops, load drain and one active Genie request | The [finish node](../src/pharma_eval/benchmark.py#L547) owns in-process futures. Prototype per-attempt graph tasks with durable receipts. Require parity on worker order and stop races before removing the scheduler logic. |
| Extraction | One blind schema, native structured responses, explicit strategy, local validation and portable stop reasons | Remove provider assumptions from command composition. Verify the strategy and single-pass setting against trusted experiment configuration during replay. Never introduce model wrappers or a parser per model. |
| Analysis | Preregistered comparison families, exclusions and domain rules | [reporting.py](../src/pharma_eval/reporting.py) combines SQL route analysis, spend reconciliation, context metrics and release decisions in 1,668 lines. Move pure route and cost calculations behind named functions in separate modules after behavior is pinned. Reuse the existing evidence types. |
| Evidence | Stable identities, isolated tracking, fail-closed validation | Store per-attempt decisions once. Generate report files from committed evidence. Do not make JSON summaries a second authority for scheduling or settlement. |

## Library comparison

Compared installed distributions and `uv.lock` to the highest non-yanked stable PyPI releases published by December 18, 2026. The links identify the compared releases. Fourteen of 18 matched. These are the runtime, evaluation and connector packages reviewed. Other dependencies were outside this comparison.

| Package | Installed and locked | Stable release | Release date | Recommendation |
|---|---:|---:|---|---|
| [langgraph](https://pypi.org/project/langgraph/1.3.4/) | 1.3.4 | 1.3.4 | 2026-12-16 | Keep |
| [langgraph-prebuilt](https://pypi.org/project/langgraph-prebuilt/1.1.3/) | 1.1.3 | 1.1.3 | 2026-11-19 | Keep |
| [langgraph-checkpoint](https://pypi.org/project/langgraph-checkpoint/4.4.1/) | 4.4.1 | 4.4.1 | 2026-12-16 | Keep |
| [langgraph-checkpoint-sqlite](https://pypi.org/project/langgraph-checkpoint-sqlite/3.2.0/) | 3.2.0 | 3.2.0 | 2026-12-10 | Keep |
| [langchain](https://pypi.org/project/langchain/1.7.0/) | 1.7.0 | 1.7.0 | 2026-12-15 | Keep |
| [langchain-core](https://pypi.org/project/langchain-core/1.9.5/) | 1.9.5 | 1.9.5 | 2026-12-14 | Keep |
| [langchain-openai](https://pypi.org/project/langchain-openai/1.8.11/) | 1.8.11 | 1.8.11 | 2026-12-17 | Keep |
| [langchain-ollama](https://pypi.org/project/langchain-ollama/1.2.0/) | 1.2.0 | 1.2.0 | 2026-11-23 | Keep |
| [mlflow](https://pypi.org/project/mlflow/3.18.2/) | 3.18.2 | 3.18.2 | 2026-12-17 | Keep |
| [mlflow-skinny](https://pypi.org/project/mlflow-skinny/3.18.2/) | 3.18.2 | 3.18.2 | 2026-12-17 | Keep |
| [openai](https://pypi.org/project/openai/3.73.0/) | 3.73.0 | 3.73.0 | 2026-12-18 | Keep |
| [databricks-sdk](https://pypi.org/project/databricks-sdk/0.178.0/) | 0.170.0 | 0.178.0 | 2026-12-17 | Test separately |
| [databricks-sql-connector](https://pypi.org/project/databricks-sql-connector/4.11.0/) | 4.9.0 | 4.11.0 | 2026-12-09 | Test separately |
| [snowflake-connector-python](https://pypi.org/project/snowflake-connector-python/5.4.0/) | 4.8.1 | 5.4.0 | 2026-12-11 | Hold at 4.x |
| [pydantic](https://pypi.org/project/pydantic/2.14.4/) | 2.14.4 | 2.14.4 | 2026-11-19 | Keep |
| [sqlalchemy](https://pypi.org/project/sqlalchemy/2.1.10/) | 2.1.10 | 2.1.10 | 2026-12-04 | Keep |
| [pyarrow](https://pypi.org/project/pyarrow/26.0.1/) | 26.0.1 | 26.0.1 | 2026-11-03 | Keep |
| [sqlglot](https://pypi.org/project/sqlglot/30.41.0/) | 30.35.0 | 30.41.0 | 2026-12-17 | Test separately |

### What the version tests established

We ran Python 3.14.10 with sockets disabled. Candidate packages were installed only into temporary import directories. We checked import paths and versions. The checkout's environment and `uv.lock` did not change. Overlays retain other installed dependencies and cannot establish clean-install compatibility.

| Comparison | Locked | Temporary versions | Interpretation |
|---|---:|---:|---|
| Databricks SDK 0.178.0, SQL connector 4.11.0 and SQLGlot 30.41.0 | 385 passed | 385 passed | The combination resolves under the current constraints. The independent SQL retransmission probe still failed. Split SDK changes from parser changes for attribution. |
| Snowflake 5.4.0 with protobuf 6.33.6 | 265 passed | 261 passed, 4 failed | The project requires Snowflake below 5. A disposable resolver run also changed protobuf from 7.36.2 and removed six dependencies. Treat as a separate major migration. |

The three [Snowflake failure-classification tests](../tests/pharma_eval/test_infra_snowflake.py) use a legacy synthetic HTTP 507 exception which the new driver retains as a compatibility class. A [preflight expectation](../tests/pharma_eval/test_snowflake_preflight.py) failed on an added error prefix. These results do not establish a live HTTP 507 failure. Keep the historical fixtures. Build new recordings for native 5.x errors, reauthentication, timeouts, redaction, session eviction and rate limits. See the [Snowflake migration guide](https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-upgrade).

The installed 4.x connector warns about the [optional pandas and Arrow integration](https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-pandas). The benchmark uses row fetching. A synthetic Arrow row test passed, which gives no assurance about DataFrame APIs. The SQLAlchemy [noload deprecation](https://docs.sqlalchemy.org/en/21/orm/queryguide/relationships.html#sqlalchemy.orm.noload) originates in MLflow endpoint metadata. No trace failure was attributed to it.

To repeat the comparisons, use independent temporary environments and record imported versions before each run. Run the following selections on both sides with telemetry disabled. Do not use the Snowflake 5.x overlay for the Databricks comparison.

```bash
export MLFLOW_DISABLE_TELEMETRY=true LANGSMITH_TRACING=false LANGCHAIN_OPENAI_TCP_KEEPALIVE=0
timeout 450 python -m pytest --disable-socket -q \
  tests/pharma_eval/replacement/{gateway,dbx,dbx_history,audit,sf_history,tools,snow,accuracy,graph,verification/test_pilot.py} < /dev/null
timeout 300 python -m pytest --disable-socket -q \
  tests/pharma_eval/replacement/{sf_history,snow} \
  tests/pharma_eval/test_{snowflake_backend,infra_snowflake,snowflake_preflight,sf_statement_ids}.py < /dev/null
```

## Next assignments

For the internal walkthrough use the [demo checklist](next-assignements/DEMO-internal-comparison.md). The [deferred cutover handoff](next-assignements/CUTOVER.md) preserves the original requirements. It separates the proposed pilot implementation and caller migrations from the review estimates below.

The original [delivery estimate](03-delivery-plan.md) measures the original scope. A1, B1 and C1 reached their offline checkpoints. The remaining tasks need implementation or review. A passing spike does not authorize live execution. Re-estimate 6C and 7D once the experiments resolve the open choices.

| Task | Owner | Time | Finish when |
|---|---|---:|---|
| A1 • Schema and route | dbx | 2 h | Implemented offline. Public Q1 wire and pinned scalar extraction contract exercised with simulated transport. |
| B1 • Attempt claim | Execution | 2.5 h | Implemented offline. Atomic claims and process interruption exercised with a shared checkpoint store. |
| C1 • Value support | Evaluation | 2 h | Implemented offline. Unsupported extracts withhold scores under the pinned value support policy. |
| D1 • Session behavior | snow | 2.5 h | The 5.x lab reproduces driver errors, role renewal and statement IDs with no silent re-submission. Keep this outside the release lock. |
| A2 • Request counting | dbx | 2.5 h | Fake transport counts are verified for redirects, timeouts, lost responses, 429 and 503, including setup and polling. |
| B2 • Durable completion | Execution | 3 h | A persisted attempt can rebuild the evidence after each tested crash point. No inferred success or paid replay. |
| C2 • Native evaluation | Evaluation | 3 h | One MLflow writer reproduces the eight-run fixture, provenance and unchanged replay counts. |
| D2 • Packaging | Release | 2 h | Supported Snowflake commands run from a wheel outside the checkout or are explicitly scoped to source checkouts. |
| E1 • Lifetime spend | Budget | 3 h | The one-attempt limit and outstanding charges survive restart. Concurrent billing windows retain priced upper bounds. |
| E2 • Integration verification | Release | 2 h | A clean candidate produces a recorded test, isolation and packaging result for the actual integration revision. |
| R • Independent review | xol and opopo | 1 h | Reconcile all remaining live prerequisites and approve or explicitly skip each leg. |

Continue with A2, B2 and D1, followed by C2, D2 and E1. E2 and independent review follow integration. Continue [4C and 4F](11-snow-qualification.md) independently when their external evidence becomes available. The public warehouse-only trial does not depend on the S or N arms. Keep the pilot serial and preserve the separate authorization gates for retirement.
