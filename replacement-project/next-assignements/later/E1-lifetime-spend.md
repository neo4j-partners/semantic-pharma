# E1 · Lifetime spend

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| E1.1 Define exposure and reservation identities | | 30 min | XS | The charge model covers both service caps and every priced operation without double counting. |
| E1.2 Persist overlapping authorized exposure | | 60 min | S | A warehouse lifetime and subsequent sends can coexist within priced project ceilings. |
| E1.3 Exercise settlement, crashes and stop rules | | 60 min | S | Restart preserves the attempt limit and blocks dispatch when spend is uncertain. |
| E1.4 Deliver the admission contract | | 30 min | XS | Collectors and the pilot command can reserve, reconcile and report using stable identities. |

## Scope and dependencies

Pending. Start in wave 2 after A2 request counting, B2 durable completion and D1 session behavior. Use [the persistent ledger](../../../src/pharma_eval/budget.py), [section and attempt execution](../../../src/pharma_eval/benchmark.py), [the offline pilot test](../../../tests/pharma_eval/replacement/verification/test_pilot.py) and [the pilot decision](../../12-pilot-decision.md). Use synthetic amounts. Actual rate and platform billing evidence is a 6C input.

## E1.1 Define exposure and reservation identities

- [ ] Model all Azure Databricks and Gateway charges under their $50 cumulative project ceiling, including Gateway requests for Snowflake. Snowflake has a separate $50 ceiling. Other services have zero additional spend.
- [ ] Reserve a bounded activation-to-shutdown window, including startup, idle tail, history collection and billable failures. Track which request charges are covered by that window. Price separate Gateway transmissions, fan-out, blind extraction and other independent charges separately.
- [ ] Give each obligation a persistent operation ID linked to the approved service, manifest, window, attempt and send where applicable. Capture quantity, rate basis, rounding, expiration and evidence required for authoritative settlement. Reject a missing or unpriced bound before dispatch.

## E1.2 Persist overlapping authorized exposure

- [ ] Extend the ledger to account for authorized, still-open priced obligations that must overlap in the serial pilot. Keep the distinction between an expected open window with known exposure and an uncertain charge. An unresolved charge blocks both budgets.
- [ ] Admit an operation only if settled spend plus maximum open exposure plus the requested ceiling fits the correct cumulative cap. Record the reservation durably before the physical send. Use atomic admission and stable project identity across stores and restarts.
- [ ] Keep the ledger and adjacent witness synchronized and verifiable. Preserve rollback detection and flag the limits of local verification. Keep reservations outstanding until authoritative closure, including activity after SQL returns or after an application-side timeout.

## E1.3 Exercise settlement, crashes and stop rules

- [ ] Use A2 and D1 simulated send counts with B2 process fault points. Run a priced warehouse window that remains open across answering and extraction. Exercise cap equality and exhaustion, failure before send, lost acknowledgement, late final charges and independent proof of zero charge.
- [ ] Test a restart before and after reserve, dispatch and settlement, duplicate operations, overlapping owners, a missing or stale witness, database rollback and new section stores targeting the same ledger. Confirm one pilot attempt survives retries, exhaustion and repeated resume.
- [ ] Match each billed operation to independent usage or warehouse evidence. Reject incomplete history, out-of-scope usage, an unexpected duplicate, a charge above the maximum and any unexplained difference. Preserve all known spend even when reconciliation fails.

## E1.4 Deliver the admission contract

- [ ] Provide the operation taxonomy, identifiers and rate inputs to P1 through P4. Document eligible overlap, settlement ordering, authoritative evidence and how to resolve a pending charge without dispatching new work.
- [ ] Report per-service settled amounts, open reserved maxima and disputed evidence in synthetic tests. Identify gaps in metering or bounded setup and shutdown for the 6C packet.

## Acceptance and handoff

Planning allowance is 180 minutes. Provide durable, project-wide reservations and settlement evidence from a fault-tested serial pilot fixture. Stop both budgets upon an unknown charge, cap breach, mismatch or a lost witness. Keep the ledger, witness and receipts available for independent reconciliation. Resume only when the outstanding amount is resolved and the pinned admission checks still pass.
