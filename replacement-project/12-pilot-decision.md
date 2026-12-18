# Public pilot decision

**December 18, 2026.** The [offline review](03-delivery-plan.md#phase-5--qualify-the-candidate-offline) pins candidate `eaa418e2` and its dependency lock. Any change to enable live execution requires a new tested revision.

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
| Hard stop | One question per eligible warehouse, one attempt, at most one task SQL execution, two answering calls and one blind extraction. Zero automatic retries at every layer. A second requested tool execution ends the trial. Account separately for all preflight, startup, history, logging and shutdown work. |
| Acceptance | The frozen question yields one complete linked attempt, an independently reconciled history, one validated extraction, strict score 1 and no policy violation. Account for every billable operation including failures. Missing evidence or a breached limit blocks qualification. One case cannot establish statistical equivalence or qualify other arms. |

## What 6C still needs

The team selected Q1 as the smallest public case. The operator command currently runs only synthetic examples. Supplying real credentials will not turn it into a live runner. The delivery plan's one hour for 6C covers the readiness review. Re-estimate live integration once the platform owners can establish the route and billing bounds.

| Owner | Evidence to present to opopo |
|---|---|
| dbx | The Azure Gateway route and revision, an upper bound for all model and SQL charges, and a complete independent statement history. Include activation, the idle tail, unsuccessful calls and any extra Gateway charges. |
| snow | The correct Q1 key and role, a bound on warehouse and cloud services charges and the [recorded history check](11-snow-qualification.md). The Snowflake leg also needs the Azure Gateway evidence for its model calls. |
| Execution and budget engineers | A test showing that the [project ledger](../src/pharma_eval/budget.py) reserves a ceiling for each transmission, rejects a second tool dispatch and blocks restart on an unresolved charge. Include setup and evidence collection. |
| xol | Independently review the exact candidate, scope, rate evidence, zero-retry settings, trace coverage and reconciliation before opopo releases either leg. |

The platform owners can gather evidence in parallel. Rehearse the integrated limits offline before starting a single serial pilot. Repeating the synthetic section alone cannot qualify a live route.

## Before spending anything

1. Bind every potentially billed transmission to a priced maximum in the same persistent project ledger. Reserve before sending and reconcile actual usage against independent evidence. Unresolved charges stop future dispatch. One section receipt cannot establish the cost of all underlying calls.
2. Verify the exact Gateway endpoint and selected model support the chosen native LangChain output strategy. The offline tests exercise a simulated OpenAI-compatible endpoint. They do not prove compatibility with a specific live model.
3. Enforce the call limits above in the live execution path. Include the Databricks governance check for every principal, the Snowflake role checks, and complete independent history collection in the reservation. The current operator command uses synthetic transports and accepts no live mode.
4. Record candidate and reference identities, any extra reference costs and all approved maximum charges before dispatch. If a bound is missing, retain the skip decision. Keep [Snowflake N](11-snow-qualification.md) disabled until its own qualification is complete.

The existing runtime remains available pending qualification. Retirement, deployment to a production environment and a full benchmark campaign are outside this decision.
