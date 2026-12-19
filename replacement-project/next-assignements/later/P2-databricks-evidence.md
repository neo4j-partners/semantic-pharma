# P2 · Databricks governance and independent SQL history

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| P2.1 Verify target and governance | | 35 min | S | A mismatched target or missing control yields zero inference and task SQL. |
| P2.2 Record execution identity | | 35 min | S | Every submitted statement has a receipt, with absent server IDs explicitly unresolved. |
| P2.3 Collect the independent snapshot | | 45 min | S | The recorded window and all pages explain whether history is complete. |
| P2.4 Require exact pilot matches | | 35 min | S | Ambiguous history blocks qualification and legitimate repeated SQL remains distinct. |

## Scope and dependencies

**Proposed offline implementation, 150 minutes.** After [A2](A2-request-counting.md) and [E1](E1-lifetime-spend.md), supply the Azure W path for [P4](P4-pilot-command.md). The [existing matcher](../../../src/pharma_eval/evaluation/databricks_history.py) takes a snapshot. This task supplies its inputs and enforces the stricter pilot conditions. Use simulated SDK responses. Limit changes to Databricks paths and coordinate any shared [SQL backend](../../../src/pharma_eval/warehouse/sql.py) edits with P3.

## P2.1 Verify target and governance

- [ ] Bind the Azure workspace, warehouse, authenticated operator, execution principal and effective identity to the frozen experiment. Refuse an AWS profile, stale workspace or absent identity. The expected profile is `azure-rk-knight`. A CLI or MCP login alone establishes no benchmark privileges.
- [ ] Exercise [the deployed governance check](../../../src/pharma_eval/tools/preflight.py) once for all required principals before inference. Price and reserve preflight separately. Simulate missing masks, missing row filters and a partial response. Preserve the distinction between deployed checks and the auditor’s trusted policy.

## P2.2 Record execution identity

- [ ] Attach the trusted run, attempt, tool call and zero-based statement ordinal using the connector’s tested query-tag facility. Preserve bound parameters separately from the public SQL template. Avoid additional session mutation statements.
- [ ] Capture known execution IDs before cursor cleanup on success, failure, timeout and cancellation. Exercise failed close and lost acknowledgement. Record setup and history operations separately. Do not submit again to recover an ID.

## P2.3 Collect the independent snapshot

- [ ] Use independent auditor visibility over the exact workspace, warehouse, actors and half-open UTC window. Cover the interval through failed and delayed terminal events. Retain row IDs, execution and effective identities, status, SQL and tags privately. Simulate saturation, masked fields, pagination, clock skew and ingestion delay.
- [ ] Price the maximum permitted collection work, including polls and shutdown. Stop on exhausted bounds. Preserve unclaimed in-scope rows and separately reconcile known setup and collection work before projecting task evidence. Never manufacture history from local tool events.

## P2.4 Require exact pilot matches

- [ ] Exercise [the history tests](../../../tests/pharma_eval/replacement/dbx_history/) with identical SQL under distinct IDs, duplicate claims, incorrect tags, wrong actor, out-of-window rows, unexpected failed SQL and incomplete snapshots.
- [ ] Call `reconcile_databricks_history` across all relevant attempts. Require exact execution IDs for the pilot even when the historical matcher can infer a match by scope or tags. Preserve the historical fallback for older records. Reconcile compute lifetime separately from statement count.

## Acceptance and handoff

Hand the integrator a redacted fixture, coverage and identity checks, one-to-one match totals, setup cost categories and refusal reasons. Keep raw history private. Any unresolved execution or warehouse lifetime keeps the charge reserved and Azure W closed. Reconcile outstanding work before considering another run.
