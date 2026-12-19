# D1 · Snowflake session behavior

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| D1.1 Pin the connector lab | | 30 min | XS | Isolated environments record exact versions and leave the release lock unchanged. |
| D1.2 Count physical driver requests | | 60 min | S | A fake wire counts each request class under faults and identifies any submission replay. |
| D1.3 Prove session isolation and query ID retention | | 45 min | S | Reconnect, setup failure and close tests verify both roles and retain known IDs. |
| D1.4 Publish the compatibility decision | | 15 min | XS | Evidence names the tested candidate, unresolved gaps and the conditions for D2. |

## Scope and dependencies

Pending. Compare locked Snowflake connector 4.8.1 with 5.4.0 in a separate lab. Use the [cutover review](../../13-cutover-review.md) and the [public W pilot limits](../../12-pilot-decision.md). Focus on the connection factory, pool and error classification in [warehouse SQL](../../../src/pharma_eval/warehouse/sql.py), the role probes in [Snowflake preflight](../../../src/pharma_eval/sf/preflight.py) and the existing [pool tests](../../../tests/pharma_eval/replacement/sf_history/test_pool.py). D2 follows this compatibility decision.

## D1.1 Pin the connector lab

- [ ] Record the source SHA, lock digest, Python, connector and Arrow versions. Keep the comparison environment and dependency resolution outside the release environment.
- [ ] Clear service credentials before collection. Guard sockets or use a local simulated endpoint with outbound traffic denied. Keep the 4.8.1 driver fixtures frozen.
- [ ] Compare PyArrow 26.0.1 and 23.0.1 in two isolated environments with the same Python 3.14 patch, pandas version and Snowflake connector 4.8.1. Record import warnings without suppression. Repeat the same offline cursor row fetch for decimal, text, boolean and null over two batches. Compare values and types. Keep the 5.4.0 lab separate. Report any unresolved environment issue when the 30-minute allowance ends.

## D1.2 Count physical driver requests

- [ ] Instrument below the connector API. For each version, count login and renewal, session setup, query submission, status polls, chunks and teardown separately. Record all sends even if `execute` raises.
- [ ] Test 429, 503, 507, timeout, expired session and a lost reply after synthetic acceptance. For 5.4.0 explicitly test `retry_max_attempts=1` and the behavior of accepted status checks under a query or execute timeout.
- [ ] Make a second task submission fail the test. Keep separately counted status and chunk calls visible. Record which guard can enforce the submission ceiling and where physical requests still need a bound.
- [ ] Verify exception classes and IDs using the connector version that emits them. Exercise transport exhaustion, SQL failure, server statement timeout, cancellation and reauthentication. Keep unsupported error shapes unresolved.

## D1.3 Prove session isolation and query ID retention

- [ ] Give each attempt a fresh pool and close it on success, error and interruption. Test two principals with an identical display name, changed session timeout and reconnect inside one attempt.
- [ ] Check actual primary and secondary roles on startup and each reconnect. Verify W has no layer reader grants inherited through session setup. Keep S reader setup distinct. Count setup and role checks separately from task SQL.
- [ ] Capture query IDs from successful, failed and setup statements before cleanup. Inject a close fault after a known execution and ensure the known ID survives. Stop on a lost acknowledgement without an exact ID and preserve the attempted send for reconciliation.

## D1.4 Publish the compatibility decision

- [ ] Record the fault matrix, counts by request class, version-specific error mappings, role checks and query-ID coverage. State whether the lab supports a future migration and give D2 the tested environment and fixture locations.
- [ ] Keep historical attribution fallback separate from the new public pilot's exact-ID requirement. Preserve the locked dependency and its existing behavior.

## Acceptance and handoff

Planning allowance is 150 minutes. Hand off the environment pins, lock checksum, test output and request matrix to the integrator and D2. A second submission, unbounded request class, unverified role or unresolved ID keeps live admission closed. Preserve the receipt and independent evidence after ambiguous acceptance and reconcile before any retry. Synthetic evidence leaves the live session, metering and pricing gates open.
