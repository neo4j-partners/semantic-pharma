# P1 · Gateway route and usage evidence

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| P1.1 Check the frozen requests | | 35 min | S | Each allowed setting has exact route evidence or a recorded reason to skip. |
| P1.2 Bind sends to reservations | | 35 min | S | Every outgoing test request resolves to one admitted operation and attempt. |
| P1.3 Reconcile independent usage | | 50 min | S | Every billable invocation maps once, including fan-out and terminal failures. |
| P1.4 Exercise admission failures | | 30 min | XS | The receipt matrix identifies every blocked and unresolved case. |

## Scope and dependencies

**Proposed offline implementation, 150 minutes.** Start after [A2](A2-request-counting.md) and [E1](E1-lifetime-spend.md). Supply [P4](P4-pilot-command.md) with a route check and a way to match sends to independent Gateway usage. Both warehouses depend on this work. Use [the existing binding](../../../src/pharma_eval/gateway.py), [public Q1 wire fixtures](../../../tests/pharma_eval/replacement/gateway/test_q1.py) and [Azure readiness notes](../../09-dbx-readiness.md). Use simulated transports and sanitized records only. Do not make a qualification call.

## P1.1 Check the frozen requests

- [ ] Capture the actual W tools, free-form answer settings and eight-position scalar v2 extractor payload on a simulated transport. Match endpoint, workspace, both revisions, schema digest, forced-tool choice, strategy, output cap and reasoning options against the saved manifest.
- [ ] Record the source, date and scope of each capability claim. Keep an unknown capability closed. Test a swapped model, v1 union schema, unsupported forced choice, altered limits and a missing revision. Reject before OAuth or inference. Never infer support from a toy schema or switch to another model automatically.

## P1.2 Bind sends to reservations

- [ ] Use the existing SDK OAuth flow and native LangChain middleware. Bind trusted run, attempt, operation and logical call IDs before sending. Associate the physical send ordinal and E1 reservation in restricted storage. Test tag substitution, missing identity, overlong IDs and the separate extraction operation.
- [ ] Check the complete input including tools, tool output and framing against a defensible token and payload ceiling before sending. Budget all billable token classes and extras. Keep retries, automatic repairs and redirects disabled. Reuse A2 counts for accepted requests with lost responses.

## P1.3 Reconcile independent usage

- [ ] Use the supported SDK or an independently exported usage record. Define required fields for workspace, endpoint, revision, request ID, invocation ID, timestamp, usage classes, status and applicable tariff. Preserve provenance, capture window, completeness and reporting lag. Keep raw records private.
- [ ] Join physical requests to provider records without treating the request ID as a unique charge. Preserve distinct billable invocations under one request. Mark conflicting duplicates, missing records, incomplete pages, excess usage and unmatched charges unresolved. Never settle from model-reported tokens alone.
- [ ] Post reconciled amounts to the common Databricks account in [the project ledger](../../../src/pharma_eval/budget.py), including the Snowflake leg. Replay the same export twice and show unchanged settlements.

## P1.4 Exercise admission failures

- [ ] Run both warehouse identities against successful, refused, malformed, delayed and duplicate records. Include one request with two invocations, an accepted send with no response and a failed extraction that still incurs a charge.
- [ ] Assert no prompt, key, query, bearer token or private ID appears in public reports. A failed match must retain its exposure and prevent the next dispatch. Verify a fully matched fixture can be replayed offline with no additional requests.

## Acceptance and handoff

Give P4 and [6C](6C-pilot-readiness.md) the capability matrix, fixture hashes, sanitized request counts, reconciliation outcomes and exact remaining evidence gaps. Offline completion may demonstrate a safe refusal. Live eligibility still requires independent support and a priced upper bound for the exact route. An ambiguous send remains reserved until reconciled.
