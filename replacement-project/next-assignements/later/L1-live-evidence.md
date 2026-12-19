# L1 · Collect platform and budget evidence

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| L1.1 Prepare Snowflake evidence | | 30 min | XS | The operator has a capture plan and separate findings for R3-06 and auditor visibility. |
| L1.2 Verify Azure evidence | | 30 min | XS | The evidence identifies the effective target and all unknown route or billing assumptions. |
| L1.3 Reconcile prior exposure | | 30 min | XS | Each cap has an independently supported balance or a documented stop. |
| L1.4 Deliver the evidence register | | 30 min | XS | Each requirement has a dated source or blocker and a named next action. |

## Scope and dependencies

**Start at intake in parallel with the offline waves.** Reserve 120 minutes of active work. Assign Snowflake to `snow`, Azure to `dbx` and reconciliation and delivery to `opopo`. Fill the owner cells when the incoming team confirms assignments. Use existing records first. Follow the [connection authorization record](../questions/FUP-QUESTIONS.md#connection-authorization-record) and [pilot limits](../../12-pilot-decision.md). This task does not authorize service calls, paid captures or changes to accounts.

## L1.1 Prepare Snowflake evidence

- [ ] Prioritize the [December 22 target](../../../docs/plans/snowflake-round-three.md#L56-L59). Request an existing auditor export for the December 16 tool check from the account operator. The private run’s recorded UTC interval is 17:06:29 through 17:09:15. Account for the full session including setup and terminal events. Preserve the private source and its digest.
- [ ] If needed, draft one bounded auditor history request for the benchmark user. Identify the auditor identity and role, warehouse, window, required fields, row limit, truncation check and maximum requests. Include cost through suspension and cloud services. Give Ryan the request and a defensible upper bound or an explicit SKIP if unknown. Do not submit it here.
- [ ] Evaluate any existing capture separately for [4C bound P3 and P8 records](4C-snowflake-history.md) and [P3 cross-user visibility](P3-snowflake-evidence.md). Verify reader provenance, exact execution IDs, role, session, UTC time, status and coverage. Distinguish authored templates from submitted SQL. Preserve unmatched executions. Exclude bind values from shared evidence.
- [ ] Identify the current Snowflake account, warehouse, grants, effective role checks and billing limits from approved records. Missing S fixtures block 4C. Missing auditor visibility or cost bounds block Snowflake W.

## L1.2 Verify Azure evidence

- [ ] Compare the [Azure record](../../09-dbx-readiness.md) with current approved exports for the target workspace, warehouse, effective identities, deployed governance and auditor access. Record dates, scope and configuration changes.
- [ ] Check the effective Gateway target, model revisions, actual Q1 capability evidence, token ceilings, maximum invocations per request and all fee categories. Include both warehouses’ model requests. Identify what remains unknown even when a simulated request passes.
- [ ] Record applicable on-demand rate sources, unit rounding, maximum durations, startup and shutdown assumptions. Flag stale sources or unbounded quantities. Unknown shared Gateway exposure blocks both legs.

## L1.3 Reconcile prior exposure

- [ ] Obtain the original private [ledger handle and witness](../../../src/pharma_eval/budget.py) and independently trusted UUID, or document why their status is unknown. Distinguish an uninitialized authorization from lost state. Never create a new ledger or reconstruct a missing witness during this review.
- [ ] Match prior project activity to independent usage and billing records for the same period. Include failed sends, any approved capture, setup and outstanding amounts. Count each obligation once. Record genuine zero usage separately from unavailable data.
- [ ] For each $50 cap, subtract settled charges and open exposure. Charge every Gateway invocation to Databricks. Block further dispatch on missing records, unexplained differences or unbounded exposure. Store balances and sources privately.

## L1.4 Deliver the evidence register

- [ ] For each requirement list the source, capture date, applicable environment, private digest, owner, expiry condition and outcome. Distinguish established facts, mandatory startup checks and unresolved blockers. Keep credentials, raw history, account identifiers and private paths out of Git.
- [ ] Hand the register to [6C](6C-pilot-readiness.md). At 6C compare it with [E2](E2-integration-verification.md) and reject stale claims. Record any separate capture approval, its precise scope and the reservation required before execution. An unknown cost remains a stop.

## Acceptance and handoff

Complete with a [sanitized report](CUTOVER.md#completion-report) for both platforms, even if either is blocked. Flag any expiring evidence immediately. Preserve incomplete records for reconciliation, leave affected legs at SKIP and send the missing proof to its owner. A missing authorization or expired window gives no permission to rerun the tool check. External waits, actual capture and remediation are outside this estimate.
