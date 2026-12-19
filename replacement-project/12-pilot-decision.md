# Internal demo and live spending limits

**The [internal comparison](next-assignements/README.md) requires two live runs of the replacement.** Support empty targets and allow verified reuse with four-table isolation. [Prepare the same four full Q1 tables](next-assignements/both-todo/SLICE-four-tables.md) and develop the live path in parallel. Use actual answers, application traces and available usage records. No separate reviewer, auditor account, query-history export or December 22 recording is required. Keep role-based access, masking and read-only controls. Mark observed measurements, estimates and unknowns separately.

**New paid runs remain on hold.** The replacement command uses simulated services. Current blockers for a fresh comparison include a live execution path, a compatible model route, confirmed remaining budgets and enforceable upper bounds. Removing the auditor does not supply those missing pieces.

Before provisioning, loading or inference, opopo checks the applicable limits and releases only authorized, bounded steps. See [the operating decisions](next-assignements/questions/FUP-QUESTIONS.md#follow-up-questions-round-4).

- Bound setup, staging, storage, loading, reference SQL and cleanup before spending. Use separate setup and read-only agent identities. Record these costs separately within each cap. Require matching table counts and six-channel DuckDB reference results from both warehouses before inference.
- Use public Q1, MARKET_ACCESS and warehouse tools only. Check actual roles and required governance before inference. Run Azure first and then eligible Snowflake, one worker and one attempt per platform.
- Supply the same four-table schema before the first call. Disable discovery and samples. Allow at most one physical task SQL submission and two physical answering requests per platform. Use manual scoring and local MLflow. Leave the optional blind extraction call unused. Disable retries and redirects. Stop on a second requested tool execution or an uncertain charge.
- Keep cumulative spend within $50 on Databricks including Gateway usage for both platforms and $50 on Snowflake. Include setup, failures, idle time and shutdown. Use verified applicable published rates, reserve before spending and skip unpriced work. No additional paid services.
- Show the observed fact matches out of eight, elapsed time, tokens, application SQL calls and approximate cost when available. Label the sample size and limitations. Never turn missing policy evidence into a passing formal score.

## Earlier cutover decision

The following record applies only to full release qualification. It is retained for historical context.

**December 18, 2026.** The [offline review](03-delivery-plan.md#phase-5--qualify-the-candidate-offline) pins original candidate `eaa418e2` and its dependency lock. The [reviewed corrections](13-cutover-review.md#verification-after-corrections) passed offline at `b0c1c070` under that same lock. Any change to enable live execution requires a new tested revision.

**Skip both live legs.** The user authorized a bounded public pilot and excluded unpriced operations. Neither platform has a verified worst-case cost for the whole run. Authentication checks and simulated calls have not consumed a pilot reservation. No live SQL, Genie messages or model requests were dispatched for the replacement.

| Resource | Project ceiling | Why admission remains closed |
|---|---:|---|
| [Azure Databricks and Gateway](09-dbx-readiness.md) | $50 total | Every model call for both warehouses belongs here. Confirm the effective route, model capabilities, token ceiling, Gateway extras and SQL activation through shutdown, including preflight and audit. |
| [Snowflake](09-snow-readiness.md) | $50 total | Published credit pricing does not bound cloud services or the lifetime of a resumed warehouse. Confirm the data, role and history requirements separately. |
| Other services | $0 additional | Only the existing Codex allowance is authorized. Skip unpriced dependencies. |

## Proposed first comparison if the limits become enforceable

Use the same public case on each warehouse, with separate, pinned experiments. This fixes the initial test scope before observing outcomes. If the pilot cannot fit, skip it and preserve the evidence of the decision.

| Setting | Proposed value |
|---|---|
| Question | Q1 in [the public question file](../eval/questions/questions.yaml), role MARKET_ACCESS. File SHA-256 `387a77115532eb434ece9b10f1a05b9476cf8402ce2aa79bffc81b88b2d994ed`. Exclude sealed questions and all historical pilot batches. |
| Treatment | Warehouse tools only (W). Azure first, then Snowflake if independently eligible. One worker. Preserve role-specific visibility. Keep the trials separate from historical B2 and B3 results. |
| Required inputs | Pin the approved code and lock, dataset and answer-key revision, layer, schemas, credentials profile name, model route and revision, generation limits and extractor strategy. Verify the Snowflake question mapping and corresponding key before that leg. Do not reuse an unrelated key. |
| Hard stop | One question per eligible warehouse and one attempt. Allow at most one physical task SQL submission, two physical answering requests and one physical blind extraction request. Reconcile executions and billable Gateway invocations independently, including multiple invocations under a single request ID. Disable automatic retries and redirects. A second requested tool execution ends the trial. Account separately for all preflight, startup, history, logging and shutdown work. |
| Acceptance | The frozen question yields one complete linked attempt, an independently reconciled history, one validated extraction, strict score 1 and no policy violation. Account for every billable operation including failures. Missing evidence or a breached limit blocks qualification. One case cannot establish statistical equivalence or qualify other arms. |

## What 6C still needs

The [cutover review](13-cutover-review.md) records offline verification of the actual W tools with synthetic transports and the public Q1 scalar slots v2 extractor. V2 uses opt-in, separately pinned, single-pass ToolStrategy. The exact live model route still requires qualification. Value support v2 withholds unsupported scores and historical replay retains its pinned scoring policy.

Attempt ownership uses atomic claims in the section’s `checkpoints.db`. Pre-change stores are replay only. Per-send limits and durable completion still need verification. Keep the ledger and adjacent `.witness` file together. On mismatch, stop and reconcile against independent billing evidence.

The Snowflake Q1 mapping agrees offline with the shared key, role and four frozen tables. Fresh session roles, transport behavior and complete exact-ID history remain live prerequisites.

The team selected Q1 as the smallest public case. The operator command currently runs only synthetic examples. Supplying real credentials will not turn it into a live runner. The delivery plan's one hour for 6C covers the readiness review. Re-estimate live integration once the platform owners can establish the route and billing bounds.

| Owner | Evidence to present to opopo |
|---|---|
| dbx | The Azure Gateway route and revision, an upper bound for all model and SQL charges, and a complete independent statement history. Include activation, the idle tail, unsuccessful calls and any extra Gateway charges. |
| snow | For W, confirm the Q1 key, actual session roles and complete history with exact IDs. Bound warehouse and cloud services charges and verify Azure Gateway admission for its model calls. [R3-06](11-snow-qualification.md) separately qualifies the S arm’s bound metric and policy statements. |
| Execution and budget engineers | Show that the execution guard rejects a second tool request. Prove the [project ledger](../src/pharma_eval/budget.py) reserves a ceiling for each transmission and blocks restart on an unresolved charge. Include setup and evidence collection. |
| xol | Independently review the exact candidate, scope, rate evidence, zero-retry settings, trace coverage and reconciliation before opopo releases either leg. |

The platform owners can gather evidence in parallel. Rehearse the integrated limits offline before starting a single serial pilot. Repeating the synthetic section alone cannot qualify a live route.

## Before spending anything

1. Bind every potentially billed transmission to a priced maximum in the same persistent project ledger. Reserve before sending and reconcile actual usage against independent evidence. Unresolved charges stop future dispatch. One section receipt cannot establish the cost of all underlying calls.
2. Verify the exact Gateway endpoint and selected model support the chosen native LangChain output strategy. The offline tests exercise a simulated OpenAI-compatible endpoint. They do not prove compatibility with a specific live model.
3. Enforce the call limits above in the live execution path. Include the Databricks governance check for every principal, the Snowflake role checks, and complete independent history collection in the reservation. The current operator command uses synthetic transports and accepts no live mode.
4. Record candidate and reference identities, any extra reference costs and all approved maximum charges before dispatch. If a bound is missing, retain the skip decision. Keep [Snowflake N](11-snow-qualification.md) disabled until its own qualification is complete.

The existing runtime remains available pending qualification. Retirement, deployment to a production environment and a full benchmark campaign are outside this decision.
