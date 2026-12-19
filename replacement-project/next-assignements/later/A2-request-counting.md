# A2 · Request counting

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| A2.1 Map physical request boundaries | | 30 min | XS | Every Gateway and Databricks request class has a counter and a proposed bound or blocker. |
| A2.2 Exercise the Gateway transport | | 45 min | S | The exact public Q1 payloads send once or stop before dispatch under each tested fault. |
| A2.3 Exercise the Databricks SQL transport | | 60 min | S | Tests count statement submissions separately from setup, polling, fetching and cleanup. |
| A2.4 Hand off the request matrix | | 15 min | XS | E1 and the collectors receive the identity fields, fault results and open bounds. |

## Scope and dependencies

Pending. Start in wave 1 alongside B2 and D1. Use the [cutover review](../../13-cutover-review.md#2-a-logical-call-can-cause-several-physical-sends) and [public W limits](../../12-pilot-decision.md). The pilot limits are one physical task SQL submission, two physical answering requests and one physical blind extraction request. Separate service requests for setup, history and cleanup also need bounds. D1 measures Snowflake driver behavior independently. Use [the Gateway binding](../../../src/pharma_eval/gateway.py), [warehouse SQL](../../../src/pharma_eval/warehouse/sql.py) and [the public Q1 wire fixture](../../../tests/pharma_eval/replacement/gateway/test_q1.py).

## A2.1 Map physical request boundaries

- [ ] Pin the candidate SHA, lock and connector versions. Instrument the actual client transport with synthetic responses and a socket tripwire. Count at transmission so a request whose response is lost still counts.
- [ ] Classify OAuth acquisition and renewal, Gateway answering and extraction, SQL session setup, governance preflight, task execution, polling, fetch, close and independent history collection. Identify the stable logical operation and the physical send separately.
- [ ] Carry trusted run, attempt and logical call identity to Gateway headers, and record request IDs if returned. Preserve statement tags and statement IDs, including IDs learned before a failure. Keep authentication details and private evidence out of public logs.

## A2.2 Exercise the Gateway transport

- [ ] Run native W answering and scalar slots v2 extraction for public Q1 over the synchronous client with retry-free transport, redirects disabled and the existing model retry limit. Exercise both call paths and verify the blind extractor request isolates answer-key content.
- [ ] Inject 307 and 308, 429 and 503, connection and read timeouts, and a reply lost after fake acceptance. Assert physical counts on success, classified failure and every replay path. Reject an unsafe transport before auth or model dispatch wherever its settings cannot be guaranteed.
- [ ] Distinguish a model response with no visible content from an unknown billed outcome. Carry observations needed to reconcile multiple billable invocations associated with one request ID.

## A2.3 Exercise the Databricks SQL transport

- [ ] Exercise the locked connector beneath cursor execution, using synthetic HTTP or Thrift responses. Reproduce the reported v3 retry behavior with attempt count one. Test 429, 503, redirect and timeout or lost acknowledgement, including a first request recorded as accepted.
- [ ] Implement or demonstrate a pilot-local, fail-closed way to enforce at most one physical task submission. Count session open, governance statements, polling, fetch, cancel or close and history separately under success and faults. Keep existing nonpilot clients working.
- [ ] Test count and identity retention through a failure after a statement ID is observed. A missing acknowledgement leaves a potentially executed statement outstanding. Measure polling bounds independently of statement timeout and mark unsupported transport paths ineligible.

## A2.4 Hand off the request matrix

- [ ] Record per-fault counts by request class, configuration and exact tested path. Give E1 the dispatch boundary and maximum counts or explicit gaps. Give P1 and P2 the Gateway and SQL correlation inputs plus examples of lost responses.

## Acceptance and handoff

Planning allowance is 150 minutes. Deliver the socket-disabled tests, fault matrix and safe configuration or blocker to the integrator. Stop at an unbounded request class, unexpected second transmission or ambiguous acceptance. Preserve the reserved operation and reconcile independent records before further dispatch. Simulated transport counts leave route acceptance and billing qualification for 6C.
